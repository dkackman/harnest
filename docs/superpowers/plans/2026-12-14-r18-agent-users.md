# R18 Agent Users Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every `claude -p` session runs as `harnest-agent` (code roles) or `harnest-tester` (consumer roles) instead of `don`, behind `AGENT_USERS`, so the OS refuses deploys, server restarts and a consumer's reads of dw source.

**Architecture:** One seam, `harness/agent_user.py`, maps a role to a user and turns a session argv into a `sudo -n -u <user>` argv with an allowlisted environment. A mirror of that seam in `providers.sh` does the same for bash. Every launch site and every kill site goes through it. Agent-reachable trees move under `AGENT_ROOT` (`/Users/Shared/harnest`). Each server gets its own `harnest-agent` unix account. The steps that need root or a GitHub login are Don's and are marked **(Don)**.

**Tech Stack:** Python 3 stdlib, bash 3.2, macOS `sysadminctl`/`dseditgroup`/sudoers, Linux `useradd` on lem, GitHub fine-grained PATs, `claude setup-token`.

**Spec:** `docs/superpowers/specs/2026-12-14-r18-agent-users.md`

## Global Constraints

- `AGENT_USERS` unset or `0` gives exactly today's argv and environment. Every existing test passes unchanged at `0`.
- With `AGENT_USERS` on, a session that cannot be started as its agent user fails. It never runs as `don`.
- Every new knob (`AGENT_USERS`, `AGENT_ROOT`, `AGENT_USER_CODE`, `AGENT_USER_CONSUMER`) gets a README row (`test-lint.sh`).
- Run `tests/run.sh` before every commit that touches a driver, `providers.sh` or the guard. Run `ruff format --check` and `ruff check` on changed Python.
- Bash 3.2: no `source <(…)`, and no apostrophe in a comment inside `<( )`.
- Never `--dangerously-skip-permissions`. The guard is not loosened in this plan.
- Don't edit a driver script while a loop that runs it is live (`pgrep -fl harness.drivers.loop`).
- The tester never reads source. No step gives a consumer user a dw clone.

## Review Focus

1. **A stop leaves agent processes running.** `loop.stop`, SIGTERM and the watchdog must kill sessions owned by another user. `os.killpg` returns EPERM for them. The expected result: no `claude` owned by an agent user survives a stop (`pgrep -U harnest-tester claude` is empty).
2. **A silent fallback to `don`.** If `sudo -n` fails (no sudoers rule, wrong user name), the session must fail with one log line. It must not run unwrapped.
3. **Don's credentials leaking in.** `GH_TOKEN`, `GITHUB_TOKEN`, `SSH_AUTH_SOCK` and Don's `HOME` must never reach an agent session, whatever Don's shell exports.
4. **A consumer reaching source by another path.** The harnest checkout under `AGENT_ROOT`, the handoff dir and the plugin export must hold no dw clone or `.git` that a consumer can read.
5. **macOS Local Network privacy.** A process started through sudo may be refused LAN access, as the stale dashboard was in #419. The first live check runs `mcp_status` and `ssh_ok` as each agent user.

---

### Task 1: Accounts, credentials and the spike (Don runs the root steps)

**Files:**
- Create: `docs/harness/agent-users.md` (the runbook: every command below, in order)
- Create: `scripts/r18-spike.sh`

**Interfaces:**
- Produces: the users and groups named in the spec; `/etc/sudoers.d/harnest`; `~<user>/.config/harnest/env` for each user; facts F1 to F6 recorded in the spec's new "Spike results" section, which Tasks 3 to 6 read.

- [ ] **Step 1: Write the runbook.** One section per step 2 to 5, each with exact commands, so Don pastes them.

