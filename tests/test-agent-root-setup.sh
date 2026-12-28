#!/bin/bash
# scripts/agent-root-setup.sh (R18 Task 6) against a temp AGENT_ROOT: the
# layout's groups and modes, the dw clones and the harnest checkout, the
# agents' git config, and a rerun that changes nothing. It chgrps to the real
# harnest-* groups, so it needs them (docs/harness/agent-users.md) and skips
# elsewhere. A fake sudo runs the agents' git config as this user with a HOME
# of the agent's own under $T; origins are local bare repos (offline).
set -u
HARNEST="$(cd "$(dirname "$0")/.." && pwd)"
pass=0 fail=0
eq() { if [ "$2" = "$3" ]; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "  FAIL: $1 (want [$2], got [$3])"; fi; }
has() { case "$3" in *"$2"*) pass=$((pass + 1)) ;; *) fail=$((fail + 1)); echo "  FAIL: $1 (no [$2] in [$3])" ;; esac; }

for g in harnest-agents harnest-code harnest-consumer; do
  case " $(id -Gn) " in *" $g "*) ;; *) echo "test-agent-root-setup.sh: skipped: $(id -un) is not in $g (R18 setup)"; exit 0 ;; esac
done
for u in harnest-agent harnest-tester; do
  id "$u" >/dev/null 2>&1 || { echo "test-agent-root-setup.sh: skipped: no user $u (R18 setup)"; exit 0; }
done

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
T="$(cd "$T" && pwd -P)"
g() { git -c user.name=t -c user.email=t@t "$@"; }

# this checkout, as a repo with a local origin
mkdir "$T/h"
(cd "$HARNEST" && tar cf - --exclude ./logs --exclude ./.git --exclude ./.env .) | (cd "$T/h" && tar xf -)
g -C "$T/h" init -q -b main && g -C "$T/h" add -A && g -C "$T/h" commit -qm h
git clone -q --no-local --bare "$T/h" "$T/h.git"
git -C "$T/h" remote add origin "$T/h.git"
printf 'DW_TOKEN=x\n' > "$T/h/.env" && chmod 0600 "$T/h/.env"
printf '# bible\n' > "$T/h/qa-bible.md"

# don's dw clones under a temp HOME, each with a local origin
mkdir -p "$T/dw" && g -C "$T/dw" init -q -b develop && echo a > "$T/dw/a" && mkdir "$T/dw/ui" && echo '{}' > "$T/dw/ui/package-lock.json" && g -C "$T/dw" add -A && g -C "$T/dw" commit -qm a
git clone -q --no-local --bare "$T/dw" "$T/dw.git"
for n in dw-agent dw-agent-mini-ai; do
  git clone -q "$T/dw.git" "$T/home/src/dkackman/$n"
  mkdir "$T/home/src/dkackman/$n/venv" && printf 'home = %s\n' "$T/py/bin" > "$T/home/src/dkackman/$n/venv/pyvenv.cfg"
done
# a stub base python (its venv gets a python and a pip that log), a stub npm
mkdir -p "$T/py/bin"
cat > "$T/py/bin/python3" <<EOS
#!/bin/bash
# fake: python3 -m venv venv
[ "\$1 \$2" = "-m venv" ] || exit 1
mkdir -p "\$3/bin" && : > "\$3/bin/python" && chmod +x "\$3/bin/python"
printf '#!/bin/bash\\necho "pip \\$*" >> "$T/pip.log"\\n' > "\$3/bin/pip" && chmod +x "\$3/bin/pip"
EOS
chmod +x "$T/py/bin/python3"
# the mini-ai clone's base is a versioned Homebrew keg: python3.14, no python3
mkdir -p "$T/py314/bin" && cp "$T/py/bin/python3" "$T/py314/bin/python3.14"
printf 'home = %s\nversion = 3.14.7\n' "$T/py314/bin" > "$T/home/src/dkackman/dw-agent-mini-ai/venv/pyvenv.cfg"

