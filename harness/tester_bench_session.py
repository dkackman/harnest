"""One tester replay session (harnest#432).

The session is the live loop's own verify path, `lib/run-item.sh tester
tester:verify <n>`, unchanged, run inside a throwaway copy of the harness so
nothing it writes reaches the live checkout: run-loop.sh fixes LOGS at
`$REPO/logs` (spend, the progress ledger, the board snapshot the live loop
shares), and the session's suite tree is the copy, never landed. `gh` is the
copy's tests/fake-gh.py over a board seeded from the frozen case, so the
session reads the issue as the tester saw it and every action it takes
(close, bounce, comment, a new issue, an advisory) stays on that board.
The driver, not the session, deployed the case's commit; the session is
told the head the tester was told then.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import signal
import subprocess
from pathlib import Path

from harness import outcome
from harness.tester_cases import classify

TICKET_REPO = "dkackman/diffusers-workflow"
HARNESS_REPO = "dkackman/harnest"
TICKET_OWNER = "dkackman"


@dataclasses.dataclass
class SessionResult:
    verdict: str
    final_comment: str
    cost: float
    turns: int
    ctx_peak_k: float | None
    mcp_calls: int
    ok: bool
    log: Path


def _git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def make_copy(repo: Path, work: Path) -> tuple[Path, str]:
    """A detached worktree of the harness at HEAD, and its short sha (a row's `prompt`)."""
    if _git("-C", str(repo), "status", "--porcelain", "--", "agents/tester"):
        raise ValueError("agents/tester has uncommitted changes: commit them so the bench row names what ran")
    path = Path(work) / "harnest"
    _git("-C", str(repo), "worktree", "add", "-q", "--detach", str(path), "HEAD")
    nm = Path(repo) / "tools" / "ui-check" / "node_modules"
    if nm.is_dir():
        (path / "tools" / "ui-check" / "node_modules").symlink_to(nm)
    return path, _git("-C", str(path), "rev-parse", "--short", "HEAD")


def head_of(path: Path) -> str:
    return _git("-C", str(path), "rev-parse", "HEAD")


def remove_copy(repo: Path, path: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(path)], capture_output=True)


def pin_suites(copy: Path, before: str | None, base: str) -> str:
    """The copy's regression-suite-*.md as of the last commit before <before>
    (the real verdict): a case written because of that verdict must not tell
    the replay what to find. Returns that commit, or "" when none is older
    (the suites stay as at <base>, the commit the copy was made at: never an
    earlier case's pin).

    The pin is a commit in the copy: the guard holds suite edits to the copy's
    HEAD (HARNEST_SESSION_BASE), and an uncommitted older suite would read
    to it as cases removed. Run before each case; the copy is thrown away."""
    c = str(copy)
    files = _git("-C", c, "ls-files", "regression-suite-*.md").split()
    rev = _git("-C", c, "rev-list", "-1", f"--before={before}", base) if before else ""
    if files:
        _git("-C", c, "checkout", rev or base, "--", *files)
        _git(
            "-C",
            c,
            "-c",
            "user.name=tester-bench",
            "-c",
            "user.email=tester-bench@localhost",
            "commit",
            "-q",
            "--allow-empty",
            "--no-verify",
            "-m",
            f"tester-bench: suites as of {before or 'now'}",
            "--",
            *files,
        )
    return rev


def make_plugin_tree(source_dir: str, sha: str, work: Path) -> Path:
    """The dw plugin as it was at the case's commit, as the tester loaded it then."""
    path = Path(work) / "plugin"
    _git("-C", source_dir, "worktree", "add", "-q", "--detach", str(path), sha)
    return path


def remove_plugin_tree(source_dir: str, path: Path) -> None:
    subprocess.run(["git", "-C", source_dir, "worktree", "remove", "--force", str(path)], capture_output=True)


