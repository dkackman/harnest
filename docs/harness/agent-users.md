# Agent users (R18): setup runbook

Everything Don runs by hand for R18, in order, in his own Terminal (not a Claude session): the
Mac's users and groups (steps 1 to 8), `AGENT_ROOT` and the loop's move there (9), an account on
each dw server (10, also the procedure for a new server), the boundary check (11), the rollout (12) and, for the code roles, stage 2 (14). The
background is in `docs/superpowers/specs/2026-12-14-r18-agent-users.md`.

Paste only the command lines. Interactive zsh does not treat `#` as a comment, so nothing in a
command block carries one. From step 3 on, run everything from `/tmp` (`cd /tmp` first). A
`sudo -u <agent>` started inside your home warns "getcwd: Permission denied", because the
agents can no longer read it.

Status (2026-12-28): the setup is done on minid, lem and mini-ai. The loop runs from
`/Users/Shared/harnest/harnest` at `AGENT_USERS=all` (step 14), and regression runs as
`harnest-tester` (section 15). The old dw clones (section 16) are still in place. Every step can be
undone; see "Undo" at the end.

## What you end up with

| | `harnest-agent` | `harnest-tester` |
|---|---|---|
| Runs | code roles (implementer, lead, curator, reviewer, delegate, release, retro) | consumer roles (tester, regression, digest, the benches' judges) |
| Primary group | `harnest-code` | `harnest-consumer` |
| Also in | `harnest-agents` | `harnest-agents` |
| GitHub | two fine-grained PATs: dw (contents, issues, PRs read/write) and harnest (issues read/write, contents read) | two fine-grained PATs: dw and harnest (issues read/write, contents read) |
| Claude | its own `claude setup-token` token | its own `claude setup-token` token |
| ssh | its own key, to its own account on lem and mini-ai (step 10) | one key, to lem, that runs only the dw setup runner (step 13) |

`don` joins all three groups, so the driver can hand files to either user.

## 1. Groups

```sh
for g in harnest-code harnest-consumer harnest-agents; do
  sudo dseditgroup -o create -r "$g" "$g"
done
dscl . read /Groups/harnest-code PrimaryGroupID
dscl . read /Groups/harnest-consumer PrimaryGroupID
```

## 2. Users

Hidden, not admin, each with its own primary group (not `staff`), and a random password nobody
keeps. Nobody logs in as these users; `sudo -u` is the only way in.

```sh
CODE_GID=$(dscl . read /Groups/harnest-code PrimaryGroupID | awk '{print $2}')
CONS_GID=$(dscl . read /Groups/harnest-consumer PrimaryGroupID | awk '{print $2}')
sudo sysadminctl -addUser harnest-agent  -fullName "harnest agent"  -GID "$CODE_GID" -shell /bin/zsh -password "$(openssl rand -base64 24)"
sudo sysadminctl -addUser harnest-tester -fullName "harnest tester" -GID "$CONS_GID" -shell /bin/zsh -password "$(openssl rand -base64 24)"
sudo dscl . create /Users/harnest-agent  IsHidden 1
sudo dscl . create /Users/harnest-tester IsHidden 1
```

`sysadminctl` may warn about a secure token; that is fine for an account nobody logs in to.

Check what it made before going on. Each `id` must show the user's own group first and no `staff`
in the primary slot. Each home must exist and be owned by the user:

```sh
id harnest-agent; id harnest-tester
ls -ld /Users/harnest-agent /Users/harnest-tester
```

If a user's primary group is `staff` (`gid=20`), set it with
`sudo dscl . create /Users/<user> PrimaryGroupID <gid>`. If a home is missing, run
`sudo createhomedir -c -u <user>`.

## 3. Memberships, and keeping agents out of your home

```sh
sudo dseditgroup -o edit -a harnest-agent  -t user harnest-agents
sudo dseditgroup -o edit -a harnest-tester -t user harnest-agents
for g in harnest-code harnest-consumer harnest-agents; do
  sudo dseditgroup -o edit -a don -t user "$g"
done
```

`/Users/don` is `750 don:staff`. On macOS every local user can count as a member of `staff`,
which would let both agents read your home. Deny it to them explicitly. A deny ACL wins over
the mode bits. Deny it per user, never with `group:harnest-agents`: you are in that group, and a
group deny would lock you out of your own home.

```sh
for u in harnest-agent harnest-tester; do
  sudo chmod +a "user:$u deny list,search,readattr,readextattr,readsecurity" /Users/don
done
ls -led /Users/don
ls ~ >/dev/null && echo "you still reach your home"
```

Log out and back in, or start a new Terminal, so `id` shows the new groups. The spike (F0) checks
that the deny works.

## 4. sudo: run as the agents, no password

Check the rule before it goes in: a bad file in `sudoers.d` can stop `sudo` working at all.

```sh
t=$(mktemp); echo 'don ALL=(harnest-agent,harnest-tester) NOPASSWD:SETENV: ALL' > "$t"
sudo visudo -cf "$t" && sudo install -m 0440 -o root -g wheel "$t" /etc/sudoers.d/harnest
rm -f "$t"
sudo -k; sudo -n -u harnest-tester true && echo ok
```

This lets `don` run anything as the two agents, never the reverse, and gives neither agent sudo.

## 5. Credentials

### GitHub: four fine-grained tokens

A fine-grained token applies one permission set to every repository it names, so each user gets one
token per repository. On github.com: Settings → Developer settings → Fine-grained tokens →
Generate new token. Choose one year's expiry, owner `dkackman`, and "Only select repositories"
with the one repository. Set only "Repository permissions":

| Token | Repository | Permissions |
|---|---|---|
| `harnest-agent-dw` | diffusers-workflow | Contents, Issues, Pull requests: read and write |
| `harnest-agent-harnest` | harnest | Issues: read and write; Contents: read-only |
| `harnest-tester-dw` | diffusers-workflow | Issues, Repository security advisories: read and write; Contents: read-only |
| `harnest-tester-harnest` | harnest | Issues: read and write; Contents: read-only |

Metadata read-only is added automatically.

Only the tester's token may file private security reports (`scripts/file-advisory.sh`). GitHub has no
file-only permission: this one also reads and edits unpublished drafts. A tester session can use it
only through that script; the code roles run far more commands, so `harnest-agent-dw` goes without.

### Claude: two long-lived tokens

Run this twice, as yourself. It prints a token each time. Label them `harnest-agent-claude` and
`harnest-tester-claude`.

```sh
claude setup-token
```

### Store each user's tokens

Make the file empty and private to the user, then fill it in with an editor running as that user, so
no token enters your shell history:

```sh
cd /tmp
sudo -u harnest-agent -H sh -c 'umask 077; mkdir -p ~/.config/harnest; touch ~/.config/harnest/env; chmod 600 ~/.config/harnest/env'
sudo -u harnest-agent -H nano /Users/harnest-agent/.config/harnest/env
```

Paste these four lines with the user's tokens after `=`. Quotes are optional, since tokens hold
only letters, digits, `_` and `-`. Type the last line exactly as shown. Then press Ctrl-O, Enter,
Ctrl-X:

```
export CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-...
export GH_TOKEN_DW=github_pat_...
export GH_TOKEN_HARNEST=github_pat_...
export GH_TOKEN="$GH_TOKEN_DW"
```

Repeat for `harnest-tester` with its three tokens. `GH_TOKEN` is only a default. The `gh` that
`agent-exec` puts first on PATH (`scripts/gh-route`) picks `GH_TOKEN_DW` or `GH_TOKEN_HARNEST` by the
repository a command names, and gives any other repository no token.

Check both files. This prints logins and modes, never a token. Expect `dkackman` four times and
`-rw-------` twice:

```sh
for u in harnest-agent harnest-tester; do
  echo "== $u"
  sudo -u $u -H sh -c '. ~/.config/harnest/env
    for v in GH_TOKEN_DW GH_TOKEN_HARNEST; do
      printf "%s: " $v; eval "GH_TOKEN=\$$v" /opt/homebrew/bin/gh api user -q .login
    done
    ls -l ~/.config/harnest/env | cut -c1-10'
done
```

Then delete any other copies of the tokens. New ones can always be made.

All four GitHub tokens act as your own login, `dkackman`: what an agent posts or pushes with one shows
as yours, and only the token's permissions limit it.

To change a token's permissions later, edit it on github.com. That keeps the same token value, so the
env file needs no change. Regenerating a token replaces its value: store the new one in that user's
env file, as above.

## 6. Claude Code for each user

```sh
for u in harnest-agent harnest-tester; do
  sudo -u "$u" -H sh -c 'cd ~ && curl -fsSL https://claude.ai/install.sh | bash'
  sudo -u "$u" -H sh -c '~/.local/bin/claude --version'
done
```

## 7. Git identity for the code user

Commits keep your name and email, copied from your own config without being typed here:

```sh
n=$(git config --global user.name); e=$(git config --global user.email)
sudo -u harnest-agent -H git config --global user.name "$n"
sudo -u harnest-agent -H git config --global user.email "$e"
sudo -u harnest-agent -H sh -c '. ~/.config/harnest/env; /opt/homebrew/bin/gh auth setup-git'
```

## 8. The spike

```sh
cd /tmp && ~/src/dkackman/harnest/scripts/r18-spike.sh
```

It needs lem's MCP token (`DW_TOKEN_LEM` in your shell or in the harness `.env`). It prints `F0`
to `F6` with `PASS`/`FAIL`/`INFO` and changes nothing outside a temporary directory it removes.
Paste its whole output into the chat. Plan Task 1 step 7 says which results stop the plan.

F5 passing from your Terminal does not prove a session started by the loop reaches the LAN.
That difference was the whole of #419's first failure. The first live sessions in plan Task 9
check it again from the loop's own process tree.

## 9. AGENT_ROOT, and moving the loop there

The agents can't search `/Users/don`, so everything they read lives under `AGENT_ROOT`
(`/Users/Shared/harnest`). `scripts/agent-root-setup.sh` lays it out and says what each
directory is for. It runs as you, not with `sudo`, and it is safe to run again.

1. Before you start:
   - The script comes from the checkout you run it from, so that checkout must be on an up-to-date
     `main`.
   - The new checkout is a fresh clone of `origin/main`. Commit **and push** what the loop should
     run; `git log origin/main..main` must be empty.
   - Stop the loop (`scripts/loop.zsh stop`) and the dashboard (`pkill -f dashboard/serve.py`):
     `loop.zsh` leaves a running dashboard alone, and the old one would keep serving the old
     checkout.
2. Lay out `AGENT_ROOT`, from that checkout:

   ```sh
   cd /tmp && ~/src/dkackman/harnest/scripts/agent-root-setup.sh
   ```

   It clones the dw clones and harnest from their GitHub origins, and copies `.env` (0600) and
   `qa-bible.md` (the tester's memory, `harnest-consumer` 0660, the one file in the checkout an
   agent writes). It sets the agents' git: the credential helper is `AGENT_ROOT/bin/route/gh`
   (the repo's own token, by path), and `AGENT_ROOT/*` is a `safe.directory`.
   For the code agent working its own clones (stage 2, `AGENT_USERS=all`), add `--code-agent`:
   it makes your bare mirrors in `AGENT_ROOT/mirror` (0700; the loop reads them), makes
   `AGENT_ROOT/clones` `2770 harnest-code`, moves any clone there `harnest-agent` does not own to
   `AGENT_ROOT/clones.don-<date>/`, and, as `harnest-agent`, clones each dw repo and makes its venv
   (the base python of your clone's venv, or `python3.14`, else `python3`, from `PATH` when you have
   no clone; it must be outside your home) and `npm ci`. Every
   step is skipped when done; it prints the boundary-check command. After stage 2, always pass
   `--code-agent` on a rerun: a plain run would chgrp and chmod the agent's clones as you, so it
   refuses before changing anything. The pip stamp `venv/.harnest-editable` is not refreshed when
   `pyproject.toml` changes; the loop's `ensure_arch_tools` reinstalls as the agent when the
   ratchet needs it.
3. Move the logs (same disk, so `mv` is a rename), install the UI runner, then the schedules and
   the loop:

   ```sh
   rmdir /Users/Shared/harnest/harnest/logs
   mv ~/src/dkackman/harnest/logs /Users/Shared/harnest/harnest/logs
   cd /tmp && ~/src/dkackman/harnest/scripts/agent-root-setup.sh
   cd /Users/Shared/harnest/harnest/tools/ui-check && npm install --no-audit --no-fund
   cd /Users/Shared/harnest/harnest && scripts/install-schedules.sh --load
   AGENT_USERS=0 scripts/loop.zsh start
   ```

   At `0` the loop needs a dw clone of yours per server, or it stops with "SOURCE_DIR not found": make
   them before the last command (the last block of section 16).

   This first setup run is the one without `--code-agent`: stage 2 is not on yet. Once step 14
   is done, every setup run passes `--code-agent`.

   The second setup run gives the moved `logs/` its group. Without `node_modules` every UI case
   is skipped.

   The tester runs that runner as `harnest-tester`, under `agent-exec`'s fixed PATH, so it
   needs a `node` outside your home (an nvm node under `~` is unreachable) and its own
   Chromium in its own Playwright cache (#448):

   ```sh
   brew install node
   sudo -u harnest-tester -H /Users/Shared/harnest/bin/agent-exec /bin/sh -c \
     'cd /Users/Shared/harnest/harnest/tools/ui-check && node node_modules/playwright-core/cli.js install chromium-headless-shell'
   ```

   The node lands in `/opt/homebrew/bin`, which is already on agent-exec's PATH. Repeat the Chromium install whenever `playwright-core` is upgraded: the runner wants the
   build that version names. `install-schedules.sh --load` rewrites the launchd jobs to the new checkout and reloads them (without `--load`, launchd keeps running the old ones from `~/src/dkackman/harnest`), and
   `loop.zsh` starts the dashboard from there.
4. Check: `lsof -a -d cwd -p "$(pgrep -f harness.drivers.loop | head -1)"` shows
   `/Users/Shared/harnest/harnest`, and `scripts/loop.zsh log` shows the plugin tree refreshed.
   `AGENT_USERS` is still `0`: nothing runs as an agent yet. That is step 12. At `0` and `consumer`
   the loop works in dw clones of your own, one per server (the last block of section 16 makes them).

Your `~/src/dkackman/harnest` stays your working clone. Pull there and push as before; the loop's
checkout pulls `main` like any other clone.

## 10. Adding a server: harnest-agent on a dw host

Code sessions reach a dw server as `harnest-agent`, never as you. There it can read dw's checkout,
its venv, its log and the HF cache, and it cannot write the checkout, restart `dw-serve` or signal
your processes, so `deploy.sh` fails as that user under any name. Consumer roles get no ssh, bar the tester's dw setup runner key (step 13). lem
and mini-ai have it (2026-12-14). For a new host, in order:

1. **The profile.** The server's table in `targets/dw/profile.toml` needs `host`, `dir` and
   `backend` (`cuda` means Linux and `mps` macOS: the script picks its commands by it), plus:
   - `home`: your home on the host (`/home/don`, `/Users/don`). Prompts name server paths in full
     with it, since an agent's `~` there is its own home.
   - `hf_cache`: the host's Hugging Face cache, which the agent may read. Leave it out if none.

   A loop server also needs its row in `providers.sh`'s `target_row`, with the home as the fourth
   field (`tests/py/test_parity.py` checks the two agree).
2. **Look before granting**, as you, read-only:

   ```sh
   ssh <host> 'uname -s; ls -ld ~ ~/diffusers-workflow ~/diffusers-workflow/venv <hf_cache>'
   ssh-keygen -F <host>
   ```

   What is already world-readable needs nothing (lem's checkout, venv and cache were); a `700`
   directory needs the grant (mini-ai's `HF_HOME`). `ssh-keygen -F` must find the host under the
   profile's name: the agent copies its host key from your `known_hosts`. Check how dw logs: on
   Linux, Don's `dw-serve` user unit writes to the journal; on macOS, `~/dw-serve.log`.
3. **Print the commands**, on minid:

   ```sh
   cd /tmp && ~/src/dkackman/harnest/scripts/server-agent-setup.sh <host>
   ```

   It applies nothing. Its header says what it grants on each OS and why.
4. **Block 1, on minid.** The agent's key and ssh config, once, and the host's key in its
   `known_hosts`. The first time, the script stops after block 1 because the agent has no key
   yet: run it again. For each later host, paste block 1 again: its last line is per host.
5. **Block 2, on the host**, as you (`ssh <host>`), with `sudo`. It ends by listing what in your
   home anyone can now open by name. Read it, and close what an agent shouldn't read: on mini-ai
   `~/.claude` was `755` (`chmod 700 ~/.claude`). Look for tokens in what is open:

   ```sh
   grep -nIE 'TOKEN|SECRET|PASSWORD|API_KEY|Bearer' ~/.bashrc ~/.profile ~/.zshenv ~/.zshrc ~/.gitconfig ~/*.sh 2>/dev/null | cut -c1-80
   ```

   A secret in a file that is not in the list (lem's `~/.dw-bench-token`) stays closed.
6. **Block 3, back on minid.** Not on the host: there, `sudo -u harnest-agent ssh` is the host's
   own account, which has no key, and every line fails with `publickey`. Expected: the agent's
   `id`, `ro`, the deployed commit and dw's path, log lines, `hf-ok`, and a Permission denied.
7. **The boundary check** (step 11): it probes every loop server in the profile.

What went wrong the first time, so it doesn't again:
- **macOS `staff`.** A new macOS user is in `staff` unless it has its own primary group, and
  `staff` could write mini-ai's `/Volumes/NVME`. Block 2 creates `harnest-code` for it; check
  that `dsmemberutil checkmembership -U harnest-agent -G staff` says "not a member".
- **macOS Remote Login.** It may be limited to `com.apple.access_ssh` (it is on mini-ai);
  without that group the agent's key is refused.
- **git ownership.** git refuses a repository another user owns, so block 2 adds the checkout to
  the agent's `safe.directory` on the host.
- **The journal filter.** `journalctl --user-unit` also filters by the caller's uid, so as the
  agent it shows nothing. The prompts read lem's log with
  `journalctl _SYSTEMD_USER_UNIT=dw-serve.service`.
- **A different log.** If a new host logs dw somewhere else, the target note
  (`agents/*/target.md`, `{{SERVER_HOME}}/dw-serve.log`) and the cores' lem line name the log:
  update them.
- **The MCP token in `ps`.** On Linux any local user can read dw-serve's `--token` from `ps`. The
  code roles hold that MCP token anyway, so this gives the agent nothing new.

## 11. The boundary check

```sh
cd /tmp && ~/src/dkackman/harnest/scripts/r18-boundary-check.sh harnest-tester
cd /tmp && ~/src/dkackman/harnest/scripts/r18-boundary-check.sh harnest-agent
```

Run it as you. Each probe runs as the agent user through the driver's own launch path
(`sudo -n -u <user> AGENT_ROOT/bin/agent-exec`), so the user's env file, `PATH` and gh router
apply. It prints `PASS`, `FAIL` or `SKIP` per probe (`SKIP`: nothing to aim at, such as no
`dw.serve` running here) and exits 1 on any `FAIL`.

- **Refused, for both users:** your home, the loop's `.env`, writes to the loop's checkout and to
  `AGENT_ROOT`'s closed trees, ssh as `don`, and signalling your processes.
- **Refused for the tester:** the clones, the logs, and ssh to any server (its runner key, step 13,
  runs only the dw setup runner).
- **Refused for the agent, per server:** writing the checkout or its `.git` (what `deploy.sh`
  needs), signalling `dw-serve`, and Don's `dw-serve` unit.
- **Must work:** `gh` on both repos, `claude -p` (it prints each user's claude version beside
  yours: the agents update on their own), and MCP on each loop server.
- **Must work for the agent:** the logs, the clones, the GPU, the dw source on each server, and a
  push: it pushes a branch `r18-probe-<pid>` to dw and deletes it. A push to harnest must be
  refused. With the stage-2 clones it also refuses the write to `AGENT_ROOT/mirror`, adds, commits
  in and removes a worktree beside its clone, and fails if your own `safe.directory` names
  `AGENT_ROOT/clones`, `AGENT_ROOT/clones/*`, `AGENT_ROOT/*` or `*`.

No line acts (`tests/test-lint.sh` checks it). Run it again after any change to the setup, a new
server, or a claude update. The tester's run on 2026-12-14 was 26 passed, 0 failed, 1 skipped.

## 12. Rollout: consumer first

`AGENT_USERS` reaches the loop only through the environment `scripts/loop.zsh` starts it
in. On 2026-12-16 a restart without it ran every tester session as `don` for most of a day, and
nothing said so (harnest#460). So from this checkout an unset or empty value means `consumer`
(harnest#453, 2026-12-17); the rollback is `AGENT_USERS=0`, said outright. A working clone still
treats unset as `0`. The started line,
`scripts/loop.zsh status` and the dashboard's Now header show the driver's value (`agent_users`
in `state.json`). The dashboard's Controls panel starts the loop with the dashboard's own
environment, so it gets the same default.

Since 2026-12-17 the live checkout also remembers what a start ran with: `AGENT_USERS`, the
role models, providers and efforts (`TESTER_MODEL`, `LEAD_MODEL` and the rest) and, since 2026-12-18, the slot counts and `DAY_BUDGET_USD` go to `logs/loop.settings`, and a later
start or restart, a Controls one included, reuses each one its environment leaves unset. The
started line says which it reused, and `status` shows what is remembered. Set a value to change
it, set it empty (`TESTER_MODEL= scripts/loop.zsh restart`) to drop it, and
`scripts/loop.zsh forget` drops them all, back to `consumer` and the defaults.

At `consumer`, the loop's tester sessions run as `harnest-tester`, and so do regression sessions
(section 15): the nightly, a Controls run, and a driver started by hand in the loop's checkout all
take the loop's setting. `run-regression.sh` runs only at `0`, and takes unset as `0`.

1. Stop the loop and the dashboard. Then pull the merged `main` into the loop's checkout and
   start the loop with the consumer roles on (that also starts the dashboard):

   ```sh
   cd /Users/Shared/harnest/harnest && scripts/loop.zsh stop
   pkill -f dashboard/serve.py
   git pull --ff-only
   cd /tmp && /Users/Shared/harnest/harnest/scripts/agent-root-setup.sh
   cd /Users/Shared/harnest/harnest && AGENT_USERS=consumer scripts/loop.zsh start
   ```

   The setup run installs the pulled `agent-exec` (its umask) into `AGENT_ROOT/bin`. Once stage 2
   is on (step 14), add `--code-agent` to it.

2. While a tester session runs, check that it runs as the tester. Check again after every restart:

   ```sh
   pgrep -U harnest-tester -fl claude
   ```

3. Once a tester session has run, check that its MCP connected. Use the newest tester log, which must be
   one written after the restart:

   ```sh
   cd /Users/Shared/harnest/harnest/logs && ls -lt tester*.jsonl | head -1
   grep -o '"mcp_servers":\[[^]]*\]' "$(ls -t tester*.jsonl | head -1)" | tail -1
   ```

   It should say `"status":"connected"`.
4. When a tester session adds a case, check that it reached `main`: `scripts/loop.zsh log` shows no
   `[audit] WARNING` for that session's suite tree, and `git log -1 -- regression-suite-*.md` names it.
   Claude Code saves a file by renaming a temp file over it. The tree's directories are not sticky,
   so that works on Don's files. They were sticky until harnest#445, which made every spec session
   fail with `EACCES ... rename`.
5. After a `scripts/loop.zsh stop`, `pgrep -U harnest-tester claude` prints nothing.
6. Roll back: `scripts/loop.zsh stop`, `pkill -f dashboard/serve.py`, `AGENT_USERS=0 scripts/loop.zsh start`.
   It needs your own dw clones (the last block of section 16).

After three days, compare bounce and session-failure rates with the three days before
(`logs/spend.tsv` and the dw board). `AGENT_USERS=all` is step 14: it needs the split clones.

Don's git never trusts a suite tree's own `.git`, which the tester can write. `harness/suite_tree.py`
takes each tree's gitdir from harnest's metadata and runs every git call there pinned to it, with
fsmonitor and hooks off and without descending into nested repos (`gitops.pinned`). A tree that holds
a `.git` below its top is not landed: it is kept for Don, with an `[audit] WARNING`. Sessions run with
umask 002 (`agent-exec`), so Don, in the session user's group, can renumber, commit and remove
what the tester made.

The pin, not the directories, keeps a planted `.git` out. The tester can replace the tree's own
`.git` (harnest#445 took the sticky bit off), and only the driver's git is pinned. So in a tree kept
for you, read the files, or run git with `--git-dir` pointed at harnest's
`.git/worktrees/<id>`. **Never run a plain `git` there**: it would run whatever config the session
planted. Every keep warning says so.

## 13. The tester's dw setup runner (harnest#458)

Some cases run `dw setup` "from a shell on the test host" (C-F1665 to C-F1670, for dw#1985, and
dw#1986's after them). The tester has no shell there, so it gets one ssh key whose only use is
a fixed runner. `tools/dw-setup/remote.py` is installed root-owned on the host, and the key's
`authorized_keys` line forces it as the command. The runner reads one case spec on stdin,
runs `<checkout>/venv/bin/dw setup` under a throwaway `HOME` with `CODEX_HOME` and `XDG_*`
unset, prints a JSON result, and deletes the `HOME`. A spec is data only: seed files under that
`HOME`'s client dirs (never a dotfile that runs code), `dw setup` flags from a fixed list (an install run must pass `--no-service` and
`--no-open`), and a `stat` inside the checkout. It runs as a `harnest-tester` account on the
host that is not yours, so it cannot write the checkout or touch the running `dw-serve`. On
minid the tester runs it as `python3 $HARNEST_ROOT/tools/dw-setup/dw-setup.py
/tmp/dw-setup-<case>.json`, which `guard.py` allows to the tester only.

1. Merge and pull first: the check in block 3 runs `AGENT_ROOT`'s copy, and block 1 copies that
   copy to the host.
2. **Print the commands**, on minid:

   ```sh
   cd /tmp && ~/src/dkackman/harnest/scripts/server-tester-setup.sh lem
   ```

   It applies nothing. The first time, it stops after block 1 because the runner key does not
   exist yet: run block 1, then run the script again.
3. **Block 1, on minid.** The runner key (`~/.ssh/dw_setup`, not `id_ed25519`, so a plain `ssh
   lem` as the tester still offers no key), the alias `dw-setup-lem`, lem's host key, and the
   copy of `remote.py` to lem's `/tmp`.
4. **Block 2, on lem**, as you, with `sudo`: the account, traverse on your home, the runner at
   `/usr/local/libexec/harnest/dw-setup-remote.py`, and the root-owned `authorized_keys` with the
   forced command. Its `sha256sum` must print the hash the script names.
5. **Block 3, back on minid.** Expected: a status run with `"exit": 0`, the deployed commit,
   `"runner_current": true`, `"cleaned": true` and `dw-mcp` executable; an `{"error": ...}` line
   for an ssh that names a command; and a Permission denied for a plain ssh.

When `tools/dw-setup/remote.py` changes, rerun block 1's `scp` and block 2's `install` lines.
Until you do, the runner reports `"runner_current": false` and the tester says so on the issue.
To undo it on lem: `sudo setfacl -x u:harnest-tester /home/don; sudo userdel -r harnest-tester;
sudo rm -r /usr/local/libexec/harnest`.

## 14. Stage 2: code roles as `harnest-agent`

`AGENT_USERS=all` runs the code roles (implementer, lead, reviewer, delegate, curator) as
`harnest-agent`, in clones that user owns. Your own processes never run git, pip or npm in those
clones: every such command goes through `harness/agent_clone.py` as the agent. Every driver
decision (deploy gating, landing, the code tree's base, the architecture-review trigger, the
freeze, the plugin export) reads your bare mirror in `AGENT_ROOT/mirror`, fetched from GitHub.
Design: `docs/superpowers/specs/2026-12-17-r18-split-clones-design.md`. Setup details are in step 9
(`--code-agent`) and the probes in step 11; this step is the order to run them.

Do it with the loop between runs. Never while the tester bench holds mini-ai.

1. Stop the loop and the dashboard, then pull the merged `main` into the loop's checkout:

   ```sh
   cd /Users/Shared/harnest/harnest && scripts/loop.zsh stop
   pkill -f dashboard/serve.py
   git pull --ff-only
   ```

2. Run the setup with the flag:

   ```sh
   cd /tmp && /Users/Shared/harnest/harnest/scripts/agent-root-setup.sh --code-agent
   ```

   It makes your bare mirrors, moves any clone `harnest-agent` does not own aside to
   `AGENT_ROOT/clones.don-<date>/`, then, as the agent, clones each dw repo and makes its venv and
   `node_modules`. From now on a plain rerun is refused (step 9, item 2): always pass `--code-agent`.
3. Both boundary checks must pass:

   ```sh
   cd /tmp && /Users/Shared/harnest/harnest/scripts/r18-boundary-check.sh harnest-tester
   cd /tmp && /Users/Shared/harnest/harnest/scripts/r18-boundary-check.sh harnest-agent
   ```

4. Start the loop, saying `all` outright. It is remembered from then on (step 12), so a later
   bare restart stays at `all`:

   ```sh
   cd /Users/Shared/harnest/harnest && AGENT_USERS=all scripts/loop.zsh start
   ```

5. On the first code item, check:
   - `pgrep -U harnest-agent -fl claude` shows the session.
   - The session's landing is recorded: `jq '.landings[-1]' /Users/Shared/harnest/harnest/logs/loop/state.json`
     names the issue and has a non-empty `commits` list (the dashboard's landings card shows the
     same). The log's `[loop] <time> end implementer:#N on <server> (exit 0, ...)` line only says the
     session ended, not that it landed.
   - The item's code tree is gone afterwards.
   - There is no `[audit] WARNING`.
   - The driver runs with the setting: `ps eww -p "$(pgrep -f harness.drivers.loop | head -1)" | tr ' ' '\n' | grep AGENT_USERS`
     prints `AGENT_USERS=all`. Check again after every restart.

   Then comment the result on harnest#453.
6. Roll back: `pkill -f dashboard/serve.py`, then
   `cd /Users/Shared/harnest/harnest && AGENT_USERS=consumer scripts/loop.zsh restart`.
   The dashboard started at `all` would keep `all` for its Controls, so it has to go too. At `consumer`
   the code roles need your own dw clones (the last block of section 16). The
   agent's clones and your mirrors stay where they are, so going forward again is step 4 alone.
   `consumer` is remembered in place of `all` from then on, and the scheduled retro and audit go
   back to running as you with it.

The launchd jobs and hand tools follow the loop's recorded mode in its checkout:

- Retro and curate run as `harnest-agent` at `all`, digest as `harnest-tester` from `consumer` up
  ([operating.md](operating.md), "Schedules").
- The implementer bench (`run-bench.sh`, and the weekly job that starts it) works at `all` in
  `AGENT_ROOT/clones/bench`, made by `harnest-agent` from its own clone and venv: git, pytest and
  the replayed session all run as it. You keep the prompts, transcripts, patches and scores
  (`BENCH_WORK`), and the results file. The first run at `all` measures its own pre-fix failures.
- The tools that only read the dw repo's history (`scripts/delegate-replay.py`,
  `bench/snapshot.py`, `bench/tester_snapshot.py`, the tester bench) read your mirror. The replay's
  sessions run as `harnest-agent` at `all`, in trees it can read and not write.
- Three do not follow it. The tester bench's replay sessions always run as you
  (`harness/tester_bench_session.py`). `run-features.sh` takes only an `AGENT_USERS` you give it: with
  none it runs the lead as you, from `~/src/dkackman/dw-agent`, so run `AGENT_USERS=all ./run-features.sh`.
  `run-regression.sh` takes unset as `0` too, and runs as you: use `python3 -m harness.drivers.regression`.
- A release at `all` runs its review and notes sessions as `harnest-agent` and its regression gate
  as `harnest-tester`. The rest stays yours, because it runs dw's code as you: git, preflight and
  `release.sh` work from `AGENT_ROOT/tools/dw-agent`, a clone and venv only you can write, which the
  first run makes (about 100 MB, the venv and `node_modules` more) and preflight and `cut` bring up to
  date. It refuses a `SOURCE_DIR` outside `AGENT_ROOT/tools`, or one you do not own. A session leaves its findings or notes in a folder made
  for it, and the script copies the file from there without following a link.

## 15. Regression as `harnest-tester`

With agent users on, `python3 -m harness.drivers.regression` and `...fleet` run each session as
`harnest-tester` in a suite tree of its own (`harness/lane_tree.py`) and land it on `main`
afterwards ([components.md](components.md)). At `all` they take the plugin from your mirror, not
from a clone. Nothing needs setting up beyond sections 1 to 14.

The first time, with the merged `main` pulled into the loop's checkout:

1. Before restarting the loop, run one case by hand. It takes the loop's setting, waits for the
   loop's lock on a server the loop drives, and costs about one session and its sweep. `minid` is
   regression only, so it does not wait, but its dw server must be running:

   ```sh
   cd /Users/Shared/harnest/harnest
   DW_TARGET=minid REGRESSION_CASES=S-F001 python3 -m harness.drivers.regression smoke
   ```

   When the minid server is not running, lem does as well: stop the loop first
   (`scripts/loop.zsh stop`), or the run waits for it, and use `DW_TARGET=lem`.

   Look for `AGENT_USERS=all, as the loop runs` first, no `[audit] WARNING`, a
   `regression: record smoke results from ...` commit, a clean `git status`, and no
   `regression-minid` (or `regression-lem`) in `git worktree list`.
2. Restart the loop and the dashboard. The nightly is off unless the loop is started with
   `REGRESSION_NIGHTLY_AT` set ([knobs.md](knobs.md)); with it on, the next one says
   `[nightly] harness.drivers.regression`.
3. After the first full run (level `all`, from Controls or `python3 -m harness.drivers.fleet all`), `git log --format=%s -20` shows a `regression: update ...` commit for
   each lane that edited something, and `git branch --list 'suite-*'` nothing new.

To go back, restart the loop at `AGENT_USERS=0` (step 12, item 6): the nightly and Controls follow it
and run as you again, and so does every other role. One run by hand as you: `AGENT_USERS=0` before the
command. That edits the checkout itself, as before. Either way back needs a dw clone of yours for the
plugin: `~/src/dkackman/dw-agent`, or a loop or run started with `SOURCE_DIR` naming one.

## 16. Retiring your old dw clones

With sections 14 and 15 in and the hand tools moved, nothing at `all` reads a dw clone of yours
under `~/src/dkackman`: drivers read `AGENT_ROOT/mirror`, the code roles work in
`AGENT_ROOT/clones`, a release in `AGENT_ROOT/tools`. `scripts/agent-root-setup.sh` no longer needs
one either: it takes the origin from the mirror (else the profile's ticket repo) and the venv's
python from `PATH`.

What is left is `AGENT_ROOT/clones.don-<date>`, your clones that section 14 moved aside. On
2026-12-27 `clones.don-20261217` held `dw-agent` and `dw-agent-mini-ai`, 98 MB each, clean, on
`master`, with nothing unpushed or stashed. Your own working clones (`diffusers-workflow`,
`harnest`) are not part of this.

On 2026-12-27 a plain clone went back to `~/src/dkackman/dw-agent`, with the worktrees
`dw-agent-plugin` and `dw-agent-plugin-mini-ai` beside it, so that regression could run from Controls
at `0` until section 15 is live. They are clones and exports of `develop`, with no work in them. They
go too, once one full regression run (level `all`, from Controls or by hand) has passed as
`harnest-tester`, and never while a regression run is up. A `preflight` run is not a full one, and
the nightly is off unless `REGRESSION_NIGHTLY_AT` is set, so don't wait for it.

1. Check again that nothing would be lost. Each command should print nothing:

   ```sh
   cd /Users/Shared/harnest/clones.don-20261217
   for c in dw-agent dw-agent-mini-ai ~/src/dkackman/dw-agent ~/src/dkackman/dw-agent-plugin ~/src/dkackman/dw-agent-plugin-mini-ai; do
     git -C $c status --porcelain --ignored
     git -C $c log --oneline HEAD --branches --not --remotes
     git -C $c stash list
   done
   git -C dw-agent worktree list | tail -n +2; git -C dw-agent-mini-ai worktree list | tail -n +2
   ```

2. Move them aside for a week, the restored clone with its two worktrees. This refuses while a
   regression run is up:

   ```sh
   if pgrep -fl 'drivers.(fleet|regression)|run-regression'; then echo "a run is up: wait"; else
     mkdir ~/src/dkackman/retired-dw-clones &&
     mv /Users/Shared/harnest/clones.don-20261217 ~/src/dkackman/dw-agent ~/src/dkackman/dw-agent-plugin ~/src/dkackman/dw-agent-plugin-mini-ai ~/src/dkackman/retired-dw-clones/
   fi
   ```

3. Once another regression run, a weekly bench and a day of the loop have run without them:
   `rm -rf ~/src/dkackman/retired-dw-clones`.

To go back before step 3:

```sh
cd ~/src/dkackman/retired-dw-clones
mv clones.don-20261217 /Users/Shared/harnest/
mv dw-agent dw-agent-plugin dw-agent-plugin-mini-ai ~/src/dkackman/
```

**Rolling the loop back to `consumer` or `0` needs a clone of yours per server**, which neither
the restored clone nor `clones.don-20261217` is by itself: `~/src/dkackman/dw-agent` for lem and
`~/src/dkackman/dw-agent-mini-ai` for mini-ai, each installed. Without the second, the loop stops at
its start with "SOURCE_DIR not found for mini-ai". Before such a rollback, make what is missing:

```sh
for d in dw-agent dw-agent-mini-ai; do
  [ -d ~/src/dkackman/$d ] || git clone -b develop https://github.com/dkackman/diffusers-workflow.git ~/src/dkackman/$d
  (cd ~/src/dkackman/$d && bash ./install.sh)
done
```

## Undo

```sh
sudo rm -f /etc/sudoers.d/harnest
for u in harnest-agent harnest-tester; do
  sudo chmod -a "user:$u deny list,search,readattr,readextattr,readsecurity" /Users/don
done
sudo sysadminctl -deleteUser harnest-agent
sudo sysadminctl -deleteUser harnest-tester
for g in harnest-code harnest-consumer harnest-agents; do sudo dseditgroup -o delete "$g"; done
```

On the servers: on lem `sudo setfacl -x u:harnest-agent /home/don; sudo userdel -r harnest-agent`; on
mini-ai `sudo chmod -a "user:harnest-agent allow search" /Users/don`, then
`sudo sysadminctl -deleteUser harnest-agent` (the HF_HOME ACL entries name a user that no longer
exists and grant nothing).

Then revoke the four GitHub tokens on github.com. To revoke the Claude tokens, use claude.ai's
settings.