- [ ] **Step 2 (Don): create the Mac users and groups.**
  - Users: `sysadminctl -addUser harnest-agent` and `sysadminctl -addUser harnest-tester`, each with a random password, no admin, and a primary group that is not `staff`.
  - Groups: `dseditgroup` creates `harnest-code`, `harnest-consumer` and `harnest-agents`, with the members the spec lists.
  - Expected: `id harnest-tester` shows `harnest-consumer` and `harnest-agents`, and neither shows `staff`.

- [ ] **Step 3 (Don): install the sudoers rule.**
  - Install `/etc/sudoers.d/harnest` with exactly `don ALL=(harnest-agent,harnest-tester) NOPASSWD:SETENV: ALL`.
  - Check it with `visudo -cf`.
  - Expected: `sudo -n -u harnest-tester true` exits 0 without a prompt.

- [ ] **Step 4 (Don): create the credentials.**
  - Two fine-grained PATs, scoped exactly as the spec's decision 4 says.
  - Two `claude setup-token` tokens.
  - Each user's `~/.config/harnest/env`, mode 0600, owned by that user, holding `GH_TOKEN=` and `CLAUDE_CODE_OAUTH_TOKEN=`.
  - Expected: `sudo -u harnest-tester -H sh -c '. ~/.config/harnest/env; gh api user -q .login'` prints `dkackman`.

- [ ] **Step 5 (Don): install claude for each user.**
  - Run `sudo -u <user> -H` with the native installer.
  - Expected: `sudo -u harnest-tester -H ~harnest-tester/.local/bin/claude --version` prints a version.

- [ ] **Step 6: write `scripts/r18-spike.sh` and have Don run it.** It prints one `F<n>: <fact>` line each:
  - **F1:** whether a `sleep` started by `sudo -n -u harnest-tester` under `start_new_session` shares the sudo process's pgid.
  - **F2:** whether `os.killpg` on that pgid kills the `sleep` (expected: no, EPERM).
  - **F3:** whether `sudo -n -u harnest-tester /bin/kill -TERM -- -<pgid>` does (expected: yes), and whether a TERM to the sudo pid is relayed.
  - **F4:** which variables survive `--preserve-env=A,B` (set `A`, `B` and `GH_TOKEN`; expected: `GH_TOKEN` absent).
  - **F5:** the result of `claude -p "reply ok" --output-format json` run as the user with only its env file, `mcp_status` against lem's MCP URL, and `nc -z lem 22` (expected: ok, connected, open).
  - **F6:** whether git refuses a group-shared clone owned by `don` when used as `harnest-agent` ("dubious ownership"), and whether `safe.directory` in the agent's global gitconfig clears it.

  Write each fact into the spec's "Spike results" section, then commit.

- [ ] **Step 7: Gate.** Stop and take it to Don before Task 3 if any of these holds. Each one changes the seam.
  - Any F0 line is `FAIL`.
  - F1 is `FAIL`: the agent's process is in a group of its own, so `kill_group` must target the child's pgid, not the sudo pid.
  - F3 is `FAIL`.
  - Any F4 line is `FAIL`. If the stock sudoers `env_keep` passes `SSH_AUTH_SOCK` or `HOME` through, the seam must also hand `Popen` an environment already reduced to `kept(env)` (Task 4), not rely on `--preserve-env` alone.
  - Any F5 or F6 line is `FAIL`.

  F2 is `INFO` only. A KILL to the sudo group leaving the agent's process alive is the expected result, and the reason stops go through `kill_group`.

```bash
git add docs/harness/agent-users.md scripts/r18-spike.sh docs/superpowers/specs/2026-12-14-r18-agent-users.md
git commit -m "R18: agent-user runbook and spike results"
```

### Task 2: The seam, `harness/agent_user.py`

**Files:**
- Create: `harness/agent_user.py`
- Test: `tests/py/test_agent_user.py`
- Modify: `README.md` (rows for `AGENT_USERS`, `AGENT_ROOT`, `AGENT_USER_CODE`, `AGENT_USER_CONSUMER`)

