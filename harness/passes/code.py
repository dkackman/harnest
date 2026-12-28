"""The code passes in Python (R17 1b): triage, fix, build and close-out.

    python3 -m harness.passes.code implementer:fix|lead:build|lead:closeout <issue>

One item for one issue, as the loop driver (harness/drivers/loop.py) starts
it: a port of `lib/run-item.sh implementer|lead <queue> <issue>`, i.e. of
run-loop.sh's implementer_pass and lead_pass in item mode (HARNEST_ITEM=1,
ONLY_ISSUES=<issue> matched exactly, HARNEST_ITEM_QUEUE=<queue>), with the
run_agent, set_base_commit and arch_review_after they call. The prompts are
the bash's, byte for byte (tests/py/test_passes_code.py, Parity), and so are
the log lines, the park comments and the session's flags and environment.

How item mode runs triage: the board hands a stranded issue out as an
`implementer:fix` item (harness/board.py), and item_queue_allows lets that
item read its issue's `stranded` row. Its queue then holds at most the one
issue, so the "two or more wait" triage never fires in an item: triage runs
exactly when the issue is stranded (and this loop unstrands it,
stranded_here), with no fix after it. A ready issue gets its fix alone.

It reads the environment lib/run-item.sh gets from Loop.env_for (DW_TARGET
and DW_URL name the item's verify server, Loop.verify_env, which its claim
takes; SOURCE_DIR, DEPLOYED_HEAD, HARNEST_DW_FROZEN, HARNEST_LAST_SESSION
and every role knob) plus HARNEST_CODE_TREE, the session's cwd when set
(else SOURCE_DIR), and HARNEST_BASE_COMMIT, which stands for set_base_commit
when the driver passes it: the driver has then fetched origin/develop and run
ensure_arch_tools (harness/arch_tools.py) under its git lock, so the pass
fetches into no shared ref and installs nothing.

Exit 0 when a session ran or nothing was ready, 1 when it could not start
(a bad call, a bad knob) or on a driver error, as run-item.sh.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

from .. import agent_user, board, deploy, session, tickets  # noqa: F401 - deploy and session: the tests' seams
from ..arch_tools import ensure_arch_tools
from ..gitops import git
from ..log import ts
from . import common, housekeeping, reviewer
from .common import (  # noqa: F401 - Ctx and IMPLEMENTER_TOOLS: this module's own names for its callers
    IMPLEMENTER_TOOLS,
    Ctx,
    _context,
    _context_raw,
    _ctx,
    _gh,
    _in_queue,
    _invalidate,
    _labels,
    _rows,
    _ticket_head,
    claimed_here,
    shared_passes_here,
    still_ready,
)

PASS_OF = {"implementer:fix": "implementer", "lead:build": "lead", "lead:closeout": "lead"}
PASS_KINDS = frozenset(PASS_OF)  # the sessions that may hand off code
STRANDED = "stranded"


# --- the board and the session ------------------------------------------------


def stranded_here(c, n):
    """Whether this loop unstrands #n: a claimed one is its holder's (lem's
    when both claim it), an unclaimed one the shared passes' loop's."""
    labels = _labels(c, n)
    if labels is None:
        return False
    claims = [x[len("target:") :] for x in labels if x.startswith("target:")]
    if not claims:
        return shared_passes_here(c)
    holder = "lem" if "lem" in claims else claims[0]
    return holder == c.target


def run_agent(c, role, tag, budget, provider, model, effort, kind, prompt):
    """common.run_agent as a code session, then the architecture review check."""
    ok = common.run_agent(
        c, role, tag, budget, provider, model, effort, kind, prompt, cwd=c.cwd, flags=c.implementer_flags()
    )
    if ok is not None and tag.startswith("#") and f"{role}:{kind}" in PASS_KINDS:
        for after in (arch_review_after, ui_review_after):
            after(int(tag[1:]), c.base_commit or "", c.cwd, repo=c.ticket_repo, say=c.log.say)
    return ok


# --- develop, before and after ------------------------------------------------


def _git_out(*args):
    p = subprocess.run(["git", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.stdout.strip() if p.returncode == 0 else ""


def set_base_commit(c):
    """set_base_commit: HARNEST_BASE_COMMIT is origin/develop as of now, for
    the hand-off gate (guard.py), unless the driver passed one; then the
    ratchet's tools, between sessions."""
    if c.env.get("HARNEST_BASE_COMMIT"):
        c.base_commit = c.env["HARNEST_BASE_COMMIT"]
        return
    if agent_user.mode() == "all":
        # SOURCE_DIR is the agent's clone: no fetch, pip or python of ours there (R18 stage 2)
        raise RuntimeError("AGENT_USERS=all: the loop must set HARNEST_BASE_COMMIT (the base comes from the mirror)")
    subprocess.run(["git", "-C", c.source_dir, "fetch", "-q", "origin", "develop"], capture_output=True)
    c.base_commit = _git_out("-C", c.source_dir, "rev-parse", "-q", "--verify", "origin/develop")
    if not c.base_commit:
        c.log.say(
            "[loop] WARNING: could not read origin/develop; the hand-off gate skips its tests-vs-base check this session"
        )
    ensure_arch_tools(c.source_dir, c.log)


