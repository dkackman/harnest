"""The read-only reviewer, one session for one issue (R17 plan 2; run-loop.sh's reviewer_pass).

    python3 -m harness.passes.reviewer reviewer:docs|reviewer:arch <issue>

docs: a fix the tester can't observe, handed off with the docs-review label because it changed
only files neither the server nor the plugin serves. arch: a hand-off that changed dw/ or dw_mcp/
(code.arch_review_after), reviewed against dw's docs/ARCHITECTURE.md before the tester verifies.
Its cwd is the merged tree at origin/develop the driver made for it (PLUGIN_TREE).

A loop that doesn't run the shared passes still reviews the issues it has claimed:
lib/classify.jq holds those from every other loop.
"""

import re
import sys

from . import common, flags

QUEUES = {"reviewer:arch": "reviewer-arch", "reviewer:docs": "reviewer-docs"}
MARKER = "<!-- harnest:arch-review "


def arch_range(c, n):
    """The (base, head) of the driver's last arch-review marker on #n, or None."""
    out = common._gh(
        "issue", "view", str(n), "--repo", c.ticket_repo, "--json", "comments", "--jq",
        f'[.comments[] | select(.author.login == "{c.owner}") | .body | select(startswith("{MARKER}")) '
        f'| split("\\n")[0] | ltrimstr("{MARKER}") | rtrimstr(" -->")] | last // ""',
    )  # fmt: skip
    m = re.fullmatch(r"([0-9a-f]{7,40}) ([0-9a-f]{7,40})", (out or "").strip())
    return m.groups() if m else None


def session_kind(c, n, kind):
    """What the prompt calls the session: for arch, the change under review."""
    if kind == "docs":
        return "a DOCS REVIEW session"
    r = arch_range(c, n)
    if r is None:  # the label was added by hand
        return (
            "an ARCHITECTURE REVIEW session. There is no arch-review marker from the driver: "
            "the hand-off comment names the commits."
        )
    log = common.tree_git(c.plugin_tree, "log", "--format=%h %s", f"{r[0]}..{r[1]}", "--", "dw", "dw_mcp")
    lines = "\n".join(log.split("\n")[:30])
    return (
        f"an ARCHITECTURE REVIEW session. The change is `git diff {r[0]} {r[1]}` under dw/ and dw_mcp/ (from the "
        f"driver's arch-review marker); its commits that name #{n} are this issue's, the rest of the range is other "
        f"work:\n{lines}"
    )


def run_item(queue, n, c):
    kind = queue.split(":")[1]
    for row in common._in_queue(common._rows(c, queue), n, queue):
        if not common.shared_passes_here(c) and not (
            common.claimed_here(c, n) or (row.parent is not None and common.claimed_here(c, row.parent))
        ):
            c.log.say(f"[reviewer:#{n}] skipping: unclaimed, lem's loop runs it")
            continue
        if not common.still_ready(c, n, queue):
            c.log.say(f"[reviewer:#{n}] no longer ready, skipping")
            continue
        what = session_kind(c, n, kind)
        head = common.tree_git(c.plugin_tree, "rev-parse", "--short", "HEAD") or "unknown"
        prompt = (
            f"Tickets are GitHub Issues on {c.ticket_repo}; use the gh CLI to read/act on them. Your role "
            f"instructions for this kind of session are in your system prompt; follow them exactly: it is {what}\n\n"
            f"It is for issue #{n} only. Then stop.\n\n"
            f"Your working directory is the merged tree at origin/develop @ {head}.\n\n"
            f"{common._as_of(c, n)}"
        )
        r = c.role("reviewer")
        common.run_agent(
            c, "reviewer", f"#{n}", r.budget, r.provider, r.model, r.effort, kind, prompt,
            cwd=c.plugin_tree, flags=[*c.mcp_flags(), *flags.reviewer(c.mcp_name)],
        )  # fmt: skip


def main(argv=None):
    return common.item_main(QUEUES, "reviewer", run_item, argv, roles=("reviewer",))


if __name__ == "__main__":
    sys.exit(main())
