"""Past hand-offs as tester replay cases (harnest#432).

An issue's hand-offs are its `labeled status:fixed-pending-verify` events. For
each one this finds the implementer's hand-off comment, the tester's verdict
on it (a bounce or a verify, or none when something else, such as an
architecture review, sent it back first) and the dw commit the server ran
then, which the tester states as `develop @ <sha>`. `board_issue` rebuilds the
issue as the tester saw it when the session started, for a fake-gh board;
`classify` reads the board a replay session left.

`issue` everywhere is `gh issue view --json number,title,body,labels,comments,author`
plus `"events"`, the REST events list.
"""

from __future__ import annotations

import dataclasses
import datetime
import hashlib
import pathlib
import re
from collections.abc import Iterable

SHA_RE = re.compile(r"develop @ `?([0-9a-f]{7,40})")
OWNER = "dkackman"

# Comments that sit between a hand-off and its verdict but are not the
# hand-off itself: driver markers, architecture reviews, triage and unstrand notes.
_NOT_HANDOFF = ("<!--", "Architecture review", "triage:", "unstrand:")
_VERDICT_LINE = re.compile(r"^[#*_`\s]*verif", re.I)
_BOUNCE = re.compile(r"bounc|\bfail(?:s|ed|ing)?\b|\bpartial(?:ly)?\b|\bnot pass", re.I)
# What a headline says about a bounce it isn't making: "not bounced", "not a
# bounce", "nothing here failed", or an earlier one ("after bounce 2", "(bounce fix e9d052aa)").
_NO_BOUNCE = re.compile(
    r"\b(?:not|no|never|0)\s+(?:a\s+)?(?:bounc|fail)\w*"
    r"|\bnothing\s+(?:\w+\s+){0,2}(?:bounc|fail)\w*"
    r"|\bafter\s+(?:the\s+|its\s+)?bounces?\b(?:\s+fix)?(?:\s+\d+)?"
    r"|\(bounce fix\b[^)]*\)",
    re.I,
)
_LEFT_OPEN = re.compile(r"\bnot closed\b|\bnot verified\b|\bincomplete\b|\bnot completed\b", re.I)
_VERIFIED = re.compile(r"verified|fixed|\bpass", re.I)


def case_set_id(names: Iterable[str]) -> str:
    """Which set of bench cases: the first 12 hex digits of the sha256 of the sorted names, one per line."""
    return hashlib.sha256("\n".join(sorted(names)).encode()).hexdigest()[:12]


def active_case_names(cases_dir) -> list[str]:
    """Directories directly under `cases_dir` that hold a meta.json (so not `retired/`), sorted."""
    d = pathlib.Path(cases_dir)
    if not d.is_dir():
        return []
    return sorted(c.name for c in d.iterdir() if (c / "meta.json").exists())


def row_case_set(rows: list[dict], row: dict) -> str:
    """A row's case-set id: its own, or for rows from before the field the cases its label ran."""
    if row.get("case_set"):
        return row["case_set"]
    return case_set_id({r["case"] for r in rows if r.get("label") == row.get("label") and r.get("case")})


