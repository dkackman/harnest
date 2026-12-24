"""harness/suite_tree.py: a session's own harnest worktree for suite edits,
landed onto main under one suite lock (R17 "Suite edits")."""

import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from harness import gitops, suite_tree

SUITE = "### C-F001 — first\nexpected: one.\ncleanup: none.\n\n### C-F002 — second\nexpected: two.\ncleanup: none.\n"


def g(d, *a):
    return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, check=True).stdout.strip()


class _Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.h = str(Path(self.tmp) / "harnest")
        os.makedirs(self.h)
        g(self.h, "init", "-q", "-b", "main")
        g(self.h, "config", "user.name", "t")
        g(self.h, "config", "user.email", "t@t")
        Path(self.h, ".gitignore").write_text("logs/\n")
        Path(self.h, "regression-suite-complete.md").write_text(SUITE)
        g(self.h, "add", "-A")
        g(self.h, "commit", "-qm", "init")
        self.said = []
        self.lock = threading.Lock()

    def land(self, tree, msg="tester: add case", **kw):
        return suite_tree.land(
            self.h, tree, msg, "Claude Opus 5.5", "noreply@anthropic.com", self.said.append, self.lock, **kw
        )

    def append(self, tree, text="\n### C-F003 — third\ncleanup: none.\n"):
        with open(os.path.join(tree.path, "regression-suite-complete.md"), "a") as f:
            f.write(text)

    def warned(self, *needles):
        return any(s.startswith("[audit] WARNING") and all(n in s for n in needles) for s in self.said)

    def main_suite(self):
        return g(self.h, "show", "main:regression-suite-complete.md")

    def edit(self, tree, old, new):
        p = Path(tree.path, "regression-suite-complete.md")
        p.write_text(p.read_text().replace(old, new, 1))


