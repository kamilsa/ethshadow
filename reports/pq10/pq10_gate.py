#!/usr/bin/env python3
"""Gate: does every committee of every slot carry exactly N distinct aggregates?
usage: pq10_gate.py RUN N [FIRST_SLOT LAST_SLOT]
PASS if no (slot, committee) pair has more than N aggregates and at least 95 % have exactly N."""
import sys, os, json, subprocess, tempfile

run, n = sys.argv[1], sys.argv[2]
lo, hi = (sys.argv[3], sys.argv[4]) if len(sys.argv) > 4 else ("5", "12")
here = os.path.dirname(os.path.abspath(__file__))
out = tempfile.mktemp(suffix=".json")
r = subprocess.run(["python3", "-B", here + "/pq4_latency.py", run, lo, hi, out], capture_output=True, text=True)
if not os.path.exists(out):
    print("FAIL: no result,", r.stderr[-300:])
    sys.exit(2)
d = json.load(open(out))
os.remove(out)
pairs = {int(k): v for k, v in d["pairs_by_number_of_aggregates"].items()}
total = sum(pairs.values())
expected = (int(hi) - int(lo) + 1) * 16
ok = total >= 0.95 * expected and max(pairs) <= int(n) and pairs.get(int(n), 0) >= 0.95 * total
print(f"{'PASS' if ok else 'FAIL'} {os.path.basename(run)} slots {lo}-{hi}: pairs by number of aggregates "
      f"{dict(sorted(pairs.items()))}, {total} pairs of {expected} expected, wanted {n}; hosts {d['hosts']}")
sys.exit(0 if ok else 1)
