"""What every Python pass shares (R17 1b): the item's settings (Ctx), its board reads, one
session (run_agent), and the frame of a pass's `python3 -m harness.passes.<name> <queue> <issue>`.
Ported from run-loop.sh's item mode; harness/passes/code.py says how the ports are held to it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from pathlib import Path
from typing import NamedTuple

from .. import REPO, agent_clone, board, deploy, outcome, prompts, providers, session, spend, stream, tickets
from ..log import Log, err, ts
from ..profile import ProfileError, load, resolve_token, resolve_url

FREEZE = REPO / "lib" / "freeze.py"
IMPLEMENTER_TOOLS = "Bash,Read,Edit,Write,Glob,Grep,ToolSearch,Skill,Agent,WebFetch,WebSearch,TodoWrite"


class StartError(Exception):
    """The item could not start: what run-loop.sh prints on stderr before exit 1."""


def _gh(*args):
    return tickets._gh(*args)


def _int(env, key, default):
    raw = env.get(key) or default
    if not re.fullmatch(r"-?[0-9]+", raw):
        raise StartError(f"{key} must be a whole number, got '{raw}'")
    return int(raw), raw


class Role(NamedTuple):
    """What one role's sessions run on."""

    provider: str
    model: str
    effort: str
    budget: str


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
        self.loop_servers = [s.name for s in prof.servers if s.loop]
        self.mcp_name = prof.get("mcp.name", "dw")
        self.deny_tools = prof.get("mcp.deny_tools", ())
        self.sfx = self.server.suffix  # TARGET_SUFFIX
        tsfx = "" if self.target == "lem" else f"-{self.target}"
        self.source_dir = g("SOURCE_DIR", os.path.expanduser(f"~/src/dkackman/dw-agent{tsfx}"))
        self.cwd = g("HARNEST_CODE_TREE", self.source_dir)
        self.plugin_tree = g("PLUGIN_TREE", os.path.expanduser(f"~/src/dkackman/dw-agent-plugin{tsfx}"))
        self.ticket_repo = g("TICKET_REPO", "dkackman/diffusers-workflow")
        self.harness_repo = g("HARNESS_REPO", "dkackman/harnest")
        self.owner = g("TICKET_OWNER", "dkackman")
        provider = g("PROVIDER", "anthropic")
        self.impl_model = g("IMPLEMENTER_MODEL", "claude-sonnet-5-6")
        self.tester_model = g("TESTER_MODEL", "claude-opus-5-6")
        self.impl_provider = g("IMPLEMENTER_PROVIDER", provider)
        self.tester_provider = g("TESTER_PROVIDER", provider)
        self.triage_model = g("TRIAGE_MODEL", self.tester_model)
        self.triage_provider = g("TRIAGE_PROVIDER", self.tester_provider)
        self.lead_model = g("LEAD_MODEL", self.tester_model)
        self.lead_provider = g("LEAD_PROVIDER", self.tester_provider)
        self.lead_worker = g("LEAD_WORKER_MODEL", "claude-sonnet-5-6")
        self.escalate_after, _ = _int(e, "IMPLEMENTER_ESCALATE_AFTER", "2")
        # The escalated fix session's model. It follows the tester's unless set,
        # so a tester trial on a costlier model need not move escalations with it.
        self.escalate_model = g("IMPLEMENTER_ESCALATE_MODEL", self.tester_model)
        self.escalate_provider = g("IMPLEMENTER_ESCALATE_PROVIDER", self.tester_provider)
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
        # The rest of the roles: whose model and provider each follows unless it has its own
        # (a wrong ruling or approval never bounces back, so all follow the strong model)
        self.roles = {
            name: Role(
                g(f"{k}_PROVIDER", self.tester_provider),
                g(f"{k}_MODEL", model),
                g(f"{k}_EFFORT", eff),
                g(cap, dollars),
            )
            for name, k, model, eff, cap, dollars in (
                # MPS jobs run 2-3x slower, and the tester waits on them
                ("tester", "TESTER", self.tester_model, effort, "TESTER_BUDGET_USD", "8" if tsfx else "5"),
                ("lead", "LEAD", self.tester_model, effort, "LEAD_DESIGN_BUDGET_USD", "6"),
                ("curator", "CURATOR", self.tester_model, effort, "CURATOR_REVIEW_BUDGET_USD", "3"),
                ("reviewer", "REVIEWER", self.tester_model, tester_effort, "REVIEWER_BUDGET_USD", "2"),
                # pinned by id: the replay chose it (docs/superpowers/specs/2026-11-25-escalation-delegate-pilot.md)
                ("delegate", "DELEGATE", "claude-opus-5-6", "high", "DELEGATE_BUDGET_USD", "2"),
            )
        }
        self.decompose_budget = g("LEAD_DECOMPOSE_BUDGET_USD", "4")
        self.spec_budget = g("TESTER_SPEC_BUDGET_USD", "8")
        rounds, most = g("TESTER_TASK_DRY_ROUNDS", "2"), g("TESTER_TASK_DRY_MAX", "4")
        for x in (rounds, most):
            if not re.fullmatch(r"0|[1-9][0-9]*", x):
                raise StartError(
                    "TESTER_TASK_DRY_ROUNDS and TESTER_TASK_DRY_MAX must be whole numbers with no leading zero, "
                    f"got '{rounds}' / '{most}'"
                )
        self.dry_rounds, self.dry_max = int(rounds), int(most)
        if self.dry_max < 1:
            raise StartError(f"TESTER_TASK_DRY_MAX must be >= 1, got '{most}'")
        # a suite writer's own worktree of this repo, and the main sha it was made at (the guard's
        # add-only baseline)
        self.session_tree, self.session_base = g("HARNEST_SESSION_TREE"), g("HARNEST_SESSION_BASE")
        if self.session_tree:
            if not os.path.isabs(self.session_tree):
                raise StartError(f"HARNEST_SESSION_TREE must be an absolute path, got '{self.session_tree}'")
            if not os.path.isdir(self.session_tree):
                raise StartError(f"HARNEST_SESSION_TREE is not a directory: {self.session_tree}")
            if not re.fullmatch(r"[0-9a-f]{40}", self.session_base):
                raise StartError(
                    f"HARNEST_SESSION_TREE is set but HARNEST_SESSION_BASE is not a 40-hex sha ('{self.session_base}'): "
                    "the guard would refuse every suite edit"
                )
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
                "HARNEST_LAST_SESSION is not set; each item needs its own last-session file "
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

    def role(self, name):
        return self.roles[name]

    def preflight(self, roles=()):
        """run-loop.sh's startup checks that apply to an item: the code passes' models, or
        those of <roles>, whose sessions also need the plugin tree."""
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
            if roles:
                pairs = [(r.provider, r.model) for r in map(self.role, roles)]
                efforts = [self.role(r).effort for r in roles]
            else:
                pairs = [
                    (self.impl_provider, self.impl_model),
                    (self.tester_provider, self.tester_model),
                    (self.triage_provider, self.triage_model),
                    (self.lead_provider, self.lead_model),
                    (self.escalate_provider, self.escalate_model),
                ]
                efforts = [self.impl_effort, self.triage_effort, self.lead_effort]
            for p, m in pairs:
                providers.resolve_model_env(p, m, self.env)
                providers.validate_fallback_model(p, self.fallback)
            for x in efforts:
                providers.effort_flags("anthropic", x)
        except providers.ProviderError as x:
            raise StartError(str(x)) from x
        if roles and not os.path.isdir(self.plugin_dir):
            raise StartError(f"dw plugin source not found: {self.plugin_dir}")
        self.logs.mkdir(parents=True, exist_ok=True)

    # -- the server, read once, when first needed -----------------------------
    @property
    def deployed(self):
        if self._deployed is None:
            self._deployed = deploy.deployed_head(self.server)
        return self._deployed

    @property
    def frozen(self):
        """DW_FROZEN: "1" while dw's stabilization freeze is on, as the driver last read it."""
        if self._frozen is None:
            self._frozen = "1" if frozen_now(self) else "0"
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

    @property
    def plugin_dir(self):
        return f"{self.plugin_tree}/plugins/dw"

    @property
    def suite_cwd(self):
        """Where a suite writer works: its own tree, or this checkout without one."""
        return self.session_tree or str(self.repo)

    @property
    def suite_env(self):
        """The guard's add-only baseline, for a suite writer's session."""
        tree = {"HARNEST_SESSION_TREE": self.session_tree, "HARNEST_SESSION_BASE": self.session_base}
        return tree if self.session_tree else {}

    def mcp_flags(self):
        """MCP_FLAGS: dw's server and no other, whatever the account has connected."""
        if self._mcp is None:
            self._mcp = session.mcp_config(self.mcp_name, self.url, self.token)
        return ["--mcp-config", self._mcp, "--strict-mcp-config"]

    def implementer_flags(self):
        """IMPLEMENTER_FLAGS: the implementer's, and the lead's build and close-out."""
        return [
            *self.mcp_flags(),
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


def release_freeze(c):
    """The open release freeze, as "#51 Release 0.9.0"; "" when there is none, UNKNOWN when the
    board can't be read (a freeze is then possible, so the caller holds)."""
    rows = board.snapshot(c.target)
    if rows is None:
        return "UNKNOWN"
    lead = "release freeze: "
    return next(
        (f"#{r.number} {r.reason[len(lead) :]}" for r in rows if r.queue == "don" and r.reason.startswith(lead)), ""
    )


def frozen_now(c):
    """dw_frozen: whether develop holds dw's stabilization freeze, fetched now, in the driver's
    HARNEST_DW_MIRROR when it names one (R18 stage 2: Don's mirror at AGENT_USERS=all,
    SOURCE_DIR itself below)."""
    at = c.env.get("HARNEST_DW_MIRROR") or c.source_dir
    p = subprocess.run(["python3", str(FREEZE), "active", at], capture_output=True, stdin=subprocess.DEVNULL)
    return p.returncode == 0


def freeze_hold_line(freeze, who):
    if freeze == "UNKNOWN":
        return f"[{who}] board unreadable; holding under a possible release freeze"
    return f"[{who}] held: release freeze {freeze}"


def tree_git(tree, *args):
    """git <args> in a session's dw tree, as whoever owns it; "" when it fails."""
    try:
        p = agent_clone.run_bytes(["git", *args], cwd=tree)
    except OSError:
        return ""
    return p.stdout.decode(errors="replace").strip() if p.returncode == 0 else ""


# --- one session --------------------------------------------------------------


def run_agent(
    c, role, tag, budget, provider, model, effort, kind, prompt, *, cwd, flags, env=None, ticket_repo=None,
    label=None, plain=False,
):  # fmt: skip
    """run_agent: one fresh claude session in <cwd> with <flags>, <env> added to its
    HARNEST_* variables, then the audit and the progress ledger. <tag> names what it works:
    "#5" is an issue on the ticket repo, "harnest#5" one on this repo. <ticket_repo> is what the
    session is told tickets are on, when not the ticket repo. <plain>: a session that works no
    server (the lead's designs), so it is told of none and the guard holds it to none. Returns whether it ran to its own end (SESSION_OK),
    or None when none was started."""
    label = label or f"{role}:{tag}"
    if spend.reached(str(c.logs), c.day_budget):
        open(c.last, "w").close()
        c.log.say(
            f"[{label}] not started: day budget reached (${spend.today(str(c.logs)):.2f} of "
            f"DAY_BUDGET_USD=${c.day_budget_raw} today)"
        )
        return None
    prompt_file = c.logs / f".prompt.{role}{c.sfx}.{kind}{c.tag}.md"
    try:
        model_env = providers.resolve_model_env(provider, model, c.env)
        model_flags = providers.session_flags(provider, model, effort, budget, c.fallback, c.autocompact)
        prompts.role_prompt(role, kind, prompt_file)
    except (providers.ProviderError, prompts.PromptError, OSError):
        c.log.say(f"[{label}] session failed, continuing")
        return None
    m = re.fullmatch(r"(harnest)?#([0-9]+)", tag)
    issue_n = int(m[2]) if m else None
    issue_repo = c.harness_repo if m and m[1] else c.ticket_repo
    ticket_repo = ticket_repo or c.ticket_repo
    before = tickets.issue_fingerprint(issue_repo, issue_n) if issue_n is not None else ""
    if c.sfx and not plain and (prompts.AGENTS / role / "target.md").is_file():
        note = prompts.target_note(
            role,
            {
                "TARGET": c.target,
                "SERVER": c.health,
                "URL": c.url,
                "DEPLOY": deploy.deploy_cmd(c.server),
                "HOST": c.server.host,
                "SERVER_DIR": c.server.remote_dir,
                "SERVER_HOME": c.server.home,
            },
        )
        with open(prompt_file, "a", encoding="utf-8") as f:
            f.write("\n" + note)
    session_env = {
        "HARNEST_SESSION_KIND": kind,
        "HARNEST_TARGET": c.target,
        "HARNEST_TARGET_HOST": c.server.host,
        "HARNEST_ROLE": role,
        "HARNEST_TICKET_REPO": ticket_repo,
        "HARNEST_ISSUE": str(issue_n) if issue_n is not None and issue_repo == ticket_repo else "",
        "SUITE_EDITS": "1",  # run-loop.sh exports it; providers.sh's 0 is the standalone drivers'
    }
    if ticket_repo != c.ticket_repo:
        session_env["TICKET_REPO"] = ticket_repo
    if c.base_commit is not None:
        session_env["HARNEST_BASE_COMMIT"] = c.base_commit
    if plain:
        session_env = {}
    session_env.update(env or {})
    session.run(
        label,
        f"{role}{c.sfx}{c.tag}",
        cwd,
        prompt_file,
        prompt + "\n\n" + prompts.runtime_note(role, provider, model),
        [*model_flags, *flags],
        model_env=model_env,
        session_env=session_env,
        logs=str(c.logs),
        last=str(c.last),
        log=c.log,
        header=None if plain else f"cycle item: {label}",
        role=role,
    )
    ok = outcome.ok(str(c.last))
    if issue_n is not None:
        if not m[1]:
            tickets.audit_issue(c.ticket_repo, issue_n, role, c.log.say, c.target)
        if outcome.ran(str(c.last)):
            tickets.note_progress(issue_repo, issue_n, before, label, f"{role}:{kind}", c.logs, c.log.say, c.sfx)
    return ok


def land_note(c, msg, kind="", *, role):
    """What the driver's landing commits the session's suite edits as: <last-session>.land."""
    r = c.role(role)
    model = stream.resolved_model(str(c.logs / f"{role}{c.sfx}{c.tag}.jsonl"), r.model)
    name, email = providers.co_author_for(r.provider, model)
    with open(f"{c.last}.land", "w", encoding="utf-8") as f:
        json.dump({"msg": msg, "kind": kind, "name": name, "email": email}, f, indent=2, ensure_ascii=False)
        f.write("\n")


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


def _as_of(c, n):
    """The prompt's last block: the issue, as a session should start from it."""
    return (
        f"The issue as of {ts()} — start from this rather than fetching it; gh is for acting on it and for anything "
        f"newer:\n\n{_context(c, n)}"
    )


def _ticket_head(c):
    return f"Tickets are GitHub Issues on {c.ticket_repo}; use the gh CLI to read/act on them. The repo owner is @{c.owner}"


# --- a pass as a command -------------------------------------------------------


def item_main(queues, name, run_item, argv=None, roles=(), whole=()):
    """`<module> <queue> <issue>`: the exit code, as lib/run-item.sh's. <queues> maps each queue
    the pass takes to the name its driver-error line uses; <roles> are the ones it runs (none: the
    code passes'); a queue in <whole> takes no issue."""
    argv = sys.argv[1:] if argv is None else argv
    usage = f"usage: python3 -m harness.passes.{name} {'|'.join(queues)} <issue>"
    if not argv or argv[0] not in queues or len(argv) != (1 if argv[0] in whole else 2):
        err(usage)
        return 1
    queue, raw = argv[0], (argv[1:] or [None])[0]
    if raw is not None and not re.fullmatch(r"[0-9]+", raw):
        err(f"{name}.py: <issue> must be a number, got '{raw}'")
        return 1
    n = None if raw is None else int(raw)
    session.stop_on_sigterm()
    try:
        c = Ctx()
        c.preflight(roles)
    except StartError as e:
        err(str(e))
        return 1
    os.environ.setdefault("LOGS", str(c.logs))  # tickets' snapshot_invalidate
    c.item_init()
    try:
        run_item(queue, n, c)
    except Exception:
        traceback.print_exc()
        c.log.say(f"[item] {queues[queue]}{'' if n is None else f' #{n}'} failed (driver error)", err=True)
        return 1
    return 0
