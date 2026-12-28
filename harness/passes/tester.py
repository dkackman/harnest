"""The tester's sessions (R17 plan 2; run-loop.sh's tester_pass and tester_rest).

    python3 -m harness.passes.tester tester:spec|tester:verify|tester:handoff|tester:answer <issue>
    python3 -m harness.passes.tester tester:task|tester:closures

spec: a feature's acceptance cases from its approved plan, never any code. verify: a fix, over MCP.
handoff: owner:tester with no status label, a suite-file or other harness-side edit. answer: a
question the implementer asked with status:needs-info. task: the standing task, with whatever
closures wait. closures: the wontfix and duplicate closures of its own issues, one chance each.

The session's cwd is the suite tree the driver made for it (HARNEST_SESSION_TREE), where it may add
cases; the pass leaves <last-session>.land, what the driver's landing commits them as.
"""

import json
import re
import sys
from pathlib import Path

from .. import providers, session, stream, task_dry, tickets
from ..log import ts
from . import common

ISSUE = {q: "tester" for q in ("tester:spec", "tester:verify", "tester:handoff", "tester:answer")}
WHOLE = {"tester:task": "tester-task", "tester:closures": "tester-closures"}
QUEUES = {**ISSUE, **WHOLE}
BIBLE_CAP = 12288  # agents/tester/standing-task.md: past it, it costs every later session


def _run(c, tag, kind, prompt, budget=None):
    r = c.role("tester")
    mcp = c.mcp_flags()
    env = {**c.suite_env, "DW_URL": c.url, "HARNEST_MCP_CONFIG": mcp[1]}  # the web UI runner's origin and token
    fl = [
        *mcp, "--plugin-dir", c.plugin_dir, *session.ISOLATION_FLAGS, "--tools", session.CONSUMER_TOOLS,
        *session.consumer_permission_flags(c.mcp_name, c.deny_tools),
    ]  # fmt: skip
    return common.run_agent(
        c, "tester", tag, budget or r.budget, r.provider, r.model, r.effort, kind, prompt,
        cwd=c.suite_cwd, flags=fl, env=env,
    )  # fmt: skip


def plugin_loaded(c):
    """The line naming the plugin the session loaded. An agent user's export has no .git:
    harness/plugin_export.py stamps its commit at the tree's top."""
    d = c.plugin_dir
    try:
        with open(f"{d}/.claude-plugin/plugin.json", encoding="utf-8") as f:
            ver = json.load(f).get("version")
    except (OSError, ValueError, AttributeError):
        ver = None
    sha = ""
    for up in (d, f"{d}/..", f"{d}/../.."):
        try:
            with open(f"{up}/.export-commit", encoding="utf-8") as f:
                sha = sha or f.readline().strip()
        except OSError:
            pass
    sha = sha or common.tree_git(d, "rev-parse", "--short", "HEAD")
    return (
        f"The dw plugin your session loaded (--plugin-dir): version {ver or 'unknown'} at commit {sha or 'unknown'}, "
        f"from {d}. Read its skills with the Skill tool, and their reference files under that path."
    )


def _head(c, what):
    return (
        f"Tickets are GitHub Issues on {c.ticket_repo}; use the gh CLI to read/act on them. Your role instructions for "
        f"this kind of session are in your system prompt; follow them exactly: it is {what} Then stop."
    )


def _spec(c, n):
    stages = common._gh(
        "issue", "view", str(n), "--repo", c.ticket_repo, "--json", "subIssues",
        "--jq", '.subIssues.nodes[] | "#\\(.number) \\(.title)"',
    )  # fmt: skip
    if stages is None:
        stages = f"(could not list; gh issue view {n} --json subIssues)"
    what = (
        f"a SPEC session for feature #{n} only - write its stages' acceptance cases from the approved plan. Do not "
        "verify anything and do not work the standing task."
    )
    return (
        f"{_head(c, what)}\n\nThe feature issue as of {ts()}:\n\n{common._context(c, n)}\n\n"
        "## Its stages (sub-issues), in number order\n\n" + stages.rstrip("\n") + "\n\n"
        f"## The approved plan, in full\n\n{tickets.plan_text(c.ticket_repo, n, c.owner)}"
    )


def _work(c, n, what):
    return (
        f"{_head(c, what)}\n\n{c.server_name} is running: {c.deployed} (as of {ts()}).\n{plugin_loaded(c)}\n\n"
        f"{common._as_of(c, n)}"
    )


def issue_session(c, queue, n):
    for _ in common._in_queue(common._rows(c, queue), n, queue):
        if not common.still_ready(c, n, queue):
            c.log.say(f"[tester:#{n}] no longer ready, skipping")
            continue
        kind, budget = queue.split(":")[1], None
        if kind == "spec":
            # the spec session is where a feature gets claimed (lib/classify.jq)
            if not tickets.claim_issue(c.ticket_repo, n, c.target):
                c.log.say(f"[tester:#{n}] feature held by another loop (or gh failed); skipping")
                continue
            prompt, budget = _spec(c, n), c.spec_budget
        elif kind == "verify":
            prompt = _work(c, n, f"a VERIFY session for issue #{n} only. Do not work the standing task.")
        elif kind == "handoff":
            prompt = _work(
                c,
                n,
                f"a HANDOFF session for issue #{n} only - not a verify, nothing to run over MCP. Do not work the "
                "standing task.",
            )
        else:
            prompt = _work(
                c,
                n,
                f"an ANSWER session for issue #{n} only - the implementer asked a question via status:needs-info. Do "
                f"not work the standing task. The bible, if you need it, is `{c.repo}/qa-bible.md` (an absolute path; "
                "it is not in your working directory).",
            )
        _run(c, f"#{n}", kind, prompt, budget)


