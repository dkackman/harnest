#!/usr/bin/env python3
"""PreToolUse guard for the unattended roles (HARNESS-ROADMAP.md R3).

Shell assumption: the agents' Bash tool runs $SHELL (zsh on this machine); bash-3.2's
`$(cat <<'EOF' ... )` ending at the first `)`, and word splitting of an unquoted $VAR,
are not modelled.

    python3 guard.py implementer|lead|consumer|curator|reviewer   (hook input JSON on stdin)

Turns ticket-protocol invariants that used to live only in prompt text, and
were audited after the fact by audit_issue, into refusals at the moment of
the call. A refusal is exit 2 with the reason on stderr, which Claude Code
hands back to the agent as the tool result, so the agent can correct the
call instead of the loop finding the damage a cycle later.

implementer:
  - no `gh issue close` unless --reason "not planned" (gh's default reason
    is completed, and only the tester closes as completed)
  - no `status:verified` label
  - no removing `owner:don`, nor `status:needs-approval` while `owner:don`
    is on the issue (a human's park; once Don swaps the owner away, a
    leftover status is stale and may be cleared, which asks GitHub)
  - adding an `owner:*` label must remove one in the same call (exactly
    one owner at a time), unless GitHub says the issue has none: triage's
    unstrand step gives a stranded issue its first owner (asks GitHub)
  - no push to master, no force push, no branch deletion on origin (every role, since
    round 5; listed here because the implementer is who pushes)
  - hand-off gate: adding `status:fixed-pending-verify` needs a clean tree,
    ruff clean on the changed files, the UI's check/lint/test passing when
    ui/ changed, no Playwright e2e failure that isn't also failing on the
    base when ui/ changed (harnest#298), and no pytest failure that isn't also failing on
    HARNEST_BASE_COMMIT (see handoff_gate); the same gate on any push that
    updates develop, on the pushed commit, against the origin/develop it lands on
  - dw's architecture, at a hand-off and at any push of develop, on the
    work's own commits (three dots from origin/develop). See arch_gate.
    Each switch is a file on origin/develop, read by lib/:
    - the hot zone (hot-zone.txt, FREEZE or not): no change to a listed
      path, and no label lifts it; the one exception is baseline.json in
      a waived ratchet rise
    - the metrics ratchet (scripts/arch_metrics.py, only while FREEZE is
      there too): no metric worse than at the merge base. Fails closed when the script can't run. Waived
      only by `arch-approved` with matching paperwork: the same commits
      raise baseline.json by exactly what rose, in a commit that names the
      rise and why (arch_ratchet.waiver_problems)
    - the stabilization freeze (FREEZE): no new file under dw/, dw_mcp/,
      workflows/, prompts/ or plugins/ unless the issue carries
      `arch-approved` (a push checks this only when the driver gave the
      session an issue, HARNEST_ISSUE)
    Also any `gh pr merge`, or `gh api` call to a PR's merge endpoint, into
    develop (or whose base can't be read) while any of the three is on: a
    merge there never shows up as a push. See pr_merge_base
lead (the feature lead's design and decompose sessions, via `guard_settings lead` in providers.sh; its
build and close-out sessions commit and push, so they run with
implementer.json and get the implementer's rules, push checks and
hand-off gate):
  - the implementer's issue rules above (no completed close, no
    status:verified, no lifting a park, one owner at a time)
every role:
  - no adding `status:plan-approved`: approving a feature plan is Don's
    (roadmap R11), so no agent can approve the plan it wrote. The one
    exception is Don's escalation delegate (R19, role `delegate`), right
    after its own ruling on that issue and never on a taste or trust kind
  - the delegate: `gh issue` view/list anywhere, comment/edit only on
    HARNEST_ISSUE with --repo HARNEST_TICKET_REPO, no close/reopen/create/
    delete/transfer, no status:verified; it may lift owner:don /
    status:needs-approval only right after its own ruling (delegate_ruling)
  - no adding or removing `release` or `release-blocker`: a freeze, and
    what moves during one, are Don's (roadmap R14)
  - no adding `bench-approved`: it approves a change to the tester bench's
    case set, a human decision (harnest#438)
  - no `gh label create/edit/delete/clone`: a label can be made or renamed
    into bench-approved, release, arch-approved or status:plan-approved, so
    label writes are Don's (`gh label list` stays allowed)
  - no `gh alias set/import/delete`: an alias can wrap `issue edit
    --add-label bench-approved` (or status:plan-approved) and the guard never
    sees the expansion (`gh alias list` stays allowed)
  - no gh command but a built-in (GH_BUILTINS): an alias or extension written
    straight into gh's config or data dir expands out of sight; no `gh
    extension` but list/search; no shell line naming ~/.config/gh or
    ~/.local/share/gh or assigning GH_CONFIG_DIR, no HOME/XDG_CONFIG_HOME/
    XDG_DATA_HOME change on a gh line, no Edit/Write into those dirs
    (harnest#453; name matching, until R18 gives code roles their own user)
  - removing `status:plan-approved` only in the plain form, `gh issue edit
    <n> [--repo R] --remove-label status:plan-approved` and nothing else:
    implementer.json allowlists that withdrawal past the classifier, and
    its wildcard must not carry other edits with it
  - no adding `arch-approved` (edit or create): it waives a freeze's
    new-surface refusal, a ratchet rise, and an architecture review's
    blocking finding, all Don's calls
  - no adding `arch-review`, and no removing it except by the reviewer: the
    driver adds it to queue an architecture review of a hand-off that
    changed dw/ or dw_mcp/, and the reviewer's verdict removes it
  - no `security` label on an issue: a security finding goes to a private
    draft advisory (scripts/file-advisory.sh), never the public tracker,
    where it would publish the exploit path (roadmap R14 item 3)
  - no issue text carrying a release marker (`harnest:release-gate`, or a
    waiver, `harnest:release-waive`): run-release.sh records a gate's result
    and Don's waivers that way on the release issue, and every agent posts
    as Don's login, so an agent's copy would read as a gate that passed
implementer and lead, further (spec B.1/B.5/B.6):
  - nothing under the harness root's contract/ (R6, "Keeping the asymmetry" in
    contract/README.md): no Edit/Write there, and no Bash line naming it
    ($HARNEST_ROOT/contract, or the root's path); a case asserts what the tester saw
  - a comment or issue body (--body-file, -F, gh api -f body=@file, --input)
    from stdin or a file missing or unreadable at call time: the guard cannot
    check a marker it cannot read
  - `gh` or `git push` as a later bare word of another command (`watch gh
    issue ...`); a gh api write's endpoint outside [A-Za-z0-9_./-]; the PR
    merge endpoint with any method but PUT
every role: `env -S`/`--split-string` is expanded, and its command held to every rule
every role: a command word built at run time ($G""h, "g"h, ${G}h, `...`, $(...)) is
  refused; a plain $VAR or $VAR/literal/path passes only when VAR is set to a plain
  literal earlier on the line in the same shell and nowhere set another way, or names
  an interpreter (PY, PYTHON, VENV, V), which may be set no other way; a zsh glob
  qualifier (a `(` glued to a word) on any line, backtick text included. Both read
  a heredoc body as commands unless it is provably data: no shell, $VAR or
  runner-plus-shell command word on the header's line, no open <( >( =( before
  the header, no exec N<<, no pipe after the header except to a plain filter,
  and a header read the way bash reads it (command_text). A literal a command
  word may come from is a path of word, dot, slash, plus and dash characters whose
  basename is no shell or runner.
  Every reader sees gh, git, the shells, env and xargs lower-cased (fold_case):
  APFS runs GH and Git as the same binaries
curator (suite review sessions, via `guard_settings curator`):
  - no removing `owner:don` (Don's hand-back is his to make)
  - the one-owner rule is not applied: harness-repo issues carry no owner
    label, so escalating one is a bare --add-label owner:don
reviewer (docs review sessions, via `guard_settings reviewer`):
  - may close as completed with no `mcp__dw__` call: it verifies a fix
    that changed only files the server and plugin don't serve, by reading
    them, so there is no MCP call to make
  - never adds `status:verified`: that label claims an MCP check, and a
    reviewed close carries `status:reviewed` instead
  - no lifting a park, and the one-owner rule, as for the implementer
  - no adding `ui-review` but by the lead's design and decompose, no removing
    it but by the UI review, and no rewriting the body of a ticket that
    carries it: the body names the check the change is judged by (R20). The UI
    review edits and closes its own ticket alone (HARNEST_ISSUE), and closes
    it only when the driver found nothing for a tester to see
    (HARNEST_UI_CLOSE=1);
  - in an architecture review (HARNEST_SESSION_KIND=arch), no close at all:
    a review passes the fix on to the tester or bounces it
consumer (tester, regression):
  - in a tester bench replay (HARNEST_BENCH_DENY names its deny list,
    bench/tester-deny.tsv), no run_workflow whose arguments match a pattern
    listed for this server (HARNEST_TARGET), no save_workflow of one (it could
    then run under another name), and no rerun_job there at all:
    a replay deploys an old commit, without the server's later guards, and
    an H3 load panics mini-ai (harnest#438). An unreadable list refuses
  - closing as completed or adding `status:verified` needs at least one
    `mcp__dw__*` call earlier in the session ("only from a real MCP call").
    One exception: a HANDOFF session (HARNEST_SESSION_KIND=handoff, set by
    run-loop.sh) may close as completed, since it applies a harness-side
    edit with nothing to verify; it still may not add status:verified
  - the same exactly-one-owner rule
  - perf-check and file-advisory run only as `<HARNEST_ROOT>/scripts/<name>.sh`, alone on the line,
    and git writes no file (--output; every role but the implementer): the consumer may Write under /tmp, so any other path or
    interpreter would run whatever it wrote to the cwd or sys.path first
  - node only as the UI runner (Task 8b): `node <HARNEST_ROOT>/tools/ui-check/ui-check.mjs
    /tmp/dw-ui-<name>.json`, alone on the line, the spec a regular file in /tmp (no symlink, at
    most 256 KB); any other node, npx or npm word outside a gh/git command is refused, and no
    Edit/Write lands under tools/ui-check
  - python only as the tester's contract runner (R6): `python3 <HARNEST_ROOT>/contract/run.py
    --cases-dir /tmp/dw-contract <ID>...`, alone on the line, by the tester (HARNEST_ROLE),
    /tmp/dw-contract a directory in /tmp and each <ID>.json in it a regular file (no symlink,
    at most 256 KB); any other python word outside a gh/git command is refused. The runner
    takes the token from the session's MCP config, never the command line.
    The tester's one other python line is the dw setup runner (harnest#458):
    `python3 <HARNEST_ROOT>/tools/dw-setup/dw-setup.py /tmp/dw-setup-<case>.json`,
    alone on the line, the spec a regular file in /tmp (no symlink, at most
    256 KB), and no consumer Edit/Write lands under tools/dw-setup
  - contract cases (R6): an Edit/Write under contract/ of the harness root or the session's
    worktree is the tester's only (HARNEST_ROLE), only to `contract/cases/<ID>.json`, and
    only to a file the add-only baseline (below) does not hold: a committed case is never
    changed. A new one stays editable
  - HARNEST_ROOT is never assigned, exported, unset or defaulted: that
    spelling resolves through it (and Write/Edit are allowed only on the
    suite files, perf history, the bible and /tmp, never scripts/). The
    same for HARNEST_SESSION_TREE, the session's own harnest worktree (R17),
    and HARNEST_SESSION_BASE, its add-only baseline
  - suite cases are add-only (harnest#176): an Edit/Write to a
    `regression-suite-*.md` may not drop or change a line the last commit
    holds, bar a `pending:` line. Lines added since the commit (this
    session's own new case) stay editable. A suite file in the session's
    worktree (HARNEST_SESSION_TREE, outside HARNEST_ROOT) is held to the
    commit the driver checked it out at (HARNEST_SESSION_BASE, a full 40-hex
    sha; without one the edit is refused), never the tree's own HEAD, and
    the rules below that name the harness root cover it too
  - perf and result readings are add-only too (harnest#294): an Edit/Write
    to a `*.jsonl` under `regression-perf/` or `regression-results/` (any
    depth, so per-server dirs too) may not drop or change any committed
    line, with no `pending:` exemption. Appends pass
  - a shell redirect that can write goes only to /dev/null or to a literal
    absolute path under /tmp (outside this harness and session tree), so
    a redirect cannot go round the add-only rules above. Text handed to another
    shell is not read: the consumer allowlist runs none. A line with a > is refused unless
    every token of it is a plain form (REDIRECT_TOKEN; consumer_redirect_rule)
  - `runner: script` (R6) goes only on a case added since the baseline: graduating a
    committed case is a change to it, Don's to approve (contract/README.md), and never on a
    case with a `pending:` line (the runner does not know `pending:`)
every role, on every server lem included (R17): no running dw's deploy script (`deploy.sh` in
command position, after a shell, exec, source, ., env, nohup, command or sudo, in a sh -c / eval
string, anywhere in an ssh remote command, in a NAME=value, a git alias or -c value, or text
piped to a shell), nor scripts/testbed.sh update|start|restart|stop, nor restarting dw-serve by
another name (systemctl restart|start|stop dw-serve, launchctl kickstart|bootout dw, kill/pkill
dw.serve); the driver deploys develop between GPU sessions, because a session's own MCP
connection keeps the old server from exiting (#446, 2026-09-26). Reading, editing, diffing,
staging, grepping and `bash -n <path>` of deploy.sh are allowed (runs_deploy, DEPLOY_READERS), but
not with a redirect, a tee, or a shell or interpreter elsewhere on the line (deploy_line_runs);
only a message's inline text (deploy_text_words) may name it in a gh command
every role, claims (harnest#15 part 2): `target:<server>` labels are the
loop driver's claims, and `verified-on:*` says a verification was made
somewhere other than lem:
  - no adding a `target:` label, except the hand-over to lem from another
    server's session: `--remove-label target:<this> --add-label target:lem`
  - no adding `verified-on:*` except by a consumer on another server
implementer on a server other than lem (HARNEST_TARGET, set by run-loop.sh):
  - `ssh` only to its own test bed (HARNEST_TARGET_HOST), to read its log
    and checkout; no `scp` or `rsync`; lem is off limits
consumer on a server other than lem (HARNEST_TARGET and HARNEST_ROLE, set
by run-loop.sh and run-regression.sh; harnest#15). Also runs on Edit and
Write:
  - no Edit/Write to lem's perf history or results ledger (a top-level
    `regression-perf/*.jsonl` or `regression-results/*.jsonl`, or another
    target's directory); its own `<dir>/<target>/` is allowed
  - no Edit/Write to a `regression-suite-*.md` from a regression run: every
    case runs on lem. The loop's tester may add one (a verified
    backend:shared fix; its prompt says when)
  - `gh issue create` carries exactly one `backend:mps` or `backend:shared`
    (a cuda bug can't be observed here), at most one `owner:*`, and no
    `target:` label
  - `gh issue create`/`comment` names the ticket repo (HARNEST_TICKET_REPO),
    with one exception: a suite-change request on the harness repo
    (HARNEST_HARNESS_REPO, default dkackman/harnest) labeled exactly `suite`
    + `status:needs-approval`, which the curator rules on. The 0.5.0 cut
    found a C-F029 amendment stalled two days for want of it
  - no `gh issue comment N` on an issue lem's loop holds (`target:lem`;
    asks GitHub, and any doubt refuses): the tester there reads its latest
    comments while verifying on lem
  - adding `status:verified` also adds `verified-on:mps`

Command matching is textual, on the Bash command line. It is a guard
against the model's mistakes, not against an adversary: a determined agent
could spell a call so this misses it, which audit_issue still catches.
"""

import calendar
import codecs
import copy
import fcntl
import functools
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
import arch_ratchet  # noqa: E402  (lib/arch_ratchet.py, likewise)
import bench_deny  # noqa: E402  (lib/bench_deny.py, shared with the tester bench)
import freeze  # noqa: E402  (lib/freeze.py, shared with the driver)


def deny(msg):
    print(f"Blocked by the harness guard (R3): {msg}", file=sys.stderr)
    sys.exit(2)


def bench_deny_rule(tool, tool_input):
    """A tester bench replay cannot start a workload its server cannot hold (harnest#438)."""
    path = os.environ.get("HARNEST_BENCH_DENY", "")
    name = tool.rsplit("__", 1)[-1]
    if not path or name not in ("run_workflow", "rerun_job", "save_workflow"):
        return
    server = os.environ.get("HARNEST_TARGET", "") or "lem"
    try:
        rules = bench_deny.rules_for(bench_deny.load(path), server)
    except OSError as e:
        deny(f"HARNEST_BENCH_DENY names a deny list that cannot be read ({e}): no workflow runs in this replay.")
    if not rules:
        return
    back = (
        " Do not run it another way. If the verify needs it, this server cannot verify the fix:"
        " hand the issue back to lem (target:lem), as your Target section says."
    )
    if name == "rerun_job":
        deny(f"rerun_job is off in a bench replay on {server}: the job may be one this server cannot hold.{back}")
    hit = bench_deny.match_args(rules, tool_input)
    if hit:
        deny(f"{server} cannot run or save this workflow in a bench replay ({hit[1]}; matches {hit[0]!r}).{back}")


HOOK_CWD = ""  # the tool call's cwd, set by main(): relative body-file paths are the agent's, not the hook's
SOLE_COMMAND = False  # main(): the gh call is the only command on the line, bar heredoc writes of its body file
HEREDOC_PATHS = []  # the files `cat > PATH <<EOF` writes on that line
ENV_CHDIR = False  # command_words(): an env -C/--chdir prefix was stripped from the current segment
# A heredoc write of a body file: `cat > PATH <<'D'`, `cat >PATH <<"D"` or `tee PATH <<'D'`.
# Quoted delimiter only (the body is then literal, never expanded); PATH plain path characters,
# optionally after one $VAR/${VAR} (never IFS); nothing after the delimiter but /dev/null or 2>&1.
HEREDOC_HEADER = re.compile(
    r"(?:cat[ \t]*>|tee[ \t]+)[ \t]*((?!-)(?:\$(?!\{?IFS\b)(?:\{\w+\}|\w+))?[A-Za-z0-9_./-]+)"
    r"[ \t]*<<(-?)[ \t]*(['\"])(\w+)\3(?:[ \t]*(?:>[ \t]*/dev/null|2>&1))*[ \t]*\n"
)


CAT_SUB = re.compile(r"\$\([ \t]*cat[ \t]+<<[ \t]*(['\"])(\w+)\1[ \t]*\n")
# the git verbs a gh/git heredoc line may hold beside the call that carries it
GIT_RIDE_ALONG = ("add", "checkout", "commit", "merge", "push", "status", "log", "fetch", "pull", "branch", "diff")
GIT_RIDE_ALONG += ("rev-parse",)
LIVE_HEREDOC_MSG = (
    "a \"$(cat <<'EOF' ...)\" heredoc is read as literal text only on a gh or git call alone on its line "
    "(plain gh issue and git commands may share it; no assignment, function, cd, pipe or expansion): "
    "here it stays live, so write the line that way or use --body-file / -F."
)


def sub_command(seg_text):
    """(command word, plain) of a segment's text before a "$(cat <<'D' ...)"
    starts (the text up to the double quote that opens it): the word is the
    command's basename, and plain says it is the segment's first word (no
    PATH=..., env or nice prefix before it)."""
    head = seg_text[: seg_text.rfind('"')] if '"' in seg_text else seg_text
    segs = segments(head)
    words = command_words(segs[-1]) if segs else []
    word = os.path.basename(words[0]) if words else ""
    return word, bool(segs) and segs[-1][0] == word


def sibling_ok(words):
    """A segment that may share a line with a rewritten heredoc: a plain gh
    issue ride-along (ride_along_ok) or a plain `git <verb>`, read from the raw
    words, so an assignment or prefix command before it, or a bare
    assignment, is not plain."""
    if ride_along_ok(words):
        return True
    return len(words) >= 2 and words[0] == "git" and words[1] in GIT_RIDE_ALONG


def inline_cat_subs(cmd):
    """cmd with each "$(cat <<'D' ... D)" inside double quotes replaced by its
    output, escaped for the double quotes: a quoted-delimiter heredoc is
    literal, so the substitution is exactly that text (less trailing
    newlines), and every rule then reads it as the value it is.

    That holds only when nothing else on the line can change what `cat` is
    (a function, an alias, PATH, zsh's ${(P)...}, a `cat() { bash; }` that
    runs the body: too many spellings to list). So a gh or git call's heredoc
    is rewritten only when the call is the segment's first word, the segment
    holds no `$` outside the body (an argument like ${PATH::=...} assigns
    before cat runs), the walk read the whole line, and every other non-empty
    segment is a plain `gh issue` ride-along or a plain `git <verb>` with no
    `$` in its live text (sibling_ok: no assignment, prefix, cd, pipe,
    function, comment or expansion: a ride-along is fully literal). Any
    other command's heredoc is left as it is. With the condition unmet the
    gh/git heredoc stays live and is refused (LIVE_HEREDOC_MSG): the guard
    cannot read what it would run. The walk stops at the first substitution
    or backtick of any other shape; that too leaves a gh/git heredoc live."""
    out_all, i, n, dq = [], 0, len(cmd), False
    segs, seg_start, here, any_here, done = [], 0, False, False, True
    outside = []  # the current segment's text less its heredoc bodies

    def close_seg():
        nonlocal seg_start, here, outside
        segs.append(("".join(out_all[seg_start:]), here, "".join(outside)))
        seg_start, here, outside = len(out_all), False, []

    while i < n:
        c = cmd[i]
        m = CAT_SUB.match(cmd, i) if dq else None
        if m:
            delim, k, end = m.group(2), m.end(), None
            while k <= n:  # the body ends at the first line that is exactly the delimiter
                e = cmd.find("\n", k)
                e = n if e < 0 else e
                if cmd[k:e] == delim:
                    t = re.match(r"[ \t\n]*\)", cmd[e:])
                    end = e + t.end() if t else None
                    break
                k = e + 1
            word, plain = sub_command("".join(out_all[seg_start:])) if end is not None else ("", False)
            if word in ("gh", "git") and not plain:
                deny(LIVE_HEREDOC_MSG)
            if word in ("gh", "git"):
                body = cmd[m.end() : max(m.end(), k - 1)].rstrip("\n")
                lit = re.sub(r'([\\"$`])', r"\\\1", body)
                out_all.append(lit)
                here = any_here = True
                i = end
                continue
        if c == "`" or cmd[i : i + 2] == "$(":
            done = False
            break
        if c == "\\":
            out_all.append(cmd[i : i + 2])
            outside.append(cmd[i : i + 2])
            i += 2
            continue
        if c == "'" and not dq:
            e = cmd.find("'", i + 1)
            if e < 0:
                done = False
                break
            out_all.append(cmd[i : e + 1])
            outside.append(cmd[i : e + 1])
            i = e + 1
            continue
        if c == '"':
            dq = not dq
        # a separator, but not the & of a redirection (2>&1, >&2, &>/dev/null)
        sep = (
            not dq
            and c in ";&|()\n"
            and not (c == "&" and ((i > 0 and cmd[i - 1] in "<>") or cmd[i + 1 : i + 2] == ">"))
        )
        if sep:
            close_seg()
        out_all.append(c)
        outside.append(c)
        if sep:
            seg_start = len(out_all)
        i += 1
    close_seg()
    rest = cmd[i:]
    if not any_here:
        return "".join(out_all) + rest
    alone = done and all(
        ("$" not in live_text(out))
        if h
        else ("$" not in live_text(text) and all(sibling_ok(w) for w in segments(text) if w))
        for text, h, out in segs
        if text.strip(" \t;&|()\n")
    )
    if not alone:
        deny(LIVE_HEREDOC_MSG)
    return "".join(out_all) + rest


SHELLS = r"(?<![\w.-])(?:bash|sh|zsh|dash|ksh|eval|source)(?![\w.-])|(?<![\w./-])\.(?=[ \t])"


def _memo(copier=None):
    """Caches a pure function of its arguments for this one guard run: the rules re-parse the
    same command text many times (a 50 KB line took 0.65 s, most of it the same splits again).
    Each call gets its own copy (copier) of a result a caller could change."""

    def deco(f):
        cache = {}

        @functools.wraps(f)
        def g(*a, **kw):
            key = (a, tuple(sorted(kw.items())))
            try:
                hash(key)
            except TypeError:
                return f(*a, **kw)
            if key not in cache:
                cache[key] = f(*a, **kw)
            r = cache[key]
            return copier(r) if copier else r

        return g

    return deco


@_memo()
def live_text(text, keep_quoted=False, heredocs=True):
    """The parts of text bash substitutes in: unquoted and double-quoted text,
    without single-quoted strings, $'...' strings, or the bodies of
    quoted-delimiter heredocs fed to a command that is not a shell. With
    keep_quoted, single-quoted and $'...' strings stay as written (only the
    heredoc bodies and escaped characters go). With heredocs=False no header
    is read: the caller ran command_text, which already dropped the bodies
    that are data and kept the ones a shell runs."""
    out, i, n, dq, pending, line_start = [], 0, len(text), False, [], 0
    while i < n:
        c, two = text[i], text[i : i + 2]
        if c == "\\":
            out.append(" ")
            i += 2
        elif not dq and c == "'":
            e = text.find("'", i + 1)
            out.append(text[i : (n if e < 0 else e + 1)] if keep_quoted else " ")
            i = n if e < 0 else e + 1
        elif not dq and (two == "$'" or two == '$"'):
            if two == '$"':
                out.append(" $'' ")
                dq = True
                i += 2
                continue
            k = i + 2
            while k < n and text[k] != "'":
                k += 2 if text[k] == "\\" else 1
            out.append(text[i : k + 1] if keep_quoted else " $'' ")  # kept as a mark: $'...' decodes escapes bash-side
            i = k + 1
        elif c == '"':
            dq = not dq
            out.append(c)
            i += 1
        elif heredocs and not dq and (m := re.match(r"<<-?[ \t]*(['\"])(\w+)\1", text[i:])):
            if not re.search(SHELLS, text[line_start:i]):
                pending.append((m.group(2), two == "<<" and text[i + 2 : i + 3] == "-"))
            out.append(" ")
            i += m.end()
        elif not dq and c == "\n" and pending:
            k = i + 1
            for delim, dash in pending:  # skip each body to its delimiter line
                while k < n:
                    e = text.find("\n", k)
                    e = n if e < 0 else e
                    line = text[k:e]
                    k = e + 1
                    if (line.lstrip("\t") if dash else line) == delim:
                        break
            pending = []
            out.append("\n")
            i = line_start = k
        else:
            if not dq and (c in ";|&\n"):
                line_start = i + 1
            out.append(c)
            i += 1
    return "".join(out)


