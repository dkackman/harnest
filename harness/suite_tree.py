"""A session's own harnest worktree for suite edits (R17 "Suite edits").

Every session that may edit a suite file (tester of any kind, curator) runs
in a detached checkout of `main` made by make(), outside the harnest checkout
(<dirname(harnest)>/.harnest-worktrees/<basename(harnest)>/<session>), so no
path in one session's tree is under HARNEST_ROOT or another session's tree.
make() records the `main` tip it checked out (Tree.base); the driver hands it
to the session as HARNEST_SESSION_BASE (the guard's add-only baseline) and to
land().

After the session the driver lands it under the one `suite` lock. A session
never commits: a tree whose HEAD is not its base is stranded whole. Otherwise
the landing commit is built only from the working-tree changes to <paths>
(suite.commit_changes: trailer and removed-lines audit), checked to touch only
<paths>, rebased onto the current `main` and fast-forwarded there. Anything
else the session left in its tree is stranded. Nothing is ever dropped:
stranded work goes on a `suite-stranded/<session>` branch, a rebase conflict
on `suite-conflict/<session>` (never overwritten: -2, -3... when taken), and
each says an `[audit] WARNING`.
"""

import collections
import contextlib
import difflib
import fnmatch
import os
import re
import shutil
import stat
import tempfile
import threading
import time
import unicodedata
from typing import NamedTuple

from . import gitops, suite
from .gitops import git

# The full ref, so a tag or other ref named `main` is never taken for it.
BASE = "refs/heads/main"
BASE_NAME = "main"
# What a tester or curator session may leave in its tree for the commit: the
# loop's commit paths on lem (providers.sh suite_commit_paths, suite.commit_paths),
# the tester's contract cases (R6) among them.
DEFAULT_PATHS = ("regression-suite-*.md", "contract/cases", "regression-perf", "regression-results")
# A case header in a suite file: `### C-F1604 — ...`, `### SE-F036 — ...`, `### S-P001 — ...`.
CASE_HEADER = re.compile(r"^### ([A-Z]+-[A-Z])(\d+)\b", re.M)
SUITE_GLOB = "regression-suite-*.md"
# What a landing that only adds lines rebases with: both sides' lines kept where two sessions
# appended at the same place (the end of a suite file, after the same last case).
UNION_ATTRIBUTES = (
    "regression-suite-*.md merge=union\nregression-results/** merge=union\nregression-perf/** merge=union\n"
)
# A rebase that lost the race to another writer of main is tried again.
FF_TRIES = 3
# Said wherever a session's tree is kept for Don: the session user could write its `.git`, and
# only the driver's git is pinned (gitops.pinned), so a plain git there would run its config.
KEPT = "read its files, or git with --git-dir; never a plain git there, the session could write its .git"
# Who commits a stranded snapshot (a branch for Don, never main).
STRAND_ENV = {
    "GIT_AUTHOR_NAME": "harnest driver",
    "GIT_AUTHOR_EMAIL": "harnest@localhost",
    "GIT_COMMITTER_NAME": "harnest driver",
    "GIT_COMMITTER_EMAIL": "harnest@localhost",
}


class Tree(NamedTuple):
    path: str
    base: str  # the main sha make() checked out: HARNEST_SESSION_BASE


class SuiteLock:
    """The `suite` token: one landing at a time in this process, and none at
    the same time as another driver's suite commit (logs/.suite-commit.lock,
    the protocol providers.sh and harness/suite.py use)."""

    def __init__(self, logs):
        self.path = os.path.join(logs, ".suite-commit.lock")
        self._mx = threading.Lock()

    def __enter__(self):
        self._mx.acquire()
        tries = 0
        while True:
            try:
                os.mkdir(self.path)
                return self
            except FileExistsError:
                tries += 1
                try:
                    old = time.time() - os.stat(self.path).st_mtime > 120
                except OSError:
                    old = False
                if tries >= 120 or old:
                    with contextlib.suppress(OSError):
                        os.rmdir(self.path)
                    tries = 0
                time.sleep(1)

    def __exit__(self, *exc):
        with contextlib.suppress(OSError):
            os.rmdir(self.path)
        self._mx.release()


