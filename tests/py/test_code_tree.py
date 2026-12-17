"""harness/code_tree.py: a detached dw worktree per code session (R17 1b)."""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from harness import code_tree, gitops


def g(d, *a):
    return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, check=True).stdout.strip()


REAL_GIT = code_tree.git


def git_head(d):
    return g(d, "rev-parse", "HEAD")


def git_rev(d, ref):
    return g(d, "rev-parse", ref)


class TreeBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        origin = os.path.join(self.tmp, "origin")
        os.makedirs(origin)
        g(origin, "init", "-q", "-b", "develop")
        g(origin, "config", "user.name", "t")
        g(origin, "config", "user.email", "t@t")
        with open(os.path.join(origin, "a.txt"), "w") as f:
            f.write("a\n")
        with open(os.path.join(origin, ".gitignore"), "w") as f:
            f.write("venv/\nui/node_modules/\n")
        g(origin, "add", "-A")
        g(origin, "commit", "-qm", "init")
        self.src = os.path.join(self.tmp, "dw")
        subprocess.run(["git", "clone", "-q", origin, self.src], check=True, capture_output=True)


class Tree(TreeBase):
    def test_make_is_a_detached_tree_at_origin_develop(self):
        t = code_tree.make(self.src, "s1")
        self.assertEqual(t.path, self.src + "-code-s1")
        self.assertEqual(git_head(t.path), git_rev(self.src, "origin/develop"))
        self.assertEqual(t.base, git_rev(self.src, "origin/develop"))
        self.assertEqual(t.branch, "develop")
        self.assertEqual(
            "",
            subprocess.run(["git", "-C", t.path, "symbolic-ref", "-q", "HEAD"], capture_output=True, text=True).stdout,
        )

    def test_make_fetches_first(self):
        origin = os.path.join(self.tmp, "origin")
        with open(os.path.join(origin, "b.txt"), "w") as f:
            f.write("b\n")
        g(origin, "add", "-A")
        g(origin, "commit", "-qm", "newer")
        t = code_tree.make(self.src, "s1")
        self.assertEqual(t.base, git_rev(origin, "develop"))
        self.assertTrue(os.path.exists(os.path.join(t.path, "b.txt")))

    def test_venv_and_node_modules_are_linked_not_copied(self):
        os.makedirs(os.path.join(self.src, "venv", "bin"))
        os.makedirs(os.path.join(self.src, "ui", "node_modules"))
        t = code_tree.make(self.src, "s1")
        self.assertEqual(
            os.path.realpath(os.path.join(t.path, "venv")), os.path.realpath(os.path.join(self.src, "venv"))
        )
        self.assertTrue(os.path.islink(os.path.join(t.path, "venv")))
        self.assertTrue(os.path.islink(os.path.join(t.path, "ui", "node_modules")))

    def test_no_links_when_the_checkout_has_none(self):
        t = code_tree.make(self.src, "s1")
        self.assertFalse(os.path.lexists(os.path.join(t.path, "venv")))
        self.assertFalse(os.path.lexists(os.path.join(t.path, "ui", "node_modules")))

    def test_a_stale_tree_on_the_slot_is_reclaimed(self):
        t = code_tree.make(self.src, "s1")
        open(os.path.join(t.path, "junk"), "w").close()
        t2 = code_tree.make(self.src, "s1")
        self.assertFalse(os.path.exists(os.path.join(t2.path, "junk")))
        self.assertEqual(t.path, t2.path)

    def test_remove_drops_the_tree(self):
        t = code_tree.make(self.src, "s1")
        code_tree.remove(self.src, t)
        self.assertFalse(os.path.exists(t.path))
        self.assertNotIn(t.path, g(self.src, "worktree", "list"))

    def test_remove_never_raises(self):
        code_tree.remove(self.src, self.src + "-code-nope")
        code_tree.remove(self.tmp + "/not-a-repo", self.tmp + "/not-a-repo-code-x")


