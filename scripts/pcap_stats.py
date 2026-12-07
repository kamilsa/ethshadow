#!/usr/bin/env python3
"""Wire traffic of one simulated host over time, from Shadow's packet capture.

  pcap_stats.py <eth0.pcap> --ip <host ip> [--bucket-ms 100] [--origin-s 946684800] [--out stats.json]

Counts IP bytes (the IP header's total length, so truncated captures are fine) per time bucket,
direction and class:

  quic        UDP, port 31010: libp2p over QUIC (gossip and request/response)
  discv5      UDP, port 31000: Lighthouse discovery
  tcp_libp2p  TCP, port 31000: libp2p over TCP (should be empty on a QUIC network)
  el          TCP or UDP, port 21000: geth's devp2p and discovery
  other       anything else

Time is seconds since --origin-s (default: Shadow's epoch, 2000-01-01T00:00:00Z).
Stdlib only.
"""

import argparse
import json
import socket
import struct
import sys
from collections import defaultdict

PORTS = {("udp", 31010): "quic", ("udp", 31000): "discv5", ("tcp", 31000): "tcp_libp2p",
         ("tcp", 21000): "el", ("udp", 21000): "el"}


def packets(path):
    """Yield (time in seconds, IP packet bytes as captured) for every IPv4 packet."""
    with open(path, "rb") as file:
        header = file.read(24)
        if len(header) < 24:
            return
        magic = struct.unpack("<I", header[:4])[0]
        if magic == 0xA1B2C3D4:
            endian, frac = "<", 1e-6
        elif magic == 0xA1B23C4D:
            endian, frac = "<", 1e-9
        elif magic == 0xD4C3B2A1:
            endian, frac = ">", 1e-6
        elif magic == 0x4D3CB2A1:
            endian, frac = ">", 1e-9
        else:
            raise ValueError(f"{path}: not a pcap file")
        linktype = struct.unpack(endian + "I", header[20:24])[0]
        record = struct.Struct(endian + "IIII")
        while True:
            head = file.read(16)
            if len(head) < 16:
                return
            seconds, fraction, captured, _ = record.unpack(head)
            data = file.read(captured)
            if len(data) < captured:
                return
            if linktype == 1:  # Ethernet
                if data[12:14] != b"\x08\x00":
                    continue
                data = data[14:]
            elif linktype == 113:  # Linux cooked
                data = data[16:]
            elif linktype not in (101, 228, 12):  # raw IP
                raise ValueError(f"{path}: link type {linktype}")
            if len(data) >= 20 and data[0] >> 4 == 4:
                yield seconds + fraction * frac, data


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pcap")
    parser.add_argument("--ip", required=True, help="the host's own address: decides the direction")
    parser.add_argument("--bucket-ms", type=int, default=100)
    parser.add_argument("--origin-s", type=float, default=946684800.0)
    parser.add_argument("--out")
    args = parser.parse_args()

    own = socket.inet_aton(args.ip)
    bucket_s = args.bucket_ms / 1000
    buckets = defaultdict(lambda: defaultdict(int))  # index -> "<dir>_<class>" -> bytes
    totals = defaultdict(int)
    count = defaultdict(int)
    peers = defaultdict(set)
    for time, data in packets(args.pcap):
        header_len = (data[0] & 0xF) * 4
        total_len = struct.unpack("!H", data[2:4])[0]
        proto = {6: "tcp", 17: "udp"}.get(data[9])
        src, dst = data[12:16], data[16:20]
        direction = "tx" if src == own else "rx"
        kind = "other"
        if proto and len(data) >= header_len + 4:
            sport, dport = struct.unpack("!HH", data[header_len:header_len + 4])
            kind = PORTS.get((proto, sport)) or PORTS.get((proto, dport)) or "other"
        key = f"{direction}_{kind}"
        buckets[int((time - args.origin_s) / bucket_s)][key] += total_len
        totals[key] += total_len
        count[key] += 1
        peers[kind].add(dst if direction == "tx" else src)

    result = {
        "pcap": args.pcap, "ip": args.ip, "bucket_ms": args.bucket_ms,
        "bytes": dict(sorted(totals.items())), "packets": dict(sorted(count.items())),
        "peers": {kind: len(addresses) for kind, addresses in sorted(peers.items())},
        "buckets": [[index, dict(values)] for index, values in sorted(buckets.items())],
    }
    if args.out:
        with open(args.out, "w") as file:
            json.dump(result, file, separators=(",", ":"))
    print(json.dumps({key: result[key] for key in ("ip", "bytes", "packets", "peers")}))


if __name__ == "__main__":
    sys.exit(main())