def develop_head(n, source_dir, say, what):
    """origin/develop's commit as it is now, or None (said why, naming <what> goes without).
    <source_dir> is the session's checkout; at AGENT_USERS=all Don's mirror is read instead."""
    # develop's head into this checkout's own FETCH_HEAD (per worktree), never into the
    # refs/remotes the code trees share with SOURCE_DIR: the driver serializes every fetch
    # that writes those, and this runs beside other code items (R17 1b)
    # bounded, never prompting (gitops.git with a timeout: BatchMode ssh, GIT_TERMINAL_PROMPT=0)
    ref = None
    if agent_user.mode() == "all":
        if not os.environ.get("HARNEST_DW_MIRROR"):
            raise RuntimeError("AGENT_USERS=all: the loop must set HARNEST_DW_MIRROR (decisions read the mirror)")
        source_dir = os.environ["HARNEST_DW_MIRROR"]
        # the mirror's FETCH_HEAD is shared by every fetch the driver makes there, and another
        # one can rewrite it between this fetch and the read: a private ref per issue instead
        ref = f"refs/harnest/arch-{n}"
        spec = ["--refmap=", "origin", f"+refs/heads/develop:{ref}"]
    else:
        spec = ["--refmap=", "origin", "develop"]
    f = git("-C", source_dir, "fetch", "-q", "--no-auto-gc", *spec, timeout=120)
    if f.returncode != 0:  # FETCH_HEAD would be an earlier fetch's: no guess
        say(
            f"[reviewer:#{n}] WARNING: could not fetch origin/develop in {source_dir} "
            f"({f.stderr.strip()[-200:]}); no {what} for this hand-off"
        )
        return None
    head = _git_out("-C", source_dir, "rev-parse", "-q", "--verify", f"{ref or 'FETCH_HEAD'}^{{commit}}")
    if ref:
        git("-C", source_dir, "update-ref", "-d", ref, timeout=60)
    if not head:
        say(
            f"[reviewer:#{n}] WARNING: origin/develop read empty after a good fetch in {source_dir}; "
            f"no {what} for this hand-off"
        )
        return None
    return head