class Mirror(TreeBase):
    """A code tree's base comes from Don's mirror, run through injected runners (R18 stage 2)."""

    def setUp(self):
        super().setUp()
        self.origin = os.path.join(self.tmp, "origin")
        self.mirror = os.path.join(self.tmp, "mirror.git")
        subprocess.run(["git", "init", "-q", "--bare", self.mirror], check=True, capture_output=True)
        g(self.mirror, "remote", "add", "origin", self.origin)
        g(self.mirror, "fetch", "-q", "origin", "develop")

    def advance_origin(self):
        with open(os.path.join(self.origin, "b.txt"), "w") as f:
            f.write("b\n")
        g(self.origin, "add", "-A")
        g(self.origin, "commit", "-qm", "newer")

    def test_make_base_from_mirror_not_clone(self):
        self.advance_origin()
        # The clone's own origin/develop is moved back to the first commit.
        first = git_rev(self.src, "origin/develop")
        t = code_tree.make(self.src, "s1", mirror=self.mirror)
        self.assertEqual(t.base, git_rev(self.origin, "develop"))
        self.assertNotEqual(t.base, first)
        self.assertEqual(git_head(t.path), t.base)

    def test_make_base_ignores_a_clone_ref_moved_back(self):
        first = git_rev(self.src, "origin/develop")
        self.advance_origin()
        g(self.mirror, "fetch", "-q", "origin", "develop")
        calls = []

        def run_git(*a, **k):
            calls.append(a)
            if "fetch" in a:  # the clone's fetch cannot fix its ref: it is moved back after
                r = REAL_GIT(*a, **k)
                g(self.src, "update-ref", "refs/remotes/origin/develop", first)
                return r
            return REAL_GIT(*a, **k)

        t = code_tree.make(self.src, "s1", mirror=self.mirror, run_git=run_git)
        self.assertEqual(t.base, git_rev(self.origin, "develop"))
        self.assertNotEqual(git_rev(self.src, "origin/develop"), t.base)

    def test_make_refuses_clone_missing_base(self):
        self.advance_origin()
        new = git_rev(self.origin, "develop")

        def run_git(*a, **k):
            if "fetch" in a:
                return subprocess.CompletedProcess(a, 1, "", "cannot fetch")
            return REAL_GIT(*a, **k)

        with self.assertRaises(RuntimeError) as cm:
            code_tree.make(self.src, "s1", mirror=self.mirror, run_git=run_git, say=lambda m: None)
        self.assertIn("lacks", str(cm.exception))
        self.assertIn(new[:9], str(cm.exception))
        self.assertFalse(os.path.exists(code_tree.tree_path(self.src, "s1")))

    def test_make_uses_injected_runners(self):
        os.makedirs(os.path.join(self.src, "venv", "bin"))
        git_calls, run_calls = [], []

        def run_git(*a, **k):
            git_calls.append(a)
            return REAL_GIT(*a, **k)

        def run(argv, **k):
            run_calls.append(argv)
            return subprocess.run(argv, capture_output=True, text=True)

        def only_mirror(*a, **k):
            self.assertNotIn(self.src, a)
            return REAL_GIT(*a, **k)

        with mock.patch.object(code_tree, "git", only_mirror):
            t = code_tree.make(self.src, "s1", mirror=self.mirror, run_git=run_git, run=run)
            code_tree.remove(self.src, t, run_git=run_git, run=run)
        self.assertTrue(git_calls)
        for a in git_calls:
            self.assertEqual(a[:2], ("-C", self.src))
        self.assertIn(["ln", "-s", os.path.join(self.src, "venv"), os.path.join(t.path, "venv")], run_calls)
        self.assertFalse(os.path.lexists(t.path))

    def test_remove_rmtree_fallback_uses_run(self):
        t = code_tree.make(self.src, "s1")
        run_calls = []

        def run(argv, **k):
            run_calls.append(argv)
            return subprocess.run(argv, capture_output=True, text=True)

        def run_git(*a, **k):
            return subprocess.CompletedProcess(a, 1, "", "")  # worktree remove fails: the fallback runs

        code_tree.remove(self.src, t, run_git=run_git, run=run)
        self.assertEqual(run_calls, [["rm", "-rf", t.path]])
        self.assertFalse(os.path.exists(t.path))

    def test_refresh_plugin_tree_injected_runner(self):
        tree = os.path.join(self.tmp, "sub", "plugin-tree")
        git_calls, run_calls = [], []

        def run_git(*a, **k):
            git_calls.append(a)
            return REAL_GIT(*a, **k)

        def run(argv, **k):
            run_calls.append(argv)
            return subprocess.run(argv, capture_output=True, text=True)

        def never(*a, **k):
            raise AssertionError("gitops.git used directly")

        with mock.patch.object(gitops, "git", never):
            short = gitops.refresh_plugin_tree(self.src, tree, run_git=run_git, run=run)
        self.assertEqual(short, git_rev(self.src, "origin/develop")[: len(short)])
        self.assertTrue(git_calls)
        for a in git_calls:
            self.assertEqual(a[0], "-C")
        self.assertEqual(run_calls, [["mkdir", "-p", os.path.dirname(tree)]])


class SlotName(unittest.TestCase):
    def test_only_slot_trees_match(self):
        ok = code_tree.is_slot_tree
        self.assertTrue(ok("/a/src", "/a/src-code-s1"))
        self.assertTrue(ok("/a/src/", "/a/src-code-s12"))
        for p in (
            "/a/src-code-notes",
            "/a/src-code-s",
            "/a/src-code-s1x",
            "/a/src-code-s1/sub",
            "/a/src-mini-ai-code-s1",
            "/a/src-code-",
            "/a/src-code-s\u0661",  # a non-ASCII digit (ARABIC-INDIC ONE): never a slot the driver made
        ):
            self.assertFalse(ok("/a/src", p), p)


if __name__ == "__main__":
    unittest.main()
