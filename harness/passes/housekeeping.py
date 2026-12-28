"""The loop driver's passes that run no session (R17 plan 2; run-loop.sh's park_issue, unpark_pass,
consolidation_pass and ensure_loop_labels, and providers.sh's park_external_issues).

    python3 -m harness.passes.housekeeping run                    once a poll
    python3 -m harness.passes.housekeeping park <issue> <reason>  with Don, for the driver
    python3 -m harness.passes.housekeeping labels                 the labels the loop adds, at startup

Exit 0, or 1 when a pass broke or a park did not land.
"""

import json
import os
import re
import subprocess
import sys
import time
import traceback

from .. import agent_user, session
from ..log import err
from . import common

USAGE = "usage: python3 -m harness.passes.housekeeping run | park <issue> <reason> | labels"
LABELS = (
    "backend:shared backend:cuda backend:mps verified-on:mps claim-moved arch-review ui-review consolidation delegate:passed"
).split()


def _edit(c, n, *args):
    ok = common._gh("issue", "edit", str(n), "--repo", c.ticket_repo, *args) is not None
    common._invalidate(c)  # whether or not it landed: gh may fail after GitHub took it
    return ok


def _comment(c, n, body):
    return common._gh("issue", "comment", str(n), "--repo", c.ticket_repo, "--body", body) is not None


def _json(*args):
    try:
        return json.loads(common._gh(*args) or "")
    except ValueError:
        return None


# --- issues someone else filed ------------------------------------------------


def _login(x):
    return (x.get("author") or {}).get("login") or "ghost"  # GitHub's name for a deleted account


def park_external(c):
    """Each open issue not filed by Don's login goes to him, once: after his hand-back (the parking
    comment is there) it stays where he put it."""
    issues = _json(
        "issue", "list", "--repo", c.ticket_repo, "--state", "open", "--limit", "200",
        "--search", f"-author:{c.owner}", "--json", "number,author,labels,comments",
    )  # fmt: skip
    if issues is None:
        c.log.say("[loop] could not list issues to check for external filings; skipping this cycle")
        return
    for i in issues:
        n, author, labels = i["number"], _login(i), [x["name"] for x in i["labels"]]
        parked = any(
            _login(x) == c.owner and (x["body"] or "").startswith("Parked for human review: filed by @")
            for x in i["comments"]
        )
        if author == c.owner or "status:needs-approval" in labels or parked:
            continue
        off = [x for x in labels if x.startswith(("owner:", "status:")) and x != "owner:don"]
        ok = _edit(
            c, n, *[w for x in off for w in ("--remove-label", x)],
            "--add-label", "owner:don", "--add-label", "status:needs-approval",
        ) and _comment(
            c, n,
            f"Parked for human review: filed by @{author}, not by @{c.owner}. The agent loop only acts on issues from "
            f"@{c.owner} unasked; a human will triage this and hand it off (`owner:implementer`, drop "
            "`status:needs-approval`) if it should enter the loop.",
        )  # fmt: skip
        c.log.say(
            f"[loop] parked #{n} (filed by @{author}) as owner:don + status:needs-approval"
            if ok
            else f"[loop] failed to park #{n} (filed by @{author})"
        )


# --- what dw's stabilization freeze parked --------------------------------------


def _before_the_park(c, n):
    """(when the freeze parked #n, the owner it had then); "" for what the history doesn't say.
    None when gh failed."""
    out = common._gh(
        "api", "--paginate", f"repos/{c.ticket_repo}/issues/{n}/events", "--jq",
        '.[] | select(.event == "labeled" or .event == "unlabeled") | "\\(.event)\\t\\(.created_at)\\t\\(.label.name)"',
    )  # fmt: skip
    if out is None:
        return None
    events = [ln.split("\t") for ln in out.splitlines()]
    since = ([at for ev, at, name in events if (ev, name) == ("labeled", "stabilization")] or [""])[-1]
    owners = [
        name
        for ev, at, name in events
        if ev == "unlabeled" and name.startswith("owner:") and name != "owner:don" and (not since or at <= since)
    ]  # one gh edit moved both labels
    return since, (owners or [""])[-1]


def _stays(c, n):
    """(the owner to hand #n back to, why it stays with Don instead); None when gh failed."""
    was = _before_the_park(c, n)
    issue = _json("issue", "view", str(n), "--repo", c.ticket_repo, "--json", "labels,comments")
    if was is None or issue is None:
        return None
    since, owner = was
    said = [x["name"] for x in issue["labels"]] + [x["body"] for x in issue["comments"] if x["createdAt"] >= since]
    said = "\n".join(said)
    if not owner:
        why = "its label history has no owner from before the park to restore"
    elif any(x["name"] == "status:needs-approval" for x in issue["labels"]):
        why = "it also carries status:needs-approval, your park"
    elif re.search(r"hot[- ]zone", said, re.I):
        why = "it was parked by the hot-zone rule, which outlives the freeze"
    elif re.search(r"ratchet|arch_metrics|[a-z_]+: [0-9]+ -> [0-9]+", said, re.I):
        why = (
            "it was parked by the architecture ratchet, which outlives the freeze (arch-approved and a baseline.json "
            "raise waive it)"
        )
    else:
        why = ""
    return owner, why