def heredoc_cut(cmd):
    """(cmd with each heredoc write cut out, the paths written). A shell-aware
    walk: a header counts only at a real command position (the start, or after
    an unquoted, unescaped newline, ;, && or || outside a comment), and its
    body ends at the first line that is exactly the delimiter, as bash ends it.
    Anything the walk cannot follow ($(, `, ${...}, another <<) stops the
    cutting, so the rest of the line is checked as commands."""
    out, paths = [], []
    i, keep, at_cmd, n = 0, 0, True, len(cmd)
    while i < n:
        if at_cmd:
            j = i
            while j < n and cmd[j] in " \t":
                j += 1
            m = HEREDOC_HEADER.match(cmd, j)
            if m:
                delim, dash = m.group(4), m.group(2) == "-"
                k, end = m.end(), None
                while k <= n:
                    e = cmd.find("\n", k)
                    e = n if e < 0 else e
                    line = cmd[k:e]
                    if (line.lstrip("\t") if dash else line) == delim:
                        end = min(e + 1, n)
                        break
                    k = e + 1
                if end is not None:
                    out.append(cmd[keep:j] + "\n")
                    paths.append(m.group(1))
                    i = keep = end
                    continue
        c = cmd[i]
        two = cmd[i : i + 2]
        if two in ("$(", "<<") or c == "`" or (two == "${" and not re.match(r"\$\{\w+\}", cmd[i:])):
            break  # cannot follow: no further cuts
        if c == "\\":
            at_cmd = False
            i += 2
        elif c == "'":
            e = cmd.find("'", i + 1)
            if e < 0:
                break
            at_cmd, i = False, e + 1
        elif two == "$'":
            k = i + 2
            while k < n and cmd[k] != "'":
                k += 2 if cmd[k] == "\\" else 1
            if k >= n:
                break
            at_cmd, i = False, k + 1
        elif c == '"':
            k = i + 1
            while k < n and cmd[k] != '"':
                if cmd[k] == "`" or cmd[k : k + 2] in ("$(", "${"):
                    return "".join(out) + cmd[keep:], paths
                k += 2 if cmd[k] == "\\" else 1
            if k >= n:
                break
            at_cmd, i = False, k + 1
        elif c == "#" and (i == 0 or cmd[i - 1] in " \t\n;&|()<>"):
            e = cmd.find("\n", i)
            if e < 0:
                break
            at_cmd, i = True, e + 1
        elif c in "\n;" or two in ("&&", "||"):
            at_cmd = True
            i += 1 if c in "\n;" else 2
        elif c in " \t":
            i += 1
        else:
            at_cmd = False
            i += 1
    out.append(cmd[keep:])
    return "".join(out), paths


def resolve(path):
    return os.path.join(HOOK_CWD or os.getcwd(), path)


UNQUOTE = re.compile(r"[\"'\\]")  # what bash drops from a word: quotes and backslashes
UNBALANCED = False  # set by segments() when a line had an unmatched quote


@_memo()
def join_continuations(cmd):
    """cmd with each line continuation removed, as bash and zsh join lines: an
    unescaped backslash right before a newline, outside single quotes, $'...'
    and the body of a quoted-delimiter heredoc not fed to a shell. An escaped
    backslash at the end of a line (\\\\, an even run) ends the line, so the
    next line is its own command and is read as one. A comment (an unquoted
    `#` at the start of a word) runs to its newline, backslash or not: bash
    does not continue a comment, and the lexer gets its words without quotes
    or backslashes."""
    out, i, n, dq, pending, line_start = [], 0, len(cmd), False, [], 0
    while i < n:
        c, two = cmd[i], cmd[i : i + 2]
        if c == "#" and not dq and (i == 0 or cmd[i - 1] in " \t\n;&|()"):
            e = cmd.find("\n", i)
            e = n if e < 0 else e
            # bash ignores the comment, but the scanner can misjudge a # as one (inside ${...}, or a
            # "..." nested in "$(...)"): its words stay visible, less the quotes and backslashes that
            # would pair with another comment's across lines
            out.append(UNQUOTE.sub("", cmd[i:e]))
            i = e
        elif c == "\\":
            if two != "\\\n":
                out.append(two)
            i += 2
        elif c == "'" and not dq:
            e = cmd.find("'", i + 1)
            e = n - 1 if e < 0 else e
            out.append(cmd[i : e + 1])
            i = e + 1
        elif two == "$'" and not dq:
            k = i + 2
            while k < n and cmd[k] != "'":
                k += 2 if cmd[k] == "\\" else 1
            out.append(cmd[i : k + 1])
            i = k + 1
        elif c == '"':
            dq = not dq
            out.append(c)
            i += 1
        elif not dq and (m := re.match(r"<<-?[ \t]*(['\"])(\w+)\1", cmd[i:])):
            if not re.search(SHELLS, cmd[line_start:i]):
                pending.append((m.group(2), cmd[i + 2 : i + 3] == "-"))
            out.append(m.group(0))
            i += m.end()
        elif not dq and c == "\n" and pending:
            k = i + 1
            for delim, dash in pending:  # copy each body through its delimiter line, untouched
                while k < n:
                    e = cmd.find("\n", k)
                    e = n if e < 0 else e
                    line = cmd[k:e]
                    k = e + 1
                    if (line.lstrip("\t") if dash else line) == delim:
                        break
            pending = []
            out.append(cmd[i:k])
            i = line_start = k
        else:
            if not dq and c in ";|&\n":
                line_start = i + 1
            out.append(c)
            i += 1
    return "".join(out)


def segments(cmd):
    """Split a shell line into simple commands on ; & | ( ) and unquoted
    newlines, respecting quotes, so text inside a comment body is never
    read as a command. A backslash-newline is a line continuation
    (join_continuations); an escaped backslash ends the line. Sets
    UNBALANCED on every call that meets an unmatched quote, cached or not:
    substitutions() resets it after its own calls, so a cached result must
    never skip setting it again."""
    global UNBALANCED
    out, unbalanced = _segments(cmd)
    if unbalanced:
        UNBALANCED = True
    return out


# bash's operators, longest first: shlex hands a run of them over as one word (;< or < and a newline)
OPERATOR = re.compile(r"&&|\|\||\|&|&>>|&>|>>|>&|>\||<<<|<<|<&|<>|[<>]\(|[<>;|&()\n]")


