"""harness/passes/lead.py and curator.py held to what the bash passes did (R17 plan 2).

python3 -m unittest tests.py.test_passes_lead -v
"""

import json
import os
import re
import subprocess
import unittest

from tests.py.passes_parity import ALL, Parity, needs_agents
from tests.py.test_passes_code import OWNER, REPO, R, c, issue

PLAN = "<!-- harnest:plan v2 -->\n# The plan\n\nstage 1: `x`"
BASE = "ab" * 20


class Lead(Parity):
    NOT_LOGGED = re.compile(r"^=== .* feature run ")  # one item is one issue: the start line says it
    NEW_ENV = ("HARNEST_SESSION_KIND=",)  # R20: test_the_guard_lets_it_file_a_ui_review reads it

    def setUp(self):
        super().setUp()
        self.env.update(HARNEST_LEAD_TREE=str(self.t / "plugin"), LEAD_DESIGN_IN_LOOP=None)

    def idea(self, *labels, comments=()):
        return [issue(30, ["feature", "owner:lead", *labels], comments)]

    def test_the_guard_lets_it_file_a_ui_review(self):
        # the guard, told what the pass really tells its session
        self.NEW_ENV = ()
        for kind, board in (("design", self.idea()), ("decompose", self.approved())):
            got = self.one(["python3", "-m", "harness.passes.lead", f"lead:{kind}", "30"], board, {}, {})
            env = dict(ln.split("=", 1) for ln in got["sessions"][0]["env"] if "=" in ln)
            self.assertEqual(env["HARNEST_SESSION_KIND"], kind)
            for label, code in (("ui-review", 0), ("arch-review", 2)):
                cmd = f"gh issue create --repo o/r --title x --body y --label feature --label {label}"
                p = subprocess.run(
                    ["python3", str(REPO / "agent-settings/hooks/guard.py"), "lead"],
                    input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(self.t)}),
                    capture_output=True, text=True, env={**self.proc_env(), **env},
                )  # fmt: skip
                self.assertEqual(p.returncode, code, p.stderr)

    def approved(self):
        return self.idea("status:plan-approved", comments=[c(OWNER, PLAN), c("stranger", PLAN + "!")])

    def lead(self, kind, board, **kw):
        return self.same("lead", f"lead:{kind}", 30, board, **kw)

    def test_design(self):
        got = self.lead("design", self.idea())
        s = got["sessions"][0]
        self.assertIn("a DESIGN session for issue #30 only", s["argv"][1])
        self.assertIn("because: no approved plan.", s["argv"][1])
        self.assertTrue(s["cwd"].strip().endswith("/plugin"))
        # no server is its own, so the guard holds it to none
        self.assertFalse([ln for ln in s["env"] if ln.startswith(("HARNEST_TARGET", "HARNEST_ROLE"))])
        self.assertFalse(list((self.h / "logs").glob(".lead-session.*")))

    def test_a_redesign_shows_the_plan(self):
        got = self.lead("design", self.idea(comments=[c(OWNER, PLAN)]))
        self.assertIn(
            "## The current plan, in full (comment headed <!-- harnest:plan -->)", got["sessions"][0]["argv"][1]
        )

    def test_decompose(self):
        got = self.lead("decompose", self.approved())
        argv = got["sessions"][0]["argv"]
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "4")
        self.assertIn("lead:decompose", got["left"]["progress.tsv"])

    @needs_agents
    def test_design_at_all_runs_as_the_code_agent(self):
        got = self.lead("design", self.idea(comments=[c(OWNER, PLAN)]), **ALL)
        self.assertEqual(got["users"], ["harnest-agent"])

    def test_off(self):
        self.lead("design", self.idea(), sessions=0, LEAD_DESIGN_IN_LOOP="0")
        got = self.lead("design", self.idea(), sessions=0, HARNEST_DW_FROZEN="1")
        self.assertIn("stabilization freeze", " ".join(got["log"]))
        self.lead("design", self.approved(), sessions=0)

    def test_a_freeze_the_driver_has_not_seen_yet(self):
        seed = self.t / "seed"
        (seed / "docs" / "stabilization").mkdir(parents=True)
        (seed / "docs" / "stabilization" / "FREEZE").write_text("on\n")
        self.genv_run("git", "-C", str(seed), "add", "-A")
        self.genv_run("git", "-C", str(seed), "commit", "-qm", "freeze")
        self.genv_run("git", "-C", str(seed), "push", "-q", "origin", "HEAD:develop")
        got = self.lead("design", self.idea(), sessions=0, HARNEST_DW_FROZEN="0")
        self.assertIn("no design or decompose", " ".join(got["log"]))

    def test_another_servers_loop(self):
        off = {"DW_TARGET": "mini-ai", "SHARED_PASSES": "0"}
        got = self.lead("design", self.idea(), sessions=0, **off)
        self.assertIn("nothing claimed here", " ".join(got["log"]))
        got = self.one(
            ["python3", "-m", "harness.passes.lead", "lead:design", "30"], self.idea("target:mini-ai"), {}, off
        )
        self.assertEqual((got["exit"], len(got["sessions"])), (0, 1))

    def held(self, owner):
        """The pass with logs/.lead-session.30 already there."""
        argv = ["sh", "-c", 'mkdir logs/.lead-session.30; [ -z "$1" ] || echo "$1" > logs/.lead-session.30/owner; shift; exec "$@"', "-", owner]  # fmt: skip

        def run(*cmd):
            got = self.one([*argv, *cmd, "lead:design", "30"], self.idea(), {}, {})
            return got["exit"], len(got["sessions"]), got["log"], (self.h / "logs" / ".lead-session.30").exists()

        got = run("python3", "-m", "harness.passes.lead")
        want = self.recorded(lambda: got)
        self.assertEqual(self.steady(got), want)
        return got

    def test_one_lead_session_an_issue(self):
        code, sessions, log, there = self.held(f"{os.getpid()} mini-ai")
        self.assertEqual((code, sessions, there), (0, 0, True))
        self.assertIn("the mini-ai loop's lead session is on it", " ".join(log))
        self.assertEqual(self.held("")[1], 0)  # just made: its owner is about to be written
        self.assertEqual(self.held("999999 lem")[1::2], (1, False))  # its driver is gone

    def test_an_issue_that_moved_on_before_its_session(self):
        moved = (
            "import sys; from harness.passes import common, lead; "
            "common.still_ready = lambda *a: False; sys.exit(lead.main(sys.argv[1:]))"
        )
        got = self.one(["python3", "-c", moved, "lead:design", "30"], self.idea(), {}, {})
        self.assertEqual((got["exit"], got["sessions"]), (0, []))
        self.assertIn("no longer ready, skipping", " ".join(got["log"]))
        self.assertFalse(list((self.h / "logs").glob(".lead-session.*")))

    def test_no_lead_tree(self):
        got = self.one(
            ["python3", "-m", "harness.passes.lead", "lead:design", "30"], self.idea(), {}, {"HARNEST_LEAD_TREE": ""}
        )
        self.assertEqual((got["exit"], got["sessions"]), (1, []))


