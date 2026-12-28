#!/bin/bash
# agent-root-setup.sh: lay out AGENT_ROOT (R18, spec decision 7) for the
# agent users. Idempotent: run it again after a change and it fixes modes
# and groups, adds what is missing, and leaves every existing clone alone.
#
# Run it as don (not root), from a terminal, with the loop stopped:
#   scripts/agent-root-setup.sh [--code-agent]
# don is in harnest-agents, harnest-code and harnest-consumer, so chgrp needs
# no root; the agents' git config is written through `sudo -n -u <agent>`
# (the sudoers rule in docs/harness/agent-users.md).
#
# Layout (owner don throughout):
#   AGENT_ROOT/                   harnest-agents 0750
#     bin/agent-exec              harnest-agents 0755 (scripts/agent-exec)
#     bin/route/gh                harnest-agents 0755 (scripts/gh-route)
#     handoff/                    harnest-agents 0750 (harness/agent_user.py makes handoff/<user>)
#     plugins/                    harnest-agents 2750 (the testers' plugin exports)
#     clones/                     harnest-code   2750 (dw clones and the worktrees made from them;
#                                 2770 and the agent's own with --code-agent, below)
#     harnest/                    harnest-agents, read (the loop's checkout)
#     harnest/logs/               harnest-code   2750 (transcripts: never the consumer roles)
#     harnest/.env                don 0600       (copied from this checkout if missing)
#     harnest/qa-bible.md         harnest-consumer 0660 (the tester's memory; copied if missing)
#     .harnest-worktrees/         harnest-agents 2750 (the suite trees; the loop shares
#                                 each one's working files with its session's user)
#     tools/                      harnest-code   2750 (not made here: run-release.sh's own clone,
#                                 at its first run at AGENT_USERS=all)
#
# --code-agent (R18 stage 2, AGENT_USERS=all): the code agent works its own clones.
#     mirror/                     don 0700: a bare mirror of each dw clone's origin
#                                 (git init --bare + remote add origin, so branches land in
#                                 refs/remotes/origin/*), which the loop reads as don
#     clones/                     harnest-code 2770: the agent's clones, venvs and worktrees;
#                                 anything in it the agent does not own (don's old clones)
#                                 moves to clones.don-<date>/
# After stage 2 always pass --code-agent: a plain run refuses (before changing anything)
# once the agent owns anything in clones/ or mirror/ exists.
# venv/.harnest-editable marks the pip install (.[server,dev], as dw's install.sh: the
# server tests import fastapi, dw#2026) done; it is not refreshed when
# pyproject changes (the loop's ensure_arch_tools reinstalls as the agent when the
# ratchet needs it).
# Every agent step runs as `sudo -n -u <agent> -H AGENT_ROOT/bin/agent-exec` and is skipped
# when done. The venv uses the base python of don's clone's venv (its pyvenv.cfg `home`), or
# with no such clone (R18 stage 5) python3.14, else python3, from PATH.
#
# Nothing here makes git metadata don owns writable by an agent group: an
# agent that can write a worktree's gitdir points its commondir at a repo
# of its own, and don's next git command there runs that repo's config.
# Without --code-agent the clones are don's and group read. With it they are the
# agent's, and don runs no git in them: he reads the mirrors.
#
# Knobs: AGENT_ROOT (default /Users/Shared/harnest), AGENT_USER_CODE,
# AGENT_USER_CONSUMER. Which dw clones: the profile's [clones] source plus
# each loop server's clone suffix, cloned from the origin of don's mirror of
# that name, else of don's clone under ~/src/dkackman, else the profile's
# ticket repo on GitHub.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="${AGENT_ROOT:-/Users/Shared/harnest}"
CODE_USER="${AGENT_USER_CODE:-harnest-agent}"
CONSUMER_USER="${AGENT_USER_CONSUMER:-harnest-tester}"
CODE_AGENT=0
for a in "$@"; do
  case "$a" in
    --code-agent) CODE_AGENT=1 ;;
    *) echo "usage: scripts/agent-root-setup.sh [--code-agent]" >&2; exit 2 ;;
  esac
done
cd /  # an agent's sudo can't getcwd under /Users/don

say() { echo "agent-root-setup: $*"; }
die() { echo "agent-root-setup: $*" >&2; exit 1; }

[ "$(id -u)" != 0 ] || die "run it as don, not root"
for g in harnest-agents harnest-code harnest-consumer; do
  case " $(id -Gn) " in *" $g "*) ;; *) false ;; esac || die "$(id -un) is not in $g (docs/harness/agent-users.md, step 2)"
done
for u in "$CODE_USER" "$CONSUMER_USER"; do
  id "$u" >/dev/null 2>&1 || die "no user $u (docs/harness/agent-users.md, step 1)"
done

# dir <path> <group> <mode>: make it (as don) and set group and mode
dir() {
  mkdir -p "$1"
  [ ! -L "$1" ] || die "$1 is a symlink"
  [ -O "$1" ] || die "$1 is not owned by $(id -un)"
  chgrp "$2" "$1"
  chmod "$3" "$1"
}

dir "$ROOT" harnest-agents 0750
dir "$ROOT/bin" harnest-agents 0750
dir "$ROOT/bin/route" harnest-agents 0750
install -m 0755 -g harnest-agents "$here/scripts/agent-exec" "$ROOT/bin/agent-exec"
install -m 0755 -g harnest-agents "$here/scripts/gh-route" "$ROOT/bin/route/gh"
dir "$ROOT/handoff" harnest-agents 0750
dir "$ROOT/plugins" harnest-agents 2750
if [ "$CODE_AGENT" = 1 ]; then
  dir "$ROOT/clones" harnest-code 2770
else
  # since stage 2 the clones are the agent's: this run would chgrp/chmod them as don
  # (EPERM) and must never touch them, so it stops before changing anything here
  agent_owned=0
  [ ! -e "$ROOT/mirror" ] || agent_owned=1
  if [ -d "$ROOT/clones" ]; then
    for e in "$ROOT"/clones/*; do
      [ -e "$e" ] || [ -L "$e" ] || continue
      [ "$(stat -f %Su "$e")" != "$CODE_USER" ] || agent_owned=1
    done
  fi
  [ "$agent_owned" = 0 ] || die "$ROOT/clones is agent-owned since stage 2 (the agent's clones, or $ROOT/mirror, exist): rerun with --code-agent"
  dir "$ROOT/clones" harnest-code 2750
fi
dir "$ROOT/.harnest-worktrees" harnest-agents 2750
say "layout under $ROOT"

# group_tree <path> <group> <mode>: the group and <mode> through it, and
# setgid directories so what is made in it later keeps the group
group_tree() {
  chgrp -R "$2" "$1"
  chmod -R "$3" "$1"
  find "$1" -type d -exec chmod g+s {} +
}

# The dw clones the code roles work in: one per loop server's suffix
sfx_list="$(cd "$here" && AGENT_USERS=0 python3 -c '
from harness.profile import load
p = load()
print(p.get("clones.source"))
print(p.get("ticket_repo"))
for s in p.servers:
    if s.loop:
        print(s.clone_suffix)
')"
source_path="$(printf '%s\n' "$sfx_list" | sed -n 1p)"
ticket_repo="$(printf '%s\n' "$sfx_list" | sed -n 2p)"
# origin_of <don's clone> <name>: where a clone of it comes from. Never read from the agent's.
origin_of() {
  git -C "$ROOT/mirror/$2.git" remote get-url origin 2>/dev/null \
    || git -C "$1" remote get-url origin 2>/dev/null \
    || echo "https://github.com/$ticket_repo.git"
}
# agent_do <cmd...>: as the code agent, the way the driver starts a session
agent_do() { sudo -n -u "$CODE_USER" -H "$ROOT/bin/agent-exec" "$@"; }

if [ "$CODE_AGENT" = 1 ]; then
  # don's bare mirrors: the loop reads them as don, so the agent cannot reach them
  dir "$ROOT/mirror" "$(id -gn)" 0700
  # whatever in clones/ the agent does not own (don's old clones) moves aside, never
  # over an entry already there
  aside="$ROOT/clones.don-$(date +%Y%m%d)"
  # clones/ is agent-writable: names are NUL-delimited, and one with a newline (its second
  # line would be read as another path, to move as don) or from outside clones/ is skipped
  find "$ROOT/clones" -mindepth 1 -maxdepth 1 -print0 | while IFS= read -r -d '' e; do
    case "$e" in
    *$'\n'*) say "WARNING: not moving $(printf %q "$e"): its name has a newline"; continue ;;
    esac
    [ "$(dirname "$e")" = "$ROOT/clones" ] || { say "WARNING: not moving $(printf %q "$e"): not directly in $ROOT/clones"; continue; }
    [ "$(stat -f %Su "$e")" != "$CODE_USER" ] || continue
    dir "$aside" harnest-code 0750
    to="$aside/$(basename "$e")"
    i=2
    while [ -e "$to" ] || [ -L "$to" ]; do to="$aside/$(basename "$e")-$i"; i=$((i + 1)); done
    say "moving $(printf %q "$e") to $(printf %q "$to")"
    mv -n -- "$e" "$to"
  done
  printf '%s\n' "$sfx_list" | tail -n +3 | sort -u | while IFS= read -r sfx; do
    mine="${source_path/#\~/$HOME}$sfx"
    name="$(basename "$mine")"
    dest="$ROOT/clones/$name"
    url="$(origin_of "$mine" "$name")"
    m="$ROOT/mirror/$name.git"
    if [ ! -d "$m" ]; then
      say "mirror $name from $url"
      git init -q --bare "$m"
      git -C "$m" remote add origin "$url"
    fi
    git -C "$m" fetch -q origin
    if [ ! -d "$dest/.git" ]; then
      say "cloning $name as $CODE_USER from $url"
      agent_do git clone -q "$url" "$dest"
    fi
    # the agent's venv: the same base python as don's clone's, or PATH's; it must be
    # somewhere the agent can reach
    if [ ! -x "$dest/venv/bin/python" ]; then
      cfg="$mine/venv/pyvenv.cfg"
      if [ ! -f "$cfg" ]; then
        cfg="PATH"
        py="$(command -v python3.14 || command -v python3)" || die "no python3 on PATH for $name's venv"
        pyhome="$(dirname "$py")"
      else
        pyhome="$(sed -n 's/^home *= *//p' "$cfg" | head -1)"
        # a versioned Homebrew keg (python@3.14) has python3.14 but no python3
        py="$pyhome/python3"
        if [ ! -x "$py" ]; then
          ver="$(sed -n 's/^version *= *\([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' "$cfg" | head -1)"
          [ -n "$ver" ] && py="$pyhome/python$ver"
        fi
      fi
      case "$pyhome" in "$HOME"/*) die "the base python $pyhome is under $HOME, which $CODE_USER cannot reach: recreate $mine/venv from a python outside it, or put one first on PATH" ;; esac
      [ -x "$py" ] || die "no $pyhome/python3, nor a python<version> from $cfg"
      say "venv for $name from $py"
      agent_do sh -c 'cd "$1" && "$2" -m venv venv' sh "$dest" "$py"
    fi
    if [ ! -e "$dest/venv/.harnest-editable" ]; then
      say "pip install -e $name"
      agent_do sh -c 'cd "$1" && venv/bin/pip install -q -e ".[server,dev]" && touch venv/.harnest-editable' sh "$dest"
    fi
    if [ -f "$dest/ui/package-lock.json" ] && [ ! -d "$dest/ui/node_modules" ]; then
      say "npm ci $name/ui"
      agent_do npm ci --prefix "$dest/ui"
    fi
  done
else
  printf '%s\n' "$sfx_list" | tail -n +3 | sort -u | while IFS= read -r sfx; do
    mine="${source_path/#\~/$HOME}$sfx"
    name="$(basename "$mine")"
    dest="$ROOT/clones/$name"
    if [ ! -d "$dest/.git" ]; then
      url="$(origin_of "$mine" "$name")"
      say "cloning $name from $url"
      git clone -q "$url" "$dest"
    fi
    group_tree "$dest" harnest-code g+rX,g-w,o-rwx
  done
fi

# The loop's harnest checkout: cloned from this one's origin, read by both
# classes; its logs readable by the code roles only (curator, retro)
if [ ! -d "$ROOT/harnest/.git" ]; then
  url="$(git -C "$here" remote get-url origin)"
  say "cloning harnest from $url"
  git clone -q "$url" "$ROOT/harnest"
fi
# logs/ and .env first, and the walk skips them: a rerun never widens them,
# even for a moment
dir "$ROOT/harnest/logs" harnest-code 2750
[ ! -e "$ROOT/harnest/.env" ] || chmod 0600 "$ROOT/harnest/.env"
# the tester's memory: the one file in the checkout it writes (run-loop.sh,
# "Your bible is"), edited in place; the directory stays closed
if [ ! -e "$ROOT/harnest/qa-bible.md" ] && [ -f "$here/qa-bible.md" ]; then
  install -m 0660 -g harnest-consumer "$here/qa-bible.md" "$ROOT/harnest/qa-bible.md"
  say "copied qa-bible.md"
fi
[ ! -f "$ROOT/harnest/qa-bible.md" ] || { chgrp harnest-consumer "$ROOT/harnest/qa-bible.md"; chmod 0660 "$ROOT/harnest/qa-bible.md"; }
skip=( \( -path "$ROOT/harnest/logs" -o -path "$ROOT/harnest/.env" -o -path "$ROOT/harnest/qa-bible.md" \) -prune )
find "$ROOT/harnest" "${skip[@]}" -o -exec chgrp harnest-agents {} + -exec chmod g+rX,o-rwx {} +
find "$ROOT/harnest" "${skip[@]}" -o -type d -exec chmod g+s {} +
if [ ! -e "$ROOT/harnest/.env" ] && [ -f "$here/.env" ]; then
  install -m 0600 -g "$(id -gn)" "$here/.env" "$ROOT/harnest/.env"
  say "copied .env"
fi

# The agents' git: a credential helper that picks the repo's token (gh-route,
# by the path git asks about), and every repository under AGENT_ROOT trusted
# though don owns it. A rerun adds nothing twice.
for u in "$CODE_USER" "$CONSUMER_USER"; do
  have="$(sudo -n -u "$u" -H git config --global --get-all safe.directory 2>/dev/null || true)"
  grep -qxF "$ROOT/*" <<<"$have" \
    || sudo -n -u "$u" -H git config --global --add safe.directory "$ROOT/*"
done
key="credential.https://github.com.helper"
sudo -n -u "$CODE_USER" -H git config --global --unset-all "$key" || true
sudo -n -u "$CODE_USER" -H git config --global --add "$key" ""
sudo -n -u "$CODE_USER" -H git config --global --add "$key" "!$ROOT/bin/route/gh auth git-credential"
sudo -n -u "$CODE_USER" -H git config --global credential.https://github.com.useHttpPath true
say "git config for $CODE_USER and $CONSUMER_USER"
if [ "$CODE_AGENT" = 1 ]; then
  say "mirrors in $ROOT/mirror, agent clones in $ROOT/clones"
  say "check the boundary: cd /tmp && $here/scripts/r18-boundary-check.sh $CODE_USER"
fi
say "done; next: docs/harness/agent-users.md, section 9, step 3"
