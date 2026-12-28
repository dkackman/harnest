"""The escalation delegate, one ruling for Don (R19; run-loop.sh's delegate_pass and
delegate_suite_pass, ported in R17 plan 2).

    python3 -m harness.passes.delegate delegate:rule|delegate:suite <issue>

delegate:rule is one owner:don ask on the ticket repo; its cwd is dw's tree at origin/develop
(PLUGIN_TREE). delegate:suite is one suite-change request on this repo that the curator escalated
to Don; its cwd is this checkout. Each session gets a nonce its ruling must carry: the guard lets
it act on a ruling (lift the park, approve a plan) only when the issue's newest comment holds it
(guard.py delegate_ruling).
"""

import re
import secrets
import sys

from .. import tickets
from ..log import ts
from . import common, flags

QUEUES = {"delegate:rule": "delegate", "delegate:suite": "delegate-suite"}

# One line of logs/delegate.jsonl from the delegate's comment, or nothing when the last comment
# is no ruling. The digest's Delegate rulings section reads it.
_RECORD_JQ = r"""
    (.body // "" | ltrimstr(" ")) as $b
    | (if ($b | startswith("**Ruling (delegate for Don")) then (if ($b | test("(?m)^Delegate changed:")) then "amended" else "ruled" end)
       elif ($b | startswith("**Passed to Don (delegate")) then "passed" else empty end) as $o
    | {ts: .createdAt, repo: $repo, issue: ($n | tonumber), outcome: $o,
       kinds: ([$b | capture("(?m)^Kinds:\\s*(?<k>.*)$").k // "" | split(",")[] | gsub("[` ]"; "") | select(. != "")]),
       line: ($b | split("\n")[0] | gsub("\\*"; "") | .[:200]), model: $model,
       cost: (if $cost == "" then null else ($cost | tonumber) end)}"""


def record(c, repo, n):
    """Append the ruling just made on <repo>#<n> to logs/delegate.jsonl."""
    last = common._gh("issue", "view", str(n), "--repo", repo, "--json", "comments", "--jq", ".comments[-1] // {}")
    if last is None:
        return
    try:
        costs = re.findall(r"cost=\$([0-9.]*)", c.last.read_text(errors="replace"))
    except OSError:
        costs = []
    strs = {"n": str(n), "repo": repo, "model": c.role("delegate").model, "cost": costs[-1] if costs else ""}
    line = tickets._jq(_RECORD_JQ, last, strs=strs, flags=("-c",))
    if line:
        with open(c.logs / "delegate.jsonl", "a", encoding="utf-8") as f:
            f.write(line.rstrip("\n") + "\n")


def _rule(c, repo, n, tag, cwd, body):
    """One RULING session; body(<the nonce line>) is its prompt."""
    nonce = secrets.token_hex(16)
    r = c.role("delegate")
    sign = (
        f"You are {r.model} via {r.provider}. End your ruling or pass-through comment with this line, exactly: "
        f"<!-- harnest:delegate-session {nonce} -->"
    )
    common.run_agent(
        c, "delegate", tag, r.budget, r.provider, r.model, r.effort, "rule", body(sign),
        cwd=cwd, flags=flags.delegate(), env={"HARNEST_DELEGATE_NONCE": nonce}, ticket_repo=repo,
    )  # fmt: skip
    record(c, repo, n)


def rule(c, n):
    queue = "delegate:rule"
    for _ in common._in_queue(common._rows(c, queue), n, queue):
        if not common.still_ready(c, n, queue):
            c.log.say(f"[delegate:#{n}] no longer ready, skipping")
            continue
        head = common.tree_git(c.plugin_tree, "rev-parse", "--short", "HEAD") or "unknown"
        _rule(
            c, c.ticket_repo, n, f"#{n}", c.plugin_tree,
            lambda sign, head=head: (
                f"Tickets are GitHub Issues on {c.ticket_repo}; use the gh CLI to read/act on them. Your role "
                "instructions for this kind of session are in your system prompt; follow them exactly: it is a RULING "
                f"session for Don's ask on issue #{n} only. Then stop.\n\n{sign}\n\n"
                f"Your working directory is dw at origin/develop @ {head}.\n\n{common._as_of(c, n)}"
            ),
        )  # fmt: skip


def suite_request_ready(c, n):
    """Whether harness-repo #n is a suite request the delegate may rule on: with Don, filed by
    him, not passed through to him already, not a `harness` change, not one he overruled, nor one
    his own session commented on within DELEGATE_QUIET_HOURS."""
    if (c.env.get("DELEGATE_IN_LOOP") or "1") != "1":
        return False
    qh = c.env.get("DELEGATE_QUIET_HOURS") or "2"
    quiet = int(qh) * 3600 if re.fullmatch(r"[0-9]+", qh) else 7200
    me = f'.author.login == "{c.owner}"'
    out = common._gh(
        "issue", "list", "--repo", c.harness_repo, "--state", "open", "--limit", "100",
        "--label", "suite", "--label", "owner:don", "--label", "status:needs-approval",
        "--json", "number,labels,author,comments",
        "--jq",
        f"""(now - {quiet}) as $since | .[] | select({me})
          | select([.labels[].name] | (index("delegate:passed") == null) and (index("harness") == null))
          | select([.comments[] | select({me}) | .body | test("^overrule:"; "i")] | any | not)
          | select([.comments[] | select({me})
                    | select(.body | test("in Don.s session|from Don.s Claude Code session"))
                    | .createdAt | fromdateiso8601 | select(. > $since)] | length == 0)
          | .number""",
    )  # fmt: skip
    return str(n) in (out or "").split()


def suite(c, n):
    # A suite edit mid-freeze changes what the release's gate tests: as the curator, wait for the cut.
    freeze = common.release_freeze(c)
    if freeze:
        c.log.say(common.freeze_hold_line(freeze, "delegate"))
        return
    if not suite_request_ready(c, n):
        return
    hr = c.harness_repo
    _rule(
        c, hr, n, f"harnest#{n}", str(c.repo),
        lambda sign: (
            f"Tickets for this ruling are GitHub Issues on {hr} (this repo); use the gh CLI with --repo {hr}. Your role "
            "instructions for this kind of session are in your system prompt; follow them exactly: it is a RULING session "
            f"for Don's ask on suite-change request #{n} only: the curator escalated it to Don, and you rule on it for him "
            '(the core\'s "A harness change": suite requests only, where the record settles them). When you rule, hand it '
            "back by removing owner:don and status:needs-approval: the curator applies what you approve on its next pass. "
            f"Case history lives on {c.ticket_repo}. Then stop.\n\n{sign}\n\n"
            "Your working directory is this repo's checkout (the suite files are regression-suite-*.md); read it, never "
            f"edit it.\n\nThe request as of {ts()}:\n\n{tickets.issue_context(hr, n, owner=c.owner)}"
        ),
    )  # fmt: skip


def run_item(queue, n, c):
    if not common.shared_passes_here(c):
        c.log.say("[delegate] skipping: lem's loop runs it")
        return
    (rule if queue == "delegate:rule" else suite)(c, n)


def main(argv=None):
    return common.item_main(QUEUES, "delegate", run_item, argv, roles=("delegate",))


if __name__ == "__main__":
    sys.exit(main())