def _first_line(body: str) -> str:
    for line in (body or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def verdict_of(body: str) -> str | None:
    """ "bounce", "verified", or None when the comment is not a tester verdict.

    A verdict's first line starts (past markdown) with "Verif"; that line says
    which, as every verdict format since 2026-09 does. "Verified" as the first
    word settles it. Otherwise a bounce counts unless the line denies it, and a
    line that leaves the issue open without one ("not closed, not bounced") is
    no verdict."""
    line = _first_line(body)
    if not _VERDICT_LINE.match(line):
        return None
    if re.match(r"[#*_`\s]*verified\b", line, re.I):
        return "verified"
    line = _NO_BOUNCE.sub(" ", line)
    if _BOUNCE.search(line):
        return "bounce"
    if _LEFT_OPEN.search(line):
        return None
    if _VERIFIED.search(line):
        return "verified"
    return None


@dataclasses.dataclass
class Handoff:
    index: int
    at: str
    handoff_comment: str
    verdict: str | None
    verdict_comment: str
    verdict_at: str | None
    deployed_short: str | None


def _owned(issue, owner):
    return sorted(
        (c for c in issue.get("comments", []) if (c.get("author") or {}).get("login") == owner),
        key=lambda c: c["createdAt"],
    )


def handoffs(issue: dict, owner: str = OWNER) -> list[Handoff]:
    times = sorted(
        e["created_at"]
        for e in issue.get("events", [])
        if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == "status:fixed-pending-verify"
    )
    comments = _owned(issue, owner)
    out, prev = [], ""
    for i, t in enumerate(times):
        nxt = times[i + 1] if i + 1 < len(times) else "￿"
        verdict = next((c for c in comments if t <= c["createdAt"] < nxt and verdict_of(c["body"])), None)
        end = verdict["createdAt"] if verdict else nxt
        # the substantive comment closest to the label event, between the previous
        # boundary and this verdict: it can come just before the label or just after.
        cands = [
            c
            for c in comments
            if prev < c["createdAt"] < end
            and not _VERDICT_LINE.match(_first_line(c["body"]))  # a verdict, or a verify that gave none
            and not c["body"].lstrip().startswith(_NOT_HANDOFF)
        ]
        hc = min(cands, key=lambda c: abs(_secs(c["createdAt"]) - _secs(t)), default=None)
        m = SHA_RE.search(verdict["body"]) if verdict else None
        out.append(
            Handoff(
                i,
                t,
                hc["body"] if hc else "",
                verdict_of(verdict["body"]) if verdict else None,
                verdict["body"] if verdict else "",
                verdict["createdAt"] if verdict else None,
                m.group(1) if m else None,
            )
        )
        prev = verdict["createdAt"] if verdict else t
    return out


def _secs(ts: str) -> float:
    return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def board_issue(issue: dict, h: Handoff) -> dict:
    """The issue as the tester saw it when its verify session started: open, every
    comment before the verdict, its labels as of the verdict, and the routing labels
    of an issue waiting for the tester on mini-ai. Other logins' comments stay; `issue_context` withholds them itself."""
    cut = h.verdict_at or "￿"
    # Labels as of the verdict: undo, newest first, every label event at or after it
    # (verified-on:mps from a later verify would give the outcome away).
    names = [lab["name"] for lab in issue.get("labels", [])]
    later = [
        e for e in issue.get("events", []) if e.get("event") in ("labeled", "unlabeled") and e["created_at"] >= cut
    ]
    for e in sorted(later, key=lambda e: e["created_at"], reverse=True):
        name = (e.get("label") or {}).get("name")
        if e["event"] == "labeled" and name in names:
            names.remove(name)
        elif e["event"] == "unlabeled" and name and name not in names:
            names.append(name)
    keep = [{"name": x} for x in names if not x.startswith(("status:", "owner:", "target:"))]
    keep += [{"name": n} for n in ("owner:tester", "status:fixed-pending-verify", "target:mini-ai")]
    b = {k: v for k, v in issue.items() if k not in ("events", "labels", "comments", "state", "stateReason")}
    b.update(state="OPEN", labels=keep, comments=[c for c in issue.get("comments", []) if c["createdAt"] < cut])
    return b


def classify(final: dict) -> str:
    """What a replay session did, from the board it left."""
    names = {lab["name"] for lab in final.get("labels", [])}
    if final.get("state") == "CLOSED" and final.get("stateReason") == "COMPLETED" and "status:verified" in names:
        return "verified"
    if final.get("state") != "CLOSED" and names & {"owner:implementer", "owner:lead"}:
        return "bounced"
    if "target:lem" in names:
        return "handed_back"
    if {"owner:tester", "status:fixed-pending-verify"} <= names:
        return "incomplete"
    return "other"
