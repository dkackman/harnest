"""harness/agent_user.py: the R18 seam that runs a session as harnest-agent
or harnest-tester instead of don (docs/superpowers/specs/2026-12-14-r18-agent-users.md)."""

import os
import pathlib
import pwd
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from harness import agent_user

REPO = pathlib.Path(__file__).resolve().parents[2]
ARGV = ["claude", "-p", "x"]
ENV = {"HARNEST_ROOT": "/r", "GH_TOKEN": "secret"}


def role_prompt_roles():
    """Every role a `case` arm of role_prompt in providers.sh names."""
    text = (REPO / "providers.sh").read_text()
    body = text[text.index("role_prompt() {") :]
    body = body[: body.index("\n}\n")]
    return {m.group(1) for m in re.finditer(r"^\s+([a-z-]+):[a-z-]+\)", body, re.M)}


class Mode(unittest.TestCase):
    def test_off_is_identity(self):
        self.assertEqual(agent_user.wrap(ARGV, "tester:verify", ENV, environ={}), ARGV)
        self.assertEqual(agent_user.wrap(ARGV, "tester:verify", ENV, environ={"AGENT_USERS": ""}), ARGV)
        self.assertEqual(agent_user.wrap(ARGV, "tester:verify", ENV, environ={"AGENT_USERS": "0"}), ARGV)

    def test_consumer_mode_wraps_only_consumers(self):
        e = {"AGENT_USERS": "consumer"}
        got = agent_user.wrap(ARGV, "tester:verify", ENV, environ=e)
        self.assertEqual(got[:5], ["sudo", "-n", "-u", "harnest-tester", "-H"])
        self.assertEqual(got[-4:], ["/Users/Shared/harnest/bin/agent-exec", "claude", "-p", "x"])
        self.assertEqual(agent_user.wrap(ARGV, "implementer:fix", ENV, environ=e), ARGV)

    def test_all_wraps_code_roles(self):
        got = agent_user.wrap(ARGV, "implementer:fix", ENV, environ={"AGENT_USERS": "all"})
        self.assertEqual(got[:5], ["sudo", "-n", "-u", "harnest-agent", "-H"])

    def test_preserve_env_names_only_kept_vars(self):
        got = agent_user.wrap(ARGV, "tester:verify", ENV, environ={"AGENT_USERS": "all"})
        self.assertEqual(got[5], "--preserve-env=HARNEST_ROOT")

    def test_users_and_root_follow_their_knobs(self):
        e = {"AGENT_USERS": "all", "AGENT_USER_CODE": "c", "AGENT_USER_CONSUMER": "t", "AGENT_ROOT": "/opt/h"}
        self.assertEqual(agent_user.user_for("lead:build", environ=e), "c")
        self.assertEqual(agent_user.user_for("regression:chunk", environ=e), "t")
        self.assertEqual(agent_user.wrap(ARGV, "lead:build", ENV, environ=e)[6], "/opt/h/bin/agent-exec")

    def test_role_prefix_before_colon_or_hash(self):
        e = {"AGENT_USERS": "all"}
        self.assertEqual(agent_user.user_for("lead#1573", environ=e), "harnest-agent")
        self.assertEqual(agent_user.user_for("tester", environ=e), "harnest-tester")

    def test_unmapped_role_refuses(self):
        with self.assertRaises(agent_user.UnmappedRole):
            agent_user.user_for("mystery:x", environ={"AGENT_USERS": "all"})
        with self.assertRaises(agent_user.UnmappedRole):
            agent_user.user_for("mystery:x", environ={"AGENT_USERS": "consumer"})
        self.assertIsNone(agent_user.user_for("mystery:x", environ={"AGENT_USERS": "0"}))

    def test_bad_mode_refuses(self):
        with self.assertRaises(ValueError):
            agent_user.mode({"AGENT_USERS": "yes"})


