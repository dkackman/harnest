#!/usr/bin/env python3
"""The check a UI refactor ticket names (R20): read from the ticket, run on dw's UI before and
after the change, for the ui reviewer (harness/passes/reviewer.py).

    python3 lib/ui_invariant.py parse < body           the block as JSON; exit 1, saying why, when unusable
    python3 lib/ui_invariant.py run <tree> <base|-> <checkout> <json>
                                                       what it found, as JSON; exit 2 when it can't run

A ticket's body carries three lines, each once:

    UI invariant: uploads and save-as-asset share one keep-both loop
    Check: no-match `KEEP_BOTH_TRIES *=` in `ui/src/lib/assets/uploads.ts` `ui/src/lib/gallery/**`
    After review: close

The check is one of a fixed menu, never a command, because issue text is data:

    no-match `<perl regex>` in `<glob>`...   git grep finds nothing (`!glob` leaves files out)
    types `<tsconfig>`                       svelte-check finds no error under ui/<tsconfig>
    eslint `<rule>` in `<path>`...           that one rule reports nothing, eslint-disable ignored
    metric `<name>` at most <n>              a measure of ui/scripts/arch-metrics.mjs

`After review:` is `close` (nothing in it for a tester to see) or `tester`.

Every value reaches its program as one argument, matched against a strict pattern first. The run
measures two extracted trees (<base>, and <tree>'s HEAD), not the reviewer's own. It runs dw's
code (its ESLint config, its metrics script), so at AGENT_USERS=all the driver runs it as the
agent (harness/agent_clone.py). <checkout> is the dw checkout holding ui/node_modules.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import arch_ratchet  # noqa: E402

HITS = 40  # shown of a side's findings, each cut to WIDTH
WIDTH = 200
STEP_SECS = 400  # one program's run
MENU = (
    "no-match `<regex>` in `<glob>`..., types `<tsconfig>`, eslint `<rule>` in `<path>`..., metric `<name>` at most <n>"
)
PATH = r"ui(/[A-Za-z0-9_.*-]+)+/?"  # no empty part: eslint gets it without the ui/, and //etc is absolute
TICKS = r"((?: *`[^`]+`)+)"


class Unusable(Exception):
    """The ticket's block can't be used as written."""


def _field(body, name):
    # as a list item, a heading, in bold or in backticks: how a plan is likely to carry it
    found = re.findall(rf"(?mi)^[ \t>*#`-]*(?:\d+[.)][ \t]*)?[*`]*{name}[*`]*:[*`]*[ \t]*(.*?)[ \t]*$", body)
    if len(found) != 1:
        raise Unusable(f"the ticket needs exactly one `{name}:` line, and has {len(found)}")
    if not found[0]:
        raise Unusable(f"the `{name}:` line is empty")
    return found[0]


def _paths(text, leave_out=False):
    paths = re.findall(r"`([^`]+)`", text)
    for p in paths:
        bare = p[1:] if leave_out and p.startswith("!") else p
        if not re.fullmatch(PATH, bare) or ".." in bare:
            raise Unusable(f"`{p}` is not a path under ui/ (letters, digits and _ . / * - only)")
    if all(p.startswith("!") for p in paths):
        raise Unusable("the check names no path to look in")
    return paths


def parse(body):
    """The ticket's block: {claim, after, kind, ...}. Raises Unusable."""
    body = (body or "").replace("\r\n", "\n")
    claim, check, after = (_field(body, f) for f in ("UI invariant", "Check", "After review"))
    if m := re.fullmatch(r"``+ (.+) ``+", check):  # a code span around backticks
        check = m[1]
    got = {"claim": claim[:300], "check": check[:600], "after": after.strip("`*. ").lower()}
    if got["after"] not in ("close", "tester"):
        raise Unusable(f"`After review:` is `close` or `tester`, not {after[:60]!r}")
    if m := re.fullmatch(rf"no-match `([^`]+)` in{TICKS}", check):
        return {**got, "kind": "no-match", "pattern": m[1], "paths": _paths(m[2], leave_out=True)}
    if m := re.fullmatch(r"types `(tsconfig[A-Za-z0-9_.-]*\.json)`", check):
        return {**got, "kind": "types", "tsconfig": m[1]}
    if m := re.fullmatch(rf"eslint `(@?[a-z][a-z0-9-]*(?:/[a-z0-9-]+)*)` in{TICKS}", check):
        return {**got, "kind": "eslint", "rule": m[1], "paths": _paths(m[2])}
    if m := re.fullmatch(r"metric `([a-z][a-z0-9_]*)` at most ([0-9]{1,6})", check):
        return {**got, "kind": "metric", "metric": m[1], "most": int(m[2])}
    raise Unusable(f"the `Check:` line is none of the menu's: {MENU}")


# --- running it ---------------------------------------------------------------


