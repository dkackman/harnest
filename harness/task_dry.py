"""The standing task's dry-round rule.

note() (and run-loop.sh's note_task_round) counts the standing-task sessions in a row
that filed no issue and added no suite case, in logs/task-dry. From
TESTER_TASK_DRY_ROUNDS of them the task waits twice its gap, doubling per
further dry round up to TESTER_TASK_DRY_MAX times; 0 rounds turns the rule
off. factor() here must agree with task_dry_factor in run-loop.sh.
"""

import os

NAME = "task-dry"
# When the standing task last started (epoch seconds), so a driver restart
# resumes its clock instead of waiting a whole gap again (R17 phase 1b).
LAST = "task-last"


def last_run(logs, default):
    """When the standing task last started, or `default` when unknown (no
    file, junk, or a time in the future)."""
    try:
        with open(os.path.join(logs, LAST), encoding="utf-8") as fh:
            t = float(fh.read().strip())
    except (OSError, ValueError):
        return default
    import time

    return t if t <= time.time() else default


def mark_run(logs, t):
    tmp = os.path.join(logs, LAST + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(f"{t:.0f}\n")
    os.replace(tmp, os.path.join(logs, LAST))


def count(logs):
    try:
        with open(os.path.join(logs, NAME), encoding="utf-8") as fh:
            text = fh.read().strip()
    except OSError:
        return 0
    return int(text) if text.isdigit() else 0


def note(logs, rounds, most, found, say):
    """After a standing-task session that ran to its end: one that <found> something (an issue
    filed, a suite file changed) clears the count; any other is a dry round."""
    if rounds <= 0:
        return
    dry = count(logs)
    if found:
        if dry >= rounds:
            say(f"[tester:task] found something after {dry} dry round(s): the standing task is back on its cadence")
        dry = 0
    else:
        dry += 1
    with open(os.path.join(logs, NAME), "w", encoding="utf-8") as fh:
        fh.write(f"{dry}\n")
    if not found:
        say(
            f"[tester:task] dry round {dry} (no issue filed, no suite case added); the standing task now runs at "
            f"1/{factor(logs, rounds, most)} of its cadence"
        )


def factor(logs, rounds, most):
    """How many times its gap the standing task waits now."""
    if rounds <= 0:
        return 1
    over = count(logs) - rounds + 1
    f = 1
    while over > 0 and f < most:
        f *= 2
        over -= 1
    return max(1, min(f, most))
