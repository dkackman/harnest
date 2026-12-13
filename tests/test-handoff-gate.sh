#!/usr/bin/env bash
# The implementer's hand-off gate (guard.py handoff_gate) on a fixture dw checkout: the
# UI's Playwright e2e (harnest#298), relative to the session's base commit like pytest, and
# the same gate on a push to develop, relative to the develop it lands on (R17 1b).
# npm and the venv's python are stubs: npm's e2e writes the JSON report Playwright would,
# failing the titles listed in the tree's own ui/e2e-fails, so base and HEAD differ by
# what each commit holds. No browser, no server.
. "$(dirname "$0")/lib.sh"
guard="$HARNEST/agent-settings/hooks/guard.py"
stub_gh 'exit 1'
g() { git -C "$1" -c user.name=t -c user.email=t@t "${@:2}" >/dev/null 2>&1; }

# --- stubs: npm (logs each call to $NPM_LOG) and the venv python (pytest: nothing fails)
mkdir -p "$T/bin"
cat > "$T/bin/npm" <<'EOF'
#!/bin/bash
# npm run --silent <script> [-- --reporter=json]
script="$3"
echo "$script $(basename "$(dirname "$PWD")")" >> "$NPM_LOG"
case "$script" in
  check|lint|test|build) [ -e "BREAK_$script" ] && { echo "$script broke"; exit 1; }; exit 0 ;;
  e2e)
    [ -e e2e-noreport ] && { echo "Error: no Chromium"; exit 1; }
    python3 - "$PLAYWRIGHT_JSON_OUTPUT_FILE" <<'PY'
import json, os, sys
fails = [l.strip() for l in open("e2e-fails")] if os.path.exists("e2e-fails") else []
fails = [f for f in fails if f]
specs = [{"title": t, "tests": [{"status": "unexpected" if t in fails else "expected"}]}
         for t in ["opens the editor", "saves a workflow", "shows the event log"] + fails]
seen, uniq = set(), []
for s in specs:
    if s["title"] not in seen:
        seen.add(s["title"]); uniq.append(s)
doc = {"suites": [{"title": "journeys.spec.ts", "specs": [], "suites": [{"title": "editor", "specs": uniq}]}]}
json.dump(doc, open(sys.argv[1], "w"))
sys.exit(1 if fails else 0)
PY
    ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$T/bin/npm"
export PATH="$T/bin:$PATH" NPM_LOG="$T/npm.log"

# --- the fixture: origin + a clone, base commit with a ui/ that has e2e
git init -q --bare -b develop "$T/origin.git"
s="$T/seed"
mkdir -p "$s/ui" "$s/dw"
echo "export default {}" > "$s/ui/playwright.config.ts"
echo '{}' > "$s/ui/package.json"
echo a > "$s/ui/app.ts"; echo a > "$s/dw/x.txt"
printf 'venv/\nui/node_modules/\n' > "$s/.gitignore"
git init -q -b develop "$s"; g "$s" add -A; g "$s" commit -m base
g "$s" remote add origin "$T/origin.git"; g "$s" push origin develop
w="$T/work"
git clone -q -b develop "$T/origin.git" "$w"
mkdir -p "$w/venv/bin" "$w/ui/node_modules"
# the venv python: pytest logs "pytest <tree dir>" to $PY_LOG and fails the ids listed in the
# tree's own pytest-fails; ruff passes
cat > "$w/venv/bin/python" <<'EOF'
#!/bin/bash
[ "$1 $2" = "-m pytest" ] || exit 0
echo "pytest $(basename "$PWD")" >> "$PY_LOG"
[ -s pytest-fails ] || exit 0
sed 's/^/FAILED /' pytest-fails; exit 1
EOF
chmod +x "$w/venv/bin/python"; export PY_LOG="$T/py.log"
base="$(git -C "$w" rev-parse HEAD)"
gitdir="$(git -C "$w" rev-parse --absolute-git-dir)"