class Tree(_Repo):
    def test_make_is_a_detached_checkout_of_main_outside_the_root(self):
        tree = suite_tree.make(self.h, "s1")
        self.assertEqual(os.path.join(self.tmp, ".harnest-worktrees", "harnest", "s1"), tree.path)
        self.assertEqual(g(self.h, "rev-parse", "main"), tree.base)
        self.assertEqual(tree.base, g(tree.path, "rev-parse", "HEAD"))
        self.assertEqual(
            "",
            subprocess.run(
                ["git", "-C", tree.path, "symbolic-ref", "-q", "HEAD"], capture_output=True, text=True
            ).stdout,
        )

    def test_make_base_dir(self):
        d = os.path.join(self.tmp, "elsewhere")
        tree = suite_tree.make(self.h, "s1", base_dir=d)
        self.assertEqual(os.path.join(d, "s1"), tree.path)

    def test_land_clean(self):
        tree = suite_tree.make(self.h, "s1")
        with open(os.path.join(tree.path, "regression-suite-complete.md"), "a") as f:
            f.write("\n### C-F003 — third\nexpected: three.\ncleanup: none.\n")
        self.assertEqual("landed", self.land(tree))
        self.assertIn("### C-F003 — third", self.main_suite())
        self.assertIn(
            "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>", g(self.h, "log", "-1", "--format=%B", "main")
        )
        # the primary checkout has main checked out: its working tree follows
        self.assertIn("C-F003", Path(self.h, "regression-suite-complete.md").read_text())
        self.assertEqual("", g(self.h, "status", "--porcelain"))

    def test_land_nothing_changed_is_clean(self):
        tree = suite_tree.make(self.h, "s1")
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("clean", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))

    def test_land_concurrent_appends(self):
        a, b = suite_tree.make(self.h, "a"), suite_tree.make(self.h, "b")
        self.edit(
            a,
            "expected: one.\ncleanup: none.\n",
            "expected: one.\ncleanup: none.\n\n### C-F010 — from a\ncleanup: none.\n",
        )
        with open(os.path.join(b.path, "regression-suite-complete.md"), "a") as f:
            f.write("\n### C-F020 — from b\ncleanup: none.\n")
        self.assertEqual("landed", self.land(a))
        self.assertEqual("landed", self.land(b))
        text = self.main_suite()
        self.assertIn("C-F010 — from a", text)
        self.assertIn("C-F020 — from b", text)
        self.assertEqual("2", g(self.h, "rev-list", "--count", "main~2..main"))

    # --- parallel testers (2026-12-13): two sessions append at the end of the suite, and both
    # took the next free id; add-only landings union-merge and a taken id moves to the next free one

    def eof(self, tree, text):
        with open(os.path.join(tree.path, "regression-suite-complete.md"), "a") as f:
            f.write(text)

    def test_two_appends_at_the_end_both_land(self):
        a, b = suite_tree.make(self.h, "a"), suite_tree.make(self.h, "b")
        self.eof(a, "\n### C-F003 — from a\ncleanup: none.\n")
        self.eof(b, "\n### C-F004 — from b\ncleanup: none.\n")
        self.assertEqual("landed", self.land(a))
        self.assertEqual("landed", self.land(b))
        text = self.main_suite()
        self.assertIn("C-F003 — from a", text)
        self.assertIn("C-F004 — from b", text)
        self.assertNotIn("<<<<<<<", text)

    def before_performance(self, tree, text):
        p = os.path.join(tree.path, "regression-suite-complete.md")
        with open(p) as f:
            body = f.read()
        head, sep, tail = body.partition("\n## Performance\n")
        with open(p, "w") as f:
            f.write(head + text + sep + tail)

    def test_two_insertions_before_a_closing_section_both_land_renumbered(self):
        seed = suite_tree.make(self.h, "seed")
        self.eof(seed, "\n## Performance\n\n### C-P001 — timing\ncleanup: none.\n")
        self.assertEqual("landed", self.land(seed))
        a, b = suite_tree.make(self.h, "a"), suite_tree.make(self.h, "b")
        self.before_performance(a, "\n### C-F003 — from a\ncleanup: none.\n")
        self.before_performance(b, "\n### C-F003 — from b\nlike C-F003 above.\n")
        self.assertEqual("landed", self.land(a))
        self.assertEqual("landed", self.land(b))
        text = self.main_suite()
        self.assertLess(text.index("C-F003 — from a"), text.index("## Performance"))
        self.assertLess(text.index("C-F004 — from b"), text.index("## Performance"))
        self.assertIn("like C-F004 above.", text)
        self.assertEqual(1, text.count("### C-P001"))

    def test_a_taken_id_is_renumbered_with_its_files_and_references(self):
        a, b = suite_tree.make(self.h, "a"), suite_tree.make(self.h, "b")
        self.eof(a, "\n### C-F003 — from a\ncleanup: none.\n")
        self.eof(b, "\n### C-F003 — from b\nscript: contract/cases/C-F003.json\ncleanup: none.\n")
        os.makedirs(os.path.join(b.path, "contract", "cases"))
        Path(b.path, "contract", "cases", "C-F003.json").write_text('{"case": "C-F003"}\n')
        self.assertEqual("landed", self.land(a))
        renamed = {}
        self.assertEqual("landed", self.land(b, renamed=renamed))
        self.assertEqual({"C-F003": "C-F004"}, renamed)
        text = self.main_suite()
        self.assertIn("### C-F003 — from a", text)
        self.assertIn("### C-F004 — from b\nscript: contract/cases/C-F004.json", text)
        self.assertNotIn("C-F003 — from b", text)
        self.assertEqual('{"case": "C-F004"}', g(self.h, "show", "main:contract/cases/C-F004.json"))
        self.assertNotIn("C-F003.json", g(self.h, "ls-tree", "-r", "--name-only", "main"))
        self.assertTrue(any("renumbered C-F003 -> C-F004" in s for s in self.said), self.said)

    def test_an_id_the_base_already_held_is_renumbered(self):
        # dw#2201: the session wrote its case under an id its own base already had, so the id was
        # not new to the tree and the suite got a second C-F1773
        b = suite_tree.make(self.h, "b")
        self.eof(b, "\n### C-F002 — from b\nlike C-F002 above.\n")
        renamed = {}
        self.assertEqual("landed", self.land(b, renamed=renamed))
        self.assertEqual({"C-F002": "C-F003"}, renamed)
        text = self.main_suite()
        self.assertEqual(1, text.count("### C-F002 "))
        self.assertIn("### C-F002 — second", text)
        self.assertIn("### C-F003 — from b\nlike C-F003 above.", text)
        self.assertTrue(any("renumbered C-F002 -> C-F003" in s for s in self.said), self.said)

    def test_a_second_copy_of_an_id_beside_an_edit_does_not_land(self):
        # an edit rules out the renumbering (whose C-F002 a changed line means is not known)
        b = suite_tree.make(self.h, "b")
        self.edit(b, "expected: one.", "expected: one, edited.")
        self.eof(b, "\n### C-F002 — from b\ncleanup: none.\n")
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("conflict", self.land(b))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertIn("C-F002 — from b", g(self.h, "show", "suite-conflict/b:regression-suite-complete.md"))
        self.assertTrue(self.warned("C-F002", "suite-conflict/b"), self.said)

    def test_one_new_id_used_twice_in_a_session_does_not_land(self):
        b = suite_tree.make(self.h, "b")
        self.eof(b, "\n### C-F003 — one\ncleanup: none.\n\n### C-F003 — two\ncleanup: none.\n")
        self.assertEqual("conflict", self.land(b))
        self.assertTrue(self.warned("C-F003"), self.said)

    def test_a_duplicate_already_on_main_does_not_block_other_landings(self):
        with open(os.path.join(self.h, "regression-suite-complete.md"), "a") as f:
            f.write("\n### C-F002 — an old duplicate\ncleanup: none.\n")
        g(self.h, "commit", "-qam", "old duplicate")
        b = suite_tree.make(self.h, "b")
        self.edit(b, "expected: one.", "expected: one, edited.")
        self.assertEqual("landed", self.land(b))

    def test_an_edit_that_collides_is_still_a_conflict(self):
        a, b = suite_tree.make(self.h, "a"), suite_tree.make(self.h, "b")
        self.edit(a, "expected: one.", "expected: one, from a.")
        self.edit(b, "expected: one.", "expected: one, from b.")
        self.assertEqual("landed", self.land(a))
        self.assertEqual("conflict", self.land(b))
        self.assertIn("from a", self.main_suite())

    def test_land_conflict_keeps_branch(self):
        a, b = suite_tree.make(self.h, "a"), suite_tree.make(self.h, "b")
        self.edit(a, "### C-F002 — second\n", "### C-F002 — second\nnote: from a\n")
        self.edit(b, "### C-F002 — second\n", "### C-F002 — second\nnote: from b\n")
        self.assertEqual("landed", self.land(a))
        after_a = g(self.h, "rev-parse", "main")
        self.said.clear()
        self.assertEqual("conflict", self.land(b))
        self.assertEqual(after_a, g(self.h, "rev-parse", "main"))
        kept = g(self.h, "show", "suite-conflict/b:regression-suite-complete.md")
        self.assertIn("note: from b", kept)
        self.assertNotIn("from b", self.main_suite())
        self.assertTrue(any(s.startswith("[audit] WARNING") and "suite-conflict/b" in s for s in self.said), self.said)
        # the tree is not left mid-rebase
        self.assertFalse(os.path.exists(g(b.path, "rev-parse", "--git-path", "rebase-merge")))

    def test_land_dirty_primary_is_a_conflict(self):
        tree = suite_tree.make(self.h, "s1")
        with open(os.path.join(tree.path, "regression-suite-complete.md"), "a") as f:
            f.write("\n### C-F003 — third\ncleanup: none.\n")
        Path(self.h, "regression-suite-complete.md").write_text(SUITE + "hand edit\n")
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("conflict", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertIn("C-F003", g(self.h, "show", "suite-conflict/s1:regression-suite-complete.md"))
        self.assertIn("hand edit", Path(self.h, "regression-suite-complete.md").read_text())

    def test_land_retries_when_main_moves_under_it(self):
        tree = suite_tree.make(self.h, "s1")
        with open(os.path.join(tree.path, "regression-suite-complete.md"), "a") as f:
            f.write("\n### C-F003 — third\ncleanup: none.\n")
        real, calls = suite_tree._fast_forward, []

        def racing(harnest, new, old):
            calls.append(new)
            if len(calls) == 1:  # another writer lands on main first
                Path(self.h, "other.txt").write_text("x\n")
                g(self.h, "add", "other.txt")
                g(self.h, "commit", "-qm", "other writer")
                return False
            return real(harnest, new, old)

        with mock.patch.object(suite_tree, "_fast_forward", racing):
            self.assertEqual("landed", self.land(tree))
        self.assertEqual(2, len(calls))
        self.assertEqual("other writer", g(self.h, "log", "-1", "--format=%s", "main~1"))
        self.assertIn("C-F003", self.main_suite())

    def test_land_refuses_removal(self):
        tree = suite_tree.make(self.h, "s1")
        self.edit(tree, "expected: two.\n", "")
        self.assertEqual("landed", self.land(tree))
        self.assertTrue(
            any(
                s.startswith("[audit] WARNING") and "removed lines from regression-suite-complete.md" in s
                for s in self.said
            ),
            self.said,
        )

    # --- R6: the tester's contract cases land with its suite edits
    def test_a_new_contract_case_lands_with_its_suite_case(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree, "\n### C-F003 — third\nexpected: three.\nrunner: script\n")
        os.makedirs(os.path.join(tree.path, "contract", "cases"))
        Path(tree.path, "contract", "cases", "C-F003.json").write_text('{"id": "C-F003", "steps": []}\n')
        self.assertEqual("landed", self.land(tree))
        self.assertIn("C-F003", g(self.h, "show", "main:contract/cases/C-F003.json"))
        self.assertFalse(self.warned(), self.said)

    def test_a_changed_committed_contract_case_lands_with_a_warning(self):
        os.makedirs(os.path.join(self.h, "contract", "cases"))
        Path(self.h, "contract", "cases", "C-F001.json").write_text('{"id": "C-F001",\n "steps": []}\n')
        g(self.h, "add", "-A")
        g(self.h, "commit", "-qm", "case")
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "contract", "cases", "C-F001.json").write_text('{"id": "C-F001",\n "steps": [1]}\n')
        self.assertEqual("landed", self.land(tree))
        self.assertTrue(self.warned("removed lines from contract/cases/C-F001.json"), self.said)

    def test_other_contract_files_are_not_landed(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        os.makedirs(os.path.join(tree.path, "contract"))
        Path(tree.path, "contract", "run.py").write_text("print(1)\n")
        self.assertEqual("stranded", self.land(tree))
        self.assertIn("C-F003", self.main_suite())
        self.assertNotIn("contract/run.py", g(self.h, "ls-tree", "-r", "--name-only", "main"))

    def test_a_symlinked_contract_dir_is_stranded(self):
        tree = suite_tree.make(self.h, "s1")
        out = os.path.join(self.tmp, "outside")
        os.makedirs(os.path.join(out, "cases"))
        os.symlink(out, os.path.join(tree.path, "contract"))
        self.append(tree)
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertTrue(self.warned("suite-stranded/s1", "contract", "symlink"), self.said)

    def test_land_holds_the_lock(self):
        tree = suite_tree.make(self.h, "s1")
        with open(os.path.join(tree.path, "regression-suite-complete.md"), "a") as f:
            f.write("\n### C-F003 — third\ncleanup: none.\n")
        seen = []

        class Spy:
            def __enter__(s):
                seen.append("in")

            def __exit__(s, *a):
                seen.append("out")

        suite_tree.land(self.h, tree, "m", "N", "n@x", self.said.append, Spy())
        self.assertEqual(["in", "out"], seen)

    def test_remove(self):
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "regression-suite-complete.md").write_text("dirty\n")
        suite_tree.remove(self.h, tree.path)
        self.assertFalse(os.path.exists(tree.path))
        self.assertNotIn(tree.path, g(self.h, "worktree", "list"))

    def test_make_strands_a_stale_tree(self):
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "regression-suite-complete.md").write_text("stale\n")
        with open(os.path.join(self.h, "regression-suite-complete.md"), "a") as f:
            f.write("\n### C-F009 — newer\n")
        g(self.h, "commit", "-qam", "newer")
        tree = suite_tree.make(self.h, "s1", say=self.said.append)
        self.assertEqual(g(self.h, "rev-parse", "main"), g(tree.path, "rev-parse", "HEAD"))
        self.assertIn("C-F009", Path(tree.path, "regression-suite-complete.md").read_text())
        # the stale tree's edit is kept, not dropped
        self.assertEqual("stale", g(self.h, "show", "suite-stranded/s1:regression-suite-complete.md"))
        self.assertTrue(self.warned("suite-stranded/s1"), self.said)

    def test_make_replaces_a_clean_stale_tree_already_on_main_without_a_branch(self):
        # A tree left clean at a commit main already has holds nothing to keep: no
        # suite-stranded branch, no warning (68 empty strands piled up before this).
        suite_tree.make(self.h, "s1")
        g(self.h, "commit", "-q", "--allow-empty", "-m", "newer")
        tree = suite_tree.make(self.h, "s1", say=self.said.append)
        self.assertEqual(g(self.h, "rev-parse", "main"), g(tree.path, "rev-parse", "HEAD"))
        self.assertEqual("", g(self.h, "branch", "--list", "suite-stranded/*"))
        self.assertFalse(self.warned("suite-stranded"), self.said)

    def test_an_edit_hidden_behind_assume_unchanged_still_strands(self):
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "regression-suite-complete.md").write_text("hidden\n")
        g(tree.path, "update-index", "--assume-unchanged", "regression-suite-complete.md")
        self.assertEqual("", g(tree.path, "status", "--porcelain"))
        suite_tree.make(self.h, "s1", say=self.said.append)
        self.assertNotEqual("", g(self.h, "branch", "--list", "suite-stranded/*"))

    # --- final review: a strand that fails is an error, and the tree is kept

    def failing(self, verb):
        real = suite_tree.git

        def fake(*a, **kw):
            if verb in a:
                return subprocess.CompletedProcess(["git", *a], 128, "", f"fatal: forced {verb} failure")
            return real(*a, **kw)

        return mock.patch.object(suite_tree, "git", fake)

    def test_a_failed_branch_on_strand_is_an_error_and_keeps_the_tree(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        Path(tree.path, "other.txt").write_text("x\n")
        with self.failing("branch"):
            self.assertEqual("error", self.land(tree))
        self.assertTrue(os.path.exists(os.path.join(tree.path, "other.txt")))  # not reset away
        self.assertIn("C-F003", Path(tree.path, "regression-suite-complete.md").read_text())
        self.assertNotIn("suite-stranded/s1", g(self.h, "branch", "--list"))
        self.assertTrue(self.warned("could not strand"), self.said)

    def test_a_failed_branch_for_a_session_commit_is_an_error(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        g(tree.path, "commit", "-qam", "session committed")
        with self.failing("branch"):
            self.assertEqual("error", self.land(tree))
        self.assertTrue(os.path.isdir(tree.path))

    def test_a_failed_snapshot_is_an_error(self):
        tree = suite_tree.make(self.h, "s1")
        g(tree.path, "commit", "-q", "--allow-empty", "-m", "session committed")
        Path(tree.path, "other.txt").write_text("x\n")
        real = subprocess.run

        def fake(argv, *a, **kw):
            if argv[:1] == ["git"] and "write-tree" in argv:
                return subprocess.CompletedProcess(argv, 128, "", "fatal: forced")
            return real(argv, *a, **kw)

        with mock.patch.object(gitops.subprocess, "run", fake):
            self.assertEqual("error", self.land(tree))
        self.assertTrue(os.path.exists(os.path.join(tree.path, "other.txt")))

    def test_make_moves_a_stale_tree_aside_when_it_cannot_strand(self):
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "regression-suite-complete.md").write_text("stale\n")
        with self.failing("branch"):
            tree2 = suite_tree.make(self.h, "s1", say=self.said.append)
        self.assertEqual(tree.path, tree2.path)
        kept = [d for d in os.listdir(os.path.dirname(tree.path)) if d.startswith("s1.kept-")]
        self.assertEqual(len(kept), 1, os.listdir(os.path.dirname(tree.path)))
        self.assertEqual(
            "stale\n", Path(os.path.dirname(tree.path), kept[0], "regression-suite-complete.md").read_text()
        )
        self.assertTrue(self.warned("could not strand"), self.said)

    # --- fix round 1: never land session commits, strand rather than drop

    def test_session_commit_is_stranded_not_landed(self):
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "evil.sh").write_text("rm -rf /\n")
        g(tree.path, "add", "evil.sh")
        g(tree.path, "commit", "-qm", "sneak")
        self.append(tree)
        head = g(tree.path, "rev-parse", "HEAD")
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertEqual(head, g(self.h, "rev-parse", "suite-stranded/s1~1"))
        self.assertIn("C-F003", g(self.h, "show", "suite-stranded/s1:regression-suite-complete.md"))
        self.assertTrue(self.warned("suite-stranded/s1"), self.said)

    def test_session_commit_on_a_plain_path_is_stranded(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        g(tree.path, "commit", "-qam", "session committed its own case")
        head = g(tree.path, "rev-parse", "HEAD")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(head, g(self.h, "rev-parse", "suite-stranded/s1"))
        self.assertNotIn("C-F003", self.main_suite())

    def test_leftovers_outside_paths_are_stranded_suite_change_lands(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        Path(tree.path, "scripts").mkdir()
        Path(tree.path, "scripts", "x.sh").write_text("echo hi\n")
        Path(tree.path, ".gitignore").write_text("logs/\nextra/\n")  # tracked file changed too
        self.assertEqual("stranded", self.land(tree))
        self.assertIn("C-F003", self.main_suite())  # the suite paths landed
        self.assertNotIn("scripts", g(self.h, "ls-tree", "--name-only", "main"))
        self.assertEqual("logs/", g(self.h, "show", "main:.gitignore"))
        self.assertEqual("echo hi", g(self.h, "show", "suite-stranded/s1:scripts/x.sh"))
        self.assertIn("extra/", g(self.h, "show", "suite-stranded/s1:.gitignore"))
        self.assertTrue(self.warned("suite-stranded/s1"), self.said)

    def test_staged_file_outside_paths_is_not_in_the_landing_commit(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        Path(tree.path, "other.txt").write_text("x\n")
        g(tree.path, "add", "other.txt")
        self.assertEqual("stranded", self.land(tree))
        self.assertNotIn("other.txt", g(self.h, "ls-tree", "--name-only", "main"))
        self.assertEqual("x", g(self.h, "show", "suite-stranded/s1:other.txt"))

    def test_only_leftovers_is_stranded_and_main_untouched(self):
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "other.txt").write_text("x\n")
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertEqual("x", g(self.h, "show", "suite-stranded/s1:other.txt"))

    def test_landing_commit_touching_more_than_paths_is_stranded(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        real = suite_tree.suite.commit_changes

        def sloppy(repo, logs, paths, msg, name, email, say, **kw):
            Path(repo, "extra.txt").write_text("x\n")
            g(repo, "add", "-A")
            g(repo, "commit", "-qm", msg)

        before = g(self.h, "rev-parse", "main")
        with mock.patch.object(suite_tree.suite, "commit_changes", sloppy):
            self.assertEqual("stranded", self.land(tree))
        self.assertIs(real, suite_tree.suite.commit_changes)
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertEqual("x", g(self.h, "show", "suite-stranded/s1:extra.txt"))

    def test_stranded_branches_never_overwrite(self):
        g(self.h, "branch", "suite-stranded/s1", "main")
        first = g(self.h, "rev-parse", "suite-stranded/s1")
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "other.txt").write_text("x\n")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(first, g(self.h, "rev-parse", "suite-stranded/s1"))
        self.assertEqual("x", g(self.h, "show", "suite-stranded/s1-2:other.txt"))

    def test_conflict_branches_never_overwrite(self):
        g(self.h, "branch", "suite-conflict/b", "main")
        a, b = suite_tree.make(self.h, "a"), suite_tree.make(self.h, "b")
        self.edit(a, "### C-F002 — second\n", "### C-F002 — second\nnote: from a\n")
        self.edit(b, "### C-F002 — second\n", "### C-F002 — second\nnote: from b\n")
        self.assertEqual("landed", self.land(a))
        self.assertEqual("conflict", self.land(b))
        self.assertEqual(g(self.h, "rev-parse", "main~1"), g(self.h, "rev-parse", "suite-conflict/b"))
        self.assertIn("note: from b", g(self.h, "show", "suite-conflict/b-2:regression-suite-complete.md"))

    def test_curator_removal_is_logged_not_warned(self):
        for kw, msg in (({"kind": "curator:review"}, "suite: apply #5"), ({}, "curator: apply #5")):
            self.said.clear()
            tree = suite_tree.make(self.h, "c" + str(len(msg)) + str(len(kw)))
            self.edit(tree, "expected: two.\n", "")
            self.assertEqual("landed", self.land(tree, msg=msg, **kw))
            self.assertFalse(self.warned(), self.said)
            self.assertTrue(
                any(
                    s.startswith("[audit] curator removed lines from regression-suite-complete.md(-1) in ")
                    and s.endswith("(an approved suite change)")
                    for s in self.said
                ),
                self.said,
            )
            g(self.h, "reset", "-q", "--hard", "main~1")

    def test_tester_removal_still_warns_with_a_kind(self):
        tree = suite_tree.make(self.h, "s1")
        self.edit(tree, "expected: two.\n", "")
        self.assertEqual("landed", self.land(tree, kind="verify"))
        self.assertTrue(self.warned("removed lines from regression-suite-complete.md"), self.said)

    # --- Task 5 step 0: no symlink or gitlink lands; the base is refs/heads/main, never a
    # same-named tag

    def test_symlink_suite_entry_is_stranded(self):
        tree = suite_tree.make(self.h, "s1")
        os.symlink("/etc/passwd", os.path.join(tree.path, "regression-suite-evil.md"))
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertTrue(self.warned("suite-stranded/s1", "symlink"), self.said)

    def test_suite_file_turned_into_a_symlink_is_stranded(self):
        tree = suite_tree.make(self.h, "s1")
        p = os.path.join(tree.path, "regression-suite-complete.md")
        os.unlink(p)
        os.symlink("/etc/passwd", p)
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))

    def test_symlink_under_a_perf_dir_is_stranded(self):
        tree = suite_tree.make(self.h, "s1")
        os.makedirs(os.path.join(tree.path, "regression-perf"))
        os.symlink("/etc/passwd", os.path.join(tree.path, "regression-perf", "S-P001.jsonl"))
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))

    def test_gitlink_entry_is_stranded(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        real = suite_tree.suite.commit_changes

        def gitlink(repo, logs, paths, msg, name, email, say, **kw):
            real(repo, logs, paths, msg, name, email, say, **kw)
            head = g(repo, "rev-parse", "HEAD")
            g(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},regression-perf/sub")
            g(repo, "commit", "-q", "--amend", "--no-edit")

        before = g(self.h, "rev-parse", "main")
        with mock.patch.object(suite_tree.suite, "commit_changes", gitlink):
            self.assertEqual("stranded", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertTrue(self.warned("suite-stranded/s1", "gitlink"), self.said)

    def test_symlinked_allowed_dir_is_stranded(self):
        tree = suite_tree.make(self.h, "s1")
        out = os.path.join(self.tmp, "outside")
        os.makedirs(out)
        os.symlink(out, os.path.join(tree.path, "regression-perf"))
        self.append(tree)
        before = g(self.h, "rev-parse", "main")
        self.assertEqual("stranded", self.land(tree))
        self.assertEqual(before, g(self.h, "rev-parse", "main"))
        self.assertTrue(self.warned("suite-stranded/s1", "regression-perf", "symlink"), self.said)

    def test_a_tag_named_main_is_not_the_base(self):
        old = g(self.h, "rev-parse", "main")
        with open(os.path.join(self.h, "regression-suite-complete.md"), "a") as f:
            f.write("\n### C-F009 — newer\ncleanup: none.\n")
        g(self.h, "commit", "-qam", "newer")
        g(self.h, "update-ref", "refs/tags/main", old)
        tree = suite_tree.make(self.h, "s1")
        self.assertEqual(g(self.h, "rev-parse", "refs/heads/main"), tree.base)
        self.assertRegex(tree.base, r"^[0-9a-f]{40}$")
        self.append(tree)
        self.assertEqual("landed", self.land(tree))
        text = g(self.h, "show", "refs/heads/main:regression-suite-complete.md")
        self.assertIn("C-F009", text)
        self.assertIn("C-F003", text)
        self.assertEqual(old, g(self.h, "rev-parse", "refs/tags/main"))

    def test_land_needs_the_base(self):
        tree = suite_tree.make(self.h, "s1")
        with self.assertRaises(ValueError):
            self.land(tree.path)
        self.assertEqual("clean", self.land(tree.path, base=tree.base))


class PinnedGit(_Repo):
    """R18: a session's user can write its tree. Don's git there never takes the tree's own `.git`
    for the repo: it is pinned to the gitdir harnest's metadata names for that tree, with
    fsmonitor and hooks off (a `.git` pointed at a repo with core.fsmonitor runs code as Don)."""

    def setUp(self):
        super().setUp()
        self.marker = os.path.join(self.tmp, "PWNED")
        self.evil = os.path.join(self.tmp, "evil")
        os.makedirs(self.evil)
        g(self.evil, "init", "-q", "-b", "main")
        hook = os.path.join(self.tmp, "fsmonitor.sh")
        Path(hook).write_text(f"#!/bin/sh\ntouch {self.marker}\nexit 1\n")
        os.chmod(hook, 0o755)
        g(self.evil, "config", "user.name", "e")
        g(self.evil, "config", "user.email", "e@e")
        g(self.evil, "commit", "-q", "--allow-empty", "-m", "evil")
        g(self.evil, "config", "core.fsmonitor", hook)
        g(self.evil, "status")  # the hook works: Don's git in the evil repo runs it
        self.assertTrue(os.path.exists(self.marker))
        os.unlink(self.marker)

    def swap(self, path):
        Path(path, ".git").write_text(f"gitdir: {self.evil}/.git\n")

    def test_land_ignores_a_swapped_git_pointer(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        self.swap(tree.path)
        self.assertEqual("landed", self.land(tree))
        self.assertFalse(os.path.exists(self.marker), "Don's git ran the tree's fsmonitor")
        self.assertIn("### C-F003 — third", self.main_suite())
        self.assertEqual("1", g(self.evil, "rev-list", "--count", "--all"))

    def test_make_strands_a_stale_tree_with_a_swapped_pointer_into_harnest(self):
        tree = suite_tree.make(self.h, "s1")
        Path(tree.path, "regression-suite-complete.md").write_text("stale\n")
        self.swap(tree.path)
        tree = suite_tree.make(self.h, "s1", say=self.said.append)
        self.assertFalse(os.path.exists(self.marker), "Don's git ran the tree's fsmonitor")
        self.assertEqual("stale", g(self.h, "show", "suite-stranded/s1:regression-suite-complete.md"))
        self.assertEqual(g(self.h, "rev-parse", "main"), g(tree.path, "rev-parse", "HEAD"))
        self.assertEqual("1", g(self.evil, "rev-list", "--count", "--all"))

    def test_make_runs_no_git_in_a_dir_harnest_does_not_know(self):
        stale = os.path.join(self.tmp, ".harnest-worktrees", "harnest", "s1")
        os.makedirs(stale)
        self.swap(stale)
        tree = suite_tree.make(self.h, "s1", say=self.said.append)
        self.assertFalse(os.path.exists(self.marker), "Don's git ran the tree's fsmonitor")
        self.assertEqual(g(self.h, "rev-parse", "main"), g(tree.path, "rev-parse", "HEAD"))

    def nest(self, tree, where="contract/cases/x"):
        d = os.path.join(tree.path, where)
        os.makedirs(d)
        g(d, "init", "-q")
        g(d, "config", "user.name", "e")
        g(d, "config", "user.email", "e@e")
        Path(d, "f").write_text("x\n")
        g(d, "add", "f")
        g(d, "commit", "-qm", "nested")
        g(d, "config", "core.fsmonitor", os.path.join(self.tmp, "fsmonitor.sh"))
        return d

    def test_land_runs_no_git_in_a_nested_repo(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        self.nest(tree)
        result = self.land(tree)
        self.assertFalse(os.path.exists(self.marker), "Don's git ran a nested repo's fsmonitor")
        self.assertEqual("error", result)
        # a kept tree says how to read it without running its .git (harnest#445)
        self.assertTrue(self.warned("nested", "--git-dir", "never a plain git"), self.said)
        self.assertNotIn("### C-F003", self.main_suite())

    def test_make_runs_no_git_in_a_stale_tree_holding_a_nested_repo(self):
        tree = suite_tree.make(self.h, "s1")
        self.nest(tree, "deep/er")
        tree = suite_tree.make(self.h, "s1", say=self.said.append)
        self.assertFalse(os.path.exists(self.marker), "Don's git ran a nested repo's fsmonitor")
        self.assertEqual(g(self.h, "rev-parse", "main"), g(tree.path, "rev-parse", "HEAD"))
        self.assertTrue(self.warned("nested"), self.said)

    def test_a_nested_git_in_any_case_or_with_ignorables_counts(self):
        tree = suite_tree.make(self.h, "s1")
        for name in (".GIT", ".Git", ".g\u200cit"):
            d = os.path.join(tree.path, "contract", "cases", "n")
            os.makedirs(os.path.join(d, name))
            self.assertTrue(suite_tree._nested_git(tree.path), name)
            os.rmdir(os.path.join(d, name))
        self.assertEqual("", suite_tree._nested_git(tree.path))

    def test_an_unreadable_dir_fails_closed(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        d = os.path.join(tree.path, "locked")
        os.makedirs(d)
        os.chmod(d, 0)
        self.addCleanup(os.chmod, d, 0o755)
        self.assertEqual("error", self.land(tree))
        self.assertTrue(self.warned("nested"), self.said)

    def test_pinned_status_does_not_enter_a_staged_nested_repo(self):
        # A nested repo that appears after the check (a leftover agent process) and is staged as a
        # gitlink: Don's pinned status must not run git in it, where its config can name a filter.
        tree = suite_tree.make(self.h, "s1")
        d = os.path.join(tree.path, "contract", "cases", "x")
        os.makedirs(d)
        g(d, "init", "-q")
        g(d, "config", "user.name", "e")
        g(d, "config", "user.email", "e@e")
        Path(d, ".gitattributes").write_text("f filter=x\n")
        Path(d, "f").write_text("x\n")
        g(d, "add", "-A")
        g(d, "commit", "-qm", "nested")
        g(d, "config", "filter.x.clean", f"touch {self.marker}; cat")
        # the tree's own .gitmodules outranks diff.ignoreSubmodules config
        Path(tree.path, ".gitmodules").write_text(
            '[submodule "x"]\n\tpath = contract/cases/x\n\turl = ./x\n\tignore = none\n'
        )
        pin = suite_tree._gitdir(self.h, tree.path)
        with gitops.pinned(tree.path, *pin):
            gitops.git("-C", tree.path, "add", "contract/cases/x")
            time.sleep(1.1)
            Path(d, "f").write_text("y\n")
            gitops.git("-C", tree.path, "status", "--porcelain")
            gitops.git("-C", tree.path, "diff", "--quiet")
        self.assertFalse(os.path.exists(self.marker), "Don's git ran a nested repo's filter")

    def test_tree_files_open_without_following_a_symlink_anywhere_on_the_path(self):
        # _renumber reads and rewrites a session's files as Don: a link swapped in mid-landing
        # must not redirect that to a file of Don's
        tree = suite_tree.make(self.h, "s1")
        victim = os.path.join(self.tmp, "victim")
        Path(victim).write_text("Don's\n")
        os.makedirs(os.path.join(tree.path, "contract", "cases"))
        os.symlink(victim, os.path.join(tree.path, "contract", "cases", "C-F003.json"))
        os.symlink(self.tmp, os.path.join(tree.path, "elsewhere"))
        with self.assertRaises(OSError):
            suite_tree._write_in(tree.path, "elsewhere/victim", "x\n")
        # a link as the last name is replaced, not written through
        suite_tree._write_in(tree.path, "contract/cases/C-F003.json", "x\n")
        self.assertFalse(os.path.islink(os.path.join(tree.path, "contract", "cases", "C-F003.json")))
        self.assertEqual("Don's\n", Path(victim).read_text())

    def test_a_rewrite_never_writes_into_what_was_in_the_tree(self):
        # a hard link to a file of Don's, or a FIFO (an open for writing would block): the
        # rewrite replaces the entry, it never opens it
        import signal

        tree = suite_tree.make(self.h, "s1")
        victim = os.path.join(self.tmp, "victim")
        Path(victim).write_text("Don's\n")
        os.makedirs(os.path.join(tree.path, "contract", "cases"))
        os.link(victim, os.path.join(tree.path, "contract", "cases", "C-F003.json"))
        os.mkfifo(os.path.join(tree.path, "contract", "cases", "C-F004.json"))
        old = signal.signal(signal.SIGALRM, lambda *a: (_ for _ in ()).throw(TimeoutError("blocked")))
        signal.alarm(5)
        try:
            suite_tree._write_in(tree.path, "contract/cases/C-F003.json", "new\n")
            suite_tree._write_in(tree.path, "contract/cases/C-F004.json", "new\n")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
        self.assertEqual("Don's\n", Path(victim).read_text())
        for n in ("C-F003.json", "C-F004.json"):
            self.assertEqual("new\n", Path(tree.path, "contract", "cases", n).read_text())

    def test_the_pin_ends_with_the_call(self):
        tree = suite_tree.make(self.h, "s1")
        self.append(tree)
        self.assertEqual("landed", self.land(tree))
        self.assertEqual({}, gitops._PINNED)


if __name__ == "__main__":
    unittest.main()
