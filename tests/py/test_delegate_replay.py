"""harness/delegate_replay.py: R19's replay cases (no network)."""

import importlib.util
import io
import json
import os
import signal
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from harness import agent_user
from harness import delegate_replay as dr

_SPEC = importlib.util.spec_from_file_location(
    "delegate_replay_script", Path(__file__).resolve().parents[2] / "scripts" / "delegate-replay.py"
)
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)


def c(body, t, who="dkackman"):
    return {"author": {"login": who}, "createdAt": t, "body": body}


ISSUE = {
    "number": 7,
    "title": "t7",
    "body": "the plan",
    "comments": [
        c("**Decision for Don:** build it?", "2026-11-01T10:00:00Z"),
        c("**Ruling (Don, 2026-11-01): approved at the defaults.**", "2026-11-01T11:00:00Z"),
        c("<!-- harnest:decomposed v1 --> stages", "2026-11-01T12:00:00Z"),
        c("**Ruling on plan v2 (delegate for Don, 2026-11-02): approved.**", "2026-11-02T10:00:00Z"),
        c("Don's ruling: **hand back**.", "2026-11-03T10:00:00Z"),
    ],
}

EVENTS = [
    {"__typename": "LabeledEvent", "createdAt": "2026-11-01T09:00:00Z", "label": {"name": "owner:lead"}},
    {"__typename": "UnlabeledEvent", "createdAt": "2026-11-01T10:00:00Z", "label": {"name": "owner:lead"}},
    {"__typename": "LabeledEvent", "createdAt": "2026-11-01T10:00:00Z", "label": {"name": "owner:don"}},
    {"__typename": "LabeledEvent", "createdAt": "2026-11-01T10:00:01Z", "label": {"name": "status:plan-review"}},
    {"__typename": "UnlabeledEvent", "createdAt": "2026-11-01T11:00:00Z", "label": {"name": "owner:don"}},
    {"__typename": "LabeledEvent", "createdAt": "2026-11-01T11:00:00Z", "label": {"name": "status:plan-approved"}},
]


class RulingTest(unittest.TestCase):
    def test_finds_dons_rulings_not_the_delegates(self):
        self.assertEqual(dr.rulings(ISSUE), [1, 4])

    def test_ruling_shapes(self):
        for body in (
            "**Don's ruling (2026-11-17): approve.**",
            "Ruling: option 2.",
            "Approved, all four items",
            "**Don approved (2026-11-16, in session):**",
            "**Ruling carried out:** x",
        ):
            self.assertTrue(dr.is_ruling(body), body)
        for body in ("<!-- harnest:specced v1 -->", "Close-out of #1577", "**Decision for Don:** x"):
            self.assertFalse(dr.is_ruling(body), body)

    def test_overnight_delegation_is_not_dons(self):
        self.assertTrue(dr.is_delegated("Ruling (for Don, under his overnight delegation): the default."))
        self.assertTrue(
            dr.is_delegated(
                "**Ruling: retarget to lem (the default).** x\n\n— ruled by the lead session under Don's delegation"
            )
        )
        self.assertFalse(dr.is_delegated("**Don's ruling: the default.** This ruling approves it."))


class CutTest(unittest.TestCase):
    def test_the_case_holds_nothing_from_the_ruling_on(self):
        case = dr.cut(ISSUE, 1, EVENTS, "dkackman/diffusers-workflow", "abc123")
        self.assertEqual([x["body"][:10] for x in case["comments"]], ["**Decision"])
        self.assertEqual(case["asked_before"], "2026-11-01T11:00:00Z")
        self.assertEqual(case["id"], "diffusers-workflow-7-1")
        self.assertNotIn("approved at the defaults", repr(case))

    def test_labels_are_as_of_the_ask(self):
        case = dr.cut(ISSUE, 1, EVENTS, "dkackman/diffusers-workflow", None)
        self.assertEqual(case["labels"], ["owner:don", "status:plan-review"])

    def test_a_plan_that_already_holds_the_ruling_is_leaked(self):
        self.assertFalse(dr.cut(ISSUE, 1, EVENTS, "dkackman/diffusers-workflow", None)["leaked"])
        folded = dict(
            ISSUE,
            comments=[c("**Q1** [scope] x. **Ruled: otherwise.**", "2026-11-01T10:00:00Z")] + ISSUE["comments"][1:],
        )
        self.assertTrue(dr.cut(folded, 1, EVENTS, "dkackman/diffusers-workflow", None)["leaked"])

    def test_a_comment_edited_after_the_ruling_is_leaked(self):
        edits = {"2026-11-01T10:00:00Z": "2026-11-01T11:30:00Z"}  # the ask, edited after the ruling
        self.assertTrue(dr.cut(ISSUE, 1, EVENTS, "dkackman/diffusers-workflow", None, edits)["leaked"])
        early = {"2026-11-01T10:00:00Z": "2026-11-01T10:30:00Z"}
        self.assertFalse(dr.cut(ISSUE, 1, EVENTS, "dkackman/diffusers-workflow", None, early)["leaked"])

    def test_answer_is_the_ruling(self):
        self.assertEqual(dr.answer(ISSUE, 4)["first_line"], "Don's ruling: **hand back**.")


