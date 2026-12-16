"""The approval check for tester bench proposals (harnest#438).

Closing an issue as completed is not enough: agents share Don's gh login, so a
close cannot tell who did it. The guard refuses every agent role the
`bench-approved` label, so a proposal is approved only when it is closed as
completed AND carries that label, which only Don can add.
"""

from __future__ import annotations

LABEL = "bench-approved"


def approved(issue: dict) -> bool:
    """True for a `gh issue list --json number,state,stateReason,labels` item that is
    closed as completed and labelled `bench-approved`."""
    names = {lab.get("name") for lab in issue.get("labels") or []}
    return issue.get("state") == "CLOSED" and issue.get("stateReason") == "COMPLETED" and LABEL in names
