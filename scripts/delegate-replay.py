#!/usr/bin/env python3
"""R19 phase 1: the delegate replay (docs/superpowers/plans/2026-11-25-escalation-delegate.md).

    scripts/delegate-replay.py cases [--since 2026-10-15]
        Pulls closed issues on both repos, finds Don's own rulings (not the
        trial delegate's), and writes one case per ruling to
        logs/delegate-replay/cases/<id>.json plus its answer to
        logs/delegate-replay/answers/<id>.json, and an index of every
        candidate to logs/delegate-replay/index.tsv (id, date, leaked|clean,
        first line of the ruling). A leaked case has Don's ruling already
        folded into the plan before it; it is never picked. The pilot's 20 cases and their labels go in
        logs/delegate-replay/key.json by hand.

    scripts/delegate-replay.py run [--models M,M] [--limit N]
        Runs each case in key.json through each model (alternating, so a
        stop leaves every model with the same cases): `claude -p` with the
        delegate's core plus the replay instructions, the case as the
        message, read-only tools in a detached tree of the case's repo as of
        the ask, no MCP. Writes logs/delegate-replay/runs/<model>/<id>.json
        and skips a run already there. Stops before the session that would
        take the total past DELEGATE_REPLAY_BUDGET_USD (default 100),
        counting the runs already on disk.

    scripts/delegate-replay.py score [--out FILE]
        Scores every model's runs against key.json (harness.delegate_replay
        .score) and writes the tables and every disagreement, side by side,
        to FILE (default logs/delegate-replay/score.md).

The dw clone whose origin/develop gives each case's dw commit is SOURCE_DIR,
else your mirror under AGENT_ROOT, else ~/src/dkackman/dw-agent. At
AGENT_USERS=all (taken from the loop when started in its checkout) the
sessions run as harnest-agent, in trees it can read and not write.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from harness import (
    REPO,  # noqa: E402
    agent_user,  # noqa: E402
    gitops,  # noqa: E402
    profile,  # noqa: E402
    session,  # noqa: E402
)
from harness import delegate_replay as dr  # noqa: E402

OUT = REPO / "logs" / "delegate-replay"
ROLE = "delegate"


def dw_source() -> str:
    """The dw clone to read, whose origin/develop gives each case's commit: Don's mirror where
    there is one (profile.history_dir), never the agent's clone."""
    return profile.history_dir("~/src/dkackman/dw-agent")


def refresh_source() -> None:
    """Fetched first: only a loop at AGENT_USERS=all keeps the mirror current."""
    r = gitops.git("-C", dw_source(), "fetch", "-q", "origin", timeout=300)
    if r.returncode != 0:
        print(f"could not fetch {dw_source()}, going on with what it has: {r.stderr.strip()[-200:]}", file=sys.stderr)


def cases(args) -> int:
    source = dw_source()
    (OUT / "cases").mkdir(parents=True, exist_ok=True)
    (OUT / "answers").mkdir(parents=True, exist_ok=True)
    index = []
    for repo in dr.REPOS:
        for issue in dr.closed_issues(repo, args.since):
            ks = dr.rulings(issue)
            if not ks:
                continue
            events = dr.label_events(repo, issue["number"])
            edits = dr.comment_edits(repo, issue["number"])
            for k in ks:
                when = issue["comments"][k]["createdAt"]
                commit = dr.develop_at(source, when) if repo.endswith("diffusers-workflow") else None
                case = dr.cut(issue, k, events, repo, commit, edits)
                (OUT / "cases" / f"{case['id']}.json").write_text(json.dumps(case, indent=1))
                (OUT / "answers" / f"{case['id']}.json").write_text(json.dumps(dr.answer(issue, k), indent=1))
                index.append(
                    (
                        case["id"],
                        when[:10],
                        "leaked" if case["leaked"] else "clean",
                        dr.first_line(issue["comments"][k]["body"])[:200],
                    )
                )
    index.sort()
    (OUT / "index.tsv").write_text("".join("\t".join(row) + "\n" for row in index))
    print(f"{len(index)} cases in {OUT}")
    return 0


MODELS = ("claude-fable-5-2", "claude-opus-5-5")


