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


def make(source_dir, slot, branch="develop", timeout=None, say=print):
    """Fetches origin/<branch>, (re)creates the detached worktree for <slot> on it and links
    the shared environment in. A tree already on the slot is dropped first (its session is
    gone); a leftover branch is left alone. Raises RuntimeError when the tree cannot be made."""
    source_dir = str(source_dir)
    tree = tree_path(source_dir, slot)
    f = git("-C", source_dir, "fetch", "-q", "origin", branch, timeout=timeout)
    if f.returncode != 0:
        say(f"[code_tree] fetch origin {branch} failed ({f.stderr.strip()}); using the last fetched one")
    remove(source_dir, tree)
    ref = f"refs/remotes/origin/{branch}"
    r = git("-C", source_dir, "rev-parse", "--verify", f"{ref}^{{commit}}")
    base = r.stdout.strip()
    if r.returncode != 0 or not base:
        raise RuntimeError(f"code_tree.make: no origin/{branch} in {source_dir}: {r.stderr.strip()}")
    w = git("-C", source_dir, "worktree", "add", "-q", "--detach", tree, base)
    if w.returncode != 0:
        raise RuntimeError(f"code_tree.make: worktree add {tree} {base[:9]}: {w.stderr.strip()}")
    for rel in LINKED:
        src = os.path.join(source_dir, rel)
        dest = os.path.join(tree, rel)
        if os.path.exists(src) and not os.path.lexists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.symlink(src, dest)
    return CodeTree(tree, branch, base)


def remove(source_dir, tree):
    """Drops the worktree (a CodeTree or its path), changes and links with it. Never raises."""
    path = tree.path if isinstance(tree, CodeTree) else str(tree)
    try:
        git("-C", str(source_dir), "worktree", "remove", "--force", path)
        if os.path.lexists(path):
            shutil.rmtree(path, ignore_errors=True)
        git("-C", str(source_dir), "worktree", "prune")
    except Exception:  # noqa: BLE001 - cleanup must not take the driver down
        pass