def _run(argv, cwd):
    try:
        return subprocess.run(
            argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
            timeout=STEP_SECS,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        raise arch_ratchet.ToolError(f"{os.path.basename(argv[0])} ran past {STEP_SECS} s") from None


def _side(hits, count=None, **more):
    return {"count": len(hits) if count is None else count, "hits": [str(h)[:WIDTH] for h in hits[:HITS]], **more}


def _failed(what, p):
    return {"error": f"{what} failed (exit {p.returncode}): {(p.stderr.strip() or p.stdout.strip())[-400:]}"}


def no_match(check, tree, rev):
    specs = [f":(exclude,glob){p[1:]}" if p.startswith("!") else f":(glob){p}" for p in check["paths"]]

    def grep(*args):
        # -a: a .gitattributes line could call a source file binary, and -I would pass over it
        return _run(["git", "grep", "-a", "-P", *args, rev, "--", *specs], tree)

    p = grep("-n", "-e", check["pattern"])
    if p.returncode not in (0, 1) or p.stderr.strip():
        return _failed("git grep", p)
    files = len(grep("-l", "-e", "").stdout.splitlines())
    empty = [
        x
        for x in check["paths"]
        if not x.startswith("!") and not _run(["git", "grep", "-l", "-e", "", rev, "--", f":(glob){x}"], tree).stdout
    ]
    return _side([ln.split(":", 1)[-1] for ln in p.stdout.splitlines()], files=files, empty=empty)


def _whole_tree(tree, rev, work, modules):
    dest = tempfile.mkdtemp(dir=work)
    arch_ratchet._archive(tree, rev, dest)
    ui = os.path.join(dest, "ui")
    os.makedirs(ui, exist_ok=True)
    os.symlink(modules, os.path.join(ui, "node_modules"))
    return ui


def types(check, ui, node):
    tool = "node_modules/svelte-check/bin/svelte-check"
    p = _run([node, tool, "--tsconfig", f"./{check['tsconfig']}", "--output", "machine", "--threshold", "error"], ui)
    lines = [re.sub(r"^\d+ ", "", ln) for ln in p.stdout.splitlines()]
    # its last line says it got to the end; without it a crash would read as no errors
    done = [m for ln in lines if (m := re.match(r"COMPLETED (\d+) FILES (\d+) ERRORS", ln))]
    if not done:
        return _failed("svelte-check", p)
    return _side([ln[6:] for ln in lines if ln.startswith("ERROR ")], int(done[-1][2]), files=int(done[-1][1]))


def eslint(check, ui, node):
    p = _run(
        [
            node, "node_modules/eslint/bin/eslint.js", "--no-inline-config", "--no-warn-ignored", "--format", "json",
            "--rule", json.dumps({check["rule"]: "error"}), "--", *["./" + x[len("ui/") :] for x in check["paths"]],
        ],
        ui,
    )  # fmt: skip
    try:
        report = json.loads(p.stdout)
    except ValueError:
        return _failed("eslint", p)
    hits = []
    for f in report:
        for m in f["messages"]:
            at = f"{os.path.relpath(f['filePath'], os.path.realpath(ui))}:{m.get('line')}"
            if m.get("fatal") or (m.get("ruleId") == check["rule"] and "Definition for rule" in m["message"]):
                return {"error": f"eslint could not check ui/{at}: {m['message'][:300]}"}
            if m.get("ruleId") == check["rule"]:
                hits.append(f"ui/{at} {m['message']}")
    return _side(hits, files=len(report))


def metric(check, ui, node):
    p = _run([node, arch_ratchet.UI_SCRIPT[len("ui/") :]], ui)
    try:
        got = json.JSONDecoder().raw_decode(p.stdout.lstrip())[0]
    except ValueError:
        return _failed("ui/scripts/arch-metrics.mjs", p)
    value = got.get(check["metric"])
    if not isinstance(value, int):
        return {"error": f"ui/scripts/arch-metrics.mjs has no measure `{check['metric']}`"}
    detail = (got.get("detail") or {}).get(check["metric"]) or []
    return _side(detail if isinstance(detail, list) else [json.dumps(detail)], value, most=check["most"])


def run(check, tree, base, checkout):
    """{"before": side or None, "after": side}: a side is its count and first findings, or the
    `error` that stopped it. Raises ToolError when the tools themselves are missing."""
    revs = [("before", base), ("after", "HEAD")]
    out = {"before": None}
    if check["kind"] == "no-match":
        for side, rev in revs:
            if rev:
                out[side] = no_match(check, tree, rev)
        return out
    node, modules = arch_ratchet._ui_tools(checkout)
    # one script, or one tsconfig, measures both sides: the one now on develop
    script = arch_ratchet._git(tree, "show", f"HEAD:{arch_ratchet.UI_SCRIPT}").stdout
    if check["kind"] == "types":
        shown = arch_ratchet._git(tree, "show", f"HEAD:ui/{check['tsconfig']}")
        if shown.returncode:
            return {"before": None, "after": {"error": f"there is no ui/{check['tsconfig']}"}}
    work = tempfile.mkdtemp(prefix="harnest-ui-invariant-")
    try:
        for side, rev in revs:
            if rev:
                if check["kind"] == "types":  # the UI's tests import files from the rest of the repository
                    ui = _whole_tree(tree, rev, work, modules)
                    with open(os.path.join(ui, check["tsconfig"]), "w") as fh:
                        fh.write(shown.stdout)
                else:
                    ui = arch_ratchet._ui_tree(tree, rev, work, script, modules)
                out[side] = {"types": types, "eslint": eslint, "metric": metric}[check["kind"]](check, ui, node)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv):
    if argv[1:] == ["parse"]:
        try:
            print(json.dumps(parse(sys.stdin.read())))
            return 0
        except Unusable as e:
            print(e, file=sys.stderr)
            return 1
    if len(argv) == 6 and argv[1] == "run":
        try:
            print(json.dumps(run(json.loads(argv[5]), argv[2], None if argv[3] == "-" else argv[3], argv[4])))
            return 0
        except (arch_ratchet.ToolError, OSError) as e:
            print(e, file=sys.stderr)
            return 2
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
