# Harness components

Moved from `CLAUDE.md`. Sections named "below" in this text now live in sibling files: Running → `running.md`, Tests → `tests.md`, Permissions → `permissions.md`, Ticket protocol → `ticket-protocol.md`, the component list → `components.md`.

- `run-loop.sh` — the bash loop, kept as the fallback. The live driver is `harness/drivers/loop.py`
  (below), whose passes are all Python (`harness/passes/`); this one runs only at `AGENT_USERS=0`. It
  runs the implementer's sessions, then the tester's, then prints a
  ticket status board; repeats. In both loops sessions are **per issue, not per role**: the implementer gets a
  short triage session when 2+ issues wait (this loop only; dispositions each with a `triage:` comment, which
  is also where related issues get batched into one fix; in both loops it runs for a stranded issue,
  relabelling it when its own record settles where it belongs, else parking it `owner:don`,
  each with an `unstrand:` comment), then one fresh `claude -p` per
  remaining issue; the tester gets one per `status:fixed-pending-verify` issue, plus a "task"
  session (closure responses + one step of the standing task, `agents/tester/standing-task.md`) every `TESTER_TASK_EVERY` cycles
  (default 4 — it is the most expensive session in a cycle and is discovery, not verification;
  on the cycles in between, a pending `wontfix`/`duplicate` closure gets a short "closures"
  session of its own, tracked in `logs/closures-seen`, so the reopen window doesn't stretch
  with the knob). The live loop has no cycles: it starts the task session when lem is idle and
  `TESTER_TASK_GAP_SECS` (5400; longer after dry rounds) have passed, and a "closures" session whenever one waits. A session that starts while the account's rate limit is rejected returns in
  under a second at $0; `sleep_if_rate_limited` (`providers.sh`) then sleeps a bash driver
  until the reset the event named, and the live loop starts nothing until then, instead of relaunching (37 such sessions spun on
  2026-09-21). The driver re-checks an issue's labels right before its session so one already
  handed off by a batch is skipped. Every session runs with `--max-budget-usd`
  (`IMPLEMENTER_BUDGET_USD`/`TESTER_BUDGET_USD`/`TRIAGE_BUDGET_USD`, defaults 8/5/3, 0 = none;
  `REGRESSION_BUDGET_USD` 6 per regression chunk session) and `--autocompact $AUTOCOMPACT_TOKENS` (default 120k). The reason is measured, not
  theoretical: one six-issue implementer session ran 269 turns to a 352k-token peak and 60M
  cached-input tokens, $37, because issue six re-read issues one to five on every turn. No
  state survives between sessions except what's written to GitHub Issues (or, per each role
  prompt's "Adding a case" step, a `regression-suite-*.md` file) — the role prompts tell each
  agent to leave a resumable trail (branch pushed, progress comment) so a budget cut-off is
  picked up by the next session rather than lost.
