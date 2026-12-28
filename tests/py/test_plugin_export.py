"""harness/plugin_export.py: the consumer roles' plugin tree under AGENT_ROOT
(R18 Task 6). A `git archive` of plugins/dw, no .git, flipped into place by
one symlink rename so a session never reads half of two commits."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from harness import plugin_export
from harness.passes import tester

REPO = Path(__file__).resolve().parents[2]


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(d):
    """A bare origin and a clone of it with origin/develop fetched: plugins/dw/x and dw/secret.py."""
    origin, clone = d / "origin.git", d / "clone"
    work = d / "work"
    (work / "plugins" / "dw" / ".claude-plugin").mkdir(parents=True)
    (work / "plugins" / "dw" / "x").write_text("one\n")
    (work / "plugins" / "dw" / ".claude-plugin" / "plugin.json").write_text('{"version": "1.2.3"}\n')
    (work / "dw").mkdir()
    (work / "dw" / "secret.py").write_text("SOURCE = 1\n")
    git("init", "-q", "-b", "develop", cwd=work)
    git("add", "-A", cwd=work)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one", cwd=work)
    git("clone", "-q", "--bare", str(work), str(origin), cwd=d)
    git("clone", "-q", str(origin), str(clone), cwd=d)
    return work, origin, clone


def commit(work, origin, text):
    (work / "plugins" / "dw" / "x").write_text(text)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", text.strip(), cwd=work)
    git("push", "-q", str(origin), "develop", cwd=work)


class Export(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name).resolve()
        self.work, self.origin, self.clone = make_repo(self.d)
        (self.d / "plugins").mkdir()
        self.dest = self.d / "plugins" / "lem"

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_has_no_git_and_only_the_subdir(self):
        at = plugin_export.export(self.clone, "plugins/dw", self.dest)
        self.assertEqual(git("rev-parse", "--short", "origin/develop", cwd=self.clone), at)
        self.assertEqual("one\n", (self.dest / "plugins" / "dw" / "x").read_text())
        found = {p.relative_to(self.dest).as_posix() for p in self.dest.rglob("*")}
        self.assertFalse([p for p in found if "secret" in p or p.startswith("dw/")], found)
        self.assertFalse([p for p in found if ".git" in p.split("/")], found)
        self.assertEqual(at, (self.dest / plugin_export.STAMP).read_text().strip())

    def test_export_is_atomic(self):
        plugin_export.export(self.clone, "plugins/dw", self.dest)
        old = self.dest.resolve()  # what a running session opened
        commit(self.work, self.origin, "two\n")
        git("fetch", "-q", "origin", "develop", cwd=self.clone)
        at = plugin_export.export(self.clone, "plugins/dw", self.dest)
        # the name is a symlink replaced by one rename: it names the old
        # tree or the new one, never a partly written directory
        self.assertTrue(self.dest.is_symlink())
        self.assertEqual("two\n", (self.dest / "plugins" / "dw" / "x").read_text())
        self.assertEqual(at, (self.dest / plugin_export.STAMP).read_text().strip())
        # and the tree a running session was reading is still whole
        self.assertEqual("one\n", (old / "plugins" / "dw" / "x").read_text())

    def test_old_trees_are_pruned_past_the_previous_one(self):
        for n in ("two\n", "three\n", "four\n"):
            plugin_export.export(self.clone, "plugins/dw", self.dest)
            commit(self.work, self.origin, n)
            git("fetch", "-q", "origin", "develop", cwd=self.clone)
        plugin_export.export(self.clone, "plugins/dw", self.dest)
        kept = [p.name for p in (self.d / "plugins").iterdir() if p.name.startswith(".lem.")]
        self.assertEqual(2, len(kept), kept)

    def test_a_real_directory_at_dest_is_refused(self):
        self.dest.mkdir()
        (self.dest / "mine").write_text("x")
        with self.assertRaises(plugin_export.ExportError):
            plugin_export.export(self.clone, "plugins/dw", self.dest)
        self.assertTrue((self.dest / "mine").exists())

    def test_refresh_fetches_then_exports(self):
        plugin_export.export(self.clone, "plugins/dw", self.dest)
        commit(self.work, self.origin, "two\n")
        at = plugin_export.refresh(self.clone, "plugins/dw", self.dest, "develop")
        self.assertEqual(git("rev-parse", "--short", "origin/develop", cwd=self.clone), at)
        self.assertEqual("two\n", (self.dest / "plugins" / "dw" / "x").read_text())

    def test_a_fetch_that_meets_another_is_tried_again(self):
        fails, real = [1], plugin_export.git

        def once(*a, **k):
            if "fetch" in a and fails:
                fails.pop()
                return subprocess.CompletedProcess(a, 1, "", "cannot lock ref")
            return real(*a, **k)

        with mock.patch.object(plugin_export, "git", once):
            self.assertIsNotNone(plugin_export.refresh(self.clone, "plugins/dw", self.dest, "develop"))

    def test_refresh_is_none_and_leaves_the_tree_when_the_fetch_fails(self):
        plugin_export.export(self.clone, "plugins/dw", self.dest)
        git("remote", "set-url", "origin", str(self.d / "gone.git"), cwd=self.clone)
        self.assertIsNone(plugin_export.refresh(self.clone, "plugins/dw", self.dest, "develop"))
        self.assertEqual("one\n", (self.dest / "plugins" / "dw" / "x").read_text())

    def test_ready(self):
        self.assertFalse(plugin_export.ready(self.dest))
        plugin_export.export(self.clone, "plugins/dw", self.dest)
        self.assertTrue(plugin_export.ready(self.dest))
        self.assertTrue(plugin_export.ready(self.clone))  # a worktree is ready too

    def test_plugin_loaded_reads_the_stamp(self):
        at = plugin_export.export(self.clone, "plugins/dw", self.dest)
        d = str(self.dest / "plugins" / "dw")
        line = tester.plugin_loaded(SimpleNamespace(plugin_dir=d))
        self.assertIn("version 1.2.3 at commit " + at, line)
        # a git checkout with no stamp: git's own commit, asked as the clone's owner; and nothing at all
        d = self.clone / "plugins" / "dw"
        with mock.patch.object(tester.common, "tree_git", return_value="abc1234") as git:
            line = tester.plugin_loaded(SimpleNamespace(plugin_dir=str(d)))
            self.assertIn("version 1.2.3 at commit abc1234", line)
            git.assert_called_once_with(str(d), "rev-parse", "--short", "HEAD")
        line = tester.plugin_loaded(SimpleNamespace(plugin_dir=str(self.dest / "nope")))
        self.assertIn("version unknown at commit unknown", line)


if __name__ == "__main__":
    unittest.main()
