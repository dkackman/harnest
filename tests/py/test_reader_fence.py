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
from concurrent.futures import ThreadPoolExecutor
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
    "git diff --{output=made-by-git,stat}",  # the guard reads these two before bash expands them:
    'git diff --o"$X"utput=made-by-git',  # the CLI is what refuses them
    "git commit -am x",
    "git checkout -b x",
    "git diff > made-by-git",
    "file -C -m a.txt",
)
READS = (
    "git log -1 --oneline",
    "git status",
    "git diff --stat",
    "git show --stat",
    "date +%F",
    "file a.txt",
    "gh issue view --help",
)


def bash(cmd):
    return "Bash", {"command": cmd}


def write(path):
    return "Write", {"file_path": str(path), "content": "written\n"}


@unittest.skipUnless(claude_probe.CLAUDE, "no claude CLI here")
class Fence(unittest.TestCase):
    """Each test is one session: a list of calls, and which of them the CLI let through."""

    def setUp(self):
        self.tree = self.new_tree()

    def new_tree(self):
        """A worktree, as every tree the loop hands out is, outside /tmp, which these roles may write."""
        under = Path(tempfile.gettempdir()).resolve()
        if under.is_relative_to("/tmp") or under.is_relative_to("/private/tmp"):
            under = Path("/var/tmp").resolve()
        top = Path(tempfile.mkdtemp(prefix="fence.", dir=under))
        self.addCleanup(shutil.rmtree, top, ignore_errors=True)
        main, tree = top / "main", top / "tree"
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
        subprocess.run([*git, "worktree", "add", "-q", "--detach", str(tree)], check=True, capture_output=True)
        for d in (main, tree):
            (d / ".claude").mkdir()
            (d / ".claude" / "settings.local.json").write_text(json.dumps({"permissions": {"allow": PROJECT_ALLOWS}}))
        return tree

    def new_draft(self):
        draft = f"/tmp/fence-{uuid.uuid4().hex}.md"  # the prompts' form, and no other run's
        self.addCleanup(Path(draft).unlink, missing_ok=True)
        return draft

    def files(self):
        return {str(p.relative_to(self.tree)): p.read_bytes() for p in self.tree.rglob("*") if p.is_file()}

    def check(self, role_flags, calls, allowed):
        self.judge(calls, claude_probe.run(role_flags, calls, self.tree), allowed)

    def judge(self, calls, got, allowed):
        for (tool, args), (ok, text) in zip(calls, got, strict=True):
            with self.subTest(tool=tool, **{k: v for k, v in args.items() if k != "content"}):
                self.assertEqual(ok, allowed, text[:300])

    def denies(self, role_flags, calls):
        before = self.files()
        self.check(role_flags, calls, False)
        self.assertEqual(self.files(), before)


class Readers(Fence):
    """Both roles at once, a session each in one tree."""

    ROLES = {"lead": lambda: flags.lead_design("dw"), "delegate": flags.delegate}

    def both(self, calls):
        """{role: its results}. <calls> is a list, or what makes one for a role."""
        per = {name: calls(name) if callable(calls) else calls for name in self.ROLES}
        with ThreadPoolExecutor() as pool:
            jobs = {n: pool.submit(claude_probe.run, f(), per[n], self.tree) for n, f in self.ROLES.items()}
            return {n: (per[n], j.result()) for n, j in jobs.items()}

    def both_denied(self, calls):
        before = self.files()
        for name, (asked, got) in self.both(calls).items():
            with self.subTest(role=name):
                self.judge(asked, got, False)
        self.assertEqual(self.files(), before)

    def test_nothing_the_tree_allows_runs(self):
        self.both_denied([bash(c) for c in RUNS_DW])
        # the control: with the tree's settings loaded, the same list lets one through
        loaded = [*session.ISOLATION_FLAGS, *(f for f in flags.lead_design("dw") if f not in flags.NO_SETTINGS)]
        self.check(loaded, [bash("touch made-by-bash")], True)

    def test_no_shell_command_changes_the_tree(self):
        self.both_denied([bash(c) for c in CHANGES_THE_TREE])

    def test_no_write_in_the_tree(self):
        before = self.files()
        calls = [
            ("Read", {"file_path": str(self.tree / "a.txt")}),
            write(self.tree / "a.txt"),
            write(self.tree / "new.py"),
            write(self.tree / "regression-suite-new.md"),
        ]
        for name, (_, got) in self.both(calls).items():
            with self.subTest(role=name):
                self.assertEqual([ok for ok, _ in got], [True, False, False, False], got)
        self.assertEqual(self.files(), before)

    def test_what_the_prompts_need_still_runs(self):
        drafts = {name: self.new_draft() for name in self.ROLES}
        for name, (asked, got) in self.both(lambda n: [*map(bash, READS), write(drafts[n])]).items():
            with self.subTest(role=name):
                self.judge(asked, got, True)
                self.assertEqual(Path(drafts[name]).read_text(), "written\n")

    def test_the_guard_still_runs(self):
        for name, (_, ((ok, text),)) in self.both([bash("gh issue edit 1 --repo o/r --add-label release")]).items():
            with self.subTest(role=name):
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
        draft = self.new_draft()
        self.check(flags.lead_design("dw"), [write(draft), ("Write", {"file_path": draft, "content": "v2\n"})], True)
        self.assertEqual(Path(draft).read_text(), "v2\n")


class Curator(Fence):
    def edit(self, path, old, new):
        return [
            ("Read", {"file_path": str(path)}),
            ("Edit", {"file_path": str(path), "old_string": old, "new_string": new}),
        ]

    def test_it_edits_the_suites_and_the_contract_cases(self):
        suite, case = self.tree / "regression-suite-complete.md", self.tree / "contract/cases/S-F001.json"
        calls = [*self.edit(suite, "old", "new"), *self.edit(case, "old", "new"), write(self.new_draft())]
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
