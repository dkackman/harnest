"""A code session's own worktree of the dw source checkout (R17 1b, "Code slots and worktrees").

make() puts a detached worktree of `origin/<branch>` at <source_dir>-code-<slot>, so two code
sessions never share a working tree. The checkout's gitignored `venv` and `ui/node_modules` are
linked in, not copied; run pytest there with PYTHONPATH=<tree> so `dw` resolves to the tree.
Tree.base is the origin/<branch> sha the tree started from (HARNEST_BASE_COMMIT).
"""

import os
import re
import shutil
from typing import NamedTuple

from .gitops import git

# Gitignored in the dw checkout, shared by every code tree (paths relative to the tree).
LINKED = ("venv", os.path.join("ui", "node_modules"))


class CodeTree(NamedTuple):
    path: str
    branch: str
    base: str  # the origin/<branch> sha the tree was made at


def tree_path(source_dir, slot):
    return f"{str(source_dir).rstrip(os.sep)}-code-{slot}"


def is_slot_tree(source_dir, path):
    """True for <source_dir>-code-s<digits> exactly: what the driver makes, and the only name its
    startup sweep may remove (never an unrelated directory that starts the same)."""
    return re.fullmatch(re.escape(tree_path(source_dir, "")) + r"s[0-9]+", str(path)) is not None


def make(source_dir, slot, branch="develop", timeout=None, say=print, mirror=None, run_git=git, run=None):
    """Fetches origin/<branch>, (re)creates the detached worktree for <slot> on it and links
    the shared environment in. A tree already on the slot is dropped first (its session is
    gone); a leftover branch is left alone. Raises RuntimeError when the tree cannot be made.

    With <mirror> (Don's bare mirror of the clone's origin) the base commit is the mirror's
    origin/<branch>, never the clone's own ref, which the agent can move; the clone must then
    hold that commit. <run_git> runs every git command in <source_dir> and <run> the links
    (R18 stage 2: both go through the agent user at AGENT_USERS=all)."""
    source_dir = str(source_dir)
    tree = tree_path(source_dir, slot)
    ref = f"refs/remotes/origin/{branch}"
    base = None
    if mirror is not None:
        mf = git("-C", str(mirror), "fetch", "-q", "origin", branch, timeout=timeout)
        if mf.returncode != 0:
            say(f"[code_tree] mirror fetch origin {branch} failed ({mf.stderr.strip()}); using the last fetched one")
        mr = git("-C", str(mirror), "rev-parse", "--verify", f"{ref}^{{commit}}")
        base = mr.stdout.strip()
        if mr.returncode != 0 or not base:
            raise RuntimeError(f"code_tree.make: no origin/{branch} in {mirror}: {mr.stderr.strip()}")
    f = run_git("-C", source_dir, "fetch", "-q", "origin", branch, timeout=timeout)
    if f.returncode != 0:
        say(f"[code_tree] fetch origin {branch} failed ({f.stderr.strip()}); using the last fetched one")
    if base is not None:
        have = lambda: run_git("-C", source_dir, "cat-file", "-e", f"{base}^{{commit}}").returncode == 0  # noqa: E731
        if not have():
            run_git("-C", source_dir, "fetch", "-q", "origin", branch, timeout=timeout)
            if not have():
                raise RuntimeError(f"code_tree.make: {source_dir} lacks {base[:9]}")
    remove(source_dir, tree, run_git=run_git, run=run)
    if base is None:
        r = run_git("-C", source_dir, "rev-parse", "--verify", f"{ref}^{{commit}}")
        base = r.stdout.strip()
        if r.returncode != 0 or not base:
            raise RuntimeError(f"code_tree.make: no origin/{branch} in {source_dir}: {r.stderr.strip()}")
    w = run_git("-C", source_dir, "worktree", "add", "-q", "--detach", tree, base)
    if w.returncode != 0:
        raise RuntimeError(f"code_tree.make: worktree add {tree} {base[:9]}: {w.stderr.strip()}")
    for rel in LINKED:
        src = os.path.join(source_dir, rel)
        dest = os.path.join(tree, rel)
        if os.path.exists(src) and not os.path.lexists(dest):
            if run is None:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                os.symlink(src, dest)
            else:
                run(["mkdir", "-p", os.path.dirname(dest)])
                run(["ln", "-s", src, dest])
    return CodeTree(tree, branch, base)


def remove(source_dir, tree, run_git=git, run=None):
    """Drops the worktree (a CodeTree or its path), changes and links with it. Never raises."""
    path = tree.path if isinstance(tree, CodeTree) else str(tree)
    try:
        run_git("-C", str(source_dir), "worktree", "remove", "--force", path)
        if os.path.lexists(path):
            if run is None:
                shutil.rmtree(path, ignore_errors=True)
            else:
                run(["rm", "-rf", path])
        run_git("-C", str(source_dir), "worktree", "prune")
    except Exception:  # noqa: BLE001 - cleanup must not take the driver down
        pass