def arch_review_after(n, base, source_dir, repo=None, say=print):
    """After a session that may hand off code: when #n is now handed off and
    develop moved under dw/ or dw_mcp/ since <base>, queue the architecture
    review ahead of the verify (the arch-review label and a marker comment
    naming the range, which the reviewer reads back). <source_dir> is the
    checkout the session worked in: its code tree when the driver made one. At
    AGENT_USERS=all that tree is the agent's, so the fetch and the reads are made in
    Don's mirror, HARNEST_DW_MIRROR (R18 stage 2); below `all` the tree, as before."""
    repo = repo or os.environ.get("TICKET_REPO") or "dkackman/diffusers-workflow"
    if not base:
        return
    out = _gh("issue", "view", str(n), "--repo", repo, "--json", "labels", "--jq", '[.labels[].name] | join(",")')
    if out is None:
        return
    labels = "," + out.strip() + ","
    if ",status:fixed-pending-verify," not in labels or ",arch-review," in labels:
        return
    head = develop_head(n, source_dir, say, "architecture review check")
    if not head:
        return
    if agent_user.mode() == "all":
        source_dir = os.environ["HARNEST_DW_MIRROR"]
    if head == base:
        return
    files = _git_out("-C", source_dir, "diff", "--name-only", base, head, "--", "dw", "dw_mcp")
    if not files:
        return
    say(
        f"[reviewer:#{n}] hand-off changed dw/ or dw_mcp/ ({base[:10]}..{head[:10]}): architecture review before the tester"
    )
    lines = files.split("\n")
    shown = " ".join(lines[:8]) + (" " if len(lines) > 8 else "")
    body = (
        f"<!-- harnest:arch-review {base} {head} -->\n"
        f"Architecture review queued by the loop driver: this hand-off changed `dw/` or `dw_mcp/` on `develop` "
        f"(`{base[:10]}..{head[:10]}`: {shown}). The reviewer checks it against `docs/ARCHITECTURE.md` before the "
        "tester verifies."
    )
    if (
        _gh("issue", "edit", str(n), "--repo", repo, "--add-label", "arch-review") is None
        or _gh("issue", "comment", str(n), "--repo", repo, "--body", body) is None
    ):
        say(f"[reviewer:#{n}] could not queue the architecture review (gh failed); the tester verifies it unreviewed")
    target = os.environ.get("DW_TARGET") or "lem"
    try:
        os.unlink(board.REPO / "logs" / f".snapshot{'' if target == 'lem' else '.' + target}.json")
    except OSError:
        pass


def ui_review_after(n, base, source_dir, repo, say=print):
    """After a session that may land code: when #n's ticket asks for the UI review (the ui-review
    label, never added here) and #n is now handed off, or a commit naming it landed ahead of that, a
    marker comment names the range on develop it was built over, for the reviewer's diff and the
    check's before side (R20)."""
    out = _gh("issue", "view", str(n), "--repo", repo, "--json", "labels", "--jq", "[.labels[].name]") if base else None
    labels = set(json.loads(out)) if out else set()
    if "ui-review" not in labels:
        return
    head = develop_head(n, source_dir, say, "UI review range")
    if not head or head == base:
        return
    if agent_user.mode() == "all":
        source_dir = os.environ["HARNEST_DW_MIRROR"]
    landed = ("log", "-1", "--format=%h", "-E", f"--grep=#{n}([^0-9]|$)", f"{base}..{head}", "--", "ui")
    if "status:fixed-pending-verify" not in labels and not _git_out("-C", source_dir, *landed):
        return
    body = (
        f"<!-- harnest:ui-review {base} {head} -->\n"
        f"The UI review's range, from the loop driver: `{base[:10]}..{head[:10]}` on `develop`. The driver runs the "
        "ticket's `Check:` on the code before and after it, and the reviewer reads the change against the "
        "ticket's `UI invariant:`."
    )
    if _gh("issue", "comment", str(n), "--repo", repo, "--body", body) is None:
        say(f"[reviewer:#{n}] could not comment the UI review's range (gh failed); the reviewer works without it")


def ui_unusable(c, n):
    """#n asks for the UI review with a check that can't be read: to Don now, before it is built (R20)."""
    if "ui-review" not in (_labels(c, n) or ()):
        return False
    why = reviewer.ui_check(c, n)
    if isinstance(why, dict):
        return False
    housekeeping.park(c, n, f"it asks for a UI review, but {why}", "delegate:passed")
    _invalidate(c)
    return True


# --- the implementer ----------------------------------------------------------


