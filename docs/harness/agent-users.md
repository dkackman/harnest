# Agent users (R18): setup runbook

The root and GitHub steps of R18 Task 1. Don runs them in order, in his own Terminal (not a
Claude session). The background is in `docs/superpowers/specs/2026-12-14-r18-agent-users.md`.

Nothing here changes what the loop does. Sessions keep running as `don` until `AGENT_USERS` is set
(plan Tasks 2 to 9). Every step can be undone; see "Undo" at the end.

## What you end up with

| | `harnest-agent` | `harnest-tester` |
|---|---|---|
| Runs | code roles (implementer, lead, curator, reviewer, delegate, release, retro) | consumer roles (tester, regression, digest, bench) |
| Primary group | `harnest-code` | `harnest-consumer` |
| Also in | `harnest-agents` | `harnest-agents` |
| GitHub | fine-grained PAT: dw contents, issues and PRs read/write; harnest issues read/write, contents read | fine-grained PAT: issues read/write on both repos, harnest contents read |
| Claude | its own `claude setup-token` token | its own `claude setup-token` token |
| ssh | a key for `harnest-agent` on lem and mini-ai (plan Task 7) | none |

`don` joins all three groups, so the driver can hand files to either user.

## 1. Groups

```sh
for g in harnest-code harnest-consumer harnest-agents; do
  sudo dseditgroup -o create -r "$g" "$g"
done
dscl . read /Groups/harnest-code PrimaryGroupID       # note both numbers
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
ls -led /Users/don          # shows the two deny entries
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

### GitHub: two fine-grained tokens

On github.com: Settings → Developer settings → Fine-grained tokens → Generate new token.
Choose one year's expiry, owner `dkackman`, and "Only select repositories".

- **`harnest-agent`**: repositories `diffusers-workflow` and `harnest`.
  - diffusers-workflow: Contents read and write, Issues read and write, Pull requests read and write.
  - harnest: Issues read and write, Contents read-only.
  - Metadata read-only is added automatically.
- **`harnest-tester`**: the same two repositories. Issues read and write on both, Contents
  read-only on `harnest`. Nothing else.

Name them `harnest-agent` and `harnest-tester` so a revoke is easy to find.

### Claude: two long-lived tokens

```sh
claude setup-token        # run twice, as yourself; it prints a token each time
```

### Store each user's pair

Paste the two lines for one user, then press Ctrl-D. The token never enters your shell history,
and the file is mode 0600, owned by that user:

```sh
sudo -u harnest-agent -H sh -c 'umask 077; mkdir -p ~/.config/harnest && cat > ~/.config/harnest/env'
# export GH_TOKEN=github_pat_...
# export CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-...
# Ctrl-D

sudo -u harnest-tester -H sh -c 'umask 077; mkdir -p ~/.config/harnest && cat > ~/.config/harnest/env'
# (the tester pair) Ctrl-D

sudo -u harnest-tester -H sh -c '. ~/.config/harnest/env; /opt/homebrew/bin/gh api user -q .login'   # dkackman
```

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
cd ~/testing/harnest && scripts/r18-spike.sh
```

It needs lem's MCP token (`DW_TOKEN_LEM` in your shell or in the harness `.env`). It prints `F0`
to `F6` with `PASS`/`FAIL`/`INFO` and changes nothing outside a temporary directory it removes.
Paste its whole output into the chat. Plan Task 1 step 7 says which results stop the plan.

F5 passing from your Terminal does not prove a session started by the loop reaches the LAN.
That difference was the whole of #419's first failure. The first live sessions in plan Task 9
check it again from the loop's own process tree.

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

Then revoke the two GitHub tokens on github.com. To revoke the Claude tokens, use claude.ai's
settings.
