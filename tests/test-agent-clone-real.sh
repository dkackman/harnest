#!/usr/bin/env bash
# R18 stage 2, for real: a code-tree cycle at AGENT_USERS=all with the real
# harnest-agent account through real sudo and agent-exec. In a temp
# AGENT_ROOT under /private/tmp (the agent cannot reach Don's home): a bare
# "GitHub" repo and the agent's clone, both the agent's, and Don's bare mirror.
# Through code_tree.make/remove with the agent's runners, the tree is the
# agent's, the agent commits and pushes as itself, landing.landed finds the
# commit on the mirror, and Don's own git (a logging wrapper first on his
# PATH) never runs -C in the clone or its tree. A core.fsmonitor trap the
# agent plants in its clone's config never fires as Don during the loop's
# decision reads; it does fire for the agent's own git. Needs the accounts
# (docs/harness/agent-users.md); skips elsewhere.
. "$(dirname "$0")/lib.sh"

if ! id harnest-agent >/dev/null 2>&1 || ! sudo -n -u harnest-agent true 2>/dev/null ||
  ! id -Gn | tr ' ' '\n' | grep -qx harnest-code; then
  echo "  (skipped: the real two-user cycle needs harnest-agent, sudo to it and harnest-code)"
  finish
  exit
fi

R="$(mktemp -d /private/tmp/harnest-r18-real.XXXXXX)"
cleanup() {
  cd / || return
  case "$R" in
    /private/tmp/harnest-r18-real.?*)
      # what the agent made it removes itself; the rest is Don's
      [ -d "$R" ] && sudo -n -u harnest-agent rm -rf -- "$R"/github "$R"/clones "$R"/pwned 2>/dev/null
      rm -rf -- "$R"
      ;;
  esac
}
trap 'cleanup; rm -rf "$T"' EXIT

chgrp harnest-code "$R" && chmod 2770 "$R"
mkdir "$R/bin" && chmod 2750 "$R/bin"
cp "$HARNEST/scripts/agent-exec" "$R/bin/agent-exec" && chmod 0755 "$R/bin/agent-exec"
as_agent() { (cd "$R" && sudo -n -u harnest-agent -H "$R/bin/agent-exec" "$@"); }

# the agent's: GitHub's stand-in, seeded on develop, and its clone with a venv and ui/node_modules
origin="$R/github/dw.git"; src="$R/clones/dw"; mirror="$R/mirror/dw.git"
as_agent sh -c '
  set -e
  mkdir -p "$1/github" "$1/clones"
  git init -q --bare -b develop "$1/github/dw.git"
  git init -q -b develop "$1/seed"
  cd "$1/seed"
  echo seed > README
  git add README
  git commit -q -m seed
  git push -q "$1/github/dw.git" develop
  cd "$1"
  rm -rf "$1/seed"
  git clone -q "$1/github/dw.git" "$1/clones/dw"
  mkdir -p "$1/clones/dw/venv" "$1/clones/dw/ui/node_modules"
' sh "$R"
eq "setup: the agent's clone is made" harnest-agent "$(stat -f %Su "$src" 2>/dev/null)"
# Don's: his bare mirror, made as agent-root-setup.sh makes it, closed to the agent
mkdir -m 0700 "$R/mirror"
git init -q --bare "$mirror" && git -C "$mirror" remote add origin "$origin" && git -C "$mirror" fetch -q origin
ok "setup: Don's mirror has origin/develop" git -C "$mirror" rev-parse --verify -q refs/remotes/origin/develop

# Don's git, logged: first on PATH for the driver's process only
realgit="$(command -v git)"
mkdir -p "$T/gitbin"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\nexec "%s" "$@"\n' "$T/git.log" "$realgit" > "$T/gitbin/git"
chmod +x "$T/gitbin/git"; : > "$T/git.log"

# The loop's code path, in Python, from the temp root (sudo's cwd must be one the agent can read).
# It prints key=value lines; the asserts are below, so they report even when make raises.
cat > "$T/cycle.py" <<'EOF'
import os, pwd, sys
from harness import agent_clone, code_tree, deploy_policy, landing
from harness.gitops import git

R, src, mirror = sys.argv[1:4]
pwned = os.path.join(R, "pwned")
owner = lambda p: pwd.getpwuid(os.lstat(p).st_uid).pw_name if os.path.lexists(p) else "none"
out = lambda k, v: print(f"{k}={v}", flush=True)
runners = {"run_git": agent_clone.git, "run": agent_clone.run}

# the trap is armed for the whole cycle: any git as Don in the clone would leave pwned Don's
agent_clone.git("-C", src, "config", "core.fsmonitor", f"touch {pwned}", check=True)
t = code_tree.make(src, "s1", mirror=mirror, say=lambda m: out("say", m), **runners)
out("tree", t.path)
out("tree_owner", owner(t.path))
out("venv_link", f"{os.path.islink(os.path.join(t.path, 'venv'))} {owner(os.path.join(t.path, 'venv'))}")
out("nm_link", f"{os.path.islink(os.path.join(t.path, 'ui', 'node_modules'))} {owner(os.path.join(t.path, 'ui', 'node_modules'))}")