@_memo(lambda r: ([list(x) for x in r[0]], r[1]))
def _segments(cmd):
    """segments' split, with whether it met an unmatched quote; no module state."""
    cmd = join_continuations(cmd)
    lex = shlex.shlex(cmd, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    out, cur, inside = [], [], []

    def end():
        nonlocal cur, inside
        out.extend(g for g in [cur] + [cur[k:] for k in inside] if g)
        cur, inside = [], []

    try:
        for tok in lex:
            for part in OPERATOR.findall(tok) if tok and set(tok) <= set("();<>|&\n") else (tok,):
                if part in ("<(", ">("):  # read twice: as words of this command and as a command of its own
                    cur.append(part)
                    inside.append(len(cur))
                elif part and set(part) <= set("();|&\n"):
                    end()
                else:
                    cur.append(part)
    except ValueError:  # unbalanced quote: fall back to a plain split, quote characters dropped
        parts = re.split(r"[;&|()<>\n]", cmd)
        return [w for w in ([UNQUOTE.sub("", x) for x in part.split()] for part in parts) if w], True
    end()
    return out, False


SUBSTITUTION = re.compile(r"(?<!\\)\$\(([^()]*)\)|(?<!\\)`((?:\\.|[^`\\])*)`")


def substitutions(cmd):
    """(segments, inner texts, residual) of the commands inside $(...) and
    `...`, innermost first, which segments() leaves inside one word when they
    are quoted or backticked: a command substitution runs even inside double
    quotes. Escaped ones (\\`, \\$() are text. The residual is the line with
    every one read cut out. Read only for the rules: an apostrophe inside one
    is not an unbalanced quote on the line."""
    global UNBALANCED
    out, inner, prev, flag = [], [], None, UNBALANCED
    while prev != cmd:
        prev = cmd = re.sub(r"\$\(\([^()]*\)\)", " ", cmd)  # $((...)) arithmetic runs nothing
        for m in SUBSTITUTION.finditer(cmd):
            text = m.group(1) if m.group(1) is not None else m.group(2)
            inner.append(text)
            out += segments(text)
        cmd = SUBSTITUTION.sub(" ", cmd)
    UNBALANCED = flag
    return out, inner, cmd


GH_WORD = r"(?<![\w.-])(?:gh|git)(?![\w.-])"
EXPANDS = re.compile(r"\$[\w{(@*#?!$=-]|`")  # a $ that bash fills in, or a backtick
GH_VALUE_FLAGS = ("--repo", "-R", "--body", "-b", "--body-file", "-F", "--title", "-t", "--search", "-S")
GH_VALUE_FLAGS += ("--jq", "-q", "--json", "--milestone", "--assignee", "--hostname")
REDIRECT = re.compile(r"&?[<>]+[&|]?")


def ansi_decode(body):
    try:
        return codecs.decode(re.sub(r"\\c.", "", body).encode("latin-1", "backslashreplace"), "unicode_escape")
    except (UnicodeDecodeError, ValueError):
        return body


def shell_words(text):
    """(segments, decoded line, saw $'/$" quoting) of a shell line, read the way
    bash quotes it. A word is {"deq": its text with quotes removed and $'...'
    decoded, "unq": its unquoted characters (each quoted or escaped run as _),
    "exp": it holds an expansion outside single quotes, "zsh": ${=/$= in it}."""
    segs, cur = [], []
    w = {"deq": "", "unq": "", "exp": False, "zsh": False, "raw": ""}
    ansi, i, n = False, 0, len(text)

    def flush(end_seg=False):
        nonlocal w, cur
        if w["raw"]:
            cur.append(w)
        w = {"deq": "", "unq": "", "exp": False, "zsh": False, "raw": ""}
        if end_seg and cur:
            segs.append(cur)
            cur = []

    def dq_end(k):  # index of the closing " from k (inside the quotes), honouring backslashes
        while k < n and text[k] != '"':
            k += 2 if text[k] == "\\" else 1
        return min(k, n)

    while i < n:
        c, two = text[i], text[i : i + 2]
        if two == "\\\n":  # a line continuation: the word goes on
            i += 2
        elif c == "\\":
            w["raw"] += text[i : i + 2]
            w["unq"] += "_"
            w["deq"] += text[i + 1 : i + 2]
            i += 2
        elif c == "'":
            e = text.find("'", i + 1)
            e = n if e < 0 else e
            w["raw"] += text[i : e + 1]
            w["deq"] += text[i + 1 : e]
            w["unq"] += "_"
            i = e + 1
        elif two == "$'":
            k = i + 2
            while k < n and text[k] != "'":
                k += 2 if text[k] == "\\" else 1
            ansi = True
            w["raw"] += text[i : k + 1]
            w["deq"] += ansi_decode(text[i + 2 : k])
            w["unq"] += "_"
            i = k + 1
        elif c == '"' or two == '$"':
            ansi = ansi or c == "$"
            start = i + (2 if c == "$" else 1)
            e = dq_end(start)
            body = text[start:e]
            w["raw"] += text[i : e + 1]
            w["deq"] += body
            w["unq"] += "_"
            live = re.sub(r"\\.", "", body)  # \$ and \` are text inside double quotes
            w["exp"] = w["exp"] or bool(EXPANDS.search(live))
            w["zsh"] = w["zsh"] or bool(re.search(r"\$\{?=", live))
            i = e + 1
        elif c == "`" or two in ("$(", "${"):
            close, depth, k = {"`": "`", "$(": ")", "${": "}"}[c if c == "`" else two], 0, i + 1
            opener = "(" if two == "$(" else "{"
            while k < n:
                if text[k] == "\\":
                    k += 2
                    continue
                if c != "`" and text[k] == opener:
                    depth += 1
                elif text[k] == close and (c == "`" or depth <= 1):
                    break
                elif c != "`" and text[k] == close:
                    depth -= 1
                k += 1
            w["raw"] += text[i : k + 1]
            w["deq"] += text[i : k + 1]
            w["unq"] += "_"
            w["exp"] = True
            w["zsh"] = w["zsh"] or two == "${" and text[i + 2 : i + 3] == "="
            i = k + 1
        elif c == "$" and i + 1 < n and re.match(r"[\w@*#?!$=-]", text[i + 1]):
            m = re.match(r"\$(\w+|.)", text[i:])
            w["raw"] += m.group(0)
            w["deq"] += m.group(0)
            w["unq"] += "_"
            w["exp"] = True
            w["zsh"] = w["zsh"] or text[i + 1] == "="
            i += len(m.group(0))
        elif c in " \t\r":
            flush()
            i += 1
        elif c in "<>" or two == "&>":
            fd = w["raw"] if re.fullmatch(r"\d+|\{\w+\}", w["raw"]) else ""  # 2>x, {fd}>x
            if fd:
                w["raw"] = ""
            flush()
            m = REDIRECT.match(text, i)
            op = fd + m.group(0)
            cur.append({"deq": op, "unq": op, "exp": False, "zsh": False, "raw": op, "redir": 1})
            i = m.end()
        elif c in "\n;&|()":
            flush(end_seg=True)
            i += 1
        elif c == "#" and not w["raw"]:
            e = text.find("\n", i)
            i = n if e < 0 else e
        else:
            w["raw"] += c
            w["unq"] += c
            w["deq"] += c
            i += 1
    flush(end_seg=True)
    return segs, " ".join(" ".join(x["deq"] for x in g) for g in segs), ansi


REDIRECT_LAST_MSG = (
    "in a gh/git command a redirection goes last, after every argument, and to or from a plain file or "
    "descriptor: `gh issue view 7 --json body 2>/dev/null`."
)


def redirect_inside(words):
    """Whether a word follows a redirection in one command of shell_words, or the redirection has no
    target there (a process substitution). The shell runs `gh pr >x merge 7` as `gh pr merge 7`, but
    the rules read words by their place, and would take > for the subcommand or for a flag's value."""
    first = next((k for k, x in enumerate(words) if x.get("redir")), None)
    if first is None:
        return False
    rest = words[first:]
    return len(rest) % 2 == 1 or any(bool(x.get("redir")) != (k % 2 == 0) for k, x in enumerate(rest))


def expansion_rules(text, role=""):
    """Rules on how bash builds a word, for every role: $'...'/$"..." quoting,
    brace expansion, ${...} holding gh/git, a variable assigned gh/git, zsh's
    ${=L} splitting, and a variable standing in for a gh flag or label. For the
    source-blind roles (consumer, curator, reviewer) no git word may hold a
    brace: --git{-dir,}=X would slip past consumer_git_rule's flag check."""
    segs, decoded, ansi = shell_words(text)
    if ansi and "$''" in live_text(text) and re.search(GH_WORD, decoded):
        deny("$'...' quoting is not allowed in a gh/git command: write the word plainly.")
    if re.search(r"\$\{[^}]*?(?<![\w.])(?:gh|git)(?![\w.-])", text):
        deny("${...} may not hold gh or git: run the command directly.")
    for words in segs:
        for x in words:
            if x["zsh"]:
                deny("${=VAR} / $=VAR splits a variable into words the guard never sees: write the literal.")
            if re.match(r"[A-Za-z_]\w*=(?:\S*/)?(?:gh|git)(?![\w.-])", x["deq"]):
                deny("a variable may not hold gh or git: run the command directly.")
        plain = [x for k, x in enumerate(words) if not x.get("redir") and not (k and words[k - 1].get("redir"))]
        deq = [x["deq"] for x in plain]  # redirections and their targets are not arguments
        body = plain[len(deq) - len(command_words(deq)) :]
        if not body or os.path.basename(body[0]["deq"]) not in ("gh", "git"):
            continue
        if redirect_inside(words):
            deny(REDIRECT_LAST_MSG)
        braced = [bool(re.search(r"\{[^{}]*(?:,|\.\.)[^{}]*\}", x["unq"])) for x in body]
        brace_msg = (
            "brace expansion ({a,b}, {a..b}) in a gh/git command makes words the guard never sees: write each out."
        )
        if os.path.basename(body[0]["deq"]) == "git":
            j = 1  # git's own options, then the subcommand: no brace up to it (git {pu,}sh is a push)
            while j < len(body) and body[j]["deq"].startswith("-"):
                j += 2 if body[j]["deq"] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
            if any(braced[: j + 1]) or (role in ("consumer", "curator", "reviewer") and any(braced)):
                deny(brace_msg)
            if not any(x["deq"] == "push" for x in body[j:]):
                continue  # a git read: a brace in its arguments writes nothing the guard rules on
        if any(braced):
            deny(brace_msg)
        if os.path.basename(body[0]["deq"]) != "gh":
            continue
        body_rule(body)
        if any(x["exp"] and "harnest:" in x["deq"] for x in body):
            deny("harnest: text and an expansion in one gh word: the marker would be built after the guard reads it.")
        allowed, j = set(), 1  # gh's leading flags, then the subcommand and the positional after it
        while j < len(body) and body[j]["deq"].startswith("-") and len(body[j]["deq"]) > 1:
            j += 2 if body[j]["deq"] in ("-R", "--repo", "--hostname") else 1
        if j < len(body):
            allowed.add(j + 1 if body[j]["deq"] == "api" else j + 2)
        if j + 1 < len(body) and body[j + 1]["deq"] in ("list", "status"):
            continue  # a read filter: a variable there labels nothing
        for k, x in enumerate(body):
            if k and x["exp"] and k not in allowed:
                prev = body[k - 1]["deq"]
                flag = x["deq"].split("=", 1)[0] if x["deq"].startswith("-") else None
                if prev not in GH_VALUE_FLAGS and flag not in GH_VALUE_FLAGS:
                    deny("an unquoted variable may not stand in for a gh flag or label: write the literal.")


def flag_values(words, *names):
    """Values of --name X / --name=X / -n X, split on commas as gh does."""
    vals = []
    for i, w in enumerate(words):
        for n in names:
            if w == n and i + 1 < len(words):
                vals += words[i + 1].split(",")
            elif w.startswith(n + "="):
                vals += w[len(n) + 1 :].split(",")
            elif len(n) == 2 and w.startswith(n) and len(w) > 2:  # pflag's attached form: -Fvalue, -F=value
                vals += w[2:].removeprefix("=").split(",")
    if any(n.endswith("label") or n == "-l" for n in names):  # GitHub labels are case-insensitive
        vals = [v.lower() for v in vals]
    return [v.strip() for v in vals]


def plain_withdrawal(words):
    """gh issue edit <one issue> [--repo R] --remove-label status:plan-approved, nothing more."""
    rest = words[3:]
    opts = {}
    args = []
    i = 0
    while i < len(rest):
        w = rest[i]
        if w.startswith("--") and "=" in w:
            k, v = w.split("=", 1)
        elif w in ("--repo", "-R", "--remove-label") and i + 1 < len(rest):
            k, v = w, rest[i + 1]
            i += 1
        elif w.startswith("-"):
            return False
        else:
            args.append(w)
            i += 1
            continue
        k = "--repo" if k == "-R" else k
        if k not in ("--repo", "--remove-label") or k in opts:
            return False
        opts[k] = v
        i += 1
    return len(args) == 1 and opts.get("--remove-label", "").strip().lower() == "status:plan-approved"


def is_gh_issue(words, sub):
    return len(words) >= 3 and os.path.basename(words[0]) == "gh" and words[1] == "issue" and words[2] == sub


GH_LABEL_WRITES = ("create", "edit", "delete", "clone")


def gh_label_write(words):
    """The write subcommand of a `gh label ...` command ('' when it is not
    one), reading past gh's global flags (`gh -R x label edit`)."""
    if not words or os.path.basename(words[0]) != "gh":
        return ""
    rest, i = [], 1
    while i < len(words):
        w = words[i]
        if w in ("-R", "--repo"):
            i += 2
            continue
        if not w.startswith("-"):
            rest.append(w)
        i += 1
    if len(rest) >= 2 and rest[0] == "label" and rest[1] in GH_LABEL_WRITES:
        return rest[1]
    return ""


GH_ALIAS_WRITES = ("set", "import", "delete")


def gh_alias_write(words):
    """The write subcommand of a `gh alias ...` command ('' when it is not one)."""
    if not words or os.path.basename(words[0]) != "gh":
        return ""
    rest, i = [], 1
    while i < len(words):
        w = words[i]
        if w in ("-R", "--repo"):
            i += 2
            continue
        if not w.startswith("-"):
            rest.append(w)
        i += 1
    if len(rest) >= 2 and rest[0] == "alias" and rest[1] in GH_ALIAS_WRITES:
        return rest[1]
    return ""


# gh's own top-level commands and their aliases (gh 2.107 `gh help`, and each one's
# ALIASES). gh runs a built-in before any alias or extension of the same name, so a gh
# whose first word is one of these is the command the guard reads (harnest#453).
GH_BUILTINS = frozenset(
    "agent agent-task agent-tasks agents alias api at attestation auth browse cache "
    "codespace completion config copilot cs discussion event ext extension extensions gist "
    "gpg-key help issue label licenses org pr preview project release repo rs ruleset run "
    "search secret skill skills ssh-key status variable version workflow".split()
)
GH_EXTENSION_READS = ("list", "ls", "search")


def gh_unread_command(words):
    """Why a gh command runs something the guard never reads ('' when it doesn't):
    a first word that is not a gh built-in (an alias or extension, written in gh's
    config or data dir however it got there), or an extension install/exec/upgrade."""
    if not words or os.path.basename(words[0]) != "gh" or len(words) < 2:
        return ""
    sub = words[1]  # command_words moved gh's leading flags behind the subcommand
    if sub.startswith("-"):
        return ""
    if sub not in GH_BUILTINS:
        return (
            "gh %s is not a gh built-in command: it is an alias or an extension, whose expansion the "
            "guard never sees. Run the gh command it stands for directly." % sub
        )
    if sub in ("extension", "extensions", "ext"):
        act = next((w for w in words[2:] if not w.startswith("-")), "")
        if act and act not in GH_EXTENSION_READS:
            return "gh extension %s installs or runs code the guard never reads: extensions are Don's." % act
    return ""


# gh's config dir (aliases, hosts) and data dir (extensions), and what relocates them.
GH_CONFIG_PATH = r"\.config/gh(?![\w.-])|\.local/share/gh(?![\w.-])|(?<![\w.-])gh/(?:config|hosts)\.ya?ml"
GH_CONFIG_ENV = r"(?<![\w.-])(?:GH_CONFIG_DIR=|(?:export|declare|typeset|local|readonly)\s+(?:-\w+\s+)*GH_CONFIG_DIR\b)"
GH_RELOCATE_ENV = r"(?<![\w.-])(?:export\s+|declare\s+-x\s+|typeset\s+-x\s+)?(?:XDG_CONFIG_HOME|XDG_DATA_HOME|HOME)="


def gh_config_line_rule(texts):
    """No command names gh's config or data dir or assigns GH_CONFIG_DIR, and no gh
    command moves HOME or the XDG dirs: a config written there can alias a label edit,
    or an extension, out of the guard's sight (harnest#453). texts are the line's
    commands, each without a message's inline text (deploy_text_words), so a -m or
    --body may name them; a heredoc body the guard reads as commands is checked as one."""
    for t in texts:
        if re.search(GH_CONFIG_PATH, t):
            deny(
                "gh's config and data dirs (~/.config/gh, ~/.local/share/gh) hold its aliases, extensions "
                "and login: no agent reads or writes them (harnest#453)."
            )
        if re.search(GH_CONFIG_ENV, t):
            deny("GH_CONFIG_DIR points gh at another config, whose aliases the guard never sees (harnest#453).")
    runs_gh = any(re.search(r"(?<![\w.-])gh(?![\w.-])", t) for t in texts)
    for t in texts:
        if runs_gh and re.search(GH_RELOCATE_ENV, t):
            deny(
                "no HOME, XDG_CONFIG_HOME or XDG_DATA_HOME change on a gh line: it moves gh's config and "
                "extensions out of the guard's sight (harnest#453)."
            )


def gh_config_write_rule(file_path, cwd):
    """No Edit/Write into gh's config or data dir (harnest#453)."""
    full = os.path.join(cwd, os.path.expanduser(file_path))
    dirs = [os.environ.get("GH_CONFIG_DIR", "")]
    for p in (os.path.normpath(full), os.path.realpath(full)):
        if re.search(r"/\.config/gh(/|$)|/\.local/share/gh(/|$)", p) or any(
            d and (p == os.path.realpath(d) or p.startswith(os.path.realpath(d) + os.sep)) for d in dirs
        ):
            deny(
                "gh's config and data dirs hold its aliases, extensions and login: no agent writes them (harnest#453)."
            )


def owner_rule(words):
    added = [l for l in flag_values(words, "--add-label") if l.startswith("owner:")]
    removed = [l for l in flag_values(words, "--remove-label") if l.startswith("owner:")]
    if len(added) > 1:
        deny("an issue carries exactly one owner:* label; this adds %s." % ", ".join(added))
    if added and not removed and owner_count(words) != 0:
        deny(
            "an issue carries exactly one owner:* label, so adding %s must remove the current owner "
            "in the same command (--remove-label owner:<current> --add-label %s)." % (added[0], added[0])
        )


# what gh reads as an issue: a number (+7 is 7), or an issue's or a pull request's URL
ISSUE_REF = re.compile(r"^#?\+?\d+$|/(?:issues|pull|discussions)/\d+")


def one_issue(words):
    """[the issue number] a gh issue command names, or [] when it names
    anything else. gh issue edit takes several issues, as numbers or URLs,
    so a check that read only the first number would vet one issue and let
    the edit land on another. Any second number-like or issue-URL word (a
    second issue, a flag value such as --title 9) makes it ambiguous, and
    every caller fails closed on []."""
    refs = [w for w in words[3:] if ISSUE_REF.search(w)]
    if len(refs) != 1 or not re.fullmatch(r"#?\d+", refs[0]):
        return []
    return refs


def own_issue(words):
    """True when a gh issue command names the session's own issue (HARNEST_ISSUE, on HARNEST_TICKET_REPO)
    and no other. With no repo named it is the working directory's, the ticket repo's own checkout."""
    mine, repo = os.environ.get("HARNEST_ISSUE", ""), os.environ.get("HARNEST_TICKET_REPO", "")
    if any(r != repo for r in flag_values(words, "--repo", "-R")):
        return False
    return bool(mine) and [n.lstrip("#") for n in one_issue(words)] == [mine]


def owner_count(words):
    """How many owner:* labels the issue an edit names carries, as GitHub
    says, or None when it can't say. An issue with none (stranded) may be
    given its first owner by a bare add; any doubt fails closed."""
    nums = one_issue(words)
    if not nums:
        return None
    repo = flag_values(words, "--repo", "-R")
    cmd = [
        "gh",
        "issue",
        "view",
        nums[0].lstrip("#"),
        "--json",
        "labels",
        "--jq",
        '[.labels[].name | select(startswith("owner:"))] | length',
    ]
    if repo:
        cmd += ["--repo", repo[-1]]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except Exception:
        return None
    if out.returncode != 0 or not out.stdout.strip().isdigit():
        return None
    return int(out.stdout.strip())


def closes_completed(words):
    if not is_gh_issue(words, "close"):
        return False
    reason = flag_values(words, "--reason", "-r")
    return not reason or reason[-1].lower().replace("_", " ") != "not planned"


def adds_verified(words):
    return is_gh_issue(words, "edit") and "status:verified" in flag_values(words, "--add-label")


def still_parked(words):
    """True unless the issue an edit names is known to lack owner:don.

    Removing status:needs-approval lifts a park only while owner:don is on
    the issue. Once Don has handed an issue back by swapping the owner, a
    status he left behind is stale, and the agent now holding it must be
    able to clear it. Only this case asks GitHub; any doubt (no number, gh
    failing) counts as parked, so the rule fails closed.
    """
    nums = one_issue(words)
    if not nums:
        return True
    repo = flag_values(words, "--repo", "-R")
    cmd = [
        "gh",
        "issue",
        "view",
        nums[0].lstrip("#"),
        "--json",
        "labels",
        "--jq",
        '[.labels[].name] | index("owner:don") != null',
    ]
    if repo:
        cmd += ["--repo", repo[-1]]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except Exception:
        return True
    return out.returncode != 0 or out.stdout.strip() != "false"


# R19: how recent the delegate's own ruling must be for the guard to let it
# act on that ruling (lift Don's park, approve a plan). One session posts and
# acts within minutes; an older ruling is some other session's.
DELEGATE_RULING_SECS = 1800
DELEGATE_RULING = "**Ruling (delegate for Don"
# Kinds a delegate ruling never approves a plan under (agents/delegate/core.md,
# "What is Don's to decide"): they always pass through.
DELEGATE_NEVER_APPROVES = {"taste", "trust"}
# Every kind an ask carries (R15, plus the implementer's environment and the
# curator's suite): a Kinds: line naming anything else is not a ruling.
DELEGATE_KINDS = {"taste", "default", "spend", "trust", "loosen", "scope", "record", "none", "environment", "suite"}


def delegate_ruling(words):
    """The kinds of this delegate session's ruling on the issue the command
    names, or None. It counts only when that issue's newest comment:
    - starts `**Ruling (delegate for Don` (a pass-through is not a ruling);
    - was posted by the login the agents run as (the ticket repo's owner);
    - carries this session's token, `<!-- harnest:delegate-session <token> -->`
      with <token> = HARNEST_DELEGATE_NONCE, which the driver makes per
      session, so no other session's comment (or anyone's) stands in for it;
    - is under DELEGATE_RULING_SECS old;
    - has a Kinds: line naming only known kinds.
    Any doubt (no number, no token, gh failing) is None: the rules fail closed."""
    nums = one_issue(words)
    nonce = os.environ.get("HARNEST_DELEGATE_NONCE", "")
    owner = os.environ.get("HARNEST_TICKET_REPO", "").partition("/")[0]
    if not nums or len(nonce) < 16 or not owner:
        return None
    repo = flag_values(words, "--repo", "-R")
    cmd = [
        "gh",
        "issue",
        "view",
        nums[0].lstrip("#"),
        "--json",
        "comments",
        "--jq",
        ".comments[-1] // {} | {body, createdAt, author: .author.login}",
    ]
    if repo:
        cmd += ["--repo", repo[-1]]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        last = json.loads(out.stdout) if out.returncode == 0 else {}
        body = (last.get("body") or "").lstrip()
        if not body.startswith(DELEGATE_RULING) or last.get("author") != owner:
            return None
        if "<!-- harnest:delegate-session %s -->" % nonce not in body:
            return None
        posted = calendar.timegm(time.strptime(last["createdAt"][:19], "%Y-%m-%dT%H:%M:%S"))
        if time.time() - posted > DELEGATE_RULING_SECS:
            return None
    except Exception:
        return None
    line = re.search(r"^Kinds:[ \t]*(.+)$", body, re.M)
    kinds = {k for k in re.split(r"[^a-z]+", line.group(1).lower()) if k} if line else set()
    if not kinds or kinds - DELEGATE_KINDS:
        return None
    return kinds


def delegate_scope_rule(words):
    """The delegate rules on one issue (HARNEST_ISSUE, on HARNEST_TICKET_REPO):
    it reads anything, but comments on and edits only that issue, naming the
    repo, and never creates, closes, deletes, transfers, pins or locks one."""
    if not words or os.path.basename(words[0]) != "gh":
        return
    if len(words) < 3 or words[1] != "issue":
        deny("the delegate's gh is `gh issue` only: no gh api, pr, repo or other subcommand.")
    sub = words[2]
    if sub in ("view", "list", "status"):
        return
    if sub not in ("comment", "edit"):
        deny("the delegate reads issues and comments on or edits the one it rules on; `gh issue %s` is not its." % sub)
    issue = os.environ.get("HARNEST_ISSUE", "")
    repo = os.environ.get("HARNEST_TICKET_REPO", "")
    nums = one_issue(words)
    named = flag_values(words, "--repo", "-R")
    if not issue or not repo or not nums or nums[0].lstrip("#") != issue or not named or named[-1] != repo:
        deny(
            "the delegate comments on and edits only the issue it rules on: `gh issue %s %s --repo %s ...`."
            % (sub, issue or "<n>", repo or "<repo>")
        )


def label_lookup(words, label):
    """Whether the issue this command names carries <label>, as GitHub says:
    True or False, or None when it can't say (no number, gh failing)."""
    nums = one_issue(words)
    if not nums:
        return None
    repo = flag_values(words, "--repo", "-R")
    return label_on(nums[0].lstrip("#"), repo[-1] if repo else "", label)


def label_on(num, repo, label):
    """label_lookup for an issue number (and repo, "" for gh's default)."""
    cmd = ["gh", "issue", "view", num, "--json", "labels", "--jq", '[.labels[].name] | index("%s") != null' % label]
    if repo:
        cmd += ["--repo", repo]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except Exception:
        return None
    if out.returncode != 0 or out.stdout.strip() not in ("true", "false"):
        return None
    return out.stdout.strip() == "true"


def issue_has_label(words, label):
    """True only when GitHub says so; any doubt is False (fails closed)."""
    return label_lookup(words, label) is True


def git_split(words):
    """(git's global options, the subcommand, its arguments, the dir from -C or None) of a git
    command, or None. Every global option is skipped (--no-pager, -P, --bare, --git-dir=x,
    --git-dir x, -c k=v, ...), so no option before it hides the subcommand; -C dirs compose."""
    if len(words) < 2 or os.path.basename(words[0]) != "git":
        return None
    i, at, opts = 1, None, []
    while i < len(words) and words[i].startswith("-"):
        if words[i] in GIT_VALUE_OPTS and i + 1 < len(words):
            if words[i] == "-C":
                at = os.path.join(at, words[i + 1]) if at else words[i + 1]
            opts += words[i : i + 2]
            i += 2
        else:
            opts.append(words[i])
            i += 1
    if i >= len(words):
        return None
    return opts, words[i], words[i + 1 :], at


def git_push_args(words):
    """(dir from -C or None, the push's arguments), or None if not a git push."""
    sp = git_split(words)
    if not sp or sp[1] != "push":
        return None
    return sp[3], sp[2]


def pushed_develop(words, cwd):
    """(checkout, source ref) when this is a push to develop, else None.
    A bare `git push [remote]`, or `git push <remote> HEAD`, counts when the
    checkout is on develop."""
    pa = git_push_args(words)
    if not pa:
        return None
    at, args = pa
    top = os.path.join(cwd, at) if at else cwd
    specs = [a for a in args if not a.startswith("-")][1:]  # after the remote
    for a in specs:
        src, _, dst = a.lstrip("+").rpartition(":")
        if dst in ("develop", "refs/heads/develop"):
            return top, src or dst
    if not specs or any(a.lstrip("+") in ("HEAD", "@") for a in specs):
        head = subprocess.run(
            ["git", "-C", top, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        if head == "develop" or push_lands_on_develop(top, "@{push}"):
            return top, "HEAD"
    for a in specs:  # `git push <remote> <branch>`: where that branch's push goes (its upstream...)
        if ":" not in a and a.lstrip("+") not in ("HEAD", "@") and push_lands_on_develop(top, a + "@{push}"):
            return top, a
    return None


def push_lands_on_develop(top, rev):
    """Whether rev (`@{push}`, `<branch>@{push}`) resolves to <remote>/develop in
    checkout top: where a push with no `:dst` really goes, which push.default
    (upstream, tracking) and the branch's upstream or pushRemote decide, not
    the branch's name. A rev git can't resolve goes nowhere git would push."""
    try:
        out = subprocess.run(
            ["git", "-C", top, "rev-parse", "--abbrev-ref", "--symbolic-full-name", rev],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()
        if not out.endswith("/develop"):
            return False
        remotes = subprocess.run(["git", "-C", top, "remote"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(out == r + "/develop" for r in remotes.split())


def push_rides_line(words, cwd):
    """Whether this push may update develop as of when it runs, not as the hook
    sees the checkout now: a push to develop, or one whose target is the
    checkout's current branch (a bare `git push`, `git push <remote> HEAD`),
    which an earlier `git checkout develop` or `cd` on the line can change.
    Such a push must be alone on its line: the gate checks the commit the
    line starts from, and a merge, commit or reset before it pushes another."""
    pa = git_push_args(words)
    if not pa:
        return False
    if pushed_develop(words, cwd):
        return True
    specs = [a for a in pa[1] if not a.startswith("-")][1:]
    return not specs or any(a.lstrip("+") in ("HEAD", "@") for a in specs)


# the only git global options an implementer push may carry (plus -C <dir>): none of them
# changes what is pushed, from which repository, or where
GIT_PUSH_OPTS_OK = (
    "--no-pager",
    "-P",
    "-p",
    "--paginate",
    "--literal-pathspecs",
    "--no-literal-pathspecs",
    "--glob-pathspecs",
    "--noglob-pathspecs",
    "--icase-pathspecs",
    "--no-optional-locks",
    "--no-replace-objects",
)
ASSIGNMENT = r"[A-Za-z_][A-Za-z0-9_]*=.*"
ENV_COMMANDS = ("export", "declare", "typeset", "readonly", "local", "unset")
_GIT_BUILTINS = []


def git_builtins():
    """git's built-in subcommands, which no alias can shadow (read once per hook call)."""
    if not _GIT_BUILTINS:
        try:
            out = subprocess.run(["git", "--list-cmds=builtins"], capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        _GIT_BUILTINS.append(set(out.split()))
    return _GIT_BUILTINS[0]


def git_alias_opts(words):
    """The alias.* keys a git command line defines (-c alias.x=..., --config-env alias.x=...)."""
    sp = git_split(words)
    if not sp:
        return []
    opts, keys = sp[0], []
    for i, o in enumerate(opts):
        v = opts[i + 1] if o in ("-c", "--config-env") and i + 1 < len(opts) else ""
        if o.startswith("--config-env="):
            v = o[len("--config-env=") :]
        if v.lower().startswith("alias."):
            keys.append(v.split("=")[0])
    return keys


def git_alias(words, cwd):
    """(words with a git alias expanded, the alias's shell text when it is a `!` alias,
    else None). A subcommand that isn't built in is looked up with `git config --get
    alias.<sub>` in the command's checkout, as git would, and expanded (chains too),
    so the push rules see the push an alias hides."""
    seen = set()
    for _ in range(10):
        sp = git_split(words)
        if not sp:
            return words, None
        opts, sub, args, at = sp
        if sub in seen or sub in git_builtins():
            return words, None
        seen.add(sub)
        top = os.path.join(cwd, at) if at else cwd
        try:
            r = subprocess.run(
                ["git", "-C", top, "config", "--get", "alias." + sub], capture_output=True, text=True, timeout=30
            )
        except (OSError, subprocess.TimeoutExpired):
            return words, None
        val = r.stdout.strip() if r.returncode == 0 else ""
        if not val:
            return words, None
        if val.startswith("!"):
            return words, val[1:]
        try:
            exp = shlex.split(val)
        except ValueError:
            exp = val.split()
        words = [words[0]] + opts + exp + args
    return words, None


def env_changes(segs):
    """What changes the environment on a line: NAME=value words in command position
    (before the command, or a line of only assignments), env's assignments and
    options (-i, -u NAME, ...), and export/declare/readonly/local/unset. Never a
    quoted argument (`git commit -m "HOME=/x"`)."""
    out = []
    for g in segs:
        i = 0
        while i < len(g):
            w, name = g[i], os.path.basename(g[i]).lower()
            if re.fullmatch(ASSIGNMENT, w):
                out.append(w.split("=")[0])
                i += 1
            elif w in SHELL_KEYWORDS:
                i += 1
            elif name in PREFIX_COMMANDS:
                i += 1
                while i < len(g) and g[i].startswith("-") and len(g[i]) > 1:
                    if name == "env":
                        out.append("env " + g[i])
                    i += 2 if g[i] in PREFIX_COMMANDS[name] else 1
            else:
                break
        if i < len(g) and os.path.basename(g[i]) in ENV_COMMANDS:
            out += [a.split("=")[0] for a in g[i + 1 :] if not a.startswith("-")] or [g[i]]
    return sorted(set(out))


# config a push reads that sends it somewhere other than what the command names
PUSH_CONFIG = r"^(remote\..*\.(push|pushurl|mirror)|url\..*\.(pushinsteadof|insteadof))$"
PUSH_CONFIG_KEY = re.compile(r"(remote|url|push|alias)\..+|branch\..+\.(pushremote|remote|merge)", re.I)


def implementer_push_problem(words, segs, cwd):
    """A push the develop gate can't see through: every branch (--all,
    --branches) or a glob refspec, either of which may carry develop; any git
    option before push but -C and the harmless ones (GIT_PUSH_OPTS_OK), or any
    environment change on the line (GIT_DIR, GIT_CONFIG_*, HOME,
    XDG_CONFIG_HOME, env -i, export, ...), which change what is pushed, which
    config is read or where while the gate reads the checkout and config the
    hook sees; or config in that checkout (any level) that redirects a push:
    a push refspec, push URL, mirror or URL rewrite."""
    pa = git_push_args(words)
    if not pa:
        return None
    opts, i = git_split(words)[0], 0
    while i < len(opts):
        if opts[i] == "-C":
            i += 2
        elif opts[i] in GIT_PUSH_OPTS_OK:
            i += 1
        else:
            return (
                "no %s on a git push: only -C <dir> and %s may come before push, since any other git "
                "option can change what is pushed or where, past the push gate. Run a plain `git push ...` "
                "from the checkout (`git -C <dir> push ...` for another)."
                % (opts[i].split("=")[0], ", ".join(GIT_PUSH_OPTS_OK))
            )
    env = env_changes(segs)
    if env:
        return (
            "no environment change (%s) on a line with a git push: it can change which repository, "
            "config (HOME, XDG_CONFIG_HOME, GIT_*) or transport the push uses, past the push gate. Run "
            "a plain `git push ...` as its own command." % ", ".join(env)
        )
    if any(a in ("--all", "--branches") for a in pa[1]):
        return "no `git push --all`: push the branch you mean (`git push origin develop`), so the push gate sees it."
    if any("*" in a for a in pa[1] if not a.startswith("-")):
        return "no glob refspec in a push: name the branch (`git push origin develop`), so the push gate sees it."
    top = os.path.join(cwd, pa[0]) if pa[0] else cwd
    try:
        r = subprocess.run(
            ["git", "-C", top, "config", "--get-regexp", PUSH_CONFIG], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        return "the push's git config in %s could not be read, so the push gate can't vouch for it." % top
    keys = sorted({l.split()[0] for l in r.stdout.splitlines() if l.strip()})
    if keys:
        return (
            "the git config of %s has %s: a push refspec, push URL, mirror or URL rewrite sends a push "
            "somewhere other than what the command names, past the push gate. Nothing was pushed. "
            "Remove it (`git config --unset <key>`, or ask Don if it is in ~/.gitconfig) and push "
            "again." % (top, ", ".join(keys))
        )
    return None


def config_write_problem(words):
    """A `git config` write (any scope, any form) to a key that decides where a
    push goes: remote.*, url.*, push.*, branch.*.pushremote/remote/merge; or an
    alias.*, which can hide a push behind another name.
    Reads, --unset and --remove-section (back to git's defaults) pass."""
    sp = git_split(words)
    if not sp or sp[1] != "config":
        return None
    args = sp[2]
    pos = [a for a in args if not a.startswith("-")]
    sub = pos[0] if pos else ""
    if any(a.startswith("--get") or a in ("-l", "--list") for a in args) or sub in ("get", "list"):
        return None
    if any(a in ("--unset", "--unset-all", "--remove-section") for a in args) or sub in ("unset", "remove-section"):
        return None
    rename = sub == "rename-section" or any(a.startswith("--rename") for a in args)
    keys = [
        a for a in pos if PUSH_CONFIG_KEY.fullmatch(a) or (rename and a.lower() in ("remote", "url", "push", "alias"))
    ]
    if keys:
        return (
            "no git config write to %s: remote.*, url.*, push.* and branch.*.(push)remote/merge decide "
            "where a push goes, and an alias.* can hide a push, which the push gate must see on the "
            "command line." % keys[0]
        )
    return None


def git_push_problem(words):
    pa = git_push_args(words)
    if not pa:
        return None
    args = pa[1]
    if any(
        a in ("-f", "--force", "--force-with-lease", "--mirror", "--delete", "-d") or a.startswith("--force")
        for a in args
    ):
        return "no force pushes, mirror pushes or remote branch deletion."
    for a in args:
        if a.startswith("+"):
            return "no force pushes (a +refspec is one)."
        dst = a.split(":")[-1]
        if a.startswith(":"):
            return "no remote branch deletion."
        if dst in ("master", "refs/heads/master"):
            return "never push to master; merge to develop and push develop."
    return None


# The UI's Playwright e2e (harnest#298): its fixture server takes a fixed port (8971,
# ui/playwright.config.ts), so two hand-offs on one box take turns on this lock. The offline
# tests point HARNEST_E2E_LOCK at their own file, so they never contend with a live hand-off.
E2E_LOCK = os.environ.get("HARNEST_E2E_LOCK") or os.path.join("/tmp", "harnest-dw-e2e.lock")
E2E_LOCK_SECS = 300


def e2e_failures(root, report):
    """Build the UI and run its Playwright e2e in root/ui, the JSON report written to report.
    The set of failing tests ("file > title > ..."), or None when no report came out (the
    suite could not run: no browser, a config or build error) with the output's tail."""
    ui = os.path.join(root, "ui")
    if os.path.exists(report):
        os.remove(report)
    b = subprocess.run(["npm", "run", "--silent", "build"], cwd=ui, capture_output=True, text=True)
    if b.returncode != 0:
        return None, "`npm run build` failed:\n" + (b.stdout + b.stderr)[-2000:]
    r = subprocess.run(
        ["npm", "run", "--silent", "e2e", "--", "--reporter=json"],
        cwd=ui,
        capture_output=True,
        text=True,
        env=dict(os.environ, PLAYWRIGHT_JSON_OUTPUT_FILE=report, CI="1"),
    )
    try:
        doc = json.load(open(report))
    except (OSError, ValueError):
        return None, "`npm run e2e` wrote no report (exit %d):\n%s" % (r.returncode, (r.stdout + r.stderr)[-2000:])
    failed = set()

    def walk(suite, path):
        for spec in suite.get("specs", []):
            name = " > ".join(path + [spec.get("title", "")])
            if any(t.get("status") == "unexpected" for t in spec.get("tests", [])):
                failed.add(name)
        for child in suite.get("suites", []):
            walk(child, path + [child.get("title", "")])

    for top_suite in doc.get("suites", []):
        walk(top_suite, [top_suite.get("title", "")])
    if r.returncode != 0 and not failed:
        return None, "`npm run e2e` failed (exit %d) with no failing test in its report:\n%s" % (
            r.returncode,
            (r.stdout + r.stderr)[-2000:],
        )
    return failed, ""


def e2e_lock():
    """The box's e2e turn, or a refusal after E2E_LOCK_SECS (another hand-off holds the port)."""
    fh = open(E2E_LOCK, "a")
    for _ in range(E2E_LOCK_SECS):
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except BlockingIOError:
            time.sleep(1)
    fh.close()
    deny(
        "another hand-off has run the UI's e2e for over %d s (its fixture server holds port 8971). "
        "Hand off again in a few minutes." % E2E_LOCK_SECS
    )


# Code slots push develop side by side (R17 1b). Gated one at a time, each gate reads the tip the
# last push left, so a slow gate no longer loses the race to a push that landed during it. The
# lock lives in the checkout's common git dir, which every code tree of it shares.
PUSH_LOCK_SECS = 900  # the wait for a turn, inside the hook's 1800 s with room for this push's own gate
# After a passing gate a detached holder keeps the turn until develop's tip is the pushed commit
# (the push runs after this hook exits), at most this long. The offline tests set 0: they never push.
PUSH_HOLD_SECS = (
    int(os.environ.get("HARNEST_PUSH_HOLD_SECS", "90"))
    if os.environ.get("HARNEST_PUSH_HOLD_SECS", "90").isdigit()
    else 90
)


def push_lock(checkout):
    """This checkout's push turn (an flock held for the gate), or a refusal after PUSH_LOCK_SECS."""
    common = subprocess.run(
        ["git", "-C", checkout, "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not common:
        return None  # not a checkout: the gate below has nothing to compare either
    fh = open(os.path.join(common, "harnest-push.lock"), "a")
    t0 = time.monotonic()
    said = False
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except BlockingIOError:
            if not said:
                print(
                    "harness guard: another code slot is gating its push to develop; waiting for the turn",
                    file=sys.stderr,
                )
                said = True
            if time.monotonic() - t0 > PUSH_LOCK_SECS:
                fh.close()
                deny(
                    "other code slots have held the push turn for over %d s (each gates its push to develop "
                    "in turn). Nothing landed. Push again in a few minutes." % PUSH_LOCK_SECS
                )
            time.sleep(2)


def hold_push_turn(fh, checkout, commit):
    """Keeps the push turn past this hook, in a detached child, until develop's tip is <commit> or
    PUSH_HOLD_SECS pass, so the next slot's gate reads the tip this push makes. The child closes
    stdin, stdout and stderr: the hook's caller waits on them, not on it."""
    if fh is None:
        return
    if PUSH_HOLD_SECS <= 0 or not os.environ.get("HARNEST_DEVELOP_REMOTE"):
        fh.close()
        return
    if os.fork():
        fh.close()  # the child's copy keeps the lock
        return
    try:
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        end = time.monotonic() + PUSH_HOLD_SECS
        while time.monotonic() < end and develop_tip(checkout) != commit:
            time.sleep(3)
    finally:
        os._exit(0)


def develop_tip(checkout):
    """The push gate's base: develop's tip on the remote (`git ls-remote` of
    HARNEST_DEVELOP_REMOTE, the ticket repo's URL from the target profile),
    which a fast-forward has as an ancestor, so failures already
    there (Don's pushes, PR merges) are not this session's. Never the
    checkout's origin/develop: the session can move that ref (update-ref, a
    crafted fetch refspec) onto a commit holding its own failure. Run outside
    the checkout with no global or system config, so no url.*.insteadOf
    redirects it. None,
    said on stderr, when the knob is unset or ls-remote fails: handoff_gate
    then falls back to HARNEST_BASE_COMMIT, the session's start."""
    url = os.environ.get("HARNEST_DEVELOP_REMOTE", "")
    tip, why = "", "HARNEST_DEVELOP_REMOTE is unset"
    if url:
        try:
            r = subprocess.run(
                ["git", "ls-remote", "--", url, "refs/heads/develop"],
                cwd="/",
                capture_output=True,
                text=True,
                timeout=60,
                # no config but the URL as given: no global or system url.*.insteadOf redirects it
                env=dict(
                    {k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                    GIT_CONFIG_GLOBAL="/dev/null",
                    GIT_CONFIG_NOSYSTEM="1",
                    GIT_TERMINAL_PROMPT="0",
                ),
            )
            out = r.stdout.split()
            if r.returncode == 0 and len(out) >= 2 and re.fullmatch(r"[0-9a-f]{40,64}", out[0]):
                tip = out[0]
        except (OSError, subprocess.TimeoutExpired):
            pass
        why = "`git ls-remote %s refs/heads/develop` failed" % url
    if not tip:
        print(
            "harness guard: %s, so the push gate for %s compares against HARNEST_BASE_COMMIT "
            "(the session's start)." % (why, checkout),
            file=sys.stderr,
        )
    return tip or None


def write_atomic(path, text):
    """A cache file another hand-off may read at the same moment: never half-written."""
    tmp = "%s.%d" % (path, os.getpid())
    with open(tmp, "w") as fh:
        fh.write(text)
    os.replace(tmp, path)


def handoff_gate(cwd, base=None, ref="HEAD", push=False):
    """No new pytest failures and no new ruff findings on ref, relative to
    base: HARNEST_BASE_COMMIT (origin/develop when the driver started the
    session) at the hand-off label; the origin/develop it lands on at a push
    of develop (push=True: a denial says nothing landed).

    Relative, not absolute, because develop is not always green: on
    2026-09-22 it failed two tests and ruff after a run of hand-offs each
    added a little, and an absolute gate would block every later hand-off
    for failures that issue didn't cause. ref is gated as committed: HEAD in
    the working tree (which must be clean), any other commit in a temporary
    worktree of it. The base's results are kept per base commit in the
    checkout's common git dir, shared by its worktrees (one base run per
    develop head, and a passing push's own run is kept as the base of the
    develop it makes); a pass is stamped per tree in this worktree's git dir, and
    counts for any base the stamped one descends from, so a hand-off after
    the push that landed the same tree costs nothing.
    """

    def git(*a, at=cwd):
        return subprocess.run(["git", "-C", at, *a], capture_output=True, text=True).stdout.strip()

    top = git("rev-parse", "--show-toplevel")
    tip_name = "develop's tip" if base else "the gate's base"  # else HARNEST_BASE_COMMIT, the session's start
    base = base or os.environ.get("HARNEST_BASE_COMMIT", "")
    if not top or not base or not git("rev-parse", "--verify", "-q", base + "^{commit}"):
        return  # no baseline to compare against: don't block on a guess
    commit = git("rev-parse", "--verify", "-q", ref + "^{commit}")
    if not commit:
        return  # git refuses to push what doesn't resolve
    what, landed = ("this push", " Nothing landed.") if push else ("this hand-off", "")

    def contains(old, new):
        return (
            subprocess.run(["git", "-C", top, "merge-base", "--is-ancestor", old, new], capture_output=True).returncode
            == 0
        )

    if push and not contains(base, commit):
        # not a fast-forward of develop: never left to git, since config (remote.*.push=+...) can
        # force it; and a pass against a base this commit lacks proves nothing, so nothing is stamped.
        # git never runs, so its refusal line is never printed: the denial carries it, so the agent's
        # "Landing on develop" and the driver's refused-push count (harness/landing.py) see one text.
        deny(
            "%s is not a fast-forward of develop (%s lacks %s %s).%s Fetch, merge "
            "origin/develop, and push again.\n ! [rejected] %s -> develop (non-fast-forward)"
            % (what, ref, tip_name, base[:10], landed, ref)
        )
    on_head = commit == git("rev-parse", "HEAD")
    if on_head and git("status", "--porcelain", "--untracked-files=no"):
        deny(
            "%s has uncommitted changes to tracked files.%s Commit (and merge/push develop) "
            "first, so what the tester verifies is what was tested." % (what, landed)
        )
    tree = git("rev-parse", commit + "^{tree}")
    gitdir = git("rev-parse", "--absolute-git-dir")
    common = os.path.join(top, git("rev-parse", "--git-common-dir", at=top))
    stamp = os.path.join(gitdir, "harnest-handoff-ok")
    if os.path.exists(stamp):
        done = open(stamp).read().split()
        if (
            len(done) == 2
            and done[0] == tree
            and (done[1] == base or (contains(base, done[1]) and contains(done[1], commit)))
        ):
            return
    py = os.path.join(top, "venv", "bin", "python")
    if not os.access(py, os.X_OK):  # fails closed, as a crash here would
        deny("%s can't be gated: %s has no venv/bin/python to run pytest.%s" % (what, top, landed))

    def worktree(wt, at):
        """A detached worktree of at, with the checkout's venv and ui/node_modules linked in."""
        subprocess.run(["git", "-C", top, "worktree", "remove", "--force", wt], capture_output=True)
        subprocess.run(["git", "-C", top, "worktree", "add", "--detach", wt, at], capture_output=True, check=True)
        os.symlink(os.path.join(top, "venv"), os.path.join(wt, "venv"))
        modules = os.path.join(top, "ui", "node_modules")
        if os.path.isdir(os.path.join(wt, "ui")) and os.path.isdir(modules):
            os.symlink(modules, os.path.join(wt, "ui", "node_modules"))

    def unworktree(wt):
        subprocess.run(["git", "-C", top, "worktree", "remove", "--force", wt], capture_output=True)

    root = top if on_head else os.path.join(gitdir, "harnest-ref-tree")
    if not on_head:
        worktree(root, commit)
    try:
        # ruff, on the .py files this work changed only.
        changed = [
            f
            for f in git("diff", "--name-only", "--diff-filter=d", base, commit, "--", "*.py").splitlines()
            if f.startswith(("dw/", "dw_mcp/", "tests/"))
        ]
        if changed:
            for args in (["check"], ["format", "--check"]):
                r = subprocess.run([py, "-m", "ruff", *args, *changed], cwd=root, capture_output=True, text=True)
                if r.returncode != 0 and "No module named ruff" not in r.stderr:
                    deny(
                        "`ruff %s` fails on files this work changed, as CI would.%s\n%s"
                        % (" ".join(args), landed, (r.stdout + r.stderr)[-2000:])
                    )

        # The UI's own checks, when this work touched ui/: CI runs them, and
        # before R14 nothing did between a hand-off and the release PR. Type
        # check, lint and unit tests - about 15 s. The build and e2e run after pytest, below.
        # Absolute rather than relative to the base, unlike pytest: they are
        # green on develop by CI's standard, and there is no per-test list to
        # compare. Skipped, not refused, where the checkout can't run them.
        ui_changed = git("diff", "--name-only", "--diff-filter=d", base, commit, "--", "ui/")
        ui_dir = os.path.join(root, "ui")
        ui_ready = os.path.isdir(os.path.join(ui_dir, "node_modules")) and bool(shutil.which("npm"))
        if ui_changed and ui_ready:
            for script in ("check", "lint", "test"):
                r = subprocess.run(["npm", "run", "--silent", script], cwd=ui_dir, capture_output=True, text=True)
                if r.returncode != 0:
                    deny(
                        "`npm run %s` fails in ui/ on files this work changed, as CI would.%s\n%s"
                        % (script, landed, (r.stdout + r.stderr)[-2000:])
                    )

        def failures(at):
            r = subprocess.run(
                [py, "-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider"],
                cwd=at,
                capture_output=True,
                text=True,
                env=dict(os.environ, PYTHONPATH=at),
            )
            return set(re.findall(r"^(?:FAILED|ERROR) (\S+)", r.stdout, re.M)), r

        base_file = os.path.join(common, "harnest-base-failures-" + base)
        if not os.path.exists(base_file):
            wt = os.path.join(gitdir, "harnest-base-tree")
            worktree(wt, base)
            try:
                base_failed, _ = failures(wt)
            finally:
                unworktree(wt)
            write_atomic(base_file, "\n".join(sorted(base_failed)) + "\n")
        base_failed = {l.strip() for l in open(base_file) if l.strip()}
        head_failed, r = failures(root)
        if r.returncode not in (0, 1):  # 2+ = interrupted, usage or collection error
            deny("pytest did not complete on %s (exit %d).%s\n%s" % (ref, r.returncode, landed, r.stdout[-2000:]))
        new = sorted(head_failed - base_failed)
        if new:
            deny(
                "tests that pass on %s fail on %s, so %s would cost the tester a cycle.%s "
                "Fix them first (a flaky one can be retried: rerun the command):\n%s"
                % (base[:10], ref, what, landed, "\n".join(new[:30]))
            )
        # A push that passes becomes develop's tip, the next push's base: its own run is that
        # base's run, so the next push runs only its tree, not this commit again. The list is
        # true of this commit whether or not the push lands.
        own_file = os.path.join(common, "harnest-base-failures-" + commit)
        if push and not os.path.exists(own_file):
            write_atomic(own_file, "\n".join(sorted(head_failed)) + "\n")

        # The UI's Playwright e2e (harnest#298), when this work touched ui/: until now only the
        # release PR's CI ran it, so a hand-off that broke a browser journey surfaced weeks and
        # many tickets later. Relative to the base, like pytest (one fixture server, real
        # browser; develop need not be green), the base run only when HEAD fails something,
        # then kept per base commit. A base
        # that cannot run it at all (no Chromium, an old tree with no e2e) skips it, as the
        # checks above skip a checkout that can't run them; a HEAD that can't is refused.
        if ui_changed and ui_ready and os.path.isfile(os.path.join(ui_dir, "playwright.config.ts")):
            report = os.path.join(gitdir, "harnest-e2e-report.json")
            e2e_base = os.path.join(common, "harnest-base-e2e-" + base)
            lock = e2e_lock()
            try:
                # HEAD first: on a green base (the usual case) one run is the whole cost, and the
                # base, about 5 minutes more, runs only when HEAD has a failure to compare.
                head_e2e, why = e2e_failures(root, report)
                if head_e2e is None or head_e2e:
                    if not os.path.exists(e2e_base):
                        wt = os.path.join(gitdir, "harnest-base-tree")
                        worktree(wt, base)
                        try:
                            failed = e2e_failures(wt, report)[0] if os.path.isdir(os.path.join(wt, "ui")) else None
                        finally:
                            unworktree(wt)
                        write_atomic(e2e_base, "UNRUNNABLE\n" if failed is None else "\n".join(sorted(failed)) + "\n")
                    base_lines = {l.strip() for l in open(e2e_base) if l.strip()}
                    if "UNRUNNABLE" not in base_lines:
                        if head_e2e is None:
                            deny("the UI's e2e ran on %s but not on %s.%s %s" % (base[:10], ref, landed, why))
                        new_e2e = sorted(head_e2e - base_lines)
                        if new_e2e:
                            deny(
                                "Playwright e2e tests that pass on %s fail on %s.%s (`npm run e2e` in ui/ shows "
                                "each; a flaky one can be retried: rerun the command):\n%s"
                                % (base[:10], ref, landed, "\n".join(new_e2e[:30]))
                            )
            finally:
                lock.close()
    finally:
        if not on_head:
            unworktree(root)
    with open(stamp, "w") as fh:
        fh.write(tree + " " + base + "\n")


def arch_gate(checkout, src, arch_approved=None):
    """dw's architecture at a hand-off or a push of develop: the hot zone,
    the metrics ratchet and, while frozen, new surface, on src's own commits
    (three dots from origin/develop; lib/freeze.py and lib/arch_ratchet.py
    hold the switches). arch_approved() asks GitHub whether the issue carries
    `arch-approved`, and is asked only when a rule could be waived by it;
    None when no issue is known (a push without HARNEST_ISSUE), which waives
    nothing and skips the new-surface rule, as before. The same gate at both
    moments, because a fix is usually merged and pushed before it's handed off."""
    if subprocess.run(["git", "-C", checkout, "rev-parse", "--git-dir"], capture_output=True).returncode:
        return
    is_frozen = freeze.frozen(checkout)
    found = freeze.violations(checkout, src, freeze.hot_zone(checkout, fetch=False), is_frozen)
    try:
        worse = arch_ratchet.check(checkout, src)
        worse_ui = arch_ratchet.check_ui(checkout, src)
    except arch_ratchet.ToolError as e:
        deny(str(e))
    except Exception as e:  # a traceback would be a non-blocking hook error: fail closed here instead
        deny(
            "dw's architecture ratchet could not run (%s: %s). It fails closed: fix the checkout (permissions, "
            "disk, node) and hand off again." % (type(e).__name__, e)
        )
    approved = []

    def is_approved():
        if not approved:
            approved.append(arch_approved is not None and arch_approved())
        return approved[0]

    problems = arch_ratchet.waiver_problems(checkout, worse, src) if worse and is_approved() else None
    waived = bool(worse) and problems == []
    problems_ui = (
        arch_ratchet.waiver_problems(checkout, worse_ui, src, arch_ratchet.UI_BASELINE)
        if worse_ui and is_approved()
        else None
    )
    waived_ui = bool(worse_ui) and problems_ui == []
    park = (
        "Don't work around it: `gh issue edit N --remove-label owner:<yours> --add-label owner:don "
        "--add-label stabilization`, then comment which rule fired (%s) and on which path, and stop."
    )
    # baseline.json in an approved rise is the waiver's to judge: refused below unless its paperwork holds
    hot = [
        p
        for r, p in found
        if r == "hot-zone"
        and not (problems is not None and p == arch_ratchet.BASELINE)
        and not (problems_ui is not None and p == arch_ratchet.UI_BASELINE)
    ]
    if hot:
        deny(
            "this work's own commits change %s, which dw is restructuring (docs/stabilization/hot-zone.txt "
            "on origin/develop; no label lifts this). %s" % (hot[0], park % "hot-zone")
        )
    new = [p for r, p in found if r == "new-surface"]
    if new and arch_approved is not None and not is_approved():
        deny(
            "dw is in its stabilization freeze (docs/stabilization/FREEZE on origin/develop), and this work's "
            "own commits add %s: new surface, which needs Don's `arch-approved` label on the issue. %s"
            % (new[0], park % "new-surface")
        )
    # Both ratchets in one refusal, so a fix to one is not handed off only to meet the other
    refused = []
    if worse and not waived:
        refused.append("dw's architecture ratchet: " + arch_ratchet.refusal(worse, problems))
    if worse_ui and not waived_ui:
        refused.append(
            "dw's UI architecture ratchet: "
            + arch_ratchet.refusal(
                worse_ui, problems_ui, arch_ratchet.UI_BASELINE, "the UI's architecture metrics", arch_ratchet.UI_HINTS
            )
        )
    if refused:
        deny(" | ".join(refused))


def merge_gated(cwd):
    """Whether a PR merge into develop must be refused: true while any of
    arch_gate's switches is on, since a merge on GitHub is never a push
    the gate sees. A switch that can't be read counts as on."""
    try:
        return (
            freeze.frozen(cwd)
            or bool(freeze.hot_zone(cwd, fetch=False))
            or arch_ratchet.active(cwd, fetch=False)
            or arch_ratchet.active(cwd, fetch=False, script=arch_ratchet.UI_SCRIPT)
        )
    except arch_ratchet.ToolError:
        return True


PR_MERGE_VALUE_FLAGS = "-R --repo -b --body -F --body-file -t --subject -A --author-email --match-head-commit".split()


def pr_merge_base(words):
    """The base branch of the PR a `gh pr merge [N]` or `gh api
    repos/O/R/pulls/N/merge` merges, as GitHub says; "" when it can't say.
    None when the command is neither."""
    if not (len(words) >= 2 and os.path.basename(words[0]) == "gh"):
        return None
    repo = flag_values(words, "--repo", "-R")
    if words[1:3] == ["pr", "merge"]:
        named, k = [], 3
        while k < len(words):  # as gh reads them: a value flag takes the next word, whatever it looks like
            if words[k] in PR_MERGE_VALUE_FLAGS:
                k += 1
            elif words[k][:1] != "-":
                named.append(words[k])
            elif re.match(r"-[^-R].", words[k]):  # -sb 7: which word is a value depends on the letters
                return ""
            k += 1
        if len(named) > 1 or not all(re.fullmatch(r"#?\d+", w) for w in named):
            return ""  # a branch, a URL or +7 names a PR too
        nums = [w.lstrip("#") for w in named]
        cmd = ["gh", "pr", "view", *nums, "--json", "baseRefName", "--jq", ".baseRefName"]
        cmd += ["--repo", repo[-1]] if repo else []
    elif words[1] == "api":
        m = next(
            (
                re.fullmatch(r"/?repos/([^/]+/[^/]+)/pulls/(\d+)/merge/?", w)
                for w in words[2:]
                if re.fullmatch(r"/?repos/[^/]+/[^/]+/pulls/\d+/merge/?", w)
            ),
            None,
        )
        if not m:
            return None
        cmd = ["gh", "pr", "view", m.group(2), "--repo", m.group(1), "--json", "baseRefName", "--jq", ".baseRefName"]
    else:
        return None
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except Exception:
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def session_called_mcp(transcript):
    try:
        with open(transcript) as fh:
            return any('"name":"mcp__dw__' in l.replace(" ", "") for l in fh)
    except OSError:
        return False


# a gate result (harnest:release-gate) or a waiver (harnest:release-waive)
RELEASE_MARKER = "harnest:release-"
# what signs and records those markers (lib/release_mac.py, harnest#140): the key,
# its ledger, and the script itself, which an agent could otherwise just run
RELEASE_KEY_WORDS = r"release_mac|\.config/harnest|release\.key|release-ledger|release_key_file"


UI_MARKER = "harnest:ui-review "
UI_MARKER_MSG = (
    "the harnest:ui-review marker is the loop driver's record of what a UI review reads; no agent writes one."
)


def carries_marker(words, marker):
    """True when a gh issue comment/create/edit's text holds the marker,
    given inline (--body/-b) or as a file (--body-file/-F) the hook can read."""
    if not any(is_gh_issue(words, sub) for sub in ("comment", "create", "edit", "close", "reopen")):
        return False
    if any(marker in b for b in flag_values(words, "--body", "-b", "--comment", "-c")):
        return True
    for path in flag_values(words, "--body-file", "-F"):
        try:
            if marker in open(resolve(path)).read():
                return True
        except OSError:
            pass
    return False


OPEN_PAREN_OK = " \t\r\n;&|($<>="  # what may stand right before an unquoted ( on a gh/git line


def skip_substitution(text, i):
    """Index just past the `)` that closes the `$(` at i (or the end of text)."""
    depth, k, n = 0, i + 1, len(text)
    while k < n:
        if text[k] == "(":
            depth += 1
        elif text[k] == ")":
            depth -= 1
            if depth == 0:
                break
        k += 1
    return k + 1


def glob_qualifier(text):
    """True when unquoted text holds what zsh could read as a glob qualifier: an
    unquoted `(` directly after a word or glob character (anything but
    whitespace, a separator, another `(`, or the `$`, `<`, `>`, `=` of a
    substitution), or a `(e:` / `(+` / `(#q` group. zsh applies a qualifier to a
    literal name too (`/tmp(e{cmd})`, any delimiter), and runs the code in
    e:...:, e{...} and +func while it expands the word, before gh or git sees it.
    Fail closed: a `(` that is a subshell, `$(`, `<(`, `=(`, `(( `, a case
    pattern or an array keeps its own rules. A `$(...)`, quoted or not, is read
    on its own by the same rule: its quotes are its own, not the line's."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if text[i : i + 2] == "$(":
            e = skip_substitution(text, i)
            if glob_qualifier(text[i + 2 : e - 1]):
                return True
            i = e
            continue
        if c == '"':
            k = i + 1
            while k < n and text[k] != '"':
                if text[k : k + 2] == "$(":
                    e = skip_substitution(text, k)
                    if glob_qualifier(text[k + 2 : e - 1]):
                        return True
                    k = e
                else:
                    k += 2 if text[k] == "\\" else 1
            i = k + 1
            continue
        if c == "(" and i > 0 and text[i - 1] not in OPEN_PAREN_OK:
            return True
        if re.match(r"\((?:e:|\+|#q)", text[i:]):
            return True
        i += 1
    return False


BACKTICK_MSG = (
    "backticks are not allowed in a gh or git command: put text with backticks in a "
    "\"$(cat <<'EOF' ... EOF)\" heredoc on a gh/git call alone on its line, or in a --body-file / -F file"
)


# binaries the guard names: on a case-insensitive filesystem (macOS APFS) GH, Git and BASH run
# them too, so every reader sees them lower-cased. Builtins (eval, source, command) stay as
# written: bash resolves those case-sensitively.


def fold_case(cmd):
    """cmd with every case variant of a binary the rules name lower-cased, in
    any quote state: what APFS runs for `GH issue close` is gh. Heredoc
    boundaries stay where bash puts them, read from cmd as written with an
    exact match (heredoc_keep): a header's delimiter word and the line that
    ends its body are kept as written, and so is a body line the fold would
    turn into its delimiter (GH under <<'gh'), so that no reader ends a body
    early, where a later line could open a header that swallows the real end."""
    out, at = [], 0
    for a, b in heredoc_keep(cmd):
        out.append(FOLDED.sub(lambda m: m.group(0).lower(), cmd[at:a]))
        out.append(cmd[a:b])
        at = b
    out.append(FOLDED.sub(lambda m: m.group(0).lower(), cmd[at:]))
    return "".join(out)


def heredoc_keep(text):
    """The (start, end) spans of text fold_case leaves as written: each
    heredoc header's operator and delimiter word, each body's ending line,
    and each body line that folding would make equal to its delimiter.
    They come from command_text's own scan of text as written, so headers
    and bodies are found by the one lexer every later reader uses."""
    keep = []
    command_text(text, keep)
    return sorted(keep)


def heredoc_header(text, i):
    r"""(end, delimiter, dash, quoted) of a heredoc operator at i, as bash reads
    it, or None: `<<` that is not part of `<<<` (a here-string), an optional
    `-`, blanks, then the delimiter word. The delimiter is the whole word with
    its quotes and backslashes removed, and it is quoted (the body is literal)
    if any quote or backslash was in it (<<"E"OF and <<E\OF end at EOF). None
    too for a header the guard cannot read the way bash does: a delimiter
    starting with $ (<<$'EOF', <<$"EOF"), a backslash inside its quotes
    (<<"EO\"F"), or a quote left open on the line. The caller then keeps the
    body as commands."""
    if text[i : i + 2] != "<<" or (i > 0 and text[i - 1] == "<") or text[i + 2 : i + 3] == "<":
        return None
    k, n = i + 2, len(text)
    dash = text[k : k + 1] == "-"
    k += dash
    while k < n and text[k] in " \t":
        k += 1
    if text[k : k + 1] == "$":
        return None
    word, quoted = [], False
    while k < n and text[k] not in " \t\n;|&<>()":
        c = text[k]
        if c in "'\"":
            e = text.find(c, k + 1)
            if e < 0 or "\n" in text[k:e] or "\\" in text[k:e]:
                return None
            word.append(text[k + 1 : e])
            quoted, k = True, e + 1
        elif c == "\\":
            word.append(text[k + 1 : k + 2])
            quoted, k = True, k + 2
        else:
            word.append(c)
            k += 1
    delim = "".join(word)
    return (k, delim, dash, quoted) if delim else None


HEREDOC_SHELLS = (
    "bash",
    "sh",
    "zsh",
    "dash",
    "ksh",
    "csh",
    "tcsh",
    "fish",
    "ash",
    "busybox",
)  # what runs a heredoc body it reads from stdin
RUNNERS = (
    "xargs",
    "sudo",
    "command",
    "builtin",
    "exec",
    "env",
    "nohup",
    "timeout",
    "nice",
    "time",
    "caffeinate",
    "watch",
    "parallel",
    "doas",
    "script",
    "chroot",
)  # run their argument
# every binary the rules name, in any case (fold_case): built from the registries so a shell or
# runner added to one is folded too; builtin and exec, which are no binaries here, stay as written
# (time and command are: /usr/bin/time, /usr/bin/command). The runner and prefix readers compare names
# case-blind anyway, so the fold is not what they rest on.
FOLDED_NAMES = frozenset(("gh", "git", "env", "xargs", "nohup", "timeout", "nice", *HEREDOC_SHELLS, *RUNNERS)) - {
    "builtin",
    "exec",
}
FOLDED = re.compile(r"(?<![\w.-])(?:" + "|".join(sorted(FOLDED_NAMES, key=len, reverse=True)) + r")(?![\w.-])", re.I)
# read-only filters a heredoc's output may be piped to without the body reaching a shell
PIPE_FILTERS = frozenset(
    "grep egrep fgrep tail head cut sort uniq wc tr cat jq column fold fmt nl tac rev paste less more "
    "md5sum shasum sha256sum base64 od hexdump xxd strings diff cmp".split()
)


def pipe_stages(text):
    """The text after each unquoted single | in text (not ||, not one inside
    quotes, $(...) or backticks): what a pipeline feeds its earlier stages to."""
    out, i, n, q, depth = [], 0, len(text), "", 0
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if q:
            q = "" if c == q else q
        elif c in "'\"`":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth = max(depth - 1, 0)
        elif c == "|" and not depth:
            if text[i + 1 : i + 2] == "|":
                i += 2
                continue
            out.append(i + 1)
        i += 1
    return [text[p:] for p in out]


def open_process_substitution(text):
    """True when text opens a <(, >( or =( (zsh) it does not close: a heredoc
    after it is inside the substitution, and its output is handed to the
    command before it as a file."""
    depth, i, n, q = 0, 0, len(text), ""
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if q:
            q = "" if c == q else q
        elif c in "'\"":
            q = c
        elif text[i : i + 2] in ("<(", ">(", "=(") and (i == 0 or text[i - 1] not in "<>=\\"):
            depth += 1
            i += 2
            continue
        elif c == "(" and depth:
            depth += 1
        elif c == ")" and depth:
            depth -= 1
        i += 1
    return depth > 0


def heredoc_fed(text, i, k, ls, tainted):
    """True when the body of the heredoc whose header spans text[i:k] may reach
    a shell, read as the header's whole line, from ls (the last newline outside
    quotes, so a quoted argument spanning lines is read whole): a shell (HEREDOC_SHELLS) as the
    command word of any simple command on the line, after unescaping and
    dequoting (b\\ash, "bash"), or a | after the header whose stage is not a
    plain read-only filter (| bash, | $SH, | xargs bash, | $(x), an empty
    stage). Fail closed: anything the line has that this cannot model keeps
    the body as commands."""
    le = text.find("\n", i)
    le = len(text) if le < 0 else le
    if i > 0 and text[i - 1].isdigit():
        return True  # exec 3<<'EOF': the body waits on a descriptor for whatever reads it next
    if i > 0 and text[i - 1] == "}":
        return True  # exec {fd}<<'EOF': the same, on a descriptor bash picks
    if open_process_substitution(text[ls:i]):
        return (
            True  # bash <(cat <<'EOF'), bash < <(...), source <(...), zsh =(...): the body reaches the shell as a file
        )
    segs, sure = raw_segments(text[ls:le])
    if not sure:
        return True
    for seg in segs:
        words = raw_words(seg)
        w = raw_command_word(words)
        if PLAIN_EXPANSION.fullmatch(w):
            name = re.match(r'"?\$\{?(\w+)', w).group(1)
            if "/" not in w and (name not in INTERPRETER_VARS or name in tainted):
                return True  # a command word from a variable may be a shell (SH=bash; $SH <<'EOF'); an
                # interpreter name cannot hold one (RESERVED_VAR_MSG), and $V/python is judged by its basename
        elif "$" in w or "`" in w:
            return True
        deq = [os.path.basename(UNQUOTE.sub("", x)).lower() for x in words]
        if not w and "exec" in deq:
            return True  # exec <<'EOF': the body becomes this shell's stdin, read by the next shell to start
        if os.path.basename(UNQUOTE.sub("", w)).lower() in HEREDOC_SHELLS:
            return True
        if any(d in RUNNERS for d in deq) and any(d in HEREDOC_SHELLS for d in deq):
            return True  # xargs -0 bash -c, sudo bash: the shell is an argument
    for stage in pipe_stages(text[k:le]):
        segs, sure = raw_segments(stage)
        w = raw_command_word(raw_words(segs[0])) if segs else ""
        if not sure or not re.fullmatch(r"[\w.+-]+", w) or os.path.basename(w) not in PIPE_FILTERS:
            return True
    return False


@_memo()
def command_text(text, keep=None):
    """text as written, less what is not a command: the body of a heredoc fed
    to anything but a shell. A quoted-delimiter body is dropped; an unquoted
    one keeps only its substitutions ($(...) and backticks), which run. The
    header goes too, so no later reader looks for a body that is gone. The
    body stays when heredoc_fed says a shell may read it, wrapped as a ( )
    group: a child shell's script, whose commands are read and whose
    assignments set nothing on this line. It also stays, as written, when
    heredoc_header cannot read the header the way bash does. <keep>, a list,
    collects the spans heredoc_keep needs for fold_case."""
    out, i, n, dq, pending, ls = [], 0, len(text), False, [], 0
    tainted = var_sets(text)[1]  # names this line sets by anything but a literal, read before any body is dropped
    while i < n:
        c = text[i]
        if c == "\\":
            out.append(text[i : i + 2])
            i += 2
        elif not dq and c == "'":
            e = text.find("'", i + 1)
            if e < 0:  # a quote left open: the rest stays live text, since nothing ends the quote (fail closed)
                out.append(" ")
                i += 1
                continue
            out.append(text[i : e + 1])
            i = e + 1
        elif c == '"':
            dq = not dq
            out.append(c)
            i += 1
        elif not dq and (h := heredoc_header(text, i)):
            k, delim, dash, quoted = h
            fed = heredoc_fed(text, i, k, ls, tainted)
            pending.append((delim, dash, quoted, fed))
            if keep is not None:
                keep.append((i, k))
            out.append(text[i:k] if fed else " ")  # a fed header stays; a dropped one goes with its body
            i = k
        elif not dq and c == "\n" and pending:
            k = i + 1
            for delim, dash, quoted, fed in pending:
                body = []
                while k < n:
                    e = text.find("\n", k)
                    e = n if e < 0 else e
                    line = text[k:e]
                    bline = line.lstrip("\t") if dash else line
                    if keep is not None and (
                        bline == delim or FOLDED.sub(lambda m: m.group(0).lower(), bline) == delim
                    ):
                        keep.append((k, e))  # its end, or a line the fold would make its end: as written
                    k = e + 1
                    if bline == delim:
                        break
                    body.append(line)
                if fed:  # a child shell's script: its commands are read, its assignments reach nothing here
                    # (a source/eval body runs in the current shell, which the wrapper does not model;
                    # no route through that was found, so it is kept for the child-shell case)
                    out.append("\n(\n" + "\n".join(body) + "\n)")
                elif not quoted:
                    out.extend("\n" + m.group(0) for m in SUBSTITUTION.finditer("\n".join(body)))
            pending = []
            out.append("\n")
            i = ls = k
        else:
            if c == "\n" and not dq:
                ls = i + 1
            out.append(c)
            i += 1
    return "".join(out)


def raw_segments(text):
    """(segments, sure): text split into its simple commands at unquoted ; &
    | ( ) and newlines, as raw text. Quotes, $(...), ${...} and backticks
    nest, and nothing inside one splits; the & of a redirection (2>&1, >&2,
    &>) is not a separator. sure is False when the split cannot be trusted:
    a `case` inside $(...) (its pattern's ) would close the $( early) or a
    nesting left open at the end. A caller then reads the text whole."""
    out, cur, stack, i, n, sure = [], [], [], 0, len(text), True
    while i < n:
        c, two, top = text[i], text[i : i + 2], (stack[-1] if stack else "")
        if c == "\\":
            cur.append(text[i : i + 2])
            i += 2
            continue
        if top != '"' and c == "'":
            e = text.find("'", i + 1)
            if e < 0:
                sure, e = False, n - 1
            cur.append(text[i : e + 1])
            i = e + 1
            continue
        if two in ("$(", "${"):
            stack.append(two)
            cur.append(two)
            i += 2
            continue
        if (
            "$(" in stack
            and re.match(r"(?<![\w.-])case(?![\w.-])", text[i:])
            and (i == 0 or not re.match(r"[\w.-]", text[i - 1]))
        ):
            sure = False
        if c == '"':
            stack.pop() if top == '"' else stack.append('"')
        elif c == "`":
            stack.pop() if top == "`" else stack.append("`")
        elif c == ")" and top == "$(":
            stack.pop()
        elif c == "}" and top == "${":
            stack.pop()
        elif (
            not stack
            and c in ";&|()\n"
            and not (c == "&" and ((i > 0 and text[i - 1] in "<>") or text[i + 1 : i + 2] == ">"))
        ):
            out.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    out.append("".join(cur))
    return [x for x in out if x.strip()], sure and not stack


def unescaped_backtick(text):
    """True when text holds a backtick no backslash escapes."""
    i, n = 0, len(text)
    while i < n:
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "`":
            return True
        i += 1
    return False


def gh_git_backtick(text):
    """True when a gh or git command holds a backtick no backslash escapes, in
    any quote state: the guard reads a quoted string as one word, but a
    backtick in double quotes runs its command first (zsh glob qualifiers
    included), and telling a single-quoted backtick from a live one means
    tracking quotes the way the shell does, which has fooled it before. So
    any backtick in a gh/git segment is refused. Other commands on the line
    (a sed script, a python heredoc) may hold them: heredoc bodies not fed to
    a shell are cut first (command_text), a rewritten heredoc body has its
    backticks escaped (text), and a heredoc written to a body file is cut
    before this runs. A split raw_segments is not sure of reads the line
    whole."""
    ct = command_text(text)
    segs, sure = raw_segments(ct)
    if not sure:
        return bool(re.search(GH_WORD, ct)) and unescaped_backtick(ct)
    return any(re.search(GH_WORD, seg) and unescaped_backtick(seg) for seg in segs)


@_memo(list)
def raw_words(seg):
    """seg split at unquoted blanks into words as written (quotes kept);
    quotes, $(...), ${...} and backticks nest."""
    out, cur, stack, i, n = [], [], [], 0, len(seg)
    while i < n:
        c, two, top = seg[i], seg[i : i + 2], (stack[-1] if stack else "")
        if c == "\\":
            cur.append(seg[i : i + 2])
            i += 2
            continue
        if top != '"' and c == "'":
            e = seg.find("'", i + 1)
            e = n - 1 if e < 0 else e
            cur.append(seg[i : e + 1])
            i = e + 1
            continue
        if two in ("$(", "${"):
            stack.append(two)
            cur.append(two)
            i += 2
            continue
        if c == '"':
            stack.pop() if top == '"' else stack.append('"')
        elif c == "`":
            stack.pop() if top == "`" else stack.append("`")
        elif c == ")" and top == "$(":
            stack.pop()
        elif c == "}" and top == "${":
            stack.pop()
        elif not stack and c in " \t\r":
            if cur:
                out.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    if cur:
        out.append("".join(cur))
    return out


# $VAR or "$VAR" alone, or a path under one whose last part is literal ($V/bin/python,
# "$VENV/bin/pytest"): the expansion cannot reach the command's basename
PLAIN_EXPANSION = re.compile(r'(\$(?:\w+|\{\w+\})(?:/[\w.+-]+)*)|"(\$(?:\w+|\{\w+\})(?:/[\w.+-]+)*)"')
BUILT_COMMAND_MSG = "a command name may not be built from an expansion or quotes: write the command name literally."


def raw_command_word(words):
    """The command word of a segment's raw words: past assignments, shell
    keywords, redirections and prefix commands with their options."""
    i = 0
    while i < len(words):
        w = words[i]
        if w in SHELL_KEYWORDS or re.match(r"[A-Za-z_][A-Za-z0-9_]*=", w):
            i += 1
        elif re.fullmatch(r"\d*(?:[<>]+|&>|>&|<&)", w):
            i += 2  # a redirection operator, then its target
        elif re.match(r"\d*(?:[<>]|&>)", w):
            i += 1
        elif w.lower() in PREFIX_COMMANDS:
            w = w.lower()
            i += 1
            while i < len(words) and words[i].startswith("-") and len(words[i]) > 1:
                i += 2 if words[i] in PREFIX_COMMANDS[w] else 1
            if w == "timeout" and i < len(words) and re.fullmatch(r"[0-9.]+[smhd]?", words[i]):
                i += 1
        else:
            return w
    return ""


INTERPRETER_VARS = frozenset(("PY", "PYTHON", "VENV", "V"))  # the names the logs use for an interpreter path
VAR_COMMAND_MSG = (
    "a command name may not come from a variable unless it is set to a literal on this line "
    "(before the use, in the same shell), or names an interpreter: PY, PYTHON, VENV, V. Write the command name literally."
)
RESERVED_VAR_MSG = (
    "PY, PYTHON, VENV and V name an interpreter path and may run as a command on a later line: "
    "set one only to a literal (no $, backtick, read, +=, for)."
)
SETTERS = ("read", "mapfile", "readarray", "getopts", "let", "for", "select", "printf", "unset")
EXPORTERS = ("export", "local", "declare", "typeset", "readonly")
WILD = ("eval", "source", ".")  # may set any variable
NAME = r"[A-Za-z_]\w*"


@_memo(bytearray)
def single_quoted_mask(text):
    """mask[i] is True where text[i] is inside single quotes or $'...': what
    bash never substitutes in."""
    mask, i, n, dq = bytearray(len(text)), 0, len(text), False
    while i < n:
        c, two = text[i], text[i : i + 2]
        if c == "\\":
            i += 2
        elif not dq and (c == "'" or two == "$'"):
            k = i + (2 if two == "$'" else 1)
            while k < n and text[k] != "'":
                k += 2 if two == "$'" and text[k] == "\\" else 1
            for j in range(i, min(k + 1, n)):
                mask[j] = 1
            i = k + 1
        elif c == '"':
            dq = not dq
            i += 1
        else:
            i += 1
    return mask


def live_substitutions(text):
    """(inner text, start) of each $(...) and `...` in text outside single
    quotes: the ones that run."""
    mask = single_quoted_mask(text)
    return [
        (m.group(1) if m.group(1) is not None else m.group(2), m.start())
        for m in SUBSTITUTION.finditer(text)
        if not mask[m.start()]
    ]


COMPOUND_OPEN = ("{", "if", "while", "until", "for", "select", "case")
COMPOUND_CLOSE = ("}", "fi", "done", "esac")


@_memo(copy.deepcopy)
def top_statements(text):
    """(statements, groups) for text at nesting depth 0. A statement is
    (text, start, same_shell) for each simple command, split at unquoted ; &
    | && || |& and newlines; same_shell is False when bash runs it in a
    subshell: a pipeline's stage, a background job, or a { } / if / while /
    for / case compound that is piped or backgrounded as a whole. groups is
    (inner text, start) of each bare ( ) subshell, which the statements skip
    over."""
    pieces, groups, start, stack, i, n = [], [], 0, [], 0, len(text)
    seps = []  # the separator after each piece

    def emit(end, sep):
        nonlocal start
        if text[start:end].strip():
            pieces.append([text[start:end], start, True])
            seps.append(sep)
        elif seps:
            seps[-1] = sep if sep in ("|", "&") or seps[-1] not in ("|", "&") else seps[-1]

    while i < n:
        c, two, top = text[i], text[i : i + 2], (stack[-1] if stack else "")
        if c == "\\":
            i += 2
            continue
        if (not top or top[0] != '"') and c == "'":
            e = text.find("'", i + 1)
            i = n if e < 0 else e + 1
            continue
        if two in ("$(", "${"):
            stack.append((two, i))
            i += 2
            continue
        if c == '"':
            stack.pop() if top and top[0] == '"' else stack.append(('"', i))
        elif c == "`":
            stack.pop() if top and top[0] == "`" else stack.append(("`", i))
        elif c == ")" and top and top[0] in ("$(", "("):
            if top[0] == "(" and len(stack) == 1:
                groups.append((text[top[1] + 1 : i], top[1] + 1))
            stack.pop()
        elif c == "}" and top and top[0] == "${":
            stack.pop()
        elif c == "(" and not stack:
            stack.append(("(", i))
        elif not stack and (two in ("&&", "||", "|&") or c in ";|&\n"):
            if c == "&" and ((i > 0 and text[i - 1] in "<>") or text[i + 1 : i + 2] == ">"):
                i += 1
                continue
            sep = two if two in ("&&", "||", "|&") else c
            emit(i, "|" if sep == "|&" else sep)
            i += len(sep)
            start = i
            continue
        i += 1
    emit(n, "")
    # a piped or backgrounded statement, and every statement of a compound that is
    # piped or backgrounded as a whole (or fed by a pipe), runs in a subshell
    open_at = []  # (index of the opening piece, fed by a pipe)
    for k, (piece, _, _) in enumerate(pieces):
        words = raw_words(piece)
        before = seps[k - 1] if k else ""
        if before == "|" or seps[k] in ("|", "&"):
            pieces[k][2] = False
        j = 0
        while j < len(words) and words[j] in SHELL_KEYWORDS and words[j] not in COMPOUND_OPEN:
            j += 1
        lead = words[j] if j < len(words) else ""
        if lead in COMPOUND_OPEN:
            open_at.append((k, before == "|"))
        elif lead in COMPOUND_CLOSE and open_at:
            k0, fed = open_at.pop()
            if fed or seps[k] in ("|", "&"):
                for m in range(k0, k + 1):
                    pieces[m][2] = False
    for k0, _ in open_at:  # a compound left open: nothing in it is surely set
        for m in range(k0, len(pieces)):
            pieces[m][2] = False
    return [tuple(x) for x in pieces], groups


NOT_A_LITERAL_COMMAND = ("gh", "git", *HEREDOC_SHELLS, *RUNNERS, "eval", "source", ".")


def literal_value(word):
    r"""True when the assignment word NAME=value sets a plain literal a command
    word may come from: no $ or backtick; dequoted, a path of [\w./+-] only
    (no blank, glob or IFS character to split or expand); and a basename that
    is not gh, git, a shell or a command runner, which would read a heredoc
    or a -c script the rules cannot see."""
    value = word.split("=", 1)[1]
    deq = UNQUOTE.sub("", value)
    return (
        not re.search(r"[$`]", value)
        and bool(re.fullmatch(r"[\w./+-]*", deq))
        and os.path.basename(deq) not in NOT_A_LITERAL_COMMAND
    )


ASSIGN = re.compile(r"(" + NAME + r")(\[[^]]*\])?(\+?)=")


@_memo(copy.deepcopy)
def var_sets(text):
    """(literal, tainted, sublit, wild) for text: literal maps a name to the
    start of its first plain `NAME=literal` assignment statement (alone, or
    after export/local/declare without options, at depth 0, in the same
    shell); tainted holds every name this shell sets any other way: a
    standalone assignment with a $ or backtick, +=, an array element, read,
    mapfile, readarray, getopts, let, unset (any name-like word of those),
    printf -v, for/select's variable, declare/local/typeset with options
    (declare -n), and ${NAME:=}. A prefix or argument NAME=word (env V=1 cmd,
    echo V=1) sets nothing and taints nothing. sublit holds every name a
    substitution or ( ) subshell sets, literal or not, which the outer shell
    never sees; wild is the end of the last eval/source/. statement, which may
    set anything, or -1."""
    literal, tainted, sublit, wild = {}, set(), set(), -1
    mask = single_quoted_mask(text)
    tainted |= {m.group(1) for m in re.finditer(r"\$\{(" + NAME + r"):?=", text) if not mask[m.start()]}
    statements, groups = top_statements(text)
    for piece, start, same in statements:
        words = raw_words(piece)
        k = 0
        while k < len(words) and words[k] in SHELL_KEYWORDS:
            k += 1
        words = words[k:]
        if not words:
            continue
        deq = [UNQUOTE.sub("", w) for w in words]
        if deq[0] in WILD:
            wild = start + len(piece)
        exporter = words[0] in EXPORTERS and not any(w.startswith("-") for w in words[1:])
        if exporter:
            words, deq = words[1:], deq[1:]
        assigns = bool(words) and all(ASSIGN.match(d) for d in deq)
        if assigns or exporter:  # an assignment statement, or export's words (which assign even quoted)
            for w, d in zip(words, deq, strict=True):
                m = ASSIGN.match(d)
                if not m:
                    continue
                raw = ASSIGN.match(w)  # a literal counts only unquoted: "PY=x" alone is a command, not a set
                if assigns and same and raw and not m.group(2) and not m.group(3) and literal_value(w):
                    literal.setdefault(m.group(1), start)
                else:
                    tainted.add(m.group(1))
            if assigns:
                continue
        k = 0  # past prefix assignments (IFS= read) and command/builtin, to the command itself
        while k < len(deq) and (ASSIGN.match(deq[k]) or deq[k] in ("command", "builtin")):
            k += 1
        head, rest = (deq[k], deq[k + 1 :]) if k < len(deq) else ("", [])
        if head == "printf":
            for j, d in enumerate(rest):
                if d == "-v" and j + 1 < len(rest):
                    tainted.add(rest[j + 1])
                elif d.startswith("-v") and len(d) > 2:
                    tainted.add(d[2:])
        elif head in ("for", "select"):
            tainted.update(rest[:1])
        elif head in SETTERS or (head in EXPORTERS and any(d.startswith("-") for d in rest)):
            for d in rest:
                if m := ASSIGN.match(d):
                    tainted.add(m.group(1))
                elif re.fullmatch(NAME, d):
                    tainted.add(d)
    for inner, _ in live_substitutions(text) + groups:
        lit, tnt, sub, _ = var_sets(inner)
        sublit |= set(lit) | tnt | sub
    return literal, tainted, sublit, wild


RUNNER_FLAGS = ("-exec", "-execdir", "-ok", "-okdir")  # find's: the words after one are a command


# runners whose options can be skipped to the command they run: only that word is held to the built-word
# rule after one (its arguments are the command's own); after any other runner every word is
RUNNER_OPTS = {
    "timeout": ("-s", "-k", "--signal", "--kill-after"),
    "nice": ("-n", "--adjustment"),
    "nohup": (),
    "sudo": ("-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "-T", "--user", "--group"),
    "env": ("-u", "-C", "-P", "-S", "--unset", "--chdir"),
    "caffeinate": ("-t", "-w"),
}


def runner_word_rule(seg):
    """The words of <seg>: any of them with a backslash that names a folded
    binary (G\\H, the shell drops it after the fold ran) is refused. After a
    runner, a word built from quotes or an expansion ("G"H, ${G}h, $(echo
    gh)) is refused when it names a folded binary or holds a $ or backtick
    outside single quotes: for timeout, nice, nohup, sudo, env and caffeinate
    only the command word they run (past their options, assignments and a
    timeout's duration), for xargs, find -exec, parallel, watch and the rest
    every word, since where their command starts is not known."""
    words = [x.replace("\\\n", "") for x in raw_words(seg)]
    names = [os.path.basename(UNQUOTE.sub("", x)).lower() for x in words]

    def built(x, name, command_word=False):
        if not re.search(r"[$'\"`\\]", x):
            return False
        # a single-quoted $ is text to the command word's runner, but a shell it hands words to evaluates it
        live = re.sub(r"'[^']*'", "", x) if command_word else x
        return name in FOLDED_NAMES or bool(re.search(r"[$`]", live))

    for x, name in zip(words, names, strict=True):
        if "\\" in x and name in FOLDED_NAMES:
            deny(BUILT_COMMAND_MSG)
    i, every = 0, False
    while i < len(words):
        x, name = words[i], names[i]
        if every and not ASSIGN.match(x) and built(x, name):
            deny(BUILT_COMMAND_MSG)
        i += 1
        if every:
            continue
        if name in RUNNER_OPTS:
            opts, known = RUNNER_OPTS[name], True
            while i < len(words) and (ASSIGN.match(words[i]) or (words[i].startswith("-") and len(words[i]) > 1)):
                w = words[i]
                if ASSIGN.match(w) or (w.startswith("--") and "=" in w):
                    i += 1
                elif w in opts:
                    i += 2
                else:  # an option the table does not know may take the next word: where the command is is unknown
                    known = False
                    break
            if known and name == "timeout":
                if i < len(words) and re.fullmatch(r"[0-9.]+[smhd]?", words[i]):
                    i += 1
                else:
                    known = False  # 1e2, 0x10, inf: not a duration this reads
            if not known:
                every = True
                continue
            if i < len(words) and built(words[i], names[i], command_word=True):
                deny(BUILT_COMMAND_MSG)
            continue  # the command word itself may be a runner: read on from it
        if name in RUNNERS or x in RUNNER_FLAGS:
            every = True


def built_command_rule(text, depth=0, env=None, base=0):
    """Refuse a command word built at run time: one that starts with a
    backtick or $(, or that mixes an expansion or a quote with literal
    characters ($G""h, "g"h, g'h', ${G}h). The guard reads the word it
    sees, and bash runs the one it builds. A plain $VAR, "$VAR" or
    $VAR/literal/path passes only when VAR is set to a plain literal earlier
    on this line, in the same shell, and nowhere set another way (var_sets),
    or when VAR names an interpreter (INTERPRETER_VARS) and no eval/source
    ran: an allowlist, since a deny-list of setters kept losing to shell
    grammar. An interpreter name this shell sets any other way is refused
    outright: it may run as a command on a later line. Read in every live
    substitution and ( ) subshell too, each with its own assignments, since
    each holds commands of its own."""
    ct = command_text(text) if depth == 0 else text  # inner texts come from processed text: bodies are decided
    literal, tainted, sublit, wild = var_sets(ct)
    if depth == 0:
        if tainted & INTERPRETER_VARS:
            deny(RESERVED_VAR_MSG)
        env = ({}, set(), -1)
    out_lit, out_tnt, out_wild = env
    literal = {**out_lit, **{k: v + base for k, v in literal.items()}}
    tainted = out_tnt | tainted
    wild = max(out_wild, wild if wild < 0 else wild + base)
    groups = top_statements(ct)[1]
    outer = ct
    for inner, at in groups:  # a ( ) subshell is read on its own, below
        outer = outer[:at] + " " * len(inner) + outer[at + len(inner) :]
    idx = 0
    for seg in raw_segments(outer)[0]:
        idx = outer.find(seg, idx)
        pos = idx + base
        w = raw_command_word(raw_words(seg))
        if not w:
            runner_word_rule(seg)
            continue
        if PLAIN_EXPANSION.fullmatch(w):
            runner_word_rule(seg)
            name = re.match(r'"?\$\{?(\w+)', w).group(1)
            set_here = name in literal and wild < literal[name] < pos
            if name in tainted or name in sublit or not (set_here or (name in INTERPRETER_VARS and wild < 0)):
                deny(VAR_COMMAND_MSG)
            continue
        if w[0] == "`" or w.startswith("$(") or re.search(r"[$'\"`\\]", re.sub(r"^(?:\\\n)+", "", w)):
            deny(BUILT_COMMAND_MSG)
        runner_word_rule(seg)
    if depth < 8:
        for inner, at in live_substitutions(ct) + groups:  # live ones: a single-quoted `x` is text
            built_command_rule(inner, depth + 1, (literal, tainted, wild), at + base)


def glob_rule(text):
    """glob_qualifier over every line, every role (a qualifier runs its code
    whatever command the word belongs to), and over each backtick's text,
    quoted or not: a backtick in double quotes runs its own command words."""
    lt = live_text(command_text(text), heredocs=False)
    if glob_qualifier(lt) or any(
        glob_qualifier(live_text(m.group(2), heredocs=False))
        for m in SUBSTITUTION.finditer(lt)
        if m.group(2) is not None
    ):
        deny("zsh glob qualifiers are not allowed (a ( glued to a word): quote the word or add a space.")


def marker_through_punctuation(cmd):
    """The release marker on a gh line, read through quotes, $(, ), backticks and
    backslashes, or `harnest:release` with an expansion or quote straight after it."""
    if not re.search(r"(?<![\w.-])gh(?![\w.-])", UNQUOTE.sub("", cmd)):
        return False
    bare = re.sub(r"\$\(|[)`\"'\\]", "", cmd)
    return RELEASE_MARKER in cmd or RELEASE_MARKER in bare or bool(re.search(r"harnest:release[$`\"'\\]", cmd))


BODY_MSG = "a body must be literal, a quoted heredoc, or --body-file: no variables or substitutions"
BODY_FLAGS = ("--body", "-b", "--title", "-t")
BODY_PREFIXES = ("--body=", "--title=", "body=", "title=", "--field=body=", "--raw-field=body=")
BODY_PREFIXES += ("-fbody=", "-Fbody=", "-ftitle=", "-Ftitle=", "--field=title=", "--raw-field=title=")


def body_words(body):
    """The words of a gh segment (shell_words dicts) that are an inline body or title."""
    out = []
    for k, x in enumerate(body):
        d = x["deq"]
        if (k and body[k - 1]["deq"] in BODY_FLAGS) or d.startswith(BODY_PREFIXES):
            out.append(x)
        elif re.match(r"-[bt][^-]", d):  # pflag's attached -bVALUE / -tVALUE
            out.append(x)
    return out


def body_rule(body):
    """An inline gh body or title is literal text (or the quoted "$(cat <<'EOF' ...)"
    heredoc, already rewritten to its literal text): no $ or backtick bash would
    expand. A computed body goes in a file, through --body-file."""
    for x in body_words(body):
        if re.search(r"[$`]", live_text(x["raw"])):
            deny(BODY_MSG)


def suite_request(words):
    """A suite-change request on the harness repo: `gh issue create --repo
    <HARNEST_HARNESS_REPO>` labeled exactly suite + status:needs-approval.
    The one filing a consumer on another server may make there."""
    repo = flag_values(words, "--repo", "-R")
    labels = sorted(l for v in flag_values(words, "--label", "-l") for l in v.split(","))
    return (
        is_gh_issue(words, "create")
        and bool(repo)
        and repo[-1] == os.environ.get("HARNEST_HARNESS_REPO", "dkackman/harnest")
        and labels == ["status:needs-approval", "suite"]
    )


def other_target():
    """The server this session's loop or run targets, when it isn't lem."""
    t = os.environ.get("HARNEST_TARGET", "lem")
    return "" if t in ("", "lem") else t


def own_host():
    """The ssh host of this session's target (HARNEST_TARGET_HOST, set by the
    driver from target_row), short and lowercased; "" when unknown."""
    return os.environ.get("HARNEST_TARGET_HOST", "").split(".")[0].lower()


def ssh_host(words):
    """The destination host of an ssh command line, short and lowercased:
    the first argument that isn't an option or an option's value."""
    i, takes = 1, set("bcDEeFIiJLlmOoPpQRSWw")
    while i < len(words):
        w = words[i]
        if w.startswith("-") and len(w) > 1:
            i += 2 if (w[-1] in takes and len(w) == 2) else 1
            continue
        return w.split("@")[-1].split(".")[0].lower()
    return ""


def claim_rule(words, target):
    """target: labels are the driver's claims; the one an agent adds is the
    hand-over from another server to lem."""
    claims = [l for l in flag_values(words, "--add-label") if l.startswith("target:")]
    if not claims:
        return
    if target and claims == ["target:lem"] and "target:" + target in flag_values(words, "--remove-label"):
        return
    deny(
        "target: labels are the loop driver's claims. The one change a session makes is "
        "the hand-over to lem: --remove-label target:<this server> --add-label target:lem."
    )


def session_tree():
    """The session's own harnest worktree (R17 "Suite edits"; HARNEST_SESSION_TREE, set by the
    driver, absolute): a detached checkout of main that the tester or curator edits the suite
    files in. "" when the session has none."""
    tree = os.environ.get("HARNEST_SESSION_TREE", "")
    return os.path.realpath(tree) if os.path.isabs(tree) else ""


def session_base():
    """The add-only baseline for the session's worktree: HARNEST_SESSION_BASE, the full 40-hex
    main sha the driver checked the tree out at (never the tree's own HEAD, which a session
    could move, nor a ref name, which can resolve elsewhere). "" when it is unset or not such a
    sha: the caller fails closed."""
    base = os.environ.get("HARNEST_SESSION_BASE", "")
    return base if re.fullmatch(r"[0-9a-f]{40}", base) else ""


def harness_root_of(full, roots):
    """The innermost of <roots> (realpaths) that holds <full>, or "": a session tree is judged
    as a root of its own even if it sat inside HARNEST_ROOT."""
    held = [r for r in roots if r and os.path.commonpath([r, full]) == r]
    return max(held, key=len) if held else ""


def target_file_rule(path, cwd, target, role):
    """Refuse a write to lem's suite or perf files from a non-lem session, in the main
    checkout or the session's own worktree."""
    full = os.path.realpath(os.path.join(cwd, path))
    root = harness_root_of(full, [os.path.realpath(os.environ.get("HARNEST_ROOT", "")), session_tree()])
    if not root:
        return
    parts = os.path.relpath(full, root).split(os.sep)
    if len(parts) == 1 and parts[0].startswith("regression-suite-") and parts[0].endswith(".md") and role != "tester":
        deny(
            "on the %s server the suite files are read-only: every case in them runs on lem, "
            "so propose a case in the issue or comment instead." % target
        )
    # regression-results/ (the drivers' outcome ledger) is split by server the same way
    for d in ("regression-perf", "regression-results"):
        if parts[0] == d and len(parts) > 1 and not (len(parts) > 2 and parts[1] == target):
            deny(
                "on the %s server, readings go to %s/%s/<case>.jsonl; the rest of "
                "%s/ is another server's history." % (target, d, target, d)
            )


def suite_add_only_rule(tool, tool_input, cwd):
    """Refuse a consumer Edit/Write that drops or rewrites a committed suite line, bar `pending:`,
    or any committed perf/result reading (regression-perf/**.jsonl, regression-results/**.jsonl;
    harnest#294). A file in the session's own worktree is held to the commit that worktree has out."""
    main_root = os.path.realpath(
        os.environ.get("HARNEST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    )
    full = os.path.realpath(os.path.join(cwd, tool_input.get("file_path", "")))
    name, root = os.path.basename(full), os.path.dirname(full)
    tree = session_tree()
    base = next((b for b in (tree, main_root) if b and (root == b or root.startswith(b + os.sep))), "")
    rel = os.path.relpath(full, base) if base else ""
    suite = bool(base) and root == base and name.startswith("regression-suite-") and name.endswith(".md")
    readings = (
        bool(base) and rel.split(os.sep)[0] in ("regression-perf", "regression-results") and name.endswith(".jsonl")
    )
    if not (suite or readings):
        return
    rev = "HEAD"
    if tree and base == tree:
        rev = session_base()
        if not rev:
            deny(
                "this session's suite tree (HARNEST_SESSION_TREE) has no usable HARNEST_SESSION_BASE "
                "(the driver sets it to the full 40-hex sha the tree was made at), so the add-only "
                "check has no baseline and the edit is refused. This is a driver fault: say so in "
                "your report rather than editing the suite."
            )
    try:
        committed = subprocess.run(
            ["git", "-C", base, "show", rev + ":" + rel], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return
    if committed.returncode != 0:
        return  # a suite file the last commit doesn't hold: nothing to remove
    if tool == "Write":
        after = tool_input.get("content", "")
    else:
        try:
            with open(full, encoding="utf-8") as f:
                before = f.read()
        except OSError:
            return
        old, new = tool_input.get("old_string", ""), tool_input.get("new_string", "")
        if not old or old not in before:
            return  # the Edit itself fails
        after = before.replace(old, new) if tool_input.get("replace_all") else before.replace(old, new, 1)
    left = {}
    for line in after.splitlines():
        left[line] = left.get(line, 0) + 1
    for line in committed.stdout.splitlines():
        if left.get(line, 0):
            left[line] -= 1
        elif readings:
            deny(
                "perf and result readings are append-only: this %s drops or rewrites a committed "
                "reading in %s, which would erase the history perf-check compares against. Append "
                "the new reading as a new last line (Edit keeping every existing line); "
                "never Write the file whole." % (tool, rel)
            )
        elif not line.strip().startswith("pending:"):
            deny(
                "suite cases are add-only: this %s drops or rewrites %r in %s. To change or remove "
                "a case, file `suite` + `status:needs-approval` on the harness repo naming the case "
                "id; the only edit yours to make to a committed case is removing its "
                "`pending: #<stage>` line." % (tool, line.strip()[:80], name)
            )
    if suite:
        script_rule(after, committed.stdout, name)


SUITE_HEADING = re.compile(r"### ([A-Z]+-[A-Z][0-9]+) ")  # harness/suite.py CASE_HEADING


def case_blocks_lines(text):
    """{case id: its block's lines}, a block running from its `### <ID> ` heading to the next
    `### ` line, as harness/suite.py script_cases reads a suite."""
    blocks, cur = {}, None
    for line in text.splitlines():
        if line.startswith("### "):
            m = SUITE_HEADING.match(line)
            cur = m.group(1) if m else None
            if cur:
                blocks.setdefault(cur, [])
            continue
        if cur:
            blocks[cur].append(line)
    return blocks


def script_rule(after, committed, name):
    """R6: `runner: script` makes the driver run a case through contract/run.py instead of an
    agent. Added to a committed case it graduates that case, a change Don approves
    (contract/README.md, "How a case graduates"); on a `pending:` case it would run a check
    for behavior not built yet, since the runner does not know `pending:`."""

    def scripted(lines):
        return any(re.fullmatch(r"runner: script\s*", l) for l in lines)

    was = case_blocks_lines(committed)
    for cid, lines in case_blocks_lines(after).items():
        if not scripted(lines) or (cid in was and scripted(was[cid])):
            continue  # not script-run, or already was at the baseline
        if cid in was:
            deny(
                "%s is a committed case in %s: adding `runner: script` to it graduates it, which "
                "goes through Don (file `suite` + `status:needs-approval` on the harness repo naming "
                "the case and its contract/cases JSON). `runner: script` goes only on a case you "
                "added this session." % (cid, name)
            )
        if any(l.strip().startswith("pending:") for l in lines):
            deny(
                "%s has a `pending:` line: a pending case is never `runner: script`, since the "
                "contract runner does not know `pending:` and would run it as a live check." % cid
            )


SHELL_KEYWORDS = ("do", "then", "else", "elif", "if", "while", "until", "{", "!", "nohup")
# commands that run another command, and the options of theirs that take a value
PREFIX_COMMANDS = {
    "env": ("-u", "-C", "-P", "--unset", "--chdir"),
    "time": (),
    "command": (),
    "exec": ("-a",),
    "nice": ("-n", "--adjustment"),
    "timeout": ("-s", "-k", "--signal", "--kill-after"),
}


# gh's commands that take a subcommand: all but these
GH_GROUPS = GH_BUILTINS - frozenset("api browse completion copilot help licenses status version".split())
GH_SUB_ALIASES = {"new": "create", "ls": "list"}


GH_SUBCOMMAND_MSG = "write gh's subcommand as a plain word right after its group: `gh issue edit 7 --add-label x`."
GH_ONE_REPO_MSG = (
    "name the repo once in a gh command: gh takes the last -R, and a rule may look the issue up in the other."
)
GH_FLAG_FIRST_MSG = "write gh's flags after the subcommand: `gh issue edit 7 --add-label x`."


def help_alone(rest):
    """`--help` with no flag after it (--help=false takes it back) and nothing the shell fills in: gh
    prints help, and the words left are a redirection's."""
    return rest[0] == "--help" and all(re.fullmatch(r"[\w./&<>][\w./&<>-]*", w) for w in rest[1:])


def gh_flags_behind(words):
    """gh reads a flag before the subcommand too (`gh issue -R o/r edit 7`): the repo moves behind
    it, so that every rule finds the subcommand in its place. Any other flag there is refused: which
    word is then the subcommand depends on whether the flag takes a value."""
    if len(words) < 3 or words[1] not in GH_GROUPS or not words[2].startswith("-"):
        return words
    j, moved = 2, []
    while j < len(words) and words[j].startswith("-") and len(words[j]) > 1:
        if words[j] in ("-R", "--repo"):
            n = 2
        elif re.match(r"--repo=|-R.", words[j]):
            n = 1
        elif not help_alone(words[j:]) and any(not w.startswith("-") for w in words[j + 1 :]):
            deny(GH_FLAG_FIRST_MSG)
        else:
            break  # `gh issue --help`: there is no subcommand
        moved += words[j : j + n]
        j += n
    return words[:2] + words[j:] + moved


def command_words(words):
    """The words from the real command on: leading NAME=value assignments,
    shell keywords (do, if, while, ...) and prefix commands with their options
    (env -i, time -p, exec -a NAME, ...) are not the command."""
    global ENV_CHDIR
    ENV_CHDIR = False
    i = 0
    while i < len(words):
        w = words[i]
        name = os.path.basename(w).lower()
        if w in SHELL_KEYWORDS or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w):
            i += 1
        elif name in PREFIX_COMMANDS:
            i += 1
            while i < len(words) and words[i].startswith("-") and len(words[i]) > 1:
                if name == "env" and re.match(r"--s|-[A-Za-z]*S", words[i]):
                    # -S/--split-string (or any abbreviation of it) re-splits and expands its string
                    deny("env -S is not allowed: run the command directly.")
                if name == "env" and re.match(r"--c|-[A-Za-z]*C", words[i]):
                    ENV_CHDIR = True
                i += 2 if words[i] in PREFIX_COMMANDS[name] else 1
            if name == "timeout" and i < len(words) and re.fullmatch(r"[0-9.]+[smhd]?", words[i]):
                i += 1
        else:
            break
    words = words[i:]
    if words and os.path.basename(words[0]) == "gh":  # gh's leading flags: move them behind the subcommand
        j, moved = 1, []
        while j < len(words) and words[j].startswith("-") and len(words[j]) > 1:
            n = 2 if words[j] in ("-R", "--repo", "--hostname") and j + 1 < len(words) else 1
            if help_alone(words[j:]):
                break
            if not re.match(r"-R|--(repo|hostname)(=|$)", words[j]) and any(w[:1] != "-" for w in words[j + 1 :]):
                deny(GH_FLAG_FIRST_MSG)
            moved += words[j : j + n]
            j += n
        words = gh_flags_behind([words[0]] + words[j:] + moved)
        if len(words) > 2 and words[1] in GH_GROUPS and not re.match(r"-.|[a-z][a-z-]*$", words[2]):
            deny(GH_SUBCOMMAND_MSG)  # gh skips an empty word or a lone -, and a variable may hold any name
        if len(words) > 2 and words[1] in GH_GROUPS:
            words[2] = GH_SUB_ALIASES.get(words[2], words[2])
        if words[1:2] != ["api"] and sum(bool(re.match(r"--repo(=|$)|-R", w)) for w in words) > 1:
            deny(GH_ONE_REPO_MSG)
    return words


def wrapped_gh_acts(rest):
    """Whether <rest>, the words after a gh that is another command's argument, may be a gh command, not
    a word of its text: its first is a gh group or api, or is one the guard can't read as a plain word."""
    if any(re.match(r"(\d*|&)[<>]", w) for w in rest[:2]):  # sudo gh 2>x issue edit 7; `which gh 2>x` is a read
        return any(w in GH_GROUPS or w == "api" or EXPANDS.search(w) or re.search(r"[{*?\[]", w) for w in rest)
    return bool(rest) and (
        rest[0] in GH_GROUPS or rest[0] == "api" or not re.fullmatch(r"[\w./:@%+,][\w./:@%+,-]*", rest[0])
    )


ARG_GH_MSG = "gh/git may not be an argument of another command: run it directly."


GH_IN_WORD = r"(?<![\w.-])gh(?![\w.-]).*?(?<![\w.-])(?:issue|api|pr)(?![\w.-])"
GIT_PUSH_IN_WORD = r"(?<![\w.-])git(?![\w.-]).*?(?<![\w.-])push(?![\w.-])"


def wrapper_rule(words):
    """A shell wrapper (bash -c, eval, xargs, su -c), or a command that takes
    one as an argument (find -exec sh -c, sudo bash -c, ssh host "gh ..."),
    hands gh or a push to a shell the label and push rules never see."""
    name = os.path.basename(words[0])
    if name in ("gh", "git"):
        return
    names = [os.path.basename(w) for w in words]
    has_c = lambda j: any(re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", w) for w in words[j + 1 :])  # noqa: E731
    wraps = any(n in ("eval", "xargs", "su") or (n in ("bash", "sh", "zsh") and has_c(j)) for j, n in enumerate(names))
    text = " ".join(words[1:])
    if wraps and (re.search(r"(?<![\w.-])gh(?![\w.-])", text) or re.search(r"\bgit\s+push\b", text)):
        deny(
            "%s runs gh or git push where the guard cannot read it: run the gh or git command directly, "
            "one issue per call." % name
        )
    for j, w in enumerate(words[1:], 1):
        if os.path.basename(w) == "gh" and wrapped_gh_acts(words[j + 1 :]):
            deny(ARG_GH_MSG)
        if os.path.basename(w) == "git" and git_push_args(words[j:]):
            deny(ARG_GH_MSG)
        w = UNQUOTE.sub("", re.sub(r"\\[nt]", " ", w))  # $'a\ngh ...' reaches the shell as a newline
        if re.search(r"\s", w) and (re.search(GH_IN_WORD, w, re.S) or re.search(GIT_PUSH_IN_WORD, w, re.S)):
            deny(ARG_GH_MSG)


# pulls/N/merge is pr_merge_base's to judge; a comment edit is the lead's plan PATCH
API_MERGE = re.compile(r"repos/[^/]+/[^/]+/pulls/\d+/merge")
API_COMMENT_EDIT = re.compile(r"repos/[^/]+/[^/]+/issues/comments/\d+")
API_VALUE_FLAGS = ("--method", "--header", "--field", "--raw-field", "--template", "--jq", "--hostname", "--cache")
API_VALUE_FLAGS += ("--input", "--preview", "-X", "-H", "-f", "-F", "-t", "-q", "-p")
API_FIELD_FLAGS = ("--field", "--raw-field", "-f", "-F")


def api_parse(args):
    """(method, field values, input files, positional words) of gh api's arguments."""
    method, fields, inputs, pos = "GET", [], [], []
    i = 0
    while i < len(args):
        w = args[i]
        flag, val = None, None
        if w.startswith("--") and "=" in w:
            flag, val = w.split("=", 1)
        elif w.startswith("--") or (w.startswith("-") and len(w) == 2):
            flag = w
            if flag in API_VALUE_FLAGS:
                i += 1
                val = args[i] if i < len(args) else ""
        elif w.startswith("-") and len(w) > 2 and w[:2] in API_VALUE_FLAGS:
            flag, val = w[:2], w[2:]
        else:
            pos.append(w)
        if flag in ("-X", "--method"):
            method = val
        elif flag in API_FIELD_FLAGS:
            fields.append(val)
        elif flag == "--input":
            inputs.append(val)
        i += 1
    return method, fields, inputs, pos


UNREADABLE_BODY_MSG = "body must be inline or a readable file: the guard cannot check a marker it cannot read."


RIDE_ALONG_VERBS = ("comment", "edit", "close", "reopen", "view")


def ride_along_ok(words):
    """A segment that may share a line with a body-file call: a plain `gh issue
    comment|edit|close|reopen|view` (or the body-file `create` itself), with no
    assignment or prefix command before it and no --web/--editor, which run a
    browser or editor command that could rewrite the body file."""
    if len(words) < 3 or words[0] != "gh" or words[1] != "issue":
        return False
    if words[2] not in RIDE_ALONG_VERBS and not (words[2] == "create" and flag_values(words, "--body-file", "-F")):
        return False
    return not any(re.match(r"--(web|editor)\b|-[A-Za-z]*[we][A-Za-z]*$", w) for w in words[3:])


IFS_MSG = "$IFS is not allowed in a command word: bash splits it where the guard reads one word."
EXPANSION = r"\$(?:\{[^}]*\}|\w+|.)"


# a line continuation right after a $, inside a variable's name ($IF\<newline>S) or inside ${...}
BROKEN_EXPANSION = r"\$(?:\\\n|[=^~#+]*\w*\\\n(?:\\\n)*\w|\{[^}]*\\\n)"


def ifs_rule(text, segs):
    """$IFS (or any expansion inside a gh/git word, g${X}h, gh$E) is split or
    filled in by bash after the guard has read the word."""
    if re.search(r"\$\{?IFS\b", text):
        deny(IFS_MSG)
    for words in segs:
        for w in words:
            if "$" in w and not re.search(r"\s", w) and re.match(r"(gh|git)(?![\w.-])", re.sub(EXPANSION, "", w)):
                deny("an expansion inside a gh or git word is filled in after the guard reads it: write the word out.")


def redirects_ok(words):
    """No `>`/`>>` redirect to a file but /dev/null (the heredoc writes are cut out already)."""
    for k, w in enumerate(words):
        if w and set(w) <= set("<>") and ">" in w:
            if k + 1 >= len(words) or words[k + 1] != "/dev/null":
                return False
    return True


def unreadable_body_rule(paths):
    """Refuse a comment body the guard cannot vouch for: stdin, a missing or
    unreadable file, a path bash would expand (~) or env -C would move, or a
    file that is not read the way the guard read it (see main: SOLE_COMMAND).
    A file the same line writes with `cat > PATH <<EOF` is checked as raw text."""
    for path in paths:
        if "~" in path:
            deny("a body file path may not contain ~: write the full path.")
        if path in HEREDOC_PATHS:
            continue
        try:
            if path == "-" or not os.path.isfile(resolve(path)):
                raise OSError
            open(resolve(path)).close()
        except OSError:
            deny(UNREADABLE_BODY_MSG)
    if paths and (ENV_CHDIR or not SOLE_COMMAND or any(h not in paths for h in HEREDOC_PATHS)):
        deny("a body file must be the only command on the line: the guard reads it before gh does.")


def api_text_has_marker(fields):
    inputs = []
    for v in fields:
        if RELEASE_MARKER in v or UI_MARKER in v:
            return True
        if "=@" in v:
            inputs = inputs + [v.split("=@", 1)[1]]
    for path in inputs:
        try:
            text = open(resolve(path)).read()
            if RELEASE_MARKER in text or UI_MARKER in text:
                return True
        except OSError:
            pass
    return False


def implementer_api_rule(words):
    """gh api is a read for these roles; a write (any method but GET, or any
    field) bypasses every gh issue rule. Two writes are allowed: the PR merge
    that pr_merge_base judges, and the lead's plan-comment PATCH (never with a
    release marker in it)."""
    if len(words) < 3 or os.path.basename(words[0]) != "gh" or words[1] != "api":
        return
    method, fields, inputs, pos = api_parse(words[2:])
    if len(pos) != 1:
        deny("gh api takes one endpoint; write the call with exactly one, and pass the rest as flags.")
    if method.upper() == "GET" and not fields and not inputs:
        return
    endpoint = pos[0].strip("/")
    unreadable_body_rule([v.split("=@", 1)[1] for v in fields if "=@" in v] + inputs)
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", endpoint):
        deny("a gh api write names its endpoint in plain path characters only (no ?, #, &, % or spaces).")
    if API_MERGE.fullmatch(endpoint):
        if method.upper() != "PUT":
            deny("the PR merge endpoint takes PUT only.")
        return
    if API_COMMENT_EDIT.fullmatch(endpoint) and method.upper() == "PATCH":
        if inputs:
            deny("post a comment edit as -F body=@FILE: the text of an --input file is JSON, which escapes can hide.")
        if api_text_has_marker(fields):
            deny(
                "a release marker is run-release.sh's record of a gate Don ran or a problem he waived; "
                "no agent writes one."
            )
        return
    deny(
        "gh api writes (a method other than GET, or -f/-F/--field/--input) go round the gh issue rules: "
        "use gh issue edit/comment/close. The one gh api write is the lead's plan-comment PATCH "
        "(repos/<o>/<r>/issues/comments/<id>)."
    )


def consumer_git_rule(words):
    """The consumer is source-blind: no repository command pointed at another tree."""
    if os.path.basename(words[0]) != "git":
        return
    for w in words[1:]:
        if w in ("--git-dir", "--work-tree", "-C", "--no-index") or w.startswith(("--git-dir=", "--work-tree=")):
            deny(
                "the consumer reads no source: --git-dir/--work-tree/-C/--no-index reach another tree. "
                "Work through the dw tools and the issue text."
            )


def git_output_rule(words):
    """Only the implementer's sessions write a tree: a read-only role's allowlist takes `git diff *`, and
    `git diff --output=<file>` writes any file."""
    if os.path.basename(words[0]) != "git":
        return
    if any(w.startswith("--ou") and not w.startswith("--output-indicator-") for w in words[1:]):
        deny("git writes no file in this session: no --output. Read what the command prints.")


HARNESS_SCRIPTS = ("perf-check.sh", "file-advisory.sh")
HARNESS_SCRIPT_IN_WORD = r"(?<![\w.-])(?:perf-check\.(?:sh|py)|file-advisory\.sh)(?![\w.-])"
# commands that name a file without running it, so the scripts' names may appear in their words
SCRIPT_RUNNERS = ("sh", "bash", "zsh", "dash", "ksh", "source", ".", "eval", "xargs")
SCRIPT_NAME_READERS = ("gh", "git", "echo", "ls", "wc", "file", "cat", "head", "tail", "grep", "rg", "diff")


def harness_roots():
    """The harness checkout this session belongs to, as given and resolved."""
    root = os.environ.get("HARNEST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    return {root, os.path.realpath(root)}


# One simple command whose every word is plain characters, '...', or "..." with each $ and backtick
# escaped: bash expands nothing in it and runs nothing but its first word. Anything else (a comment,
# an operator, $'...', a $, a newline outside quotes) does not match, and gets the cautious reading.
LITERAL_LINE = re.compile(
    r"""[ \t\n]*(?:[\w./:=,@%+-]|'[^']*'|"(?:[^"$`\\]|\\.)*")+(?:[ \t]+(?:[\w./:=,@%+-]|'[^']*'|"(?:[^"$`\\]|\\.)*")+)*[ \t\n]*""",
    re.S | re.A,
)


def consumer_script_call_rule(line, segs):
    """A consumer runs perf-check.sh and file-advisory.sh only as `<harness root>/scripts/<name> args`,
    alone on the line. Not `./scripts/...`: a session's cwd is a worktree it may write, whose copy
    of the script is its own. Nothing before or beside the call either (a keyword, an assignment,
    export, a prefix, a runner, cd): each could steer what the script finds or runs. <line> is the
    command, <segs> its commands with those inside $(...) and `...`. A LITERAL_LINE, where nothing
    expands, is read as its words, so a finding's summary may quote code; any other line that names
    a script and holds a $(, $', $", backtick, <( or carriage return is refused, not parsed: quoting can hide what runs."""
    if LITERAL_LINE.fullmatch(line):
        segs = segments(line)
        unsure = False
    else:
        unsure = any(re.search(r"\$[('\"]|`|\r|[<>]\(", t) for t in (line, line.replace("\\\n", "")))
    words = [[os.path.basename(w) for w in command_words(seg)] or [""] for seg in segs]
    named = [any(re.search(HARNESS_SCRIPT_IN_WORD, w) for w in seg) for seg in segs]
    # the name as written, and with quotes and backslashes dropped, however the lines are joined
    joined = (line, join_continuations(line), line.replace("\\\n", ""))
    texts = (line, *(UNQUOTE.sub("", t) for t in joined))
    if not any(named) and not (unsure and any(re.search(HARNESS_SCRIPT_IN_WORD, t) for t in texts)):
        return
    if (
        not unsure
        and all(words[i][0] in SCRIPT_NAME_READERS for i, n in enumerate(named) if n)
        and not any(w[0] in SCRIPT_RUNNERS for w in words)
    ):
        return
    calls = {os.path.join(r, "scripts", n) for r in harness_roots() for n in HARNESS_SCRIPTS}
    ran = [seg for seg in segs if seg]
    if unsure or len(ran) != 1 or ran[0][0] not in calls:
        deny(
            "run a harness script by its full path, as your Runtime note spells it, alone on the line: "
            "%s/scripts/perf-check.sh <case> <metric> <condition> <value> [--perf-dir DIR] [--baseline X], or "
            "%s/scripts/file-advisory.sh --summary ... --description-file ... --severity ... (no ./scripts/, "
            "no other command, assignment or prefix; put a summary holding a backtick or $( in single quotes)."
            % ((sorted(harness_roots())[0],) * 2)
        )


REDIRECT_MSG = (
    "a consumer's shell redirect writes only to /dev/null or to a literal absolute path under /tmp "
    "(no variable, ~, glob, backslash or relative path). Suite cases, contract cases, perf readings and the QA bible are "
    "changed with Edit or Write alone, which the add-only rules check."
)
REDIRECT_UNREAD_MSG = (
    "a consumer line that holds a > is allowed only in plain forms the guard can read: words, simple quotes, $NAME, "
    "a \"$(cat <<'EOF' ... EOF)\" body, pipes, && and ; (no comment, group or nested substitution). Put long text "
    "in a --body-file, or write plain commands. It stopped at: %s"
)
# What a consumer line holding a > may be made of: an allowlist, token by token. Following the shell's
# whole grammar instead (comments, groups, case, $'...', arithmetic, zsh's own operators) leaves too
# many places where a quote or a ) means something else, and misreading one loses a redirect.
PLAIN = r"[\w./:@%+,=-]"
PLAIN_NAME = r"\$(?:[A-Za-z_]\w*(?![\w\[])|\{[A-Za-z_]\w*\})"
PLAIN_RUN = r"\$\((?:date|git|gh|wc|file)(?:[ \t]+" + PLAIN + r"+)*[ \t]*\)"  # one named command, no quotes in it
# read as zsh, the agents' shell, reads it: the body ends at the first line that is its end word
# (bash 3.2 may end it at a `)` inside it, which the module docstring says is not modelled)
PLAIN_CAT = r"\$\(cat <<'(?P<cat>\w+)'\n(?:(?!(?P=cat)[ \t]*[\n)])[^\n]*\n)*(?P=cat)\n[ \t\n]*\)"
DOUBLE_QUOTED = r'"(?:[^"\\$`]|\\[\s\S]|\$(?=[ \n"])|' + "|".join((PLAIN_NAME, PLAIN_RUN, PLAIN_CAT)) + r')*"'
REDIRECT_TARGET = r"""(?:[\w./+:@%,=-]|'[^'$`\\\n]*'|"[^"$`\\\n]*")+(?=[ \t\n;&|<>]|\Z)"""
REDIRECT_TOKEN = re.compile(
    "|".join(
        (
            r"(?P<blank>[ \t]+(?:\\\n[ \t]*)?)",  # a line continuation only after a blank: one inside a word joins it
            r"(?P<quoted>'[^']*'|" + DOUBLE_QUOTED + ")",
            r"(?P<dup>>&(?:[0-9]+|-)(?=[ \t\n;|]|\Z))",
            r"(?P<write>&?>>?\|?[ \t]*(?P<target>" + REDIRECT_TARGET + "))",
            r"(?P<heredoc><<(?P<quote>['\"]?)(?P<end>\w+)(?P=quote)(?=[ \t\n;&|>]|\Z))",
            r"(?P<read><(?![<>&(]))",
            r"(?P<line>\n)",
            r"(?P<then>(?:&&|\|\||\||;)(?![;&|!]))",
            r"(?P<word>" + "|".join((r"[\w./:@%+,=~*?-]+", PLAIN_NAME, PLAIN_RUN, r"\\[^\n]")) + ")",
        )
    ),
    re.A,
)
# a word that may run the text it is given: a shell, eval, source or `.`
READS_SCRIPT = re.compile(
    r"(?<![\w.-])(?:%s|eval|source)(?![\w.-])|(?:\A|[\s;&|$])\.(?=[\s<>;&|]|\Z)" % "|".join(HEREDOC_SHELLS), re.I
)


def redirect_targets(text):
    """(targets, stop): the target of every redirect in <text> that writes a file, None for one that is
    not plain literal text, and where reading stopped at something REDIRECT_TOKEN does not
    hold (-1 when all of it was read). Text handed to another shell is not read, except that a
    heredoc body holding a > stops the reading when the line names a shell."""
    targets, commands, bodies, i, heredoc = [], [], [], 0, None
    while i < len(text):
        m = REDIRECT_TOKEN.match(text, i)
        if not m:
            if re.match(r"&?>", text[i:]):
                targets.append(None)
            return targets, i
        token = m.group(0)
        if m.group("write"):
            targets.append(re.sub("['\"]", "", m.group("target")))
        if m.group("heredoc"):
            if heredoc:
                return targets, i
            heredoc = m
        elif heredoc and "\n" in token:
            end = re.compile(r"^%s$" % heredoc.group("end"), re.M).search(text, m.end()) if m.group("line") else None
            body = text[m.end() : end.start()] if end else ""
            if not end or (not heredoc.group("quote") and re.search(r"[$`\\]", body)):
                return targets, i
            bodies.append(body)
            commands.append("\n")
            i, heredoc = end.end(), None
            continue
        if not (m.group("quoted") and re.search(r"\s", token)):  # a quoted phrase is no command word
            commands.append(token)
        i = m.end()
    if heredoc or (any(">" in b for b in bodies) and READS_SCRIPT.search(UNQUOTE.sub("", "".join(commands)))):
        return targets, 0
    return targets, -1


def consumer_redirect_rule(cmd):
    """Every redirect on a consumer line that can write goes to /dev/null or under /tmp: the add-only
    rules see only Edit and Write, and the allowlist's path rules for those two also let a redirect
    into the same files. Read from the command as given, before any heredoc is cut from it."""
    if ">" not in cmd:
        return
    targets, stop = redirect_targets(cmd)
    tmp = {"/tmp", os.path.realpath("/tmp")}
    roots = [os.path.realpath(r).lower() for r in (*harness_roots(), session_tree()) if r]
    for target in targets:
        if target == "/dev/null":
            continue
        if not target or not target.startswith("/"):
            deny(REDIRECT_MSG)
        real = os.path.realpath(target)
        if not all(any(p.startswith(t + os.sep) for t in tmp) for p in (os.path.normpath(target), real)):
            deny(REDIRECT_MSG)
        if any((real.lower() + os.sep).startswith(r + os.sep) for r in roots):  # a checkout kept under /tmp
            deny(REDIRECT_MSG)
    if stop >= 0:
        deny(REDIRECT_UNREAD_MSG % repr(cmd[stop : stop + 30]))


UI_CHECK = os.path.join("tools", "ui-check", "ui-check.mjs")
UI_SPEC = re.compile(r"/tmp/dw-ui-[A-Za-z0-9_-][A-Za-z0-9._-]*\.json")
UI_SPEC_MAX = 256 * 1024
NODE_WORDS = ("node", "nodejs", "npx", "npm", "pnpm", "yarn", "bun", "deno", "corepack")
NODE_IN_WORD = r"(?<![\w.-])(?:%s)(?![\w.-])" % "|".join(NODE_WORDS)
UI_CHECK_MSG = (
    "the consumer runs node only as the UI runner, alone on the line: node %s /tmp/dw-ui-<name>.json "
    "(a regular file you wrote, letters, digits, . _ -; no other node, npx or npm)."
)


def ui_check_runners():
    """The runner's absolute path under HARNEST_ROOT, as given and resolved."""
    root = os.environ.get("HARNEST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    return {os.path.join(root, UI_CHECK), os.path.join(os.path.realpath(root), UI_CHECK)}


def consumer_node_rule(cmd, segs):
    """Task 8b: node only as `node <HARNEST_ROOT>/tools/ui-check/ui-check.mjs /tmp/dw-ui-<name>.json`,
    the whole line, the spec a regular file (no symlink) of at most 256 KB in /tmp. Any other
    node/npx/npm word on a consumer line, outside a gh or git command's text, is refused."""
    hit = False
    for seg in segs:
        # A segment with no command word (x=node; $x -e 1) is scanned too: its assignment is the node.
        words = command_words(seg)
        if words and os.path.basename(words[0]) in ("gh", "git"):
            continue
        if any(
            os.path.basename(w) in NODE_WORDS or w.endswith("ui-check.mjs") or re.search(NODE_IN_WORD, w) for w in seg
        ):
            hit = True
    if not hit:
        return
    runners = ui_check_runners()
    msg = UI_CHECK_MSG % sorted(runners)[0]
    m = re.fullmatch(r"node (\S+) (\S+)", cmd.strip())
    if not m or m.group(1) not in runners or not UI_SPEC.fullmatch(m.group(2)):
        deny(msg)
    spec = m.group(2)
    try:
        st = os.lstat(spec)
    except OSError:
        deny("no spec file at %s: Write it first. " % spec + msg)
    if not stat.S_ISREG(st.st_mode) or st.st_size > UI_SPEC_MAX:
        deny("the spec %s is a symlink, not a regular file, or over 256 KB. " % spec + msg)
    if os.path.realpath(spec) != os.path.join(os.path.realpath("/tmp"), os.path.basename(spec)):
        deny("the spec %s resolves outside /tmp. " % spec + msg)


def ui_check_write_rule(file_path, cwd):
    """The consumer writes nothing under tools/ui-check (the runner, its package and
    node_modules) or tools/dw-setup (the dw setup runner, harnest#458)."""
    full = os.path.join(cwd, file_path)
    for p in (os.path.normpath(full), os.path.realpath(full)):
        if re.search(r"/tools/ui-check(/|$)", p):
            deny("tools/ui-check is the harness's UI runner; a consumer writes only its /tmp/dw-ui-*.json spec.")
        if re.search(r"/tools/dw-setup(/|$)", p):
            deny(
                "tools/dw-setup is the harness's dw setup runner; a consumer writes only its /tmp/dw-setup-*.json spec."
            )


CONTRACT_RUN = os.path.join("contract", "run.py")
CONTRACT_DRAFTS = "/tmp/dw-contract"
CASE_ID = r"[A-Z]+-[A-Z][0-9]+"
CASE_MAX = 256 * 1024
PYTHON_IN_WORD = r"(?<![\w.-])python[0-9.]*(?![\w-])"
CONTRACT_RUN_MSG = (
    "a consumer runs no python but the tester's contract runner, alone on the line: "
    "python3 %s --cases-dir /tmp/dw-contract <ID> (each <ID>.json a regular file you wrote "
    "there; the runner reads the token itself, so none goes on the line)."
)


def harness_main_root():
    return os.path.realpath(
        os.environ.get("HARNEST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    )


DW_SETUP = os.path.join("tools", "dw-setup", "dw-setup.py")
DW_SETUP_SPEC = re.compile(r"/tmp/dw-setup-[A-Za-z0-9_-]+\.json")
DW_SETUP_MSG = (
    " The dw setup runner (harnest#458), alone on the line: python3 %s /tmp/dw-setup-<case>.json "
    "(a regular file you wrote there)."
)


def dw_setup_runners():
    """The dw setup runner's absolute path under HARNEST_ROOT, as given and resolved."""
    root = os.environ.get("HARNEST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    return {os.path.join(root, DW_SETUP), os.path.join(os.path.realpath(root), DW_SETUP)}


def dw_setup_line(cmd, msg):
    """True when the line is exactly `python3 <HARNEST_ROOT>/tools/dw-setup/dw-setup.py
    /tmp/dw-setup-<case>.json`, the spec a regular file (no symlink) of at most 256 KB in
    /tmp; a refusal when it names the runner in any other form; False otherwise."""
    if DW_SETUP not in cmd and "dw-setup-" not in cmd:
        return False
    m = re.fullmatch(r"python3 (\S+) (\S+)", cmd.strip())
    if not m or m.group(1) not in dw_setup_runners() or not DW_SETUP_SPEC.fullmatch(m.group(2)):
        deny(msg)
    spec = m.group(2)
    try:
        st = os.lstat(spec)
    except OSError:
        deny("no spec file at %s: Write it first." % spec + msg)
    if not stat.S_ISREG(st.st_mode) or st.st_size > CASE_MAX:
        deny("the spec %s is a symlink, not a regular file, or over 256 KB." % spec + msg)
    if st.st_uid != os.getuid():  # /tmp is every agent user's: another could have made it first
        deny("the spec %s belongs to another user: run only one you wrote." % spec + msg)
    if os.path.realpath(spec) != os.path.join(os.path.realpath("/tmp"), os.path.basename(spec)):
        deny("the spec %s resolves outside /tmp." % spec + msg)
    return True


def contract_runners():
    """The contract runner's absolute path under HARNEST_ROOT, as given and resolved."""
    root = os.environ.get("HARNEST_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    return {os.path.join(root, CONTRACT_RUN), os.path.join(os.path.realpath(root), CONTRACT_RUN)}


def consumer_python_rule(cmd, segs):
    """R6: python only as `python3 <HARNEST_ROOT>/contract/run.py --cases-dir /tmp/dw-contract
    <ID>...`, the whole line, by the tester, the drafts directory a real directory in /tmp and
    each case a regular file (no symlink) of at most 256 KB in it. The runner is a pure MCP
    consumer over the session's own token (contract/run.py), so a draft case reaches nothing
    the tester's own MCP calls could not. Any other python word on a consumer line, outside a
    gh or git command's text, is refused."""
    hit = False
    for seg in segs:
        words = command_words(seg)
        if words and os.path.basename(words[0]) in ("gh", "git"):
            continue
        if any(re.search(PYTHON_IN_WORD, w) or w.endswith(CONTRACT_RUN) for w in seg):
            hit = True
    if not hit:
        return
    runners = contract_runners()
    msg = CONTRACT_RUN_MSG % sorted(runners)[0] + DW_SETUP_MSG % sorted(dw_setup_runners())[0]
    if os.environ.get("HARNEST_ROLE") != "tester":
        deny("only the tester runs python, and only its contract or dw setup runner. " + msg)
    if dw_setup_line(cmd, msg):
        return
    m = re.fullmatch(r"python3 (\S+) --cases-dir %s((?: %s)+)" % (re.escape(CONTRACT_DRAFTS), CASE_ID), cmd.strip())
    if not m or m.group(1) not in runners:
        deny(msg)
    try:
        st = os.lstat(CONTRACT_DRAFTS)
    except OSError:
        deny("no %s: Write the draft case there first. " % CONTRACT_DRAFTS + msg)
    if not stat.S_ISDIR(st.st_mode) or os.path.realpath(CONTRACT_DRAFTS) != os.path.join(
        os.path.realpath("/tmp"), os.path.basename(CONTRACT_DRAFTS)
    ):
        deny("%s is a symlink or not a directory in /tmp. " % CONTRACT_DRAFTS + msg)
    # every session user can write there (1777, harnest#453): sticky keeps others off a
    # draft, except the folder's owner, and a draft must be this session user's own
    if st.st_uid not in (0, os.getuid(), os.stat(harness_main_root()).st_uid):
        deny("%s belongs to another user, who could replace a draft. " % CONTRACT_DRAFTS + msg)
    for cid in m.group(2).split():
        draft = os.path.join(CONTRACT_DRAFTS, cid + ".json")
        try:
            st = os.lstat(draft)
        except OSError:
            deny("no draft case at %s: Write it first. " % draft + msg)
        if not stat.S_ISREG(st.st_mode) or st.st_size > CASE_MAX:
            deny("the draft %s is a symlink, not a regular file, or over 256 KB. " % draft + msg)
        if st.st_uid != os.getuid():
            deny("the draft %s belongs to another user: run only one you wrote. " % draft + msg)


CONTRACT_IMPLEMENTER_MSG = (
    'contract/ is the tester\'s (contract/README.md, "Keeping the asymmetry"): the implementer '
    "never writes or runs its cases. A behavior change a case pins goes to the tester through the issue."
)


def implementer_contract_rule(text):
    """R6, "Keeping the asymmetry": the implementer (and the lead, whose build runs as one)
    never touches the harness's contract cases, so no Bash line of theirs names contract/ under
    the harness root, by $HARNEST_ROOT or by its path."""
    roots = {os.environ.get("HARNEST_ROOT", ""), harness_main_root()} - {""}
    spelled = [r"\$\{?HARNEST_ROOT\}?/+contract\b"] + [re.escape(r.rstrip("/")) + r"/+contract\b" for r in roots]
    if any(re.search(p, text) for p in spelled):
        deny(CONTRACT_IMPLEMENTER_MSG)


def contract_write_rule(role, file_path, cwd):
    """R6: an Edit/Write under contract/ of the harness root or the session's worktree. The
    implementer and lead never write there; the consumer only as the tester, only a
    contract/cases/<ID>.json, and only one the add-only baseline does not hold (a new case,
    which stays editable). The baseline is the tree's HARNEST_SESSION_BASE, else the root's HEAD."""
    full = os.path.join(cwd, file_path)
    tree = session_tree()
    given = [os.environ.get("HARNEST_ROOT", ""), os.environ.get("HARNEST_SESSION_TREE", "")]
    roots = [harness_main_root(), tree] + [os.path.normpath(r) for r in given if os.path.isabs(r)]
    for path in dict.fromkeys((os.path.normpath(full), os.path.realpath(full))):
        root = harness_root_of(path, roots)
        if not root:
            # macOS volumes ignore case: /Users/Don/... is this root too
            folded = [r for r in roots if r and os.path.commonpath([r.lower(), path.lower()]) == r.lower()]
            root = max(folded, key=len) if folded else ""
        if not root:
            continue
        rel = path[len(root) :].lstrip(os.sep).replace(os.sep, "/")
        if rel.split("/")[0].lower() != "contract":
            continue
        if not rel.startswith("contract/"):
            # Contract/cases/X.json is contract/ on a case-insensitive disk, and the add-only
            # baseline (git show HEAD:<rel>) would not find the committed file under that spelling
            deny("spell the path contract/ exactly as the tree has it: %s" % rel)
        if role != "consumer":
            deny(CONTRACT_IMPLEMENTER_MSG)
        if os.environ.get("HARNEST_ROLE") != "tester":
            deny(
                "contract/ cases are the tester's to add (agents/tester/cases.md): the regression "
                "agent files a failure or proposes a case, it does not write one."
            )
        if not re.fullmatch(r"contract/cases/%s\.json" % CASE_ID, rel):
            deny("the tester writes only contract/cases/<ID>.json under contract/, not %s." % rel)
        rev = "HEAD"
        if tree and os.path.realpath(root) == tree:
            rev = session_base()
            if not rev:
                deny(
                    "this session's suite tree (HARNEST_SESSION_TREE) has no usable HARNEST_SESSION_BASE, "
                    "so the add-only check has no baseline and the write is refused. This is a driver "
                    "fault: say so in your report."
                )
        try:
            held = subprocess.run(
                ["git", "-C", root, "cat-file", "-e", rev + ":" + rel],
                capture_output=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            deny("could not ask git whether %s is committed, so the add-only check refuses the write." % rel)
        if held.returncode == 0:
            deny(
                "contract cases are add-only: %s is committed. To change one, file `suite` + "
                "`status:needs-approval` on the harness repo naming the case id; a case you "
                "added this session stays editable." % rel
            )


def consumer_root_rule(text):
    """HARNEST_ROOT is the driver's: the harness scripts resolve through it, so a
    consumer that sets, exports, unsets or defaults it runs a script of its own choosing. Any bare
    mention of the name (an assignment, export, unset, env -u, read) is refused; only its
    expansion ($HARNEST_ROOT, ${HARNEST_ROOT}) is allowed. HARNEST_SESSION_TREE (the session's
    own worktree, R17) and HARNEST_SESSION_BASE (its add-only baseline) are the driver's the
    same way: the add-only rule reads them."""
    literal, tainted, sublit, _ = var_sets(text)
    for var in ("HARNEST_ROOT", "HARNEST_SESSION_TREE", "HARNEST_SESSION_BASE"):
        if (
            var in literal
            or var in tainted
            or var in sublit
            or re.search(r"(?<![\w${])%s\b" % var, text)
            or re.search(r"\$\{%s[^}]*=" % var, text)
        ):
            deny(
                "%s is set by the driver; a consumer does not assign, export or unset it. "
                "Run a harness script as your Runtime note spells it." % var
            )


CONSUMER_ISSUE_SUBCOMMANDS = ("view", "list", "create", "comment", "edit", "close", "reopen", "status")


# testbed.sh verbs that change what the server runs (update, start and restart run deploy.sh; stop kills it)
TESTBED_STATE_VERBS = ("update", "start", "restart", "stop")
# a message's inline text, the one place a gh/git word may name deploy.sh: git commit/tag -m,
# gh issue/pr comment|create|edit --body/--title, gh api -f/-F body=|title=
GIT_TEXT_FLAGS = ("-m", "--message")
GH_TEXT_FLAGS = ("-b", "--body", "-t", "--title")
GH_API_FIELD_FLAGS = ("-f", "-F", "--field", "--raw-field")


def deploy_text_words(words):
    """words without a message's inline text: the value of git commit/tag -m, of gh issue/pr
    comment|create|edit --body/--title, and of gh api -f body=/title=. Every other word stays."""
    if not words:
        return words
    name = os.path.basename(words[0])
    if name == "git" and len(words) > 1 and words[1] in ("commit", "tag"):
        flags, prefix = GIT_TEXT_FLAGS, ""
    elif name == "gh" and len(words) > 2 and words[1] in ("issue", "pr") and words[2] in ("comment", "create", "edit"):
        flags, prefix = GH_TEXT_FLAGS, ""
    elif name == "gh" and len(words) > 1 and words[1] == "api":
        flags, prefix = GH_API_FIELD_FLAGS, ("body=", "title=")
    else:
        return words
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if w in flags and i + 1 < len(words) and (not prefix or words[i + 1].startswith(prefix)):
            out.append(w)
            i += 2
            continue
        if any(w.startswith(f + "=") for f in flags if f.startswith("--")) and (
            not prefix or w.split("=", 1)[1].startswith(prefix)
        ):
            i += 1
            continue
        out.append(w)
        i += 1
    return out


def names_deploy(words):
    """True when a word names dw's deploy.sh, or testbed.sh with a verb that changes the server,
    as a word of its own or inside one (ssh host "cd x && ./scripts/deploy.sh", sh -c '...').
    A mention, not a run: runs_deploy decides where a mention runs it."""
    toks = deploy_tokens(words)
    for j, t in enumerate(toks):
        base = os.path.basename(t)
        if base == "deploy.sh":
            return True
        if testbed_state(toks, j):
            return True
    return False


def deploy_tokens(words):
    toks = []
    for w in words:
        parts = re.split(r"[\s;&|()'\"=!#`$<>{}]+", w)
        toks.extend(parts if len(parts) > 1 else [w])
    return toks


def testbed_state(toks, j):
    """testbed.sh at toks[j], followed by a target and a verb that changes the server."""
    if os.path.basename(toks[j]) != "testbed.sh":
        return False
    nxt = [x for x in toks[j + 1 : j + 4] if x]
    return len(nxt) > 1 and nxt[1] in TESTBED_STATE_VERBS


# the same server-state change as deploy.sh, by another name (R17): every role, local or over ssh
SYSTEMCTL_VERBS = ("restart", "start", "stop", "try-restart", "reload-or-restart", "kill", "condrestart")
LAUNCHCTL_VERBS = ("kickstart", "bootout", "kill", "stop", "unload", "remove")
KILLERS = ("kill", "pkill", "killall")
DW_SERVE = re.compile(r"dw[._-]serve")
DW_LABEL = re.compile(r"(?:^|[./_-])dw(?:$|[./_-])")


def server_state_change(toks):
    """systemctl restart|start|stop ... dw-serve, launchctl kickstart|bootout ... dw, or
    kill|pkill|killall with dw.serve named on the same line."""
    names = [os.path.basename(t).lower() for t in toks]
    for j, n in enumerate(names):
        rest = toks[j + 1 :]
        if n == "systemctl" and any(t in SYSTEMCTL_VERBS for t in rest) and any(DW_SERVE.search(t) for t in rest):
            return True
        if n == "launchctl" and any(t in LAUNCHCTL_VERBS for t in rest) and any(DW_LABEL.search(t) for t in rest):
            return True
        if n in KILLERS and any(DW_SERVE.search(t) for t in toks):
            return True
    return False


DEPLOY_SHELLS = ("bash", "sh", "zsh", "dash", "ksh")
# commands that only print or count a file named on their line: a plain path argument naming
# deploy.sh is data to them. Nothing else is (sed e, sort --compress-program, rg --pre, awk
# system() all run what they read); grep is checked for -r/-R and --pre, git (DEPLOY_GIT_SUBS)
# and `bash|sh|zsh -n <path>` are their own branches
DEPLOY_READERS = frozenset(("cat", "head", "tail", "wc", "grep", "shellcheck"))
# git subcommands that read, stage or commit a path; any other (submodule foreach, config,
# bisect run, rebase --exec, difftool, checkout) may run or write what it names
DEPLOY_GIT_SUBS = frozenset(("add", "diff", "log", "show", "commit", "status", "blame"))
DEPLOY_SYNTAX_SHELLS = ("bash", "sh", "zsh")
GREP_RUNS = re.compile(
    r"-[A-Za-z0-9]*[rR][A-Za-z0-9]*|--(?:recursive|dereference-recursive|pre|pre-glob)(?:=.*)?|--directories=recurse|-d|--directories"
)
# on a line that names deploy.sh, a segment whose command is one of these may run what the
# line printed, piped or wrote (deploy_line_runs): refused whatever its flags
DEPLOY_LINE_RUNNERS = re.compile(
    r"(?:bash|sh|zsh|dash|ksh|fish|python[\d.]*|node|perl|ruby|php|lua|osascript|xargs|parallel|source|\.|eval|tee)"
)
WRAPPER_VALUE_OPTS = {
    "sudo": ("-u", "-g", "-h", "-C", "-D", "-p", "-r", "-t", "-U", "-T"),
    "doas": ("-u", "-C"),
}
SSH_VALUE_OPTS = tuple("-" + c for c in "BbcDEeFIiJLlmOoPpQRSWw")
GIT_VALUE_OPTS = ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source")
DEPLOY_PATH = re.compile(r"[\w./~@+:,-]+")


def plain_deploy_path(w):
    """w is a path to deploy.sh and nothing else: an argument a reader reads, not a script."""
    return not w.startswith("-") and bool(DEPLOY_PATH.fullmatch(w)) and os.path.basename(w) == "deploy.sh"


def plain_deploy_args(args, valueless=()):
    """Every argument naming deploy.sh is a plain path a reader reads: not an option's value
    (the word after a -x/--opt word, bar --, a -20 count, or a flag in valueless whose value
    deploy_text_words already took), and not inside --opt=.../deploy.sh."""
    for k, w in enumerate(args):
        if not names_deploy([w]):
            continue
        if not plain_deploy_path(w):
            return False
        prev = args[k - 1] if k else ""
        if prev.startswith("-") and len(prev) > 1 and prev != "--" and not re.fullmatch(r"-\d+", prev):
            if prev not in valueless:
                return False
    return True


def output_redirect(words):
    """A segment's words hold an output redirect (>, >>, &>, >|, 2>, <>); a >&N duplication of
    one descriptor onto another writes no file."""
    for k, w in enumerate(words):
        if w and ">" in w and set(w) <= set("<>&|"):
            nxt = words[k + 1] if k + 1 < len(words) else ""
            if w == ">&" and (nxt.isdigit() or nxt == "-"):
                continue
            return True
    return False


def unwrapped_command(words, depth=0):
    """The command a segment runs once sudo/doas/env/nice/timeout/nohup/command/exec/busybox and
    `ssh <host>` are stripped: a list of candidate command words (an ssh remote line may hold
    several)."""
    words = command_words(words)
    if not words or depth > 6:
        return [os.path.basename(words[0]).lower()] if words else []
    name = os.path.basename(words[0]).lower()
    if name in WRAPPER_VALUE_OPTS:
        i = 1
        while i < len(words) and words[i].startswith("-") and len(words[i]) > 1:
            i += 2 if words[i] in WRAPPER_VALUE_OPTS[name] else 1
            if words[i - 1] == "--":
                break
        return unwrapped_command(words[i:], depth + 1)
    if name == "busybox":
        return unwrapped_command(words[1:], depth + 1)
    if name == "ssh":
        i = 1
        while i < len(words) and words[i].startswith("-") and len(words[i]) > 1:
            i += 2 if words[i] in SSH_VALUE_OPTS else 1
        rest = " ".join(words[i + 1 :])
        out = []
        for g in segments(rest):
            out += unwrapped_command(g, depth + 1)
        return out
    return [name]


def deploy_line_runs(segs):
    """A line that names deploy.sh (outside a message's text) runs it when any of its segments
    writes a file (an output redirect: cat deploy.sh > d.sh; bash d.sh) or when a segment other
    than the one naming it is a shell, an interpreter, xargs, parallel, source, ., eval or tee
    (cat deploy.sh | bash, echo deploy.sh | xargs bash), whatever their flags."""
    named = [names_deploy(deploy_text_words(command_words(g))) for g in segs]
    if not any(named):
        return False
    if any(output_redirect(g) for g in segs):
        return True
    for k, g in enumerate(segs):
        others_name = any(n for j, n in enumerate(named) if j != k)
        if others_name and any(DEPLOY_LINE_RUNNERS.fullmatch(c) for c in unwrapped_command(g)):
            return True
    return False


def stdin_runner(words):
    """This command runs what reaches it on stdin or from a file it reads lines of: a shell with
    no script, source of stdin, eval, xargs. Then a mention of deploy.sh anywhere on the line runs."""
    if not words:
        return False
    name = os.path.basename(words[0])
    if name in ("eval", "xargs", "parallel"):
        return True
    if name in DEPLOY_SHELLS + ("source", "."):
        i = 1
        while i < len(words) and words[i][:1] in ("-", "+") and len(words[i]) > 1:
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", words[i]):
                return False
            if re.fullmatch(r"-[A-Za-z]*s[A-Za-z]*", words[i]):
                return True
            i += 1
        return i >= len(words) or words[i] in ("<", "<<", "<<<", "-") or words[i].startswith(("/dev/", "<"))
    return False


def runs_deploy(raw, depth=0):
    """True when this simple command (its raw words) executes deploy.sh or a testbed state verb:
    in command position, as a shell's or source's script, inside a sh -c / su -c / eval string,
    anywhere in an ssh remote command, in a leading NAME=value, a git -c value or alias, or as an
    argument to any command that is not a reader. Reading, diffing, staging, grepping or a
    syntax check (exactly `bash -n <path>`) is not a run."""
    if depth > 6:
        return names_deploy(raw)
    words = command_words(raw)
    pre = raw[: len(raw) - len(words)] if words and raw[-len(words) :] == words else raw
    if names_deploy(pre):  # GIT_SSH_COMMAND='ssh lem .../deploy.sh', D=scripts/deploy.sh
        return True
    if not words:
        return False
    name = os.path.basename(words[0])
    toks = deploy_tokens(deploy_text_words(words))
    if any(testbed_state(toks, j) for j in range(len(toks))):
        return True
    if name == "deploy.sh":
        return True
    if name in ("gh", "ssh", "scp", "rsync", "sudo", "doas", "su", "watch"):
        # ssh: the remote command is a shell line, so a mention anywhere is a run
        return names_deploy(deploy_text_words(words)[1:]) or (
            name in ("su", "watch", "ssh") and runs_deploy_text(" ".join(words[1:]), depth + 1)
        )
    if name == "git":
        words = deploy_text_words(words)
        i = 1
        while i < len(words) and words[i].startswith("-"):
            w = words[i]
            if w in GIT_VALUE_OPTS and i + 1 < len(words):
                if names_deploy([words[i + 1]]):
                    return True
                i += 2
                continue
            if names_deploy([w]):
                return True
            i += 1
        sub = words[i] if i < len(words) else ""
        args = words[i + 1 :]
        if sub in DEPLOY_GIT_SUBS:
            return not plain_deploy_args(args, GIT_TEXT_FLAGS)
        return names_deploy(args)
    if name in DEPLOY_SHELLS:
        if name in DEPLOY_SYNTAX_SHELLS and len(words) == 3 and words[1] == "-n" and plain_deploy_path(words[2]):
            return False  # a syntax check reads the script and runs none of it
        i = 1
        while i < len(words) and words[i][:1] in ("-", "+") and len(words[i]) > 1:
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", words[i]):
                return (i + 1 < len(words) and runs_deploy_text(words[i + 1], depth + 1)) or names_deploy(
                    words[i + 2 :]
                )
            i += 1
        return names_deploy(words[1:])
    if name in ("source", "."):
        return names_deploy(words[1:])
    if name == "eval":
        return runs_deploy_text(" ".join(words[1:]), depth + 1)
    if name in DEPLOY_READERS:
        if name == "grep" and names_deploy(words) and any(GREP_RUNS.fullmatch(w) for w in words[1:]):
            return True
        return not plain_deploy_args(words[1:])
    return names_deploy(words)


def runs_deploy_text(text, depth=0):
    """runs_deploy over each simple command of a shell line, plus the line-wide cases: a mention
    anywhere when something on the line runs its stdin, and a dw server-state change."""
    segs = segments(text)
    words_all = [w for g in segs for w in deploy_text_words(command_words(g))]
    if server_state_change(deploy_tokens(words_all)):
        return True
    if any(stdin_runner(command_words(g)) for g in segs) and names_deploy(words_all):
        return True
    if deploy_line_runs(segs):
        return True
    return any(runs_deploy(g, depth) for g in segs)


def deploy_rule(raw, words, server, text):
    """No session deploys dw (R17): the driver deploys develop between GPU sessions, on every
    server, so a session's own MCP connection never holds the old server open. Refused for every
    role: running deploy.sh or testbed.sh update|start|restart|stop (runs_deploy), and restarting,
    stopping or killing dw's server by another name (server_state_change). Reading, editing,
    diffing, staging, grepping or `bash -n` of deploy.sh through DEPLOY_READERS is not a run and
    is allowed, unless the line writes a file or pipes to a runner (deploy_line_runs)."""
    if runs_deploy(raw) or runs_deploy_text(text):  # the line too: a bare D=.../deploy.sh segment
        deny(
            "no session deploys dw%s: the driver deploys develop between GPU sessions "
            "(running deploy.sh, testbed.sh update/start/restart/stop, or restarting dw-serve by "
            "any means are its; reading or editing deploy.sh is fine). "
            "Merge to develop, push, and hand off naming the deploy path (server or plugin)."
            % (" (the %s server too)" % server if server else "")
        )


ROLES = ("implementer", "lead", "consumer", "curator", "reviewer", "delegate")


def main():
    role = sys.argv[1] if len(sys.argv) > 1 else ""
    if role not in ROLES:
        deny("unknown guard role %r: the hook is configured with a role name it does not know." % role)
    data = json.load(sys.stdin)
    cwd = data.get("cwd") or os.getcwd()
    server = other_target()
    target = server if role == "consumer" else ""
    if (data.get("tool_name") or "").startswith("mcp__"):
        if role == "consumer":
            bench_deny_rule(data["tool_name"], data.get("tool_input", {}))
        return
    if data.get("tool_name") in ("Edit", "Write"):
        gh_config_write_rule(data.get("tool_input", {}).get("file_path", ""), cwd)
        if role in ("consumer", "implementer", "lead"):
            contract_write_rule(role, data.get("tool_input", {}).get("file_path", ""), cwd)
        if role == "consumer":
            ui_check_write_rule(data.get("tool_input", {}).get("file_path", ""), cwd)
            suite_add_only_rule(data.get("tool_name"), data.get("tool_input", {}), cwd)
        if target:
            target_file_rule(
                data.get("tool_input", {}).get("file_path", ""),
                cwd,
                target,
                os.environ.get("HARNEST_ROLE", "regression"),
            )
        return
    if data.get("tool_name") != "Bash":
        return
    cmd = fold_case(data.get("tool_input", {}).get("command", ""))
    if re.search(BROKEN_EXPANSION, cmd):  # bash joins them first; the readers below would not
        deny("no line break right after a $ or inside a variable's name or ${...}: write it on one line.")
    stripped, written = heredoc_cut(inline_cat_subs(cmd))  # a quoted-delimiter heredoc body is data, not commands
    subsegs, inner, residual = substitutions(stripped)
    segs = segments(stripped) + subsegs
    ifs_rule(stripped, segs)
    for text in [stripped] + inner:
        expansion_rules(text, role)
    unread = live_text(residual)
    left = bool(re.search(r"(?<!\\)(?:\$\(|`)", unread))
    while re.search(r"\([^()]*\)", unread):
        unread = re.sub(r"\([^()]*\)", " ", unread)
    # a $( or backtick left over, or (once a substitution was read) a stray ) that a case
    # pattern or a comment inside it would explain: the substitution was not read whole
    bare = UNQUOTE.sub("", stripped)
    gh_or_push = any(
        re.search(r"(?<![\w.-])gh(?![\w.-])", t) or re.search(r"(?<![\w.-])git(?![\w.-])[\s\S]*?\bpush\b", t)
        for t in (stripped, bare)
    )
    if gh_or_push and (left or (inner and ")" in unread)):
        deny(
            "a command substitution the guard cannot read (parentheses inside $(...)) on a gh/git line: run gh directly."
        )
    global HOOK_CWD, SOLE_COMMAND
    HOOK_CWD = data.get("cwd") or ""
    HEREDOC_PATHS[:] = written
    rest = re.sub(r"\d*>&\d+", " ", stripped)
    rsegs = segments(rest)
    SOLE_COMMAND = (
        bool(rsegs)
        and (len(rsegs) == 1 or all(ride_along_ok(g) for g in rsegs))
        and "`" not in rest
        and "$(" not in rest
        and "harnest:" not in rest
        and RELEASE_MARKER not in cmd
        and all(redirects_ok(g) for g in rsegs)
    )
    glob_rule(stripped)
    built_command_rule(stripped)
    if role == "consumer":
        consumer_root_rule(stripped)
        consumer_redirect_rule(data.get("tool_input", {}).get("command", ""))
    if re.search(GH_WORD, stripped) and gh_git_backtick(stripped):
        deny(BACKTICK_MSG)
    if any(re.search(RELEASE_KEY_WORDS, t, re.I) for t in (cmd, bare)):
        deny(
            "the release marker key, its ledger and lib/release_mac.py are run-release.sh's, which Don runs; "
            "no agent reads, signs or changes them (harnest#140)."
        )
    gh_config_line_rule([" ".join(deploy_text_words(seg)) for seg in segs])
    if re.search(r"(?<![\w.-])gh(?![\w.-])", bare) and UI_MARKER in cmd + bare:  # a heredoc here may fill a --body-file
        deny(UI_MARKER_MSG)
    if marker_through_punctuation(cmd):
        deny(
            "a release marker is run-release.sh's record of a gate Don ran or a problem he waived; no agent writes one."
        )
    if UNBALANCED and re.search(r"(?<![\w.-])gh(?![\w.-])", UNQUOTE.sub("", stripped)):
        deny("unbalanced quote in a gh command: write it on one line with matched quotes.")
    if role == "consumer":
        consumer_script_call_rule(stripped, segs)
        consumer_node_rule(data.get("tool_input", {}).get("command", ""), segs)
        consumer_python_rule(data.get("tool_input", {}).get("command", ""), segs)
    if role in ("implementer", "lead"):
        implementer_contract_rule(cmd)
    for raw in segs:
        words = command_words(raw)
        if not words:
            continue
        if role == "consumer":
            consumer_git_rule(words)
        if role != "implementer":
            git_output_rule(words)
        if role in ("implementer", "lead"):
            implementer_api_rule(words)
        if role in ("implementer", "lead"):
            wrapper_rule(words)
        deploy_rule(raw, words, server, stripped)
        if role == "implementer" and server:
            lead = 0  # env assignments before the command (FOO=1 ssh ...), not an ssh -o Key=value
            while lead < len(words) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[lead]):
                lead += 1
            cmdw = words[lead:]
            if (
                cmdw
                and os.path.basename(cmdw[0]) in ("ssh", "scp", "rsync")
                and not (os.path.basename(cmdw[0]) == "ssh" and ssh_host(cmdw) == own_host())
            ):
                deny(
                    "this loop runs against the %s server: ssh only to its host (%s), to read; no "
                    "scp or rsync; lem is off limits." % (server, own_host() or "unknown")
                )
        if (
            role == "consumer"
            and len(words) >= 3
            and os.path.basename(words[0]) == "gh"
            and words[1] == "issue"
            and words[2] not in CONSUMER_ISSUE_SUBCOMMANDS
        ):
            deny("gh issue %s is not a consumer action (delete, transfer, lock, pin, develop are Don's)." % words[2])
        if is_gh_issue(words, "edit"):
            claim_rule(words, server if role in ("consumer", "implementer") else "")
            if any(l.startswith("verified-on:") for l in flag_values(words, "--add-label")) and not target:
                deny("verified-on: marks a verification made on another server, by that server's tester.")
        if (
            target
            and is_gh_issue(words, "edit")
            and adds_verified(words)
            and "verified-on:mps" not in flag_values(words, "--add-label")
        ):
            deny(
                "on the %s server a verification adds verified-on:mps with status:verified, so lem "
                "can tell CUDA hasn't re-verified it." % target
            )
        if target and (is_gh_issue(words, "create") or is_gh_issue(words, "comment")):
            ticket_repo = os.environ.get("HARNEST_TICKET_REPO", "")
            harness_repo = os.environ.get("HARNEST_HARNESS_REPO", "dkackman/harnest")
            repo = flag_values(words, "--repo", "-R")
            if ticket_repo and (not repo or repo[-1] != ticket_repo) and not suite_request(words):
                deny(
                    "from the %s server, issues are filed and commented on %s only (--repo %s). "
                    "The one exception is a suite-change request: --repo %s with exactly "
                    "--label suite --label status:needs-approval." % (target, ticket_repo, ticket_repo, harness_repo)
                )
        if target and is_gh_issue(words, "comment") and label_lookup(words, "target:lem") is not False:
            deny(
                "from the %s server, no comment on an issue lem's loop holds (target:lem), or one "
                "that couldn't be checked: file your own with a backend: label and reference it." % target
            )
        if target and is_gh_issue(words, "create") and not suite_request(words):
            labels = flag_values(words, "--label", "-l")
            backends = [l for l in labels if l.startswith("backend:")]
            if (
                backends not in (["backend:mps"], ["backend:shared"])
                or any(l.startswith("target:") for l in labels)
                or len([l for l in labels if l.startswith("owner:")]) > 1
            ):
                deny(
                    "an issue from the %s server carries exactly one backend:mps or backend:shared "
                    "(a cuda bug can't be seen here), one owner, and no target: label (claims are "
                    "the driver's)." % target
                )
        if (is_gh_issue(words, "create") and "security" in flag_values(words, "--label", "-l")) or (
            is_gh_issue(words, "edit") and "security" in flag_values(words, "--add-label")
        ):
            deny(
                "a security finding is filed privately, never as a public issue: "
                "scripts/file-advisory.sh under the harness root, by its full path, with "
                "--summary ... --description-file ... --severity ..."
            )
        if is_gh_issue(words, "comment") or is_gh_issue(words, "create") or is_gh_issue(words, "edit"):
            unreadable_body_rule(flag_values(words, "--body-file", "-F"))  # every role: <(...), =(...), stdin
        if is_gh_issue(words, "comment") and any(w.split("=")[0] in ("--delete-last", "--edit-last") for w in words):
            deny(
                "gh issue comment --delete-last/--edit-last acts on the newest comment by the login every agent "
                "and run-release.sh share, which may be a release marker or Don's reply: post a new comment instead."
            )
        if carries_marker(words, UI_MARKER):
            deny(UI_MARKER_MSG)
        if carries_marker(words, RELEASE_MARKER):
            deny(
                "a release marker is run-release.sh's record of a gate Don ran or a problem he waived; no agent writes one."
            )
        added = (
            flag_values(words, "--add-label")
            if is_gh_issue(words, "edit")
            else flag_values(words, "--label", "-l")
            if is_gh_issue(words, "create")
            else []
        )
        if "status:plan-approved" in added:
            if role == "delegate":
                kinds = delegate_ruling(words)
                if kinds is None:
                    deny(
                        "status:plan-approved: post your ruling on this issue first (it must be the issue's newest "
                        "comment, starting `**Ruling (delegate for Don`), then approve."
                    )
                if kinds & DELEGATE_NEVER_APPROVES:
                    deny(
                        "a plan with a %s question is Don's to approve: pass it through to him instead."
                        % "/".join(sorted(kinds & DELEGATE_NEVER_APPROVES))
                    )
            else:
                deny(
                    "status:plan-approved is Don's (or his delegate's) to add: approving a feature plan is a "
                    "human decision, and no other agent may approve a plan, its own or another's."
                )
        if {"release", "release-blocker"} & set(added):
            deny(
                "release and release-blocker are Don's to add: a freeze, and what may move during "
                "one, are his calls (R14)."
            )
        label_sub = gh_label_write(words)
        if label_sub:
            deny(
                "gh label %s changes the repository's labels, which carry approvals only Don may give "
                "(bench-approved, release, arch-approved, status:plan-approved): ask Don to make label changes."
                % label_sub
            )
        alias_sub = gh_alias_write(words)
        if alias_sub:
            deny("gh alias %s can hide a gh command from the guard: agents run gh commands directly." % alias_sub)
        unread = gh_unread_command(words)
        if unread:
            deny(unread)
        if "bench-approved" in added:
            deny(
                "bench-approved is Don's to add: it approves a change to the tester bench's case set, "
                "a human decision (harnest#438)."
            )
        if is_gh_issue(words, "edit"):
            removed_all = flag_values(words, "--remove-label")
            if {"release", "release-blocker"} & set(removed_all):
                deny(
                    "release and release-blocker are Don's to remove: a freeze, and what may move during "
                    "one, are his calls (R14)."
                )
            if "status:plan-approved" in removed_all and not plain_withdrawal(words):
                deny(
                    "withdraw an approval alone, in the plain form: `gh issue edit <n> --repo "
                    "dkackman/diffusers-workflow --remove-label status:plan-approved` on its own line, "
                    "with no other flag or issue; make any other edit in a separate command."
                )
        if is_gh_issue(words, "create") and {"status:verified", "status:fixed-pending-verify"} & set(added):
            deny(
                "an issue is never filed already verified or already handed off: create it without a "
                "status label and let the hand-off and the tester add them."
            )
        if is_gh_issue(words, "edit"):
            if role != "curator":
                owner_rule(words)
            removed = flag_values(words, "--remove-label")
            lifts = "owner:don" in removed or ("status:needs-approval" in removed and still_parked(words))
            if lifts and not (role == "delegate" and delegate_ruling(words) is not None):
                deny(
                    "owner:don / status:needs-approval is a park with the human; only a human lifts it"
                    + (", or the delegate right after its own ruling on the issue." if role == "delegate" else ".")
                )
        if "arch-approved" in added:
            deny(
                "arch-approved is Don's to add: it waives new surface during a freeze, a ratchet rise and an "
                "architecture review's blocking finding, each his call."
            )
        if "arch-review" in added:
            deny(
                "arch-review is the loop driver's: it queues the architecture review of a hand-off that "
                "changed dw/ or dw_mcp/."
            )
        if is_gh_issue(words, "edit") and "arch-review" in flag_values(words, "--remove-label") and role != "reviewer":
            deny(
                "only the reviewer removes arch-review, with its verdict: the architecture review comes "
                "before the tester's."
            )
        kind = os.environ.get("HARNEST_SESSION_KIND")
        plans = role == "lead" and kind in ("design", "decompose")
        if "ui-review" in added and not plans:
            deny(
                "ui-review comes with the ticket, from whoever files it or the lead's design: a session that "
                "builds the change doesn't pick its verifier."
            )
        if is_gh_issue(words, "edit"):
            if "ui-review" in flag_values(words, "--remove-label") and (role, kind) != ("reviewer", "ui"):
                deny("only the UI review removes ui-review, with its verdict.")
            if kind == "ui" and role == "reviewer" and not own_issue(words):
                deny("a UI review edits its own ticket alone: name it once, by its number.")
            rewrites = flag_values(words, "--body", "-b", "--body-file", "-F")
            if rewrites and not plans and label_lookup(words, "ui-review") is not False:
                deny(
                    "this ticket carries ui-review: its body names the invariant and the check it is reviewed "
                    "by, so only its author changes it. Put what you have to say in a comment."
                )
        if role == "reviewer":
            if kind == "arch" and is_gh_issue(words, "close"):
                deny("an architecture review closes nothing: pass the fix on (remove arch-review) or bounce it.")
            if kind == "ui" and is_gh_issue(words, "close") and os.environ.get("HARNEST_UI_CLOSE") != "1":
                deny(
                    "this ticket isn't yours to close: your prompt says what follows a pass, and why. Bounce it, "
                    "or pass it on to the tester (remove ui-review)."
                )
            if kind == "ui" and is_gh_issue(words, "close") and not own_issue(words):
                deny("a UI review closes its own ticket alone: name it once, by its number.")
            if adds_verified(words):
                deny("status:verified claims an MCP check; a docs review adds status:reviewed instead.")
        if role == "delegate":
            delegate_scope_rule(words)
            if is_gh_issue(words, "close") or is_gh_issue(words, "reopen"):
                deny("a ruling closes nothing: hand the issue to the agent the ruling names, which closes it.")
            if adds_verified(words):
                deny("status:verified is the tester's to add, from a real MCP call.")
        if role in ("implementer", "lead", "reviewer"):
            if role != "reviewer" and closes_completed(words):
                deny(
                    "only the tester closes an issue as completed. gh closes as completed by default: "
                    'pass --reason "not planned" for wontfix/duplicate.'
                )
            if role != "reviewer" and adds_verified(words):
                deny("status:verified is the tester's to add, from a real MCP call.")
        aliases = git_alias_opts(words)
        if aliases:
            deny(
                "no %s on a git command line: an alias defined there can hide a push from the push "
                "rules. Run the command it stands for directly." % aliases[0]
            )
        gw, shell_alias = git_alias(words, cwd) if os.path.basename(words[0]) == "git" else (words, None)
        if shell_alias is not None and (role == "implementer" or re.search(GIT_PUSH_IN_WORD, shell_alias, re.S)):
            deny(
                "`git %s` is a shell alias (!%s), which runs where the guard cannot read it: run the "
                "command it stands for directly." % (git_split(words)[1], shell_alias)
            )
        problem = git_push_problem(gw)  # a push to master, or a force push, is no role's to make
        if problem:
            deny(problem)
        if role == "implementer":
            if is_gh_issue(words, "edit") and "status:fixed-pending-verify" in flag_values(words, "--add-label"):
                arch_gate(cwd, "HEAD", lambda words=words: issue_has_label(words, "arch-approved"))
                handoff_gate(cwd)
            base = pr_merge_base(words)
            if base in ("", "develop") and merge_gated(cwd):
                deny(
                    "this merges a PR into develop%s on GitHub, where the hot zone, the architecture ratchet "
                    "and the freeze can't see what it adds. Merge it locally and push develop, which they "
                    "check." % ("" if base else " (or its base couldn't be read)")
                )
            problem = config_write_problem(words) or implementer_push_problem(gw, segs, cwd)
            if problem:
                deny(problem)
            sp = git_split(words)
            if sp and sp[1] not in git_builtins() and env_changes(segs):
                deny(
                    "no environment change (%s) on a line running `git %s`, which isn't built in: "
                    "an alias can come from the environment (GIT_CONFIG_*) and hide a push. Run it "
                    "without them." % (", ".join(env_changes(segs)), sp[1])
                )
            if len(segs) > 1 and push_rides_line(gw, cwd):
                deny(
                    "a push of develop (or of the current branch) runs as its own command, with nothing "
                    "before or after it on the line (no &&, ;, | or cd): the push gate checks the commit "
                    "as the line starts, and anything run first can change what is pushed. Run the merge "
                    "or commit first, then run the push as its own command (`git -C <dir> push ...` for "
                    "another checkout)."
                )
            issue = os.environ.get("HARNEST_ISSUE", "")
            push = pushed_develop(gw, cwd)
            if push:  # the hot zone and ratchet need no issue; the waiver and new surface do
                arch_gate(
                    push[0],
                    push[1],
                    (
                        lambda issue=issue: (
                            label_on(issue, os.environ.get("HARNEST_TICKET_REPO", ""), "arch-approved") is True
                        )
                    )
                    if issue
                    else None,
                )
                turn = push_lock(push[0])
                handoff_gate(push[0], base=develop_tip(push[0]), ref=push[1], push=True)
                pushed = subprocess.run(
                    ["git", "-C", push[0], "rev-parse", "--verify", "-q", push[1] + "^{commit}"],
                    capture_output=True,
                    text=True,
                ).stdout.strip()
                hold_push_turn(turn, push[0], pushed)
        elif role == "consumer":
            # A tester HANDOFF session applies a harness-side edit the
            # implementer asked for and closes the issue as done: nothing
            # to run over MCP, so its close is exempt. Adding
            # status:verified is not: that label claims an MCP check.
            handoff = os.environ.get("HARNEST_SESSION_KIND") == "handoff"
            if adds_verified(words) or (closes_completed(words) and not handoff):
                if not session_called_mcp(data.get("transcript_path", "")):
                    deny(
                        "verifying (closing as completed / status:verified) needs a real MCP call in this "
                        "session, and this session has made none. Re-run the repro over the dw tools first."
                    )


try:
    main()
except SystemExit:
    raise
except Exception as exc:  # a crash must refuse the call, never let it through
    print(f"Blocked by the harness guard (R3): guard error: {type(exc).__name__}: {exc}", file=sys.stderr)
    sys.exit(2)