def _env(case_meta, copy, plugin, source_dir, url, token, model, work, target):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HARNEST_", "FAKE_GH_", "DW_TOKEN"))}
    for k in (
        "TICKET_REPO",
        "HARNESS_REPO",
        "TICKET_OWNER",
        "DW_URL",
        "DW_TARGET",
        "SOURCE_DIR",
        "PLUGIN_TREE",
        "DEPLOYED_HEAD",
        "DAY_BUDGET_USD",
        "LOGS",
        # GitHub credentials: the fake gh is first on PATH, but a login shell
        # profile can put the real one ahead of it in the tester's Bash tool.
        # Without a token and with a config dir of its own, a real gh is logged out.
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
        "GITHUB_PERSONAL_ACCESS_TOKEN",
        "GH_HOST",
    ):
        env.pop(k, None)
    (work / "gh-config").mkdir(parents=True, exist_ok=True)
    env.update(
        PATH=f"{work / 'bin'}:{env.get('PATH', '')}",
        GH_CONFIG_DIR=str(work / "gh-config"),
        FAKE_GH_BOARD=str(work / "board.json"),
        FAKE_GH_LOG=str(work / "gh.log"),
        TICKET_REPO=TICKET_REPO,
        HARNESS_REPO=HARNESS_REPO,
        TICKET_OWNER=TICKET_OWNER,
        DW_TARGET=target,
        DW_URL=url,
        DW_TOKEN=token,
        HARNEST_ENV_FILE="/dev/null",
        DEPLOYED_HEAD=f"develop @ {case_meta['deployed_short']}",
        HARNEST_DW_FROZEN="0",
        HARNEST_DRIVEN=target,
        SOURCE_DIR=source_dir,
        PLUGIN_TREE=str(plugin),
        TESTER_MODEL=model,
        HARNEST_LAST_SESSION=str(work / "last"),
        HARNEST_SESSION_TREE=str(copy),
        # what this server cannot run in a replay (guard.py bench_deny_rule, harnest#438)
        HARNEST_BENCH_DENY=str(work / "tester-deny.tsv"),
        # R18: a replay runs as don for now. agent-exec fixes PATH, which would
        # drop the fake gh above and hand the session a real token; the bench
        # moves to an agent user once it can carry its own gh through.
        AGENT_USERS="0",
        HARNEST_SESSION_BASE=_git("-C", str(copy), "rev-parse", "HEAD"),
    )
    return env


def run_session(
    case_dir: Path,
    copy: Path,
    plugin: Path,
    source_dir: str,
    url: str,
    token: str,
    model: str,
    work: Path,
    target: str = "mini-ai",
    base: str | None = None,
    watch=None,
    every: float = 60.0,
) -> SessionResult:
    """One replay session. <base>: the commit the copy was made at (its deny list
    is read from there, never from a tree a session works in). <watch>: called
    every <every> seconds while the session runs; when it returns False the
    server is gone, the session's process group is killed, and the result's
    verdict is `server_lost` (harnest#438)."""
    case_dir, copy, work = Path(case_dir), Path(copy), Path(work)
    meta = json.loads((case_dir / "meta.json").read_text())
    issue = json.loads((case_dir / "issue.json").read_text())
    n = str(meta["issue"])
    (work / "bin").mkdir(parents=True, exist_ok=True)
    gh = work / "bin" / "gh"
    if not gh.exists():
        gh.symlink_to(copy / "tests" / "fake-gh.py")
    board = work / "board.json"
    board.write_text(json.dumps({TICKET_REPO: [issue], HARNESS_REPO: []}))
    before = len(issue.get("comments", []))
    last = work / "last"

    # Every replay is a first session: the copy's progress ledger would count
    # earlier runs of this issue, and park it after NO_PROGRESS_PARK_AFTER of them.
    for f in (copy / "logs").glob("progress*.tsv"):
        f.unlink()
    # The deny list the guard reads comes from the copy's commit, not its working
    # tree (an earlier session works there), and lives outside the copy,
    # read-only: a session cannot loosen its own guard (harnest#438).
    deny = work / "tester-deny.tsv"
    deny.unlink(missing_ok=True)  # never write through whatever stands there (a symlink)
    deny.write_text(_git("-C", str(copy), "show", f"{base or 'HEAD'}:bench/tester-deny.tsv") + "\n")
    deny.chmod(0o444)
    env = _env(meta, copy, plugin, source_dir, url, token, model, work, target)
    with open(work / "item.out", "w") as out:
        p = subprocess.Popen(
            ["bash", str(copy / "lib" / "run-item.sh"), "tester", "tester:verify", n],
            cwd=copy,
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        lost = False
        try:
            while True:
                try:
                    p.wait(timeout=every if watch else None)
                    break
                except subprocess.TimeoutExpired:
                    if not watch():
                        lost = True
                        _kill_group(p)
                        break
        except BaseException:
            _kill_group(p)
            raise

    final = next(i for i in json.loads(board.read_text())[TICKET_REPO] if str(i["number"]) == n)
    added = final.get("comments", [])[before:]
    text = last.read_text(errors="replace") if last.exists() else ""
    usage = next((ln for ln in reversed(text.splitlines()) if "usage: " in ln), "")
    turns = re.search(r"turns=(\d+)", usage)
    ctx = re.search(r"ctx_peak=([\d.]+)k", usage)
    cost = re.search(r"cost=\$([\d.]+)", usage)
    return SessionResult(
        verdict="server_lost" if lost else classify(final),
        final_comment=added[-1]["body"] if added else "",
        cost=float(cost.group(1)) if cost else 0.0,
        turns=int(turns.group(1)) if turns else 0,
        ctx_peak_k=float(ctx.group(1)) if ctx else None,
        mcp_calls=text.count("> mcp__dw__"),
        ok=outcome.ok(str(last)),
        log=last,
    )


def _kill_group(p, grace=10):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            return
        try:
            p.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue
