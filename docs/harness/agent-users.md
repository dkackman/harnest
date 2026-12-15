# Agent users (R18): setup runbook

The root and GitHub steps of R18 Task 1. Don runs them in order, in his own Terminal (not a
Claude session). The background is in `docs/superpowers/specs/2026-12-14-r18-agent-users.md`.

Paste only the command lines. Interactive zsh does not treat `#` as a comment, so nothing in a
command block carries one. From step 3 on, run everything from `/tmp` (`cd /tmp` first). A
`sudo -u <agent>` started inside your home warns "getcwd: Permission denied", because the
agents can no longer read it.

Nothing here changes what the loop does. Sessions keep running as `don` until `AGENT_USERS` is set
(plan Tasks 2 to 9). Every step can be undone; see "Undo" at the end.

## What you end up with

| | `harnest-agent` | `harnest-tester` |
|---|---|---|
| Runs | code roles (implementer, lead, curator, reviewer, delegate, release, retro) | consumer roles (tester, regression, digest, bench) |
| Primary group | `harnest-code` | `harnest-consumer` |
| Also in | `harnest-agents` | `harnest-agents` |
| GitHub | two fine-grained PATs: dw (contents, issues, PRs read/write) and harnest (issues read/write, contents read) | two fine-grained PATs: dw and harnest (issues read/write, contents read) |
| Claude | its own `claude setup-token` token | its own `claude setup-token` token |
| ssh | a key for `harnest-agent` on lem and mini-ai (plan Task 7) | none |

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
| `harnest-tester-dw` | diffusers-workflow | Issues: read and write; Contents: read-only |
| `harnest-tester-harnest` | harnest | Issues: read and write; Contents: read-only |

Metadata read-only is added automatically.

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

Repeat for `harnest-tester` with its three tokens. `GH_TOKEN` is only a default. The plan's
`agent-exec` picks `GH_TOKEN_DW` or `GH_TOKEN_HARNEST` by the repository a command names.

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
cd /tmp && ~/testing/harnest/scripts/r18-spike.sh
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
   - The script comes from the checkout you run it from, so that checkout must hold it
     (`main` once R18 is merged; until then, the `r18-agent-users` worktree).
   - The new checkout is a fresh clone of `origin/main`. Commit **and push** what the loop should
     run; `git log origin/main..main` must be empty.
   - Stop the loop (`scripts/loop.zsh stop`) and the dashboard (`pkill -f dashboard/serve.py`):
     `loop.zsh` leaves a running dashboard alone, and the old one would keep serving the old
     checkout.
2. Lay out `AGENT_ROOT`, from that checkout:

   ```sh
   cd /tmp && ~/testing/harnest/scripts/agent-root-setup.sh
   ```

   It clones the dw clones and harnest from their GitHub origins, and copies `.env` (0600) and
   `qa-bible.md` (the tester's memory, `harnest-consumer` 0660, the one file in the checkout an
   agent writes). It sets the agents' git: the credential helper is `AGENT_ROOT/bin/route/gh`
   (the repo's own token, by path), and `AGENT_ROOT/*` is a `safe.directory`.
3. Move the logs (same disk, so `mv` is a rename), install the UI runner, then the schedules and
   the loop:

   ```sh
   rmdir /Users/Shared/harnest/harnest/logs
   mv ~/testing/harnest/logs /Users/Shared/harnest/harnest/logs
   cd /tmp && ~/testing/harnest/scripts/agent-root-setup.sh
   cd /Users/Shared/harnest/harnest/tools/ui-check && npm install --no-audit --no-fund
   cd /Users/Shared/harnest/harnest && scripts/install-schedules.sh --load
   scripts/loop.zsh start
   ```

   The second setup run gives the moved `logs/` its group. Without `node_modules` every UI case
   is skipped. `install-schedules.sh --load` rewrites the launchd jobs to the new checkout and reloads them (without `--load`, launchd keeps running the old ones from `~/testing/harnest`), and
   `loop.zsh` starts the dashboard from there.
4. Check: `lsof -a -d cwd -p "$(pgrep -f harness.drivers.loop | head -1)"` shows
   `/Users/Shared/harnest/harnest`, and `scripts/loop.zsh log` shows the plugin tree refreshed.
   `AGENT_USERS` is still `0`: nothing runs as an agent yet. That is plan Task 9.

Your `~/testing/harnest` stays your working clone. Pull there and push as before; the loop's
checkout pulls `main` like any other clone.

## 10. The servers: harnest-agent on lem and mini-ai

Code sessions reach a server as `harnest-agent`, not as you: they can read dw's checkout, its venv,
its log and the HF cache there, and can't write the checkout, restart `dw-serve` or signal your
processes, so `deploy.sh` fails as that user under any name. Consumer roles get no ssh.

For each server, print the commands and paste them block by block:

```sh
cd /tmp && ~/testing/harnest/scripts/server-agent-setup.sh lem
```

Block 1 runs on minid (the agent's key and ssh config); if the agent has no key yet, the script
stops there, so run it again for block 2. Block 2 runs on the server, as you, with `sudo`. Block 3
runs on minid and is the check: the agent's `id`, then `ro` (it cannot write the checkout), the
deployed commit, three log lines, `hf-ok`, and a Permission denied. Paste the output into the
chat. Then the same for `mini-ai`.

The script applies nothing itself. What it grants and why, per host, is in its header.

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
