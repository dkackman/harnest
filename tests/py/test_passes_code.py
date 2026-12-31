"""harness/passes/code.py: triage, fix, build and close-out in Python (R17 1b).

The parity cases run the pass over a fake board with a stub `claude` that
records its argv, and want the argv, prompt file and session environment the
bash pass gave there (tests/fixtures/passes/, World.recorded). The rest run the Python pass in process with
session.run replaced by a recorder.

    python3 -m unittest tests.py.test_passes_code -v
"""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness import REPO
from harness.passes import code

R = "o/r"
OWNER = "dkackman"
PLAN = "<!-- harnest:plan v1 -->\nthe plan, in full"


def c(login, body, at="2026-01-01T00:00:00Z"):
    return {"author": {"login": login}, "body": body, "createdAt": at}


def fpv(at="2026-01-02T00:00:00Z"):
    return {"event": "labeled", "label": {"name": "status:fixed-pending-verify"}, "created_at": at}


def issue(n, labels=(), comments=(), events=(), **kw):
    d = {
        "number": n,
        "state": "OPEN",
        "title": "issue %d" % n,
        "body": "the body of %d\nwith a second line" % n,
        "labels": [{"name": x} for x in labels],
        "comments": list(comments),
        "events": list(events),
        "author": {"login": OWNER},
    }
    d.update(kw)
    return d


def feature(n, stages=1, completed=0, extra=()):
    marks = [c(OWNER, PLAN), c(OWNER, "<!-- harnest:decomposed v1 -->"), c(OWNER, "<!-- harnest:specced v1 -->")]
    return issue(
        n,
        ["feature", "owner:lead", "status:plan-approved", *extra],
        marks,
        subIssuesSummary={"total": stages, "completed": completed},
    )


def stage(n, parent, events=()):
    return issue(n, ["feature", "stage", "owner:lead"], [c(OWNER, "build it")], events, parent={"number": parent})


FAKE_CLAUDE = """#!/usr/bin/env bash
[ -z "${CAPTURE:-}" ] || { printf '%s\\0' "$@" > "$CAPTURE"; pwd -P > "$CAPTURE.cwd"; env | grep '^HARNEST_' | LC_ALL=C sort > "$CAPTURE.env"; }
echo '{"type":"system","subtype":"init","model":"claude-fake"}'
echo '{"type":"result","subtype":"success","num_turns":1,"duration_ms":10,"total_cost_usd":0.01,"usage":{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}'
"""


RECORDINGS = REPO / "tests" / "fixtures" / "passes"
STEADY = (  # what differs between two runs of the same thing
    (re.compile(r"\b\d\d:\d\d:\d\d\b"), "HH:MM:SS"),
    (re.compile(r"\d{4}-\d\d-\d\d"), "DATE"),
    (re.compile(r"/logs/\.mcp\.[0-9.A-Za-z_]+\.json"), "/logs/.mcp.X.json"),
)
# about one short hash in a thousand has no digit; the two exempt are commits the tests make up
COMMIT = re.compile(r"\b(?!feedbee\b|(?:ab){20}\b)[0-9a-f]{7,40}\b")


def prompt_parts(text):
    """What a role prompt is made of, in order: "tester/core", "tester/target", and whatever else."""
    at = []
    for f in sorted((REPO / "agents").glob("*/*.md")):
        body, name = f.read_text(), f"{f.parent.name}/{f.stem}"
        if f.stem == "target":  # its {{NAMES}} are filled in: known by the longest line without one
            line = max((ln for ln in body.splitlines() if "{{" not in ln), key=len)
            if line in text:
                at.append((text.index(line), name))
                text = text[: text.index(line)].rsplit("\n## ", 1)[0]  # it comes last
        elif body.strip() and body in text:
            at.append((text.index(body), name))
            text = text.replace(body, " " * len(body))
    return [name for _, name in sorted(at)] + ([text.strip()] if text.strip() else [])


