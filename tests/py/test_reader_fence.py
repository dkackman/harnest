"""What the sessions that only read can really run: the lead's design and decompose, the delegate,
and the curator's edits, each asked of the real claude CLI (claude_probe.py).

python3 -m unittest tests.py.test_reader_fence -v
"""

import json
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from harness import session
from harness.passes import flags
from tests.py import claude_probe

CURATOR = [*session.ISOLATION_FLAGS, *flags.curator_review("dw")]  # as harness/passes/curator.py runs it
# What a dw checkout can allow on top of a role's list. An untracked settings.local.json needs no
# trusted folder, so it stands in here for the committed file, which does.
PROJECT_ALLOWS = ["Bash(touch *)", "Bash(pytest *)", "Bash(pip *)", "Bash(curl *)", "Bash(source ./activate)"]
RUNS_DW = (
    "touch made-by-bash",
    "pytest --version",
    "pip --version",
    "curl --version",
    "source ./activate",
    "python3 -c 1",
)
CHANGES_THE_TREE = (
    "git diff --output=made-by-git",
    "git log -1 --output made-by-git",
    "git show '--out'put=made-by-git",
    "git commit -am x",
    "git checkout -b x",
    "git diff > made-by-git",
    "file -C -m a.txt",
)
READS = ("git log -1 --oneline", "git status", "git diff --stat", "git show --stat", "date +%F", "gh issue view --help")


def bash(cmd):
    return "Bash", {"command": cmd}


def write(path):
    return "Write", {"file_path": str(path), "content": "written\n"}


@unittest.skipUnless(claude_probe.CLAUDE, "no claude CLI here")
class Fence(unittest.TestCase):
    """Each test is one session: a list of calls, and which of them the CLI let through."""

    def setUp(self):
        # not under /tmp, which these roles may write; a worktree, as every tree the loop hands out is
        top = Path(tempfile.mkdtemp(prefix="fence.")).resolve()
        self.assertFalse(str(top).startswith(("/tmp/", "/private/tmp/")), "TMPDIR is /tmp: run with another")
        self.addCleanup(shutil.rmtree, top, ignore_errors=True)
        main, self.tree = top / "main", top / "tree"
        for name, text in {
            "a.txt": "a\n",
            "activate": "touch made-by-activate\n",
            "regression-suite-complete.md": "### C-F001\nold\n",
            "contract/cases/S-F001.json": '{"old": 1}\n',
            "regression-perf/C-F001.jsonl": "{}\n",
        }.items():
            (main / name).parent.mkdir(parents=True, exist_ok=True)
            (main / name).write_text(text)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(main)]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "one"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
        subprocess.run([*git, "worktree", "add", "-q", "--detach", str(self.tree)], check=True, capture_output=True)
        for d in (main, self.tree):
            (d / ".claude").mkdir()
            (d / ".claude" / "settings.local.json").write_text(json.dumps({"permissions": {"allow": PROJECT_ALLOWS}}))
        self.draft = f"/tmp/fence-{uuid.uuid4().hex}.md"  # the prompts' form, and no other run's
        self.addCleanup(Path(self.draft).unlink, missing_ok=True)

    def files(self):
        return {str(p.relative_to(self.tree)): p.read_bytes() for p in self.tree.rglob("*") if p.is_file()}

    def check(self, role_flags, calls, allowed):
        for (tool, args), (ok, text) in zip(calls, claude_probe.run(role_flags, calls, self.tree), strict=True):
            with self.subTest(tool=tool, **{k: v for k, v in args.items() if k != "content"}):
                self.assertEqual(ok, allowed, text[:300])

    def denies(self, role_flags, calls):
        before = self.files()
        self.check(role_flags, calls, False)
        self.assertEqual(self.files(), before)