# --- the closures ledger and the standing task --------------------------------


def _seen(c):
    return c.logs / f"closures-seen{c.sfx}"


def pending_closures(c):
    """Closed wontfix or duplicate, still owner:tester, and not in the ledger. Each loop answers
    those of issues it held: another server's only its claimed ones, lem's every other."""
    mine, found = f"target:{c.target}", set()
    unclaimed = "true" if c.target == "lem" else "false"
    for label in ("wontfix", "duplicate"):
        out = common._gh(
            "issue", "list", "--repo", c.ticket_repo, "--state", "closed", "--label", "owner:tester", "--label", label,
            "--limit", "500", "--json", "number,labels", "--jq",
            f'.[] | select([.labels[].name | select(startswith("target:"))] as $c '
            f'| ($c | index("{mine}")) != null or ({unclaimed} and ($c | length) == 0)) | .number',
        )  # fmt: skip
        found |= {int(x) for x in (out or "").split()}
    only = set(re.split(r"[ ,]+", (c.env.get("ONLY_ISSUES") or "").strip(" ,"))) - {""}
    if only:
        found = {n for n in found if str(n) in only}
    try:
        seen = set(_seen(c).read_text().split())
    except OSError:
        seen = set()
    return sorted(n for n in found if str(n) not in seen)


def mark_closures_seen(c, closures):
    if closures:
        with open(_seen(c), "a", encoding="utf-8") as f:
            f.write("".join(f"{n}\n" for n in closures))


def closures(c):
    pending = pending_closures(c)
    if not pending:
        return
    names = "".join(f"#{n} " for n in pending)
    what = (
        f"a CLOSURES session for {names}only - each was closed wontfix or duplicate with owner:tester; accept, or "
        "reopen once with materially new evidence. Do not work the standing task and do not verify anything."
    )
    if _run(c, "closures", "closures", _head(c, what)):
        mark_closures_seen(c, pending)  # one chance each: a cut-off session may not have reached them


def _suites(c):
    """What the suite files hold, end to end: one that can't be read adds nothing, as bash's cat had it."""
    texts = []
    for f in sorted(Path(c.suite_cwd).glob("regression-suite-*.md")):
        try:
            texts.append(f.read_bytes())
        except OSError:
            continue
    return b"".join(texts)


def task(c):
    pending = pending_closures(c)
    # a release freeze holds discovery too: it files new issues (R14)
    freeze = common.release_freeze(c)
    if freeze:
        c.log.say(common.freeze_hold_line(freeze, "tester:task"))
    if c.sfx:
        c.log.say("[tester:task] standing task: lem only (its bible and fixtures are lem's)")
    if freeze or c.sfx:
        return
    before = _suites(c)
    names = "".join(f"#{n} " for n in pending) or "none pending"
    bible = c.repo / "qa-bible.md"
    what = (
        f"a TASK session — first respond to the wontfix/duplicate closures you own ({names}), then advance the "
        "standing task by one step, filing tickets for anything you hit. Do not re-verify fixed-pending-verify issues "
        "here; those get their own sessions."
    )
    ok = _run(
        c, "task", "task",
        f"{_head(c, what)}\n\n{plugin_loaded(c)}\n\nYour bible is `{bible}`: read and save it at that absolute path, not "
        "in your working directory, which may be a temporary suite tree that a bible kept there would not outlive.",
    )  # fmt: skip
    if ok:
        mark_closures_seen(c, pending)
        filed = re.search(r"^> Bash .*gh .*issue create", c.last.read_text(errors="replace"), re.M)
        task_dry.note(str(c.logs), c.dry_rounds, c.dry_max, bool(filed) or _suites(c) != before, c.log.say)
    if bible.is_file() and bible.stat().st_size > BIBLE_CAP:
        c.log.say(f"[audit] WARNING: qa-bible.md is {bible.stat().st_size} bytes, over its 12 KB ({BIBLE_CAP}) cap")


# --- the item -----------------------------------------------------------------


def land_note(c, msg, role, kind=""):
    """What the driver's landing commits the session's suite edits as: <last-session>.land."""
    r = c.role(role)
    model = stream.resolved_model(str(c.logs / f"{role}{c.sfx}{c.tag}.jsonl"), r.model)
    name, email = providers.co_author_for(r.provider, model)
    with open(f"{c.last}.land", "w", encoding="utf-8") as f:
        json.dump({"msg": msg, "kind": kind, "name": name, "email": email}, f, indent=2, ensure_ascii=False)
        f.write("\n")


def run_item(queue, n, c):
    if queue in ISSUE:
        issue_session(c, queue, n)
    else:
        (task if queue == "tester:task" else closures)(c)
    land_note(c, f"regression: tester added case ({f'#{n}' if n is not None else WHOLE[queue]})", "tester")


def main(argv=None):
    return common.item_main(QUEUES, "tester", run_item, argv, roles=("tester",), whole=WHOLE)


if __name__ == "__main__":
    sys.exit(main())