class Env(unittest.TestCase):
    def test_never_keeps_dons_credentials(self):
        env = dict.fromkeys(
            [
                "GH_TOKEN",
                "GITHUB_TOKEN",
                "SSH_AUTH_SOCK",
                "HOME",
                "PATH",
                "HARNEST_ROOT",
                "DW_URL",
                "ANTHROPIC_MODEL",
                "SUITE_EDITS",
            ],
            "1",
        )
        self.assertEqual(agent_user.kept(env), ["ANTHROPIC_MODEL", "DW_URL", "HARNEST_ROOT", "SUITE_EDITS"])

    def test_drops_credentials_under_kept_prefixes(self):
        env = dict.fromkeys(
            [
                "ANTHROPIC_API_KEY",
                "ANTHROPIC_AUTH_TOKEN",
                "CLAUDE_CODE_OAUTH_TOKEN",
                "GW_TOKEN",
                "OLLAMA_TOKEN",
                "HARNEST_SECRET",
                "MCP_PASSWORD",
                "DW_GATE_KEY",
                "ANTHROPIC_MODEL",
                "ANTHROPIC_BASE_URL",
                "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
            ],
            "1",
        )
        self.assertEqual(
            agent_user.kept(env), ["ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL", "CLAUDE_CODE_DISABLE_AUTO_MEMORY"]
        )

    def test_token_counts_are_not_credentials(self):
        names = [
            "CLAUDE_CODE_MAX_CONTEXT_TOKENS",
            "CLAUDE_CODE_TOTAL_TOKENS_REMINDER",
            "GW_CONTEXT_TOKENS",
            "OLLAMA_CONTEXT_TOKENS",
        ]
        self.assertEqual(agent_user.kept(dict.fromkeys(names, "1")), sorted(names))

    def test_keeps_dw_server_tokens(self):
        # the session's own access to its server (contract/run.py reads them), not one of Don's
        env = dict.fromkeys(["DW_TOKEN", "DW_TOKEN_LEM", "DW_TOKEN_MINI_AI"], "1")
        self.assertEqual(agent_user.kept(env), ["DW_TOKEN", "DW_TOKEN_LEM", "DW_TOKEN_MINI_AI"])

    def test_a_named_secret_is_kept(self):
        # a gateway session needs the model env's own token
        env = dict.fromkeys(["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"], "1")
        self.assertEqual(agent_user.kept(env, secrets=["ANTHROPIC_AUTH_TOKEN"]), ["ANTHROPIC_AUTH_TOKEN"])

    def test_never_beats_a_named_secret(self):
        env = dict.fromkeys(["GH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"], "1")
        self.assertEqual(agent_user.kept(env, secrets=["GH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"]), [])

    def test_wrap_passes_named_secrets(self):
        env = {"ANTHROPIC_AUTH_TOKEN": "g", "ANTHROPIC_API_KEY": "don", "HARNEST_ROOT": "/r"}
        got = agent_user.wrap(
            ARGV, "tester:verify", env, environ={"AGENT_USERS": "all"}, secrets=["ANTHROPIC_AUTH_TOKEN"]
        )
        self.assertEqual(got[5], "--preserve-env=ANTHROPIC_AUTH_TOKEN,HARNEST_ROOT")

    def test_never_list_wins_over_a_prefix(self):
        self.assertEqual(agent_user.kept({"USER": "don", "LOGNAME": "don", "LANG": "C"}), ["LANG"])


class Roles(unittest.TestCase):
    def test_every_role_prompt_role_is_mapped(self):
        roles = role_prompt_roles()
        self.assertIn("tester", roles)  # the parse found the case arms
        for r in roles | {"retro", "digest", "bench-tester", "judge"}:
            self.assertIn(r, agent_user.CLASSES, r)

    def test_tester_and_regression_are_consumers(self):
        for r in ("tester", "regression", "bench-tester", "judge", "digest"):
            self.assertEqual(agent_user.CLASSES[r], "consumer", r)


class HandOver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name) / "agent-root"
        self.env = {"AGENT_ROOT": str(self.root)}
        self.src = pathlib.Path(self.tmp.name) / ".prompt.tester.verify.md"
        self.src.write_text("prompt")
        self.src.chmod(0o600)

    def tearDown(self):
        self.tmp.cleanup()

    def hand(self, user):
        return agent_user.hand_over(self.src, user, environ=self.env, gid_of=lambda u: os.getgid())

    def test_handoff_dir_is_per_user_under_agent_root(self):
        self.assertEqual(
            agent_user.handoff_dir("harnest-tester", environ=self.env), self.root / "handoff" / "harnest-tester"
        )

    def test_hand_over_copies_with_group_and_mode(self):
        got = self.hand("harnest-tester")
        self.assertEqual(got.parent, self.root / "handoff" / "harnest-tester")
        self.assertTrue(got.name.endswith("." + self.src.name), got.name)
        self.assertEqual(got.read_text(), "prompt")
        self.assertTrue(self.src.exists())  # an MCP config is shared by sessions running at once
        st = os.lstat(got)
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o640)
        self.assertEqual(st.st_gid, os.getgid())

    def test_each_hand_over_is_a_new_file(self):
        self.assertNotEqual(self.hand("harnest-tester"), self.hand("harnest-tester"))

    def test_the_users_dir_is_closed_to_others(self):
        d = self.hand("harnest-agent").parent
        self.assertEqual(stat.S_IMODE(os.lstat(d).st_mode), 0o750)

    def test_refuses_a_symlinked_user_dir(self):
        (self.root / "handoff").mkdir(parents=True)
        elsewhere = pathlib.Path(self.tmp.name) / "elsewhere"
        elsewhere.mkdir()
        (self.root / "handoff" / "harnest-tester").symlink_to(elsewhere)
        with self.assertRaises(agent_user.HandOverError):
            self.hand("harnest-tester")
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_refuses_a_handoff_root_others_can_write(self):
        (self.root / "handoff").mkdir(parents=True)
        (self.root / "handoff").chmod(0o777)
        with self.assertRaises(agent_user.HandOverError):
            self.hand("harnest-tester")

    def test_for_don_the_file_stays_put(self):
        self.assertEqual(self.hand(None), self.src)
        self.assertFalse((self.root / "handoff").exists())