**Interfaces:**
- Produces:
  - `CLASSES: dict[str, str]`: the role prefix (the part before `:` or `#`) mapped to `"code"` or `"consumer"`:
    - **code:** `implementer`, `lead`, `curator`, `reviewer`, `delegate`, `release`, `retro`;
    - **consumer:** `tester`, `regression`, `digest`, `bench-tester`, `judge`.
  - `class UnmappedRole(Exception)`.
  - `mode(environ=None) -> str`: `"0"`, `"consumer"` or `"all"`. Unset or empty means `"0"`; any other value raises `ValueError`.
  - `user_for(role: str, environ=None) -> str | None`: `None` when the mode is off, or `"consumer"` for a code role. Otherwise the user (`AGENT_USER_CODE`, default `harnest-agent`; `AGENT_USER_CONSUMER`, default `harnest-tester`). Raises `UnmappedRole` for an unknown prefix when the mode is not `"0"`.
  - `kept(env: dict) -> list[str]`: sorted names to preserve.
    - Kept: keys with prefix `HARNEST_`, `DW_`, `CLAUDE_CODE_`, `MCP_`, `ANTHROPIC_`, `GW_`, `OLLAMA_`, and the names `SUITE_EDITS TICKET_REPO HARNESS_REPO SOURCE_DIR PLUGIN_TREE DEPLOYED_HEAD LOGS DAY_BUDGET_USD TERM LANG`.
    - Never kept: `GH_TOKEN GITHUB_TOKEN SSH_AUTH_SOCK HOME USER LOGNAME PATH`.
  - `wrap(argv: list[str], role: str, env: dict, environ=None) -> list[str]`:
    - unchanged when `user_for` is `None`;
    - else `["sudo", "-n", "-u", user, "-H", "--preserve-env=" + ",".join(kept(env)), f"{AGENT_ROOT}/bin/agent-exec", *argv]`;
    - `AGENT_ROOT` defaults to `/Users/Shared/harnest`.
  - `kill_group(pgid: int, sig: int, user: str | None, run=subprocess.run) -> None`:
    - `os.killpg` when `user` is `None`;
    - else `run(["sudo", "-n", "-u", user, "/bin/kill", f"-{sig}", "--", f"-{pgid}"], timeout=10)`;
    - ignores a missing group.

- [ ] **Step 1: Write the failing tests.**
  - `test_off_is_identity`: with `AGENT_USERS` unset, `wrap(["claude","-p","x"], "tester:verify", {...})` returns the input list.
  - `test_consumer_mode_wraps_only_consumers`: at `consumer`, `wrap` for `tester:verify` starts with `["sudo","-n","-u","harnest-tester","-H"]` and ends with `["/Users/Shared/harnest/bin/agent-exec","claude","-p","x"]`. For `implementer:fix` it returns the input.
  - `test_all_wraps_code_roles`: at `all`, `implementer:fix` gets `-u harnest-agent`.
  - `test_unmapped_role_refuses`: at `all`, `user_for("mystery:x")` raises `UnmappedRole`. At `0` it returns `None`.
  - `test_bad_mode_refuses`: `AGENT_USERS=yes` raises `ValueError`.
  - `test_never_keeps_dons_credentials`: `kept({"GH_TOKEN":1,"GITHUB_TOKEN":1,"SSH_AUTH_SOCK":1,"HOME":1,"PATH":1,"HARNEST_ROOT":1,"DW_URL":1,"ANTHROPIC_MODEL":1,"SUITE_EDITS":1})` equals `["ANTHROPIC_MODEL","DW_URL","HARNEST_ROOT","SUITE_EDITS"]`.
  - `test_every_role_prompt_role_is_mapped`:
    - every role printed by the `case` arms of `role_prompt` in `providers.sh`, prefix taken before `:`, is in `CLASSES`;
    - so are `retro`, `digest`, `bench-tester` and `judge`.
  - `test_kill_group_as_user_uses_sudo`: a fake `run` records `["sudo","-n","-u","harnest-tester","/bin/kill","-15","--","-4242"]`.