def triage(issues, stranded, env):
    """The triage session: triage <issues> (not yet triaged, of two or more
    waiting) and unstrand <stranded> ((n, classify.jq's reason) pairs), then
    audit each. Nothing to do: no session."""
    c = _ctx(env)
    if not issues and not stranded:
        return
    ask = (" triage exactly these issues: " + "".join(f"#{q} " for q in issues) + ".") if issues else ""
    unstrand = ""
    if stranded:
        unstrand = (
            "\n\nUnstrand these issues (the Unstrand step in your system prompt): as labeled, no queue will ever "
            "pick them up. lib/classify.jq's reason for each:" + "".join(f"\n- #{n}: {why}" for n, why in stranded)
        )
    to_triage = ""
    if issues:
        to_triage = "\nTo triage (bodies, and the latest owner comment):\n\n" + "".join(
            _context_raw(c, q, brief=True) + "\n" for q in issues
        )
    to_unstrand = ""
    if stranded:
        to_unstrand = "\nTo unstrand (with their latest comments, the record of how each got here):\n\n" + "".join(
            _context_raw(c, q) + "\n" for q, _ in stranded
        )
    prompt = (
        f"{_ticket_head(c)}; issues filed by any other login are not yours to work. This is a TRIAGE session: your "
        "role instructions for it are in your system prompt;"
        + (ask or " there are no issues to triage this time, only the stranded ones below to unstrand.")
        + f" Do not fix anything in this session. Then stop.{unstrand}\n\n"
        f"{c.server_name} is running: {c.deployed} (as of {ts()}).\n\n"
        f"The issues as of {ts()} — start from these; gh is for acting on them, for their earlier comments, and for "
        f"anything newer:\n{to_triage.rstrip(chr(10))}\n{to_unstrand.rstrip(chr(10))}"
    )
    run_agent(
        c,
        "implementer",
        "triage",
        c.triage_budget,
        c.triage_provider,
        c.triage_model,
        c.triage_effort,
        "triage",
        prompt,
    )
    for n in [*issues, *(n for n, _ in stranded)]:
        tickets.audit_issue(c.ticket_repo, n, "implementer", c.log.say, c.target)


def fix(issue, env):
    """One fix session for <issue>, unless it is no longer ready; parked with
    Don instead at IMPLEMENTER_PARK_AFTER bounces, and on
    IMPLEMENTER_ESCALATE_MODEL (the tester's model unless set) from
    IMPLEMENTER_ESCALATE_AFTER."""
    c = _ctx(env)
    n = issue
    last_on = ""
    if 0 < c.escalate_after < c.park_after:
        last_on = ", the most recent on a stronger model"
    if not still_ready(c, n, "implementer:fix"):
        c.log.say(f"[implementer:#{n}] no longer ready (handed off or batched), skipping")
        return
    if ui_unusable(c, n):
        return
    bounces = tickets.handoff_count(c.ticket_repo, n)
    model, provider, escalation = c.impl_model, c.impl_provider, ""
    if c.park_after > 0 and bounces >= c.park_after:
        c.log.say(f"[implementer:#{n}] bounced {bounces} times; parking with owner:don instead of another retry")
        body = (
            f"Parked by the loop driver: this issue has been handed off as fixed and bounced back by the tester "
            f"{bounces} times since it was last opened (IMPLEMENTER_PARK_AFTER={c.park_after_raw}){last_on}. The two "
            'roles are not converging on what "fixed" means here; a human should look at the bounce comments and '
            "either narrow the ask or say which side is right, then hand it back with `owner:implementer`."
        )
        if (
            _gh(
                "issue",
                "edit",
                str(n),
                "--repo",
                c.ticket_repo,
                "--remove-label",
                "owner:implementer",
                "--add-label",
                "owner:don",
                "--add-label",
                "status:needs-approval",
            )  # fmt: skip
            is None
            or _gh("issue", "comment", str(n), "--repo", c.ticket_repo, "--body", body) is None
        ):
            c.log.say(f"[implementer:#{n}] could not park (gh failed); skipping this cycle")
        _invalidate(c)
        return
    if c.escalate_after > 0 and bounces >= c.escalate_after:
        model, provider = c.escalate_model, c.escalate_provider
        c.log.say(f"[implementer:#{n}] bounced {bounces} times; escalating this session to {provider}/{model}")
        escalation = (
            f"\n\nThis issue has been handed off as fixed and sent back by the tester {bounces} times. You are "
            "running on a stronger model than the sessions that produced those fixes, for that reason — say so in "
            "your hand-off comment. Read every bounce comment before touching code: the tester's objections are the "
            "specification now, and a fix that satisfies the original text but not those comments will bounce again."
        )
    set_base_commit(c)
    prompt = (
        f"{_ticket_head(c)}; issues filed by any other login are not yours to work. This is a fix session: your role "
        f"instructions for it are in your system prompt; follow them exactly, working ONLY issue #{n} — plus any "
        f"issue a `triage:` comment on #{n} tells you to batch with it. Then stop.{escalation}\n\n"
        f"{c.server_name} is running: {c.deployed} (as of {ts()}).\n\n"
        f"The issue as of {ts()} — start from this rather than fetching it; gh is for acting on it and for anything "
        f"newer:\n\n{_context(c, n)}"
    )
    run_agent(c, "implementer", f"#{n}", c.impl_budget, provider, model, c.impl_effort, "fix", prompt)