def unpark(c):
    """Once each time dw's stabilization freeze lifts (stamped, and the stamp cleared while frozen):
    every open issue the freeze parked (stabilization + owner:don) goes back to the owner it had, or
    stays with Don with one comment saying why. Stamped only when every gh call worked: a blip leaves
    the lift to the next poll, which skips the comments already posted for it (.told)."""
    stamp = c.logs / ".unparked-stabilization"
    told = c.logs / ".unparked-stabilization.told"
    if c.frozen != "0":
        stamp.unlink(missing_ok=True)
        told.unlink(missing_ok=True)
        return
    if stamp.exists() or not common.shared_passes_here(c):
        return
    out = common._gh(
        "issue", "list", "--repo", c.ticket_repo, "--state", "open", "--label", "stabilization", "--label", "owner:don",
        "--limit", "100", "--json", "number", "--jq", ".[].number",
    )  # fmt: skip
    if out is None:
        c.log.say("[lead:unpark] could not list stabilization issues; next cycle")
        return
    said = told.read_text().split() if told.exists() else []
    report, failed = "", False
    for n in out.split():
        found = _stays(c, n)
        if found is None:
            ok, what = False, ""
        elif not found[1]:
            prev = found[0]
            what = f"->{prev}"
            ok = _edit(
                c, n, "--remove-label", "owner:don", "--remove-label", "stabilization", "--add-label", prev
            ) and _comment(
                c, n,
                "Unparked by the loop driver: dw's stabilization freeze has lifted (`docs/stabilization/FREEZE` left "
                f"`develop`), so this goes back to `{prev}`, its owner before the park.",
            )  # fmt: skip
        elif n in said:
            ok, what = True, ":left(already said)"
        else:
            ok, what = _comment(c, n, f"Left with Don after dw's stabilization freeze lifted: {found[1]}."), ""
            if ok:
                what = f":left({found[1]})"
                with open(told, "a", encoding="utf-8") as f:
                    f.write(f"{n}\n")
        report += f" #{n}" + (what if ok else ":gh-failed")
        failed = failed or not ok
    if failed:
        c.log.say(
            f"[lead:unpark] freeze lifted; stabilization issues:{report}; a gh call failed, so the next cycle tries again"
        )
        return
    c.log.say(f"[lead:unpark] freeze lifted; stabilization issues:{report or ' none'}")
    stamp.write_text(time.strftime("%Y-%m-%dT%H:%M:%S%z\n"))
    told.unlink(missing_ok=True)


# --- the curator's weekly look at the architecture report -----------------------


def consolidation(c):
    """lib/consolidation.py on the plugin tree: weekly, by its own state file. A failed report is
    logged and tried again later. At AGENT_USERS=all it runs as the agent, in the agent's tree."""
    py = f"{c.source_dir}/venv/bin/python"
    wrap = ["--wrap", "python3", "-m", "harness.agent_clone", "run", c.plugin_tree]
    p = subprocess.run(
        [
            "python3", str(common.REPO / "lib" / "consolidation.py"), "run", "--tree", c.plugin_tree,
            "--python", py if os.access(py, os.X_OK) else "python3", "--state", str(c.logs / "consolidation.json"),
            "--repo", c.ticket_repo, *(wrap if agent_user.mode() == "all" else []),
        ],
        env=dict(os.environ, PYTHONPATH=str(common.REPO)),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )  # fmt: skip
    for line in p.stdout.splitlines():
        c.log.say(f"[curator:consolidation] {line}")


# --- the driver's own asks -------------------------------------------------------


def run(c):
    ok = True
    for f in (park_external, unpark, consolidation):
        try:
            f(c)
        except Exception:  # one that breaks holds up neither of the others
            traceback.print_exc()
            ok = False
    return ok


def park(c, n, reason, *labels_too):
    """#n goes to Don for an environment problem the driver hit, keeping its other labels, with how
    to hand it back."""
    labels = common._labels(c, n)
    if labels is None:
        return False
    owner = next((x for x in labels if x.startswith("owner:")), "")
    off = ["--remove-label", owner] if owner not in ("", "owner:don") else []
    c.log.say(f"[loop:#{n}] parking with owner:don: {reason}")
    add = [w for x in ("owner:don", "status:needs-approval", *labels_too) for w in ("--add-label", x)]
    ok = _edit(c, n, *off, *add) and _comment(
        c,
        n,
        f"Parked by the loop driver: {reason}.\n\n**Decision for Don:** fix what the driver hit, then hand this back "
        f"with `{owner or 'the owner it had'}` and without `status:needs-approval`.\n"
        "**Kind:** environment   **Default:** it waits here   **If otherwise:** close it   **Reversible:** yes",
    )
    if not ok:
        c.log.say(f"[loop:#{n}] could not park (gh failed)")
    return ok


def labels(c):
    """gh refuses a label the repo doesn't have, which would fail every claim and every filing."""
    for name in (*(f"target:{s}" for s in c.loop_servers), *LABELS):
        common._gh("label", "create", name, "--repo", c.ticket_repo, "--force", "--color", "5319e7")
    return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    what, rest = (argv[0], argv[1:]) if argv else ("", [])
    if (what, len(rest)) not in (("run", 0), ("labels", 0), ("park", 2)) or (rest and not rest[0].isdigit()):
        err(USAGE)
        return 1
    session.stop_on_sigterm()
    try:
        c = common.Ctx()
    except common.StartError as e:
        err(str(e))
        return 1
    os.environ.setdefault("LOGS", str(c.logs))
    c.logs.mkdir(parents=True, exist_ok=True)
    open(c.last, "w").close()
    ok = park(c, int(rest[0]), rest[1]) if what == "park" else {"run": run, "labels": labels}[what](c)
    if not ok:
        c.log.say(f"[item] {what}{f' #{rest[0]}' if rest else ''} failed (driver error)", err=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
