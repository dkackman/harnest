"""The code passes in Python (R17 1b): triage, fix, build and close-out.

    python3 -m harness.passes.code implementer:fix|lead:build|lead:closeout <issue>

One item for one issue, as the loop driver (harness/drivers/loop.py) starts
it: a port of `lib/run-item.sh implementer|lead <queue> <issue>`, i.e. of
run-loop.sh's implementer_pass and lead_pass in item mode (HARNEST_ITEM=1,
ONLY_ISSUES=<issue> matched exactly, HARNEST_ITEM_QUEUE=<queue>), with the
run_agent, set_base_commit and arch_review_after they call. The prompts are
the bash's, byte for byte (tests/py/test_passes_code.py, Parity), and so are
the log lines, the park comments and the session's flags and environment.

How item mode runs triage: the board hands a stranded issue out as an
`implementer:fix` item (harness/board.py), and item_queue_allows lets that
item read its issue's `stranded` row. Its queue then holds at most the one
issue, so the "two or more wait" triage never fires in an item: triage runs
exactly when the issue is stranded (and this loop unstrands it,
stranded_here), with no fix after it. A ready issue gets its fix alone.

It reads the environment lib/run-item.sh gets from Loop.env_for (DW_TARGET,
DW_URL, SOURCE_DIR, DEPLOYED_HEAD, HARNEST_DW_FROZEN, HARNEST_LAST_SESSION
and every role knob) plus HARNEST_CODE_TREE, the session's cwd when set
(else SOURCE_DIR), and HARNEST_BASE_COMMIT, which stands for set_base_commit
when the driver passes it.

Exit 0 when a session ran or nothing was ready, 1 when it could not start
(a bad call, a bad knob) or on a driver error, as run-item.sh.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

from .. import REPO, board, deploy, outcome, prompts, providers, session, spend, tickets
from ..log import Log, err, ts
from ..profile import ProfileError, load, resolve_token, resolve_url

QUEUES = ("implementer:fix", "lead:build", "lead:closeout")
PASS_OF = {"implementer:fix": "implementer", "lead:build": "lead", "lead:closeout": "lead"}
IMPLEMENTER_TOOLS = "Bash,Read,Edit,Write,Glob,Grep,ToolSearch,Skill,Agent,WebFetch,WebSearch,TodoWrite"
ARCH_RATCHET = REPO / "lib" / "arch_ratchet.py"
FREEZE = REPO / "lib" / "freeze.py"
STRANDED = "stranded"


class StartError(Exception):
    """The item could not start: what run-loop.sh prints on stderr before exit 1."""


def _gh(*args):
    return tickets._gh(*args)


def _int(env, key, default):
    raw = env.get(key) or default
    if not re.fullmatch(r"-?[0-9]+", raw):
        raise StartError(f"{key} must be a whole number, got '{raw}'")
    return int(raw), raw


class Ctx:
    """What run-loop.sh sets up before a pass, from <env> (default
    os.environ). The server reads (deployed head, freeze, health) and the
    mcp config file are made on first use. A `${K:-default}` knob takes its
    default when empty, as in bash."""

    def __init__(self, env=None, repo=None):
        e = dict(os.environ if env is None else env)
        self.env = e

        def g(k, d=""):
            return e.get(k) or d

        self.repo = Path(repo) if repo else REPO
        self.logs = self.repo / "logs"
        self.target = g("DW_TARGET", "lem")
        try:
            prof = load()
            self.server = prof.server(self.target)
        except ProfileError as x:
            raise StartError(str(x)) from x
        self.mcp_name = prof.get("mcp.name", "dw")
        self.sfx = self.server.suffix  # TARGET_SUFFIX
        tsfx = "" if self.target == "lem" else f"-{self.target}"
        self.source_dir = g("SOURCE_DIR", os.path.expanduser(f"~/src/dkackman/dw-agent{tsfx}"))
        self.cwd = g("HARNEST_CODE_TREE", self.source_dir)
        self.ticket_repo = g("TICKET_REPO", "dkackman/diffusers-workflow")
        self.owner = g("TICKET_OWNER", "dkackman")
        provider = g("PROVIDER", "anthropic")
        self.impl_model = g("IMPLEMENTER_MODEL", "claude-sonnet-5-5")
        self.tester_model = g("TESTER_MODEL", "claude-opus-5-5")
        self.impl_provider = g("IMPLEMENTER_PROVIDER", provider)
        self.tester_provider = g("TESTER_PROVIDER", provider)
        self.triage_model = g("TRIAGE_MODEL", self.tester_model)
        self.triage_provider = g("TRIAGE_PROVIDER", self.tester_provider)
        self.lead_model = g("LEAD_MODEL", self.tester_model)
        self.lead_provider = g("LEAD_PROVIDER", self.tester_provider)
        self.lead_worker = g("LEAD_WORKER_MODEL", "claude-sonnet-5-5")
        self.escalate_after, _ = _int(e, "IMPLEMENTER_ESCALATE_AFTER", "2")
        self.park_after, self.park_after_raw = _int(e, "IMPLEMENTER_PARK_AFTER", "4")
        self.claim_max, self.claim_max_raw = _int(e, "IMPLEMENTER_CLAIM_MAX", "10")
        self.stages_per_cycle, _ = _int(e, "LEAD_STAGES_PER_CYCLE", "1")
        self.fallback = g("FALLBACK_MODEL")
        self.autocompact = g("AUTOCOMPACT_TOKENS", "120000")
        self.impl_budget = g("IMPLEMENTER_BUDGET_USD", "8")
        self.triage_budget = g("TRIAGE_BUDGET_USD", "3")
        self.stage_budget = g("LEAD_STAGE_BUDGET_USD", "15")
        self.closeout_budget = g("LEAD_CLOSEOUT_BUDGET_USD", "3")
        effort = g("EFFORT", "medium")
        self.impl_effort = g("IMPLEMENTER_EFFORT", effort)
        tester_effort = g("TESTER_EFFORT", effort)
        self.triage_effort = g("TRIAGE_EFFORT", tester_effort)
        self.lead_effort = g("LEAD_EFFORT", effort)
        self.day_budget_raw = g("DAY_BUDGET_USD", "0")
        try:
            self.day_budget = spend.budget({"DAY_BUDGET_USD": self.day_budget_raw})
        except ValueError as x:
            raise StartError(
                f"DAY_BUDGET_USD must be a number of dollars (0 = uncapped), got '{self.day_budget_raw}'"
            ) from x
        try:
            self.url = resolve_url(self.server, g("DW_URL"))
            self.token = resolve_token(self.server, None if env is None else e)
        except ProfileError as x:
            raise StartError(str(x)) from x
        last = e.get("HARNEST_LAST_SESSION") or ""
        if not last:
            raise StartError(
                "code.py: HARNEST_LAST_SESSION is not set; each item needs its own last-session file "
                "(logs/.last-session.item.<slot>)"
            )
        self.last = Path(last) if os.path.isabs(last) else self.repo / last
        name = self.last.name
        self.tag = "." + (name[len(".last-session.") :] if name.startswith(".last-session.") else name)  # PROMPT_TAG
        self.log = Log(g("HARNEST_LOOP_LOG") or str(self.logs / f"loop{self.sfx}.log"))
        # set_base_commit's value, or the driver's: None until either is known
        self.base_commit = e.get("HARNEST_BASE_COMMIT") or None  # empty is unset, as bash's ${:-}
        self._deployed = e.get("DEPLOYED_HEAD") or None
        self._frozen = e.get("HARNEST_DW_FROZEN") if e.get("HARNEST_DW_FROZEN") in ("0", "1") else None
        self._health = None
        self._mcp = None

    def preflight(self):
        """run-loop.sh's startup checks that apply to a code item."""
        if not os.path.isdir(self.source_dir):
            raise StartError(
                f"SOURCE_DIR not found: {self.source_dir} (clone it: git clone -b develop "
                f'https://github.com/{self.ticket_repo}.git "{self.source_dir}" && '
                f'(cd "{self.source_dir}" && bash ./install.sh))'
            )
        path = self.env.get("PATH")
        for tool, what in (("claude", "claude CLI"), ("gh", "gh CLI"), ("jq", "jq")):
            if not shutil.which(tool, path=path):
                raise StartError(f"{what} not on PATH")
        if _gh("auth", "status") is None:
            raise StartError("gh CLI not authenticated")
        try:
            for p, m in (
                (self.impl_provider, self.impl_model),
                (self.tester_provider, self.tester_model),
                (self.triage_provider, self.triage_model),
                (self.lead_provider, self.lead_model),
            ):
                providers.resolve_model_env(p, m, self.env)
                providers.validate_fallback_model(p, self.fallback)
            for x in (self.impl_effort, self.triage_effort, self.lead_effort):
                providers.effort_flags("anthropic", x)
        except providers.ProviderError as x:
            raise StartError(str(x)) from x
        self.logs.mkdir(parents=True, exist_ok=True)

    # -- the server, read once, when first needed -----------------------------
    @property
    def deployed(self):
        if self._deployed is None:
            self._deployed = deploy.deployed_head(self.server)
        return self._deployed

    @property
    def frozen(self):
        """DW_FROZEN: "1" while dw's stabilization freeze is on (dw_frozen)."""
        if self._frozen is None:
            p = subprocess.run(
                ["python3", str(FREEZE), "active", self.source_dir], capture_output=True, stdin=subprocess.DEVNULL
            )
            self._frozen = "1" if p.returncode == 0 else "0"
        return self._frozen

    @property
    def health(self):
        """TARGET_HEALTH: "<device> on <host>" off lem, else ""."""
        if self._health is None:
            self._health = "" if self.target == "lem" else (deploy.health(self.url, self.token) or "")
        return self._health

    @property
    def server_name(self):
        return "lem" if self.target == "lem" else f"the {self.target} server ({self.health})"

    def implementer_flags(self):
        """IMPLEMENTER_FLAGS: the implementer's, and the lead's build and close-out."""
        if self._mcp is None:
            self._mcp = session.mcp_config(self.mcp_name, self.url, self.token)
        return [
            "--mcp-config",
            self._mcp,
            "--strict-mcp-config",
            *session.ISOLATION_FLAGS,
            "--tools",
            IMPLEMENTER_TOOLS,
            "--settings",
            str(self.repo / "agent-settings" / f"implementer{self.sfx}.json"),
            "--permission-mode",
            "auto",
        ]

    def item_init(self):
        """item_init: no land note, and an empty last-session file until a
        session fills it (an item that runs none leaves it empty)."""
        try:
            os.unlink(str(self.last) + ".land")
        except OSError:
            pass
        self.last.parent.mkdir(parents=True, exist_ok=True)
        open(self.last, "w").close()


