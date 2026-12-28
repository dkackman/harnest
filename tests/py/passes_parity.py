"""Holding a Python pass to the bash pass it was ported from (R17 plan 2).

`Parity.same(module, bash_pass, queue, n, board)` runs both over the same fake board, each with a
stand-in `claude`, and wants the same of everything a pass does: the session's whole command line,
its prompt file and MCP config, its cwd, its HARNEST_*, DW_* and SUITE_* environment, the OS user
it runs as, the board afterwards, the lines logged and the files left in logs/. ALL runs it as the
live loop does, at AGENT_USERS=all, with a stand-in `sudo` that records the user.
"""

import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from tests.py import test_passes_code as tc

HAS_AGENTS = (
    subprocess.run(["id", "harnest-agent"], capture_output=True).returncode == 0
    and "harnest-code" in subprocess.run(["id", "-Gn"], capture_output=True, text=True).stdout.split()
)
ALL = {"AGENT_USERS": "all"}

CLAUDE = """#!/usr/bin/env bash
c=%(cap)s; k=$(ls -d $c.*.argv 2>/dev/null | wc -l | tr -d ' ')
printf '%%s\\0' "$@" > $c.$k.argv
pwd -P > $c.$k.cwd
env | grep -E '^(HARNEST_|DW_|SUITE_|AGENT_|TICKET_|HARNESS_REPO)' | sort > $c.$k.env
while [ $# -gt 0 ]; do case "$1" in --append-system-prompt-file) cp "$2" $c.$k.prompt ;; --mcp-config) [ ! -f "$2" ] || cp "$2" $c.$k.mcp ;; esac; shift; done
[ ! -f %(t)s/do ] || . %(t)s/do
echo '{"type":"system","subtype":"init","model":"claude-fake"}'
echo '{"type":"result","subtype":"success","num_turns":1,"duration_ms":10,"total_cost_usd":0.01,"usage":{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}'
"""
SUDO = """#!/usr/bin/env bash
u=$3
echo "$u" >> %(t)s/users
while [ $# -gt 0 ]; do case "$1" in */agent-exec) shift; break ;; esac; shift; done
case "$1" in "") ;; claude) echo "$u claude" ;; *) echo "$u $*" ;; esac >> %(t)s/ran-as
exec "$@"
"""
SWAPS = (
    (re.compile(r"\b\d\d:\d\d:\d\d\b"), "HH:MM:SS"),
    (re.compile(r"\d{4}-\d\d-\d\dT[0-9:.]+(Z|[+-]\d\d:\d\d)?"), "WHEN"),
    (re.compile(r"/\.mcp\.[0-9.A-Za-z_]+\.json"), "/.mcp.X.json"),
    (re.compile(r"(/handoff/[a-z-]+/)[^\s\"]+"), r"\1X"),
    (re.compile(r"(HARNEST_LAST_SESSION=).*", re.M), r"\1X"),  # relative or absolute, the driver's own
    (re.compile(r"(delegate-session )[0-9a-f]{32}"), r"\1NONCE"),
    (re.compile(r"(HARNEST_DELEGATE_NONCE=)[0-9a-f]{32}$", re.M), r"\1NONCE"),
)
# item mode's own switches, and what bash exports for its child processes
NOT_THE_SESSIONS = ("HARNEST_ITEM", "HARNEST_LIB", "HARNEST_SNAPSHOT", "HARNEST_ROOT")
SKIP_FILES = re.compile(r"\.mcp\.|\.jsonl$|\.snapshot|spend\.tsv|\.prompt\.|last-session|item\.s1|^loop")


def norm(text):
    for rx, to in SWAPS:
        text = rx.sub(to, text)
    return text


