"""harness/agent_user.py: the R18 seam that runs a session as harnest-agent
or harnest-tester instead of don (docs/superpowers/specs/2026-12-14-r18-agent-users.md)."""

import os
import pathlib
import re
import stat
import tempfile
import unittest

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
        self.groups = []

    def tearDown(self):
        self.tmp.cleanup()

    def hand(self, user):
        return agent_user.hand_over(
            self.src,
            user,
            environ=self.env,
            chgrp=lambda path, group: self.groups.append((str(path), group)),
            group_of=lambda u: {"harnest-tester": "harnest-consumer", "harnest-agent": "harnest-code"}[u],
        )

    def test_handoff_dir_is_per_user_under_agent_root(self):
        self.assertEqual(
            agent_user.handoff_dir("harnest-tester", environ=self.env), self.root / "handoff" / "harnest-tester"
        )

    def test_hand_over_sets_group_and_mode(self):
        got = self.hand("harnest-tester")
        self.assertEqual(got, self.root / "handoff" / "harnest-tester" / self.src.name)
        self.assertEqual(got.read_text(), "prompt")
        self.assertFalse(self.src.exists())
        self.assertEqual(stat.S_IMODE(os.stat(got).st_mode), 0o640)
        self.assertIn((str(got), "harnest-consumer"), self.groups)

    def test_the_users_dir_is_closed_to_others(self):
        got = self.hand("harnest-agent")
        d = got.parent
        self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o750)
        self.assertIn((str(d), "harnest-code"), self.groups)

    def test_for_don_the_file_stays_put(self):
        self.assertEqual(self.hand(None), self.src)
        self.assertTrue(self.src.exists())
        self.assertEqual(self.groups, [])


class Kill(unittest.TestCase):
    def test_kill_group_as_user_uses_sudo(self):
        calls = []
        agent_user.kill_group(4242, 15, "harnest-tester", run=lambda argv, **kw: calls.append(argv))
        self.assertEqual(calls, [["sudo", "-n", "-u", "harnest-tester", "/bin/kill", "-15", "--", "-4242"]])

    def test_kill_group_without_user_ignores_a_missing_group(self):
        agent_user.kill_group(2**22 + 12345, 15, None)  # no such group: no exception


if __name__ == "__main__":
    unittest.main()