# the session: the agent commits and pushes to develop, as itself
w = agent_clone.run(["sh", "-c", 'echo fix > "$1/fix.txt"', "sh", t.path])
a = agent_clone.git("-C", t.path, "add", "fix.txt")
c = agent_clone.git("-C", t.path, "commit", "-q", "-m", "fix the thing (#7)")
p = agent_clone.git("-C", t.path, "push", "-q", "origin", "HEAD:develop")
out("session_rc", f"{w.returncode} {a.returncode} {c.returncode} {p.returncode}")
out("push_err", p.stderr.strip().replace("\n", " | "))
out("ref_owner", owner(os.path.join(R, "github", "dw.git", "refs", "heads", "develop")))

# the driver reads the landing from its mirror
out("landed", "|".join(landing.landed(mirror, t.base, "#7", fetch=True)))
code_tree.remove(src, t, **runners)
out("tree_after_remove", os.path.lexists(t.path))
wl = agent_clone.git("-C", src, "worktree", "list", "--porcelain")
out("worktrees", sum(1 for ln in wl.stdout.splitlines() if ln.startswith("worktree ")))
out("pwned_after_cycle", owner(pwned))

# the loop's decision reads, as Don, from the mirror: the trap must not fire
agent_clone.run(["rm", "-f", pwned])
dev = git("-C", mirror, "rev-parse", "origin/develop").stdout.strip()
fix = deploy_policy.fix_commit(mirror, 7)
out("fix_is_develop", fix == dev and bool(dev))
out("runnable_at_base", deploy_policy.runnable_now(mirror, 7, t.base))
out("runnable_at_develop", deploy_policy.runnable_now(mirror, 7, dev))
out("changed", deploy_policy.server_paths_changed(mirror, t.base, "origin/develop"))
out("landed_again", "|".join(landing.landed(mirror, t.base, "#7", fetch=True)))
out("pwned_after_don", owner(pwned))

# and the agent's own git does fire it, as the agent
agent_clone.git("-C", src, "status")
out("pwned_after_agent", owner(pwned))
EOF
res="$(cd "$R" && PATH="$T/gitbin:$PATH" PYTHONPATH="$HARNEST" AGENT_USERS=all AGENT_ROOT="$R" \
  python3 "$T/cycle.py" "$R" "$src" "$mirror" 2>"$T/cycle.err")"
rc=$?
v() { printf '%s\n' "$res" | sed -n "s/^$1=//p" | head -1; }
eq  "cycle: the driver's python exits 0" 0 "$rc"
[ "$rc" = 0 ] || sed 's/^/    /' "$T/cycle.err" | tail -n 5
eq  "make: the tree is harnest-agent's" harnest-agent "$(v tree_owner)"
eq  "  at the slot's path" "$R/clones/dw-code-s1" "$(v tree)"
eq  "  its venv link is the agent's" "True harnest-agent" "$(v venv_link)"
eq  "  and its ui/node_modules link" "True harnest-agent" "$(v nm_link)"
eq  "session: the agent's add, commit and push exit 0" "0 0 0 0" "$(v session_rc)"
eq  "  and the pushed ref was written by harnest-agent" harnest-agent "$(v ref_owner)"
eq  "landing.landed finds the commit on Don's mirror" "fix the thing (#7)" "$(v landed)"
eq  "remove: no tree is left" False "$(v tree_after_remove)"
eq  "  and the clone has only its main worktree" 1 "$(v worktrees)"
log="$(cat "$T/git.log")"
has "Don's git ran (the wrapper is on his PATH)" "-C $mirror " "$log"
eq  "Don's git never ran -C in the clone or its trees" "" "$(grep -F -e "-C $src" "$T/git.log")"
ok  "  nor named them at all" test -z "$(grep -F -e "$src" "$T/git.log")"
case "$(v pwned_after_cycle)" in none | harnest-agent) _report 0 "fsmonitor: the cycle never fired the trap as Don" ;;
  *) _report 1 "fsmonitor: the cycle never fired the trap as Don" "pwned is $(v pwned_after_cycle)'s" ;; esac
eq  "decision reads: the fix commit is the mirror's develop" True "$(v fix_is_develop)"
eq  "  not runnable at the old base" False "$(v runnable_at_base)"
eq  "  runnable at develop" True "$(v runnable_at_develop)"
eq  "  server paths changed" True "$(v changed)"
eq  "  landed again, after a fetch" "fix the thing (#7)" "$(v landed_again)"
eq  "fsmonitor: Don's decision reads never fire the trap" none "$(v pwned_after_don)"
eq  "fsmonitor: the agent's own git fires it, as the agent" harnest-agent "$(v pwned_after_agent)"

cleanup
ok "cleanup: the temp root is gone" test ! -e "$R"
finish
