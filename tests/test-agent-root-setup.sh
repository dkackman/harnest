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
mkdir -p "$T/dw" && g -C "$T/dw" init -q -b develop && echo a > "$T/dw/a" && g -C "$T/dw" add -A && g -C "$T/dw" commit -qm a
git clone -q --no-local --bare "$T/dw" "$T/dw.git"
for n in dw-agent dw-agent-mini-ai; do git clone -q "$T/dw.git" "$T/home/src/dkackman/$n"; done

mkdir -p "$T/sbin"
cat > "$T/sbin/sudo" <<EOS
#!/bin/bash
# fake: sudo -n -u <user> -H <cmd...> runs <cmd> as this user, HOME=$T/agent-<user>
printf '%s\\n' "\$*" >> "$T/sudo.log"
while [ \$# -gt 0 ]; do case "\$1" in -n|-H) shift ;; -u) u="\$2"; shift 2 ;; *) break ;; esac; done
mkdir -p "$T/agent-\$u"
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

echo "test-agent-root-setup.sh: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
