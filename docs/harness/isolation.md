# Isolation and permissions

The overview. [permissions.md](permissions.md) has the per-role detail, the hand-off gate and the push gate.

No agent runs with `--dangerously-skip-permissions`. A headless session never prompts: a
call that would have prompted is denied, and the denial comes back to the agent. What
differs by role is what gets approved automatically.

- **Tester and regression agent:** `--permission-mode dontAsk` plus an explicit allowlist
  (`consumer_permission_flags` in `harness/session.py`; `CONSUMER_PERMISSION_FLAGS` in
  `providers.sh` is the bash drivers' copy). It allows:
  - `mcp__dw__*`, except `delete_model` and `update_diffusers`, which are denied outright;
  - the `dw` skills;
  - `gh issue` and nothing else from `gh`, since `gh api` or `gh repo clone` would expose
    the source;
  - `Write` and `Edit` on the suite files, `contract/cases/*.json`, `regression-perf/`,
    `qa-bible.md` and `/tmp` only;
  - a few read-only shell helpers, and three fixed runners: the web UI's, and, for the tester only,
    the contract cases' and the dw setup's.

  There's no `ssh`, `curl`, other `python` or `node`, or `git` write; the drivers commit suite edits
  themselves. The one gap is that `Read` isn't limited to those paths, so the
  prompts cover it. If a legitimate need is denied, widen the list on purpose.
- **Implementer:** `--permission-mode auto`. Its shell use (`git`, `gh`, `ssh lem`,
  `pytest`, `uv`, …) can't be listed up front, so the classifier approves routine work and
  denies destructive or exfiltrating actions. The classifier's description of the
  environment is [`agent-settings/implementer.json`](../../agent-settings/implementer.json),
  passed with `--settings`.
- **Feature lead, design and decompose:** `dontAsk` plus `lead_design()` in
  `harness/passes/flags.py` (`LEAD_DESIGN_PERMISSION_FLAGS` is `run-loop.sh`'s copy):
  read-only source, read-only git, read-only `dw`, `gh issue`, `WebFetch`, `Write` under /tmp
  only, and edits to its own plan comment. Its builds and close-outs use the implementer's
  flags.
- **Reviewer, delegate, curator:** `dontAsk` plus a list each; see [permissions.md](permissions.md).

**Guard hooks.** A `PreToolUse` hook,
[`agent-settings/hooks/guard.py`](../../agent-settings/hooks/guard.py), refuses the protocol
violations that are cheap to spot on a command line, at the moment of the call. The agent
gets the reason back and can correct itself, rather than the audit finding it later.
- The implementer can't close an issue as `completed`, add `status:verified`, lift an
  `owner:don`/`status:needs-approval` park, push to `master`, or force-push.
- The implementer can't hand off (`status:fixed-pending-verify`) with uncommitted changes,
  with `ruff` failing on files it changed, with the UI's `check`/`lint`/`test` failing when
  it changed `ui/`, or with a test failing that passed on `develop`
  when the session began. The driver exports that commit as `HARNEST_BASE_COMMIT`.
- The tester and regression agent can't close as `completed` or add `status:verified` in a
  session that has made no `mcp__dw__*` call.
- No role can add an `owner:*` label without removing one in the same command, unless the issue
  has none. The curator is exempt: harness-repo issues carry no owner label.

The hook is wired through `agent-settings/implementer.json` and
`guard_settings <role>` (`harness/session.py`; `providers.sh` for the bash drivers). It matches command text, so it catches mistakes, not a
determined workaround; the audit is still the backstop. The hard boundary is separate OS users for the sessions
(`AGENT_USERS`, [agent-users.md](agent-users.md)).

**What sessions don't get.** Every session runs with `--setting-sources project,local` (the reviewer and release sessions with `local` alone; the lead's design and decompose and the delegate with none) and
`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, so no user-level plugins, hooks, memory or MCP servers
reach an unattended agent. `--tools` limits each role to the built-in tools it uses.
`--mcp-config` together with `--strict-mcp-config` gives each role at most the `dw` server,
with no account-level connectors. The tester and regression agent load the `dw` plugin
with `--plugin-dir` from a plugin tree the driver sets to `origin/develop` before every GPU
tester session: `PLUGIN_TREE`, or with agent users on an export under `AGENT_ROOT/plugins`. A
skill fix is therefore testable as soon as it merges.

That leaves two deploy paths, and the implementer says which one a fix needs. No session deploys:
- **Server code:** merge to `develop` and push; the driver then deploys `develop` on the server.
- **Plugin or skill changes:** merge to `develop` and push, with no restart needed.