class Curator(Parity):
    def setUp(self):
        super().setUp()
        tree = self.t / "tree"
        tree.mkdir()
        self.env.update(HARNEST_SESSION_TREE=str(tree), HARNEST_SESSION_BASE=BASE)

    def curate(self, *labels, do="", **kw):
        (self.t / "do").write_text(f'export FAKE_GH_BOARD={self.board}; gh() {{ {self.t}/bin/gh "$@"; }}\n{do}\n')
        req = issue(5, ["suite", *labels], title="suite: drop S-F001", **kw.pop("issue", {}))
        return self.same("curator", "curator", 5, {R: kw.pop("dw", []), "h/r": [req]}, **kw)

    def note(self, got):
        return json.loads(next(v for k, v in got["left"].items() if k.endswith(".land")))

    def test_what_the_ruling_left_names_the_landing(self):
        for do, msg, kind in (
            ("gh issue close 5 --repo h/r --reason completed >/dev/null", "curator: applied h/r#5", "curator:review"),
            ("gh issue edit 5 --repo h/r --add-label owner:don >/dev/null", "curator: applied h/r#5 in part", "curator:review"),
            ("gh issue close 5 --repo h/r --reason 'not planned' >/dev/null", "suite: curator session on h/r#5", ""),
            ("", "suite: curator session on h/r#5", ""),
        ):  # fmt: skip
            note = self.note(self.curate(do=do))
            self.assertEqual((note["msg"], note["kind"], note["name"]), (msg, kind, "Claude (claude-fake)"), do)

    def test_the_session(self):
        s = self.curate("status:needs-approval")["sessions"][0]
        self.assertTrue(s["cwd"].strip().endswith("/tree"))
        self.assertIn(f"HARNEST_SESSION_BASE={BASE}", s["env"])
        self.assertIn("HARNEST_ISSUE=", s["env"])  # its request is on this repo, not the ticket repo

    @needs_agents
    def test_at_all(self):
        got = self.curate(do="gh issue close 5 --repo h/r --reason completed >/dev/null", **ALL)
        self.assertEqual(got["users"], ["harnest-agent"])
        self.assertEqual(self.note(got)["kind"], "curator:review")

    def test_not_its_turn(self):
        self.curate("owner:don", sessions=0)
        self.curate(issue={"author": {"login": "stranger"}}, sessions=0)
        got = self.curate(dw=[issue(50, ["release", "owner:don"], title="Release 0.9.0")], sessions=0)
        self.assertIn("held: release freeze #50", " ".join(got["log"]))
        self.curate(sessions=0, DW_TARGET="mini-ai", SHARED_PASSES="0")


if __name__ == "__main__":
    unittest.main()