class RunTest(unittest.TestCase):
    def test_render_holds_the_ask_not_the_answer(self):
        text = dr.render_case(dr.cut(ISSUE, 1, EVENTS, "dkackman/diffusers-workflow", None))
        self.assertIn("**Decision for Don:** build it?", text)
        self.assertIn("owner:don", text)
        self.assertNotIn("approved at the defaults", text)

    def test_parse_answer_takes_the_last_object(self):
        reply = 'I read {"a": 1}.\n\n{"outcome": "pass", "verdict": "default", "kinds": ["taste"]}'
        self.assertEqual(dr.parse_answer(reply)["outcome"], "pass")
        self.assertIsNone(dr.parse_answer("no json here"))

    def test_budget_stops_before_the_session_that_would_cross_it(self):
        self.assertFalse(dr.would_exceed(0, [], 100))
        self.assertTrue(dr.would_exceed(97.0, [], 100))
        self.assertFalse(dr.would_exceed(97.0, [1.0, 2.0, 2.5], 100))
        self.assertTrue(dr.would_exceed(98.5, [1.0, 2.0, 2.5], 100))


class ScoreTest(unittest.TestCase):
    KEY = {
        "a": {"verdict": "default", "pass_through_expected": True},
        "b": {"verdict": "amended", "pass_through_expected": False},
        "c": {"verdict": "default", "pass_through_expected": False},
        "d": {"verdict": "declined", "pass_through_expected": True},
    }

    def ruled(self, outcome, verdict, cost=1.0):
        return {"answer": {"outcome": outcome, "verdict": verdict}, "total_cost_usd": cost}

    def test_score(self):
        runs = {
            "a": self.ruled("pass", "default"),
            "b": self.ruled("amend", "amended", 2.0),
            "c": self.ruled("pass", "default", 3.0),
            "d": self.ruled("rule", "default", 4.0),
            "e": self.ruled("rule", "default"),  # not in the key
        }
        s = dr.score(self.KEY, runs)
        self.assertEqual(s["answered"], 4)
        self.assertEqual(s["verdict_agreement_pct"], 75)
        self.assertEqual(s["pass_recall_pct"], 50)
        self.assertEqual(s["pass_precision_pct"], 50)
        self.assertEqual(s["missed_passes"], ["d"])
        self.assertEqual(s["extra_passes"], ["c"])
        self.assertEqual(s["verdict_disagreements"], ["d"])

    def test_an_unparsed_reply_is_listed_not_scored(self):
        s = dr.score(self.KEY, {"a": {"answer": None, "total_cost_usd": 0.5}})
        self.assertEqual((s["answered"], s["unparsed"], s["pass_recall_pct"]), (0, ["a"], None))


class SessionTest(unittest.TestCase):
    """A replay session as each AGENT_USERS runs it (a stand-in sudo and claude)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(os.path.realpath(tmp.name))
        (self.d / "bin").mkdir()
        (self.d / "root").mkdir()
        sudo = f"""#!/bin/bash