mkdir -p "$T/sbin"
cat > "$T/sbin/npm" <<EOS
#!/bin/bash
# fake: npm ci --prefix <dir>
echo "npm \$*" >> "$T/npm.log"
mkdir -p "\$3/node_modules"
EOS
cat > "$T/sbin/stat" <<EOS
#!/bin/bash
# fake: an agent-made clone (a fake sudo git clone of that path) is owned by harnest-agent
if [ "\$1 \$2" = "-f %Su" ] && grep -F "git clone" "$T/sudo.log" 2>/dev/null | grep -q -- " \$3\$"; then echo harnest-agent; exit 0; fi
exec /usr/bin/stat "\$@"
EOS
# fake mv: logs; never touches a path outside the test tree (the newline test names one)
cat > "$T/sbin/mv" <<EOS
#!/bin/bash
echo "mv \$*" >> "$T/mv.log"
for a in "\$@"; do case "\$a" in -*) ;; "$T"/*) ;; *) exit 0 ;; esac; done
exec /bin/mv "\$@"
EOS
chmod +x "$T/sbin/npm" "$T/sbin/stat" "$T/sbin/mv"
cat > "$T/sbin/sudo" <<EOS
#!/bin/bash
# fake: sudo -n -u <user> -H <cmd...> runs <cmd> as this user, HOME=$T/agent-<user>
printf '%s\\n' "\$*" >> "$T/sudo.log"
while [ \$# -gt 0 ]; do case "\$1" in -n|-H) shift ;; -u) u="\$2"; shift 2 ;; *) break ;; esac; done
mkdir -p "$T/agent-\$u"
case "\$1" in */agent-exec) shift ;; esac
HOME="$T/agent-\$u" exec "\$@"
EOS
chmod +x "$T/sbin/sudo"

setup() { env HOME="$T/home" PATH="$T/sbin:$PATH" AGENT_ROOT="$T/root" "$T/h/scripts/agent-root-setup.sh"; }
setup > "$T/out" 2>&1
eq "setup: exits 0" 0 $?
cat "$T/out" | sed 's/^/    /' | grep -v "^    agent-root-setup: " || true
R="$T/root"
st() { stat -f '%Sg %Mp%Lp' "$1" 2>&1; }
eq "  root: harnest-agents 750" "harnest-agents 0750" "$(st "$R")"
eq "  bin/agent-exec: 755, the script" "harnest-agents 0755" "$(st "$R/bin/agent-exec")"
eq "  bin/route/gh is gh-route" "" "$(cmp "$T/h/scripts/gh-route" "$R/bin/route/gh" 2>&1)"
eq "  handoff: 750" "harnest-agents 0750" "$(st "$R/handoff")"
eq "  plugins: setgid 750" "harnest-agents 2750" "$(st "$R/plugins")"
eq "  clones: harnest-code setgid 750" "harnest-code 2750" "$(st "$R/clones")"
eq "  suite trees: setgid 750" "harnest-agents 2750" "$(st "$R/.harnest-worktrees")"
for n in dw-agent dw-agent-mini-ai; do
  eq "  clones/$n: cloned from don's clone's origin" "$T/dw.git" "$(git -C "$R/clones/$n" remote get-url origin 2>&1)"
  eq "  clones/$n: group read, setgid" "harnest-code 2750" "$(st "$R/clones/$n")"
  eq "  clones/$n: its files too" "harnest-code 0640" "$(st "$R/clones/$n/a")"
  eq "  clones/$n: no git metadata the group can write" "" "$(find "$R/clones/$n/.git" -perm -g+w | head -3)"
done
eq "  harnest: cloned from this checkout's origin" "$T/h.git" "$(git -C "$R/harnest" remote get-url origin 2>&1)"
eq "  harnest: group read, nothing for others" "harnest-agents 2750" "$(st "$R/harnest")"
eq "  harnest: no git metadata the group can write" "" "$(find "$R/harnest/.git" -perm -g+w | head -3)"
eq "  harnest/logs: the code roles only" "harnest-code 2750" "$(st "$R/harnest/logs")"
eq "  harnest/.env: copied, 600, not the group's" "staff 0600" "$(st "$R/harnest/.env")"
eq "  harnest/qa-bible.md: the tester's to edit" "harnest-consumer 0660" "$(st "$R/harnest/qa-bible.md")"
A="$T/agent-harnest-agent/.gitconfig"
eq "  agent: credential helper is the router" "$(printf '\n!%s auth git-credential' "$R/bin/route/gh")" \
  "$(HOME=/nonexistent git config -f "$A" --get-all credential.https://github.com.helper)"