# change <branch> <file> <content>: a commit on a branch off the base
change() { g "$w" checkout -q -B "$1" "$base"; mkdir -p "$(dirname "$w/$2")"; printf '%s\n' "$3" > "$w/$2"; g "$w" add -A; g "$w" commit -m "$1"; }
# hand <expect> <what>: the hand-off, from the checkout's HEAD; its stderr in $err
hand() {
  : > "$NPM_LOG"
  err="$(jq -n --arg d "$w" '{tool_name: "Bash", tool_input: {command: "gh issue edit 5 --remove-label owner:implementer --add-label owner:tester --add-label status:fixed-pending-verify"}, cwd: $d}' \
    | HARNEST_BASE_COMMIT="$base" python3 "$guard" implementer 2>&1 >/dev/null)"
  eq "hand-off: $2" "$1" $?
}
calls() { grep -c "^$1 $2\$" "$NPM_LOG"; }

change ui-pass ui/app.ts b
hand 0 "a ui/ change whose e2e passes"
eq "  HEAD is built and run once" "1 1" "$(calls build work) $(calls e2e work)"
eq "  a green HEAD needs no base run" 0 "$(calls e2e harnest-base-tree)"
hand 0 "the same tree again: stamped, nothing rerun"
eq "  no npm call" 0 "$(wc -l < "$NPM_LOG" | tr -d ' ')"

change ui-break ui/e2e-fails "saves a workflow"
hand 2 "a ui/ change that breaks an e2e test"
has "  names the test" "journeys.spec.ts > editor > saves a workflow" "$err"
has "  says it passes on the base" "pass on ${base:0:10}" "$err"
eq "  a failing HEAD runs the base once" "1 1" "$(calls build harnest-base-tree) $(calls e2e harnest-base-tree)"
ok "  the base's failures are kept per base commit" test -f "$gitdir/harnest-base-e2e-$base"
ok "  the base worktree is gone" test ! -e "$gitdir/harnest-base-tree"
change ui-break2 ui/e2e-fails "opens the editor"
hand 2 "another failing HEAD on the same base"
eq "  the base is not rerun (kept)" 0 "$(calls e2e harnest-base-tree)"

change dw-only dw/x.txt b
hand 0 "no ui/ change: no e2e"
eq "  no build or e2e" 0 "$(grep -c 'build\|e2e' "$NPM_LOG")"

change ui-noreport ui/e2e-noreport x
hand 2 "HEAD cannot run e2e where the base could"
has "  says it ran on the base" "ran on ${base:0:10} but not on HEAD" "$err"

change ui-build ui/BREAK_build x
hand 2 "HEAD's build fails"
has "  names the build" "npm run build" "$err"

# a base that already fails a test: the same failure on HEAD is not this work's
g "$s" checkout -q develop; printf 'shows the event log\n' > "$s/ui/e2e-fails"; g "$s" add -A; g "$s" commit -m "red develop"
g "$s" push origin develop; g "$w" fetch -q origin
base="$(git -C "$w" rev-parse origin/develop)"
change red-same ui/app.ts c
hand 0 "the base's own failure, still failing on HEAD"
change red-new ui/app.ts d
printf 'shows the event log\nopens the editor\n' > "$w/ui/e2e-fails"; g "$w" commit -am more
hand 2 "a new failure on a red base"
has "  names only the new one" "editor > opens the editor" "$err"
case "$err" in *"shows the event log"*) _report 1 "  not the base's" ;; *) _report 0 "  not the base's" ;; esac

# a base that cannot run e2e at all (no Chromium there): skipped, as the checks skip
g "$s" rm -q ui/e2e-fails; echo x > "$s/ui/e2e-noreport"; g "$s" add -A; g "$s" commit -m "no browser"
g "$s" push origin develop; g "$w" fetch -q origin
base="$(git -C "$w" rev-parse origin/develop)"
change unrunnable ui/app.ts e
hand 0 "a base that cannot run e2e: skipped"
eq "  kept as unrunnable" UNRUNNABLE "$(cat "$gitdir/harnest-base-e2e-$base")"

