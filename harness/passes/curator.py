"""The curator's ruling on one suite-change request (R17 plan 2; run-loop.sh's curator_pass).

    python3 -m harness.passes.curator curator <issue on HARNESS_REPO>

An open `suite` issue Don's login filed and that isn't waiting on him. The session edits its own
suite tree (HARNEST_SESSION_TREE); what its ruling left on the issue decides how the driver's
landing commits that edit: an approved removal is logged, any other is warned about.
"""

import sys

from .. import session, tickets
from ..log import ts
from . import common, flags


def requests(c):
    """The requests for the curator now. Not filtered on status:needs-approval: Don hands an
    escalation back by removing owner:don, and often clears the status too."""
    out = common._gh(
        "issue", "list", "--repo", c.harness_repo, "--state", "open", "--limit", "100", "--label", "suite",
        "--json", "number,labels,author", "--jq",
        f'.[] | select(.author.login == "{c.owner}") | select([.labels[].name] | index("owner:don") == null) | .number',
    )  # fmt: skip
    return [int(x) for x in (out or "").split()]


def verdict_note(c, n):
    """(subject, kind) for the landing. A request closed as completed was applied, one left open
    with owner:don was applied in part (review.md): the approved route. Any other outcome that
    still changed the suite is overreach: a plain subject, and the audit warns."""
    ref = f"{c.harness_repo}#{n}"
    v = common._gh(
        "issue", "view", str(n), "--repo", c.harness_repo, "--json", "state,stateReason,labels", "--jq",
        'if .state == "OPEN" and any(.labels[]; .name == "owner:don") then "ESCALATED" '
        'else .state + " " + .stateReason end',
    )  # fmt: skip
    v = (v or "").strip()
    if v == "CLOSED COMPLETED":
        return f"curator: applied {ref}", "curator:review"
    if v == "ESCALATED":
        return f"curator: applied {ref} in part", "curator:review"
    return f"suite: curator session on {ref}", ""


def run_item(queue, n, c):
    if not common.shared_passes_here(c):
        c.log.say("[curator] skipping: lem's loop runs it")
        return
    # a suite edit mid-freeze changes what the release's regression gate tests (R14)
    freeze = common.release_freeze(c)
    if freeze:
        c.log.say(common.freeze_hold_line(freeze, "curator"))
        return
    if n not in requests(c):
        return
    r = c.role("curator")
    prompt = (
        f"This is a REVIEW session for suite-change request #{n} on {c.harness_repo} (this repo) only: your role "
        f"instructions for it are in your system prompt. Case history lives on the ticket repo, {c.ticket_repo}. Then "
        f"stop.\n\nThe request as of {ts()}:\n\n{tickets.issue_context(c.harness_repo, n, owner=c.owner)}"
    )
    common.run_agent(
        c, "curator", f"harnest#{n}", r.budget, r.provider, r.model, r.effort, "review", prompt,
        cwd=c.suite_cwd, env=c.suite_env,
        flags=[*c.mcp_flags(), *session.ISOLATION_FLAGS, *flags.curator_review(c.mcp_name)],
    )  # fmt: skip
    common.land_note(c, *verdict_note(c, n), role="curator")


def main(argv=None):
    return common.item_main({"curator": "curator"}, "curator", run_item, argv, roles=("curator",))


if __name__ == "__main__":
    sys.exit(main())
