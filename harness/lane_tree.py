"""A regression session's own suite tree, when it runs as an agent user (R18 stage 3).

At AGENT_USERS=0 a regression session edits the harnest checkout itself, as it always did. As
harnest-tester it cannot write there, so it works in a detached worktree of `main`
(harness/suite_tree.py), as the loop's testers do: harness.drivers.regression makes one per level,
harness.drivers.fleet one per lane for the run. The driver lands it on `main` once the sessions
that used it are gone; what cannot land is kept on a branch and said, never dropped.

Make one only while holding the server's driver lock: make() replaces a tree of the same name.
Every call here is the driver's main thread's (the fleet's lanes only read `path` and `env`).
"""

import os
import tempfile
from pathlib import Path

from . import agent_user, gitops, suite, suite_tree
from .gitops import git


class LaneTreeError(RuntimeError):
    """The run cannot use a tree here; the message says why."""


def paths(server, perf_dir="regression-perf"):
    """What a session on <server> may land: suite.commit_paths without the results ledger, which the
    driver writes in the checkout itself (a tree the session can write is no place for its files)."""
    if server.primary:
        return ["regression-suite-*.md", "contract/cases", perf_dir]
    return [f"{perf_dir}/{server.name}"]


def check_checkout(repo):
    """Trees come from `main` and land there, and the driver reads the suites and commits its
    results in <repo>: one that is not on main would mix the two. They are made beside <repo>, and
    a session can only work in one under AGENT_ROOT: elsewhere it is started in another directory
    (session.as_agent), and git refuses the tree as another user's. Raises LaneTreeError."""
    root = os.path.realpath(agent_user.root())
    if not Path(suite_tree.default_base_dir(repo)).is_relative_to(root):
        raise LaneTreeError(
            f"{repo} is not under {root}: with agent users on, a regression session can only edit the "
            "suites of a checkout there (AGENT_USERS=0 edits this one as you)"
        )
    at = git("-C", str(repo), "symbolic-ref", "-q", "--short", "HEAD").stdout.strip()
    if at != suite_tree.BASE_NAME:
        raise LaneTreeError(
            f"{repo} is on {at or 'a detached HEAD'}, not {suite_tree.BASE_NAME}: with agent users on, "
            f"regression sessions edit a tree of {suite_tree.BASE_NAME} (AGENT_USERS=0 edits the checkout itself)"
        )


class LaneTree:
    def __init__(self, repo, logs, name, server, user, say, perf_dir="regression-perf"):
        """Makes the tree <name> and shares it with <user>. Raises LaneTreeError, leaving none."""
        self.repo, self.logs, self.name, self.say = str(repo), str(logs), name, say
        self.paths = paths(server, perf_dir)
        try:
            self.tree = suite_tree.make(self.repo, name, say=say)
        except (RuntimeError, OSError) as e:
            raise LaneTreeError(f"no suite tree for {name}: {e}") from e
        try:
            if not server.primary:  # the session appends there, and may make no directory first
                os.makedirs(os.path.join(self.tree.path, perf_dir, server.name), exist_ok=True)
            agent_user.share_tree(self.tree.path, user)
        except (agent_user.HandOverError, OSError) as e:
            suite_tree.remove(self.repo, self.tree.path)
            raise LaneTreeError(f"could not share the suite tree {self.tree.path} with {user}: {e}") from e

    @property
    def path(self):
        return self.tree.path

    @property
    def env(self):
        """What tells the guard this tree is the session's (suite_add_only_rule)."""
        return {"HARNEST_SESSION_TREE": self.tree.path, "HARNEST_SESSION_BASE": self.tree.base}

    def map(self, path):
        """<path>, a file of the checkout, as the session finds it in its tree. Raises
        LaneTreeError for one that is not a file on main."""
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(self.repo))
        kind = git("-C", self.repo, "cat-file", "-t", f"{self.tree.base}:{rel}").stdout.strip()
        if rel.startswith("..") or kind != "blob":
            raise LaneTreeError(
                f"{path} is not a file on {suite_tree.BASE_NAME} of {self.repo}: with agent users on, a "
                "regression session reads its suite from there (commit it, or run at AGENT_USERS=0)"
            )
        return Path(self.tree.path) / rel

    def case_text(self, suite_file, ids, level=""):
        """suite.case_text of the tree's <suite_file>: with what the run's earlier sessions wrote in
        it, a durable fixture above all, which a sweep deletes unless its prompt lists it. Read as a
        file the session user can swap (suite_tree.read_in); the checkout's own when it cannot be."""
        rel = os.path.relpath(self.map(suite_file), self.tree.path)
        with tempfile.TemporaryDirectory(prefix="suite-text.") as d:
            copy = Path(d) / os.path.basename(rel)
            try:
                copy.write_text(suite_tree.read_in(self.tree.path, rel), encoding="utf-8")
            except (OSError, UnicodeDecodeError) as e:
                self.say(f"[audit] WARNING: could not read {rel} in {self.path} ({e}): using the checkout's")
                copy = suite_file
            return suite.case_text(copy, ids, level)

    def land(self, msg, name, email):
        """Lands the tree's edits as suite_tree.land does, says anything that did not land, and
        removes the tree. A failure is said and keeps the tree: the next make() strands it. A stop
        signal waits until it is done."""
        with gitops.uninterrupted():
            return self._land(msg, name, email)

    def _land(self, msg, name, email):
        renamed = {}
        try:
            result = suite_tree.land(
                self.repo,
                self.tree,
                msg,
                name,
                email,
                self.say,
                suite_tree.SuiteLock(self.logs),
                paths=self.paths,
                logs=os.path.join(self.logs, ".land"),  # land() commits under a lock of its own there
                renamed=renamed,
            )
        except Exception as e:  # noqa: BLE001 - nothing is dropped, and the run's own end goes on
            self.say(f"[audit] WARNING: could not land the suite tree {self.path}: {e!r}")
            result = "error"
        if renamed and result in ("landed", "stranded"):
            ids = ", ".join(f"{old} is now {new}" for old, new in renamed.items())
            self.say(f"[audit] WARNING: {ids}: an issue this run filed on the case may name the old id")
        if result == "error":
            self.say(f"[audit] WARNING: {self.path} is left in place ({suite_tree.KEPT})")
        else:
            suite_tree.remove(self.repo, self.path)
        return result


def commit_results(repo, logs, dirs, msg, name, email, say):
    """The driver's own part of a run in trees: the results it wrote in the checkout, in <dirs>."""
    suite.commit_changes(repo, str(logs), [os.path.relpath(d, repo) for d in dirs], msg, name, email, say)
