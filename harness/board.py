"""The board as the loop driver sees it (R17): lib/classify.jq's rows per
server, read through lib/board.sh, and the work items they make.

lib/classify.jq stays the state machine. Each server's classify pass says
which queue an issue is in *for that server* (another server's claim holds
a GPU queue at `wait` there; a server-free one every server offers); items()
only folds the per-server answers into one
list of work items for harness/scheduler.py: who runs an item is the
board's call, when and where is the scheduler's.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
from typing import NamedTuple

from . import REPO
from .scheduler import PRIORITY, Item

BOARD_SH = REPO / "lib" / "board.sh"

# Queues the board hands out, per issue. curator, tester:closures and
# tester:task are not board queues: the driver offers them itself.
BOARD_QUEUES = frozenset(PRIORITY) - {"curator", "tester:closures", "tester:task"}

# The queues whose sessions run on the Mac and need no server (spec section 0
# of docs/superpowers/specs/2026-12-04-r17-1b-parallel-code-design.md;
# lib/classify.jq's server_free is the same set): every driven server offers
# them, whatever the claim or backend. Each gets its verify server as
# `server` (its claim's holder, else the server its backend names, else the
# first driven server) and every driven server that offers it as
# `candidates`, the verify server first: the scheduler places it in the code
# or free pool (design and decompose: a lead tree) of whichever is free, and
# the driver points its repro and claim at `server` (Loop.launch).
SERVER_FREE = frozenset(
    {
        "implementer:fix",
        "lead:build",
        "lead:closeout",
        "tester:spec",
        "lead:design",
        "lead:decompose",
        "reviewer:docs",
        "reviewer:arch",
        "reviewer:ui",
    }
)

# Work that runs once, not once per server, on the first server the driver
# drives (lem's, while it drives lem), as run-loop.sh's shared_passes_here
# has it. A stranded issue nobody claims is that server's to unstrand too
# (stranded_here).
SHARED = frozenset({"tester:handoff", "delegate:rule"})

# R19's delegate rules for Don on any issue, claimed or not: a target:* claim
# names the loop working the issue, and the delegate is neither loop's. Its
# item always goes to the first server (the shared passes' loop).
UNCLAIMED = frozenset({"delegate:rule"})

# The GPU queues whose claim follows the driven servers (lib/classify.jq's
# claim post-filter): when its holder isn't driven, a driven server that
# serves a backend:shared issue offers it, and the driver moves the claim
# there as it starts the session (Loop.move_claim). Unclaimed is lem's.
CLAIM_FOLLOWS = frozenset({"tester:verify", "tester:answer", "tester:handoff"})
UNCLAIMED_HOLDER = "lem"


def moved_from(item: Item, row: Row | None) -> str | None:
    """The server whose claim an item placed on item.server moves away from,
    or None when it runs where it is claimed (or isn't a CLAIM_FOLLOWS item)."""
    if item.queue not in CLAIM_FOLLOWS or item.issue is None or row is None or not item.server:
        return None
    holder = row.holder or UNCLAIMED_HOLDER
    return holder if holder != item.server else None


# A stranded issue is unstranded by the implementer pass's triage
# (run-item.sh implementer <n>), which holds what a fix holds.
STRANDED = "stranded"


class Row(NamedTuple):
    number: int
    queue: str
    parent: int | None
    reason: str
    holder: str | None = None  # the server whose target:* claim holds it (board.sh)
    backend: str | None = None  # its backend:* label, else its parent's (board.sh)


# A board read is a few gh calls: past this it is hung (a dead network, a gh
# waiting on something), and its whole process group is killed.
BOARD_TIMEOUT = 120


def _run(args, env=None, timeout=BOARD_TIMEOUT):
    try:
        p = subprocess.Popen(
            ["bash", str(BOARD_SH), *args],
            cwd=str(REPO),
            env=env if env is not None else os.environ.copy(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,
        )
    except OSError:
        return None
    try:
        out, errs = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(p.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.communicate(timeout=5)
        return None
    return subprocess.CompletedProcess(p.args, p.returncode, out, errs)


def parse(text: str) -> list[Row]:
    rows = []
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) < 4 or not f[0].isdigit():
            continue
        parent = int(f[2]) if f[2].isdigit() else None
        holder = f[4] if len(f) > 4 and f[4] not in ("", "-") else None
        backend = f[5] if len(f) > 5 and f[5] not in ("", "-") else None
        rows.append(Row(int(f[0]), f[1], parent, f[3], holder, backend))
    return rows


def snapshot(target: str, env=None) -> list[Row] | None:
    """classify_issues for <target>, or None when the board can't be read."""
    p = _run([target], env)
    if p is None or p.returncode != 0:
        return None
    return parse(p.stdout)


def query(what: str, target: str, env=None, *extra) -> str | None:
    """`board.sh <what> <target> [extra]`'s output, or None when it failed."""
    p = _run([what, target, *extra], env)
    if p is None or p.returncode != 0:
        return None
    return p.stdout


def status_rows(text: str) -> list[list]:
    """status_board's lines as [number, status, owner, title]."""
    out = []
    for line in text.splitlines():
        f = line.split(None, 3)
        if len(f) < 3 or not f[0].startswith("#") or not f[0][1:].isdigit():
            continue
        out.append([int(f[0][1:]), f[1], f[2], f[3] if len(f) > 3 else ""])
    return out


def numbers(text: str | None) -> list[int]:
    return [int(x) for x in (text or "").split() if x.isdigit()]


def _item_queue(queue: str) -> str | None:
    if queue == STRANDED:
        return "implementer:fix"
    return queue if queue in BOARD_QUEUES else None


def backend_server(backend: str | None, servers=()) -> str | None:
    """The server an issue's backend names (lib/classify.jq's serves): lem
    for cuda, the first server in `servers` that is not lem for mps, else
    None (shared, or none)."""
    if backend == "cuda":
        return "lem"
    if backend == "mps":
        return next((s for s in servers if s != "lem"), None)
    return None


def items(rows_by_target: dict[str, list[Row]], servers=None) -> list[Item]:
    """One work item per (queue, issue) across the servers' rows, in the
    order the rows came. rows_by_target is in the driver's server order;
    servers is every server the profile knows, in its order (default: the
    rows' servers), for the server a backend names.

    - A SERVER_FREE item gets its verify server as `server` and every server
      that offers it as candidates (see SERVER_FREE).
    - Any other issue only one server offers is that server's (a claim).
    - A CLAIM_FOLLOWS item its holder doesn't offer (the holder isn't driven:
      the claim moves) is the first offering server's.
    - A claimed stranded issue is its holder's; an unclaimed one, and an
      unclaimed SHARED item, the first server's that offers it.
    - Any other item several servers offer gets those servers as candidates.
    """
    known = tuple(servers) if servers is not None else tuple(rows_by_target)
    offers: dict[tuple, list] = {}
    order = []
    for target, rows in rows_by_target.items():
        for r in rows or ():
            q = _item_queue(r.queue)
            if q is None:
                continue
            key = (q, r.number)
            if key not in offers:
                offers[key] = []
                order.append((key, r))
            offers[key].append(target)
    out = []
    for (q, n), row in order:
        targets = offers[(q, n)]
        holder = row.holder
        if q in UNCLAIMED:
            # a claim says which loop works the issue, not who rules for Don
            out.append(Item(q, n, targets[0], parent=row.parent))
        elif q in SERVER_FREE and row.queue != STRANDED:
            home = holder or backend_server(row.backend, known) or targets[0]
            cands = tuple([home] if home in targets else []) + tuple(t for t in targets if t != home)
            out.append(Item(q, n, home, cands, parent=row.parent))
        elif holder is not None and holder in targets:
            out.append(Item(q, n, holder, parent=row.parent))
        elif q in CLAIM_FOLLOWS and (holder or UNCLAIMED_HOLDER) not in targets:
            # its holder isn't driven: the claim moves to the first driven server
            # that offers it, which deploys for it (a deploy waits on item.server)
            out.append(Item(q, n, targets[0], parent=row.parent))
        elif row.queue == STRANDED and holder is not None:
            continue  # the holding loop's to unstrand, and it isn't driven here
        elif len(targets) == 1 or row.queue == STRANDED or q in SHARED:
            out.append(Item(q, n, targets[0], parent=row.parent))
        else:
            out.append(Item(q, n, None, tuple(targets), parent=row.parent))
    return out