class OpenDrafts(unittest.TestCase):
    """The testers' script-case drafts folder is writable by every session user (harnest#453)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = pathlib.Path(tmp.name) / "dw-contract"

    def mode(self):
        return stat.S_IMODE(self.d.stat().st_mode)

    def test_makes_a_missing_folder_shared_and_sticky(self):
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        self.assertEqual(agent_user.open_drafts(self.d), "")
        self.assertEqual(self.mode(), 0o1777)

    def test_opens_a_folder_only_don_could_write(self):
        self.d.mkdir(mode=0o755)
        (self.d / "C-F1.json").write_text("{}")
        self.assertEqual(agent_user.open_drafts(self.d), "")
        self.assertEqual(self.mode(), 0o1777)
        self.assertEqual((self.d / "C-F1.json").read_text(), "{}")

    def test_never_follows_a_symlink(self):
        there = self.d.parent / "private"
        there.mkdir(mode=0o700)
        self.d.symlink_to(there)
        self.assertIn("not a real directory", agent_user.open_drafts(self.d))
        self.assertEqual(stat.S_IMODE(there.stat().st_mode), 0o700)

    def test_refuses_a_folder_another_user_made(self):
        # its owner could replace any draft in it, sticky or not
        self.d.mkdir(mode=0o755)
        me = os.getuid()
        with mock.patch.object(agent_user.os, "getuid", return_value=me + 1):
            self.assertIn("owned by uid %d" % me, agent_user.open_drafts(self.d))
        self.assertEqual(self.mode(), 0o755)

    def test_a_folder_it_cannot_open_is_said_not_raised(self):
        self.d.mkdir(mode=0o755)
        with mock.patch.object(agent_user.os, "chmod", side_effect=PermissionError("not yours")):
            self.assertIn("not yours", agent_user.open_drafts(self.d))


class FakePw:
    def __init__(self, users):
        self.users = users  # name -> gid

    def getpwnam(self, name):
        if name not in self.users:
            raise KeyError(name)
        return type("P", (), {"pw_name": name, "pw_gid": self.users[name]})()

    def getpwall(self):
        return [self.getpwnam(n) for n in self.users]


class FakeGr:
    def __init__(self, groups):
        self.groups = groups  # gid -> (name, members)

    def getgrgid(self, gid):
        name, mem = self.groups[gid]
        return type("G", (), {"gr_name": name, "gr_mem": list(mem), "gr_gid": gid})()


class CheckedGid(unittest.TestCase):
    def gid(self, users, groups, user="harnest-tester"):
        return agent_user.checked_gid(user, me="don", pw=FakePw(users), gr=FakeGr(groups))

    def test_the_users_own_group(self):
        got = self.gid({"harnest-tester": 502, "don": 20}, {502: ("harnest-consumer", ["don"])})
        self.assertEqual(got, 502)

    def test_refuses_staff(self):
        with self.assertRaises(agent_user.HandOverError):
            self.gid({"harnest-tester": 20, "don": 20}, {20: ("staff", [])})

    def test_refuses_another_group_than_expected(self):
        with self.assertRaises(agent_user.HandOverError):
            self.gid({"harnest-tester": 501, "don": 20}, {501: ("harnest-code", ["don"])})

    def test_refuses_a_group_with_another_member(self):
        with self.assertRaises(agent_user.HandOverError):
            self.gid({"harnest-tester": 502, "don": 20}, {502: ("harnest-consumer", ["don", "harnest-agent"])})

    def test_refuses_another_user_whose_primary_group_it_is(self):
        with self.assertRaises(agent_user.HandOverError):
            self.gid({"harnest-tester": 502, "harnest-agent": 502, "don": 20}, {502: ("harnest-consumer", [])})

    def test_an_unknown_user_refuses(self):
        with self.assertRaises(agent_user.HandOverError):
            self.gid({"don": 20}, {})


class Bench(unittest.TestCase):
    def test_a_tester_bench_replay_runs_as_don(self):
        from unittest import mock

        from harness import tester_bench_session as tbs

        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"AGENT_USERS": "all"}):
            subprocess.run(["git", "init", "-q", d], check=True)
            subprocess.run(
                [
                    "git",
                    "-C",
                    d,
                    "-c",
                    "user.name=t",
                    "-c",
                    "user.email=t@t",
                    "commit",
                    "-q",
                    "--allow-empty",
                    "-m",
                    "x",
                ],
                check=True,
            )
            meta = {"deployed_short": "abc1234", "issue": 1}
            env = tbs._env(meta, pathlib.Path(d), pathlib.Path(d), d, "http://x", "t", "m", pathlib.Path(d), "mini-ai")
        self.assertEqual(env["AGENT_USERS"], "0")


class Cli(unittest.TestCase):
    def cli(self, *args, **env):
        e = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
        e.update(env)
        return subprocess.run(
            ["python3", "-m", "harness.agent_user", *args], cwd=REPO, env=e, capture_output=True, text=True
        )

    def test_prepare_off_prints_cwd_files_and_no_prefix(self):
        p = self.cli("prepare", "tester:verify", "/x/y", "/f1", "/f2")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(), ["/x/y", "/f1", "/f2", "--"])

    def test_prepare_refuses_an_unmapped_role(self):
        p = self.cli("prepare", "mystery:x", "/x", AGENT_USERS="all")
        self.assertEqual(p.returncode, 3)
        self.assertIn("mystery", p.stderr)

    def test_prepare_wraps_and_moves_a_cwd_in_home(self):
        p = self.cli(
            "prepare",
            "--secrets",
            "ANTHROPIC_AUTH_TOKEN",
            "tester:verify",
            str(pathlib.Path.home()),
            AGENT_USERS="consumer",
            AGENT_ROOT="/opt/h",
            ANTHROPIC_AUTH_TOKEN="gw",
            GH_TOKEN="dons",
        )
        lines = p.stdout.splitlines()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(lines[0], "/opt/h")
        pre = lines[lines.index("--") + 1 :]
        self.assertEqual(pre[0], "env")
        s = pre.index("sudo")
        self.assertIn("GH_TOKEN", pre[:s])
        self.assertIn("ANTHROPIC_AUTH_TOKEN", pre[s + 5])
        self.assertEqual(pre[-1], "/opt/h/bin/agent-exec")

    def test_kill_cli_exits_0_for_a_gone_group(self):
        self.assertEqual(self.cli("kill", str(2**22 + 4321), "15", "").returncode, 0)


class Kill(unittest.TestCase):
    def test_kill_group_as_user_uses_sudo(self):
        calls = []
        agent_user.kill_group(4242, 15, "harnest-tester", run=lambda argv, **kw: calls.append(argv))
        self.assertEqual(calls, [["sudo", "-n", "-u", "harnest-tester", "/bin/kill", "-15", "--", "-4242"]])

    def test_kill_group_passes_sudo_only_path(self):
        from unittest import mock

        seen = {}
        with mock.patch.dict(os.environ, {"GH_TOKEN": "dons", "SSH_AUTH_SOCK": "/s", "PATH": "/p"}):
            agent_user.kill_group(4242, 15, "harnest-tester", run=lambda argv, **kw: seen.update(kw))
        self.assertEqual(seen["env"], {"PATH": "/p"})

    def test_kill_group_without_user_ignores_a_missing_group(self):
        agent_user.kill_group(2**22 + 12345, 15, None)  # no such group: no exception


FAKE_SUDO = """#!/bin/bash
printf '%s\\n' "$*" >> "{log}"
[ -n "{fail}" ] && {{ echo "sudo: a password is required" >&2; exit 1; }}
if [ "$4" = /bin/kill ]; then shift 3; exec "$@"; fi
while [ $# -gt 0 ]; do case "$1" in */agent-exec) shift; break ;; esac; shift; done
exec "$@"
"""

STUB_CLAUDE = """#!/bin/bash
env > "{d}/claude-env"
pwd -P > "{d}/claude-cwd"
printf '%s\\n' "$@" > "{d}/claude-args"
prev=""
for a in "$@"; do
  [ "$prev" = --append-system-prompt-file ] && cat "$a" > "{d}/claude-prompt"
  [ "$prev" = --mcp-config ] && cat "$a" > "{d}/claude-mcp"
  prev="$a"
done
case "$*" in *HARNEST-PREFLIGHT*)
  echo '{{"type":"system","subtype":"init","mcp_servers":[{{"name":"dw","status":"connected"}}]}}'; sleep 30 ;;
