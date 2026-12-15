#!/usr/bin/env python3
"""Builds gossipsub-vs-wap-stale6.html from data/*.json and template.html.

data/{gossip,wap}-n{1,2,4}-5-57.json   proof latency (perf-tools/pq4_latency.py on the run host)
data/congestion-{gossip,wap}-n{1,2,4}.json   seconds at 95 % of the link caps (pq10_congestion.py)
data/facts.json   run facts, peers and announce-and-pull counters (pq10_facts.py)

Every number on the page is read from the embedded data at render time."""
import json, pathlib, statistics

HERE = pathlib.Path(__file__).parent
D = HERE / "data"
ARMS = {
    "gossip": dict(name="Gossipsub", short="Gossipsub", color="#7fb4ff",
                   base="pq-devnet-2 343c977", head="433e9ce", version="Lighthouse v8.4.0-rc.0-433e9ce"),
    "wap": dict(name="Announce and pull, stale-6", short="WAP stale-6", color="#8fe3a8",
                base="pq-devnet-2-wap 2698534", head="cb829d5", version="Lighthouse v8.4.0-rc.0-cb829d5"),
}
CLASSES = ("supernode", "large", "small")
facts = json.loads((D / "facts.json").read_text())


def med(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


runs = {}
for n in (1, 2, 4):
    for arm in ARMS:
        lat = json.loads((D / f"{arm}-n{n}-5-57.json").read_text())
        con = json.loads((D / f"congestion-{arm}-n{n}.json").read_text())
        f = facts["runs"][f"pq10-{arm}-n{n}-a"]
        assert lat["slots"] == facts["slots"] == con["slots"], (arm, n)
        assert lat["hosts"] == 182 and con["captured"] == con["small_nodes"] == 25
        r = {
            "run": f"pq10-{arm}-n{n}-a", "arm": arm, "n": n,
            "wall_s": f["wall_s"], "peak_gb": f["peak_gb"], "size_gb": f["size_gb"],
            "exit": f["shadow_exit"], "failed": f["failed_processes"],
            "started": f["started"], "finished": f["finished"],
            "pairs": lat["pairs_by_number_of_aggregates"],
            "unaccepted": lat["aggregates_produced_but_accepted_by_no_other_host"],
            "k": {k: {"slots_used": v["slots_used"], "slots_excluded": v["slots_excluded"],
                      "never": v["host_slots_never"], "groups": v["groups"], "per_slot": v["per_slot"]}
                  for k, v in lat["k"].items()},
            "cong": {
                "seconds": con["seconds"], "up": con["up"], "down": con["down"],
                "up_mean_mbit_median": med(v["up_mean_mbit"] for v in con["nodes"].values()),
                "down_mean_mbit_median": med(v["down_mean_mbit"] for v in con["nodes"].values()),
                "nodes": [[h.split("-")[0], v["up_congested_s"], v["down_congested_s"], v["up_mean_mbit"], v["down_mean_mbit"]]
                          for h, v in sorted(con["nodes"].items(), key=lambda kv: int(kv[0].split("-")[0][4:]))],
            },
            "peers": {},
        }
        for c in CLASSES:
            p = [v for v in f["peers"].values() if v["class"] == c]
            r["peers"][c] = {"nodes": len(p), "median": med(x["median"] for x in p), "lowest": min(x["median"] for x in p)}
        if arm == "wap":
            r["counters"] = {}
            for c in CLASSES:
                cs = [v for v in f["counters"].values() if v["class"] == c]
                retry = [100 * x["requests_retried"] / x["chunks_requested"] for x in cs]
                dup = [100 * x["chunks_duplicate"] / x["chunks_valid"] for x in cs]
                r["counters"][c] = {
                    "nodes": len(cs),
                    "requested_median": med(x["chunks_requested"] for x in cs),
                    "valid_median": med(x["chunks_valid"] for x in cs),
                    "announcements_median": med(x["announcements"] for x in cs),
                    "retry_median": round(med(retry), 2), "retry_worst": round(max(retry), 2),
                    "dup_median": round(med(dup), 2), "dup_worst": round(max(dup), 2),
                }
        runs[f"{arm}-{n}"] = r

# The page states these in words; stop the build if the data no longer says so.
for n, k in ((1, 1), (2, 1), (2, 2), (4, 1), (4, 4)):
    g, w = runs[f"gossip-{n}"]["k"][str(k)]["groups"], runs[f"wap-{n}"]["k"][str(k)]["groups"]
    assert w["all"]["p95"]["mean_s"] < g["all"]["p95"]["mean_s"], ("p95 all", n, k)
    assert w["small"]["p95"]["mean_s"] < g["small"]["p95"]["mean_s"], ("p95 small", n, k)
    if k == 1:
        assert g["all"]["median"]["mean_s"] < w["all"]["median"]["mean_s"], ("median", n)
g4 = runs["gossip-4"]["k"]["4"]
assert g4["groups"]["supernode"]["last"]["mean_s"] <= g4["groups"]["large"]["last"]["mean_s"]
assert g4["never"].get("small", 0) > runs["wap-4"]["k"]["4"]["never"].get("small", 0)
r1 = runs["gossip-1"]["k"]["1"]["groups"]["all"]["p95"]["mean_s"] / runs["wap-1"]["k"]["1"]["groups"]["all"]["p95"]["mean_s"]
r4 = g4["groups"]["all"]["p95"]["mean_s"] / runs["wap-4"]["k"]["4"]["groups"]["all"]["p95"]["mean_s"]
assert r4 > r1, (r1, r4)

blob = {
    "slots": facts["slots"], "arms": ARMS,
    "classes": facts["classes"], "class_counts": facts["class_counts"], "manifest": facts["manifest"],
    "runs": runs,
}
data = json.dumps(blob, separators=(",", ":")).replace("</", "<\\/")
tpl = (HERE / "template.html").read_text()
assert tpl.count("__DATA__") == 1
out = HERE / "gossipsub-vs-wap-stale6.html"
out.write_text(tpl.replace("__DATA__", data))
print("wrote", out, out.stat().st_size, "bytes; data", len(data))