eq "  agent: useHttpPath" "true" "$(git config -f "$A" credential.https://github.com.useHttpPath)"
for u in harnest-agent harnest-tester; do
  eq "  $u: AGENT_ROOT is a safe.directory" "$R/*" "$(git config -f "$T/agent-$u/.gitconfig" --get-all safe.directory)"
done

touch "$R/harnest/logs/loop.log" && chmod 0640 "$R/harnest/logs/loop.log"
setup > "$T/out2" 2>&1
eq "rerun: exits 0" 0 $?
eq "  adds no second safe.directory" "$R/*" "$(git config -f "$T/agent-harnest-tester/.gitconfig" --get-all safe.directory)"
eq "  nor a third helper" 2 "$(git config -f "$A" --get-all credential.https://github.com.helper | wc -l | tr -d ' ')"
eq "  and the bible's" "harnest-consumer 0660" "$(st "$R/harnest/qa-bible.md")"
eq "  leaves a log's group alone" "harnest-code 0640" "$(st "$R/harnest/logs/loop.log")"

rm -rf "$R/plugins" && ln -s "$T" "$R/plugins"
setup > "$T/out3" 2>&1
eq "a symlink in the layout is refused" 1 $?
has "  and named" "$R/plugins is a symlink" "$(cat "$T/out3")"

# --code-agent (stage 2): don's bare mirrors, the agent's own clones. A root
# first laid out the old way, so don's clones are there to be moved aside.
R2="$T/root2"
setup2() { env HOME="$T/home" PATH="$T/sbin:$PATH" AGENT_ROOT="$R2" "$T/h/scripts/agent-root-setup.sh" "$@"; }
setup2 > "$T/out4" 2>&1
eq "old-style root: exits 0" 0 $?
eq "  no mirror without the flag" "no" "$([ -e "$R2/mirror" ] && echo yes || echo no)"
: > "$T/sudo.log"
setup2 --code-agent > "$T/out5" 2>&1
eq "--code-agent: exits 0" 0 $?
sed 's/^/    /' "$T/out5" | grep -v "^    agent-root-setup: " || true
eq "  mirror dir: don's, 700" "$(id -gn) 0700" "$(st "$R2/mirror")"
eq "  clones: harnest-code setgid 770" "harnest-code 2770" "$(st "$R2/clones")"
for n in dw-agent dw-agent-mini-ai; do
  M="$R2/mirror/$n.git"
  eq "  mirror $n: bare" true "$(git -C "$M" rev-parse --is-bare-repository 2>&1)"
  eq "  mirror $n: remote branches under refs/remotes/origin" "$(git -C "$T/dw.git" rev-parse develop)" "$(git -C "$M" rev-parse --verify -q refs/remotes/origin/develop 2>&1)"
  eq "  mirror $n: no local branches" "" "$(git -C "$M" for-each-ref refs/heads)"
  eq "  mirror $n: origin is don's clone's origin" "$T/dw.git" "$(git -C "$M" remote get-url origin 2>&1)"
  eq "  don's old clone $n moved aside" "$T/dw.git" "$(git -C "$(echo "$R2"/clones.don-*)/$n" remote get-url origin 2>&1)"
  eq "  agent clone $n: cloned from the origin" "$T/dw.git" "$(git -C "$R2/clones/$n" remote get-url origin 2>&1)"
  eq "  agent clone $n: its venv" yes "$([ -x "$R2/clones/$n/venv/bin/python" ] && echo yes || echo no)"
  eq "  agent clone $n: node_modules" yes "$([ -d "$R2/clones/$n/ui/node_modules" ] && echo yes || echo no)"
done
aside="$(echo "$R2"/clones.don-*)"
eq "  clones.don-<date>: harnest-code 750" "harnest-code 0750" "$(st "$aside")"
eq "  aside date is today" "$R2/clones.don-$(date +%Y%m%d)" "$aside"
sl="$(cat "$T/sudo.log")"
for step in "git clone -q $T/dw.git $R2/clones/dw-agent" "-m venv venv" "install -q -e" "ci --prefix"; do
  has "  as harnest-agent through agent-exec: $step" "-u harnest-agent -H $R2/bin/agent-exec" "$(grep -F -- "$step" "$T/sudo.log")"