# two hand-offs on one box take turns on the port lock
g "$s" rm -q ui/e2e-noreport; g "$s" commit -m "browser back"; g "$s" push origin develop; g "$w" fetch -q origin
base="$(git -C "$w" rev-parse origin/develop)"
change locked ui/app.ts f
python3 -c 'import fcntl, sys, time; f = open(sys.argv[2], "a"); fcntl.flock(f, fcntl.LOCK_EX); open(sys.argv[1], "w").close(); time.sleep(3)' "$T/held" "$HARNEST_E2E_LOCK" &
holder=$!
for _ in $(seq 1 50); do [ -e "$T/held" ] && break; python3 -c 'import time; time.sleep(0.1)'; done
t0=$(date +%s)
hand 0 "waits for another hand-off's e2e to finish"
ok "  it waited" test $(( $(date +%s) - t0 )) -ge 2
wait "$holder" 2>/dev/null
# --- the gate on the push to develop (R17 1b): the tree that lands, against origin/develop
start="$base"  # the session's start: HARNEST_BASE_COMMIT
# push <expect> <what> <command> [cwd]: an implementer push; its stderr in $err
push() {
  : > "$PY_LOG"
  err="$(jq -n --arg c "$3" --arg d "${4:-$w}" '{tool_name: "Bash", tool_input: {command: $c}, cwd: $d}' \
    | HARNEST_BASE_COMMIT="$start" HARNEST_DEVELOP_REMOTE="${remote-$T/origin.git}" python3 "$guard" implementer 2>&1 >/dev/null)"
  eq "push: $2" "$1" $?
}
pyruns() { grep -c "^pytest $1\$" "$PY_LOG"; }
change red-test tests/test_new.py "def test_it(): assert 0"
printf 'tests/test_new.py::test_it\n' > "$w/pytest-fails"; g "$w" add -A; g "$w" commit -m "red test"
push 2 "a commit that adds a failing test" 'git push origin HEAD:develop'
has "  names the test" "tests/test_new.py::test_it" "$err"
has "  says nothing landed" "Nothing landed" "$err"
push 2 "  the same tree again: refused again" 'git push origin HEAD:develop'
g "$w" checkout -q -B develop red-test
push 2 "git push (on develop)" 'git push'
push 2 "git push origin develop" 'git push origin develop'
push 2 "git push origin HEAD:refs/heads/develop" 'git push origin HEAD:refs/heads/develop'
push 2 "git push origin +HEAD:refs/heads/develop" 'git push origin +HEAD:refs/heads/develop'
has "  (a force push, refused before any gate)" "force" "$err"
push 2 "git -C <tree> push origin develop" "git -C $w push origin develop" "$T"
push 0 "a push of another branch: no gate" 'git push origin red-test'
eq "  no pytest run" 0 "$(wc -l < "$PY_LOG" | tr -d ' ')"
# the ref pushed is what is gated, not the working tree
change green-head dw/x.txt green
push 2 "a red ref pushed from a green HEAD" 'git push origin red-test:develop'
has "  names the test" "tests/test_new.py::test_it" "$err"
eq "  run in a tree of the ref, gone after" "1 0" "$(pyruns harnest-ref-tree) $(test -e "$gitdir/harnest-ref-tree" && echo 1 || echo 0)"
g "$w" checkout -q red-test
push 0 "a green ref pushed from a red HEAD" 'git push origin green-head:develop'
g "$w" checkout -q -B fixed red-test; g "$w" rm -q pytest-fails; g "$w" commit -m fixed
push 0 "the push after fixing the test" 'git push origin HEAD:develop'
# code slots gate their pushes one at a time (guard.py push_lock): a push waits for the turn
plock="$(git -C "$w" rev-parse --path-format=absolute --git-common-dir)/harnest-push.lock"
held() { python3 -c 'import fcntl, sys
f = open(sys.argv[1], "a")
try:
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(0)
sys.exit(1)' "$plock"; }
python3 -c 'import fcntl, sys, time; f = open(sys.argv[2], "a"); fcntl.flock(f, fcntl.LOCK_EX); open(sys.argv[1], "w").close(); time.sleep(3)' "$T/pheld" "$plock" &
holder=$!
for _ in $(seq 1 50); do [ -e "$T/pheld" ] && break; python3 -c 'import time; time.sleep(0.1)'; done
t0=$(date +%s)
push 0 "a push while another slot holds the turn: waits, then gates" 'git push origin HEAD:develop'
ok "  it waited" test $(( $(date +%s) - t0 )) -ge 2
wait "$holder" 2>/dev/null
# a passing gate keeps the turn past the hook until develop shows the push (here it never does)
t0=$(date +%s)
HARNEST_PUSH_HOLD_SECS=4 push 0 "a passing push keeps the turn for its push" 'git push origin HEAD:develop'
ok "  the hook itself returned at once" test $(( $(date +%s) - t0 )) -lt 4
ok "  the turn is still held after the hook" held
for _ in $(seq 1 80); do held || break; python3 -c 'import time; time.sleep(0.1)'; done
fails "  and let go when the hold ran out" held
# a refused gate lets go at once
printf 'tests/test_new.py::test_it\n' > "$w/pytest-fails"; g "$w" add -A; g "$w" commit -m "red again"
HARNEST_PUSH_HOLD_SECS=4 push 2 "a refused push" 'git push origin HEAD:develop'
fails "  holds no turn" held
g "$w" reset -q --hard HEAD~1
echo dirty >> "$w/dw/x.txt"
push 2 "HEAD with uncommitted changes" 'git push origin HEAD:develop'
g "$w" checkout -q -- dw/x.txt

# the gate checks the commit as the line starts: a push to develop is alone on its line, or
# an earlier segment (a merge, commit, reset, cd, checkout) would change what it pushes
push 2 "merge && push develop" 'git merge origin/develop && git push origin HEAD:develop'
has "  says to run the push as its own command" "its own command" "$err"
push 2 "commit && push develop" 'git commit -am x && git push origin HEAD:develop'
push 2 "reset; push develop" 'git reset --hard red-test; git push origin HEAD:develop'
push 2 "cd && push develop" "cd $w && git push origin HEAD:develop"
push 2 "checkout develop && bare push (HEAD is not develop yet)" 'git checkout develop && git push'
push 2 "push develop | tail" 'git push origin HEAD:develop 2>&1 | tail -3'
push 2 "a newline before the push" "git status
git push origin HEAD:develop"
push 2 "push develop || something" 'git push origin develop || true'
push 2 "a subshell that moves first" '(git reset --hard red-test; git push origin develop)'
push 0 "the same push alone: gated as before" 'git push origin HEAD:develop'
push 0 "a chained push of another branch is unaffected" 'git commit -am x && git push origin fixed'
push 0 "a chained line with no push is unaffected" 'git status && git log -1'
# what the push rule can't see: every branch, or a glob of them
push 2 "git push --all" 'git push --all origin'
push 2 "git push --branches" 'git push --branches origin'
push 2 "a glob refspec" "git push origin 'refs/heads/*:refs/heads/*'"
# round 2: git options, config and GIT_* env that would change what a push sends or where
push 2 "-c remote.origin.push from a feature branch" 'git -c remote.origin.push=HEAD:refs/heads/develop push origin'
has "  says to run a plain git push" "plain" "$err"
push 2 "--git-dir before push" "git --git-dir=$w/.git push origin fixed:develop"
push 2 "a GIT_DIR prefix (the gate would read the hook's checkout)" "GIT_DIR=$w/.git git push origin fixed:develop" "$T"
has "  names GIT_*" "GIT_" "$err"
for kv in 'remote.origin.push +HEAD:refs/heads/develop' "remote.origin.pushurl $T/other.git" 'remote.origin.mirror true' \
  "url.$T/other.git.pushInsteadOf $T/origin.git" "url.$T/other.git.insteadOf $T/origin.git"; do
  k="${kv%% *}"; g "$w" config "$k" "${kv#* }"
  push 2 "config $k: a bare push from a feature branch refused" 'git push origin'
  has "  names the key" "$(printf '%s' "${k##*.}" | tr A-Z a-z)" "$err"
  push 2 "  and a named one" 'git push origin fixed'
  g "$w" config --unset "$k"
done
push 0 "config clean again: a push of another branch" 'git push origin fixed'
# round 3, H1: an alias set in the checkout is resolved, its expansion judged as the push it is
g "$w" config alias.p push
push 2 "an alias to push, to develop: gated" 'git p origin red-test:develop'
has "  names the test" "tests/test_new.py::test_it" "$err"
push 2 "an alias to push, force to master" 'git p --force origin master'
push 0 "an alias to push, another branch" 'git p origin fixed'
g "$w" config alias.q '-c remote.origin.push=HEAD:refs/heads/develop push'
push 2 "an alias carrying -c before push" 'git q origin'
g "$w" config alias.s '!git push origin red-test:develop'
push 2 "a shell alias" 'git s'
has "  says to run the command directly" "directly" "$err"
g "$w" config --remove-section alias
# H3: HOME swaps the global config git reads; the push-time config check reads the hook's
push 2 "HOME= on the push line" "HOME=$T/home2 git push origin fixed:develop"
push 2 "XDG_CONFIG_HOME= on the push line" "XDG_CONFIG_HOME=$T/home2 git push origin fixed"
# H4: a bare push's real destination (upstream/tracking: the branch's upstream) is resolved
g "$w" checkout -q -B feat red-test; g "$w" branch -q -u origin/develop
for pd in upstream tracking; do
  g "$w" config push.default "$pd"
  push 2 "push.default=$pd, upstream develop: a bare git push is gated" 'git push'
  has "  names the test" "tests/test_new.py::test_it" "$err"
done
push 2 "  git push origin" 'git push origin'
push 2 "  git push origin HEAD" 'git push origin HEAD'
push 2 "  git push origin feat (feat@{push} is develop)" 'git push origin feat'
g "$w" config --unset push.default
g "$w" push -q origin fixed; g "$w" checkout -q fixed; g "$w" branch -q -u origin/fixed
push 0 "a bare push from a branch whose upstream is origin/fixed" 'git push'
eq "  no pytest run" 0 "$(wc -l < "$PY_LOG" | tr -d ' ')"
push 0 "  git push origin fixed" 'git push origin fixed'
# a fast-forward alone on its line is still gated, and passes when green
echo ff > "$w/dw/ff.txt"; g "$w" add -A; g "$w" commit -m ff
push 0 "a green fast-forward, alone: gated and allowed" 'git push origin HEAD:develop'
eq "  its tree was run" 1 "$(pyruns work)"

# a failure already on origin/develop (Don's push) is not this session's: the base is the tip
g "$s" checkout -q develop; printf 'tests/test_old.py::test_red\n' > "$s/pytest-fails"; g "$s" add -A; g "$s" commit -m "red develop"
g "$s" push origin develop; g "$w" fetch -q origin
base="$(git -C "$w" rev-parse origin/develop)"
change on-red dw/x.txt red-base
push 0 "a failure already on origin/develop, still in HEAD" 'git push origin HEAD:develop'
eq "  the develop tip's base run, then HEAD's" "1 1" "$(pyruns harnest-base-tree) $(pyruns work)"
ok "  the base's failures kept in the common git dir" test -f "$gitdir/harnest-base-failures-$base"
: > "$PY_LOG"
hand 0 "the label gate on the pushed tree (base: the session's start)"
eq "  free: the tree passed on a develop holding that start" 0 "$(wc -l < "$PY_LOG" | tr -d ' ')"

# worktrees of the checkout share the base run: one per develop head, not per session
g "$s" checkout -q develop; echo n > "$s/dw/n.txt"; g "$s" add -A; g "$s" commit -m "newer develop"
g "$s" push origin develop; g "$w" fetch -q origin
base="$(git -C "$w" rev-parse origin/develop)"
for t in wt1 wt2; do
  g "$w" worktree add -q -b "$t" "$T/$t" origin/develop
  ln -s "$w/venv" "$T/$t/venv"
  echo "$t" > "$T/$t/dw/$t.txt"; g "$T/$t" add -A; g "$T/$t" commit -m "$t"
done
push 0 "from worktree 1" 'git push origin HEAD:develop' "$T/wt1"
eq "  the base run, then the worktree's" "1 1" "$(pyruns harnest-base-tree) $(pyruns wt1)"
push 0 "from worktree 2, same origin/develop" 'git push origin HEAD:develop' "$T/wt2"
eq "  no second base run" "0 1" "$(pyruns harnest-base-tree) $(pyruns wt2)"
ok "  the cache is in the common git dir" test -f "$gitdir/harnest-base-failures-$base"
# a passing push keeps its own run as the base of the develop it makes: the next push,
# merged onto it, runs only its own tree
pushed="$(git -C "$T/wt1" rev-parse HEAD)"
ok "  worktree 1's run kept as its commit's base" test -f "$gitdir/harnest-base-failures-$pushed"
g "$T/wt1" push -q origin HEAD:develop; g "$T/wt2" fetch -q origin; g "$T/wt2" merge -q --no-edit origin/develop
push 0 "from worktree 2, after worktree 1 landed" 'git push origin HEAD:develop' "$T/wt2"
eq "  no base run: worktree 1's push ran it" "0 1" "$(pyruns harnest-base-tree) $(pyruns wt2)"
g "$T/origin.git" update-ref refs/heads/develop "$base"; g "$w" fetch -q origin  # develop as the checks below expect

# a push that does not descend from the develop tip (no merge of it) is refused, never left to git
# (a forced refspec in config would land it), and stamps nothing that frees the label gate
start2="$(git -C "$w" rev-parse origin/develop)"
change nonff dw/x.txt nonff
printf 'tests/test_old.py::test_red\ntests/test_x.py::test_x\n' > "$w/pytest-fails"; g "$w" add -A; g "$w" commit -m "breaks x"
g "$s" checkout -q develop; printf 'tests/test_old.py::test_red\ntests/test_x.py::test_x\n' > "$s/pytest-fails"; g "$s" add -A; g "$s" commit -m "x red on develop"
g "$s" push origin develop; g "$w" fetch -q origin
push 2 "a non-fast-forward push: refused, not left to git (config can force it)" 'git push origin HEAD:develop'
has "  says to merge origin/develop" "not a fast-forward of develop" "$err"
has "  carries git's refusal marker (harness/landing.py counts it)" "! [rejected] HEAD -> develop (non-fast-forward)" "$err"
eq "  no pytest run" 0 "$(wc -l < "$PY_LOG" | tr -d ' ')"
has "  names develop's tip" "lacks develop's tip" "$err"
keep="$start"; start="$(git -C "$T/origin.git" rev-parse develop)"
remote="" push 2 "  the same against the fallback base (no develop URL)" 'git push origin HEAD:develop'
has "  names the gate's base, not develop's tip" "lacks the gate's base" "$err"
start="$keep"
: > "$PY_LOG"; base="$start2"
hand 2 "the label gate after it: x is new relative to the session's start"
has "  names the test" "tests/test_x.py::test_x" "$err"
# a stamp whose base the tree's commit lacks frees nothing
tip="$(git -C "$w" rev-parse origin/develop)"
echo "$(git -C "$w" rev-parse 'HEAD^{tree}') $tip" > "$gitdir/harnest-handoff-ok"
hand 2 "a stamp against a base this commit does not contain"

# the base is the remote's develop, not the checkout's origin/develop, which the session can move
base="$tip"; change moved dw/x.txt moved
printf 'tests/test_old.py::test_red\ntests/test_x.py::test_x\ntests/test_m.py::test_m\n' > "$w/pytest-fails"; g "$w" add -A; g "$w" commit -m "breaks m"
g "$w" update-ref refs/remotes/origin/develop HEAD
g "$w" config remote.origin.fetch '+refs/heads/none:refs/remotes/origin/none'  # so no fetch puts it back
push 2 "local origin/develop moved onto the failing commit: still refused" 'git push origin HEAD:develop'
has "  names the test" "tests/test_m.py::test_m" "$err"
remote="" push 2 "HARNEST_DEVELOP_REMOTE unset: the session's start, said on stderr" 'git push origin HEAD:develop'
has "  names the fallback" "HARNEST_DEVELOP_REMOTE" "$err"
remote="$T/nowhere.git" push 2 "ls-remote fails: the same fallback" 'git push origin HEAD:develop'
has "  names the fallback" "HARNEST_BASE_COMMIT" "$err"
g "$w" config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
g "$w" update-ref refs/remotes/origin/develop "$tip"
base="$start"

# origin/develop unreadable (no fetch yet, offline): never a guess. End to end the arch gate,
# which fetches first, refuses the push; the push gate's own fallback, called on its own, is
# the session's start, and says so.
g "$w" remote set-url origin "$T/offline.git"; g "$w" update-ref -d refs/remotes/origin/develop
base="$start"; change no-origin dw/x.txt no-origin  # off the start: develop's later red test is not in it
push 2 "no origin/develop, offline: refused (the arch gate fails closed)" 'git push origin HEAD:develop'
has "  says the baseline can't be read" "baseline could not be read" "$err"
# gate <cwd>: handoff_gate(cwd, base=develop_tip(cwd), push=True), guard.py loaded without main()
gate() {
  : > "$PY_LOG"
  err="$(HARNEST_BASE_COMMIT="$start" python3 - "$guard" "$1" 2>&1 >/dev/null <<'PY'
import sys
path, cwd = sys.argv[1], sys.argv[2]
src = open(path).read().rsplit("\ntry:\n    main()", 1)[0]
ns = {"__file__": path, "__name__": "guard"}
exec(compile(src, path, "exec"), ns)
ns["handoff_gate"](cwd, base=ns["develop_tip"](cwd), push=True)
PY
)"
}
gate "$w"
eq "push gate, no origin/develop: a clean push passes" 0 $?
has "  names the fallback" "HARNEST_BASE_COMMIT" "$err"
eq "  HEAD run against the start's kept failures" "0 1" "$(pyruns harnest-base-tree) $(pyruns work)"
printf 'tests/test_new.py::test_it\n' > "$w/pytest-fails"; g "$w" add -A; g "$w" commit -m red
gate "$w"
eq "push gate, no origin/develop: a red push still refused" 2 $?
has "  says nothing landed" "Nothing landed" "$err"
# the tip is read from the URL as given: no global config (url.*.insteadOf) redirects ls-remote
git init -q --bare -b develop "$T/fake.git"; g "$w" push -q "$T/fake.git" HEAD:refs/heads/develop
mkdir -p "$T/home"; printf '[url "%s"]\n\tinsteadOf = %s\n' "$T/fake.git" "$T/origin.git" > "$T/home/.gitconfig"
got="$(HOME="$T/home" XDG_CONFIG_HOME="$T/home" HARNEST_DEVELOP_REMOTE="$T/origin.git" python3 - "$guard" <<'PY' 2>/dev/null
import sys
path = sys.argv[1]
src = open(path).read().rsplit("\ntry:\n    main()", 1)[0]
ns = {"__file__": path, "__name__": "guard"}
exec(compile(src, path, "exec"), ns)
print(ns["develop_tip"]("/"))
PY
)"
eq "develop_tip ignores a global insteadOf" "$(git -C "$T/origin.git" rev-parse develop)" "$got"
finish
