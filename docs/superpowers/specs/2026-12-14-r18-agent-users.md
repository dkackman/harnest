# R18: agent sessions as separate OS users

Status: design, 2026-12-14. Decisions by Don the same day (marked **Don**). Roadmap: R18 in
`HARNESS-ROADMAP.md`. Plan: `docs/superpowers/plans/2026-12-14-r18-agent-users.md`.

## Goal

The OS, not the guard, enforces two rules:

- **No agent session deploys, restarts or signals a dw server.**
- **No consumer session (tester, regression, bench) reads dw source.**

The guard stays, as a fence against mistakes (`permissions.md` already says it is not a boundary).

## What the code shows today (2026-12-14)

- **Who runs sessions.** Every `claude -p` runs as `don`, started by the driver with
  `subprocess.Popen(..., start_new_session=True)` (`harness/session.py`) or by `run_claude_session`
  in `providers.sh`.
- **Environment.** Sessions get Don's whole environment (`base_env` copies `os.environ`).
- **Credentials.**
  - `gh` uses Don's OAuth token from the keyring (scopes `repo`, `workflow`, `gist`, `read:org`).
  - Claude uses Don's login from his keychain.
  - MCP is HTTP with a bearer token in a private `--mcp-config` file. No ssh is involved.
- **ssh from sessions.** Implementer and lead sessions use `ssh lem` / `ssh don@lem` for real work, not
  only reads:
  - venv `python`, `nohup` benches, `scp`, `kill` of their own spikes;
  - `curl` to the API with a token;
  - `journalctl`, `nvidia-smi`.

  Tester and regression sessions have no `ssh` in their allowlist.
- **develop.** Code sessions push to `origin/develop` themselves (`harness/landing.py`).
- **Paths.** `/Users/don` is `750 don:staff`; `~/.claude` and `~/src/dkackman/*` are `755`.
- **The tester's plugin tree** (`~/src/dkackman/dw-agent-plugin*`) is a full dw clone. The tester
  needs only `plugins/dw` from it.

## Decisions

1. **Two Mac users (Don).**
   - `harnest-agent` runs the code roles.
   - `harnest-tester` runs the consumer roles.
   - Neither is in `staff`.
   - Groups:
     - `harnest-code`: `harnest-agent` and `don`;
     - `harnest-consumer`: `harnest-tester` and `don`;
     - `harnest-agents`: all three.
2. **A unix account on each server, not a forced-command wrapper (Don).** `harnest-agent` on lem and mini-ai has:
   - its own key;
   - read on Don's dw checkout, venv and HF cache;
   - its own home for spikes;
   - log access by group.

   It cannot write the checkout, restart Don's `dw-serve` unit or signal Don's processes, so
   `deploy.sh` fails as that user whatever it is named. Only the code user's key is installed;
   consumers get no ssh.
3. **Pushes to develop stay with code sessions in R18 (Don).** Cutting them needs a driver credential a
   develop ruleset can tell apart from Don's (a GitHub App or deploy key). That is R18 phase 2,
   not this plan.
4. **Scoped credentials (Don).**
   - **GitHub:** one fine-grained PAT per agent user.
     - Code PAT: contents, issues and pull requests read/write on `dkackman/diffusers-workflow`; issues read/write and contents read on `dkackman/harnest`.
     - Consumer PAT: issues read/write on both repos, contents read on `dkackman/harnest`.
   - **Claude:** one `claude setup-token` token per user.
   - **Storage:** each user's `~/.config/harnest/env` (mode 0600, owned by that user).
   - **What the driver never does:** read these files or pass Don's tokens.
5. **Launch through sudo.**
   - **sudoers rule:** `don ALL=(harnest-agent,harnest-tester) NOPASSWD:SETENV: ALL`.
   - **Command:** the driver runs `sudo -n -u <user> -H --preserve-env=<allowlist> <AGENT_ROOT>/bin/agent-exec claude -p ...`.
   - **agent-exec:** runs as the agent user. It loads that user's `env` file, sets `PATH`, and `exec`s the command.
   - **Failure:** a failed `sudo -n` fails the session; it never falls back to running as Don.
   - **Stopping a session:** goes through `sudo -n -u <user> /bin/kill -<SIG> -- -<pgid>`, because
     Don cannot signal another user's processes.
6. **Environment by allowlist.** Kept:
   - the variables the harness itself sets (`HARNEST_*`, `DW_*`, `CLAUDE_CODE_*`, `MCP_*`, the
     model env's `ANTHROPIC_*`);
   - the named session variables (`TICKET_REPO`, `SOURCE_DIR`, `PLUGIN_TREE`, `SUITE_EDITS`, ...).

   Never kept: `GH_TOKEN`, `GITHUB_TOKEN`, `SSH_AUTH_SOCK`, `HOME`, `USER`, `LOGNAME`.
7. **Agent trees live under `AGENT_ROOT` (default `/Users/Shared/harnest`), not under `/Users/don`.**
   Granting search on `/Users/don` would expose every `755` tree below it, `~/.claude` included.
   - **`harnest/`:** the checkout the loop runs from. Owned by `don`, group `harnest-agents` read.
     Its `suite-trees/` are writable by `harnest-consumer`, its code trees by `harnest-code`.
     Don's working clone stays where it is and stops being the loop's checkout.
   - **`clones/`:** the dw source clones (`dw-agent*`), group `harnest-code`, setgid, with
     `core.sharedRepository=group`.
   - **`plugins/<server>/`:** an export of `plugins/dw` (`git archive`, no `.git`), group
     `harnest-agents` read. It is the consumer `PLUGIN_TREE`, refreshed wherever the plugin
     tree is refreshed today.
   - **`handoff/<user>/`:** per-session prompt and `--mcp-config` files, mode 0640, group set to the
     session user's group.
8. **Off by default, staged.**
   - **Knob:** `AGENT_USERS` = `0` (today), `consumer`, or `all`.
   - **Rollout:** `consumer` first, since the tester has the least to lose and the asymmetry gains most.
   - **Rollback:** `AGENT_USERS=0`.
9. **Every role is mapped.** `harness/agent_user.py` maps every role in `role_prompt` to `code`
   or `consumer`. An unmapped role refuses to start once the knob is on.

## What changes for agents

- **Code roles on the servers.** They reach lem as `harnest-agent`, so `~` on lem is no longer Don's home.
  The implementer and lead cores name the checkout by absolute path.
- **`ssh don@lem` fails.** That is intended.
- **Consumer roles** see a plugin export and no clone.

## Not in R18

- **The develop push.** That is phase 2, decision 3.
- **The guard.** It stays as written; it is demoted only in the docs.
- **`run-loop.sh`.** It is rollback-only (R17), and `AGENT_USERS` requires the Python loop.

## Done when

- A checked-in boundary check, run as each agent user against the live setup, finds every forbidden
  action refused and every needed action working.
- A week at `AGENT_USERS=all` shows no rise in bounce or session-failure rate against the week before.
- `permissions.md` describes the OS boundary.
