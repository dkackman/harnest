#!/usr/bin/env python3
"""Cost and repeat sessions per role over a window of logs/spend.tsv, to compare
the loop before and after a model change (docs/harness/model-changes.md).

    scripts/model-shift.py EPOCH DAYS    # DAYS from EPOCH; negative for the days before it

Reads the logs of the checkout the current directory is in. Prints markdown.
"""

import collections
import statistics
import sys

if len(sys.argv) != 3:
    sys.exit(__doc__)
start, days = float(sys.argv[1]), float(sys.argv[2])
lo, hi = sorted((start, start + days * 86400))
cost, per = collections.defaultdict(list), collections.defaultdict(collections.Counter)
with open("logs/spend.tsv") as fh:
    for line in fh:
        f = line.rstrip("\n").split("\t")
        if len(f) < 4 or not lo <= float(f[1]) < hi:
            continue
        role, _, what = f[3].partition(":")
        cost[role].append(float(f[2]))
        if what.startswith("#"):
            per[role][what] += 1
print("| role | sessions | median $ | mean $ | p90 $ | issues | issues with 2+ sessions |")
print("|---|---|---|---|---|---|---|")
for role, c in sorted(cost.items(), key=lambda x: -len(x[1])):
    n, again = len(per[role]), sum(v > 1 for v in per[role].values())
    repeat = f"{again} ({again / n:.0%})" if n else "-"
    p90 = sorted(c)[int(0.9 * len(c))]
    print(f"| {role} | {len(c)} | {statistics.median(c):.2f} | {statistics.mean(c):.2f} | {p90:.2f} | {n} | {repeat} |")
