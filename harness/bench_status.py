"""Is a replay bench stale? (harnest#434, roadmap R21 "Triggers", trigger 1.)

A bench row records the prompt commit and the model it measured. The row
that counts is the closest one to what runs now: on the role's current model
if any row is (exact ids: an alias in an old row counts as changed), then the
fewest commits since its prompt, then the newest. Not simply the newest row:
a before/after comparison benches an old prompt after the new one. The bench
is stale when a commit since that row touched the prompt files it replays
(the ones `role_prompt` in providers.sh assembles for that kind), or when its
model is not the role's model now. That model is the one the loop runs: the
environment's `<ROLE>_MODEL`, else the one the checkout's last loop start
remembered (`logs/loop.settings`, written by scripts/loop.zsh in the live
checkout), else the default. Built without the model; the digest prints it and
the retro's evidence carries it. The later R21 triggers (the scheduled
implementer bench, the loop's tester replay, the decay-check issue) read the
same verdict through `--json`.

    python3 -m harness.bench_status [--json] [--root DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

from harness.tester_cases import active_case_names, case_set_id, row_case_set

# role -> the session kind its bench replays, the prompt parts role_prompt
# assembles for that kind (tests/py/test_bench_status.py holds the two in
# step), and the bench's append-only results file.
BENCHES = {
    "implementer": {
        "kind": "fix",
        "parts": ["core", "fix"],
        "results": "bench/results/results.jsonl",
        "missing": "no bench yet",
    },
    "tester": {
        "kind": "verify",
        "parts": ["core", "verify", "cases", "mcp-rules"],
        "results": "bench/results/tester.jsonl",
        "missing": "no bench yet (harnest#432)",
    },
}


def prompt_files(role):
    return [f"agents/{role}/{p}.md" for p in BENCHES[role]["parts"]]


def read_rows(path):
    """Every row with an `at`; [] when the file is missing."""
    try:
        lines = pathlib.Path(path).read_text().splitlines()
    except FileNotFoundError:
        return []
    rows = []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("at"):
            rows.append(r)
    return rows


def _prompt_commits(root, sha, files):
    """Commits since `sha` that touched `files`; None when `sha` isn't in this history."""
    ok = subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True)
    if ok.returncode != 0:
        return None
    out = subprocess.run(
        ["git", "-C", str(root), "rev-list", "--count", f"{sha}..HEAD", "--", *files], capture_output=True, text=True
    )
    return int(out.stdout.strip()) if out.returncode == 0 else None


def covered_case_set(rows, row):
    """The case-set id a tester row really covers (harnest#438).

    A stamped `case_set` counts only if the `case` values of the rows of its label that carry
    the same stamp hash to it: a run that stopped early stamps the full id on fewer cases, and
    reads as the id of the cases actually present. Unstamped rows read as their label's cases."""
    stamp = row.get("case_set")
    if not stamp:
        return row_case_set(rows, row)
    ran = {
        r["case"] for r in rows if r.get("label") == row.get("label") and r.get("case_set") == stamp and r.get("case")
    }
    return stamp if not ran or case_set_id(ran) == stamp else case_set_id(ran)


def status(root, role, model_now):
    b = BENCHES[role]
    rows = read_rows(pathlib.Path(root) / b["results"])
    s = {"role": role, "model_now": model_now, "last": None, "prompt_commits": None, "model_changed": None}
    if not rows:
        return {**s, "state": "none"}
    counts = {}
    for r in rows:
        sha = str(r.get("prompt", "")).split("+", 1)[0]
        if sha not in counts:
            counts[sha] = _prompt_commits(root, sha, prompt_files(role)) if sha else None

    # The cases the tester bench ran must be the cases that are active now (harnest#438).
    now = None
    if role == "tester":
        now = case_set_id(active_case_names(pathlib.Path(root) / "bench" / "tester-cases"))

    def key(r):
        n = counts[str(r.get("prompt", "")).split("+", 1)[0]]
        # known before unknown, current model first, fewest commits since; for the tester, last,
        # a run of the current case set before one that is not (a later partial run hides no full one).
        k = (n is None, r.get("model") != model_now, n or 0)
        return k + (covered_case_set(rows, r) != now,) if role == "tester" else k

    # min keeps the first of equal keys: newest first, so a tie goes to the newest row.
    last = min(sorted(rows, key=lambda r: r["at"], reverse=True), key=key)
    s["last"] = {k: last.get(k) for k in ("at", "label", "prompt", "model")}
    s["model_changed"] = last.get("model") != model_now
    s["prompt_commits"] = counts[str(last.get("prompt", "")).split("+", 1)[0]]
    if role == "tester":
        s["case_set_changed"] = covered_case_set(rows, last) != now
    if s["prompt_commits"] is None:
        state = "unknown"
    elif s["prompt_commits"] or s["model_changed"] or s.get("case_set_changed"):
        state = "stale"
    else:
        state = "current"
    return {**s, "state": state}


def _files_phrase(role):
    return f"agents/{role}/{{{','.join(BENCHES[role]['parts'])}}}.md"


def _line(s):
    role, last = s["role"], s["last"]
    if s["state"] == "none":
        return f"- {role}: {BENCHES[role]['missing']}."
    head = f"- {role}: {s['state']}. Last bench {str(last['at'])[:10]} ({last['label']}, {last['model']})."
    if s["prompt_commits"] is None:
        prompt = f"Prompt: commit {last['prompt']} is not in this checkout's history."
    else:
        n = s["prompt_commits"]
        prompt = f"Prompt: {n} commit{'' if n == 1 else 's'} to {_files_phrase(role)} since."
    model = f"Model: {last['model']} then, {s['model_now']} now." if s["model_changed"] else "Model: unchanged."
    cases = " The case set changed." if s.get("case_set_changed") else ""
    return f"{head}\n  {prompt} {model}{cases}"


def render(statuses):
    if all(s["state"] == "current" for s in statuses):
        return "Benches: current."
    lines = "\n".join(_line(s) for s in statuses)
    return f"## Benches: due when what they measure changed\n\n{lines}"


def remembered_models(root):
    """The `<ROLE>_MODEL` lines of the checkout's logs/loop.settings; {} without the file.

    The same reading as scripts/loop.zsh: only a plain word counts as a value."""
    try:
        lines = (pathlib.Path(root) / "logs" / "loop.settings").read_text().splitlines()
    except OSError:
        return {}
    found = {}
    for line in lines:
        m = re.fullmatch(r"([A-Z_]+_MODEL)=([A-Za-z0-9._:/@+-]+)", line)
        if m:
            found[m.group(1)] = m.group(2)
    return found


def model_now(root, role):
    """The model the loop runs the role on: a model trial set only at a loop start
    (harnest#432, the tester on Fable) is a model change like one in the defaults."""
    from harness.drivers.loop import role_model

    key = f"{role.upper()}_MODEL"
    if key not in os.environ:
        remembered = remembered_models(root).get(key)
        if remembered:
            return remembered
    return role_model(role)


def all_statuses(root):
    return [status(root, role, model_now(root, role)) for role in BENCHES]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m harness.bench_status")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--root", default=str(pathlib.Path(__file__).resolve().parents[1]))
    a = ap.parse_args(argv)
    statuses = all_statuses(a.root)
    print(json.dumps(statuses, indent=2) if a.json else render(statuses))
    return 0


if __name__ == "__main__":
    sys.exit(main())