def default_base_dir(harnest):
    harnest = os.path.realpath(str(harnest))
    return os.path.join(os.path.dirname(harnest), ".harnest-worktrees", os.path.basename(harnest))


def _gitdir(harnest, tree):
    """(gitdir, common dir) of the worktree at <tree>, found from harnest's own metadata (the
    `worktrees/*/gitdir` file naming <tree>/.git), never from the tree; None when harnest has no
    worktree there. R18: the tree's user can write the tree, not harnest's .git."""
    common = git("-C", str(harnest), "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    want = os.path.join(os.path.realpath(str(tree)), ".git")
    wt = os.path.join(common, "worktrees")
    try:
        names = sorted(os.listdir(wt)) if common else []
    except OSError:
        return None
    for name in names:
        try:
            with open(os.path.join(wt, name, "gitdir")) as f:
                got = f.read().strip()
        except OSError:
            continue
        if os.path.normpath(got) == want:
            return os.path.join(wt, name), common
    return None


# Code points HFS+ ignores in a name, which git's own is_hfs_dotgit strips too.
_IGNORABLE = dict.fromkeys([*range(0x200C, 0x2010), *range(0x202A, 0x202F), *range(0x206A, 0x2070), 0xFEFF], None)


def _is_dotgit(name):
    return unicodedata.normalize("NFC", name.translate(_IGNORABLE)).casefold() == ".git"


def _nested_git(tree):
    """The first `.git` below <tree>'s top (a nested repo or a pointer: git would stage it as a
    gitlink and may run git in it, with that repo's config), relative to <tree>; "" when none.
    The name is matched as the disk and git match it (any case, HFS+ ignorables). A directory
    that cannot be read counts as one (nothing is known about it). Symlinks are not followed."""
    tree = str(tree)
    unreadable = []
    for d, dirs, files in os.walk(tree, onerror=unreadable.append):
        if unreadable:
            break
        top = d == tree
        hit = [n for n in (*dirs, *files) if _is_dotgit(n) and not (top and n == ".git")]
        if hit:
            return os.path.relpath(os.path.join(d, hit[0]), tree)
        if top:
            dirs[:] = [x for x in dirs if x != ".git"]
    if unreadable:
        e = unreadable[0]
        return f"{os.path.relpath(e.filename or tree, tree)} (unreadable: {e.strerror})"
    return ""


def _sid(tree):
    return os.path.basename(os.path.normpath(tree))


def make(harnest, session_id, base_dir=None, say=print):
    """`git worktree add --detach <base_dir>/<session_id> main`; returns Tree(path, base).
    <base_dir> defaults to default_base_dir(harnest), outside the checkout. A tree left there
    by a session that died is stranded (its commits and changes kept on suite-stranded/<id>),
    then replaced."""
    harnest = str(harnest)
    tree = os.path.join(os.path.realpath(base_dir or default_base_dir(harnest)), session_id)
    if os.path.exists(tree):
        kept = False
        pin = _gitdir(harnest, tree)
        nested = _nested_git(tree) if pin else ""
        if pin is None:
            pass  # not a worktree of harnest: no git runs there, it is removed
        elif nested:
            say(f"[audit] WARNING: the stale tree {tree} holds a nested repo at {nested}: no git runs there ({KEPT})")
            kept = _move_aside(harnest, tree, say)
        else:
            with gitops.pinned(tree, *pin):
                if git("-C", tree, "rev-parse", "--git-dir").returncode != 0:
                    pass
                elif orig := _mid_rebase(pin[0]):
                    try:
                        _strand(tree, "suite-stranded", "its landing was cut short in a rebase", say, sha=orig)
                    except StrandError:
                        kept = _move_aside(harnest, tree, say)
                elif _holds_nothing(harnest, tree):
                    say(
                        f"[audit] stale tree {tree} from session {session_id} was clean and on {BASE_NAME}: replaced, nothing to keep"
                    )
                else:
                    try:
                        _strand(tree, "suite-stranded", "a stale tree from a session that did not land", say)
                    except StrandError:
                        kept = _move_aside(harnest, tree, say)
        if not kept:
            remove(harnest, tree)
    git("-C", harnest, "worktree", "prune")
    os.makedirs(os.path.dirname(tree), exist_ok=True)
    base = git("-C", harnest, "rev-parse", "--verify", f"{BASE}^{{commit}}").stdout.strip()
    r = git("-C", harnest, "worktree", "add", "-q", "--detach", tree, base or BASE)
    if r.returncode != 0 or not base:
        raise RuntimeError(f"suite_tree.make: worktree add {tree} {BASE}: {r.stderr.strip()}")
    return Tree(tree, base)


def _move_aside(harnest, tree, say):
    """A stale tree that could not be stranded goes to <tree>.kept-<time> (still a registered
    worktree when `git worktree move` works), so the slot's next tree can be made and
    nothing is dropped. Raises when it cannot be moved either."""
    dest = f"{tree}.kept-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    if git("-C", harnest, "worktree", "move", tree, dest).returncode != 0:
        try:
            os.rename(tree, dest)
        except OSError as e:
            raise RuntimeError(f"suite_tree.make: could not strand or move aside the stale tree {tree}: {e}") from e
    say(f"[audit] WARNING: the stale tree {tree} could not be stranded; moved to {dest} for Don ({KEPT})")
    return True


def remove(harnest, tree):
    """Drops the worktree, its changes with it (land it first)."""
    harnest, tree = str(harnest), str(tree)
    git("-C", harnest, "worktree", "remove", "--force", tree)
    if os.path.exists(tree):
        shutil.rmtree(tree, ignore_errors=True)
    git("-C", harnest, "worktree", "prune")


def _main_checkout(harnest):
    """The worktree that has `main` checked out, or "" when none does."""
    out = git("-C", harnest, "worktree", "list", "--porcelain").stdout
    path = ""
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree ") :]
        elif line == f"branch {BASE}":
            return path
    return ""


def _fast_forward(harnest, new, old):
    """Moves main from <old> to <new>. A checkout of main has its working tree moved with it
    (merge --ff-only refuses over conflicting local changes); with none, the ref moves alone."""
    where = _main_checkout(harnest)
    if where:
        return git("-C", where, "merge", "-q", "--ff-only", new).returncode == 0
    return git("-C", harnest, "update-ref", BASE, new, old).returncode == 0


def _dirty(tree):
    return bool(git("-C", tree, "status", "--porcelain").stdout.strip())


class StrandError(RuntimeError):
    """Stranding failed (a git call did not succeed): nothing is kept on a branch, so the
    caller must keep the tree as it is (land() returns "error", make() moves it aside)."""


def _snapshot(tree):
    """A commit of the tree's whole working state (tracked, staged and untracked, not ignored)
    on top of its HEAD, built in a temporary index; HEAD itself when nothing is dirty.
    Raises StrandError when any git step fails."""
    p = git("-C", tree, "rev-parse", "--verify", "HEAD")
    head = p.stdout.strip()
    if p.returncode != 0 or not head:
        raise StrandError(f"rev-parse HEAD in {tree}: {p.stderr.strip()}")
    st = git("-C", tree, "status", "--porcelain")
    if st.returncode != 0:
        raise StrandError(f"status in {tree}: {st.stderr.strip()}")
    if not st.stdout.strip():
        return head
    fd, index = tempfile.mkstemp(prefix="suite-tree-index-")
    os.close(fd)
    try:
        env = {**STRAND_ENV, "GIT_INDEX_FILE": index}

        def run(*a):
            r = git("-C", tree, *a, env=env)
            if r.returncode != 0:
                raise StrandError(f"git {a[0]} in {tree}: {(r.stderr or '').strip()}")
            return r.stdout.strip()

        run("read-tree", "HEAD")
        run("add", "-A")
        obj = run("write-tree")
        msg = f"stranded: what session {_sid(tree)} left in its tree"
        sha = run("commit-tree", obj, "-p", head, "-m", msg)
        if not sha:
            raise StrandError(f"git commit-tree in {tree} printed no commit")
        return sha
    finally:
        os.unlink(index)


def _free_branch(tree, prefix):
    """<prefix>/<session>, or -2, -3... when that is taken: a kept branch is never overwritten."""
    name = f"{prefix}/{_sid(tree)}"
    n = 1
    while (
        git("-C", tree, "show-ref", "--verify", "--quiet", f"refs/heads/{name if n == 1 else f'{name}-{n}'}").returncode
        == 0
    ):
        n += 1
    return name if n == 1 else f"{name}-{n}"


def _mid_rebase(gitdir):
    """The commit a rebase cut short in <gitdir>'s worktree was moving, "" when none was. HEAD is
    on main's tip by then, so the tree looks clean and landed while its work is on no ref."""
    for d in ("rebase-merge", "rebase-apply"):
        if os.path.isdir(os.path.join(gitdir, d)):
            try:
                with open(os.path.join(gitdir, d, "orig-head")) as f:
                    return f.read().strip() or "unknown"
            except OSError:
                return "unknown"  # no such commit: stranding fails, and the tree is moved aside
    return ""


def _holds_nothing(harnest, tree):
    """True when <tree> is clean (nothing untracked either) and its HEAD is already on main:
    a stale tree like that has no work to strand. Any git failure says False, so it strands, and
    so does an index entry marked assume-unchanged or skip-worktree (status cannot see an edit
    behind either)."""
    st = git("-C", tree, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=dirty")
    if st.returncode != 0 or st.stdout.strip():
        return False
    ls = git("-C", tree, "ls-files", "-v")
    if ls.returncode != 0 or any(line[:1].islower() or line[:1] == "S" for line in ls.stdout.splitlines()):
        return False
    head = git("-C", tree, "rev-parse", "--verify", "HEAD^{commit}")
    if head.returncode != 0 or not head.stdout.strip():
        return False
    return git("-C", harnest, "merge-base", "--is-ancestor", head.stdout.strip(), BASE).returncode == 0


def _strand(tree, prefix, why, say, sha=None):
    """Keeps <sha> (default: a snapshot of the whole tree) on a new <prefix>/<session> branch
    and says an [audit] WARNING. Returns the branch. Raises StrandError when the snapshot or
    the branch could not be made (said as an [audit] WARNING too): nothing was kept."""
    try:
        sha = sha or _snapshot(tree)
        branch = _free_branch(tree, prefix)
        p = git("-C", tree, "branch", branch, sha)
        if p.returncode != 0:
            raise StrandError(f"git branch {branch} {sha[:9]}: {p.stderr.strip()}")
    except StrandError as e:
        say(
            f"[audit] WARNING: could not strand suite work from session {_sid(tree)} ({why}): {e}; "
            f"the tree {tree} is kept as it is for Don ({KEPT})"
        )
        raise
    say(
        f"[audit] WARNING: suite work {sha[:9]} from session {_sid(tree)} did not land on {BASE_NAME} ({why}); "
        f"it is kept on branch {branch} for Don to merge"
    )
    return branch


def _in_paths(name, paths):
    for p in paths:
        if ("*" in p and fnmatch.fnmatchcase(name, p)) or name == p or name.startswith(p.rstrip("/") + "/"):
            return True
    return False


# Tree entry modes that must never land: a symlink (it can point the primary checkout's file
# anywhere) and a gitlink (a submodule commit).
LINK_MODES = {"120000": "symlink", "160000": "gitlink"}


def _linked_paths(tree, paths):
    """The top-level entries of <tree> under <paths> that are symlinks (a symlinked
    regression-perf/ would take writes and `git add` outside the tree), and any directory on
    the way to a nested path (contract/ of contract/cases)."""
    try:
        names = os.listdir(tree)
    except OSError:
        return []
    found = {n for n in names if _in_paths(n, paths) and os.path.islink(os.path.join(tree, n))}
    for p in paths:
        parts = [] if "*" in p else p.strip("/").split("/")
        found |= {
            "/".join(parts[:i]) for i in range(1, len(parts) + 1) if os.path.islink(os.path.join(tree, *parts[:i]))
        }
    return sorted(found)


def _link_entries(tree, base, sha):
    """`<kind> <path>` for each entry the <base>..<sha> diff adds, changes or removes as a
    symlink or gitlink (either side's mode)."""
    out = git("-C", tree, "diff", "--raw", "--no-renames", "--no-abbrev", base, sha).stdout
    found = []
    for line in out.splitlines():
        meta, _, name = line.partition("\t")
        modes = meta.lstrip(":").split()[:2]
        kinds = sorted({LINK_MODES[m] for m in modes if m in LINK_MODES})
        if kinds:
            found.append(f"{'/'.join(kinds)} {name}")
    return found


def land(
    harnest, tree, msg, name, email, say, suite_lock, paths=DEFAULT_PATHS, logs=None, kind="", base=None, renamed=None
):
    """Under <suite_lock> (any context manager; the driver's `suite` token) lands what the
    session changed under <paths> in <tree> (a Tree, or a path with <base>) onto main.

    Returns one of:
      "landed"   the paths commit is on main; nothing else was left in the tree
      "clean"    nothing to land and nothing left over
      "conflict" the paths commit did not rebase (or main's checkout refused it): it is on
                 suite-conflict/<session>; leftovers, if any, were stranded too
      "stranded" something went on suite-stranded/<session> ([audit] WARNING said): the
                 session committed in its tree (nothing lands), a top-level entry under <paths>
                 is a symlink (nothing lands), the paths commit touched more than <paths> or
                 holds a symlink or gitlink (nothing lands), or files outside <paths> were left
                 over (the paths commit, if any, still lands)
      "error"    stranding failed (a git call did not succeed; [audit] WARNING said): the
                 tree is left as it is and must be kept, not removed
    <kind> is the session kind ("curator:review" logs an approved removal at info level).

    Parallel sessions both append at the end of a suite file and both take the next free id. A
    landing that only adds lines rebases with a union merge (both sides kept), and a case id it
    added that main already holds moves to the next free id of its prefix, in its header, its
    own added lines and its added files' names and text; <renamed> (a dict), when given, gets
    {old: new} for the caller to tell the session's issue."""
    harnest = str(harnest)
    if isinstance(tree, Tree):
        path, base = tree.path, base or tree.base
    else:
        path = str(tree)
    if not base:
        raise ValueError("suite_tree.land: no base sha (pass the Tree make() returned)")
    paths = list(paths)
    logs = logs or os.path.join(harnest, "logs")
    os.makedirs(logs, exist_ok=True)
    with suite_lock:
        pin = _gitdir(harnest, path)
        if pin is None:
            say(
                f"[audit] WARNING: {path} is not a worktree of {harnest}: nothing landed, the tree is kept for Don ({KEPT})"
            )
            return "error"
        nested = _nested_git(path)
        if nested:
            say(
                f"[audit] WARNING: {path} holds a nested repo at {nested}: nothing landed, the tree is kept for Don ({KEPT})"
            )
            return "error"
        try:
            with gitops.pinned(path, *pin):
                return _land(harnest, path, base, msg, name, email, say, paths, logs, kind, renamed)
        except StrandError:
            return "error"  # said by _strand; the driver keeps the tree


def _case_ids(path, rev):
    """How many case headers each id has, over every suite file at <rev>: {id: count}."""
    ids = collections.Counter()
    names = git("-C", path, "ls-tree", "--name-only", rev).stdout.split("\n")
    for f in names:
        if fnmatch.fnmatchcase(f, SUITE_GLOB):
            text = git("-C", path, "show", f"{rev}:{f}").stdout
            ids.update(p + n for p, n in CASE_HEADER.findall(text))
    return ids


def _next_free(old, taken):
    m = re.fullmatch(r"([A-Z]+-[A-Z])(\d+)", old)
    prefix, width = m.group(1), len(m.group(2))
    top = max((int(t[len(prefix) :]) for t in taken if re.fullmatch(re.escape(prefix) + r"\d+", t)), default=0)
    return f"{prefix}{str(top + 1).zfill(width)}"


def _add_only(path, base, sha):
    """The commit only adds, and what it adds to a suite file is whole new cases: no line removed
    or changed (numstat), and every block of lines added to a suite file starts, past blank
    lines, at a case header. Then a union merge keeps all of it and changes no case already
    there. A line added inside an existing case is not this: two of those stay a conflict."""
    out = git("-C", path, "diff", "--numstat", "--no-renames", base, sha).stdout
    if not all(line.split("\t")[1] in ("0", "-") for line in out.splitlines() if line.strip()):
        return False
    for line in out.splitlines():
        f = line.split("\t", 2)[-1]
        if not fnmatch.fnmatchcase(f, SUITE_GLOB):
            continue
        old = git("-C", path, "show", f"{base}:{f}").stdout.splitlines()
        new = git("-C", path, "show", f"{sha}:{f}").stdout.splitlines()
        for op, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
            if op == "equal":
                continue
            body = [x for x in new[j1:j2] if x.strip()]
            if op != "insert" or (body and not CASE_HEADER.match(body[0])):
                return False
    return True


def _renumber(path, base, sha, tip, name, email, say):
    """Moves each case id the commit <base>..<sha> added that <tip> already holds to the next free
    one, in the commit's added lines and added files (names and text); amends it. Returns
    ({old: new}, the new sha); ({}, sha) when nothing collides. Added is by count: a session that
    writes a case under an id its own base already held adds a second one (dw#2201's C-F1773)."""
    added = _case_ids(path, sha) - _case_ids(path, base)
    at_tip = _case_ids(path, tip)
    clash = sorted(added.keys() & at_tip.keys())
    if not clash:
        return {}, sha
    taken = set(at_tip) | set(_case_ids(path, sha))
    mapping = {}
    for old in clash:
        new = _next_free(old, taken)
        taken.add(new)
        mapping[old] = new
    pattern = re.compile(r"\b(" + "|".join(re.escape(o) for o in mapping) + r")\b")
    swap = lambda text: pattern.sub(lambda m: mapping[m.group(1)], text)  # noqa: E731
    status = git("-C", path, "diff", "--name-status", "--no-renames", base, sha).stdout.splitlines()
    for line in status:
        kind, f = line.split("\t", 1)
        # what lands is the commit's: read from it, never through the tree (a session's link)
        if kind == "A":
            text = git("-C", path, "show", f"{sha}:{f}").stdout
            dest = os.path.join(os.path.dirname(f), swap(os.path.basename(f)))
            if dest != f:
                git("-C", path, "mv", f, dest)
            _write_in(path, dest, swap(text))
        elif kind == "M":
            old_lines = git("-C", path, "show", f"{base}:{f}").stdout.splitlines(keepends=True)
            new_lines = git("-C", path, "show", f"{sha}:{f}").stdout.splitlines(keepends=True)
            out = []
            for op, _i1, _i2, j1, j2 in difflib.SequenceMatcher(
                None, old_lines, new_lines, autojunk=False
            ).get_opcodes():
                chunk = new_lines[j1:j2]
                out += [swap(x) for x in chunk] if op in ("insert", "replace") else chunk
            _write_in(path, f, "".join(out))
    git("-C", path, "add", "-A", "--", ".")
    r = git("-C", path, "-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-q", "--amend", "--no-edit")
    if r.returncode != 0:
        git("-C", path, "reset", "-q", "--hard", sha)
        return {}, sha
    for old, new in mapping.items():
        say(f"[audit] suite: renumbered {old} -> {new} in {_sid(path)}'s landing: {BASE_NAME} already has a {old}")
    return mapping, git("-C", path, "rev-parse", "HEAD").stdout.strip()


def _dir_in(tree, rel):
    """(fd of <tree>/<rel>'s directory, its last name), the directory opened one component at a
    time without following a symlink anywhere on the way (OSError when one is there). The tree
    is the session user's to write: a link swapped in must not turn Don's write into one of his
    own files."""
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        raise OSError(f"not a path inside the tree: {rel!r}")
    fd = os.open(str(tree), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd, parts[-1]


def read_in(tree, rel):
    """The text of <tree>/<rel>, a file the tree's user can replace: opened without following a
    link anywhere on the way, and only a regular file with no other name (a hard link could be to
    a file of Don's). OSError when it is anything else, UnicodeDecodeError when not text."""
    fd, name = _dir_in(tree, rel)
    try:
        f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(f, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise OSError(f"{rel} is not a plain file of the tree's own")
        return fh.read().decode("utf-8")


def _write_in(tree, rel, text):
    """<tree>/<rel> replaced by a new file holding <text>: whatever was there (a symlink, a hard
    link to a file of Don's, a FIFO) is unlinked, never opened."""
    fd, name = _dir_in(tree, rel)
    try:
        try:
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            pass
        out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(out, "w", encoding="utf-8") as fh:
        fh.write(text)


def _rebase(path, tip, union):
    """git rebase onto <tip>; with <union>, suite and result files merge as union (both sides kept)."""
    if not union:
        return git("-C", path, "rebase", "-q", tip)
    fd, attrs = tempfile.mkstemp(prefix="suite-union-")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(UNION_ATTRIBUTES)
        return git("-C", path, "-c", f"core.attributesFile={attrs}", "rebase", "-q", tip)
    finally:
        os.unlink(attrs)


def _land(harnest, path, base, msg, name, email, say, paths, logs, kind, renamed=None):
    head = git("-C", path, "rev-parse", "HEAD").stdout.strip()
    if head != base:
        _strand(path, "suite-stranded", f"the session committed in its tree (HEAD {head[:9]}, base {base[:9]})", say)
        return "stranded"
    linked = _linked_paths(path, paths)
    if linked:
        _strand(path, "suite-stranded", f"{' '.join(linked)} in the tree is a symlink", say)
        return "stranded"
    suite.commit_changes(path, logs, paths, msg, name, email, say, kind=kind)
    sha = git("-C", path, "rev-parse", "HEAD").stdout.strip()
    stranded = False
    if _dirty(path):
        _strand(path, "suite-stranded", f"files outside {' '.join(paths)} were left in the tree", say)
        git("-C", path, "reset", "-q", "--hard", sha)
        git("-C", path, "clean", "-qfd")
        stranded = True
    if sha == base:
        return "stranded" if stranded else "clean"
    parent = git("-C", path, "rev-parse", f"{sha}^").stdout.strip()
    touched = git("-C", path, "diff", "--name-only", "--no-renames", base, sha).stdout.split("\n")
    stray = [f for f in touched if f and not _in_paths(f, paths)]
    links = _link_entries(path, base, sha)
    if parent != base or stray or links:
        if links:
            why = f"the landing commit holds a {', '.join(links)}"
        else:
            why = f"the landing commit touched {' '.join(stray) or 'more than one commit'} outside {' '.join(paths)}"
        _strand(path, "suite-stranded", why, say, sha=sha)
        return "stranded"
    done = "stranded" if stranded else "landed"
    new = sha
    union = _add_only(path, base, sha)
    for _ in range(FF_TRIES):
        tip = git("-C", path, "rev-parse", BASE).stdout.strip()
        if union:
            moved, sha = _renumber(path, base, sha, tip, name, email, say)
            if renamed is not None:
                renamed.update(moved)
        if _rebase(path, tip, union).returncode != 0:
            git("-C", path, "rebase", "--abort")
            git("-C", path, "reset", "-q", "--hard", sha)
            _strand(path, "suite-conflict", "rebase conflict", say, sha=sha)
            return "conflict"
        new = git("-C", path, "rev-parse", "HEAD").stdout.strip()
        at_tip = _case_ids(path, tip)
        twice = sorted(i for i, n in _case_ids(path, new).items() if n > max(1, at_tip[i]))
        if twice:
            # not renumbered: the commit also edits, or one session used a new id twice
            _strand(path, "suite-conflict", f"it would give the suite a second {', '.join(twice)}", say, sha=new)
            return "conflict"
        if _fast_forward(harnest, new, tip):
            return done
        if git("-C", path, "rev-parse", BASE).stdout.strip() == tip:
            # main did not move: the checkout of main refused (local changes over these files)
            _strand(path, "suite-conflict", f"the checkout of {BASE_NAME} has local changes", say, sha=new)
            return "conflict"
    _strand(path, "suite-conflict", f"{BASE_NAME} kept moving", say, sha=new)
    return "conflict"