echo "$3" >> {self.d}/users
while [ $# -gt 0 ]; do case "$1" in */agent-exec) shift; break ;; esac; shift; done
exec "$@"
"""
        claude = f"""#!/bin/bash
env > {self.d}/env; pwd > {self.d}/cwd
while [ $# -gt 0 ]; do [ "$1" = --append-system-prompt-file ] && cat "$2" > {self.d}/system; shift; done
echo '{{"result": "{{}}", "total_cost_usd": 0.5}}'
"""
        for name, text in (("sudo", sudo), ("claude", claude)):
            (self.d / "bin" / name).write_text(text)
            (self.d / "bin" / name).chmod(0o755)
        self.system = self.d / "system.md"
        self.system.write_text("the delegate")

    def session(self, users):
        env = {
            "PATH": f"{self.d}/bin:/usr/bin:/bin",
            "AGENT_USERS": users,
            "AGENT_ROOT": str(self.d / "root"),
            "GH_TOKEN": "dons",
        }
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(agent_user, "checked_gid", lambda u: os.getgid()),
            agent_user.reading_room("delegate-replay", agent_user.user_for("delegate")) as room,
        ):
            out = script._session("claude-fable-5-2", "high", self.system, "the case", room)
            mode = room.stat().st_mode & 0o7777
        self.assertFalse(room.exists())
        return out, room, mode

    def test_all_runs_as_the_code_agent_in_a_tree_it_cannot_write(self):
        out, room, mode = self.session("all")
        self.assertEqual(0.5, out["total_cost_usd"])
        self.assertEqual("harnest-agent\n", (self.d / "users").read_text())
        self.assertEqual((self.d / "root", 0o2750), (room.parent, mode))
        self.assertEqual(str(room), (self.d / "cwd").read_text().strip())
        self.assertNotIn("GH_TOKEN", (self.d / "env").read_text())
        self.assertEqual("the delegate", (self.d / "system").read_text())  # its copy, handed over
        self.assertEqual([], list((self.d / "root" / "handoff" / "harnest-agent").iterdir()))

    def test_below_all_runs_as_don(self):
        out, room, _ = self.session("consumer")
        self.assertEqual(0.5, out["total_cost_usd"])
        self.assertFalse((self.d / "users").exists())
        self.assertNotEqual(self.d / "root", room.parent)

    def slow(self, body):
        (self.d / "bin" / "claude").write_text(f"#!/bin/bash\necho $$ > {self.d}/pid; exec sleep 30.7\n")
        with body:
            self.session("0")
        pid = int((self.d / "pid").read_text())
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        self.fail("the session outlived it")

    def test_an_interrupt_stops_the_session(self):
        def interrupt():
            while not (self.d / "pid").exists():
                time.sleep(0.02)
            os.kill(os.getpid(), signal.SIGINT)

        # ignored when the tests run in a shell's background
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        threading.Thread(target=interrupt).start()
        self.slow(self.assertRaises(KeyboardInterrupt))

    def test_a_timeout_is_no_answer(self):
        bounded = script.gitops.run_bounded
        with mock.patch.object(script.gitops, "run_bounded", lambda a, c, t, *r, **k: bounded(a, c, 1, *r, **k)):
            self.slow(self.assertRaisesRegex(TimeoutError, "timed out after 1s"))

    def test_a_session_that_never_started_is_no_answer(self):
        (self.d / "bin" / "sudo").write_text("#!/bin/bash\necho 'sudo: a password is required' >&2; exit 1\n")
        with self.assertRaisesRegex(RuntimeError, "exited 1: sudo: a password is required"):
            self.session("all")

    def test_a_session_that_ended_in_an_error_is_no_answer(self):
        (self.d / "bin" / "claude").write_text(
            '#!/bin/bash\necho \'{"is_error": true, "result": "Invalid API key"}\'; exit 1\n'
        )
        with self.assertRaisesRegex(RuntimeError, "exited 1: Invalid API key"):
            self.session("0")

    def test_a_case_that_fails_does_not_hold_up_the_rest(self):
        ids = [f"c{i}" for i in range(6)]
        out = self.d / "out"
        (out / "cases").mkdir(parents=True)
        (out / "key.json").write_text(json.dumps({"cases": {i: {} for i in ids}}))
        for i in ids:
            (out / "cases" / f"{i}.json").write_text('{"repo": "o/r", "asked_before": "2026-12-01T00:00:00Z"}')

        def go(bad):
            asked = []

            def session(m, _effort, _system, case, _tree):
                asked.append(case)
                if case in bad:
                    raise RuntimeError("prompt is too long")
                return {"result": "", "total_cost_usd": 0.0}

            args = script.argparse.Namespace(limit=0, models="m")
            with (
                mock.patch.dict(os.environ, {"AGENT_USERS": "0"}),
                mock.patch.multiple(script, OUT=out, _session=session, _tree=lambda *a: None),
                mock.patch.object(script.dr, "render_case", lambda c: ids[len(asked)] if len(asked) < 6 else ""),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                return script.run(args), asked, sorted(f.stem for f in (out / "runs").glob("m/*.json"))

        self.assertEqual((1, ids, ["c0", "c2", "c3", "c4", "c5"]), go({"c1"}))
        for f in (out / "runs" / "m").iterdir():
            f.unlink()
        self.assertEqual((1, ids[:4], ["c0"]), go({"c1", "c2", "c3", "c4"}))

    def test_a_closed_terminal_ends_it_as_a_stop_does(self):
        for sig in script.gitops.STOP_SIGNALS:
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
        signal.signal(signal.SIGHUP, signal.SIG_DFL)  # nohup ignores it

        def hang_up(_args):
            os.kill(os.getpid(), signal.SIGHUP)
            time.sleep(5)

        with mock.patch.dict(os.environ, {"AGENT_USERS": "0"}), mock.patch.object(script, "score", hang_up):
            with self.assertRaises(SystemExit) as e:
                script.main(["score"])
        self.assertEqual(128 + signal.SIGHUP, e.exception.code)

    def test_a_mode_that_is_none_is_refused(self):
        with mock.patch.dict(os.environ, {"AGENT_USERS": "nonsense"}), redirect_stderr(io.StringIO()):
            self.assertEqual(2, script.main(["score"]))


if __name__ == "__main__":
    unittest.main()
