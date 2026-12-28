"""lib/ui_invariant.py: the check a UI refactor ticket names (R20).

python3 -m unittest tests.py.test_ui_invariant -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))
import ui_invariant as ui  # noqa: E402

# Stand-ins for the tools, which read the tree they are run in: a line `bad` in a source is a finding
WALK = """
const fs = require('fs'), path = require('path');
const walk = (d) => fs.readdirSync(d, {withFileTypes: true}).flatMap((e) => e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
const bad = (d) => walk(d).flatMap((f) => fs.readFileSync(f, 'utf8').split('\\n').map((l, i) => [f, i + 1, l]).filter((x) => x[2] === 'bad'));
"""
ESLINT = (
    WALK
    + """
const a = process.argv, rule = Object.keys(JSON.parse(a[a.indexOf('--rule') + 1]))[0], roots = a.slice(a.indexOf('--') + 1);
if (!a.includes('--no-inline-config')) process.exit(3);
if (rule === 'no/plugin') { console.error('could not find plugin "no"'); process.exit(2); }
const m = (r, line, extra) => ({ruleId: r, line, message: r === 'gone' ? "Definition for rule 'gone' not found." : 'no ' + r, ...extra});
console.log(JSON.stringify(roots.flatMap((r) => bad(r)).map(([f, l]) => ({filePath: path.resolve(f),
  messages: [m('other', 1), m(rule, l, rule === 'fatal' ? {fatal: true} : {})]}))));
"""
)
CHECK = (
    WALK
    + """
const cfg = JSON.parse(fs.readFileSync(process.argv[process.argv.indexOf('--tsconfig') + 1]));
fs.readFileSync('../dw/schema.json');  // the UI's tests import from the rest of the repository
if (cfg.crash) { console.log('1 START "x"'); process.exit(1); }
const found = cfg.strict ? bad('src') : [];
for (const [f, l] of found) console.log(`1 ERROR "${f}" ${l}:1 "no bad"`);
console.log(`1 COMPLETED 2 FILES ${found.length} ERRORS 0 WARNINGS 1 FILES_WITH_PROBLEMS`);
"""
)
METRICS = """
import { readdirSync, readFileSync } from 'node:fs'
const n = readdirSync('src').filter((f) => readFileSync('src/' + f, 'utf8').includes('bad'))
console.log(JSON.stringify({ bad_files: n.length, detail: { bad_files: n } }))
"""


def block(check, after="close", claim="nothing is bad"):
    return f"Some text.\n\nUI invariant: {claim}\nCheck: {check}\nAfter review: {after}\n"


class Parse(unittest.TestCase):
    def test_the_menu(self):
        got = ui.parse(block("no-match `a|b\\b` in `ui/src/**/*.ts` `!ui/src/x.ts`"))
        self.assertEqual((got["kind"], got["pattern"]), ("no-match", "a|b\\b"))
        self.assertEqual(got["paths"], ["ui/src/**/*.ts", "!ui/src/x.ts"])
        self.assertEqual((got["claim"], got["after"]), ("nothing is bad", "close"))
        self.assertEqual(ui.parse(block("types `tsconfig.strict.json`"))["tsconfig"], "tsconfig.strict.json")
        got = ui.parse(block("eslint `@typescript-eslint/no-explicit-any` in `ui/src/lib/editor/`", "Tester"))
        self.assertEqual((got["rule"], got["after"]), ("@typescript-eslint/no-explicit-any", "tester"))
        self.assertEqual(ui.parse(block("metric `import_cycles` at most 3"))["most"], 3)

    def test_written_as_markdown(self):
        body = "- **UI invariant:** x\r\n- **Check:** types `tsconfig.json`\r\n- **After review:** close.\r\n"
        self.assertEqual(ui.parse(body)["after"], "close")
        for body in (  # how the lead's own instructions show them
            "`UI invariant:` x\n`Check:` types `tsconfig.json`\n`After review:` `close`",
            "### UI invariant: x\n### Check: types `tsconfig.json`\n### After review: close",
            "1. UI invariant: x\n2. **Check**: `` types `tsconfig.json` ``\n3. After review: **close**",
        ):
            self.assertEqual((ui.parse(body)["kind"], ui.parse(body)["after"]), ("types", "close"), body)

    def test_what_it_refuses(self):
        for check in (
            "run `rm -rf /`",
            "types `../tsconfig.json`",
            "types `tsconfig.json` `--project`",
            "no-match `x`",
            "no-match `x` in `dw/**`",
            "no-match `x` in `ui/../dw`",
            "no-match `x` in `!ui/src/a.ts`",
            "no-match `x` in `ui/src` and more",
            "no-match `x` in `ui/$(id)`",
            "no-match `x` in `ui//etc`",
            "no-match `x` in `ui`",
            "eslint `x y` in `ui/src`",
            "eslint `no-var` in `!ui/src`",
            "eslint `no-var` in `ui//etc`",
            "eslint `--fix` in `ui/src`",
            "metric `x` at most -1",
            "metric `x`",
            "no-match `x` in `ui/src`; types `tsconfig.json`",
        ):
            with self.assertRaises(ui.Unusable, msg=check):
                ui.parse(block(check))
        good = "types `tsconfig.json`"
        for body in ("", None, block(good, "Don"), block(good, ""), block(good) + block(good), "Check: " + good):
            with self.assertRaises(ui.Unusable, msg=body):
                ui.parse(body)


class Run(unittest.TestCase):
    """A dw checkout with two commits: the first bad, the second clean."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.t = Path(cls.tmp.name) / "dw"
        mods = cls.t / "ui" / "node_modules"
        for rel, text in {
            "dw/schema.json": "{}",
            ".gitignore": "ui/node_modules/\n",
            "ui/scripts/arch-metrics.mjs": METRICS,
            "ui/src/a.ts": "ok\nbad\n",
            "ui/src/b.ts": "ok\n",
            "ui/node_modules/eslint/package.json": '{"version": "0"}',
            "ui/node_modules/eslint/bin/eslint.js": ESLINT,
            "ui/node_modules/svelte-check/bin/svelte-check": CHECK,
        }.items():
            (cls.t / rel).parent.mkdir(parents=True, exist_ok=True)
            (cls.t / rel).write_text(text)
        cls.assertTrue(mods.is_dir(), "tools")
        cls.git("init", "-q")
        cls.commit("bad")
        cls.base = cls.git("rev-parse", "HEAD").strip()
        (cls.t / "ui/src/a.ts").write_text("ok\n")
        (cls.t / "ui/tsconfig.strict.json").write_text('{"strict": true}')  # added by the change itself
        (cls.t / "ui/tsconfig.crash.json").write_text('{"crash": true}')
        cls.commit("clean")

    @classmethod
    def assertTrue(cls, x, msg=None):
        if not x:
            raise AssertionError(msg)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def git(cls, *a):
        ident = ["-c", "user.name=t", "-c", "user.email=t@t"]
        return subprocess.run(
            ["git", "-C", str(cls.t), *ident, *a], check=True, capture_output=True, text=True
        ).stdout  # fmt: skip

    @classmethod
    def commit(cls, what):
        cls.git("add", "-A")
        cls.git("commit", "-qm", what)

    def check(self, check, base="", checkout=None):
        argv = [sys.executable, "lib/ui_invariant.py", "run", str(self.t), base or self.base, checkout or str(self.t)]
        p = subprocess.run([*argv, json.dumps(ui.parse(block(check)))], cwd=REPO, capture_output=True, text=True)
        self.err = p.stderr
        return json.loads(p.stdout) if p.returncode == 0 else p.returncode

    def counts(self, check):
        got = self.check(check)
        return got["before"]["count"], got["after"]["count"]

    def test_each_fails_before_and_holds_after(self):
        for check in (
            "no-match `\\bbad\\b` in `ui/src/**`",
            "types `tsconfig.strict.json`",
            "eslint `no-bad` in `ui/src`",
            "metric `bad_files` at most 0",
        ):
            self.assertEqual(self.counts(check), (1, 0), check)

    def test_a_side_names_what_it_found(self):
        got = self.check("no-match `bad` in `ui/src/**`")["before"]
        self.assertEqual((got["hits"], got["files"]), (["ui/src/a.ts:2:bad"], 2))
        self.assertEqual(self.check("eslint `no-bad` in `ui/src/`")["before"]["hits"], ["ui/src/a.ts:2 no no-bad"])

    def test_paths_left_out_and_paths_that_match_nothing(self):
        self.assertEqual(self.counts("no-match `bad` in `ui/src/**` `!ui/src/a.ts`"), (0, 0))
        self.assertEqual(self.check("no-match `bad` in `ui/nope/**`")["after"]["files"], 0)

    def test_what_cannot_run_is_an_error_never_a_clean_side(self):
        for check in (
            "no-match `(open` in `ui/src/**`",
            "types `tsconfig.gone.json`",
            "types `tsconfig.crash.json`",
            "eslint `no/plugin` in `ui/src`",
            "metric `gone` at most 0",
        ):
            self.assertIn("error", self.check(check)["after"], check)
        for rule in ("gone", "fatal"):
            self.assertIn("error", self.check(f"eslint `{rule}` in `ui/src`")["before"], rule)

    def test_no_base_and_no_tools(self):
        self.assertIsNone(self.check("no-match `bad` in `ui/src/**`", base="-")["before"])
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(self.check("eslint `no-bad` in `ui/src`", checkout=empty), 2)
            self.assertIn("node_modules", self.err)

    def test_the_tree_is_left_as_it_was(self):
        self.check("types `tsconfig.strict.json`")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertFalse(os.path.exists(self.t / "ui/src/node_modules"))


if __name__ == "__main__":
    unittest.main()
