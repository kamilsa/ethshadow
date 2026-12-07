#!/usr/bin/env python3
"""Decode a file written by otlp-sink into JSON lines.

  otlp_decode.py <otlp.bin> [--metrics out.jsonl] [--logs out.jsonl] [--summary]

Metrics: one line per data point,
  {"recv_ns", "t_ns", "start_ns", "name", "unit", "kind", "temporality", "attrs", "value"}
Logs: one line per record,
  {"recv_ns", "t_ns", "observed_ns", "event", "severity", "body", "attrs"}

`recv_ns` is when the sink received the request. Resource attributes are merged into `attrs`
under their own names (data point attributes win).

A hand-written reader of the few OTLP messages involved: stdlib only, so that it runs on the
simulation hosts as they are.
"""

import argparse
import gzip
import json
import struct
import sys
from collections import Counter


def fields(buf):
    """Yield (field number, wire type, value) of one protobuf message."""
    pos, end = 0, len(buf)
    while pos < end:
        key = 0
        shift = 0
        while True:
            byte = buf[pos]
            pos += 1
            key |= (byte & 0x7F) << shift
            if byte < 0x80:
                break
            shift += 7
        number, wire = key >> 3, key & 7
        if wire == 0:
            value = 0
            shift = 0
            while True:
                byte = buf[pos]
                pos += 1
                value |= (byte & 0x7F) << shift
                if byte < 0x80:
                    break
                shift += 7
        elif wire == 1:
            value = buf[pos:pos + 8]
            pos += 8
        elif wire == 2:
            length = 0
            shift = 0
            while True:
                byte = buf[pos]
                pos += 1
                length |= (byte & 0x7F) << shift
                if byte < 0x80:
                    break
                shift += 7
            value = buf[pos:pos + length]
            pos += length
        elif wire == 5:
            value = buf[pos:pos + 4]
            pos += 4
        else:
            raise ValueError(f"wire type {wire}")
        yield number, wire, value


def u64(raw):
    return struct.unpack("<Q", raw)[0]


def any_value(buf):
    for number, _, value in fields(buf):
        if number == 1:
            return bytes(value).decode("utf-8", "replace")
        if number == 2:
            return bool(value)
        if number == 3:
            return value - (1 << 64) if value >= 1 << 63 else value
        if number == 4:
            return struct.unpack("<d", value)[0]
        if number == 5:
            return [any_value(item) for n, _, item in fields(value) if n == 1]
        if number == 6:
            return key_values(item for n, _, item in fields(value) if n == 1)
        if number == 7:
            return bytes(value).hex()
    return None


def key_values(items):
    out = {}
    for item in items:
        key, value = None, None
        for number, _, raw in fields(item):
            if number == 1:
                key = bytes(raw).decode("utf-8", "replace")
            elif number == 2:
                value = any_value(raw)
        if key is not None:
            out[key] = value
    return out


def resource_attrs(buf):
    return key_values(raw for number, _, raw in fields(buf) if number == 1)


def number_point(buf):
    point: dict = {"attrs_raw": []}
    for number, _, raw in fields(buf):
        if number == 7:
            point["attrs_raw"].append(raw)
        elif number == 2:
            point["start_ns"] = u64(raw)
        elif number == 3:
            point["t_ns"] = u64(raw)
        elif number == 4:
            point["value"] = struct.unpack("<d", raw)[0]
        elif number == 6:
            point["value"] = struct.unpack("<q", raw)[0]
    return point


def histogram_point(buf):
    point: dict = {"attrs_raw": []}
    for number, wire, raw in fields(buf):
        if number == 9:
            point["attrs_raw"].append(raw)
        elif number == 2:
            point["start_ns"] = u64(raw)
        elif number == 3:
            point["t_ns"] = u64(raw)
        elif number == 4:
            point["count"] = u64(raw)
        elif number == 5:
            point["sum"] = struct.unpack("<d", raw)[0]
        elif number == 6 and wire == 2:
            point["buckets"] = list(struct.unpack(f"<{len(raw) // 8}Q", raw))
        elif number == 7 and wire == 2:
            point["bounds"] = list(struct.unpack(f"<{len(raw) // 8}d", raw))
    point["value"] = {key: point.pop(key) for key in ("count", "sum", "buckets", "bounds") if key in point}
    return point


TEMPORALITY = {0: "unspecified", 1: "delta", 2: "cumulative"}


