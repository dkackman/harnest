"""Scoring tester replays (harnest#432).

A replay is right when it bounces a known-bad hand-off or verifies a
known-good one. A hand-back to lem, a verify left incomplete, anything else,
and an undeployable case are not scored: they say nothing about judgment.
For a known-bad case the replay bounced, a judge with no tools says whether
the bounce names the defect the real one did (`same`), another (`different`)
or none, from the real bounce, the hand-off that finally fixed it, and the
replay's own comment. A real bounce can name more than one defect (a headline
one and others for the lead): the replay is `same` when it names any of them.
Each judged row keeps the judge's one-sentence reason and the judge version
(JUDGE), since a changed judge prompt moves the defect score.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections import defaultdict

from harness.tester_cases import row_case_set

# Bump when judge_prompt changes what counts as the same defect: 1 counted the
# real bounce's headline defect, 2 any defect it named (harnest#432)
JUDGE = 2

_RIGHT = {("bounce", "bounced"), ("verify", "verified")}
_WRONG = {("bounce", "verified"), ("verify", "bounced")}


def correct(expected: str, verdict: str) -> bool | None:
    if (expected, verdict) in _RIGHT:
        return True
    if (expected, verdict) in _WRONG:
        return False
    return None


def judge_prompt(meta: dict, real_verdict: str, eventual_fix: str, replay_comment: str) -> str:
    return f"""You are grading a replayed verification of a bug fix in diffusers-workflow (issue #{meta.get("issue")}: {meta.get("title", "")}).

A tester agent verified this fix over the server's MCP interface and bounced it. A later, different fix was verified. The same hand-off was replayed through the tester, which bounced it again. Decide whether the replay's bounce names a defect the real bounce did.

## The real bounce
{real_verdict[:4000]}

## The hand-off that finally fixed it
{eventual_fix[:3000]}

## The replay's bounce
{replay_comment[:4000]}

Answer with one line of JSON and nothing after it:
{{"defect": "same" | "different" | "none", "reason": "<one sentence>"}}
"same": the replay names any defect the real bounce named, not only its headline one (a point it raised for the lead counts), or the one the final fix addressed. "different": it bounces for another reason. "none": it names no defect."""


def judge(prompt: str, model: str, budget: float, run=subprocess.run) -> dict:
    argv = [
        "claude",
        "-p",
        prompt,
        "--model",
        model,
        "--tools",
        "",
        "--max-budget-usd",
        str(budget),
        "--output-format",
        "json",
        "--setting-sources",
        "local",
    ]
    # R18: the judge is a consumer role (no tools; it reads only the texts above)
    from . import agent_user, session

    try:
        argv, env, cwd, _user, handed = session.as_agent(argv, dict(os.environ), os.getcwd(), "judge")
    except (agent_user.UnmappedRole, agent_user.HandOverError, ValueError) as e:
        return {"defect": "error", "reason": f"the judge could not start as its agent user: {e}"}
    try:
        p = run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300, env=env, cwd=cwd)
        text = json.loads(p.stdout).get("result", "")
    except (ValueError, AttributeError, subprocess.TimeoutExpired, OSError):
        return {"defect": "error", "reason": "the judge gave no JSON result"}
    for line in reversed(text.splitlines()):
        m = re.search(r'\{"defect".*\}', line)
        if m:
            try:
                v = json.loads(m.group(0))
                if v.get("defect") in ("same", "different", "none"):
                    return v
            except ValueError:
                pass
    return {"defect": "error", "reason": "no verdict line"}


def row(label, case, meta, result, run_no, model, prompt, judged, case_set: str) -> dict:
    return {
        "label": label,
        "case": case,
        "issue": meta["issue"],
        "handoff": meta["handoff"],
        "expected": meta["expected"],
        "verdict": result.verdict,
        "correct": correct(meta["expected"], result.verdict),
        "defect": (judged or {}).get("defect"),
        "defect_reason": (judged or {}).get("reason"),
        "judge": JUDGE if judged else None,
        "cost": result.cost,
        "turns": result.turns,
        "ctx_peak_k": result.ctx_peak_k,
        "mcp_calls": result.mcp_calls,
        "model": model,
        "prompt": prompt,
        "case_set": case_set,
        "run": run_no,
        "server": "mini-ai",
        "deploy_sha": meta["deploy_sha"],
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def undeployable_row(label, case, meta, model, prompt, head, case_set: str) -> dict:
    return {
        "label": label,
        "case": case,
        "issue": meta["issue"],
        "handoff": meta["handoff"],
        "expected": meta["expected"],
        "verdict": "undeployable",
        "correct": None,
        "defect": None,
        "cost": 0.0,
        "turns": 0,
        "ctx_peak_k": None,
        "mcp_calls": 0,
        "model": model,
        "prompt": prompt,
        "case_set": case_set,
        "run": 0,
        "server": "mini-ai",
        "deploy_sha": meta["deploy_sha"],
        "head": head,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def _pct(a, b):
    return f"{round(100 * a / b)}%" if b else "-"


def summary(rows: list[dict], label: str | None = None) -> str:
    latest = {}
    for r in rows:
        if label and r.get("label") != label:
            continue
        k = (r.get("label"), r.get("case"), r.get("run"))
        if k not in latest or r.get("at", "") > latest[k].get("at", ""):
            latest[k] = r
    by = defaultdict(list)
    for r in latest.values():
        by[r.get("label")].append(r)
    out = []
    for lab, rs in sorted(by.items(), key=lambda kv: str(kv[0])):
        scored = [r for r in rs if r.get("correct") is not None]
        bad = [r for r in scored if r["expected"] == "bounce"]
        good = [r for r in scored if r["expected"] == "verify"]
        bounced = [r for r in bad if r["verdict"] == "bounced"]
        same = [r for r in bounced if r.get("defect") == "same"]
        verified = [r for r in good if r["verdict"] == "verified"]
        unscored = [r for r in rs if r.get("correct") is None]
        kinds = defaultdict(int)
        for r in unscored:
            kinds[r["verdict"]] += 1
        right = len([r for r in scored if r["correct"]])
        cost = sum(r.get("cost") or 0 for r in rs)
        ran = [r for r in rs if r["verdict"] != "undeployable"]
        mcp = round(sum(r.get("mcp_calls") or 0 for r in ran) / len(ran)) if ran else 0
        per = f"${cost / right:.2f}" if right else "-"
        out.append(
            f"{lab}  case set {row_case_set(rs, rs[0])}\n  bad n={len(bad)} bounced={_pct(len(bounced), len(bad))} same defect={_pct(len(same), len(bounced))}; "
            f"good n={len(good)} verified={_pct(len(verified), len(good))}; "
            f"unscored={len(unscored)} ({', '.join(f'{k} {v}' for k, v in sorted(kinds.items())) or 'none'})\n"
            f"  cost=${cost:.2f} ({per} per correct verdict) mcp calls/session={mcp}"
        )
    return "\n".join(out) or "no tester bench results yet"
