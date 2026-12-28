"""The feature lead's read-only sessions (R11; R17 plan 2, from run-loop.sh's features_pass and
lib/features-pass.sh). Its builds and close-outs, which change code, are harness/passes/code.py's.

    python3 -m harness.passes.lead lead:design|lead:decompose <issue>

design: a feature or idea with owner:lead and no approved plan. decompose: an approved plan not yet
split into stages. The lead reads source from the item's own detached worktree at origin/develop
(HARNEST_LEAD_TREE, which the driver resets before the item starts), never from the clone the
builds switch branches in.

It takes no driver lock: a session here changes no code, deploys nothing and runs nothing on a GPU.
Each takes logs/.lead-session.<n> first, so two loops, or a loop and a hand run (run-features.sh),
never run the lead on one issue at once.
"""

import os
import shutil
import sys
import time
from contextlib import contextmanager

from .. import session, tickets
from ..log import ts
from . import common, flags

QUEUES = {"lead:design": "features", "lead:decompose": "features"}
WHAT = {
    "design": "This is a DESIGN session for issue #{n} only: your role instructions for it are in your system prompt.",
    "decompose": (
        "This is a DECOMPOSE session for feature issue #{n} only: Don approved its plan; your role instructions for it "
        "are in your system prompt."
    ),
}


def _alive(holder):
    try:
        os.kill(int(holder.split()[0]), 0)
    except (ValueError, OSError):  # as `kill -0`: a pid this user can't signal is no driver of ours
        return False
    return True


@contextmanager
def claimed_session(c, n):
    """Holds logs/.lead-session.<n>, "<pid> <target>" (logs/ is shared, not per target); False
    while another run's driver does. One whose driver is gone is taken over, and so is one with no
    owner a minute after it was made."""
    d = c.logs / f".lead-session.{n}"
    try:
        d.mkdir()
    except FileExistsError:
        try:
            holder = (d / "owner").read_text().strip()
        except OSError:
            holder = ""
        try:
            fresh = time.time() - d.stat().st_mtime < 60
        except OSError:
            fresh = False
        if _alive(holder) if holder else fresh:
            who = holder.partition(" ")[2]
            c.log.say(f"{ts()} [lead:#{n}] skipping: the {who} loop's lead session is on it")
            yield False
            return
        shutil.rmtree(d, ignore_errors=True)
        try:
            d.mkdir()
        except OSError:
            yield False
            return
    try:
        (d / "owner").write_text(f"{os.getpid()} {c.target}\n")
        yield True
    finally:
        shutil.rmtree(d, ignore_errors=True)


def ours(c, n):
    """Whether this loop designs #n: the loop with the shared passes any, another its claimed ones."""
    return common.shared_passes_here(c) or common.claimed_here(c, n)


def run_item(queue, n, c):
    kind = queue.split(":")[1]
    label = f"lead:#{n}" if kind == "design" else f"lead:#{n} {kind}"
    if (c.env.get("LEAD_DESIGN_IN_LOOP") or "1") != "1":
        return
    if c.frozen != "0":
        c.log.say(
            "[features] skipping: dw stabilization freeze (docs/stabilization/FREEZE on develop), no design or decompose"
        )
        return
    if not ours(c, n):
        c.log.say("[features] skipping: nothing claimed here, lem's loop runs the rest")
        return
    if common.frozen_now(c):  # the driver's flag is as old as its last look at develop
        c.log.say(
            f"{ts()} [lead] dw stabilization freeze (docs/stabilization/FREEZE on develop): no design or decompose"
        )
        return
    rows = common._in_queue(common._rows(c, queue), n, queue)
    if not rows:
        return
    tree = c.env.get("HARNEST_LEAD_TREE") or ""
    if not os.path.exists(f"{tree}/.git"):
        raise RuntimeError(f"HARNEST_LEAD_TREE, the driver's lead tree, is not a worktree: '{tree}'")
    with claimed_session(c, n) as mine:
        if not mine:
            return
        if not common.still_ready(c, n, queue):
            c.log.say(f"{ts()} [{label}] no longer ready, skipping")
            return
        if not ours(c, n):  # lem's loop may have come up since
            c.log.say(f"{ts()} [{label}] skipping: unclaimed, lem's loop runs it")
            return
        plan = tickets.plan_text(c.ticket_repo, n, c.owner)
        head = common.tree_git(tree, "rev-parse", "--short", "HEAD")
        prompt = (
            f"{common._ticket_head(c)}. {WHAT[kind].format(n=n)} The driver selected it because: {rows[0].reason}. "
            "Your working directory is a detached worktree of the diffusers-workflow source at origin/develop "
            f"({head}); read it, never edit it. Then stop.\n\n{common._as_of(c, n)}\n"
        )
        if plan:
            prompt += f"\n## The current plan, in full (comment headed <!-- harnest:plan -->)\n\n{plan}"
        r = c.role("lead")
        common.run_agent(
            c, "lead", f"#{n}", c.decompose_budget if kind == "decompose" else r.budget, r.provider, r.model, r.effort,
            kind, prompt, cwd=tree, label=label, plain=True,
            env={"DW_URL": c.url, "HARNEST_SESSION_KIND": kind},  # the guard: only these two add ui-review
            flags=[*c.mcp_flags(), *session.ISOLATION_FLAGS, *flags.lead_design(c.mcp_name)],
        )  # fmt: skip


def main(argv=None):
    return common.item_main(QUEUES, "lead", run_item, argv, roles=("lead",))


if __name__ == "__main__":
    sys.exit(main())