def metrics(body, recv_ns):
    for number, _, resource_metrics in fields(body):
        if number != 1:
            continue
        resource = {}
        scopes = []
        for n, _, raw in fields(resource_metrics):
            if n == 1:
                resource = resource_attrs(raw)
            elif n == 2:
                scopes.append(raw)
        for scope in scopes:
            for n, _, metric in fields(scope):
                if n != 2:
                    continue
                name = unit = ""
                data = []
                for m, _, raw in fields(metric):
                    if m == 1:
                        name = bytes(raw).decode()
                    elif m == 3:
                        unit = bytes(raw).decode()
                    elif m in (5, 7, 9):
                        data.append((m, raw))
                for kind, raw in data:
                    temporality = None
                    points = []
                    for d, _, value in fields(raw):
                        if d == 1:
                            points.append(histogram_point(value) if kind == 9 else number_point(value))
                        elif d == 2:
                            temporality = TEMPORALITY.get(value, value)
                    for point in points:
                        attrs = dict(resource)
                        attrs.update(key_values(point.pop("attrs_raw")))
                        yield {
                            "recv_ns": recv_ns, "t_ns": point.get("t_ns"), "start_ns": point.get("start_ns"),
                            "name": name, "unit": unit,
                            "kind": {5: "gauge", 7: "sum", 9: "histogram"}[kind],
                            "temporality": temporality, "attrs": attrs, "value": point.get("value"),
                        }


def logs(body, recv_ns):
    for number, _, resource_logs in fields(body):
        if number != 1:
            continue
        resource = {}
        scopes = []
        for n, _, raw in fields(resource_logs):
            if n == 1:
                resource = resource_attrs(raw)
            elif n == 2:
                scopes.append(raw)
        for scope in scopes:
            for n, _, record in fields(scope):
                if n != 2:
                    continue
                out = {"recv_ns": recv_ns, "t_ns": None, "observed_ns": None, "event": None,
                       "severity": None, "body": None}
                attrs = []
                for r, _, raw in fields(record):
                    if r == 1:
                        out["t_ns"] = u64(raw)
                    elif r == 11:
                        out["observed_ns"] = u64(raw)
                    elif r == 3:
                        out["severity"] = bytes(raw).decode()
                    elif r == 5:
                        out["body"] = any_value(raw)
                    elif r == 6:
                        attrs.append(raw)
                    elif r == 12:
                        out["event"] = bytes(raw).decode()
                out["attrs"] = {**resource, **key_values(attrs)}
                yield out


def records(path):
    """Yield (recv_ns, path, body) for every request in a sink file; stops at a torn tail."""
    with open(path, "rb") as file:
        data = memoryview(file.read())
    pos = 0
    while pos + 12 <= len(data):
        recv_ns, path_len = struct.unpack_from("<QI", data, pos)
        pos += 12
        if pos + path_len + 4 > len(data):
            break
        url = bytes(data[pos:pos + path_len]).decode()
        pos += path_len
        (body_len,) = struct.unpack_from("<I", data, pos)
        pos += 4
        if pos + body_len > len(data):
            break
        body = data[pos:pos + body_len]
        pos += body_len
        if bytes(body[:2]) == b"\x1f\x8b":
            body = memoryview(gzip.decompress(bytes(body)))
        yield recv_ns, url, body


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file")
    parser.add_argument("--metrics", help="write metric data points here")
    parser.add_argument("--logs", help="write log records here")
    parser.add_argument("--summary", action="store_true", help="print counts and export intervals")
    args = parser.parse_args()

    metrics_out = open(args.metrics, "w") if args.metrics else None
    logs_out = open(args.logs, "w") if args.logs else None
    requests = Counter()
    names = Counter()
    events = Counter()
    metric_times = []
    for recv_ns, url, body in records(args.file):
        requests[url] += 1
        if url.endswith("/v1/metrics"):
            metric_times.append(recv_ns)
            for point in metrics(body, recv_ns):
                names[(point["name"], point["kind"], point["temporality"])] += 1
                if metrics_out:
                    metrics_out.write(json.dumps(point, separators=(",", ":")) + "\n")
        elif url.endswith("/v1/logs"):
            for record in logs(body, recv_ns):
                events[record["event"] or record["attrs"].get("event.name") or "?"] += 1
                if logs_out:
                    logs_out.write(json.dumps(record, separators=(",", ":")) + "\n")
    if args.summary:
        print("requests:", dict(requests))
        if len(metric_times) > 1:
            gaps = sorted((b - a) / 1e6 for a, b in zip(metric_times, metric_times[1:]))
            print(f"metric exports: {len(metric_times)}, interval ms p50 {gaps[len(gaps) // 2]:.1f} "
                  f"p05 {gaps[len(gaps) // 20]:.1f} p95 {gaps[len(gaps) * 19 // 20]:.1f} max {gaps[-1]:.1f}")
        print("metrics:")
        for (name, kind, temporality), count in sorted(names.items()):
            print(f"  {name} ({kind}, {temporality}): {count} points")
        print("log events:")
        for event, count in events.most_common(40):
            print(f"  {event}: {count}")


if __name__ == "__main__":
    sys.exit(main())
