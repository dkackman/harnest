"""harness/code_tree.py: a detached dw worktree per code session (R17 1b)."""

import os
import subprocess
import tempfile
import unittest

from harness import code_tree


def g(d, *a):
    return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, check=True).stdout.strip()


def git_head(d):
    return g(d, "rev-parse", "HEAD")


def git_rev(d, ref):
    return g(d, "rev-parse", ref)


class Tree(unittest.TestCase):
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
