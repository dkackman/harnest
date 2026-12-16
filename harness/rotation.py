"""Rotation (harnest#408): a fleet run over a level whose full run is past its
budget covers the slice of it that fits, least recently run first, so every
case still runs once per rotation without the budget being raised.

Stateless: the order comes from the committed results ledger
(regression-results/, every server's), so a case a run missed (a turned-away
session, a lane that stopped) stays oldest and goes first next time. A case
counts as run once any session answered for it: anything but `not run` and
`unreported`. A case with no line at all has never run and goes before every
case that has.

The slice is filled by the fleet's per-case estimates (harness/durations.py,
primary-lane seconds) against the level's budget minutes, the first half of
CURATE_BUDGET_<LEVEL>. That budget is a full run's sessions back to back, the
way the curator's chunk table measures it, so the estimates are summed, not
divided by lanes. Dollars are known only per session: the curator checks them
after the run. Script-run cases are free and always run. Release gates and
REGRESSION_CASES runs never rotate: only `fleet --rotate` does.
"""

import json
import os
from pathlib import Path

from . import suite

# run-curate.sh's defaults, "minutes dollars" (docs/harness/knobs.md: CURATE_BUDGET_<LEVEL>)
BUDGET_DEFAULTS = {"smoke": "65 16", "complete": "60 20", "model-specific": "60 12", "security": "70 22"}
NOT_RUN = ("not run", "unreported")


def budget_minutes(level, environ=os.environ):
    """The level's budget minutes; None when it has none (no rotation)."""
    raw = environ.get("CURATE_BUDGET_" + level.upper().replace("-", "_")) or BUDGET_DEFAULTS.get(level, "")
    try:
        return float(raw.split()[0])
    except (IndexError, ValueError):
        return None


def last_runs(results_root):
    """{case: ts of its latest answered line} over every server's ledger."""
    out = {}
    for path in Path(results_root).rglob("*.jsonl"):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            case, ts = row.get("case"), row.get("ts") or ""
            if case and row.get("outcome") not in NOT_RUN and ts > out.get(case, ""):
                out[case] = ts
    return out


def pick(ids, last, est, budget_secs):
    """The cases of <ids> (suite order) to run: oldest last run first (never
    run first of all), suite order between equals, while their estimates fit
    <budget_secs>. At least one case, so a level is never left out."""
    order = sorted(range(len(ids)), key=lambda i: (last.get(ids[i], ""), i))
    chosen, used = [], 0.0
    for i in order:
        c = ids[i]
        if chosen and used + est(c) > budget_secs:
            continue  # a smaller case further on may still fit
        chosen.append(c)
        used += est(c)
    keep = set(chosen)
    return [c for c in ids if c in keep], used


class Slice:
    def __init__(self, level, ids, chosen, full_secs, used_secs, budget_min, last, pool=None):
        self.level, self.ids, self.chosen = level, ids, chosen
        self.full_secs, self.used_secs, self.budget_min = full_secs, used_secs, budget_min
        self.rotated = len(chosen) < len(ids)
        pool = ids if pool is None else pool  # the cases that rotate: script cases always run
        self.never = sum(1 for c in pool if c not in last)
        ran = [last[c] for c in pool if c in last]
        self.oldest = min(ran)[:10] if ran else None

    def line(self):
        if not self.rotated:
            return (
                f"rotate {self.level}: every case ({len(self.ids)}, about {self.full_secs / 60:.0f} min "
                f"of its {self.budget_min:.0f})"
            )
        runs = -(-self.full_secs // max(self.used_secs, 1))
        oldest = f"; the oldest last ran {self.oldest}" if self.oldest else ""
        never = f"; {self.never} never run" if self.never else ""
        return (
            f"rotate {self.level}: {len(self.chosen)} of {len(self.ids)} cases, about {self.used_secs / 60:.0f} "
            f"of its {self.budget_min:.0f} min (the whole level is about {self.full_secs / 60:.0f} min: "
            f"every case once in about {runs:.0f} runs){never}{oldest}"
        )


def plan(levels, suite_files, est, results_root, cases_dir, environ=os.environ):
    """[Slice] per level that has a budget; a level without one runs whole."""
    last = last_runs(results_root)
    out = []
    for lv in levels:
        f = suite_files[lv]
        ids = suite.case_ids(f)
        script = set(suite.script_cases(f, cases_dir))
        minutes = budget_minutes(lv, environ)
        if minutes is None:
            out.append(Slice(lv, ids, ids, est.of(ids), est.of(ids), 0, last))
            continue
        agent = [c for c in ids if c not in script]
        full = est.of(agent)
        if full <= minutes * 60:
            chosen, used = ids, full
        else:
            picked, used = pick(agent, last, est, minutes * 60)
            keep = set(picked) | script
            chosen = [c for c in ids if c in keep]
        out.append(Slice(lv, ids, chosen, full, used, minutes, last, agent))
    return out
