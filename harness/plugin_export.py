"""The consumer roles' plugin tree when agent users are on (R18, spec decision 7).

A tester or regression session loads the dw plugin with --plugin-dir. As
`don` it reads a detached worktree of the dw clone; as an agent user it must
not see the clone at all (the asymmetry: the tester never reads source). So
the tree it loads is `git archive <ref> plugins/dw`, unpacked under
AGENT_ROOT/plugins/<server>: the plugin and nothing else, no .git.

`dest` is a symlink to a hidden sibling `.<name>.<commit>.<rand>`, replaced by
one rename, so a session that starts during a refresh reads the old tree or
the new one, never half of each. The tree a running session already opened
stays until the next-but-one refresh (the previous one is kept).

The commit is stamped into `<dest>/.export-commit`, since there is no .git to
ask: harness/passes/tester.py's plugin_loaded reads it for the tester's prompt (harnest#416).
"""

import os
import shutil
import subprocess
import tarfile
import tempfile
import uuid
from pathlib import Path

from .gitops import git

STAMP = ".export-commit"


class ExportError(Exception):
    pass


def ready(tree):
    """True when <tree> holds a plugin tree: a worktree (.git) or an export (its stamp)."""
    tree = str(tree)
    return os.path.exists(os.path.join(tree, ".git")) or os.path.isfile(os.path.join(tree, STAMP))


def export(clone, subdir, dest, ref="origin/develop", timeout=None):
    """Unpack `git archive <ref> <subdir>` of <clone> beside <dest> and point
    <dest> at it. Returns the short commit. Raises ExportError when git fails
    or <dest> is a real directory (it is never removed: someone's tree)."""
    clone, dest = Path(clone), Path(dest)
    if dest.exists() and not dest.is_symlink():
        raise ExportError(f"{dest} is a directory, not an export's link; move it aside")
    rp = git("-C", str(clone), "rev-parse", "--short", f"{ref}^{{commit}}", timeout=timeout)
    at = rp.stdout.strip()
    if rp.returncode != 0 or not at:
        raise ExportError(f"git rev-parse {ref} in {clone}: {rp.stderr.strip()}")
    parent = dest.parent
    parent.mkdir(parents=True, exist_ok=True)
    tree = parent / f".{dest.name}.{at}.{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryFile() as tar:
        p = subprocess.run(
            ["git", "-C", str(clone), "archive", "--format=tar", at, "--", subdir],
            stdout=tar,
            stderr=subprocess.PIPE,
            text=False,
            timeout=timeout,
        )
        if p.returncode != 0:
            raise ExportError(f"git archive {at} {subdir}: {p.stderr.decode(errors='replace').strip()}")
        tar.seek(0)
        tree.mkdir(mode=0o755)
        try:
            with tarfile.open(fileobj=tar) as tf:
                tf.extractall(tree, filter="data")
            (tree / STAMP).write_text(at + "\n")
            if not (tree / subdir).is_dir():
                raise ExportError(f"{subdir} is not in {ref} of {clone}")
        except BaseException:
            shutil.rmtree(tree, ignore_errors=True)
            raise
    previous = os.readlink(dest) if dest.is_symlink() else None
    link = parent / f".{dest.name}.link.{uuid.uuid4().hex[:8]}"
    os.symlink(tree.name, link)
    os.replace(link, dest)
    keep = {tree.name, previous}
    for old in parent.glob(f".{dest.name}.*"):
        if old.name not in keep and not old.is_symlink() and old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
    return at


def refresh(clone, subdir, dest, branch="develop", timeout=None):
    """Fetch origin/<branch> into <clone> and export it to <dest>, as
    gitops.refresh_plugin_tree does for a worktree. Returns the short commit,
    or None (leaving the current tree alone) when either step fails."""
    fetch = lambda: git("-C", str(clone), "fetch", "-q", "origin", branch, timeout=timeout).returncode == 0  # noqa: E731
    # tried twice: the loop and a regression run it started share a mirror, and git fails a fetch
    # that meets another's ref lock
    if not fetch() and not fetch():
        return None
    try:
        return export(clone, subdir, dest, f"origin/{branch}", timeout=timeout)
    except (ExportError, OSError, subprocess.SubprocessError):
        return None
