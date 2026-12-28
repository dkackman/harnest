# Isolation and permissions

The overview. [permissions.md](permissions.md) has the per-role detail, the hand-off gate and the push gate.

No agent runs with `--dangerously-skip-permissions`. A headless session never prompts: a
call that would have prompted is denied, and the denial comes back to the agent. What
differs by role is what gets approved automatically.

- **Tester and regression agent:** `--permission-mode dontAsk` plus an explicit allowlist
  (`CONSUMER_PERMISSION_FLAGS`). It allows:
  - `mcp__dw__*`, except `delete_model` and `update_diffusers`, which are denied outright;
  - the `dw` skills;
  - `gh issue` and nothing else from `gh`, since `gh api` or `gh repo clone` would expose
    the source;
  - file tools for the suite files and `qa-bible.md`;
  - a few read-only shell helpers.

  There's no `ssh`, `curl`, `python`, or `git` write; the drivers commit suite edits
  themselves. The one gap is that `Read`/`Edit`/`Write` can't be limited by path, so the
  prompts cover it. If a legitimate need is denied, widen the list on purpose.
- **Implementer:** `--permission-mode auto`. Its shell use (`git`, `gh`, `ssh lem`,
  `pytest`, `uv`, …) can't be listed up front, so the classifier approves routine work and
  denies destructive or exfiltrating actions. The classifier's description of the
  environment is [`agent-settings/implementer.json`](../../agent-settings/implementer.json),
  passed with `--settings`.
- **Feature lead, design and decompose:** `dontAsk` plus `lead_design()` in `harness/passes/flags.py`:
  read-only source, read-only git, read-only `dw`, `gh issue`, `WebFetch`, and writes only
  to /tmp and to its own plan comment. Its builds and close-outs use the implementer's
  flags.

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
- No role can add an `owner:*` label without removing one in the same command.

The hook is wired through `agent-settings/implementer.json` and
`guard_settings consumer` (`providers.sh`). It matches command text, so it catches mistakes, not a
determined workaround; the audit is still the backstop.

**What sessions don't get.** Every session runs with `--setting-sources project,local` and
`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, so no user-level plugins, hooks, memory or MCP servers
reach an unattended agent. `--tools` limits each role to the built-in tools it uses.
`--mcp-config` together with `--strict-mcp-config` gives each role only the `dw` server,
with no account-level connectors. The tester and regression agent load the `dw` plugin
with `--plugin-dir` from `PLUGIN_TREE`, which the driver resets to `origin/develop` (the
commit `lem` runs) before every tester pass. A skill fix is therefore testable in the cycle
it merges.

That leaves two deploy paths, and the implementer says which one a fix used:
- **Server code:** merge to `develop`, then deploy `develop` on `lem`.
- **Plugin or skill changes:** merge to `develop` and push, with no restart needed.