done
n1="$(grep -c "agent-exec" "$T/sudo.log")"
setup2 --code-agent > "$T/out6" 2>&1
eq "--code-agent rerun: exits 0" 0 $?
eq "  no new agent step" "$n1" "$(grep -c "agent-exec" "$T/sudo.log")"
eq "  nothing more moved aside" 2 "$(ls "$aside" | wc -l | tr -d ' ')"
# a stray of don's, with the same name already aside, is renamed -2: never overwritten
mkdir "$R2/clones/stray" "$aside/stray"
setup2 --code-agent > "$T/out7" 2>&1
eq "  stray: exits 0" 0 $?
eq "  stray: both kept" "stray stray-2" "$(ls "$aside" | grep stray | tr '\n' ' ' | sed 's/ $//')"
eq "  the agent's clones stayed" yes "$([ -d "$R2/clones/dw-agent/.git" ] && echo yes || echo no)"

# the agent can write clones/: an entry named "x<newline>Users" must not make don's mv
# act on "Users" (the script runs from /, so that is the real /Users; the fake mv above
# never touches it, and logs what it was asked)
evil="$(printf 'x\nUsers')"
mkdir "$R2/clones/x" "$R2/clones/$evil"
: > "$T/mv.log"
setup2 --code-agent > "$T/out7b" 2>&1
eq "newline-named entry: exits 0" 0 $?
eq "  mv was never asked for the path its second line names" "" "$(grep -F ' Users ' "$T/mv.log")"
eq "  nothing named Users aside" "" "$(ls "$aside" | grep Users)"
has "  and warns" "newline" "$(cat "$T/out7b")"
rmdir "$R2/clones/$evil"
rm -rf "$aside"/x*

# names are printed with %q: a control character cannot forge a line of the setup's output
esc="$(printf 'q\033[1mbold')"
mkdir "$R2/clones/$esc"
setup2 --code-agent > "$T/out7c" 2>&1
eq "escape-named entry: exits 0" 0 $?
eq "  the raw escape byte never reaches the output" "" "$(grep -c "$(printf '\033')" "$T/out7c" | grep -v '^0$')"
has "  the name is printed quoted" "moving" "$(cat "$T/out7c")"
rm -rf "$aside"/q*

# a plain run after --code-agent would chgrp/chmod the agent's clones as don: refused first
before="$(st "$R2/clones") $(ls "$R2/clones" | tr '\n' ' ')"
setup2 > "$T/out8" 2>&1
eq "plain run after --code-agent: refused" 1 $?
has "  and says to pass --code-agent" "--code-agent" "$(cat "$T/out8")"
eq "  the clones dir and its content unchanged" "$before" "$(st "$R2/clones") $(ls "$R2/clones" | tr '\n' ' ')"

# stage 5: with don's ~/src clones gone, a rerun and a root from nothing both work
mv "$T/home/src" "$T/src-gone"; cp "$T/py/bin/python3" "$T/sbin/python3.14"
rm -rf "$R2/clones/dw-agent"
setup2 --code-agent > "$T/out9" 2>&1
eq "no ~/src clones: a rerun exits 0" 0 $?
eq "  a lost agent clone comes back from the mirror's origin" "$T/dw.git" "$(git -C "$R2/clones/dw-agent" remote get-url origin 2>&1)"
R3="$T/root3"
git config -f "$T/home/.gitconfig" "url.$T/dw.git.insteadOf" https://github.com/dkackman/diffusers-workflow.git
cp "$T/home/.gitconfig" "$T/agent-harnest-agent/.gitconfig"
AGENT_ROOT="$R3" HOME="$T/home" PATH="$T/sbin:$PATH" "$T/h/scripts/agent-root-setup.sh" --code-agent > "$T/out10" 2>&1
eq "no clones and no mirror: exits 0" 0 $?
eq "  the mirror is of the profile's repo" "https://github.com/dkackman/diffusers-workflow.git" "$(git -C "$R3/mirror/dw-agent.git" config remote.origin.url 2>&1)"
has "  the venv from PATH's python" "venv for dw-agent from $T/sbin/python3.14" "$(cat "$T/out10")"

echo "test-agent-root-setup.sh: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