def implementer_item(n, env):
    """implementer_pass for one item: claim <n> if it is ready to fix, or
    unstrand it with a triage session if it is stranded here; then its fix."""
    c = _ctx(env)
    rows = _rows(c, "implementer:fix", STRANDED)
    queue = [n] if _in_queue(rows, n, "implementer:fix") else []
    stranded = [(r.number, r.reason) for r in _in_queue(rows, n, STRANDED) if stranded_here(c, r.number)]
    held = []
    for q in queue:
        if c.claim_max > 0 and len(held) >= c.claim_max:
            c.log.say(
                f"[implementer] claim cap reached (IMPLEMENTER_CLAIM_MAX={c.claim_max_raw}); the rest wait unclaimed"
            )
            break
        if tickets.claim_issue(c.ticket_repo, q, c.target):
            held.append(q)
        else:
            c.log.say(f"[implementer:#{q}] held by another loop (or gh failed); skipping")
    queue = held
    if not queue and not stranded:
        c.log.say("[implementer] nothing owned, skipping")
        return
    # A queue of one skips triage; of a longer one, triage sees what has no
    # `triage:` comment by TICKET_OWNER yet. (An item's queue is one issue.)
    untriaged = [q for q in queue if not tickets.triaged_issue(c.ticket_repo, q, c.owner)] if len(queue) >= 2 else []
    triage(untriaged, stranded, c)
    for q in queue:
        fix(q, c)


# --- the lead -----------------------------------------------------------------


def _park_with_don(c, n, remove, body, fail_line, *extra_labels):
    if (
        _gh(
            "issue",
            "edit",
            str(n),
            "--repo",
            c.ticket_repo,
            "--remove-label",
            remove,
            "--add-label",
            "owner:don",
            *[w for x in extra_labels for w in ("--add-label", x)],
        )  # fmt: skip
        is None
        or _gh("issue", "comment", str(n), "--repo", c.ticket_repo, "--body", body) is None
    ):
        c.log.say(fail_line)
    _invalidate(c)


def build(stage, parent, env):
    """One build session for <stage> of feature <parent>: parked with Don at
    IMPLEMENTER_PARK_AFTER bounces; the feature claimed whole first (a stage
    Don sent here builds on its own claim)."""
    c = _ctx(env)
    n = stage
    bounces = tickets.handoff_count(c.ticket_repo, n)
    if c.park_after > 0 and bounces >= c.park_after:
        c.log.say(f"[lead:#{n}] stage bounced {bounces} times; parking with owner:don")
        _park_with_don(
            c,
            n,
            "owner:lead",
            f"Parked by the loop driver: this stage of #{parent} has been handed off and bounced back by the tester "
            f"{bounces} times since it was last opened (IMPLEMENTER_PARK_AFTER={c.park_after_raw}). The lead and the "
            "tester's acceptance cases are not converging; a human should read the bounce comments and either amend "
            f"the plan (a new version on #{parent}) or say which side is right, then hand it back with `owner:lead`.",
            f"[lead:#{n}] could not park (gh failed)",
            "status:needs-approval",
        )
        return
    if not claimed_here(c, n) and not (
        parent is not None
        and tickets.claim_issue(c.ticket_repo, parent, c.target)
        and tickets.claim_issue(c.ticket_repo, n, c.target)
    ):
        c.log.say(
            f"[lead:#{n}] feature #{'-' if parent is None else parent} held by another loop (or gh failed); skipping"
        )
        return
    if ui_unusable(c, n):
        return
    set_base_commit(c)
    sent_back = (
        f" This stage has been handed off and sent back {bounces} time(s): read every bounce comment before touching code."
        if bounces > 0
        else ""
    )
    prompt = (
        f"{_ticket_head(c)}. This is a BUILD session for stage #{n} of feature #{parent} only: your role instructions "
        f'for it are in your system prompt. Run code-writing subagents on model "{c.lead_worker}" unless the stage '
        f"says otherwise.{sent_back} Then stop.\n\n"
        f"{c.server_name} is running: {c.deployed} (as of {ts()}).\n\n"
        f"The stage issue as of {ts()}:\n\n{_context(c, n)}\n\n"
        f"## The approved plan on #{parent}, in full\n\n{tickets.plan_text(c.ticket_repo, parent, c.owner)}"
    )
    run_agent(c, "lead", f"#{n}", c.stage_budget, c.lead_provider, c.lead_model, c.lead_effort, "build", prompt)


