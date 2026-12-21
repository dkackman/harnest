"""harness/bench_status.py: is a replay bench stale against the prompt and model it measures (harnest#434)."""

import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

from harness import bench_status as bs
from harness.tester_cases import case_set_id

ROOT = pathlib.Path(__file__).resolve().parents[2]


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


class Repo:
    """A throwaway harness checkout: the implementer's prompt files and a bench results file."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "t@example.com")
        git(self.root, "config", "user.name", "t")
        for f in bs.prompt_files("implementer"):
            self.write(f, "v1\n")
        self.commit("prompt v1")

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, msg):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", msg)
        return git(self.root, "rev-parse", "--short", "HEAD")

    def rows(self, role, rows):
        self.write(bs.BENCHES[role]["results"], "".join(json.dumps(r) + "\n" for r in rows))

    def close(self):
        self.tmp.cleanup()


def row(prompt, model="claude-sonnet-5-5", at="2026-10-25T13:52:14Z", label="x"):
    return {"label": label, "at": at, "prompt": prompt, "model": model}


class BenchStatus(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)

    def test_prompt_commit_after_last_row_is_stale_with_count(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base)])
        self.repo.write("agents/implementer/core.md", "v2\n")
        self.repo.commit("prompt v2")
        self.repo.write("agents/implementer/fix.md", "v2\n")
        self.repo.commit("fix v2")
        s = bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")
        self.assertEqual(s["state"], "stale")
        self.assertEqual(s["prompt_commits"], 2)
        self.assertFalse(s["model_changed"])

    def test_commit_outside_the_prompt_files_does_not_count(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base)])
        self.repo.write("agents/implementer/triage.md", "other kind\n")
        self.repo.commit("triage only")
        s = bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")
        self.assertEqual(s["state"], "current")
        self.assertEqual(s["prompt_commits"], 0)

    def test_model_default_change_is_stale(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base)])
        s = bs.status(self.repo.root, "implementer", "claude-fable-5-2")
        self.assertEqual(s["state"], "stale")
        self.assertTrue(s["model_changed"])

    def test_alias_in_old_row_counts_as_changed(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base, model="sonnet")])
        self.assertTrue(bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")["model_changed"])

    def test_closest_prompt_wins_over_a_later_rerun_of_an_older_prompt(self):
        # A before/after comparison benches the old prompt after the new one (R1 did, 2026-10-25).
        old = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.write("agents/implementer/core.md", "v2\n")
        new = self.repo.commit("prompt v2")
        self.repo.rows("implementer", [row(new, at="2026-10-25T10:00:00Z"), row(old, at="2026-10-25T13:00:00Z")])
        s = bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")
        self.assertEqual(s["last"]["prompt"], new)
        self.assertEqual(s["state"], "current")

    def test_a_row_on_the_current_model_wins_over_a_closer_prompt_on_another(self):
        old = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.write("agents/implementer/core.md", "v2\n")
        new = self.repo.commit("prompt v2")
        self.repo.rows("implementer", [row(new, model="claude-fable-5-2"), row(old)])
        s = bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")
        self.assertEqual(s["last"]["prompt"], old)
        self.assertFalse(s["model_changed"])
        self.assertEqual(s["prompt_commits"], 1)

    def test_unknown_rows_are_skipped_when_a_known_one_exists(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row("0000000", at="2026-11-01T00:00:00Z"), row(base)])
        self.assertEqual(bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")["state"], "current")

    def test_dirty_prompt_id_counts_from_its_commit(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base + "+dirty")])
        self.assertEqual(bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")["prompt_commits"], 0)

    def test_unknown_prompt_commit_is_unknown_not_current(self):
        self.repo.rows("implementer", [row("0000000")])
        s = bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")
        self.assertEqual(s["state"], "unknown")
        self.assertIsNone(s["prompt_commits"])

    def test_no_rows_is_none(self):
        s = bs.status(self.repo.root, "tester", "claude-opus-5-5")
        self.assertEqual(s["state"], "none")

    def test_render_stale_names_role_date_label_and_counts(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base, label="post-hardening@" + base)])
        self.repo.write("agents/implementer/core.md", "v2\n")
        self.repo.commit("prompt v2")
        text = bs.render(
            [
                bs.status(self.repo.root, "implementer", "claude-sonnet-5-5"),
                bs.status(self.repo.root, "tester", "claude-opus-5-5"),
            ]
        )
        self.assertIn("## Benches: due when what they measure changed", text)
        self.assertIn(
            "- implementer: stale. Last bench 2026-10-25 (post-hardening@" + base + ", claude-sonnet-5-5).", text
        )
        self.assertIn("1 commit to agents/implementer/{core,fix}.md since", text)
        self.assertIn("Model: unchanged.", text)
        self.assertIn("- tester: no bench yet (harnest#432).", text)

    def _tester_bench(self, active, ran):
        """Tester rows of one label covering `ran`, with `active` cases on disk; prompt files committed."""
        for f in bs.prompt_files("tester"):
            self.repo.write(f, "v1\n")
        for c in active:
            self.repo.write(f"bench/tester-cases/{c}/meta.json", "{}")
        self.repo.write("bench/tester-cases/retired/old/meta.json", "{}")
        base = self.repo.commit("tester prompt")
        self.repo.rows("tester", [dict(row(base, model="claude-opus-5-5", label="L"), case=c) for c in ran])

    def test_rows_without_case_set_use_their_labels_cases(self):
        self._tester_bench(["a", "b"], ["a", "b"])
        s = bs.status(self.repo.root, "tester", "claude-opus-5-5")
        self.assertFalse(s["case_set_changed"])
        self.assertEqual(s["state"], "current")

    def test_a_new_case_makes_the_tester_stale(self):
        self._tester_bench(["a", "b", "c"], ["a", "b"])
        s = bs.status(self.repo.root, "tester", "claude-opus-5-5")
        self.assertTrue(s["case_set_changed"])
        self.assertEqual(s["state"], "stale")
        self.assertIn("case set changed", bs.render([s]))

    def _stamp(self, rows, ids):
        return [dict(r, case_set=case_set_id(ids)) for r in rows]

    def _ran(self, active, ran):
        self._tester_bench(active, ran)
        return bs.read_rows(self.repo.root / bs.BENCHES["tester"]["results"])

    def test_a_stamped_id_counts_only_if_its_rows_cover_it(self):
        rows = self._ran(["a", "b"], ["a"])
        self.repo.rows("tester", self._stamp(rows, ["a", "b"]))  # stamped full, ran only a
        s = bs.status(self.repo.root, "tester", "claude-opus-5-5")
        self.assertTrue(s["case_set_changed"])
        self.assertEqual(s["state"], "stale")

    def test_a_subset_run_stamped_with_its_own_cases_is_stale(self):
        rows = self._ran(["a", "b"], ["a"])
        self.repo.rows("tester", self._stamp(rows, ["a"]))
        s = bs.status(self.repo.root, "tester", "claude-opus-5-5")
        self.assertTrue(s["case_set_changed"])
        self.assertIn("The case set changed.", bs.render([s]))

    def test_a_full_stamped_run_is_current(self):
        rows = self._ran(["a", "b"], ["a", "b"])
        self.repo.rows("tester", self._stamp(rows, ["a", "b"]))
        self.assertEqual(bs.status(self.repo.root, "tester", "claude-opus-5-5")["state"], "current")

    def test_a_later_partial_run_at_the_same_prompt_and_model_does_not_hide_a_full_one(self):
        self._tester_bench(["a", "b"], ["a", "b"])
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        kw = dict(model="claude-opus-5-5")
        full = [dict(row(base, label="full", at="2026-12-01T00:00:00Z", **kw), case=c) for c in "ab"]
        part = [dict(row(base, label="part", at="2026-12-02T00:00:00Z", **kw), case="a")]
        self.repo.rows("tester", self._stamp(full, ["a", "b"]) + self._stamp(part, ["a", "b"]))
        s = bs.status(self.repo.root, "tester", "claude-opus-5-5")
        self.assertEqual(s["last"]["label"], "full")
        self.assertEqual(s["state"], "current")

    def test_implementer_status_has_no_case_set(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base)])
        self.assertNotIn("case_set_changed", bs.status(self.repo.root, "implementer", "claude-sonnet-5-5"))

    def test_render_all_current_is_one_line(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base)])
        text = bs.render([bs.status(self.repo.root, "implementer", "claude-sonnet-5-5")])
        self.assertEqual(text.strip(), "Benches: current.")

    def test_render_model_change_names_both_ids(self):
        base = git(self.repo.root, "rev-parse", "--short", "HEAD")
        self.repo.rows("implementer", [row(base)])
        text = bs.render([bs.status(self.repo.root, "implementer", "claude-fable-5-2")])
        self.assertIn("Model: claude-sonnet-5-5 then, claude-fable-5-2 now.", text)


class PromptFilesMatchRolePrompt(unittest.TestCase):
    """The bench must count the files role_prompt assembles for the kind it replays, or the verdict drifts."""

    def test_model_now_reads_the_checkouts_remembered_model(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "logs").mkdir()
            (root / "logs" / "loop.settings").write_text(
                "# comment\nAGENT_USERS=all\nTESTER_MODEL=claude-fable-5-2\nIMPLEMENTER_MODEL=$(touch x)\nPATH=/tmp\n"
            )
            env = {k: v for k, v in os.environ.items() if not k.endswith("_MODEL")}
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(bs.model_now(root, "tester"), "claude-fable-5-2")
                # a value that is not a plain word is not a model: the default stands
                self.assertEqual(bs.model_now(root, "implementer"), "claude-sonnet-5-6")
                self.assertEqual(bs.remembered_models(root), {"TESTER_MODEL": "claude-fable-5-2"})
            with mock.patch.dict(os.environ, {**env, "TESTER_MODEL": "claude-opus-5-5"}, clear=True):
                self.assertEqual(bs.model_now(root, "tester"), "claude-opus-5-5")
            with mock.patch.dict(os.environ, {**env, "TESTER_MODEL": ""}, clear=True):
                # set empty drops the remembered one, as in loop.zsh
                self.assertEqual(bs.model_now(root, "tester"), "claude-opus-5-6")
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(bs.model_now(root / "none", "tester"), "claude-opus-5-6")

    def test_each_bench_matches_providers_role_prompt(self):
        src = (ROOT / "providers.sh").read_text()
        for role, b in bs.BENCHES.items():
            m = re.search(rf"^\s*{role}:{b['kind']}\)\s+set -- ([^;]+);;", src, re.M)
            self.assertIsNotNone(m, f"{role}:{b['kind']} not in role_prompt")
            want = [f"agents/{role}/{p}.md" for p in m.group(1).split()]
            self.assertEqual(bs.prompt_files(role), want)


if __name__ == "__main__":
    unittest.main()
