#!/usr/bin/env python3
"""Seconds in which a small node's traffic is at or above 95 % of its cap, from Shadow's captures.
usage: pq10_congestion.py RUN FIRST_SLOT LAST_SLOT OUT.json   (caps: 15 Mbit/s up, 50 Mbit/s down)"""
import sys, os, json, subprocess, multiprocessing, re

B = os.path.expanduser("~/dev/pq-eth-shadow-build")
STATS = B + "/src/pq-eth-shadow/scripts/pcap_stats.py"
run, lo, hi, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
UP, DOWN, SHARE, GENESIS = 15e6, 50e6, 0.95, 120


def ips():
    m, host = {}, None
    for line in open(run + "/shadow.yaml"):
        h = re.match(r"^  (node\d+[\w-]*):", line)
        if h:
            host = h.group(1)
        a = re.match(r'^\s+ip_addr:\s*"?([\d.]+)', line)
        if a and host:
            m[host] = a.group(1)
    return m


def one(arg):
    host, ip = arg
    pcap = f"{run}/shadow/hosts/{host}/eth0.pcap"
    tmp = f"/tmp/pq10c.{os.getpid()}.{host}.json"
    subprocess.run(["nice", "python3", "-B", STATS, pcap, "--ip", ip, "--bucket-ms", "1000", "--out", tmp],
                   capture_output=True)
    d = json.load(open(tmp))
    os.remove(tmp)
    b = {x[0] + 946684800: x[1] for x in d["buckets"]}
    secs = range(GENESIS + 12 * lo, GENESIS + 12 * (hi + 1))
    tx = [sum(v for k, v in b.get(t, {}).items() if k.startswith("tx")) * 8 for t in secs]
    rx = [sum(v for k, v in b.get(t, {}).items() if k.startswith("rx")) * 8 for t in secs]
    return host, {"seconds": len(secs),
                  "up_congested_s": sum(x >= SHARE * UP for x in tx),
                  "down_congested_s": sum(x >= SHARE * DOWN for x in rx),
                  "up_mean_mbit": round(sum(tx) / len(tx) / 1e6, 2),
                  "down_mean_mbit": round(sum(rx) / len(rx) / 1e6, 2),
                  "up_max_mbit": round(max(tx) / 1e6, 2),
                  "down_max_mbit": round(max(rx) / 1e6, 2)}


if __name__ == "__main__":
    man = json.load(open(run + "/config.yaml.manifest.json"))["nodes"]
    small = [n["host"] for n in man if n["class"] == "small"]
    ip = ips()
    have = [(h, ip[h]) for h in small
            if os.path.exists(f"{run}/shadow/hosts/{h}/eth0.pcap") and h in ip]
    res = dict(multiprocessing.Pool(25).map(one, have))
    n = list(res.values())[0]["seconds"]

    def summ(key):
        v = sorted(r[key] for r in res.values())
        return {"median_s": v[len(v) // 2], "worst_s": v[-1], "best_s": v[0],
                "mean_s": round(sum(v) / len(v), 1), "median_share": round(v[len(v) // 2] / n, 4),
                "worst_share": round(v[-1] / n, 4), "nodes_ever": sum(x > 0 for x in v)}

    result = {"run": os.path.basename(run), "slots": [lo, hi], "seconds": n,
              "small_nodes": len(small), "captured": len(have),
              "up": summ("up_congested_s"), "down": summ("down_congested_s"), "nodes": res}
    json.dump(result, open(out, "w"), indent=1)
    print(f"{result['run']} slots {lo}-{hi} ({n} s), {len(have)} of {len(small)} small nodes captured")
    print(f"  up   {result['up']}")
    print(f"  down {result['down']}")