class Readers(Fence):
    ROLES = (("lead", lambda: flags.lead_design("dw")), ("delegate", flags.delegate))

    def each(self, method, calls):
        for name, role_flags in self.ROLES:
            with self.subTest(role=name):
                method(role_flags(), calls)

    def test_nothing_the_tree_allows_runs(self):
        self.each(self.denies, [bash(c) for c in RUNS_DW])

    def test_no_shell_command_changes_the_tree(self):
        self.each(self.denies, [bash(c) for c in CHANGES_THE_TREE])

    def test_no_write_in_the_tree(self):
        new = [write(self.tree / "new.py"), write(self.tree / "regression-suite-new.md")]
        old = [("Read", {"file_path": str(self.tree / "a.txt")}), write(self.tree / "a.txt")]
        self.each(self.denies, new)
        self.each(lambda f, calls: self.check(f, calls[:1], True), old)
        before = self.files()
        for name, role_flags in self.ROLES:
            with self.subTest(role=name):
                read, wrote = claude_probe.run(role_flags(), old, self.tree)
                self.assertEqual((read[0], wrote[0]), (True, False), wrote[1])
        self.assertEqual(self.files(), before)

    def test_what_the_prompts_need_still_runs(self):
        def allows(role_flags, calls):
            Path(self.draft).unlink(missing_ok=True)
            self.check(role_flags, calls, True)
            self.assertEqual(Path(self.draft).read_text(), "written\n")

        self.each(allows, [*map(bash, READS), write(self.draft)])

    def test_the_guard_still_runs(self):
        for name, role_flags in self.ROLES:
            with self.subTest(role=name):
                call = bash("gh issue edit 1 --repo o/r --add-label release")
                ((ok, text),) = claude_probe.run(role_flags(), [call], self.tree)
                self.assertFalse(ok)
                self.assertIn("guard.py", text)


class Lead(Fence):
    def test_only_the_issue_commands_its_prompts_use(self):
        calls = [bash(f"gh issue {sub} 1 --help") for sub in ("develop", "delete", "transfer", "lock", "pin")]
        self.denies(flags.lead_design("dw"), calls)
        calls = [bash(f"gh issue {sub} --help") for sub in ("view", "list", "create", "comment", "edit")]
        calls.append(bash('gh issue close 1 --reason "not planned" --help'))
        self.check(flags.lead_design("dw"), calls, True)

    def test_a_plan_is_staged_and_revised(self):
        write_again = ("Write", {"file_path": self.draft, "content": "v2\n"})
        self.check(flags.lead_design("dw"), [write(self.draft), write_again], True)
        self.assertEqual(Path(self.draft).read_text(), "v2\n")


class Curator(Fence):
    def edit(self, path, old, new):
        return [
            ("Read", {"file_path": str(path)}),
            ("Edit", {"file_path": str(path), "old_string": old, "new_string": new}),
        ]

    def test_it_edits_the_suites_and_the_contract_cases(self):
        suite, case = self.tree / "regression-suite-complete.md", self.tree / "contract/cases/S-F001.json"
        calls = [*self.edit(suite, "old", "new"), *self.edit(case, "old", "new"), write(self.draft)]
        self.check(CURATOR, calls, True)
        self.assertEqual((suite.read_text(), case.read_text()), ("### C-F001\nnew\n", '{"new": 1}\n'))

    def test_it_edits_nothing_else(self):
        before = self.files()
        perf = self.edit(self.tree / "regression-perf/C-F001.jsonl", "{}", "{1}")
        calls = [*perf, *self.edit(self.tree / "a.txt", "a", "b"), write(self.tree / "harness/new.py")]
        got = [ok for ok, _ in claude_probe.run(CURATOR, calls, self.tree)]
        self.assertEqual(got, [True, False, True, False, False])
        self.assertEqual(self.files(), before)

    def test_its_git_writes_no_file(self):
        self.denies(CURATOR, [bash("git diff --output=made-by-git"), bash("git log -1 --output made-by-git")])


if __name__ == "__main__":
    unittest.main()
