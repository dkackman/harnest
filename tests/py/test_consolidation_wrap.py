"""lib/consolidation.py run --wrap: a prefix before both subprocess argvs (R18 stage 2)."""

import importlib.util
import subprocess
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "consolidation", Path(__file__).resolve().parents[2] / "lib/consolidation.py"
)
consolidation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(consolidation)


class Wrap(unittest.TestCase):
    def test_wrap_prefixes_the_report_and_the_rev_parse(self):
        calls = []

        def fake(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1, "", "boom")

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "scripts").mkdir()
            (Path(d) / consolidation.REPORT).write_text("")
            a = Namespace(
                tree=d, python="py", state=str(Path(d) / "s.json"), repo="o/r", every_days=7, max=3, wrap=["echo", "X"]
            )
            with mock.patch.object(subprocess, "run", fake):
                consolidation.run(a)
                self.assertEqual(calls[0], ["echo", "X", "py", consolidation.REPORT, "HEAD=HEAD"])
                # a good report reaches the rev-parse
                good = "#### Change coupling at HEAD (commits since 2026-08-01)\n\n| Shared commits | Degree % | File | File |\n| --- | --- | --- | --- |\n| 9 | 50 | a.py | b.py |\n"

                def fake2(argv, **kw):
                    calls.append(argv)
                    return subprocess.CompletedProcess(argv, 0, good, "")

                calls.clear()
                Path(a.state).unlink()
                with mock.patch.object(subprocess, "run", fake2), mock.patch("builtins.print"):
                    consolidation.run(a)
            self.assertEqual(calls[1], ["echo", "X", "git", "-C", d, "rev-parse", "HEAD"])

    def test_no_wrap_is_unchanged(self):
        calls = []

        def fake(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1, "", "boom")

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "scripts").mkdir()
            (Path(d) / consolidation.REPORT).write_text("")
            a = Namespace(tree=d, python="py", state=str(Path(d) / "s.json"), repo="o/r", every_days=7, max=3, wrap=[])
            with mock.patch.object(subprocess, "run", fake):
                consolidation.run(a)
        self.assertEqual(calls[0], ["py", consolidation.REPORT, "HEAD=HEAD"])


class RealParser(unittest.TestCase):
    """The exact argv run-loop.sh's consolidation_pass passes at AGENT_USERS=all, through argparse."""

    def test_the_wrap_run_loop_passes_survives_argparse_and_reaches_the_clone_runner(self):
        from harness import agent_clone

        p = consolidation.build_parser()
        a = p.parse_args(
            "run --tree /t --python py --state /s --repo o/r --wrap python3 -m harness.agent_clone run /t".split()
        )
        self.assertEqual(a.wrap, ["python3", "-m", "harness.agent_clone", "run", "/t"])
        # the report's argv is appended: agent_clone.main takes it with or without `--`
        ran = []
        for extra in ([], ["--"]):
            with mock.patch.object(agent_clone, "run_bytes") as r:
                r.return_value = subprocess.CompletedProcess([], 0, b"", b"")
                agent_clone.main(["run", "/t", *extra, "py", "scripts/x.py", "HEAD=HEAD"])
                ran.append(r.call_args)
        for c in ran:
            self.assertEqual(c.args[0], ["py", "scripts/x.py", "HEAD=HEAD"])
            self.assertEqual(c.kwargs["cwd"], "/t")


if __name__ == "__main__":
    unittest.main()
