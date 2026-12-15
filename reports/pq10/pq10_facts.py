#!/usr/bin/env python3
"""Run facts and WAP counters of the pq10 runs, for the report.

Writes analysis/pq10/facts.json: per run the wall time, peak memory, generator options and
binary hash; the class table of the manifest; and, for the WAP runs, each node's "Waggle sim
counters" over slots FIRST..LAST (the difference between the line logged at the start of slot
FIRST and the one logged at the start of slot LAST+1)."""
import glob, json, os, re, subprocess, sys

ROOT = os.path.expanduser("~/dev/pq-eth-shadow-build")
FIRST, LAST = 5, 57
GENESIS_DELAY, SLOT = 120, 12
T0 = GENESIS_DELAY + FIRST * SLOT
T1 = GENESIS_DELAY + (LAST + 1) * SLOT
LINE = re.compile(r"^Jan 01 (\d\d):(\d\d):(\d\d)\.\d+ .*Waggle sim counters\s+(.*)$")
PEERS = re.compile(r"^Jan 01 (\d\d):(\d\d):(\d\d)\.\d+ .*\bpeers: \"(\d+)\"")
out = {"slots": [FIRST, LAST], "runs": {}}

for n in (1, 2, 4):
    for arm in ("gossip", "wap"):
        name = f"pq10-{arm}-n{n}-a"
        run = f"{ROOT}/runs/{name}"
        rj = json.load(open(f"{run}/run.json"))
        man = json.load(open(f"{run}/config.yaml.manifest.json"))
        peak = 0
        with open(f"{run}/mem.tsv") as f:
            next(f)
            for line in f:
                p = line.rstrip("\n").split("\t")
                try:
                    peak = max(peak, sum(int(x) for x in p[1:6]))
                except ValueError:
                    pass
        status = [l.split() for l in open(f"{ROOT}/logs/pq10.status") if f" {name} " in l]
        r = {
            "arm": arm, "n": n, "wall_s": rj["wall_s"], "shadow_exit": rj["shadow_exit"],
            "peak_gb": round(peak / 1048576, 1), "gen_args": rj["gen_args"], "cpus": rj["cpus"],
            "shadow": rj["shadow"], "lighthouse_sha256": rj["lighthouse_sha256"],
            "started": next((s[2] for s in status if s[0] == "START"), None),
            "finished": next((s[3] for s in status if s[0] == "DONE"), None),
            "size_gb": round(int(subprocess.run(["du", "-sk", run], capture_output=True, text=True).stdout.split()[0]) / 1048576, 1),
            "failed_processes": None,
        }
        g = subprocess.run(["grep", "-o", "processes failed: [0-9]*", f"{run}/shadow.log"], capture_output=True, text=True).stdout.split("\n")
        g = [x for x in g if x]
        r["failed_processes"] = int(g[-1].split()[-1]) if g else None
        r["progress_lines"] = len(g)
        if "classes" not in out:
            out["classes"] = man["classes"]
            out["manifest"] = {k: v for k, v in man.items() if k not in ("classes", "nodes")}
            cls = {}
            for node in man["nodes"]:
                c = cls.setdefault(node["class"], {"nodes": 0, "validators": 0, "pcap": 0, "profiled": 0})
                c["nodes"] += 1; c["validators"] += node["validators"]; c["pcap"] += bool(node.get("pcap")); c["profiled"] += bool(node.get("profiled"))
            out["class_counts"] = cls
        nodes, peers = {}, {}
        for node in man["nodes"]:
            files = glob.glob(f"{run}/shadow/hosts/{node['host']}/lighthouse-sim.*.stdout")
            a = b = None
            window, last = [], None
            for fn in files:
                for line in open(fn, errors="replace"):
                    pm = PEERS.match(line)
                    if pm:
                        t = int(pm.group(1)) * 3600 + int(pm.group(2)) * 60 + int(pm.group(3))
                        last = int(pm.group(4))
                        if T0 <= t < T1:
                            window.append(last)
                        continue
                    if "Waggle sim counters" not in line:
                        continue
                    mm = LINE.match(line)
                    if not mm:
                        continue
                    t = int(mm.group(1)) * 3600 + int(mm.group(2)) * 60 + int(mm.group(3))
                    vals = {k.strip(): int(v) for k, v in (kv.split(":") for kv in mm.group(4).split(","))}
                    if a is None and t >= T0:
                        a = vals
                    if b is None and t >= T1:
                        b = vals
            if a and b:
                nodes[node["host"]] = {"class": node["class"], **{k: b[k] - a[k] for k in b if k != "announce_peers"}}
            if window:
                window.sort()
                peers[node["host"]] = {"class": node["class"], "median": window[len(window) // 2], "min": window[0], "end": last, "samples": len(window)}
        r["peers"] = peers
        if arm == "wap":
            r["counters"] = nodes
        out["runs"][name] = r
        print(name, r["wall_s"], r["peak_gb"], r["failed_processes"], len(r.get("counters", {})), file=sys.stderr)

json.dump(out, open(f"{ROOT}/analysis/pq10/facts.json", "w"), separators=(",", ":"))
print("wrote facts.json")