class Parity(tc.World):
    maxDiff = None
    NOT_LOGGED = re.compile(r"$^")  # the bash pass's lines the port drops on purpose
    NEW_ENV = ()  # what the port tells its session and bash never did, by prefix

    def setUp(self):
        super().setUp()
        self.cap = self.t / "cap"
        # no server is asked anything: mini-ai answers this, lem nothing
        curl = '#!/usr/bin/env bash\ncat >/dev/null\ncase "$*" in *mini-ai*) echo \'{"status":"ok","device":"mps","hostname":"mini-ai"}\' ;; *) exit 7 ;; esac\n'
        for name, text in (("claude", CLAUDE), ("sudo", SUDO), ("curl", curl)):
            (self.t / "bin" / name).write_text(text % {"cap": self.cap, "t": self.t})
            (self.t / "bin" / name).chmod(0o755)
        (self.t / "root").mkdir()
        self.env["AGENT_ROOT"] = str(self.t / "root")
        self.env["AGENT_USERS"] = "0"
        self.genv_run = lambda *a: subprocess.run(a, check=True, capture_output=True, text=True, env=self.genv).stdout
        # the driver's detached tree at origin/develop
        subprocess.run(["rm", "-rf", str(self.t / "plugin")], check=True)
        self.genv_run("git", "clone", "-q", "-b", "develop", str(self.t / "origin.git"), str(self.t / "plugin"))
        (self.t / "plugin" / "plugins" / "dw" / ".claude-plugin").mkdir(parents=True)
        (self.t / "plugin" / "plugins" / "dw" / ".claude-plugin" / "plugin.json").write_text('{"version": "9.9"}')

    def full_board(self, issues):
        return {tc.R: issues, "h/r": []} if isinstance(issues, list) else issues

    def one(self, argv, board, files, extra):
        """Everything the pass <argv> did, over a fresh board and fresh logs."""
        self.board.write_text(json.dumps(self.full_board(board)))
        logs = self.h / "logs"
        subprocess.run(["rm", "-rf", str(logs)], check=True)
        logs.mkdir()
        for name, text in files.items():
            (logs / name).write_text(text)
        for f in (*self.t.glob("cap.*"), self.t / "users", self.t / "ran-as"):
            f.unlink(missing_ok=True)
        p = subprocess.run(
            argv, cwd=str(self.h), env=self.proc_env(**extra), capture_output=True, text=True, timeout=180
        )
        got = {"exit": p.returncode, "sessions": []}
        for a in sorted(self.t.glob("cap.*.argv")):
            base = str(a)[: -len(".argv")]
            read = lambda ext, base=base: norm(Path(base + ext).read_text()) if os.path.exists(base + ext) else None  # noqa: E731
            env = [ln for ln in read(".env").splitlines() if not ln.startswith((*NOT_THE_SESSIONS, *self.NEW_ENV))]
            got["sessions"].append(
                {
                    "argv": [norm(w) for w in a.read_bytes().decode().split("\0")[:-1]],
                    "prompt file": read(".prompt"),
                    "mcp": read(".mcp"),
                    "cwd": read(".cwd"),
                    "env": env,
                }
            )
        users = self.t / "users"
        # what ran as an agent user, in order: a git read of the agent's tree that Don made is missing here
        ran = self.t / "ran-as"
        got["ran as agents"] = norm(ran.read_text()).splitlines() if ran.exists() else []
        got["users"] = sorted(set(users.read_text().split())) if users.exists() else []
        got["board"] = norm(json.dumps(json.loads(self.board.read_text()), indent=1, sort_keys=True))
        log = [
            ln
            for f in sorted([*logs.glob("loop*.log"), *logs.glob("delegate.log")])
            for ln in f.read_text().splitlines()
        ]
        got["log"] = [norm(ln) for ln in log if not self.NOT_LOGGED.search(ln)]
        got["left"] = {
            f.name: norm(f.read_text())
            for f in sorted(logs.iterdir())
            if f.is_file()
            and f.stat().st_size  # bash's `>>` leaves an empty file behind; nothing reads it as anything
            and (f.name == "delegate.jsonl" or f.name.endswith(".land") or not SKIP_FILES.search(f.name))
        }
        self.out = p.stdout + p.stderr
        return got

    def same(self, module, bash_pass, queue, n, board, files=None, sessions=1, **extra):
        files = files or {}
        item = [queue, str(n)] if n is not None else []
        want = self.recorded(lambda: self.one(["bash", "lib/run-item.sh", bash_pass, *item], board, files, extra))
        self.assertEqual((want["exit"], len(want["sessions"])), (0, sessions), "the recording")
        got = self.one(["python3", "-m", f"harness.passes.{module}", queue, *item[1:]], board, files, extra)
        self.assertEqual(got["exit"], 0, self.out)
        self.assertEqual(len(got["sessions"]), sessions, self.out)
        same = self.steady(got)
        for a, b in zip(same["sessions"], want["sessions"], strict=False):  # the first diff to read
            for k in b:
                self.assertEqual(a[k], b[k], k)
        for k in want:
            self.assertEqual(same[k], want[k], k)
        for s in got["sessions"]:
            self.assertTrue(s["prompt file"], "no role prompt")
        return got


needs_agents = unittest.skipUnless(HAS_AGENTS, "no harnest-agent account here")