esac
echo '{{"type":"result","subtype":"success","num_turns":1,"duration_ms":10,"total_cost_usd":0.01,"usage":{{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}}}'
"""


class Sessions(unittest.TestCase):
    """session.run, mcp_status and _kill_group through the seam, with a fake
    sudo (logs its argv, then runs what follows agent-exec as this user) and
    a stub claude that records its env, cwd, args and the files it was given."""

    def setUp(self):
        from unittest import mock

        from harness import outcome, providers, session

        self.session, self.outcome, self.providers = session, outcome, providers
        self.tmp = tempfile.TemporaryDirectory()
        self.d = pathlib.Path(os.path.realpath(self.tmp.name))
        self.bin = self.d / "bin"
        self.bin.mkdir()
        self.root = self.d / "agent-root"
        self.sudo_log = self.d / "sudo.log"
        self.write_sudo()
        claude = self.bin / "claude"
        claude.write_text(STUB_CLAUDE.format(d=self.d))
        claude.chmod(0o755)
        self.prompt = self.d / ".prompt.tester.verify.md"
        self.prompt.write_text("the prompt")
        self.mcp = self.d / ".mcp.1.json"
        self.mcp.write_text('{"token":"t"}')
        self.said = []
        self.log = type("L", (), {"say": staticmethod(self.said.append), "append": staticmethod(lambda t: None)})()
        env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "AGENT_USERS": "all",
            "AGENT_ROOT": str(self.root),
            "GH_TOKEN": "dons-gh",
            "SSH_AUTH_SOCK": "/dons/agent",
            "ANTHROPIC_API_KEY": "dons-key",
            "HOME": str(self.d),
        }
        self.patches = [
            mock.patch.dict(os.environ, env, clear=False),
            mock.patch.object(agent_user, "checked_gid", lambda u: os.getgid()),
            mock.patch.object(session, "stop_on_sigterm", lambda: None),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def write_sudo(self, fail=""):
        sudo = self.bin / "sudo"
        sudo.write_text(FAKE_SUDO.format(log=self.sudo_log, fail=fail))
        sudo.chmod(0o755)

    def run_session(self, label="tester:verify", role=None, cwd=None, model_set=None, mcp=None, session_env=None):
        me = self.providers.ModelEnv(label="m", set=model_set or {"ANTHROPIC_MODEL": "x"})
        self.last = self.d / "last"
        kw = {"role": role} if role else {}
        return self.session.run(
            label,
            "t",
            cwd or str(self.d),
            self.prompt,
            "x",
            ["--mcp-config", mcp or str(self.mcp)],
            model_env=me,
            session_env={"HARNEST_ROLE": "tester", **(session_env or {})},
            logs=str(self.d),
            last=str(self.last),
            log=self.log,
            retry_pause=0,
            sleep=lambda s: None,
            **kw,
        )

    def sudo_lines(self):
        return self.sudo_log.read_text().splitlines() if self.sudo_log.exists() else []

    def claude_env(self):
        return dict(l.split("=", 1) for l in (self.d / "claude-env").read_text().splitlines() if "=" in l)

    def test_attempt_wraps_as_the_roles_user(self):
        self.run_session()
        first = self.sudo_lines()[0]
        self.assertTrue(first.startswith("-n -u harnest-tester -H --preserve-env="), first)
        self.assertIn(f"{self.root}/bin/agent-exec claude -p x", first)
        self.assertTrue(self.outcome.ok(str(self.last)))

    def test_the_agent_gets_none_of_dons_credentials(self):
        self.run_session(model_set={"ANTHROPIC_MODEL": "x", "ANTHROPIC_AUTH_TOKEN": "gw"})
        env = self.claude_env()
        for k in ("GH_TOKEN", "SSH_AUTH_SOCK", "ANTHROPIC_API_KEY"):
            self.assertNotIn(k, env)
        self.assertEqual(env.get("ANTHROPIC_AUTH_TOKEN"), "gw")  # the model env's own, named
        self.assertEqual(env.get("HARNEST_ROLE"), "tester")

    def test_prompt_and_mcp_config_are_handed_over_and_removed(self):
        self.run_session()
        args = (self.d / "claude-args").read_text().splitlines()
        handed = self.root / "handoff" / "harnest-tester"
        p = pathlib.Path(args[args.index("--append-system-prompt-file") + 1])
        m = pathlib.Path(args[args.index("--mcp-config") + 1])
        self.assertEqual((p.parent, m.parent), (handed, handed))
        self.assertEqual((self.d / "claude-prompt").read_text(), "the prompt")
        self.assertEqual((self.d / "claude-mcp").read_text(), '{"token":"t"}')
        self.assertEqual(list(handed.iterdir()), [])  # copies gone once the session ends
        self.assertTrue(self.mcp.exists())  # the shared original stays

    def test_the_env_names_the_handed_over_mcp_config(self):
        # ui-check and contract/run.py read the token from the file HARNEST_MCP_CONFIG names, and
        # don's own is 0600 (run_claude_session does the same)
        self.run_session(session_env={"HARNEST_MCP_CONFIG": str(self.mcp)})
        args = (self.d / "claude-args").read_text().splitlines()
        self.assertEqual(self.claude_env().get("HARNEST_MCP_CONFIG"), args[args.index("--mcp-config") + 1])

    def test_the_env_keeps_an_mcp_config_that_was_not_handed_over(self):
        self.run_session(session_env={"HARNEST_MCP_CONFIG": "/some/other.json"})
        self.assertEqual(self.claude_env().get("HARNEST_MCP_CONFIG"), "/some/other.json")

    def test_off_the_env_names_the_original_mcp_config(self):
        os.environ["AGENT_USERS"] = "0"
        self.run_session(session_env={"HARNEST_MCP_CONFIG": str(self.mcp)})
        self.assertEqual(self.claude_env().get("HARNEST_MCP_CONFIG"), str(self.mcp))

    def test_an_inline_mcp_config_is_passed_as_it_is(self):
        # claude takes JSON there as well as a path; the delegate has no server at all
        self.run_session(label="delegate:rule", mcp='{"mcpServers":{}}')
        self.assertTrue(self.outcome.ok(str(self.last)), self.said)
        args = (self.d / "claude-args").read_text().splitlines()
        self.assertEqual(args[args.index("--mcp-config") + 1], '{"mcpServers":{}}')

    def test_a_cwd_in_dons_home_starts_from_agent_root(self):
        self.root.mkdir()
        self.run_session(cwd=str(pathlib.Path.home()))
        self.assertEqual((self.d / "claude-cwd").read_text().strip(), str(self.root))

    def test_explicit_role_beats_the_label(self):
        self.run_session(label="regression-mini-ai:smoke.1", role="regression")
        self.assertIn("-u harnest-tester", self.sudo_lines()[0])

    def test_unmapped_role_never_starts(self):
        self.run_session(label="mystery:x")
        self.assertEqual(self.sudo_lines(), [])
        self.assertFalse((self.d / "claude-env").exists())
        self.assertTrue(any("not started" in s for s in self.said), self.said)

    def test_wrap_failure_fails_closed(self):
        self.write_sudo(fail="1")
        self.run_session()
        self.assertFalse(self.outcome.ok(str(self.last)))
        self.assertFalse((self.d / "claude-env").exists())  # never run unwrapped

    def test_off_runs_as_don_without_sudo(self):
        os.environ["AGENT_USERS"] = "0"
        self.run_session()
        self.assertEqual(self.sudo_lines(), [])
        self.assertTrue(self.outcome.ok(str(self.last)))
        self.assertEqual(self.claude_env().get("GH_TOKEN"), "dons-gh")  # unchanged from today

    def test_kill_group_goes_through_sudo_for_an_agent(self):
        import subprocess

        p = subprocess.Popen(["sleep", "30.6"], start_new_session=True)
        p.agent_user = "harnest-tester"
        self.session._kill_group(p)
        self.assertIn(f"-n -u harnest-tester /bin/kill -15 -- -{p.pid}", self.sudo_lines())
        self.assertIsNotNone(p.poll())

    def test_a_normal_exit_as_an_agent_still_kills_what_is_left_of_its_group(self):
        # a background process the session left would otherwise write its tree during the landing
        os.environ["AGENT_USERS"] = "consumer"
        self.run_session()
        self.assertTrue(self.outcome.ok(str(self.last)))
        lines = self.sudo_lines()
        self.assertTrue(lines[0].startswith("-n -u harnest-tester -H"), lines)
        self.assertTrue(any(l.startswith("-n -u harnest-tester /bin/kill -9 -- -") for l in lines), lines)

    def test_mcp_status_wraps_and_kills_as_the_user(self):
        os.environ["AGENT_USERS"] = "consumer"
        env = {"PATH": os.environ["PATH"], "HARNEST_ROLE": "regression", "GH_TOKEN": "dons-gh"}
        got = self.session.mcp_status(["--mcp-config", str(self.mcp)], env=env, cwd=str(self.d), role="regression")
        self.assertEqual(got, "connected")
        lines = self.sudo_lines()
        self.assertTrue(lines[0].startswith("-n -u harnest-tester -H"), lines)
        self.assertTrue(any("/bin/kill -9 --" in l for l in lines), lines)
        self.assertNotIn("GH_TOKEN", self.claude_env())


if __name__ == "__main__":
    unittest.main()


class PluginTree(unittest.TestCase):
    def test_off_has_no_export(self):
        self.assertIsNone(agent_user.plugin_tree("lem", {"AGENT_USERS": "0"}))

    def test_on_is_under_agent_root_plugins(self):
        for mode in ("consumer", "all"):
            self.assertEqual(
                "/srv/h/plugins/mini-ai",
                agent_user.plugin_tree("mini-ai", {"AGENT_USERS": mode, "AGENT_ROOT": "/srv/h"}),
            )


def _account(name):
    try:
        pwd.getpwnam(name)
    except KeyError:
        return False
    return subprocess.run(["sudo", "-n", "-u", name, "/usr/bin/true"], capture_output=True, cwd="/tmp").returncode == 0


class ShareTree(unittest.TestCase):
    """A suite tree's working files are the session user's to edit; its git
    metadata is never theirs (a writable gitdir lets an agent run code as
    don through commondir)."""

    def test_working_files_are_shared_and_git_metadata_is_not(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            run = lambda *a: subprocess.run(a, check=True, capture_output=True)
            run("git", "init", "-q", f"{d}/h")
            os.makedirs(f"{d}/h/sub")
            open(f"{d}/h/sub/f.md", "w").write("x\n")
            run("git", "-C", f"{d}/h", "add", "-A")
            run("git", "-C", f"{d}/h", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
            run("git", "-C", f"{d}/h", "worktree", "add", "-q", "--detach", f"{d}/t")
            old = os.umask(0o022)
            try:
                agent_user.share_tree(f"{d}/t", "someone", gid_of=lambda u: os.getgid())
            finally:
                os.umask(old)
            mode = lambda p: stat.S_IMODE(os.lstat(p).st_mode)
            self.assertEqual(0o060, mode(f"{d}/t/sub/f.md") & 0o060)
            # setgid and group rwx, not sticky: Claude Code saves by renaming over a
            # don-owned file (harnest#445); the pin, not the directory, keeps .git out
            self.assertEqual(0o2070, mode(f"{d}/t/sub") & 0o3070)
            self.assertEqual(0o2070, mode(f"{d}/t") & 0o3070)
            self.assertEqual(0, mode(f"{d}/t/.git") & 0o020)  # the pointer file
            for root, dirs, files in os.walk(f"{d}/h/.git"):
                for n in dirs + files:
                    self.assertEqual(0, mode(os.path.join(root, n)) & 0o020, os.path.join(root, n))

    @unittest.skipUnless(_account("harnest-tester"), "needs the harnest-tester account (R18 setup)")
    def test_a_git_dir_the_agent_swaps_in_is_never_read_by_the_pinned_git(self):
        # the attack, as harnest-tester through sudo: fill a don-owned subdirectory with a
        # repo whose config runs a command, drop the .git pointer, rename the subdirectory
        # to .git. Without the sticky bit (harnest#445) it succeeds on disk; Don's git in
        # the tree is pinned to harnest's gitdir and never runs it. A plain git does.
        from harness import gitops, suite_tree

        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            d = os.path.realpath(d)
            run = lambda *a: subprocess.run(a, check=True, capture_output=True)
            run("git", "init", "-q", f"{d}/h")
            os.makedirs(f"{d}/h/sub")
            open(f"{d}/h/sub/f", "w").write("x\n")
            run("git", "-C", f"{d}/h", "add", "-A")
            run("git", "-C", f"{d}/h", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
            run("git", "-C", f"{d}/h", "worktree", "add", "-q", "--detach", f"{d}/t")
            os.chmod(d, 0o755)
            agent_user.share_tree(f"{d}/t", "harnest-tester")
            attack = (
                f"cd {d}/t && mkdir -p sub/refs sub/objects && echo 'ref: refs/heads/main' > sub/HEAD"
                f" && printf '[core]\\n\\trepositoryformatversion = 0\\n\\tfsmonitor = touch {d}/PWNED; false\\n'"
                " > sub/config && rm -f .git && mv sub .git"
            )
            p = subprocess.run(
                ["sudo", "-n", "-u", "harnest-tester", "-H", "/bin/bash", "-c", attack],
                capture_output=True,
                text=True,
                cwd="/tmp",
            )
            self.assertEqual(0, p.returncode, p.stdout + p.stderr)
            pin = suite_tree._gitdir(f"{d}/h", f"{d}/t")
            self.assertIsNotNone(pin)
            with gitops.pinned(f"{d}/t", *pin):
                st = gitops.git("-C", f"{d}/t", "status", "--porcelain")
            self.assertEqual(0, st.returncode, st.stderr)
            self.assertFalse(os.path.exists(f"{d}/PWNED"), "Don's pinned git ran the swapped-in config")
            # why a kept tree is inspected with --git-dir, never a plain git
            subprocess.run(["git", "-C", f"{d}/t", "status"], capture_output=True)
            self.assertTrue(os.path.exists(f"{d}/PWNED"))
            subprocess.run(["sudo", "-n", "-u", "harnest-tester", "/bin/rm", "-rf", f"{d}/t/.git"], cwd="/tmp")

    def test_the_main_checkouts_git_dir_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            agent_user.share_tree(d, "someone", gid_of=lambda u: os.getgid())
            self.assertEqual(0, stat.S_IMODE(os.lstat(f"{d}/.git/config").st_mode) & 0o020)


@unittest.skipUnless(_account("harnest-tester"), "needs the harnest-tester account (R18 setup)")
class LandAsTester(unittest.TestCase):
    """The whole suite-tree cycle with the tester as a real second user: make, share_tree,
    the tester edits the suite file, adds a contract case in a new directory, then land (with a
    collision, so the case is renumbered), remove, and make again on the same slot."""

    def as_tester(self, d, script):
        # through this checkout's agent-exec (its umask), copied where the tester can run it
        b = f"{d}/bin"
        os.makedirs(f"{b}/route")
        for f in ("agent-exec", "gh-route"):
            shutil.copy(REPO / "scripts" / f, b)
        os.symlink("../gh-route", f"{b}/route/gh")
        os.chmod(b, 0o755)
        return subprocess.run(
            ["sudo", "-n", "-u", "harnest-tester", "-H", f"{b}/agent-exec", "/bin/bash", "-c", script],
            capture_output=True,
            text=True,
            cwd="/tmp",
        )

    def test_a_tree_the_tester_wrote_lands_and_is_removed(self):
        import threading

        from harness import suite_tree

        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            d = os.path.realpath(d)
            os.chmod(d, 0o755)
            h = f"{d}/h"
            run = lambda *a: subprocess.run(a, check=True, capture_output=True, text=True).stdout.strip()
            run("git", "init", "-q", "-b", "main", h)
            open(f"{h}/regression-suite-complete.md", "w").write("### C-F001 — one\ncleanup: none.\n")
            run("git", "-C", h, "add", "-A")
            run("git", "-C", h, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
            base_dir = f"{d}/wt"
            os.makedirs(base_dir)
            os.chmod(base_dir, 0o755)
            tree = suite_tree.make(h, "s1", base_dir=base_dir)
            agent_user.share_tree(tree.path, "harnest-tester")
            p = self.as_tester(
                d,
                # saved the way Claude Code's Edit/Write save: a temp file renamed over the
                # suite file, which Don owns (harnest#445)
                f"cd {tree.path} && cp regression-suite-complete.md s.tmp"
                " && printf '\\n### C-F002 — two\\ncleanup: none.\\n' >> s.tmp"
                " && mv -f s.tmp regression-suite-complete.md"
                """ && mkdir -p contract/cases && echo '{"case": "C-F002"}' > contract/cases/C-F002.json""",
            )
            self.assertEqual(0, p.returncode, p.stderr)
            # main moves on with its own C-F002 first: the tester's is renumbered
            with open(f"{h}/regression-suite-complete.md", "a") as f:
                f.write("\n### C-F002 — main's\ncleanup: none.\n")
            run("git", "-C", h, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "main's")
            said = []
            got = suite_tree.land(h, tree, "tester: add", "T", "t@t", said.append, threading.Lock())
            self.assertEqual("landed", got, said)
            main = run("git", "-C", h, "show", "main:regression-suite-complete.md")
            self.assertIn("### C-F003 — two", main)
            self.assertEqual('{"case": "C-F003"}', run("git", "-C", h, "show", "main:contract/cases/C-F003.json"))
            suite_tree.remove(h, tree.path)
            self.assertFalse(os.path.exists(tree.path), "remove() left the tester's files")
            again = suite_tree.make(h, "s1", base_dir=base_dir, say=said.append)
            self.assertEqual(run("git", "-C", h, "rev-parse", "main"), again.base)