def _ctx(env):
    return env if isinstance(env, Ctx) else Ctx(env)


# --- the board ----------------------------------------------------------------


def _invalidate(c):
    """snapshot_invalidate: the next board read is fresh."""
    try:
        os.unlink(board.REPO / "logs" / f".snapshot{c.sfx}.json")
    except OSError:
        pass


def _rows(c, *queues):
    """classify_issues for this server, or None (logged once per queue, as
    queue_issues does) when the board can't be read."""
    rows = board.snapshot(c.target)
    if rows is None:
        for q in queues:
            c.log.say(f"[loop] could not read the issue board for queue {q}; skipping it this pass", err=True)
    return rows


def _in_queue(rows, n, queue):
    return [r for r in rows or () if r.number == n and r.queue == queue]


def still_ready(c, n, queue):
    """still_ready: one fresh board read, the last look before a session."""
    _invalidate(c)
    return bool(_in_queue(_rows(c, queue), n, queue))


def _labels(c, n):
    out = _gh("issue", "view", str(n), "--repo", c.ticket_repo, "--json", "labels", "--jq", ".labels[].name")
    return None if out is None else out.splitlines()


def claimed_here(c, n):
    """claimed_here <n>: #n carries this loop's target:<loop> label."""
    return f"target:{c.target}" in (_labels(c, n) or [])