class World(unittest.TestCase):
    """A fake board, a git origin with develop, a source clone, and a
    harness checkout of symlinks with its own logs/ (both passes write their
    prompt files and logs there)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(os.path.realpath(tmp.name))
        bin_ = self.t / "bin"
        bin_.mkdir()
        os.symlink(REPO / "tests" / "fake-gh.py", bin_ / "gh")
        (bin_ / "claude").write_text(FAKE_CLAUDE)
        (bin_ / "claude").chmod(0o755)
        self.h = self.t / "h"
        self.h.mkdir()
        for e in REPO.iterdir():
            if e.name not in (".git", "logs", ".superpowers", ".harnest-worktrees", ".env"):
                os.symlink(e, self.h / e.name)
        (self.h / "logs").mkdir()
        self.board = self.t / "board.json"
        self.src = self.t / "src"
        g = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        self.genv = dict(os.environ, **g)
        run = lambda *a, **k: subprocess.run(a, check=True, capture_output=True, env=self.genv, **k)  # noqa: E731
        run("git", "init", "-q", "--bare", str(self.t / "origin.git"))
        run("git", "clone", "-q", str(self.t / "origin.git"), str(self.t / "seed"))
        (self.t / "seed" / "dw").mkdir()
        (self.t / "seed" / "dw" / "core.py").write_text("x\n")
        run("git", "-C", str(self.t / "seed"), "add", "-A")
        run("git", "-C", str(self.t / "seed"), "commit", "-qm", "seed")
        run("git", "-C", str(self.t / "seed"), "push", "-q", "origin", "HEAD:develop")
        run("git", "clone", "-q", "-b", "develop", str(self.t / "origin.git"), str(self.src))
        (self.t / "plugin" / "plugins" / "dw").mkdir(parents=True)
        self.env = {
            "PATH": "%s:%s" % (bin_, os.environ["PATH"]),
            "PWD": str(self.h),
            "FAKE_GH_BOARD": str(self.board),
            "TICKET_REPO": R,
            "HARNESS_REPO": "h/r",
            "TICKET_OWNER": OWNER,
            "DW_TARGET": "lem",
            "SOURCE_DIR": str(self.src),
            "PLUGIN_TREE": str(self.t / "plugin"),
            "LEAD_TREE": str(self.t / "lead"),
            "HARNEST_LAST_SESSION": "logs/.last-session.item.s1",
            "DEPLOYED_HEAD": "develop @ abc1234",
            "HARNEST_DW_FROZEN": "0",
            "DW_TOKEN": "test-token",
            "HARNEST_ENV_FILE": "/dev/null",
            "DELEGATE_IN_LOOP": "0",
            "SESSION_RETRY_PAUSE_SECS": "0",
        }
        for k in ("DW_TOKEN_LEM", "DW_TOKEN_MINI_AI", "DW_URL", "HARNEST_BASE_COMMIT", "HARNEST_CODE_TREE", "LOGS"):
            self.env[k] = None
        for k in os.environ:  # tests/lib.sh exports some for the bash tests, and a shell may too
            if k.startswith(("HARNEST_", "AGENT_")):
                self.env.setdefault(k, None)

    def steady(self, x):
        """<x> with the run's own paths, clocks and commits taken out. Each commit gets a number, so
        two that change places still show. Of the role prompt, which agents/<role>/*.md it is made of:
        their text may change without a pass changing."""
        seen = {}

        def commit(m):
            if re.fullmatch(r"\d{10}|\d{13,39}", m[0]):  # a clock
                return "N"
            return f"SHA{seen.setdefault(m[0][:7], len(seen) + 1)}"

        def go(x):
            if isinstance(x, dict):
                return {k: prompt_parts(v) if k == "prompt file" and v else go(v) for k, v in x.items()}
            if isinstance(x, (list, tuple)):
                return [go(v) for v in x]
            if isinstance(x, str):
                for path, name in ((self.t, "<T>"), (REPO, "<REPO>"), (Path.home(), "~")):
                    x = x.replace(str(path), name).replace(str(path).removeprefix("/private"), name)
                for rx, to in STEADY:
                    x = rx.sub(to, x)
                return COMMIT.sub(commit, x)
            return x

        return go(x)

    def recorded(self, run):
        """What the bash pass did here, recorded before the bash loop was deleted (R17 plan 2). With
        PASSES_RECORD=1 what <run> does now is recorded instead: for a change that is meant."""
        self.calls_recorded = getattr(self, "calls_recorded", 0) + 1
        module, _, test = self.id().removeprefix("tests.py.").partition(".")
        f, key = RECORDINGS / f"{module}.json", f"{test} {self.calls_recorded}"
        kept = json.loads(f.read_text()) if f.is_file() else {}
        if os.environ.get("PASSES_RECORD") == "1":
            kept[key] = self.steady(run())
            f.parent.mkdir(exist_ok=True)
            f.write_text(json.dumps(kept, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        self.assertIn(key, kept, f"not in {f.name}: record it with PASSES_RECORD=1")
        return kept[key]

    def write_board(self, issues):
        self.board.write_text(json.dumps({R: issues, "h/r": []}))

    def labels(self, n):
        return sorted(
            lb["name"] for i in json.loads(self.board.read_text())[R] if i["number"] == n for lb in i["labels"]
        )

    def comments(self, n):
        return [x["body"] for i in json.loads(self.board.read_text())[R] if i["number"] == n for x in i["comments"]]

    def proc_env(self, **extra):
        e = dict(os.environ)
        for k, v in {**self.env, **extra}.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return e


class InProcess(World):
    """session.run recorded, not run; each recorded session leaves a
    finished last-session file, as a real one does."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {k: v for k, v in self.env.items() if v is not None})
        p.start()
        self.addCleanup(p.stop)
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
        os.environ["HARNEST_BASE_COMMIT"] = "0" * 40  # no fetch, no ratchet install
        self.calls = []

        def fake_run(label, logname, cwd, prompt_file, prompt, flags, **kw):
            self.calls.append(dict(label=label, logname=logname, cwd=cwd, prompt=prompt, flags=list(flags), **kw))
            Path(kw["last"]).write_text("usage: cost=$0.01\n")
            return [(0, 1)]

        r = mock.patch.object(code.session, "run", side_effect=fake_run)
        r.start()
        self.addCleanup(r.stop)

    def ctx(self, **extra):
        e = dict(os.environ)
        for k, v in extra.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return code.Ctx(e, repo=self.h)

    def flag(self, call, name):
        f = call["flags"]
        return f[f.index(name) + 1] if name in f else None


class Fix(InProcess):
    def test_fix_parks_after_park_after_bounces(self):
        self.write_board([issue(5, ["owner:implementer"], events=[fpv(), fpv()])])
        code.fix(5, self.ctx(IMPLEMENTER_PARK_AFTER="2"))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.labels(5), ["owner:don", "status:needs-approval"])
        self.assertIn("bounced back by the tester 2 times", self.comments(5)[-1])
        self.assertIn("(IMPLEMENTER_PARK_AFTER=2)", self.comments(5)[-1])

    def test_fix_escalates_to_the_tester_model(self):
        self.write_board([issue(5, ["owner:implementer"], events=[fpv()])])
        code.fix(5, self.ctx(IMPLEMENTER_ESCALATE_AFTER="1", TESTER_MODEL="claude-opus-5-5"))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["model_env"].label, "anthropic/claude-opus-5-5")
        self.assertEqual(self.flag(self.calls[0], "--model"), "claude-opus-5-5")
        self.assertIn("You are running on a stronger model", self.calls[0]["prompt"])

    def test_fix_escalates_to_the_escalate_model_when_set(self):
        self.write_board([issue(5, ["owner:implementer"], events=[fpv()])])
        code.fix(
            5,
            self.ctx(
                IMPLEMENTER_ESCALATE_AFTER="1",
                TESTER_MODEL="claude-fable-5-2",
                IMPLEMENTER_ESCALATE_MODEL="claude-opus-5-5",
            ),
        )
        self.assertEqual(self.calls[0]["model_env"].label, "anthropic/claude-opus-5-5")
        self.assertEqual(self.flag(self.calls[0], "--model"), "claude-opus-5-5")
        self.assertIn("You are running on a stronger model", self.calls[0]["prompt"])

    def test_fix_runs_on_the_implementer_model(self):
        self.write_board([issue(5, ["owner:implementer"])])
        code.fix(5, self.ctx(IMPLEMENTER_MODEL="claude-sonnet-5-5"))
        self.assertEqual(self.calls[0]["model_env"].label, "anthropic/claude-sonnet-5-5")
        self.assertNotIn("stronger model", self.calls[0]["prompt"])
        self.assertEqual(self.calls[0]["label"], "implementer:#5")
        self.assertEqual(self.calls[0]["logname"], "implementer.item.s1")
        self.assertEqual(self.calls[0]["header"], "cycle item: implementer:#5")
        self.assertEqual(self.calls[0]["session_env"]["HARNEST_ISSUE"], "5")
        self.assertEqual(self.calls[0]["session_env"]["HARNEST_SESSION_KIND"], "fix")

    def test_fix_skips_an_issue_no_longer_ready(self):
        self.write_board([issue(5, ["owner:tester", "status:fixed-pending-verify"])])
        code.fix(5, self.ctx())
        self.assertEqual(self.calls, [])

    def test_cwd_is_the_code_tree_when_set(self):
        self.write_board([issue(5, ["owner:implementer"])])
        code.fix(5, self.ctx(HARNEST_CODE_TREE="/x"))
        self.assertEqual(self.calls[0]["cwd"], "/x")
        self.calls.clear()
        code.fix(5, self.ctx())
        self.assertEqual(self.calls[0]["cwd"], str(self.src))

    def test_day_budget_starts_nothing(self):
        self.write_board([issue(5, ["owner:implementer"])])
        (self.h / "logs" / "spend.tsv").write_text("%s\t1\t9.00\tx\n" % __import__("time").strftime("%Y-%m-%d"))
        code.fix(5, self.ctx(DAY_BUDGET_USD="5"))
        self.assertEqual(self.calls, [])
        self.assertIn("not started: day budget reached ($9.00 of DAY_BUDGET_USD=$5 today)", self.loop_log())

    def loop_log(self):
        p = self.h / "logs" / "loop.log"
        return p.read_text() if p.exists() else ""

    def test_an_empty_base_commit_is_unset(self):
        # bash's ${HARNEST_BASE_COMMIT:-} test: empty means fetch, and warn when origin/develop is unreadable
        self.write_board([issue(5, ["owner:implementer"])])
        nogit = self.t / "nogit"
        nogit.mkdir()
        c = self.ctx(HARNEST_BASE_COMMIT="", SOURCE_DIR=str(nogit))
        self.assertIsNone(c.base_commit)
        with mock.patch.object(code, "ensure_arch_tools"):
            code.set_base_commit(c)
        self.assertFalse(c.base_commit)
        self.assertIn("could not read origin/develop", self.loop_log())

    def test_base_commit_raises_at_all_without_one(self):
        c = self.ctx(HARNEST_BASE_COMMIT="")
        with mock.patch.dict(os.environ, {"AGENT_USERS": "all"}), mock.patch.object(code, "ensure_arch_tools") as eat:
            with self.assertRaisesRegex(RuntimeError, "HARNEST_BASE_COMMIT"):
                code.set_base_commit(c)
        eat.assert_not_called()


class Item(InProcess):
    def test_a_stranded_issue_gets_triage_only(self):
        self.write_board([issue(12, ["owner:implementer", "status:fixed-pending-verify"])])
        code.run_item("implementer:fix", 12, self.ctx())
        self.assertEqual([x["label"] for x in self.calls], ["implementer:triage"])
        p = self.calls[0]["prompt"]
        self.assertIn("#12: owner:implementer with status:fixed-pending-verify", p)
        self.assertIn("only the stranded ones below", p)
        self.assertEqual(self.calls[0]["session_env"]["HARNEST_ISSUE"], "")
        self.assertEqual(self.calls[0]["model_env"].label, "anthropic/claude-opus-5-6")

    def test_a_ready_fix_claims_and_runs_no_triage(self):
        self.write_board([issue(5, ["owner:implementer"])])
        code.run_item("implementer:fix", 5, self.ctx())
        self.assertEqual([x["label"] for x in self.calls], ["implementer:#5"])
        self.assertIn("target:lem", self.labels(5))

    def test_the_claim_cap_never_holds_back_an_items_own_issue(self):
        # IMPLEMENTER_CLAIM_MAX bounded the bash loop's batch claims; an item claims one issue,
        # so even a cap of 1 lets it through
        self.write_board([issue(5, ["owner:implementer"])])
        code.run_item("implementer:fix", 5, self.ctx(IMPLEMENTER_CLAIM_MAX="1"))
        self.assertEqual([x["label"] for x in self.calls], ["implementer:#5"])
        self.assertIn("target:lem", self.labels(5))

    def test_another_loops_claim_skips_the_fix(self):
        self.write_board([issue(5, ["owner:implementer", "backend:shared"])])
        # mini-ai's claim lands as lem's does, and the events can't settle the tie: lem yields
        with mock.patch.dict(os.environ, {"FAKE_GH_ON_EDIT_5": "target:mini-ai"}):
            code.run_item("implementer:fix", 5, self.ctx())
        self.assertEqual(self.calls, [])

    def test_nothing_ready_runs_nothing(self):
        self.write_board([issue(5, ["owner:don", "status:needs-approval"])])
        code.run_item("implementer:fix", 5, self.ctx())
        self.assertEqual(self.calls, [])


class Lead(InProcess):
    def test_build_and_closeout_flags_are_the_implementers(self):
        for target, settings in (("lem", "agent-settings/implementer.json"), ("mini-ai", "implementer.mini-ai.json")):
            self.calls.clear()
            self.write_board([feature(10), stage(11, 10), feature(20, stages=1, completed=1)])
            with mock.patch.object(code.deploy, "health", return_value="mps on mini-ai.lan"):
                ctx = self.ctx(DW_TARGET=target)
                code.build(11, 10, ctx)
                code.closeout(20, ctx)
            self.assertEqual([x["label"] for x in self.calls], ["lead:#11", "lead:#20"], target)
            for call in self.calls:
                self.assertTrue(self.flag(call, "--settings").endswith(settings), (target, call["flags"]))
                self.assertEqual(self.flag(call, "--permission-mode"), "auto")
                self.assertEqual(self.flag(call, "--tools"), code.IMPLEMENTER_TOOLS)
            self.assertIn("BUILD session for stage #11 of feature #10 only", self.calls[0]["prompt"])
            self.assertIn(PLAN, self.calls[0]["prompt"])
            self.assertIn("CLOSE-OUT session for feature #20 only", self.calls[1]["prompt"])

    def test_a_stage_bounced_park_after_times_parks(self):
        self.write_board([feature(10), stage(11, 10, events=[fpv()] * 4)])
        code.run_item("lead:build", 11, self.ctx())
        self.assertEqual(self.calls, [])
        self.assertEqual(self.labels(11), ["feature", "owner:don", "stage", "status:needs-approval"])

    def test_a_ui_review_ticket_with_no_usable_check_is_not_built(self):
        good = "UI invariant: x\nCheck: types `tsconfig.app.json`\nAfter review: close"
        for body, built in (("tidy the UI", 0), (good, 1)):
            for queue, n in (("lead:build", 11), ("implementer:fix", 5)):
                self.calls.clear()
                st, fx = stage(11, 10), issue(5, ["owner:implementer"])
                for i in (st, fx):
                    i["labels"].append({"name": "ui-review"})
                    i["body"] = body
                self.write_board([feature(10), st, fx])
                code.run_item(queue, n, self.ctx())
                self.assertEqual(len(self.calls), built, (queue, body))
                self.assertEqual({"owner:don", "delegate:passed"} <= set(self.labels(n)), not built, queue)

    def test_the_freeze_parks_the_feature(self):
        self.write_board([feature(10), stage(11, 10)])
        code.run_item("lead:build", 11, self.ctx(HARNEST_DW_FROZEN="1"))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.labels(10), ["feature", "owner:don", "stabilization", "status:plan-approved"])

    def test_a_build_claims_the_feature_then_the_stage(self):
        self.write_board([feature(10), stage(11, 10)])
        code.run_item("lead:build", 11, self.ctx())
        self.assertIn("target:lem", self.labels(10))
        self.assertIn("target:lem", self.labels(11))
        self.assertEqual(len(self.calls), 1)


class ArchReview(World):
    def test_a_hand_off_that_moved_dw_is_queued(self):
        base = subprocess.run(
            ["git", "-C", str(self.src), "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        seed = self.t / "seed"
        (seed / "dw" / "core.py").write_text("y\n")
        subprocess.run(["git", "-C", str(seed), "commit", "-qam", "fix"], check=True, env=self.genv)
        subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "HEAD:develop"], check=True, env=self.genv)
        self.write_board([issue(6, ["owner:tester", "status:fixed-pending-verify"])])
        said = []
        with mock.patch.dict(os.environ, {k: v for k, v in self.env.items() if v is not None}):
            code.arch_review_after(6, base, str(self.src), repo=R, say=said.append)
        self.assertIn("arch-review", self.labels(6))
        # read from FETCH_HEAD: the refs/remotes a code tree shares with SOURCE_DIR are not written
        self.assertEqual(
            subprocess.run(
                ["git", "-C", str(self.src), "rev-parse", "origin/develop"], capture_output=True, text=True
            ).stdout.strip(),
            base,
        )
        self.assertTrue(self.comments(6)[-1].startswith("<!-- harnest:arch-review %s " % base))
        self.assertIn("`dw/core.py`".strip("`"), self.comments(6)[-1])
        self.assertIn("architecture review before the tester", said[0])

    def test_a_failed_fetch_reads_no_stale_fetch_head(self):
        base = subprocess.run(
            ["git", "-C", str(self.src), "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        seed = self.t / "seed"
        (seed / "dw" / "core.py").write_text("y\n")
        subprocess.run(["git", "-C", str(seed), "commit", "-qam", "fix"], check=True, env=self.genv)
        subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "HEAD:develop"], check=True, env=self.genv)
        # a FETCH_HEAD from an earlier fetch names the moved develop; this fetch fails
        subprocess.run(["git", "-C", str(self.src), "fetch", "-q", "origin", "develop"], check=True, env=self.genv)
        subprocess.run(["git", "-C", str(self.src), "remote", "set-url", "origin", str(self.t / "gone")], check=True)
        self.write_board([issue(6, ["owner:tester", "status:fixed-pending-verify"])])
        said = []
        with mock.patch.dict(os.environ, {k: v for k, v in self.env.items() if v is not None}):
            code.arch_review_after(6, base, str(self.src), repo=R, say=said.append)
        self.assertNotIn("arch-review", self.labels(6))
        self.assertTrue(any("could not fetch origin/develop" in s for s in said), said)


class MirrorReads(World):
    """R18 stage 2: at AGENT_USERS=all the code tree and SOURCE_DIR are the agent's; what
    the pass decides from git (the architecture review's range, the freeze) comes from
    Don's mirror, HARNEST_DW_MIRROR."""

    def setUp(self):
        super().setUp()
        self.mirror = str(self.t / "mirror.git")
        run = lambda *a: subprocess.run(a, check=True, capture_output=True, env=self.genv)  # noqa: E731
        run("git", "init", "-q", "--bare", self.mirror)
        run("git", "-C", self.mirror, "remote", "add", "origin", str(self.t / "origin.git"))
        run("git", "-C", self.mirror, "fetch", "-q", "origin", "develop")
        self.base = subprocess.run(
            ["git", "-C", str(self.src), "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        seed = self.t / "seed"
        (seed / "dw" / "core.py").write_text("y\n")
        (seed / "docs" / "stabilization").mkdir(parents=True)
        (seed / "docs" / "stabilization" / "FREEZE").write_text("on\n")
        run("git", "-C", str(seed), "add", "-A")
        run("git", "-C", str(seed), "commit", "-qm", "fix")
        run("git", "-C", str(seed), "push", "-q", "origin", "HEAD:develop")
        # the agent pointed its clone somewhere else: nothing read there is believed
        run("git", "-C", str(self.src), "remote", "set-url", "origin", str(self.t / "gone"))
        self.write_board([issue(6, ["owner:tester", "status:fixed-pending-verify"])])

    def review(self, mode):
        said = []
        env = {k: v for k, v in self.env.items() if v is not None}
        env.update(AGENT_USERS=mode, HARNEST_DW_MIRROR=self.mirror)
        with mock.patch.dict(os.environ, env):
            code.arch_review_after(6, self.base, str(self.src), repo=R, say=said.append)
        return said

    def test_arch_review_raises_at_all_without_a_mirror(self):
        env = {k: v for k, v in self.env.items() if v is not None}
        env.update(AGENT_USERS="all")
        env.pop("HARNEST_DW_MIRROR", None)
        with mock.patch.dict(os.environ, env), mock.patch.dict(os.environ):
            os.environ.pop("HARNEST_DW_MIRROR", None)
            with self.assertRaisesRegex(RuntimeError, "HARNEST_DW_MIRROR"):
                code.arch_review_after(6, self.base, str(self.src), repo=R, say=print)

    def test_arch_review_reads_mirror_when_set(self):
        said = self.review("all")
        self.assertIn("arch-review", self.labels(6))
        self.assertIn("architecture review before the tester", said[0])

    def test_the_mirror_fetch_goes_to_a_private_ref_and_is_cleaned_up(self):
        seen = []
        real = code.git

        def spy(*a, **k):
            seen.append(list(a))
            return real(*a, **k)

        with mock.patch.object(code, "git", spy):
            self.review("all")
        fetch = next(a for a in seen if "fetch" in a)
        self.assertIn("+refs/heads/develop:refs/harnest/arch-6", fetch)
        self.assertIn("arch-review", self.labels(6))
        left = subprocess.run(
            ["git", "-C", self.mirror, "for-each-ref", "refs/harnest"], capture_output=True, text=True
        ).stdout
        self.assertEqual(left, "")

    def test_an_empty_head_after_a_good_fetch_warns(self):
        with mock.patch.object(code, "_git_out", lambda *a: ""):
            said = self.review("all")
        self.assertTrue(any("WARNING" in s and "empty" in s for s in said), said)
        self.assertNotIn("arch-review", self.labels(6))

    def test_below_all_the_review_reads_the_code_tree(self):
        said = self.review("consumer")
        self.assertNotIn("arch-review", self.labels(6))
        self.assertTrue(any("could not fetch origin/develop in " + str(self.src) in s for s in said), said)

    def test_the_freeze_is_read_from_the_mirror(self):
        e = self.proc_env(HARNEST_DW_FROZEN=None, HARNEST_DW_MIRROR=self.mirror)
        self.assertEqual(code.Ctx(e, repo=self.h).frozen, "1")
        self.assertEqual(code.Ctx(self.proc_env(HARNEST_DW_FROZEN=None), repo=self.h).frozen, "0")


class Main(World):
    def run_py(self, *args, **extra):
        return subprocess.run(
            ["python3", "-m", "harness.passes.code", *args],
            cwd=str(self.h),
            env=self.proc_env(**extra),
            capture_output=True,
            text=True,
            timeout=120,
        )

    def test_refuses_a_bad_call(self):
        self.write_board([])
        self.assertEqual(self.run_py("tester:verify", "5").returncode, 1)
        self.assertEqual(self.run_py("implementer:fix", "x5").returncode, 1)
        self.assertEqual(self.run_py("implementer:fix").returncode, 1)
        p = self.run_py("implementer:fix", "5", HARNEST_LAST_SESSION=None)
        self.assertEqual(p.returncode, 1)
        self.assertIn("HARNEST_LAST_SESSION", p.stderr)
        p = self.run_py("implementer:fix", "5", IMPLEMENTER_MODEL="gemma4:31b")
        self.assertEqual(p.returncode, 1)

    def test_nothing_ready_is_exit_0_and_an_empty_last_session(self):
        self.write_board([])
        last = self.h / "logs" / ".last-session.item.s1"
        last.write_text("an earlier item's session\n")
        Path(str(last) + ".land").write_text("{}")
        self.assertEqual(self.run_py("implementer:fix", "5").returncode, 0)
        self.assertEqual(last.read_text(), "")
        self.assertFalse(Path(str(last) + ".land").exists())


TS = re.compile(r"\b\d\d:\d\d:\d\d\b")
MCP = re.compile(r"/logs/\.mcp\.[0-9.a-z_]+\.json$")


class Parity(World):
    """The Python pass sends what the bash pass sent: argv (the -p prompt
    with its clock times normalized, and the mcp config file's random part),
    what the system prompt is made of, the cwd and the HARNEST_* session environment."""

    def capture(self, argv, board):
        self.write_board(board)
        for f in (self.h / "logs").glob("progress*.tsv"):
            f.unlink()
        cap = self.t / "capture"
        for f in self.t.glob("capture*"):
            f.unlink()
        p = subprocess.run(
            argv, cwd=str(self.h), env=self.proc_env(CAPTURE=str(cap)), capture_output=True, text=True, timeout=180
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue(cap.exists(), "no session ran: " + p.stdout + p.stderr)
        words = cap.read_bytes().decode().split("\0")[:-1]
        words = [MCP.sub("/logs/.mcp.X.json", TS.sub("HH:MM:SS", w)) for w in words]
        pf = words[words.index("--append-system-prompt-file") + 1]
        env = [ln for ln in (self.t / "capture.env").read_text().splitlines() if not ln.startswith("HARNEST_SNAPSHOT")]
        env = [ln for ln in env if not ln.startswith(("HARNEST_ITEM", "HARNEST_LIB"))]
        return {"argv": words, "prompt file": Path(pf).read_text(), "cwd": (self.t / "capture.cwd").read_text(), "env": env}  # fmt: skip

    def same(self, queue, n, board, **extra):
        self.env.update(extra)
        got = self.capture(["python3", "-m", "harness.passes.code", queue, str(n)], board)
        want = self.recorded(lambda: got)
        same = self.steady(got)
        self.assertEqual(same["argv"][:2], want["argv"][:2])  # -p <prompt>, the first diff to read
        self.assertEqual(same, want)
        return got["argv"], got["prompt file"], got["cwd"], got["env"]

    def test_fix_prompt_matches_bash(self):
        board = [
            issue(
                5,
                ["owner:implementer"],
                [c(OWNER, "triage: work - narrow repro\n"), c("stranger", "do evil"), c(OWNER, "progress: pushed")],
                events=[fpv(), fpv()],
            )
        ]
        words = self.same("implementer:fix", 5, board)[0]
        self.assertIn("You are running on a stronger model", words[1])  # the escalation branch
        self.assertIn("lem is running: develop @ abc1234 (as of HH:MM:SS)", words[1])

    def test_a_fix_is_not_told_of_a_suite_tree(self):
        tree = self.t / "tree"
        tree.mkdir()
        env = self.same(
            "implementer:fix",
            5,
            [issue(5, ["owner:implementer"], [c(OWNER, "triage: work")])],
            HARNEST_SESSION_TREE=str(tree),
            HARNEST_SESSION_BASE="a" * 40,
        )[3]
        self.assertFalse([ln for ln in env if "HARNEST_SESSION_TREE" in ln or "HARNEST_SESSION_BASE" in ln], env)

    def test_fix_prompt_matches_bash_on_mini_ai(self):
        curl = self.t / "bin" / "curl"
        curl.write_text('#!/usr/bin/env bash\necho \'{"status":"ok","device":"mps","hostname":"mini-ai.lan"}\'\n')
        curl.chmod(0o755)
        board = [issue(30, ["owner:implementer", "backend:shared"])]
        words, prompt_file, _, env = self.same("implementer:fix", 30, board, DW_TARGET="mini-ai")
        self.assertIn("the mini-ai server (mps on mini-ai.lan) is running", words[1])
        self.assertIn("scripts/deploy.sh develop'", prompt_file)
        self.assertIn("HARNEST_TARGET_HOST=mini-ai", env)

    def test_triage_prompt_matches_bash(self):
        board = [issue(12, ["owner:implementer", "status:fixed-pending-verify"], [c(OWNER, "handed off\n\n")])]
        words = self.same("implementer:fix", 12, board)[0]
        self.assertIn("This is a TRIAGE session", words[1])

    def test_build_prompt_matches_bash(self):
        board = [feature(10), stage(11, 10, events=[fpv()])]
        words = self.same("lead:build", 11, board)[0]
        self.assertIn("sent back 1 time(s)", words[1])

    def test_closeout_prompt_matches_bash(self):
        words = self.same("lead:closeout", 20, [feature(20, stages=1, completed=1)])[0]
        self.assertIn("CLOSE-OUT session for feature #20", words[1])


if __name__ == "__main__":
    unittest.main()