def closeout(n, env):
    """One close-out session for feature <n>, unless it is no longer ready;
    parked with Don once it has failed its final check IMPLEMENTER_PARK_AFTER
    times."""
    c = _ctx(env)
    if not still_ready(c, n, "lead:closeout"):
        c.log.say(f"[lead:#{n}] no longer ready, skipping")
        return
    bounces = tickets.handoff_count(c.ticket_repo, n)
    if c.park_after > 0 and bounces >= c.park_after:
        c.log.say(f"[lead:#{n}] feature failed its final check {bounces} times; parking with owner:don")
        _park_with_don(
            c,
            n,
            "owner:lead",
            f"Parked by the loop driver: this feature has been handed to the tester for its final check and failed it "
            f"{bounces} times (IMPLEMENTER_PARK_AFTER={c.park_after_raw}). A human should read the bounce comments and "
            "decide.",
            f"[lead:#{n}] could not park (gh failed)",
            "status:needs-approval",
        )
        return
    if not tickets.claim_issue(c.ticket_repo, n, c.target):
        c.log.say(f"[lead:#{n}] held by another loop (or gh failed); skipping")
        return
    set_base_commit(c)
    prompt = (
        f"{_ticket_head(c)}. This is a CLOSE-OUT session for feature #{n} only: your role instructions for it are in "
        "your system prompt. Its labels say which close-out it is (wontfix: declined; otherwise every stage is "
        f"closed). Then stop.\n\nThe issue as of {ts()}:\n\n{_context(c, n)}\n\n"
        f"## The plan on #{n}, in full\n\n{tickets.plan_text(c.ticket_repo, n, c.owner)}"
    )
    run_agent(c, "lead", f"#{n}", c.closeout_budget, c.lead_provider, c.lead_model, c.lead_effort, "closeout", prompt)


def lead_item(queue, n, env):
    """lead_pass for one item: <n>'s build (or, during dw's stabilization
    freeze, its feature parked with Don), or its close-out."""
    c = _ctx(env)
    rows = _rows(c, queue) if queue == "lead:build" else None
    if c.frozen != "0":
        c.log.say("[lead] skipping builds: dw stabilization freeze (docs/stabilization/FREEZE on develop)")
    if queue == "lead:build":
        parked = set()
        for r in _in_queue(rows, n, "lead:build"):
            parent = r.parent
            if c.frozen != "0":
                if parent in parked:
                    continue
                parked.add(parent)
                p = "-" if parent is None else parent
                c.log.say(f"[lead:#{p}] parking for the stabilization freeze (stage #{n} was ready to build)")
                _park_with_don(
                    c,
                    p,
                    "owner:lead",
                    "Paused by the loop driver for dw's stabilization freeze (`docs/stabilization/FREEZE` is on "
                    "`develop`; see `docs/stabilization/ROADMAP.md`): no stage builds while it holds. Stage "
                    f"#{n} was next. When the freeze lifts the loop hands this back to `owner:lead` itself, and the "
                    "build resumes where it stopped.",
                    f"[lead:#{p}] could not park (gh failed)",
                    "stabilization",
                )
                continue
            if c.stages_per_cycle <= 0:  # LEAD_STAGES_PER_CYCLE: an item builds one stage at most
                break
            build(n, parent, c)
        return
    rows = _rows(c, queue)
    if _in_queue(rows, n, "lead:closeout"):
        closeout(n, c)


def run_item(queue, n, env):
    c = _ctx(env)
    if queue == "implementer:fix":
        implementer_item(n, c)
    else:
        lead_item(queue, n, c)


def main(argv=None):
    return common.item_main(PASS_OF, "code", run_item, argv)


if __name__ == "__main__":
    sys.exit(main())