def lem_loop_running(c):
    try:
        pid, name = (c.logs / ".driver.lock" / "owner").read_text().split()[:2]
    except (OSError, ValueError):
        return False
    if name != "run-loop" or not pid.isdigit():
        return False
    try:
        os.kill(int(pid), 0)  # as `kill -0`: a pid this user can't signal is not lem's loop
    except OSError:
        return False
    return True


def shared_passes_here(c):
    sp = c.env.get("SHARED_PASSES") or ""
    if sp in ("0", "1"):
        return sp == "1"
    return c.target == "lem" or not lem_loop_running(c)


def stranded_here(c, n):
    """Whether this loop unstrands #n: a claimed one is its holder's (lem's
    when both claim it), an unclaimed one the shared passes' loop's."""
    labels = _labels(c, n)
    if labels is None:
        return False
    claims = [x[len("target:") :] for x in labels if x.startswith("target:")]
    if not claims:
        return shared_passes_here(c)
    holder = "lem" if "lem" in claims else claims[0]
    return holder == c.target


# --- one session --------------------------------------------------------------


def run_agent(c, role, tag, budget, provider, model, effort, kind, prompt):
    """run_agent: one fresh claude session, then the audit, the progress
    ledger and the architecture review check. Returns whether it ran to its
    own end (SESSION_OK)."""
    label = f"{role}:{tag}"
    if spend.reached(str(c.logs), c.day_budget):
        open(c.last, "w").close()
        c.log.say(
            f"[{label}] not started: day budget reached (${spend.today(str(c.logs)):.2f} of "
            f"DAY_BUDGET_USD=${c.day_budget_raw} today)"
        )
        return False
    prompt_file = c.logs / f".prompt.{role}{c.sfx}.{kind}{c.tag}.md"
    try:
        model_env = providers.resolve_model_env(provider, model, c.env)
        flags = providers.session_flags(provider, model, effort, budget, c.fallback, c.autocompact)
        prompts.role_prompt(role, kind, prompt_file)
    except (providers.ProviderError, prompts.PromptError, OSError):
        c.log.say(f"[{label}] session failed, continuing")
        return False
    issue_n = int(tag[1:]) if re.fullmatch(r"#[0-9]+", tag) else None
    before = tickets.issue_fingerprint(c.ticket_repo, issue_n) if issue_n is not None else ""
    if c.sfx and (prompts.AGENTS / role / "target.md").is_file():
        note = prompts.target_note(
            role,
            {
                "TARGET": c.target,
                "SERVER": c.health,
                "URL": c.url,
                "DEPLOY": deploy.deploy_cmd(c.server),
                "HOST": c.server.host,
                "SERVER_DIR": c.server.dir,
            },
        )
        with open(prompt_file, "a", encoding="utf-8") as f:
            f.write("\n" + note)
    session_env = {
        "HARNEST_SESSION_KIND": kind,
        "HARNEST_TARGET": c.target,
        "HARNEST_TARGET_HOST": c.server.host,
        "HARNEST_ROLE": role,
        "HARNEST_TICKET_REPO": c.ticket_repo,
        "HARNEST_ISSUE": "" if issue_n is None else str(issue_n),
        "SUITE_EDITS": "1",  # run-loop.sh exports it; providers.sh's 0 is the standalone drivers'
    }
    if c.base_commit is not None:
        session_env["HARNEST_BASE_COMMIT"] = c.base_commit
    session.run(
        label,
        f"{role}{c.sfx}{c.tag}",
        c.cwd,
        prompt_file,
        prompt + "\n\n" + prompts.runtime_note(role, provider, model),
        [*flags, *c.implementer_flags()],
        model_env=model_env,
        session_env=session_env,
        logs=str(c.logs),
        last=str(c.last),
        log=c.log,
        header=f"cycle item: {label}",
    )
    ok = outcome.ok(str(c.last))
    if issue_n is not None:
        tickets.audit_issue(c.ticket_repo, issue_n, role, c.log.say, c.target)
        if outcome.ran(str(c.last)):
            tickets.note_progress(c.ticket_repo, issue_n, before, label, f"{role}:{kind}", c.logs, c.log.say, c.sfx)
        if f"{role}:{kind}" in ("implementer:fix", "lead:build", "lead:closeout"):
            arch_review_after(issue_n, c.base_commit or "", c.source_dir, repo=c.ticket_repo, say=c.log.say)
    return ok


