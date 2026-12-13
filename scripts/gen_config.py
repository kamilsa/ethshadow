#!/usr/bin/env python3
"""Write the ethshadow config of a pq-devnet-2-shaped network of Lighthouse nodes.

One scenario = one network size. Every scenario keeps all 65,536 validators, so that the
per-slot load (2,048 attestations, 16 committees) is the one of pq-devnet-2:

  full    127 supernodes (126 x 500 validators, one x 416), 30 large (64), 25 small (8)
  smoke2  10 supernodes (one with exactly 500), 3 large (64), 3 small (8)
  smoke1  6 supernodes (one with exactly 500), 1 large (64), 1 small (8)

In the smoke scenarios the supernodes other than the 500-validator one share the validators
that are left, which is what keeps the total at 65,536.

Prints, on stdout, the `--nodes` argument for `lcli pq-sim-keys` (validators per validator
client, in the order ethshadow creates them) and writes the YAML to --out.

Stdlib only.
"""

import argparse
import json
import sys

VALIDATORS = 65_536
CHAIN_ID = 3151908
# The default mnemonic of ethereum-package, and the name the genesis generator derives from it
# and the chain ID for its XMSS public key cache (read off a Kurtosis run of pq-devnet-2).
MNEMONIC = (
    "giant issue aisle success illegal bike spike question tent bar rely arctic volcano "
    "long crawl hungry vocal artwork sniff fantasy very lucky have athlete"
)
PUBKEY_CACHE_NAME = f"04b1a557269e5e1b-{CHAIN_ID}-validator.bin"
GENESIS_IMAGE = "ethpandaops/ethereum-genesis-generator:pq"
FEE_RECIPIENT = "0x8943545177806ED17B9F23F0a21ee5948eCaa776"
SECONDS_PER_EPOCH = 32 * 12
# No log files: stdout has the info-level log already, and the debug-level files (libp2p.log
# above all, 0.4 GB per node in two epochs) are a write per line that Shadow has to emulate.
NO_LOGFILE = "--logfile-max-number 0"

# pq-devnet-2's classes: (down, up, added latency in ms). Shadow has no jitter, so the note's
# "15 +- 5 ms" and "40 +- 10 ms" are fixed at their centre.
CLASSES = {
    "supernode": ("1 Gbit", "1 Gbit", 0),
    "large": ("100 Mbit", "50 Mbit", 15),
    "small": ("50 Mbit", "15 Mbit", 40),
}

# The ten DigitalOcean regions the PQ devnets' hosts are hashed across, as ethshadow locations:
# nyc1, nyc3, tor1 -> na_east; lon1, ams3, fra1 -> europe; sfo3 -> na_west; sgp1 -> east_asia;
# blr1 -> west_asia (the nearest ethshadow has to India); syd1 -> australia.
REGIONS = [
    ("europe", 3),
    ("na_east", 3),
    ("na_west", 1),
    ("east_asia", 1),
    ("west_asia", 1),
    ("australia", 1),
]
# Nodes that get a packet capture: the first node of the class in each of these regions.
PCAP_REGIONS = ["europe", "na_east", "east_asia"]
# Nodes that also export Lighthouse's bandwidth telemetry (the X-Ray-like profile).
PROFILE_REGIONS = ["europe", "na_east"]


def spread(count):
    """`count` nodes over REGIONS by weight (largest remainder), in REGIONS order."""
    total = sum(weight for _, weight in REGIONS)
    exact = [(name, count * weight / total) for name, weight in REGIONS]
    result = {name: int(share) for name, share in exact}
    left = count - sum(result.values())
    for name, share in sorted(exact, key=lambda item: item[1] - int(item[1]), reverse=True)[:left]:
        result[name] += 1
    return [(name, result[name]) for name, _ in REGIONS if result[name]]


def scenario(name):
    """[(class, validators per node, node count)], in the order of the validator indices."""
    if name == "full":
        return [("supernode", 500, 126), ("supernode", 416, 1), ("large", 64, 30), ("small", 8, 25)]
    shapes = {"smoke2": (10, 3, 3), "smoke1": (6, 1, 1)}
    supers, large, small = shapes[name]
    rest = VALIDATORS - 500 - 64 * large - 8 * small
    others = supers - 1
    base, extra = divmod(rest, others)
    groups = [("supernode", 500, 1)]
    if extra:
        groups.append(("supernode", base + 1, extra))
    groups.append(("supernode", base, others - extra))
    groups += [("large", 64, large), ("small", 8, small)]
    return groups