def _tree(repo: str, when: str, commit: str | None, work: Path) -> Path:
    """A detached checkout of the case's repo as of the ask."""
    if repo.endswith("diffusers-workflow"):
        src = dw_source()
        ref = commit or dr.develop_at(src, when)
    else:
        src = str(REPO)
        ref = subprocess.run(
            ["git", "-C", src, "rev-list", "-1", f"--before={when}", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
    path = work / (Path(src).name + "-" + (ref or "head")[:12])
    if not path.exists():
        subprocess.run(["git", "-C", src, "worktree", "add", "-q", "--detach", str(path), ref or "HEAD"], check=True)
    return path


def _drop_tree(path: Path) -> None:
    for src in (dw_source(), str(REPO)):
        subprocess.run(["git", "-C", src, "worktree", "remove", "--force", str(path)], capture_output=True)
    shutil.rmtree(path, ignore_errors=True)


def _session(model: str, effort: str, system: Path, message: str, cwd: Path) -> dict:
    argv, env, cwd, user, handed = session.as_agent(
        [
            "claude",
            "-p",
            message,
            "--model",
            model,
            "--effort",
            effort,
            "--append-system-prompt-file",
            str(system),
            "--output-format",
            "json",
            # The sibling drivers' fence: only these tools exist, no user
            # settings, hooks or plugins, no MCP, and the release key and
            # credential dirs unreadable. The case is issue text, which
            # may hold a third party's comment.
            "--tools",
            "Read,Glob,Grep",
            *session.ISOLATION_FLAGS,
            "--permission-mode",
            "dontAsk",
            "--allowedTools",
            "Read",
            "Glob",
            "Grep",
            "--disallowedTools",
            *session.RELEASE_KEY_RULES,
            "Read(~/.ssh/**)",
            "Read(~/.aws/**)",
            "Read(~/.config/gh/**)",
            "Bash",
            "Write",
            "Edit",
            "WebFetch",
            "WebSearch",
            "--strict-mcp-config",
        ],
        dict(os.environ),
        str(cwd),
        ROLE,
    )
    try:
        p = gitops.run_bounded(
            argv, cwd, 3600, env, on_timeout=lambda pgid: agent_user.kill_group(pgid, signal.SIGKILL, user)
        )
    finally:
        for h in handed:
            Path(h).unlink(missing_ok=True)
    if p.returncode == 124:  # no answer: a recorded one would keep the case from ever being replayed
        raise TimeoutError(p.stderr.strip()[-300:])
    try:
        out = json.loads(p.stdout)
    except ValueError:
        if p.returncode:  # sudo refused it, or claude never started: no answer either
            raise RuntimeError(f"the session exited {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}") from None
        out = {"result": p.stdout, "is_error": True}
    if p.returncode and out.get("is_error"):  # an auth failure, say: asked again on the next run
        raise RuntimeError(f"the session exited {p.returncode}: {str(out.get('result') or p.stderr).strip()[-300:]}")
    out["returncode"] = p.returncode
    out["stderr"] = p.stderr[-2000:]
    return out


MAX_IN_A_ROW = 3  # one case can fail for good (too long a prompt); this many is the account or the network


def run(args) -> int:
    key = json.loads((OUT / "key.json").read_text())["cases"]
    ids = list(key)[: args.limit] if args.limit else list(key)
    models = [m for m in args.models.split(",") if m]
    budget = float(os.environ.get("DELEGATE_REPLAY_BUDGET_USD") or 100)
    effort = os.environ.get("DELEGATE_EFFORT") or "high"
    spent, costs = 0.0, []
    failed, in_a_row = 0, 0
    for m in models:
        for f in (OUT / "runs" / m).glob("*.json"):
            c = json.loads(f.read_text()).get("total_cost_usd") or 0.0
            spent += c
            costs.append(c)
    core = (REPO / "agents" / "delegate" / "core.md").read_text()
    with agent_user.reading_room("delegate-replay", agent_user.user_for(ROLE)) as work:
        system = work / "system.md"
        system.write_text(core + "\n" + dr.REPLAY_INSTRUCTIONS)
        for cid in ids:
            case = json.loads((OUT / "cases" / f"{cid}.json").read_text())
            tree = None
            for m in models:
                dest = OUT / "runs" / m / f"{cid}.json"
                if dest.exists():
                    continue
                if dr.would_exceed(spent, costs, budget):
                    print(f"stopping: ${spent:.2f} spent, the next session would pass ${budget:.0f}")
                    return 0
                tree = tree or _tree(case["repo"], case["asked_before"], case.get("dw_commit"), work)
                try:
                    out = _session(m, effort, system, dr.render_case(case), tree)
                except (RuntimeError, TimeoutError) as e:  # nothing saved: asked again on the next run
                    failed, in_a_row = failed + 1, in_a_row + 1
                    print(f"{cid} {m}: no answer: {e}", file=sys.stderr)
                    if in_a_row == MAX_IN_A_ROW:
                        print(f"stopping: {in_a_row} sessions in a row gave no answer", file=sys.stderr)
                        return 1
                    continue
                in_a_row = 0
                out["answer"] = dr.parse_answer(out.get("result") or "")
                out["model"], out["case"], out["effort"] = m, cid, effort
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(json.dumps(out, indent=1))
                c = out.get("total_cost_usd") or 0.0
                spent += c
                costs.append(c)
                a = out["answer"] or {}
                print(f"{cid} {m}: {a.get('outcome', '?')}/{a.get('verdict', '?')} ${c:.2f} (total ${spent:.2f})")
            if tree:
                _drop_tree(tree)
    print(f"done: ${spent:.2f}" + (f", {failed} without an answer: run it again for those" if failed else ""))
    return 1 if failed else 0


def score(args) -> int:
    key = json.loads((OUT / "key.json").read_text())["cases"]
    lines = [
        "| Model | Answered | Verdict agreement | Pass-through recall | Pass-through precision |"
        " Cost total | Median | p90 | 10-15 rulings/day |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    detail = []
    for mdir in sorted((OUT / "runs").glob("*")):
        runs = {f.stem: json.loads(f.read_text()) for f in mdir.glob("*.json")}
        s = dr.score(key, runs)
        med = s["cost_median"] or 0.0
        lines.append(
            f"| {mdir.name} | {s['answered']}/{s['runs']} | {s['verdict_agreement_pct']}% | "
            f"{s['pass_recall_pct']}% | {s['pass_precision_pct']}% | ${s['cost_total']:.2f} | "
            f"${med:.2f} | ${s['cost_p90'] or 0:.2f} | ${10 * med:.0f}-{15 * med:.0f} |"
        )
        detail += ["", f"## {mdir.name}", ""]
        if s["unparsed"]:
            detail.append(f"No JSON answer: {', '.join(s['unparsed'])}")
        for title, ids in (
            ("Missed pass-throughs (it ruled on a call that was Don's)", s["missed_passes"]),
            ("Extra pass-throughs (it sent Don a call it could have made)", s["extra_passes"]),
            ("Verdict differs from Don's", s["verdict_disagreements"]),
        ):
            detail += [f"### {title}: {len(ids)}", ""]
            for cid in ids:
                a, k = runs[cid]["answer"], key[cid]
                detail += [
                    f"- **{cid}** ({k['kind']}). Don: {k['verdict']}, {'his call' if k['pass_through_expected'] else 'delegable'}."
                    f" {k['summary']}",
                    f"  Delegate: {a.get('outcome')}/{a.get('verdict')}, kinds {', '.join(a.get('kinds') or [])}."
                    f" {a.get('reason', '')}",
                ]
            detail.append("")
    out = Path(args.out) if args.out else OUT / "score.md"
    out.write_text("# R19 pilot replay: scores\n\n" + "\n".join(lines) + "\n" + "\n".join(detail) + "\n")
    print("\n".join(lines))
    print(f"written: {out}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="delegate-replay.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cases")
    c.add_argument("--since", default="2026-10-15")
    r = sub.add_parser("run")
    r.add_argument("--models", default=",".join(MODELS))
    r.add_argument("--limit", type=int, default=0)
    sc = sub.add_parser("score")
    sc.add_argument("--out", default="")
    args = ap.parse_args(argv)
    try:
        agent_user.adopt_recorded(REPO, lambda m: print(m, file=sys.stderr))
        agent_user.mode()
    except ValueError as e:
        print(f"delegate-replay.py: {e}", file=sys.stderr)
        return 2
    session.stop_once()  # TERM, a closed terminal or Ctrl-C: a session under way, in its own group, is stopped with it
    if args.cmd != "score":
        refresh_source()
    return {"cases": cases, "run": run, "score": score}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