# --- develop, before and after ------------------------------------------------


def _git_out(*args):
    p = subprocess.run(["git", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.stdout.strip() if p.returncode == 0 else ""


def _ratchet(cmd, co):
    p = subprocess.run(["python3", str(ARCH_RATCHET), cmd, co], capture_output=True, stdin=subprocess.DEVNULL)
    return p.returncode == 0


def _logged(argv, cwd, c):
    """<argv> in <cwd>, its output appended to the loop log; True on exit 0."""
    try:
        with open(c.log.path, "a", encoding="utf-8") as out:
            return subprocess.run(argv, cwd=cwd, stdout=out, stderr=out, stdin=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def _stamp(path):
    try:
        return Path(path).read_text().rstrip("\n")
    except OSError:
        return ""


def ensure_arch_tools(co, c):
    """ensure_arch_tools: the architecture ratchet's tools in <co>'s venv
    (dw's dev extras, again whenever origin/develop's pyproject.toml moves)
    and the UI ratchet's (ui/node_modules). Warns, never blocks."""
    gitdir = _git_out("-C", co, "rev-parse", "--absolute-git-dir")

    def deps_current():  # ratchet_deps_current, read after `ready` has fetched
        return bool(gitdir) and _stamp(os.path.join(gitdir, "harnest-arch-deps")) == _git_out(
            "-C", co, "rev-parse", "-q", "--verify", "origin/develop:pyproject.toml"
        )

    if not (_ratchet("ready", co) and deps_current()) and _ratchet("active", co):
        py = os.path.join(co, "venv", "bin", "python")
        py = py if os.access(py, os.X_OK) else "python3"
        c.log.say(f"[loop] installing dw's dev extras for the architecture ratchet ({co})")
        if not _logged([py, "-m", "pip", "install", "-q", "-e", ".[dev]"], co, c):
            c.log.say(
                f"[loop] WARNING: pip install -e '.[dev]' failed in {co}; the ratchet will refuse hand-offs until it works"
            )
        want = _git_out("-C", co, "rev-parse", "-q", "--verify", "origin/develop:pyproject.toml")
        have = _git_out("-C", co, "hash-object", os.path.join(co, "pyproject.toml"))
        if want and want == have and _ratchet("ready", co):
            Path(gitdir, "harnest-arch-deps").write_text(want + "\n")
        else:
            c.log.say(
                f"[loop] WARNING: the architecture ratchet's tools are still not ready in {co} "
                "(checkout behind origin/develop, or install failed)"
            )
    if not _ratchet("active-ui", co):
        return
    want = _git_out("-C", co, "rev-parse", "-q", "--verify", "origin/develop:ui/package-lock.json")
    if not gitdir:
        return
    if (
        os.path.isfile(os.path.join(co, "ui", "node_modules", "eslint", "package.json"))
        and _stamp(os.path.join(gitdir, "harnest-ui-deps")) == want
    ):
        return
    c.log.say(f"[loop] installing the UI's tools for the UI architecture ratchet ({co})")
    if _logged(["npm", "ci", "--prefix", "ui"], co, c):
        Path(gitdir, "harnest-ui-deps").write_text(want + "\n")
    else:
        c.log.say(
            f"[loop] WARNING: npm ci --prefix ui failed in {co}; the UI ratchet will refuse hand-offs until it works"
        )


def set_base_commit(c):
    """set_base_commit: HARNEST_BASE_COMMIT is origin/develop as of now, for
    the hand-off gate (guard.py), unless the driver passed one; then the
    ratchet's tools, between sessions."""
    if c.env.get("HARNEST_BASE_COMMIT"):
        c.base_commit = c.env["HARNEST_BASE_COMMIT"]
        return
    subprocess.run(["git", "-C", c.source_dir, "fetch", "-q", "origin", "develop"], capture_output=True)
    c.base_commit = _git_out("-C", c.source_dir, "rev-parse", "-q", "--verify", "origin/develop")
    if not c.base_commit:
        c.log.say(
            "[loop] WARNING: could not read origin/develop; the hand-off gate skips its tests-vs-base check this session"
        )
    ensure_arch_tools(c.source_dir, c)


def arch_review_after(n, base, source_dir, repo=None, say=print):
    """After a session that may hand off code: when #n is now handed off and
    develop moved under dw/ or dw_mcp/ since <base>, queue the architecture
    review ahead of the verify (the arch-review label and a marker comment
    naming the range, which the reviewer reads back)."""
    repo = repo or os.environ.get("TICKET_REPO") or "dkackman/diffusers-workflow"
    if not base:
        return
    out = _gh("issue", "view", str(n), "--repo", repo, "--json", "labels", "--jq", '[.labels[].name] | join(",")')
    if out is None:
        return
    labels = "," + out.strip() + ","
    if ",status:fixed-pending-verify," not in labels or ",arch-review," in labels:
        return
    subprocess.run(["git", "-C", source_dir, "fetch", "-q", "origin", "develop"], capture_output=True)
    head = _git_out("-C", source_dir, "rev-parse", "-q", "--verify", "origin/develop")
    if not head or head == base:
        return
    files = _git_out("-C", source_dir, "diff", "--name-only", base, head, "--", "dw", "dw_mcp")
    if not files:
        return
    say(
        f"[reviewer:#{n}] hand-off changed dw/ or dw_mcp/ ({base[:10]}..{head[:10]}): architecture review before the tester"
    )
    lines = files.split("\n")
    shown = " ".join(lines[:8]) + (" " if len(lines) > 8 else "")
    body = (
        f"<!-- harnest:arch-review {base} {head} -->\n"
        f"Architecture review queued by the loop driver: this hand-off changed `dw/` or `dw_mcp/` on `develop` "
        f"(`{base[:10]}..{head[:10]}`: {shown}). The reviewer checks it against `docs/ARCHITECTURE.md` before the "
        "tester verifies."
    )
    if (
        _gh("issue", "edit", str(n), "--repo", repo, "--add-label", "arch-review") is None
        or _gh("issue", "comment", str(n), "--repo", repo, "--body", body) is None
    ):
        say(f"[reviewer:#{n}] could not queue the architecture review (gh failed); the tester verifies it unreviewed")
    target = os.environ.get("DW_TARGET") or "lem"
    try:
        os.unlink(board.REPO / "logs" / f".snapshot{'' if target == 'lem' else '.' + target}.json")
    except OSError:
        pass


# --- the prompts' issue blocks ------------------------------------------------


def _context_raw(c, n, brief=False):
    """issue_context's output as bash's `issue_context n; echo` sees it: its
    trailing newline(s) kept (a $( ) around the whole block strips them only
    at its end)."""
    body_cap, comment_n = (2000, 1) if brief else (8000, 6)
    raw = _gh("issue", "view", str(n), "--repo", c.ticket_repo, "--json", "number,title,labels,body,comments,author")
    out = (
        tickets._jq(tickets._CONTEXT_JQ, raw, strs={"me": c.owner}, jsons={"bc": body_cap, "cn": comment_n})
        if raw
        else None
    )
    return out if out else "## #%d (the driver could not fetch it; use gh issue view)\n" % n


def _context(c, n):
    return tickets.issue_context(c.ticket_repo, n, owner=c.owner)


def _ticket_head(c):
    return f"Tickets are GitHub Issues on {c.ticket_repo}; use the gh CLI to read/act on them. The repo owner is @{c.owner}"


# --- the implementer ----------------------------------------------------------


def triage(issues, stranded, env):
    """The triage session: triage <issues> (not yet triaged, of two or more
    waiting) and unstrand <stranded> ((n, classify.jq's reason) pairs), then
    audit each. Nothing to do: no session."""
    c = _ctx(env)
    if not issues and not stranded:
        return
    ask = (" triage exactly these issues: " + "".join(f"#{q} " for q in issues) + ".") if issues else ""
    unstrand = ""
    if stranded:
        unstrand = (
            "\n\nUnstrand these issues (the Unstrand step in your system prompt): as labeled, no queue will ever "
            "pick them up. lib/classify.jq's reason for each:" + "".join(f"\n- #{n}: {why}" for n, why in stranded)
        )
    to_triage = ""
    if issues:
        to_triage = "\nTo triage (bodies, and the latest owner comment):\n\n" + "".join(
            _context_raw(c, q, brief=True) + "\n" for q in issues
        )
    to_unstrand = ""
    if stranded:
        to_unstrand = "\nTo unstrand (with their latest comments, the record of how each got here):\n\n" + "".join(
            _context_raw(c, q) + "\n" for q, _ in stranded
        )
    prompt = (
        f"{_ticket_head(c)}; issues filed by any other login are not yours to work. This is a TRIAGE session: your "
        "role instructions for it are in your system prompt;"
        + (ask or " there are no issues to triage this time, only the stranded ones below to unstrand.")
        + f" Do not fix anything in this session. Then stop.{unstrand}\n\n"
        f"{c.server_name} is running: {c.deployed} (as of {ts()}).\n\n"
        f"The issues as of {ts()} — start from these; gh is for acting on them, for their earlier comments, and for "
        f"anything newer:\n{to_triage.rstrip(chr(10))}\n{to_unstrand.rstrip(chr(10))}"
    )
    run_agent(
        c,
        "implementer",
        "triage",
        c.triage_budget,
        c.triage_provider,
        c.triage_model,
        c.triage_effort,
        "triage",
        prompt,
    )
    for n in [*issues, *(n for n, _ in stranded)]:
        tickets.audit_issue(c.ticket_repo, n, "implementer", c.log.say, c.target)


def fix(issue, env):
    """One fix session for <issue>, unless it is no longer ready; parked with
    Don instead at IMPLEMENTER_PARK_AFTER bounces, and on the tester's model
    and provider from IMPLEMENTER_ESCALATE_AFTER."""
    c = _ctx(env)
    n = issue
    last_on = ""
    if 0 < c.escalate_after < c.park_after:
        last_on = ", the most recent on the tester's own model"
    if not still_ready(c, n, "implementer:fix"):
        c.log.say(f"[implementer:#{n}] no longer ready (handed off or batched), skipping")
        return
    bounces = tickets.handoff_count(c.ticket_repo, n)
    model, provider, escalation = c.impl_model, c.impl_provider, ""
    if c.park_after > 0 and bounces >= c.park_after:
        c.log.say(f"[implementer:#{n}] bounced {bounces} times; parking with owner:don instead of another retry")
        body = (
            f"Parked by the loop driver: this issue has been handed off as fixed and bounced back by the tester "
            f"{bounces} times since it was last opened (IMPLEMENTER_PARK_AFTER={c.park_after_raw}){last_on}. The two "
            'roles are not converging on what "fixed" means here; a human should look at the bounce comments and '
            "either narrow the ask or say which side is right, then hand it back with `owner:implementer`."
        )
        if (
            _gh(
                "issue",
                "edit",
                str(n),
                "--repo",
                c.ticket_repo,
                "--remove-label",
                "owner:implementer",
                "--add-label",
                "owner:don",
                "--add-label",
                "status:needs-approval",
            )  # fmt: skip
            is None
            or _gh("issue", "comment", str(n), "--repo", c.ticket_repo, "--body", body) is None
        ):
            c.log.say(f"[implementer:#{n}] could not park (gh failed); skipping this cycle")
        _invalidate(c)
        return
    if c.escalate_after > 0 and bounces >= c.escalate_after:
        model, provider = c.tester_model, c.tester_provider
        c.log.say(f"[implementer:#{n}] bounced {bounces} times; escalating this session to {provider}/{model}")
        escalation = (
            f"\n\nThis issue has been handed off as fixed and sent back by the tester {bounces} times. You are "
            "running on a stronger model than the sessions that produced those fixes, for that reason — say so in "
            "your hand-off comment. Read every bounce comment before touching code: the tester's objections are the "
            "specification now, and a fix that satisfies the original text but not those comments will bounce again."
        )
    set_base_commit(c)
    prompt = (
        f"{_ticket_head(c)}; issues filed by any other login are not yours to work. This is a fix session: your role "
        f"instructions for it are in your system prompt; follow them exactly, working ONLY issue #{n} — plus any "
        f"issue a `triage:` comment on #{n} tells you to batch with it. Then stop.{escalation}\n\n"
        f"{c.server_name} is running: {c.deployed} (as of {ts()}).\n\n"
        f"The issue as of {ts()} — start from this rather than fetching it; gh is for acting on it and for anything "
        f"newer:\n\n{_context(c, n)}"
    )
    run_agent(c, "implementer", f"#{n}", c.impl_budget, provider, model, c.impl_effort, "fix", prompt)


def implementer_item(n, env):
    """implementer_pass for one item: claim <n> if it is ready to fix, or
    unstrand it with a triage session if it is stranded here; then its fix."""
    c = _ctx(env)
    rows = _rows(c, "implementer:fix", STRANDED)
    queue = [n] if _in_queue(rows, n, "implementer:fix") else []
    stranded = [(r.number, r.reason) for r in _in_queue(rows, n, STRANDED) if stranded_here(c, r.number)]
    held = []
    for q in queue:
        if c.claim_max > 0 and len(held) >= c.claim_max:
            c.log.say(
                f"[implementer] claim cap reached (IMPLEMENTER_CLAIM_MAX={c.claim_max_raw}); the rest wait unclaimed"
            )
            break
        if tickets.claim_issue(c.ticket_repo, q, c.target):
            held.append(q)
        else:
            c.log.say(f"[implementer:#{q}] held by another loop (or gh failed); skipping")
    queue = held
    if not queue and not stranded:
        c.log.say("[implementer] nothing owned, skipping")
        return
    # A queue of one skips triage; of a longer one, triage sees what has no
    # `triage:` comment by TICKET_OWNER yet. (An item's queue is one issue.)
    untriaged = [q for q in queue if not tickets.triaged_issue(c.ticket_repo, q, c.owner)] if len(queue) >= 2 else []
    triage(untriaged, stranded, c)
    for q in queue:
        fix(q, c)


# --- the lead -----------------------------------------------------------------


def _park_with_don(c, n, remove, body, fail_line, *extra_labels):
    if (
        _gh(
            "issue",
            "edit",
            str(n),
            "--repo",
            c.ticket_repo,
            "--remove-label",
            remove,
            "--add-label",
            "owner:don",
            *[w for x in extra_labels for w in ("--add-label", x)],
        )  # fmt: skip
        is None
        or _gh("issue", "comment", str(n), "--repo", c.ticket_repo, "--body", body) is None
    ):
        c.log.say(fail_line)
    _invalidate(c)


def build(stage, parent, env):
    """One build session for <stage> of feature <parent>: parked with Don at
    IMPLEMENTER_PARK_AFTER bounces; the feature claimed whole first (a stage
    Don sent here builds on its own claim)."""
    c = _ctx(env)
    n = stage
    bounces = tickets.handoff_count(c.ticket_repo, n)
    if c.park_after > 0 and bounces >= c.park_after:
        c.log.say(f"[lead:#{n}] stage bounced {bounces} times; parking with owner:don")
        _park_with_don(
            c,
            n,
            "owner:lead",
            f"Parked by the loop driver: this stage of #{parent} has been handed off and bounced back by the tester "
            f"{bounces} times since it was last opened (IMPLEMENTER_PARK_AFTER={c.park_after_raw}). The lead and the "
            "tester's acceptance cases are not converging; a human should read the bounce comments and either amend "
            f"the plan (a new version on #{parent}) or say which side is right, then hand it back with `owner:lead`.",
            f"[lead:#{n}] could not park (gh failed)",
            "status:needs-approval",
        )
        return
    if not claimed_here(c, n) and not (
        parent is not None
        and tickets.claim_issue(c.ticket_repo, parent, c.target)
        and tickets.claim_issue(c.ticket_repo, n, c.target)
    ):
        c.log.say(
            f"[lead:#{n}] feature #{'-' if parent is None else parent} held by another loop (or gh failed); skipping"
        )
        return
    set_base_commit(c)
    sent_back = (
        f" This stage has been handed off and sent back {bounces} time(s): read every bounce comment before touching code."
        if bounces > 0
        else ""
    )
    prompt = (
        f"{_ticket_head(c)}. This is a BUILD session for stage #{n} of feature #{parent} only: your role instructions "
        f'for it are in your system prompt. Run code-writing subagents on model "{c.lead_worker}" unless the stage '
        f"says otherwise.{sent_back} Then stop.\n\n"
        f"{c.server_name} is running: {c.deployed} (as of {ts()}).\n\n"
        f"The stage issue as of {ts()}:\n\n{_context(c, n)}\n\n"
        f"## The approved plan on #{parent}, in full\n\n{tickets.plan_text(c.ticket_repo, parent, c.owner)}"
    )
    run_agent(c, "lead", f"#{n}", c.stage_budget, c.lead_provider, c.lead_model, c.lead_effort, "build", prompt)


def closeout(n, env):
    """One close-out session for feature <n>, unless it is no longer ready;
    parked with Don once it has failed its final check IMPLEMENTER_PARK_AFTER
    times."""
    c = _ctx(env)
    if not still_ready(c, n, "lead:closeout"):
        c.log.say(f"[lead:#{n}] no longer ready, skipping")
        return
    bounces = tickets.handoff_count(c.ticket_repo, n)
    if c.park_after > 0 and bounces >= c.park_after:
        c.log.say(f"[lead:#{n}] feature failed its final check {bounces} times; parking with owner:don")
        _park_with_don(
            c,
            n,
            "owner:lead",
            f"Parked by the loop driver: this feature has been handed to the tester for its final check and failed it "
            f"{bounces} times (IMPLEMENTER_PARK_AFTER={c.park_after_raw}). A human should read the bounce comments and "
            "decide.",
            f"[lead:#{n}] could not park (gh failed)",
            "status:needs-approval",
        )
        return
    if not tickets.claim_issue(c.ticket_repo, n, c.target):
        c.log.say(f"[lead:#{n}] held by another loop (or gh failed); skipping")
        return
    set_base_commit(c)
    prompt = (
        f"{_ticket_head(c)}. This is a CLOSE-OUT session for feature #{n} only: your role instructions for it are in "
        "your system prompt. Its labels say which close-out it is (wontfix: declined; otherwise every stage is "
        f"closed). Then stop.\n\nThe issue as of {ts()}:\n\n{_context(c, n)}\n\n"
        f"## The plan on #{n}, in full\n\n{tickets.plan_text(c.ticket_repo, n, c.owner)}"
    )
    run_agent(c, "lead", f"#{n}", c.closeout_budget, c.lead_provider, c.lead_model, c.lead_effort, "closeout", prompt)


def lead_item(queue, n, env):
    """lead_pass for one item: <n>'s build (or, during dw's stabilization
    freeze, its feature parked with Don), or its close-out."""
    c = _ctx(env)
    rows = _rows(c, queue) if queue == "lead:build" else None
    if c.frozen != "0":
        c.log.say("[lead] skipping builds: dw stabilization freeze (docs/stabilization/FREEZE on develop)")
    if queue == "lead:build":
        parked = set()
        for r in _in_queue(rows, n, "lead:build"):
            parent = r.parent
            if c.frozen != "0":
                if parent in parked:
                    continue
                parked.add(parent)
                p = "-" if parent is None else parent
                c.log.say(f"[lead:#{p}] parking for the stabilization freeze (stage #{n} was ready to build)")
                _park_with_don(
                    c,
                    p,
                    "owner:lead",
                    "Paused by the loop driver for dw's stabilization freeze (`docs/stabilization/FREEZE` is on "
                    "`develop`; see `docs/stabilization/ROADMAP.md`): no stage builds while it holds. Stage "
                    f"#{n} was next. When the freeze lifts the loop hands this back to `owner:lead` itself, and the "
                    "build resumes where it stopped.",
                    f"[lead:#{p}] could not park (gh failed)",
                    "stabilization",
                )
                continue
            if c.stages_per_cycle <= 0:  # LEAD_STAGES_PER_CYCLE: an item builds one stage at most
                break
            build(n, parent, c)
        return
    rows = _rows(c, queue)
    if _in_queue(rows, n, "lead:closeout"):
        closeout(n, c)


def run_item(queue, n, env):
    c = _ctx(env)
    if queue == "implementer:fix":
        implementer_item(n, c)
    else:
        lead_item(queue, n, c)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    usage = "usage: python3 -m harness.passes.code implementer:fix|lead:build|lead:closeout <issue>"
    if len(argv) != 2 or argv[0] not in QUEUES:
        err(usage)
        return 1
    queue, raw = argv
    if not re.fullmatch(r"[0-9]+", raw):
        err(f"code.py: <issue> must be a number, got '{raw}'")
        return 1
    n = int(raw)
    session.stop_on_sigterm()
    try:
        c = Ctx()
        c.preflight()
    except StartError as e:
        err(str(e))
        return 1
    os.environ.setdefault("LOGS", str(c.logs))  # tickets' snapshot_invalidate
    c.item_init()
    try:
        run_item(queue, n, c)
    except Exception:
        traceback.print_exc()
        c.log.say(f"[item] {PASS_OF[queue]} #{n} failed (driver error)", err=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