- [ ] **Step 2: Run the tests.** Run `python3 -m unittest tests.py.test_agent_user`. Expected: FAIL, `No module named 'harness.agent_user'`.
- [ ] **Step 3: Implement** the interfaces above, and add the README rows.
- [ ] **Step 4: Run the tests again.** Run `python3 -m unittest tests.py.test_agent_user && bash tests/test-lint.sh`. Expected: PASS.
- [ ] **Step 5: Commit** with the message `R18: agent_user seam (off by default)`.

### Task 3: `agent-exec` and the handoff files

**Files:**
- Create: `scripts/agent-exec` (bash 3.2; installed to `$AGENT_ROOT/bin/agent-exec` by Task 6)
- Modify: `harness/session.py` (`mcp_config` and the prompt-file writers write into `handoff_dir(user)` when the user is not `None`)
- Test: `tests/test-agent-exec.sh`, `tests/py/test_agent_user.py`

**Interfaces:**
- Consumes: `user_for` and `wrap` from Task 2.
- Produces:
  - `agent-exec <cmd...>`:
    - exits 78 with `agent-exec: no ~/.config/harnest/env` when the file is missing, or is readable by group or other;
    - otherwise sources it, sets `PATH=$HOME/.local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin`, and `exec`s the command.
  - `agent-exec` also routes GitHub credentials. The env file holds `GH_TOKEN_DW` and `GH_TOKEN_HARNEST` (one fine-grained token per repo; see the spec's spike results).
    - `agent-exec` puts `$AGENT_ROOT/bin/gh-route` first on `PATH`, as `gh`.
    - `gh-route` sets `GH_TOKEN` from the repo the command names (`-R`/`--repo <owner>/<repo>`, or a `repos/<owner>/<repo>` path in `gh api`), else from the cwd's `origin` remote. It then execs the real `gh`.
    - git pushes go through `gh auth git-credential`, so they route the same way.
    - A repo that is neither dw nor harnest gets no token.
  - `agent_user.handoff_dir(user: str) -> Path` is `AGENT_ROOT/handoff/<user>`.
  - `agent_user.hand_over(path: Path, user: str | None) -> Path`: when the user is not `None`, it moves the file into `handoff_dir(user)` and sets mode 0640 with the user's group (`harnest-code` or `harnest-consumer`). It returns the new path.

- [ ] **Step 1: Write the failing tests.**
  - `test-agent-exec.sh`, with a temp `HOME`, checks three cases:
    - with no env file, it exits 78;
    - with a 0644 env file, it exits 78;
    - with a 0600 file holding `FOO=bar`, `agent-exec sh -c 'echo $FOO'` prints `bar`.
  - `test_hand_over_sets_group_and_mode` (Python) uses a temp `AGENT_ROOT` and an injected chgrp function. It records `harnest-consumer` and mode `0o640` for `harnest-tester`.
  - `test-agent-exec.sh`, `gh-route`: with a stub `gh` that prints `$GH_TOKEN`, check that:
    - `gh issue list -R dkackman/harnest` gets `GH_TOKEN_HARNEST`;
    - `gh api repos/dkackman/diffusers-workflow/issues` gets `GH_TOKEN_DW`;
    - `gh issue list` run in a clone whose origin is dw gets `GH_TOKEN_DW`;
    - `gh api repos/someone/else` gets an empty token.
- [ ] **Step 2: Run the tests.** Run `bash tests/test-agent-exec.sh; python3 -m unittest tests.py.test_agent_user`. Expected: FAIL.
- [ ] **Step 3: Implement** both, add `tests/test-agent-exec.sh` to `tests/run.sh`, and list it in `docs/harness/tests.md`.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit** with the message `R18: agent-exec and per-user handoff files`.

### Task 4: Wire the Python launch and kill sites

**Files:**
- Modify:
  - `harness/session.py`:
    - `_attempt`: argv through `wrap`, and the pgid's user kept with the proc;
    - `_kill_group` and `kill_all`: `kill_group`;
    - `mcp_status`: `wrap` on start and `kill_group` in `finally`;
    - `run_claude_session`: takes `role`, which defaults to the label's prefix.
  - `harness/tester_bench_session.py` (its Popen and its kill loop at the `for sig in (SIGTERM, SIGKILL)` site; role `bench-tester`).
  - `harness/tester_bench_score.py` (the judge's `claude` call; role `judge`).
  - `harness/drivers/fleet.py` (`preflight` passes the lane's role, `regression`).
- Test: `tests/py/test_agent_user.py`, `tests/py/test_preflight.py`, `tests/test-fleet.sh`

**Interfaces:**
- Consumes: `wrap`, `kill_group`, `user_for` and `hand_over` from Tasks 2 and 3.

- [ ] **Step 1: Write the failing tests.**
  - `test_attempt_wraps_and_kills_as_user`:
    - a fake `sudo` on `PATH` logs its argv, then drops everything up to `agent-exec` and execs the rest;
    - at `AGENT_USERS=all`, a `run_claude_session` with a stub claude logs `-u harnest-tester` for label `tester:verify`;
    - a watchdog kill logs `/bin/kill -15 -- -<pgid>` through the fake sudo.
  - `test_wrap_failure_fails_closed`: a fake `sudo` that exits 1 leaves the session failed (`outcome.ok` false), and the stub claude was never run unwrapped.
  - `test-fleet.sh`: with `AGENT_USERS=consumer` and the fake sudo, the preflight and every lane session go through sudo, and `GH_TOKEN` set in the test's env is absent from what the stub claude sees.
- [ ] **Step 2: Run the tests.** Run `python3 -m unittest tests.py.test_agent_user tests.py.test_preflight && bash tests/test-fleet.sh`. Expected: the new tests fail.
- [ ] **Step 3: Implement.** Keep the `(start, end)` attempt contract and the retry behaviour unchanged. A wrapped `Popen` gets `env` reduced to `kept(env)` plus `PATH`, so nothing outside the allowlist reaches sudo, whatever the system's `env_keep` passes. The spike showed macOS's stock `env_keep` passes `SSH_AUTH_SOCK` otherwise. A wrapped session whose `cwd` is under `/Users/don` starts from `AGENT_ROOT` instead, and a test pins that.
- [ ] **Step 4: Run the whole suite.** Run `tests/run.sh`. Expected: all pass, including the old tests at `AGENT_USERS` unset.
- [ ] **Step 5: Commit** with the message `R18: python sessions start and stop through the agent seam`.

### Task 5: Wire the bash launch and kill sites

**Files:**
- Modify:
  - `providers.sh`:
    - a new `agent_wrap <role>`, which fills the array `AGENT_ARGV` by calling `python3 -m harness.agent_user wrap <role>`, so the map lives in one place;
    - `run_claude_session` prepends `AGENT_ARGV`;
    - `kill_session_tree` and `driver_exit` kill through `python3 -m harness.agent_user kill <pgid> <sig> <role>`.
  - `harness/agent_user.py` (a `__main__` with `wrap` and `kill`).
  - `run-bench.sh` (the implementer bench as role `implementer:fix`, the judge as `judge`).
  - `run-digest.sh` (role `digest`).
- Test: `tests/test-drivers.sh`, `tests/py/test_parity.py`

**Interfaces:**
- Consumes: Task 2's map, through its CLI.
- Produces: `python3 -m harness.agent_user wrap <role>` prints one argv word per line, nothing when off. `... kill <pgid> <sig> <role>` exits 0.

- [ ] **Step 1: Write the failing tests.**
  - In `test_parity.py`, `test_bash_and_python_wrap_agree`: for `tester:verify` at `consumer` and `implementer:fix` at `all`, the bash prefix equals Python's `wrap` prefix.
  - In `test-drivers.sh`, a `lib/run-item.sh` tester pass at `AGENT_USERS=consumer` with the fake sudo logs `-u harnest-tester`. A TERM to the driver logs a `/bin/kill` through sudo.
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Implement.** Use bash 3.2 array idioms; no `mapfile`.
- [ ] **Step 4: Run the whole suite.** Run `tests/run.sh`. Expected: all pass.
- [ ] **Step 5: Commit** with the message `R18: bash sessions start and stop through the agent seam`.

### Task 6: `AGENT_ROOT` layout and the consumer plugin export

**Files:**
- Create:
  - `harness/plugin_export.py`: `export(clone: Path, subdir: str, dest: Path, ref: str = "origin/develop") -> str`. It runs `git archive <ref> <subdir>` into a temp dir, swaps it into `dest` in one rename, and returns the commit. There is no `.git` in `dest`.
  - `scripts/agent-root-setup.sh`: idempotent. It creates the directories and modes the spec's decision 7 lists, installs `agent-exec` to `bin/`, and clones the loop's harnest checkout and the dw clones into `AGENT_ROOT` if they are missing. Run it once **(Don)**, with sudo for the chgrp.
- Modify:
  - `targets/dw/profile.toml` and `harness/profile.py`: `[clones]` paths resolve under `AGENT_ROOT/clones` when `AGENT_USERS` is not `0`.
  - The plugin-tree refresh sites (`refresh_plugin_tree` in `providers.sh`; `fleet.py` and `loop.py`, where `plugin_tree` is set): a consumer session's `PLUGIN_TREE` is `AGENT_ROOT/plugins/<server>`, refreshed by `export` from the same ref as today.
- Test: `tests/py/test_plugin_export.py`, `tests/py/test_profile.py`

- [ ] **Step 1: Write the failing tests.**
  - `test_export_has_no_git_and_only_the_subdir`: a temp repo with `plugins/dw/x` and `dw/secret.py`, exported, holds `x` and no `secret.py` and no `.git`.
  - `test_export_is_atomic`: a reader during a re-export sees the old tree or the new one, never a mix (check by rename).
  - `test_consumer_plugin_tree_under_agent_root`: at `AGENT_USERS=consumer`, the fleet's consumer session gets `PLUGIN_TREE=<AGENT_ROOT>/plugins/lem`.
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Implement** the export, the profile change and the setup script.
- [ ] **Step 4: Run the whole suite.** Run `tests/run.sh`. Expected: all pass.
- [ ] **Step 5 (Don): run the setup and move the loop.**
  - With the loop stopped, run `scripts/agent-root-setup.sh`.
  - Point `scripts/loop.zsh`, the launchd plists and the dashboard at `AGENT_ROOT/harnest` (the runbook lists each).
  - Expected: `scripts/loop.zsh start` runs from the new checkout at `AGENT_USERS=0`.
- [ ] **Step 6: Commit** with the message `R18: agent root layout and the consumer plugin export`.

### Task 7: Server accounts on lem and mini-ai (Don runs the root steps)

**Files:**
- Create: `scripts/server-agent-setup.sh <host>`. It prints the commands for the host's OS (Linux on lem, macOS on mini-ai) and applies nothing:
  - create `harnest-agent` with no sudo;
  - make Don's home `o+x` and the checkout, venv and HF cache group-readable through a `dw-read` group;
  - add `harnest-agent` to `dw-read` and, on lem, to `systemd-journal`;
  - install the code user's public key in `~harnest-agent/.ssh/authorized_keys` only.
- Modify:
  - `agents/implementer/core.md` and `agents/lead/core.md`: one line in the section that names lem. The dw checkout is `/home/don/diffusers-workflow` on lem and `/Users/don/diffusers-workflow` on mini-ai (each server's `dir` in `targets/dw/profile.toml`, with `~` as Don's home). You reach a server as `harnest-agent`; write under your own home there.
  - The code user's `~/.ssh/config`: `Host lem mini-ai`, `User harnest-agent`.

- [ ] **Step 1 (Don):** run the printed commands on each host.
  - Expected: `sudo -u harnest-agent -H ssh lem 'id; test -w /home/don/diffusers-workflow || echo ro'` prints the id and `ro`.
- [ ] **Step 2: Commit** the script and the prompt lines with the message `R18: server agent accounts and prompt paths`.

### Task 8: The boundary check

**Files:**
- Create: `scripts/r18-boundary-check.sh <user>`. Don runs it through sudo. It prints `PASS`/`FAIL` per probe and exits nonzero on any `FAIL`.
- Test: `tests/test-lint.sh` (one assertion: no probe line in the script runs `deploy.sh`, `testbed.sh`, `systemctl` or `kill` without `-0`)

Every probe is non-destructive: a write is tested with `test -w`, a signal with `kill -0`, and a deploy with `test -x` plus a write test on the checkout. Nothing is ever run.

- **Must be refused (both users):**
  - read `~don/.ssh`, `~don/.claude`, `~don/Library/Keychains`, and `/Users/don/testing/harnest`;
  - `ssh don@lem true`;
  - `kill -0` on `dw.serve`'s pid on minid, the local server;
  - write to `AGENT_ROOT/harnest` outside its writable trees.
- **Must be refused (`harnest-tester`):**
  - read `AGENT_ROOT/clones`;
  - find any `.git` under `AGENT_ROOT/plugins`;
  - `ssh lem true`.
- **Must be refused (`harnest-agent`, over ssh lem):**
  - `test -w` the checkout;
  - `kill -0` on `dw-serve`'s pid;
  - `systemctl --user -M don@ status dw-serve`.
- **Must work:**
  - `claude -p "reply ok"`, printing the user's `claude --version` beside Don's: the agents update on their own and can drift;
  - `mcp_status` for each server the user's role reaches;
  - `gh issue list -R dkackman/harnest -L 1`.
- **Must work (`harnest-agent`):**
  - push a branch `r18-probe` to the dw remote, then delete it;
  - `ssh lem nvidia-smi -L`;
  - read `/home/don/diffusers-workflow/dw`.

- [ ] **Step 1: Write the lint assertion.** Run `bash tests/test-lint.sh`. Expected: FAIL (the script is missing).
- [ ] **Step 2: Write the script.** Run the lint again. Expected: PASS.
- [ ] **Step 3 (Don): run it.** Run `sudo -u harnest-tester -H $AGENT_ROOT/harnest/scripts/r18-boundary-check.sh` and the same for `harnest-agent`. Expected: every line `PASS`. Paste the output into the spec's "Boundary check" section.
- [ ] **Step 4: Commit** with the message `R18: boundary check`.

### Task 9: Rollout and docs

**Files:**
- Modify:
  - `docs/harness/permissions.md`: the OS boundary first; the guard as the mistake fence.
  - `docs/harness/running.md`: `AGENT_USERS`, the runbook, rollback.
  - `docs/harness/components.md`
  - `HARNESS-ROADMAP.md`: R18 row and section, plus phase 2 (the develop push) as an open item.

- [ ] **Step 1:** start the loop at `AGENT_USERS=consumer`. After the first tester and regression sessions, check:
  - `pgrep -U harnest-tester -fl claude` during a session;
  - the session's `.jsonl` shows MCP connected;
  - `loop.stop` leaves `pgrep -U harnest-tester claude` empty.
- [ ] **Step 2:** after 3 days, compare bounce rate and session-failure rate with the 3 days before (`logs/spend.tsv` and the dw board). If they are no worse, switch to `AGENT_USERS=all` and repeat the step-1 checks for `harnest-agent`.
- [ ] **Step 3:** update the docs and the roadmap, then run `tests/run.sh`. Commit with the message `R18: rollout docs; guard demoted to a mistake fence`.