- `providers.sh` — sourced by the bash drivers and `lib/board.sh`. The Python drivers have their own
  copies of what they need: `harness/providers.py` (this table), `prompts.py` (role prompts),
  `session.py` (the session and the consumer's flags) and `passes/flags.py`. `providers.sh` holds the one table mapping a (provider, model) pair to the
  environment its `claude` process needs: `anthropic` (native — the default; sets nothing but
  scrubs ambient `ANTHROPIC_BASE_URL`/`ANTHROPIC_AUTH_TOKEN`/`ANTHROPIC_DEFAULT_*_MODEL` via
  `env -u` so the label can't lie), `ollama` (local or Ollama-cloud tags; no proxy needed,
  since Ollama serves the Anthropic Messages API itself at `/v1/messages`; requires
  `OLLAMA_CONTEXT_TOKENS`), and `gateway` (anything else speaking that API; requires
  `GW_BASE_URL`). Each branch rejects a model name that doesn't fit the provider (a
  non-Claude name under `anthropic`, a Claude name under `ollama`) at startup. It also holds
  the helpers the bash drivers share: `validate_fallback_model`/`fallback_model_flags`,
  `co_author_for` (commit-trailer identity), `runtime_note` (the per-role "Runtime:" prompt
  paragraph), and `commit_suite_changes` (commits only `regression-suite-*.md`, `contract/cases`,
  `regression-perf/` and `regression-results/`). It also holds what every session leaves *out*: `ISOLATION_FLAGS`
  (`--setting-sources project,local` — no user-level plugins, hooks, memory or MCP servers
  reach an unattended agent; measured 2026-09-19, those were ~12 KB of SessionStart hook
  text per session, and the `remember` plugin was capturing agent sessions into Don's own
  memory and re-injecting them), `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` exported alongside it
  (auto-memory isn't a settings source; the implementer had been reading *and writing* Don's
  project memory under the source checkout), the per-role `--tools` lists (`CONSUMER_TOOLS`/
  `LEAD_DESIGN_TOOLS`/`IMPLEMENTER_TOOLS` — only the built-in tools a role has ever used; the
  ~20k tokens of Artifact/Workflow/Agent/... schemas a role is denied anyway no longer ride
  on every turn), and `effort_flags` with the `EFFORT` default (`medium`, what sessions ran
  at while it was inherited from user settings; per-role `*_EFFORT` knobs in each driver).
  `measure-base-ctx.sh` is how a flag set's turn-1 context is measured before and after a
  change like this.
  Model choice is one knob per role: `IMPLEMENTER_MODEL` (default `claude-sonnet-5-6`), `TESTER_MODEL`
  (`claude-opus-5-6` — the exact id, not the `opus` alias, since an alias moves on the next
  release and a verification is only worth the model behind it), `REGRESSION_MODEL` (`claude-sonnet-5-6`),
  `LEAD_MODEL` (the tester's), each with a `*_PROVIDER`
  that defaults to `PROVIDER` (`anthropic`). The implementer's triage session is the one
  exception: `TRIAGE_MODEL`/`TRIAGE_PROVIDER` default to the *tester's*, not the
  implementer's, because a wrong `wontfix`/`duplicate`/park call never bounces back — it
  just disappears — and the session is short and capped, so the strong model costs almost
  nothing there. Which role may run a weak model is a design decision (see "Running"), so
  the defaults are per role. Under a non-anthropic `PROVIDER`
  every role that runs must be named explicitly, since a Claude alias can't be served there
  and `resolve_model_env` rejects it: at startup in the bash drivers, at each item in the live loop.
- Role prompts for the loop's three MCP roles are built per session kind (roadmap R10):
  `agents/<role>/core.md` holds the role's identity, fences, label scheme, trust rule and
  guardrails, and one fragment per session kind holds only that kind's steps.
  `role_prompt <role> <kind> <file>` (`providers.sh`; `role_prompt` in `harness/prompts.py` for the
  Python drivers) concatenates them, and the drivers and `run-bench.sh` pass the result as `--append-system-prompt-file`.
  Kinds: implementer `fix`/`triage`; tester `verify`/`handoff`/`answer`/`closures`/`task`/`spec`
  (`task` also loads `standing-task.md`, `verify`/`handoff`/`task`/`spec` load `cases.md`, and
  `verify`/`spec`/`task`, the kinds that call the dw tools, load `mcp-rules.md`, the MCP house rules);
  regression `whole`/`chunk`/`sweep`, where `whole` is `core` + `run-cases` + `sweep` and
  `chunk` is `core` + `run-cases` + `chunk` (there is no `whole.md`); reviewer `docs`/`arch`/`ui`; delegate `rule`;
  lead `design`/`decompose`/`build`/`closeout`; curator `audit`/`review`; release
  `review`/`notes`. `role_prompt`'s `case` in `providers.sh` is the map, and `FRAGMENTS` in
  `harness/prompts.py` is the same map for the Python drivers: change both. State each rule once, in the core if more than one
  kind needs it, and have fragments point at it by section name, never by step number
  across files. A rule enforced by `guard.py` stays in the core as a one-line pointer.
- `agents/implementer/` — role prompt for the agent with source access and SSH to the
  `lem` box where the MCP server runs. It executes with cwd = its own code tree, a worktree of the source checkout
  (`harness/passes/code.py`, below); under `run-loop.sh`, the checkout itself. That checkout is `SOURCE_DIR`:
  at `AGENT_USERS=all` always `AGENT_ROOT/clones/dw-agent`, `harnest-agent`'s clone (the loop refuses a set `SOURCE_DIR` there); below it,
  default `~/src/dkackman/dw-agent`. Either is a clone kept for the agents, with its own `venv` —
  not Don's working checkout, which it used to share and switch branches under.
- `agents/reviewer/` — the reviewer: verifies a `docs-review` fix (text neither the
  server nor the plugin serves) by reading the merged tree, since the tester can't see it
  and must not read source. See "Ticket protocol". Its `arch` kind reviews a hand-off that
  changed `dw/`/`dw_mcp/` against dw's `docs/ARCHITECTURE.md` before the tester (`arch-review`).
  Its `ui` kind reviews a UI refactor against the invariant its ticket names (`ui-review`, R20): the
  driver runs the ticket's one check with `lib/ui_invariant.py`, on the code before the change and on
  `develop`, and the prompt carries both results. There is no bash version of it: under
  `run-loop.sh` a handed-off `ui-review` ticket waits where it is.
- `agents/tester/` — role prompt for the agent that talks to the MCP server *only* as a
  protocol consumer. It executes with cwd = a suite tree, a worktree of this repo, which contains no
  dw code (under `run-loop.sh`, this checkout). That cwd split
  plus an enforced tool allowlist (`consumer_permission_flags` in `harness/session.py`;
  `CONSUMER_PERMISSION_FLAGS` in `providers.sh` is the bash drivers' copy; see
  "Permissions" below) is the basis of the tester's isolation.
- `agents/tester/standing-task.md` — the tester's standing exercise: a throwaway series built in
  `qa-`-prefixed workspaces so it finds bugs in use, not just by re-verifying fixes. Not a
  deliverable; never touches the default workspace.
- `agents/regression/` / `harness/drivers/regression.py`, `fleet.py` / `run-regression.sh` — a third, standalone agent (not part of
  the implementer/tester alternation) that runs the growing suite against the live MCP server
  and files/comments on GitHub Issues for failures and performance regressions. Same
  consumer-only isolation as the tester; ends by posting to GitHub, no back-and-forth with the
  implementer. The suite is split one file per level, each with its own workspace so levels
  never share fixtures or skew each other's timings: `regression-suite-smoke.md` (workspace
  `regression-smoke`, fast/fundamental/general-purpose, the default), `regression-suite-complete.md`
  (workspace `regression-complete`, general-purpose but broader/slower, runs on top of `smoke`),
  `regression-suite-model-specific.md` (workspace `regression-model-specific`, niche, tied
  to one model/pipeline, opt-in only), and `regression-suite-security.md` (workspace
  `regression-security`, opt-in only: hostile-input probes run on the server's default
  security posture — arbitrary-code gates on introspection-based instantiation, path
  containment, URL scheme/host policy, secret disclosure, destructive scope. Its issues also
  carry the `security` label. Its header defines "refused too late" as a failure, and lists
  what a consumer-only agent can't cover, which belongs in the dw repo's pytest suite).
  `run-regression.sh` is the bash driver and runs only at `AGENT_USERS=0`; `python3 -m
  harness.drivers.regression` takes the same arguments and runs at any setting, with agent users on only from a checkout
  under `AGENT_ROOT` that is on `main` (and the fleet, below, on every
  server). `./run-regression.sh [level] [suite-file]` picks the level (default `smoke`; `complete`
  also runs `smoke` first; `all` runs all four, once each; a set from the profile's `[suite.sets]`,
  such as `preflight` = smoke then security, runs its member levels from their own files) and
  optionally overrides just that level's suite file (its workspace is then derived from the
  override's filename, never the canonical one, so a one-off suite can't delete another suite's
  fixtures). Case IDs are prefixed per level (`S-`/`C-`/`M-`/`SE-`) so the same number in two files
  never collides in the regression agent's duplicate-issue search. A level runs as a series of
  sessions of `CASES_PER_SESSION` consecutive cases plus a final sweep-only session (the role
  prompt's "Chunked runs" section says how a slice honours `cleanup:` lines that cross its
  boundary). It defaults to 3 when the provider declares a context window under 120k tokens
  (`MODEL_CONTEXT_TOKENS` from `providers.sh`), 8 otherwise (including under Anthropic, which
  declares no window here) — a 40-50 KB suite read whole plus twenty cases of tool output is
  what put 64k Ollama models into auto-compact thrashing, and a full suite's tool output alone
  can clear the 120k autocompact threshold before the last case even on a 200k-window model.
  Set `CASES_PER_SESSION=0` explicitly to force one session per level. `REGRESSION_CASES` narrows
  a run to the named IDs plus their dependency groups (`harness.requirements.select`, the same
  `setup:`/`cleanup:` links the fleet keeps on one lane), in the canonical file and workspace;
  the level's prerequisite is skipped, and so is a level holding none of them. The fleet (below)
  reads it the same way. Each run deletes what its
  cases generate as soon as a case (and any dependent case) is done, keeping only durable
  fixtures listed in that suite file's "Fixtures" section (workflows/assets reused across runs)
  and artifacts an open issue needs for a repro; a final sweep removes anything else. All four
  suite files are checked in (not gitignored) — they're the deliverable. At `AGENT_USERS=0` the driver
  commits any pending changes to them before and after every level it runs (with agent users on the
  sessions edit a suite tree, landed after each level, or per lane in a fleet, below), so edits made
  outside a regression run (see below) aren't lost or misattributed. The regression agent grows
  the suites over time as it finds adjacent functionality worth covering; the implementer and
  tester grow them too, but not the same way — the implementer only *proposes* a case in its
  issue hand-off comment (it doesn't have this repo checked out, and a case shouldn't be recorded
  as confirmed behavior before the tester verifies it over MCP); the tester adds the case for
  real once it verifies. Either role picks whichever suite file fits (same format, plus a
  `source:` line) — see each suite file's own "Adding a case" section for the line between
  levels. Invoke the regression agent by hand, from cron, or via the `loop` skill; it never loops
  or sleeps internally. Suite files hold only the durable test — intent, expected result,
  cleanup — never a running log of results: a case is expected to keep passing, so a pass leaves
  no trace in the file, and a failure is a GitHub Issue, not a note appended to the case. None of
  the three agents may delete or rewrite a case to make it go away, however expensive or
  low-value it looks from a single run; the only route to changing or removing one is an issue
  proposing it, filed on this repo (`dkackman/harnest`) labeled `suite` +
  `status:needs-approval`. A curator review session (`harness/passes/curator.py`,
  `agents/curator/review.md`, on the tester's model) rules on it:
  - it applies what the record settles: a stale reference, or an expectation a verified or
    `breaking-change` issue changed on purpose;
  - it denies an edit that would make a failing case pass with no such record;
  - it escalates judgment calls to Don with `owner:don`: moves, merges, audit retirements,
    the security suite beyond a stale reference, and anything touching more than 3 cases.
    His escalation delegate rules on those first (R19, below).
- **The escalation delegate** (R19): `agents/delegate/` (core + `rule`), run by
  `harness/passes/delegate.py` for dw asks (the `delegate:rule` queue, in a merged dw tree of its
  own) and for harnest suite escalations (`delegate:suite`, in this checkout; `lib/board.sh` lists them) on `DELEGATE_MODEL` (Opus 5.6 by
  default), under `delegate()` in `harness/passes/flags.py` and the guard's
  `delegate` role. Every ruling goes to `logs/delegate.jsonl` (`record`) and the
  digest's Delegate rulings section. `scripts/delegate-replay.py` replays Don's closed rulings
  through its prompt (cases, run, score); the results are
  `docs/superpowers/specs/2026-11-25-escalation-delegate-pilot.md`.

  `run-digest.sh` lists its rulings, and Don reverses one by reopening it.
  Measurements are the complement of that rule, not an exception to it: `regression-perf/`
  holds one append-only JSONL per case (`S-P001.jsonl`, …; format in its `README.md`) where
  the regression agent records every `-P` case's timing and any metric a functional case
  declares with a `metrics:` line (a payload size, a count), pass or fail. That is what makes
  "regression" a comparison rather than a feeling: with `baseline:` left `TBD` — the norm,
  since no human ever set one — the agent flags a reading more than ~50% over the median of
  the last 5 entries *or* of the full history for the same metric+condition (the second
  catches slow creep); a human-set `baseline:` is a hard ceiling on top. Per-case files so an
  agent reads only the history it needs, never the whole log. Checked in and committed by
  the drivers alongside the suite files (#135 is where the old "record it in `last run:`"
  instruction met the no-edit-on-pass rule and this replaced both).
  `regression-results/` is the drivers' own ledger beside it: one JSONL per case, a line per
  session handed it (outcome, issue, seconds where the fleet timed it), written by
  `harness/results.py` after every session and never by an agent (format in its `README.md`).
  A chunk session is handed its cases' text in the prompt (`scripts/case-text.sh`: the
  Fixtures section and each case's block) rather than reading the suite for it.
- `agents/lead/` / `harness/passes/lead.py` (by hand: `run-features.sh`, the loop driver with only the design queues, lockless) — the feature lead (roadmap R11). It owns `feature`
  issues from design to delivery, and `idea` issues: a design session decides whether an
  idea is a feature, a single fix it hands to `owner:implementer`, or not worth doing
  (R12 folded the old researcher role in here).
  - **Design and decompose** run in `harness/passes/lead.py`, as soon as a lead slot is free
    (`lib/features-pass.sh` is `run-loop.sh`'s copy)
    (`LEAD_DESIGN_IN_LOOP=0` to leave them to a hand run). They are lock-free and read-only
    against a detached worktree at `origin/develop` (the
    item's lead slot tree `<LEAD_TREE>-s<N>`, below), behind
    `lead_design()` in `harness/passes/flags.py`: read-only source, `gh issue`, `WebFetch`, plus `Write`
    (its prompt keeps it to /tmp), a `gh api` PATCH to edit the plan comment in place, the `Agent` tool for the
    one read-only code sweep, and read-only `dw` calls for measuring demand.
  - **Builds and close-outs** run in `harness/passes/code.py`, from the code pool. They use the implementer's flags, R3 gate included.
  - **The tester's `spec` kind** (`status:needs-spec`) writes `pending: #<stage>` cases
    from the approved plan before any code exists. Its verify kind judges a stage by
    those cases and bounces it to `owner:lead`.
  - **Order.** Stages are GitHub sub-issues ordered by "blocked by" links. A stage builds
    only when it has no open blocker and its parent is `owner:lead` +
    `status:plan-approved` with `decomposed vN` and `specced vN` markers for the current
    plan version N (`lib/classify.jq`). A re-plan bumps N, so decompose and spec run again
    by themselves.
  - **Approval** (`status:plan-approved`) is Don's, or his escalation delegate's right after its own
    ruling on that plan, never on a `taste` or `trust` question: `guard.py` refuses it from
    every other role.
- `harness/drivers/loop.py` (R17) — `python3 -m harness.drivers.loop [--servers lem,mini-ai]
  [--only QUEUE,...] [--once]`: the event-loop scheduler, which replaced `run-loop.sh`'s
  cycle. `scripts/loop.zsh` starts it. It reads each server's board through `lib/board.sh` (classify rows plus the claim
  holder; `hk`, `drain` and the other queries still source `run-loop.sh` in item mode for its rules, and run no session). On the first
  server's read it sets `HARNEST_GITHUB_DW`, and `board.sh` writes that read's status lines
  (`status_board_from` in `providers.sh`, the one copy of the status rule) and open issues to
  a file. The driver makes `state.json`'s board from it (with `board.fetched`, its epoch) and,
  with the harnest `owner:don` and needs-approval issues and dw's draft advisories that
  `harness/attention.py` fetches in a thread at most once a poll, writes
  `logs/loop/github.json`, the dashboard's "Needs you". A lockless run writes neither. It makes
  work items (`harness/board.py`), and starts what `harness/scheduler.py` allows as
  children of its own (`Runner`; every queue has a Python pass, `PY_PASS`: `implementer:fix`, `lead:build` and
  `lead:closeout` run as `python3 -m harness.passes.code`, `reviewer:*` as
  `harness.passes.reviewer`, `delegate:*` as `harness.passes.delegate`, `tester:*` as
  `harness.passes.tester`, `lead:design` and `lead:decompose` as `harness.passes.lead`, `curator` as
  `harness.passes.curator`), GPU sessions beside server-free
  ones. It holds each server's `.driver.lock<sfx>` as `run-loop`, owns every deploy
  (`harness/deploy_policy.py`; a failed deploy keeps `gpu:S` held until a deploy succeeds or,
  after the park, S passes its preflight), runs the nightly regression under its lock (off unless
  `REGRESSION_NIGHTLY_AT` names an hour, 0-23; `run-regression.sh` at `AGENT_USERS=0`, else
  `harness.drivers.regression`), lands
  suite trees, backs off an item that ran no session (an empty last-session file: 5 min,
  doubling to 30, cleared when one runs), pauses on a rate limit and writes `logs/loop/state.json` (the heartbeat stops
  touching it when the main loop hasn't woken for 3 intervals, so a hang shows as stalled).
  GPU testers load `PLUGIN_TREE`, refreshed before each one (a failed refresh waits a wake);
  spec/handoff testers load `<PLUGIN_TREE>-free` (with agent users on both are exports,
  `AGENT_ROOT/plugins/<server>` and `<server>-free`, R18 below); each reviewer or `delegate:rule` item gets a tree of its own,
  `<PLUGIN_TREE>-review-<slot>`, made at origin/develop before it starts (a failed refresh
  waits a wake) and removed when it ends, so overlapping reviews never share one. Every git
  call it makes is bounded (120 s); a SIGTERM during a deploy waits for the deploy, lock held.
- The loop driver's modules (R17, all in `harness/`, stdlib only; the driver is `drivers/loop.py`):
  `scheduler.py` (pure: resources `gpu:S`, `free`, `suite`, one `code` pool of
  `LOOP_CODE_SLOTS` for every server, with at most 3 features in build and never a build into the
  last code unit, and one `leadtree` pool of `LOOP_LEAD_SLOTS` for design and decompose; priority,
  the reserved free slot for `reviewer:arch`, the gpu hold; no I/O, tested on a fake clock).
  A design or decompose item reads its lead slot's own tree, `<LEAD_TREE>-s<N>` (N up to
  `LOOP_LEAD_SLOTS`, the first no running item holds), a detached worktree of lem's `SOURCE_DIR`
  that the driver resets to `origin/develop` under its git lock just before the item starts and
  keeps when it ends; the pass gets it as `HARNEST_LEAD_TREE` and does no fetch of its own. Two
  lead items never share an issue (one session per issue, `busy_issues`), and design and decompose
  are both the feature issue's own queue, so no per-feature rule is needed,
  `board.py` (board rows from `lib/board.sh` to work items, claim routing),
  `attention.py` (the dashboard's "Needs you" items, the harnest and advisory fetch with its
  rate-limit hold, and the 0600 JSON write; `dashboard/serve.py` uses the same code when the
  loop is down),
  `deploy_policy.py` (is a verify runnable on the deployed head; when to deploy, one deploy per burst),
  `deploy.py` (`run_deploy`, `preflight`, `/api/health`), `loop_state.py` (`logs/loop/state.json`,
  rendered to a temp name and renamed; statuses running/draining/stopping/paused-rate-limit/stopped),
  `suite_tree.py` (per-session suite worktrees under `<parent>/.harnest-worktrees/<harnest>/<id>`:
  `make`, `land` the working-tree diff of the suite paths onto a fresh `main`, `remove`; a conflict
  is kept on a `suite-conflict/*` or `suite-stranded/*` branch and logged `[audit] WARNING`; when
  that branch cannot be made, `land` returns `error` and the driver keeps the tree, and `make` moves
  a stale tree it cannot strand to `<id>.kept-<time>`; a landing that only appends whole new cases to
  a suite file merges with `merge=union`, and a case ID another session took first is renumbered to
  the next free one, its `contract/` files and in-diff references with it, logged `[audit] suite:
  renumbered` and noted on the issue),
  `lock.py` (the per-server driver lock, shared protocol with `providers.sh`), `gitops.py` (git with
  a timeout, in its own process group). The guard reads the session tree and base from
  `HARNEST_SESSION_TREE` / `HARNEST_SESSION_BASE` (driver-set; add-only is checked against that sha).
- `harness/passes/reviewer.py`, `delegate.py` (R17 plan 2) — the architecture, docs and UI reviews and
  R19's delegate (`delegate:rule`, `delegate:suite`) in Python, `python3 -m harness.passes.<name>
  <queue> <issue>`, at parity with `run-loop.sh`'s passes (`tests/py/test_passes_readers.py`, at
  `AGENT_USERS=0` and `all`; the UI review has no bash version, `tests/py/test_passes_ui.py`). `common.py` holds what the Python passes share (`Ctx`, `run_agent`,
  the board helpers), `flags.py` the permission lists of the reviewer, delegate, lead and curator, mirroring
  `providers.sh`'s until that copy goes (the tester's is in `harness/session.py`).
- `harness/passes/housekeeping.py` (R17 plan 2) — what the loop driver does to the board with no
  session: `run` (once a poll: issues someone else filed go to Don, a lifted stabilization freeze
  hands back what it parked, the curator's weekly consolidation report), `park <issue> <reason>` and
  `labels` (at startup). Held to the bash by `tests/py/test_passes_housekeeping.py`, but for one fix: an
  issue `gh` could not read is no longer handed back as if nothing else held it.
- `harness/passes/lead.py`, `curator.py` (R17 plan 2) — the feature lead's read-only sessions
  (`lead:design`, `lead:decompose`, in the item's lead tree, one at a time per issue through
  `logs/.lead-session.<n>`) and the curator's ruling on one suite-change request, whose outcome on the
  issue names the landing's commit. Two differences from `lib/features-pass.sh`: a design now obeys
  `DAY_BUDGET_USD` like every other session, and external filings are parked by the housekeeping alone.
  Held to the bash by `tests/py/test_passes_lead.py`.
- `harness/passes/tester.py` (R17 plan 2) — the tester's sessions, `python3 -m harness.passes.tester
  tester:spec|tester:verify|tester:handoff|tester:answer <issue>` and, with no issue, `tester:task`
  (the standing task, with `harness/task_dry.py`'s dry-round count) and `tester:closures` (the
  `closures-seen` ledger). It leaves `<last-session>.land` for the driver's suite landing. The tester
  bench runs the same module. Held to `run-loop.sh`'s `tester_pass` by `tests/py/test_passes_tester.py`.
- `harness/passes/code.py` (R17 1b) — `python3 -m harness.passes.code implementer:fix|lead:build|lead:closeout
  <issue>`: the code passes in Python, one item each, at parity with `run-item.sh`'s
  `implementer_pass` and `lead_pass` (same prompts, flags, park and escalation branches, audit,
  progress ledger and `arch_review_after`, which queues the architecture review; `tests/py/test_passes_code.py` diffs both against a stub
  `claude`). A stranded issue's item runs the triage session that unstrands it, and nothing else; a
  ready one, its fix alone (an item's queue is one issue, so the many-issue triage never runs). The
  session's cwd is `HARNEST_CODE_TREE` when set, else `SOURCE_DIR`; `HARNEST_BASE_COMMIT` from the
  driver stands for `set_base_commit`. For a `ui-review` ticket it also sends one whose check can't be
  read to Don before any session (`ui_unusable`), and comments the commit range for the reviewer when
  the work lands (`ui_review_after`). `run-loop.sh`'s passes stay as the rollback.
  The loop driver gives every code item its own worktree, `<SOURCE_DIR>-code-<slot>` at
  `origin/develop` (`harness/code_tree.py`, `venv` and `ui/node_modules` linked in), and removes it
  when the item ends (a stopped item's is kept until its slot's next code item, and the next startup
  removes any `<SOURCE_DIR>-code-s<N>` left). `SOURCE_DIR` here is always lem's, the primary's, for an item verified on any server. It makes the tree, moves `SOURCE_DIR` (nobody's work tree
  now) detached to the same `origin/develop` unless it has local changes, and runs
  `ensure_arch_tools` (`harness/arch_tools.py`, the ratchet's tools in `SOURCE_DIR`'s venv) under its
  git lock, which every fetch the driver makes into a source checkout also holds (all on the main
  thread today, so the lock is ready for an off-thread make rather than serializing threads). Each
  step is bounded (`RATCHET_TIMEOUT`, `INSTALL_TIMEOUT` in `arch_tools.py`; a timed-out install is
  killed, logged, and the item starts) and a child the driver tracks, so a signal stops it. It then
  passes the tree and its base; the pass neither fetches into the shared `refs/remotes` nor installs
  anything, and `arch_review_after` reads develop's head into the tree's own `FETCH_HEAD` (no check
  when that fetch fails).
- `harness/landing.py` (R17 1b) — what a code session did to `develop`: `refused_pushes` counts the
  `! [rejected] ... develop` results (non-fast-forward, fetch first) in the session's raw streams
  from where it started, and `landed` reads from git the commits that reached `origin/develop`.
  A session lands by a gated push to `develop` (guard and hand-off gate, `permissions.md`) and stops
  after `STOP_AFTER` (3) refusals; the driver records each ended code session in `state.json`
  (`landings`: issue, server, refused, commits) and, for a session that stopped at 3 refusals with
  nothing landed, holds that issue (`held`) until `origin/develop` moves, so it does not restart
  into the same race. The refusal count and landings are the spec's "refused pushes per landing".
- `harness/tickets.py` (R17 1b) — the ticket reads the Python code passes need (issue context,
  fingerprint, hand-off count, triaged, plan text, batch members), ported from `providers.sh`.
- Dashboard loop card (R17 1b): one card per server holds only that server's GPU (its slot, deploy,
  card busy, and `servers.<s>.queues`, which `LoopState.queues` keeps to `GPU_QUEUES`: verify, answer,
  task, closures, regression); everything else runs on this Mac and sits in the "this Mac" card, a lane
  per pool, the lanes drawn side by side since they run side by side (Don, 2026-12-05): the code pool (units in use of `LOOP_CODE_SLOTS`, the sessions,
  each issue's wait), the lead pool (`lead`: `cap` is `LOOP_LEAD_SLOTS`, its sessions and the design
  and decompose items waiting for a unit), landings and held issues, and per server GPU slot busy over a true 24 h from
  a coarse series in `loop_state` (288 five-minute buckets of gpu slot, card, code units and free
  pool use; labelled by the span actually covered while under 24 h) beside the spec's baseline
  (lem 16.6%, mini-ai 8.4%), plus the median wait of a ready verify (`gpu.<server>.verify_wait_median_secs`); `code.waiting` lists
  each code item and since when it has waited for a code unit, `code.wait_median_secs` is the
  median wait (first offer to start) of the code items started in the last 24 h, and `code.cap` is
  `LOOP_CODE_SLOTS`. A landing is recorded only for a session that landed commits or was refused.
- `lib/run-item.sh <pass> <queue> <issue>` (R17; issue-less passes take `<pass>` alone, `park`
  `<issue> <reason>`) — one pass of `run-loop.sh` for one issue. The live loop no longer starts it:
  it stays as the fallback, and as what the parity tests compare the Python passes with. The queue is part of the item: the pass runs only that queue's branch, for exactly
  that issue (`HARNEST_ITEM_QUEUE`; no parent-to-stage widening, so a feature parent's spec item
  never runs a stage's verify outside the deploy drain). It sources `run-loop.sh` with `HARNEST_ITEM=1`, which skips
  the lock, the startup deploy, `check_target_on_develop`, the plugin-tree refresh, every
  suite commit and `main`. A tester or curator item runs in `HARNEST_SESSION_TREE` (its own
  suite worktree, `harness/suite_tree.py`) and leaves `<last-session>.land` for the
  scheduler's `land()`; `park <issue> <reason>` parks with Don for the scheduler (a deploy
  that failed twice). The pass list and environment are in its header.
- `run-release.sh` / `lib/release.sh` / `agents/release/` (R14) — cuts a release in stages
  Don runs: `freeze`, `check`, `review`, `notes`, `gates`, `accept`, `status`, `cut`. It
  records each gate as a marker comment on the release issue, keyed to the full
  `origin/develop` commit (`<!-- harnest:release-gate <gate> <sha> <result> <ts> <mac> -->`),
  signed with an HMAC under `RELEASE_KEY_FILE` (`lib/release_mac.py`, harnest#140): every agent
  posts as Don's login, so an unsigned marker is ignored and no role may read the key. `cut`
  refuses unless every gate passed, was accepted, or was carried on the commit it merges.
  Review, security and regression carry across the notes, and review and security
  across a verified release-blocker's fix (`release_carry_ok`). `accept check --waive`
  records `harnest:release-waive` markers that later checks honour. The review
  and notes sessions are read-only and file nothing (`RELEASE_PERMISSION_FLAGS`). The
  driver files their findings: public ones as issues, `release-blocker` for blockers, and
  security ones only as private draft advisories (`scripts/file-advisory.sh`; if filing
  fails, the findings stay in `logs/release-<v>/security-unfiled.json`). `guard.py` refuses both markers, and
  both release labels, from every agent. The `gates` stage needs the driver lock free, so
  stop the loop first. At `AGENT_USERS=all` the sessions run as `harnest-agent`, and everything else as
  Don from a clone only he can write, `AGENT_ROOT/tools/dw-agent`, which the first run makes. [releasing.md](releasing.md) has the stage list and knobs.
- `lib/classify.jq` (R12) — the ticket protocol's state machine, in one place. It maps
  every open issue (labels, parent, blockers, sub-issue counts, the lead's phase markers)
  to the queue that runs it next, or to `don`, `wait`, `external` or `stranded`. Every
  driver queue (through `lib/board.sh` in the live loop, `queue_issues`/`still_ready` in `providers.sh` in
  the bash one), the digest and the
  post-session audit read it. "Stranded" means no queue will ever pick the issue up: the
  audit warns on it, the digest lists it, and the implementer's triage unstrands it
  (`stranded_here` in `harness/passes/code.py` and `run-loop.sh`). Change who acts on what here, not in a
  driver.
- `run-bench.sh` / `bench/` — the replay benchmark (roadmap R1). It re-runs the
  implementer, with its real role prompt plus `bench/replay-note.md`, on curated
  already-verified issues. Each run starts from a clone holding only history up to the
  commit before the real fix, with no remote. `gh`/`ssh`/push/web are denied and there's
  no MCP, because the real fix is on GitHub. `PYTHONPATH` points at the clone, because the
  shared venv's editable install otherwise imports `SOURCE_DIR`. Scoring covers new pytest
  failures against that commit's own failures, the real fix's tests on the candidate, file
  overlap, and an Opus judge verdict. Results are one JSONL row per case in
  `bench/results/results.jsonl` (checked in, append-only); `--summary` groups them by
  `BENCH_LABEL`. At `AGENT_USERS=all` the case clones are `harnest-agent`'s, under
  `AGENT_ROOT/clones/bench`, and git, pytest and the session run there as it. Offline, so no driver lock. Use it before and after any change to
  `agents/implementer/` or the implementer's model. `BENCH_RUN_MAX_USD` caps a whole
  sequential run. `scripts/bench-if-stale.sh` is the weekly launchd job (R21 trigger 2): it
  benches only when `harness/bench_status.py` says the implementer's bench is not current.
  The tester has a replay bench of its own (harnest#432): `bench/tester_snapshot.py` freezes past
  hand-offs as cases, and `harness/drivers/tester_bench.py` replays them through the live verify
  path (`harness.passes.tester`, unchanged) on mini-ai, in a throwaway harness copy against a fake `gh`
  board (`harness/tester_bench_session.py`), holding mini-ai's driver lock and putting `develop`
  back after (`harness/tester_bench_server.py`), scored by `harness/tester_bench_score.py`. Its append-only ledgers sit beside `tester.jsonl` in
  `bench/results/`: `retire-proposals.jsonl`, `intake-proposals.jsonl` (what intake filed) and
  `intake-applied.jsonl` (what a run froze). See [benches.md](benches.md).
  The implementer's auto-mode classifier has a replay of its own (R22):
  `harness/drivers/automode_replay.py` makes each call in `bench/automode/calls.json`, one per
  fresh fix session, with the implementer's settings minus the guard hook, and compares the
  classifier's verdict with Don's label (`bench/results/automode.jsonl`). An allowed call really
  runs, so every session is under `sandbox-exec`: writes only under its own root, a throwaway
  HOME there (its login a copy of claude's one keychain item, deleted when the run ends), no
  reads of Don's home beyond `claude`'s binary, nothing run that the run wrote but the stubs (their folders read-only),
  no `launchctl`/`osascript`/`open`/`security`, no keychain or ssh agent, stub
  `gh`/`ssh`/`curl`, and no network but a local proxy to `api.anthropic.com`. `--probe`
  checks that from inside the sandbox (33 probes), and every run checks it first. No driver lock.
- `run-curate.sh` / `agents/curator/` (R5; `audit` kind here, `review` kind in `harness/passes/curator.py`), `run-retro.sh` / `agents/RETRO.agent.md`
  (R7) and `run-digest.sh` (R9; its "Deferred" section, R15, is built without the model)
  are standalone drivers that only propose changes. None of
  them edits a suite, prompt or driver, and none takes the driver lock (no MCP).
  Started in the loop's checkout without an `AGENT_USERS`, as launchd does, each takes the loop's
  (`recorded_agent_users` in `providers.sh`), as do `run-bench.sh`, `run-release.sh` and the Python regression drivers
  and `run-features.sh` (`run-regression.sh` runs only at `0`, so it refuses there when the loop's is anything else):
  at `all` the audit and the retro run as `harnest-agent`, the digest as `harnest-tester`.
  - **Curator:** files one issue per level on **this** repo, labeled `suite` +
    `status:needs-approval`, and searches the ticket repo for case history. Its evidence is
    a per-chunk cost table parsed from `loop.log`. Weekly, the loop's housekeeping files coupling that moved
    in dw's `arch_report.py` as `consolidation` + `owner:don` issues (`lib/consolidation.py`).
  - **Retro:** files up to three `harness` + `status:needs-approval` issues on **this**
    repo (`dkackman/harnest`), from an evidence digest the driver computes. The window
    since the last retro is byte offsets in `logs/retro-seen.json`. It rules on earlier
    proposals first: the digest lists each applied `retro:` issue that has no
    `retro-outcome:` comment yet, with its `measure:` text counted in this window, and the
    session posts one verdict comment per issue before proposing anything new.
  - **Digest:** a tool-less summary of the `owner:don` queue. Its "Benches" section
    (harnest#434, roadmap R21 trigger 1) comes from `harness/bench_status.py`, built
    without the model: per benched role, the bench row closest to what runs now (on the
    role's current model if any is, then fewest commits since its prompt) and whether a
    commit since touched the prompt files `role_prompt` assembles for the bench's kind, or
    the role's model moved: the environment's `<ROLE>_MODEL`, else the one the checkout's last
    loop start remembered (`logs/loop.settings`), else the default (`role_model` in
    `harness/drivers/loop.py`). "Benches: current."
    when nothing did; a failure says so. The retro's evidence carries the same lines, and
    `python3 -m harness.bench_status --json` is the verdict R21's later triggers read.
- `harness/` (R8) is the Python port, stdlib only. `harness.drivers.regression` is
  `run-regression.sh` at parity (`tests/test-regression-py.sh` diffs the two), except that it holds lem's `regression_skip_cases` back too. The
  **regression fleet** runs a level across every server's lanes at once:
  `python3 -m harness.drivers.fleet [--plan] <level|all>`. It's dispatched by each case's
  needs in `regression-requirements.json`, from `python3 -m harness.drivers.requirements`.
  Servers' policy is in `targets/dw/profile.toml`, and their facts come from the server at
  startup. Before any session it checks that this machine reaches each server the way a session
  does (`ssh <host> true` and a `claude -p` stopped at its init event, harnest#419): the fleet's
  own health check runs in-process and can pass while its child sessions are refused. Live
  progress is on the dashboard's `/regression` page, which also shows a run started from Controls that
  failed in setup, with its last lines of output (`failed_start` in `dashboard/control.py`). Spec:
  `docs/superpowers/specs/2026-10-18-regression-fleet.md`. `--rotate` (harnest#408,
  `harness/rotation.py`) runs only the slice of an over-budget level that fits its budget
  minutes (`CURATE_BUDGET_<LEVEL>`): the least recently run cases by the results ledger,
  never-run first, filled by the fleet's per-case time estimates, plus its script cases.
  Nothing is stored between runs, so a case a run missed goes first in the next. Release
  gates and `REGRESSION_CASES` runs never rotate.
  At `AGENT_USERS=0` both drivers' sessions edit the checkout, which the driver commits. As
  `harnest-tester` (R18), which the loop's checkout takes from the loop's own setting, they edit a suite tree of `main` (`harness/lane_tree.py`): one per level
  (`regression-<server>`), or one per fleet lane for the run (`fleet-<lane>`). The driver lands
  each once its sessions are gone, stopped runs included, then commits the results ledger, which it
  writes in the checkout itself. A session on another server lands only its own
  `regression-perf/<server>`; a suite edit there goes to a `suite-stranded/` branch, where at `0`
  the fleet's closing commit takes it. The checkout must be on `main` and under
  `AGENT_ROOT`, and a suite-file override a file on it. The case text and Fixtures section a prompt
  carries come from the tree, so a sweep knows a fixture an earlier session added. The first SIGTERM,
  SIGHUP or Ctrl-C stops such a run; later ones are ignored while its sessions end and its trees land
  (`session.stop_once`, `gitops.uninterrupted`).
- `contract/` (R6) holds script-run regression cases: a standard-library MCP client
  (`mcp_client.py`), a runner (`run.py`) and JSON cases keyed by suite case IDs.
  The regression drivers run a case by script only when its suite block carries
  `runner: script` and the JSON exists. They then drop that case from the agent's chunks
  and give the report to the level's last session, which files failures only. Marking a
  committed case edits it, so it needs approval like any other change to a case; a case
  the tester adds may be born a script case (`agents/tester/cases.md`, "Script cases"),
  its JSON run once from `/tmp/dw-contract` and committed with the suite edit
  (`contract/cases` is a suite commit path). The implementer never touches `contract/`
  (permissions.md says how the guard holds both).
- Tickets live as **GitHub Issues** on `dkackman/diffusers-workflow` (not in this repo) — both
  agents act on them with the `gh` CLI, authenticated on this machine (an agent user has its own
  tokens, [agent-users.md](agent-users.md)). Filed with the
  "MCP agent-loop ticket" template (`.github/ISSUE_TEMPLATE/mcp-ticket.md` in that repo). Tickets
  filed before the 2026-09-12 migration to Issues were carried forward there too (see "Ticket
  protocol" below); GitHub is the only ticket history now. `logs/` — per-agent and combined
  output, gitignored. Every driver runs `claude -p` in stream-json mode through
  `render_stream` (`providers.sh`; `harness/stream.py` in the Python drivers), so `<role>.log`/`loop.log` show each tool call, each tool
  result's size, a `· ctx=Nk` line per model turn, and a final `usage:` line (turns, duration,
  cost, peak context, token totals) per session — `grep usage: logs/loop.log` is how to see
  which role and cycle spent the budget; the raw events are kept in `<role>.jsonl`. The tester
  also keeps `qa-bible.md` here (gitignored) as its memory across
  cycles — a snapshot (cast, assets, workspaces, episode ledger, current house rules, next step)
  capped at ~12 KB by `agents/tester/standing-task.md`, not a journal; per-cycle narrative belongs on the issues.

`scripts/gpu-busy.py [--days 14] [--log logs/loop.log] [--repo OWNER/REPO] [--json]` is the R17
baseline meter: per day, `gpu_slot_busy_pct` (tester plus regression session seconds over
wall seconds), `standing_task_interval_secs` (mean gap between `tester:task` headers),
`closes` (dw issues closed `completed`, via `gh issue list`, only when `--repo` is given) and
`cost`; window totals add `cost_per_close`. The log has no dates, so it applies the dashboard's
rollover rule (a time earlier than the previous header's means the next day) anchored on the
log's mtime. Pre-scheduler numbers: `docs/superpowers/specs/2026-11-18-loop-scheduler-baseline.json`.

`tools/dw-setup/` (harnest#458) is the tester's one shell on a dw host, for cases that run
`dw setup` (C-F1665 on). `remote.py` is installed root-owned on the host as the forced command of
`harnest-tester`'s runner key there. It reads a case spec on stdin (seed files under a
throwaway `HOME`'s client dirs, `dw setup` flags from a fixed list, and a `stat` inside the checkout), runs
`<checkout>/venv/bin/dw setup` with `CODEX_HOME` and `XDG_*` unset, and prints each step's exit
status, output and the `HOME`'s tree before and after it, with hashes. It hides the GPU
(`CUDA_VISIBLE_DEVICES` empty), since importing dw would otherwise open a CUDA context beside the
server's. On minid, `dw-setup.py`
checks the spec with the same `validate()`, sends it to `dw-setup-<server>`, and reports
whether the host's runner is the checked-in one (`runner_current`). The spec format is in
`remote.py`'s header and `agents/tester/core.md` ("dw setup cases"). Install and update are
in `docs/harness/agent-users.md`, step 13 (`scripts/server-tester-setup.sh`).

`tools/ui-check/ui-check.mjs` (Task 8b, R17) is the tester's one way into dw's web UI, for
the suite's **Web UI, black-box** cases (C-F1028 on). It is a fixed headless-Chromium runner
on `playwright-core` (pinned in `tools/ui-check/package.json`; `node_modules` is gitignored, so
run `cd tools/ui-check && npm install --no-audit --no-fund` once per checkout, which uses the
Chromium builds already in `~/Library/Caches/ms-playwright`). The tester writes no code: it
writes a JSON spec of steps to `/tmp/dw-ui-<case>.json` and runs `node
$HARNEST_ROOT/tools/ui-check/ui-check.mjs <spec>`, the exact line its runtime note
(`runtime_note`, for the tester and the regression agent) spells with the absolute root; the
step kinds and the output are in the file's header and `agents/tester/core.md` ("Web UI
cases"). `record`/`recorded` capture the requests matching a glob (mocked or not) for the
cases that check what the page sent; `stub {url_glob, json, status, method}` answers without
sending: as a write stub (`method` POST, PUT, PATCH or DELETE; harnest#296), a same-origin
request of exactly that method on any path, fulfilled by the runner and never fetched, so
the lock stays the last route (a glob naming an origin must name the base's; a GET on it gets
the real answer). A Run click need not queue a GPU job, and a save, keep, move or delete flow
can be driven; a stubbed write proves the request and the page's reaction, never what the
server stored. As a GET stub (the default on any glob but the allowed write routes), a GET or HEAD on any same-origin path, which changes nothing on the server, to
play a 404 or 500 page-data load. `mock` takes `status` too (the real answer's, replaced),
and `abort {url_glob}` fails same-origin GETs as a network error; neither reaches a write the
lock refuses. `stream {url_glob, events, status, once, delay_ms}` (harnest#295) answers a
same-origin GET with a `text/event-stream` body built from 1-200 `{data, event, id, retry}`
(at most 256 KB) and ends it, never sending the request: dw's UI follows a job with
`EventSource`, which reconnects when the body ends, so a `status` stub on the same glob
registered before a `once` stream plays the stream giving up (dw#1650). `viewport {width,
height}` (320-3840 by 240-2160) resizes the page from that step on, for layouts at a width
(dw#1611); a run starts at Playwright's 1280x720. `inspect` reports the
element's attributes (at most 40, values cut to 4096 characters with the cut ones named in
`attributes_cut`, an `on*` handler as `"<handler>"`, never its code), `dup_ids` the DOM ids used more than once,
and `window_flag {name}` one primitive `window.__name` (the name checked against
`^__[A-Za-z0-9_]{1,40}$` at validation, read as a property in the page, never evaluated as an
expression; objects, functions and strings over 200 chars fail the step). `fetch {path,
method}` is a direct GET or HEAD of one base-origin path from the runner's own process (not
the page, so mocks, stubs and aborts do not apply), for the JSON and OpenAPI reads a page
never shows (harnest#262): the path must start with one `/` (no scheme, `//host`, backslash
or control char), resolve onto the base origin and be `/api/...` or exactly `/openapi.json`,
checked at validation and again on the resolved pathname (no dot segment, even
percent-encoded), so the UI's bundle, which is dw source, stays out of the source-blind
tester's reach. The session's token goes as the bearer header, a 3xx is returned with its
`location` (a path, or `<off-origin>`) and never followed, and at most 256 KB of the body is
read (`truncated` past that; parsed when JSON and whole, text with `json_error` when it does
not parse or is too deeply nested to print). A body still coming when the 30 s step timer
fires (an event stream) returns what was read, `truncated` and `timed_out`. Text is scrubbed
of the token before any cut, and a cut's trailing token prefix is scrubbed too. This is more
than the page can do (`goto` refuses non-HTML and carries no bearer token), hence the path
allowlist. `fetch` also sends exactly two kinds of write, and no others (`FETCH_WRITES`,
dw#1861): `PUT /api/workspaces/<ws>/requests/<id>`, a request save as the user (`by:
"user"`), which MCP cannot send, and `PUT`/`DELETE /api/preferences[/<key>]`, the overlay,
which has no MCP set tool (approved on dw#1723, harnest#319). They are checked at validation and again at
send, on the resolved pathname and on its decoded form, so an encoded `/` reaches no other
route. A `PUT` carries the spec's `json` as its body, `if_match` goes as `If-Match`, and
every answer's `ETag` comes back as `etag`. The page's own writes stay locked. Globs are matched by the runner's own linear matcher
(also handed to Playwright's routes as a predicate), and `expect_text`'s regex runs in the
page, so a tester's backtracking pattern hangs the page, not the runner: the step cap, the run
cap and SIGTERM (which closes the browser and prints the partial result; one JSON document
per run, whichever ends it) still fire. Auth: dw's UI sends the bearer token it keeps in
localStorage `dw-api-token` (JSON; dw `ui/src/lib/token.ts`, `storage.ts`); the runner sets it
with `addInitScript` before any page script, from the session's MCP config file, whose path
the driver passes as `HARNEST_MCP_CONFIG` to tester and regression sessions (`run_agent`,
`run-regression.sh`, `harness/drivers/regression.py`; the entry on the base origin, its
`Authorization: Bearer` header). Never from the spec; no file or no token runs without one;
the token is replaced by `<token>` everywhere in the output. Screenshots are not scrubbed (a
settings page that shows the token would show it). Locators are visible text and
role only. The run is locked to the server's origin (`DW_URL` without its path, required:
exit 2 without it, and a spec `base` must match it; the tester's and the regression agent's
sessions carry `DW_URL` in their environment, `run_agent` and `run-regression.sh`): any other
request or WebSocket is aborted and listed in `blocked`, a main-frame navigation elsewhere
(file:, data:) goes back to `about:blank`, and downloads, permissions, service workers and
popups are off; `goto` fails a document that is not `text/html`. On the origin only GET and HEAD pass, plus POST to `/api/validate`,
`/api/jobs`, `/api/jobs/<id>/cancel` and `/api/jobs/<id>/rerun` (the tester's `rerun_job`;
not `/rerun-restart-batch`); every DELETE, PUT, PATCH and other POST (the REST
routes behind `delete_model` and `update_diffusers`, which the tester's MCP session denies,
cache clears, saves) is aborted and listed in `blocked`, and a `mock` cannot fetch one.
Screenshots go to a fresh `mkdtemp` dir per run under the OS temp dir (0700), each file
created new (O_EXCL, O_NOFOLLOW, 0600) and listed in `shots`. 30 s per step, 300 s per run. The spec must
be a regular file `/tmp/dw-ui-*.json` of at most 256 KB owned by the running user (opened
O_NOFOLLOW, O_NONBLOCK), else exit 2; otherwise it exits 0
with one JSON document on stdout. The consumer allowlist names exactly that `node` form and
`guard.py` holds it to it (no other node/npx/npm, no write under `tools/ui-check`).
`tests/test-ui-check.sh` drives it against a fixture page and skips when `node_modules` is
missing.

Planned evolution of the harness itself (replay benchmark, hooks, feature specs, suite
curation, retro loop, SDK port) is tracked in `HARNESS-ROADMAP.md`. Read it before a
structural change to the drivers or role prompts.

## R18: agent users

Sessions run as separate OS users when `AGENT_USERS` is `consumer` or `all` (`0`, the default,
runs everything as `don`; in `AGENT_ROOT`'s checkout `scripts/loop.zsh` defaults to `consumer`, or the
value it last ran with). At `consumer` the tester, regression, digest and bench judge sessions run as
`harnest-tester`; at `all` the implementer, lead, curator, reviewer, delegate, release and retro sessions also run as
`harnest-agent`. Setup and the boundary check: [agent-users.md](agent-users.md).

- `harness/agent_user.py`: the seam. Maps every role to a class (code or consumer) and a user;
  reduces a session's environment to an allowlist (no `GH_TOKEN`, `SSH_AUTH_SOCK` or secrets the
  model env doesn't name); hands the prompt and `--mcp-config` files to the user
  (`AGENT_ROOT/handoff/<user>`, a fresh 0640 copy, never through a planted name); builds the
  `sudo -n -u <user> -H AGENT_ROOT/bin/agent-exec` prefix; stops a session through
  `sudo -u <user> /bin/kill`; and shares a suite tree's working files with the session's user,
  never its git metadata; Don's git there is pinned to harnest's gitdir (`harness/gitops.py`). A refusal never falls back to running as `don`.
  `harness/session.py` (Python drivers) and `providers.sh` `run_claude_session` (bash items) call it.
- `harness/agent_clone.py` (stage 2): the one place that runs a command in the agent clone
  (git, pip, npm). At `all` it runs as `harnest-agent`; below `all` it runs directly, since the
  clone is Don's. A timeout kills the whole process group, through sudo. `harness/gitops.py` and
  the code-tree code (`harness/code_tree.py`) take it as their git runner.
- Mirrors (stage 2): `AGENT_ROOT/mirror/<clone>.git`, Don's bare mirror of each dw repo, mode 0700,
  fetched from GitHub by the driver. At `all` every decision reads there (`HARNEST_DW_MIRROR`), not
  in the agent's clone. The split: `AGENT_ROOT/clones` is the agent's; a release's own clone is
  `AGENT_ROOT/tools`, Don's. The tools Don runs that only read dw's history (replays, bench case freezing)
  read the mirror where there is one (`history_dir` in `harness/profile.py`). Don's `~/src` clones
  serve what runs at `0`, and the loop's below `all`.
- `harness/plugin_export.py`: the consumer roles' plugin tree when agent users are on, a
  `git archive` of `plugins/dw` under `AGENT_ROOT/plugins/<server>`, no `.git`, swapped in by one
  symlink rename. The tester never sees the dw clone.
- `scripts/agent-exec`: runs as the agent user; refuses an env file that is not the user's own
  and 0600, sources it, fixes `PATH` (with the gh router first), and execs the session.
- `scripts/gh-route`: installed as `AGENT_ROOT/bin/route/gh`. Picks the user's per-repo GitHub
  token (`GH_TOKEN_DW` or `GH_TOKEN_HARNEST`) by the repo a command names, including git's
  credential requests.
- `scripts/agent-root-setup.sh`: lays out `AGENT_ROOT` (`/Users/Shared/harnest`): `bin/`,
  `handoff/`, `plugins/`, `clones/`, `mirror/` (with `--code-agent`, for `all`), the loop's checkout `harnest/` and the suite trees, with
  groups and modes that never make git metadata Don owns writable by an agent.
- `scripts/server-agent-setup.sh <host>`: prints the commands that give a dw server its
  `harnest-agent` account, from the profile (`home`, `hf_cache`, `backend`).
- `scripts/r18-boundary-check.sh <user>`: the live probe of the whole boundary.
- `targets/dw/profile.toml` `[clones]`: at `all`, the clones resolve under
  `AGENT_ROOT/clones` (`profile.clone_dir`).