def yaml_str(value):
    return json.dumps(value)  # a JSON string is a YAML string


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", required=True, choices=["full", "smoke2", "smoke1"])
    parser.add_argument("--epochs", type=int, required=True, help="epochs to simulate after genesis")
    parser.add_argument("--distinct-aggregates", action="store_true",
                        help="every aggregator of a committee leaves out a different signature, "
                             "so that four aggregates per committee travel instead of one")
    parser.add_argument("--aggregates-per-committee", type=int, default=0, choices=range(0, 5), metavar="N",
                        help="exactly N aggregates per committee (1 to 4): the first N aggregators each leave out "
                             "a different signature, the others make none (0: the client's own behaviour)")
    parser.add_argument("--pcap-class", action="append", default=[], metavar="CLASS",
                        help="capture packets on every node of this class, not only on the first of some regions")
    parser.add_argument("--announce-peers", type=int, default=0, metavar="N",
                        help="WOOF builds: announce an aggregate to at most N peers per 50 ms round, "
                             "in turn (0: every peer, as upstream)")
    parser.add_argument("--genesis-delay", type=int, default=120, help="simulated seconds before genesis")
    parser.add_argument("--stop-time-s", type=int, help="stop here instead of after --epochs (diagnostic runs)")
    parser.add_argument("--heartbeat-s", type=int, default=60,
                        help="simulated seconds between Shadow's heartbeat log lines, which pair wall and simulated time")
    parser.add_argument("--bin-dir", required=True, help="directory with lighthouse-sim, lcli-sim, geth, otlp-sink")
    parser.add_argument("--keys-dir", required=True, help="output directory of lcli pq-sim-keys")
    parser.add_argument("--prover-model", required=True, help="JSON model of the mock prover")
    parser.add_argument("--committee-counts", default="16,8,4,2,1", help="X_COMMITTEE_COUNTS")
    parser.add_argument("--parallelism", type=int, required=True,
                        help="Shadow worker threads. Shadow itself defaults to one.")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--telemetry-interval-ms", type=int, default=100)
    parser.add_argument("--log-level", default="info")
    parser.add_argument("--target-peers", default="", metavar="CLASS=N[,CLASS=N]",
                        help="Lighthouse --target-peers for the beacon nodes of a class, e.g. "
                             "small=50,large=100; the other classes keep Lighthouse's default of 200")
    parser.add_argument("--subscribe-all-subnets-on", choices=["all", "supernode"], default="all",
                        help="beacon nodes started with --subscribe-all-subnets: every class (as on "
                             "pq-devnet-1) or supernodes only")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    groups = scenario(args.scenario)
    assert sum(validators * nodes for _, validators, nodes in groups) == VALIDATORS

    lighthouse = f"{args.bin_dir}/lighthouse-sim"
    target_peers = {}
    for item in filter(None, args.target_peers.split(",")):
        class_name, _, count = item.partition("=")
        if class_name not in ("supernode", "large", "small") or not count.isdigit():
            parser.error(f"--target-peers: expected CLASS=N, got {item!r}")
        target_peers[class_name] = int(count)
    bn_args = (
        "--disable-upnp --disable-packet-filter --disable-enr-auto-update "
        "--listen-address 0.0.0.0 --quic-port 31010 --enr-quic-port 31010 "
        f"--suggested-fee-recipient {FEE_RECIPIENT} "
        f"--debug-level {args.log_level} {NO_LOGFILE} "
        "--pq-timing-output {node_dir}/pq-timing"
    )
    bn_env = {"LIGHTHOUSE_SIM_PROVER_MODEL": args.prover_model}
    if args.distinct_aggregates:
        # The aggregator at position p proves all signatures but the p-th, so that no aggregate of a
        # committee covers another and all four are published and forwarded.
        bn_env["LIGHTHOUSE_SIM_DISTINCT_AGGREGATES"] = "1"
    if args.aggregates_per_committee > 0:
        bn_env["LIGHTHOUSE_SIM_AGGREGATES_PER_COMMITTEE"] = str(args.aggregates_per_committee)
    if args.announce_peers > 0:
        bn_env["LIGHTHOUSE_SIM_ANNOUNCE_PEERS"] = str(args.announce_peers)
    telemetry_env = {
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
        "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": "http://127.0.0.1:4318/v1/logs",
        "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT": "http://127.0.0.1:4318/v1/metrics",
        "OTEL_METRIC_EXPORT_INTERVAL": str(args.telemetry_interval_ms),
        "OTEL_SERVICE_NAME": "{node_name}",
        "OTEL_RESOURCE_ATTRIBUTES": "eth.node.id={node_name}",
        # As the devnet's Lighthouse nodes: per-object and per-protocol byte counters.
        "LIGHTHOUSE_TELEMETRY_BANDWIDTH_OBJECTS": "1",
        "LIGHTHOUSE_TELEMETRY_BANDWIDTH_PARTITION": "1",
    }

    clients = {}

    def client(name, **fields):
        clients[name] = fields
        return name

    client("lighthouse_bootnode", type="lighthouse_bootnode", executable=lighthouse,
           lcli_executable=f"{args.bin_dir}/lcli-sim")
    client("geth", type="geth", executable=f"{args.bin_dir}/geth", self_bootstrap=True,
           extra_args=f"--networkid {CHAIN_ID}")
    client("otlp_sink", type="exec", executable=f"{args.bin_dir}/otlp-sink",
           extra_args="127.0.0.1:4318 {node_dir}/otlp.bin", start_time="1s")
    for class_name in CLASSES:
        extra = " --supernode" if class_name == "supernode" else ""
        if args.subscribe_all_subnets_on == "all" or class_name == "supernode":
            extra += " --subscribe-all-subnets"
        if class_name in target_peers:
            extra += f" --target-peers {target_peers[class_name]}"
        client(f"bn_{class_name}", type="lighthouse", executable=lighthouse,
               use_recommended_args=False, extra_args=bn_args + extra, environment=bn_env)
        client(f"bn_{class_name}_profiled", type="lighthouse", executable=lighthouse,
               use_recommended_args=False,
               extra_args=bn_args + extra + " --telemetry-events=pq,cl,bandwidth",
               environment={**bn_env, **telemetry_env})

    nodes = [{
        "location": "europe", "reliability": "supernode", "tag": "-boot",
        "clients": {"cl": "lighthouse_bootnode"},
    }]
    key_counts = []
    manifest = []
    seen = set()  # (class, region) pairs that already have their captured node
    for class_name, validators, count in groups:
        vc = client(f"vc_{validators}", type="lighthouse_vc", executable=lighthouse,
                    validators=validators,
                    extra_args="--vrf-state-url {pq_keys_dir}/validator.vrf "
                               f"--debug-level {args.log_level} {NO_LOGFILE}")
        for region, in_region in spread(count):
            first = (class_name, region) not in seen
            seen.add((class_name, region))
            pcap = first and region in PCAP_REGIONS
            profiled = first and region in PROFILE_REGIONS
            rest_pcap = class_name in args.pcap_class
            batches = [(1, pcap or rest_pcap, profiled), (in_region - 1, rest_pcap, False)] if (pcap or profiled) else [(in_region, rest_pcap, False)]
            for batch, batch_pcap, batch_profiled in batches:
                if batch <= 0:
                    continue
                roles = {"el": "geth", "vc": vc,
                         "cl": f"bn_{class_name}_profiled" if batch_profiled else f"bn_{class_name}"}
                if batch_profiled:
                    roles["sink"] = "otlp_sink"
                tag = f"-{class_name}" + ("-profiled" if batch_profiled else "-pcap" if batch_pcap else "")
                nodes.append({"location": region, "reliability": class_name, "tag": tag,
                              "count": batch, "pcap": batch_pcap, "clients": roles})
                for _ in range(batch):
                    manifest.append({
                        "host": f"node{len(manifest) + 1}{tag}", "class": class_name,
                        "region": region, "validators": validators,
                        "first_validator": sum(key_counts),
                        "pcap": batch_pcap, "profiled": batch_profiled,
                    })
                    key_counts.append(validators)

    stop = args.stop_time_s or args.genesis_delay + args.epochs * SECONDS_PER_EPOCH + 30
    lines = [
        f"# {args.scenario}: {len(manifest)} Lighthouse nodes, {VALIDATORS} validators, "
        f"{args.epochs} epochs. Generated by scripts/gen_config.py.",
        "general:",
        f"  stop_time: {stop} s",
        "  progress: true",
        f"  seed: {args.seed}",
    ]
    lines.append(f"  parallelism: {args.parallelism}")
    lines.append(f"  heartbeat_interval: {args.heartbeat_s} s")
    lines += [
        # Shadow's memory manager segfaults geth built with Go 1.26 at start.
        "experimental:",
        "  use_memory_manager: false",
        "ethereum:",
        f"  validators: {VALIDATORS}",
        "  genesis:",
        f"    generator_image: {GENESIS_IMAGE}",
        f"    chain_id: {CHAIN_ID}",
        f"    mnemonic: {yaml_str(MNEMONIC)}",
        f"    delay: {args.genesis_delay}",
        "    electra_epoch: 0",
        "    fulu_epoch: 0",
        "    normalize_config: false",
        f"    pq_keys_dir: {yaml_str(args.keys_dir)}",
        f"    pq_pubkey_cache_name: {PUBKEY_CACHE_NAME}",
        "    extra_env:",
        '      GLOAS_FORK_EPOCH: "0"',
        '      PQ_FORK_EPOCH: "0"',
        '      SLOT_DURATION_MS: "12000"',
        f"      X_COMMITTEE_COUNTS: {yaml_str(args.committee_counts)}",
        "      XMSS_PUBKEY_CACHE: /data/xmss-pubkey-cache",
        "  reliabilities:",
    ]
    for class_name, (down, up, latency) in CLASSES.items():
        lines += [
            f"    {class_name}:",
            f"      added_latency: {latency}ms",
            "      added_packet_loss: 0.0",
            f"      bandwidth_up: {up}",
            f"      bandwidth_down: {down}",
        ]
    lines.append("  clients:")
    for name, fields in clients.items():
        lines.append(f"    {name}:")
        for key, value in fields.items():
            if isinstance(value, dict):
                lines.append(f"      {key}:")
                lines += [f"        {k}: {yaml_str(v)}" for k, v in value.items()]
            elif isinstance(value, bool):
                lines.append(f"      {key}: {str(value).lower()}")
            elif isinstance(value, int):
                lines.append(f"      {key}: {value}")
            else:
                lines.append(f"      {key}: {yaml_str(value)}")
    lines.append("  nodes:")
    for node in nodes:
        lines.append(f"    - location: {node['location']}")
        lines.append(f"      reliability: {node['reliability']}")
        lines.append(f"      tag: {yaml_str(node['tag'])}")
        if "count" in node:
            lines.append(f"      count: {{total: {node['count']}}}")
        if node.get("pcap"):
            lines.append("      pcap: true")
        lines.append("      clients:")
        lines += [f"        {role}: {name}" for role, name in node["clients"].items()]

    with open(args.out, "w") as file:
        file.write("\n".join(lines) + "\n")
    with open(args.out + ".manifest.json", "w") as file:
        json.dump({
            "scenario": args.scenario, "epochs": args.epochs, "genesis_delay": args.genesis_delay,
            "seed": args.seed, "validators": VALIDATORS, "chain_id": CHAIN_ID,
            "committee_counts": args.committee_counts, "stop_time_s": stop,
            "telemetry_interval_ms": args.telemetry_interval_ms,
            "classes": {name: {"down": down, "up": up, "added_latency_ms": latency}
                        for name, (down, up, latency) in CLASSES.items()},
            "nodes": manifest,
        }, file, indent=1)

    # Runs of equal counts as <count>x<nodes>, the form pq-sim-keys takes.
    runs = []
    for count in key_counts:
        if runs and runs[-1][0] == count:
            runs[-1][1] += 1
        else:
            runs.append([count, 1])
    print(",".join(f"{count}x{nodes}" if nodes > 1 else str(count) for count, nodes in runs))
    print(f"{len(manifest)} nodes; pcap on {sum(n['pcap'] for n in manifest)}, "
          f"profiled {sum(n['profiled'] for n in manifest)}", file=sys.stderr)


if __name__ == "__main__":
    main()
