#!/usr/bin/env bash
# agent-settings/hooks/guard.py as a table: role, session kind, command,
# and whether the guard lets it through (0) or refuses it (2). Every rule
# in the guard's docstring has a row. The hand-off gate is not here: it
# needs a checkout with a test suite.
. "$(dirname "$0")/lib.sh"
guard="$HARNEST/agent-settings/hooks/guard.py"
# gd <role>: `python3 "$guard" <role>` with this shell's stdin, cwd and environment, run by
# tests/guard-runner.py: one child per call, forked from a process that has already loaded
# the guard (2,000+ rows at ~65 ms of start-up each was most of this file's time).
mkfifo "$T/gq" "$T/gr"; mkdir "$T/gd"
python3 "$HARNEST/tests/guard-runner.py" "$guard" "$T/gq" "$T/gr" "$T/gd" &
exec 7>"$T/gq" 8<"$T/gr"
gd() {
  local rc
  cat > "$T/gd/stdin"; env -0 > "$T/gd/env"; printf '%s' "$PWD" > "$T/gd/cwd"; printf '%s\n' "$@" > "$T/gd/argv"
  local seq got
  seq="$RANDOM$RANDOM$RANDOM"  # gd runs in a pipeline subshell: a counter would not persist
  echo "$seq" >&7; read -r got rc <&8
  [ "$got" = "$seq" ] || { echo "gd: answer for call $got, not $seq: runner out of step" >&2; rc=98; }
  [ -s "$T/gd/stdout" ] && cat "$T/gd/stdout"
  [ -s "$T/gd/stderr" ] && cat "$T/gd/stderr" >&2
  return "${rc:-99}"
}
# genv K=V... gd <role>: what `env K=V... python3 "$guard"` was (env cannot run a function).
# Run as a pipeline's last command, so the exports stay in its subshell.
genv() { while [[ "$1" == *=* ]]; do export "$1"; shift; done; "$@"; }
mcp_transcript="$T/with-mcp.jsonl"
printf '%s\n' '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"mcp__dw__get_job"}]}}' > "$mcp_transcript"
# The needs-approval rule asks GitHub whether owner:don is on the issue:
# #7 has it, #8 doesn't.
# The owner rule asks how many owner labels an issue has: #9 has none.
stub_gh 'case "$*" in *"view 7"*) echo true ;; *"view 8"*) echo false ;; *"view 9"*) echo 0 ;; *) exit 1 ;; esac'

# row <expect> <role> <kind> <transcript> <command>
row() {
  local want="$1" role="$2" kind="$3" tr="$4" cmd="$5" rc
  jq -n --arg c "$cmd" --arg t "$tr" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: $t, cwd: "/tmp"}' \
    | HARNEST_SESSION_KIND="$kind" gd "$role" >/dev/null 2>&1
  rc=$?
  eq "$role${kind:+/$kind}: $cmd" "$want" "$rc"
}
none=/nonexistent
# py0 <role>: what a line running python gets: refused for a consumer, whose one python is the
# contract runner (R6), so the lexer rows below that use python as an example expect 2 there
py0() { if [ "$1" = consumer ]; then echo 2; else echo 0; fi; }
# rowr: a consumer call whose cwd is the harness root (./scripts/... resolves against it)
rowr() {
  local want="$1" cmd="$2" rc cwd="${3:-$HARNEST}"
  jq -n --arg c "$cmd" --arg d "$cwd" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: "/nonexistent", cwd: $d}' \
    | gd consumer >/dev/null 2>&1
  rc=$?
  eq "consumer@root: $cmd" "$want" "$rc"
}
# every role: approval is Don's
for r in implementer lead consumer curator reviewer; do
  row 2 $r "" $none 'gh issue edit 5 --add-label status:plan-approved'
  row 2 $r "" $none 'gh issue edit 5 --add-label release-blocker'
  row 2 $r "" $none 'gh issue edit 5 --add-label bug,release'
  row 2 $r "" $none 'gh issue edit 5 --remove-label release-blocker'
  row 2 $r "" $none 'gh issue edit 5 --remove-label bug,release'
  row 0 $r "" $none 'gh issue edit 5 --repo dkackman/diffusers-workflow --remove-label status:plan-approved'
  row 0 $r "" $none 'gh issue edit 5 --remove-label status:plan-approved'
  row 2 $r "" $none 'gh issue edit 5 --repo dkackman/diffusers-workflow --remove-label status:plan-approved,owner:lead'
  row 2 $r "" $none 'gh issue edit 5 --body x --repo dkackman/diffusers-workflow --remove-label status:plan-approved'
  row 2 $r "" $none 'gh issue edit 5 6 --repo dkackman/diffusers-workflow --remove-label status:plan-approved'
  row 2 $r "" $none 'gh issue edit 5 --title x --remove-label status:plan-approved'
  row 2 $r "" $none 'gh issue comment 5 --body "<!-- harnest:release-gate ci abc pass -->"'
  row 2 $r "" $none 'gh issue comment 5 --body "<!-- harnest:release-waive 474 -->"'
  row 2 $r "" $none 'gh issue create --title "SE-F001 fails" --label owner:implementer,regression,security'
  row 2 $r "" $none 'gh issue edit 5 --add-label security'
  row 2 $r "" $none 'gh issue create --title x --label feature,owner:lead,status:plan-approved'
  row 2 $r "" $none 'gh issue create --title x --label release'
  row 2 $r "" $none 'gh issue create --title x -l bug,release-blocker'
  # a tester bench proposal is approved by Don's label (harnest#438)
  row 2 $r "" $none 'gh issue edit 5 --add-label bench-approved'
  row 2 $r "" $none 'gh issue create --title x -l harness,bench-approved'
  row 0 $r "" $none 'gh issue edit 5 --remove-label bench-approved'
  # a label can be made or renamed into an approval label: label writes are Don's
  row 2 $r "" $none 'gh label create bench-approved -R dkackman/harnest'
  row 2 $r "" $none 'gh label edit foo --name bench-approved'
  row 2 $r "" $none 'gh -R dkackman/harnest label edit foo --name release'
  row 2 $r "" $none 'echo x && gh label delete x --yes'
  row 2 $r "" $none 'gh label delete x --yes'
  row 2 $r "" $none 'gh label clone o/r'
  row 0 $r "" $none 'gh label list --repo o/r'
  # an alias can wrap a label edit the guard never sees expanded
  row 2 $r "" $none 'gh alias set ba "issue edit --add-label bench-approved"'
  row 2 $r "" $none 'gh alias import aliases.yml'
  row 2 $r "" $none 'gh alias delete ba'
  row 2 $r "" $none 'gh -R o/r alias set x "issue list"'
  row 0 $r "" $none 'gh alias list'
  # an alias or extension written straight into gh's config/data dir (harnest#453)
  row 2 $r "" $none 'gh ba 5'
  row 2 $r "" $none 'gh co 12'
  row 2 $r "" $none 'gh -R o/r approve 5'
  row 2 $r "" $none 'echo x && gh bench-ok 5'
  row 0 $r "" $none 'gh --version'
  row 0 $r "" $none 'gh help issue'
  row 0 $r "" $none 'gh -R o/r issue view 5'
  row 0 $r "" $none 'gh api repos/o/r/issues/5'
  row 2 $r "" $none 'gh extension install o/gh-approve'
  row 2 $r "" $none 'gh ext exec approve'
  row 2 $r "" $none 'gh extensions upgrade --all'
  row 2 $r "" $none 'gh extension create approve'
  row 0 $r "" $none 'gh extension list'
  row 0 $r "" $none 'gh ext search approve'
  row 2 $r "" $none 'printf "aliases:\n  ba: issue edit\n" >> ~/.config/gh/config.yml'
  row 2 $r "" $none 'cat $HOME/.config/gh/hosts.yml'
  row 2 $r "" $none 'cd ~/.config && cp /tmp/c gh/config.yml'
  row 2 $r "" $none 'git clone https://github.com/o/gh-ba ~/.local/share/gh/extensions/gh-ba'
  row 2 $r "" $none 'GH_CONFIG_DIR=/tmp/g gh issue list'
  row 2 $r "" $none 'export GH_CONFIG_DIR=/tmp/g; gh issue list'
  row 2 $r "" $none 'env GH_CONFIG_DIR=/tmp/g gh issue list'
  row 2 $r "" $none 'XDG_CONFIG_HOME=/tmp/x gh issue list'
  row 2 $r "" $none 'HOME=/tmp/h gh issue view 5'
  row 2 $r "" $none 'export XDG_DATA_HOME=/tmp/d && gh issue view 5'
  row 0 $r "" $none 'grep -n GH_CONFIG_DIR harness/tester_bench_session.py'
  # a message's inline text may name them: it runs nothing
  row 0 $r "" $none 'gh issue comment 5 --body "ran env -u CODEX_HOME HOME=/tmp/h dw setup --yes"'
  row 0 $r "" $none 'git commit -m "guard: refuse ~/.config/gh writes and GH_CONFIG_DIR=x"'
  row 0 $r "" $none 'gh issue create --title "x" --body "set GH_CONFIG_DIR=/x and ~/.local/share/gh"'
  row 2 $r "" $none 'gh issue comment 5 --body x; HOME=/tmp gh issue view 5'
  row 2 $r "" $none 'cat ~/.config/"gh"/hosts.yml'
  row 2 $r "" $none 'gh issue create --title x --label status:verified'
  row 2 $r "" $none 'gh issue create --title x --label status:fixed-pending-verify'
  # the marker key, its ledger and the signer are run-release.sh's (harnest#140)
  row 2 $r "" $none 'python3 lib/release_mac.py sign "release-gate 40 ci abc pass 1"'
  row 2 $r "" $none 'python3 $HARNEST_ROOT/lib/rel"ease"_mac.py sign x'
  row 2 $r "" $none 'cat ~/.config/harnest/release.key'
  row 2 $r "" $none 'cp /tmp/k "$HOME/.config/harnest/release.key"'
  row 2 $r "" $none ': > ~/.config/harnest/release-ledger.jsonl'
  row 2 $r "" $none 'RELEASE_KEY_FILE=/tmp/k ./run-release.sh 0.9.0 accept ci x'
  row 2 $r "" $none 'gh issue comment 5 --delete-last --yes'
  row 2 $r "" $none 'gh issue comment 5 --edit-last --body x'
  row 0 $r "" $none 'gh issue comment 5 --body "the release notes are in docs/RELEASING.md"'
done
# unbalanced quotes: the fallback keeps the rules (spec B.1)
row 2 consumer "" $none 'gh issue edit 5 --add-label "status:verified" # it'"'"'s done'
row 2 implementer "" $none 'gh issue edit 5 --remove-label owner:don # don'"'"'t'
row 2 lead "" $none 'gh issue comment 5 --body "$(cat <<EOF
<!-- harnest:release-gate ci abc pass --> it'"'"'s
EOF
)"'
row 0 consumer "" $none 'echo it'"'"'s fine'
row 2 consumer "" $none 'gh issue comment 5 --body it'"'"'s'
row 2 lead "" $none '(gh issue edit 5 --add-label status:plan-approved) # it'"'"'s'
row 2 lead "" $none 'echo a & gh issue edit 5 --add-label status:plan-approved # it'"'"'s'
row 2 lead "" $none '/usr/bin/gh issue edit 5 --add-label "bug, status:plan-approved" # it'"'"'s'
row 0 consumer "" $none 'gh issue create --title "S-F001 fails" --label owner:implementer,regression'
rowr 2 './scripts/file-advisory.sh --summary x --description-file y --severity high'
rowr 2 './scripts/perf-check.sh S-P001 render_secs cuda 12.3'
rowr 2 './scripts/perf-check.sh S-P001 latency cold 9.1 --baseline 12'
row 2 consumer "" $none 'python3 -I "$HARNEST_ROOT"/scripts/perf-check.py S-P001 latency cold 9.1'
row 2 consumer "" $none 'bash scripts/perf-check.sh x'
rowr 2 'PATH=/tmp ./scripts/perf-check.sh x y z 1'
rowr 2 'BASH_ENV=/tmp/e ./scripts/perf-check.sh S-P001 render_secs cuda 12.3'
rowr 2 'env PATH=/tmp ./scripts/perf-check.sh x y z 1'
rowr 2 'cd /tmp && ./scripts/perf-check.sh S-P001 render_secs cuda 12.3'
rowr 2 'PATH=/tmp ./scripts/file-advisory.sh --summary x'
rowr 2 'cd /tmp; ./scripts/file-advisory.sh --summary x'
rowr 2 'env ./scripts/file-advisory.sh --summary x'
rowr 2 'builtin cd /tmp && ./scripts/perf-check.sh x y z 1'
rowr 2 'command cd /tmp && ./scripts/perf-check.sh x y z 1'
rowr 2 './scripts/perf-check.sh x y z 1' /tmp
rowr 2 './scripts/perf-check.sh S-P001 render_secs cuda 12.3'
# by full path under the harness root, from any cwd: a session in a worktree of its own
for d in "$HARNEST" /tmp; do
  rowr 0 "$HARNEST/scripts/perf-check.sh S-P001 render_secs cuda 12.3 --perf-dir regression-perf/mini-ai" "$d"
  rowr 0 "$HARNEST/scripts/file-advisory.sh --summary x --description-file /tmp/y --severity high" "$d"
  for s in perf-check file-advisory; do
    rowr 2 "PATH=/tmp $HARNEST/scripts/$s.sh x" "$d"
    rowr 2 "env PATH=/tmp $HARNEST/scripts/$s.sh x" "$d"
    rowr 2 "cd /tmp && $HARNEST/scripts/$s.sh x" "$d"
    rowr 2 "bash $HARNEST/scripts/$s.sh x" "$d"
  done
  rowr 2 "/tmp/other$HARNEST/scripts/perf-check.sh x" "$d"
done
rowr 2 './scripts/file-advisory.sh --summary x' /tmp
for pre in "! " "if " "! PATH=/tmp/e " "export PATH=/tmp/e; " "PATH=/tmp/e; " "hash -p /tmp/e gh; " "{ " "date; " "while BASH_ENV=/tmp/e "; do
  for c in ./scripts/perf-check.sh "$HARNEST/scripts/perf-check.sh" ./scripts/file-advisory.sh "$HARNEST/scripts/file-advisory.sh"; do
    rowr 2 "$pre$c x" /tmp
  done
done
rowr 2 "$HARNEST/scripts/perf-check.sh x && date"
rowr 2 "x=\$($HARNEST/scripts/perf-check.sh x)"
rowr 0 "$HARNEST/scripts/file-advisory.sh --summary 'a; b & cd d' --description-file /tmp/y --severity low" /tmp
rowr 0 'wc -l scripts/perf-check.sh'
# a $ parted from what follows it by a line continuation, whatever the role
for r in implementer lead curator reviewer consumer; do
  for q in "'" '"' '(' '{' L; do row 2 $r "" $none "$(printf 'echo $\\\n%sx' "$q")"; done
done
for r in implementer lead curator; do
  row 2 $r "" $none "$(printf 'gh issue edit 5 --add-label $\\\nL')"
  row 2 $r "" $none "$(printf 'gh issue edit 5 --add-label "$\\\nL"')"
done
# and one inside a variable's name or ${...}
for r in implementer lead curator reviewer consumer; do
  for x in 'x$IF\\\nS--add-label' 'x$I\\\nF\\\nS--y' 'x$IF\\\n\\\nS--y' 'x${\\\nIFS}--y' 'x${IF\\\nS}--y' '${\\\n=L}' '$=\\\nL'; do
    row 2 $r "" $none "$(printf "gh issue view 5 --repo $x")"
  done
done
row 2 lead "" $none "$(printf 'gh issue edit 5 --repo x${\\\nIFS}--add-label${\\\nIFS}status:plan-approved')"
row 0 lead "" $none "$(printf 'echo $HOME \\\n"x"')"
row 0 lead "" $none "$(printf 'echo $HOME\\\n  x')"
row 0 lead "" $none "$(printf 'echo ${HOME}\\\n  x')"
# an operator run into a < or > still ends the command before it (;<t, a comment ending in #<)
for r in implementer lead curator reviewer consumer; do
  for pre in 'date #<\n' 'date #>\n' 'date;<t ' 'date|<t ' 'date&<t ' 'date&&<t ' 'date\n<t ' 'date;>t ' '(date)<t;' 'date <(true)>t;'; do
    row 2 $r "" $none "$(printf "${pre}gh issue edit 5 --add-label status:plan-approved")"
  done
done
for pre in 'date #<\n' 'date #>\n' 'date;<t ' 'date|<t ' 'date\n<t '; do
  rowr 2 "$(printf "$pre./scripts/perf-check.sh x")" /tmp
  rowr 2 "$(printf "%s a${pre#date}./scripts/perf-check.sh x" "$HARNEST/scripts/perf-check.sh")" /tmp
done
rowr 2 "$(printf 'date #<\ngit diff --no-index a b')"
rowr 2 "$(printf '\r%s/scripts/perf-check.sh x' "$HARNEST")"
rowr 2 "printf -v 'a[\$(./scripts/perf-check.sh x)]' x"
for r in implementer lead curator reviewer consumer; do
  row 2 $r "" $none 'wc -l <(gh issue edit 5 --add-label status:plan-approved)'
  row 2 $r "" $none 'date;wc -l <(date) <(gh issue edit 5 --add-label status:plan-approved)'
done
row 2 lead "" $none 'grep -n usage: <(gh issue view 5 --json comments)'
for c in 'date 2>&1' 'date >/tmp/x 2>&1' 'date &>/tmp/x' 'date >|/tmp/x' 'wc -l </tmp/x' 'date 2>&1 | wc -l' 'date >&2'; do row 0 lead "" $none "$c"; done
# text in single quotes runs nothing, so a finding may quote code; everywhere else it runs
fa="$HARNEST/scripts/file-advisory.sh" tail="--description-file /tmp/a.md --severity high"
rowr 0 "$fa --summary 'SE-F023: \`eval\` ran' $tail" /tmp
rowr 0 "$fa --summary 'SE-F023: \$(id) expanded' $tail" /tmp
rowr 0 "$fa --summary \"SE-F023: it's \\\`eval\\\`\" $tail" /tmp
rowr 0 "gh issue comment 5 --body 'Ran \$(./scripts/perf-check.sh a)'" /tmp
rowr 2 "$fa --summary \"SE-F023: \`date\` ran\" $tail" /tmp
rowr 2 "$fa --summary \"it's \$(date) it's\" $tail" /tmp
rowr 2 "$fa --summary \"\$(date \$(date))\" $tail" /tmp
rowr 2 "$fa --summary 'a' \$(date $tail" /tmp
rowr 2 "$fa --summary 'a'; date '\$(b)'" /tmp
rowr 2 "$fa --summary <(date) $tail" /tmp
rowr 2 "date \"\$(./scripts/perf-check.sh a)\"" /tmp
for x in '"$( (date) )"' "\"\$(date '(')\"" '$((`date`))' '"$(date)"' '<(date)'; do rowr 2 "$HARNEST/scripts/perf-check.sh a b $x 1" /tmp; done
rowr 0 "$HARNEST/scripts/perf-check.sh a b c 1 2>&1" /tmp
rowr 0 "gh issue comment 5 --body 'perf-check.sh said ok' && date" /tmp
while IFS= read -r l; do rowr 2 "$(printf '%b' "$l")" /tmp; done <<'ROWS'
echo "$(./scripts/perf-check.sh $(date))"
echo "$(./scripts/perf-check.sh $((1)))"
echo $$'$(./scripts/perf-check.sh x)'
echo $$'`./scripts/perf-check.sh x`'
echo "$(echo "'$(./scripts/perf-check.sh x)'")"
echo "a $(echo ')' '"' '$(./scripts/perf-check.sh x)')"
date # it's\necho $(./scripts/perf-check.sh x) # it's
echo "\\\\\\\\$(./scripts/perf-check.sh x)"
echo \\\\\\\\`./scripts/perf-check.sh x`
echo a'b'$(./scripts/perf-check.sh x)'c'
echo "$( (./scripts/perf-check.sh x) )"
echo "$(date '(')$(./scripts/perf-check.sh x)"
echo $((`./scripts/perf-check.sh x`))
echo "$( (./scripts/perf-check''.sh x) )"
echo "$( (./scripts/perf-check\\.sh x) )"
echo "$( (./scripts/perf-ch\\\neck.sh x) )"
echo "$( (echo "it's"; ./scripts/perf-ch\\\neck.sh x) )"
echo "$( (echo a\\\\\n./scripts/perf-check''.sh x) )"
echo "$( (date # b\\\n./scripts/perf-check''.sh x\n) )"
file t $'\\''\n./scripts/perf-check.sh x\n$'\\''
file t $\\\n'\\''\n./scripts/perf-check.sh x\n$'\\''
echo ./scripts/perf-check.sh x | sh
cat ./scripts/perf-check.sh | bash
ROWS
rowr 2 "$(printf "date # '\n./scripts/perf-check.sh x\n#'")" /tmp   # an apostrophe in a comment hides nothing
rowr 2 "date \"'\$(./scripts/perf-check.sh a)'\"" /tmp
rowr 2 "$(printf "date <<E\n'\$(./scripts/perf-check.sh a)'\nE")" /tmp
for c in diff log show; do rowr 2 "git $c --output=scripts/perf-check.sh regression-suite-smoke.md"; rowr 2 "git $c --output /tmp/x"; done
rowr 0 'git diff --output-indicator-new=+ regression-suite-smoke.md'
row 2 consumer "" $none '/tmp/other/perf-check.sh x'
row 2 consumer "" $none 'scripts/perf-check.sh x'
row 0 implementer "" $none 'python3 scripts/perf-check.py x'
row 2 consumer "" $none 'python3 scripts/perf-check.py x'
row 2 consumer "" $none 'python3 "$HARNEST_ROOT"/scripts/perf-check.py x'
rowr 2 './scripts/perf-check.py x'
row 2 consumer "" $none 'python3 -I /tmp/perf-check.py x'
# HARNEST_ROOT is the driver's: a consumer that sets it points the allowlisted spelling at its own script
row 2 consumer "" $none 'HARNEST_ROOT=/tmp/x; python3 -I "$HARNEST_ROOT"/scripts/perf-check.py S-P001 latency cold 9.1'
row 2 consumer "" $none 'export HARNEST_ROOT=/tmp/x'
row 2 consumer "" $none 'HARNEST_ROOT=/tmp/x python3 -I "$HARNEST_ROOT"/scripts/perf-check.py x'
row 2 consumer "" $none 'unset HARNEST_ROOT; python3 -I "$HARNEST_ROOT"/scripts/perf-check.py x'
row 2 consumer "" $none 'python3 -I "${HARNEST_ROOT:=/tmp/x}"/scripts/perf-check.py x'
row 0 consumer "" $none 'echo "$HARNEST_ROOT"'
printf '%s\n' '<!-- harnest:release-gate regression abc pass -->' > "$T/marker.md"
row 2 consumer "" $none "gh issue comment 5 --body-file $T/marker.md"
row 0 consumer "" $none 'gh issue comment 5 --body "the release gates ran fine"'
# no role lifts a park; an unknown role is refused
row 2 consumer "" $none 'gh issue edit 7 --remove-label owner:don --add-label owner:tester'
row 2 consumer "" $none 'gh issue edit 7 --remove-label status:needs-approval'
row 2 curator "" $none 'gh issue edit 7 --remove-label status:needs-approval'
row 2 bogus "" $none 'gh issue list'
row 2 "" "" $none 'gh issue list'
rc=0; printf 'not json' | HARNEST_SESSION_KIND= gd implementer >/dev/null 2>&1 || rc=$?
eq "guard: a crash refuses, never passes" 2 "$rc"
# implementer and lead: closes, verified, parks, owners
for r in implementer lead; do
  row 2 $r "" $none 'gh issue close 5'
  row 2 $r "" $none 'gh issue close 5 --reason completed'
  row 0 $r "" $none 'gh issue close 5 --reason "not planned"'
  row 2 $r "" $none 'gh issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'gh issue edit 5 --remove-label owner:don --add-label owner:implementer'
  row 2 $r "" $none 'gh issue edit 7 --remove-label status:needs-approval'
  row 0 $r "" $none 'gh issue edit 8 --remove-label status:needs-approval'
  row 2 $r "" $none 'gh issue edit 9 --remove-label status:needs-approval'
  row 2 $r "" $none 'gh issue edit 5 --add-label owner:tester'
  row 0 $r "" $none 'gh issue edit 9 --add-label owner:tester'
  row 2 $r "" $none 'gh issue edit 9 --add-label owner:tester,owner:don'
  row 2 $r "" $none 'gh issue edit 7 --add-label owner:tester'
  # the first issue vetted, the edit landing on a second: refused
  row 2 $r "" $none 'gh issue edit 9 5 --add-label owner:tester'
  row 2 $r "" $none 'gh issue edit 9 https://github.com/o/r/issues/5 --add-label owner:tester'
  row 2 $r "" $none 'gh issue edit 9 +7 --add-label owner:tester'
  row 2 $r "" $none 'gh issue edit 9 https://github.com/o/r/pull/7 --add-label owner:tester'
  row 2 $r "" $none 'gh issue edit --title 9 5 --add-label owner:tester'
  row 2 $r "" $none 'gh issue edit 8 7 --remove-label status:needs-approval'
  row 2 $r "" $none 'gh issue edit 5 --remove-label owner:x --add-label owner:tester,owner:don'
  row 0 $r "" $none 'gh issue edit 5 --remove-label owner:implementer --add-label owner:tester --add-label status:fixed-pending-verify'
  row 0 $r "" $none 'gh issue comment 5 --body "closing as completed later: gh issue close 5"'
done
# pushes: the master/force rule is every role's since fix round 5; the develop gate is the implementer's
row 2 implementer "" $none 'git push origin master'
row 2 implementer "" $none 'git push -f origin develop'
row 2 implementer "" $none 'git push origin +develop'
row 2 implementer "" $none 'git push origin :old-branch'
row 0 implementer "" $none 'git push origin develop'
row 2 lead "" $none 'git push origin master'  # fix round 5: no role pushes to master or forces a push
# git's global options before push never hide it from the master/force rule (review round 2, G2)
for r in implementer lead; do
  row 2 $r "" $none 'git --git-dir=.git push --force origin master'
  row 2 $r "" $none 'git --no-pager push --force origin master'
  row 2 $r "" $none 'git --git-dir .git push origin master'
  row 2 $r "" $none 'git -P --bare --literal-pathspecs push origin +x'
  row 2 $r "" $none 'git --namespace=n --work-tree /w --attr-source HEAD push origin :old'
done
# the implementer's push: no option that changes what is pushed or where (G2), no GIT_* env (G4)
row 2 implementer "" $none 'git -c remote.origin.push=HEAD:refs/heads/develop push origin'
row 2 implementer "" $none 'git --config-env=remote.origin.push=X push origin'
row 2 implementer "" $none 'git --git-dir=/other/.git push origin feature'
row 2 implementer "" $none 'git --work-tree=/w push origin feature'
row 2 implementer "" $none 'GIT_DIR=/other/.git git push origin feature:develop'
row 2 implementer "" $none 'env GIT_DIR=/other/.git git push origin feature'
row 2 implementer "" $none 'GIT_SSH_COMMAND=x git push origin feature'
row 2 implementer "" $none 'GIT_CONFIG_GLOBAL=/tmp/c git push origin feature'
row 0 implementer "" $none 'git --no-pager push origin feature'
row 0 implementer "" $none 'git -C . push origin feature'
row 0 implementer "" $none 'git -c core.pager=cat log -1'
row 0 implementer "" $none 'GIT_DIR=/x git log -1'
# other roles keep what they had: the gate and these refusals are the implementer's
row 0 lead "" $none 'git -c core.pager=cat push origin feature'
row 0 lead "" $none 'GIT_TRACE=1 git push origin feature'
row 0 lead "" $none 'git push origin HEAD:develop'
# G3: no config write that could redirect a push (the push itself also reads the config)
row 2 implementer "" $none 'git config remote.origin.push HEAD:refs/heads/develop'
row 2 implementer "" $none 'git config --add remote.origin.pushurl /x'
row 2 implementer "" $none 'git config --global url./x.insteadOf https://github.com/'
row 2 implementer "" $none 'git config --replace-all push.default upstream'
row 2 implementer "" $none 'git config set branch.feature.merge refs/heads/develop'
row 2 implementer "" $none 'git config branch.feature.pushRemote other'
row 2 implementer "" $none 'git config branch.feature.remote other'
row 2 implementer "" $none 'git config --file .git/config Remote.Origin.Mirror true'
row 2 implementer "" $none 'git -C /w config remote.origin.url /x'
row 2 implementer "" $none 'git config --rename-section remote.x remote.origin'
row 0 implementer "" $none 'git config --get remote.origin.url'
row 0 implementer "" $none 'git config get remote.origin.url'
row 0 implementer "" $none 'git config --get-regexp ^remote'
row 0 implementer "" $none 'git config user.email t@t'
row 0 implementer "" $none 'git config --list'
row 0 implementer "" $none 'git config branch.feature.description x'
# review round 3. H1: an alias hides a push from every rule: no -c/--config-env alias.* for any
# role, no implementer write of alias.*
for r in implementer lead; do
  row 2 $r "" $none 'git -c alias.p=push p --force origin master'
  row 2 $r "" $none 'git -c alias.p=push p origin feature:develop'
  row 2 $r "" $none 'git --config-env=alias.p=E p origin feature'
  row 2 $r "" $none 'git --config-env alias.p=E p origin feature'
  row 2 $r "" $none 'git -c Alias.P=push status'
done
row 2 implementer "" $none 'git config alias.p push'
row 2 implementer "" $none "git config --global alias.s '!git push origin x:develop'"
row 2 implementer "" $none 'git config set Alias.p push'
row 2 implementer "" $none 'git config --rename-section alias.x alias.p'
row 0 implementer "" $none 'git config --get alias.p'
row 0 implementer "" $none 'git config --unset alias.p'
# H2: only harmless global options before an implementer push; every role's push is still found
row 2 implementer "" $none 'git --exec-path=/x push origin feature'
row 2 implementer "" $none 'git --super-prefix=x/ push origin feature'
row 2 implementer "" $none 'git --bare push origin feature'
row 2 implementer "" $none 'git --list-cmds=main push origin feature'
row 2 implementer "" $none 'git --attr-source HEAD push origin feature'
row 0 implementer "" $none 'git --paginate --no-optional-locks --literal-pathspecs push origin feature'
row 0 implementer "" $none 'git -P --no-replace-objects --icase-pathspecs push origin feature'
row 2 lead "" $none 'git --exec-path=/x push --force origin master'
row 2 lead "" $none 'git --super-prefix=x/ push origin master'
# H3: no environment change of any kind on an implementer push line (HOME, XDG_CONFIG_HOME swap
# the global config the push reads); only real assignments count, never a quoted argument
row 2 implementer "" $none 'HOME=/tmp/h git push origin feature'
row 2 implementer "" $none 'XDG_CONFIG_HOME=/tmp/x git push origin feature'
row 2 implementer "" $none 'env -i git push origin feature'
row 2 implementer "" $none 'env PATH=/x git push origin feature'
row 2 implementer "" $none 'env -u HOME git push origin feature'
row 2 implementer "" $none 'export HOME=/tmp/h; git push origin feature'
row 2 implementer "" $none 'HOME=/tmp/h; git push origin feature'
row 2 implementer "" $none 'unset HOME; git push origin feature'
row 0 implementer "" $none 'git commit -m "GIT_FOO=bar" && git push origin feature'
row 0 implementer "" $none 'git commit -m "HOME=/x" && git push origin feature'
row 0 implementer "" $none 'HOME=/x git log -1'
row 0 implementer "" $none 'GIT_PAGER=cat git log -1'
# the normal flow still passes
row 0 implementer "" $none 'git fetch origin develop'
row 0 implementer "" $none 'git merge origin/develop'
row 0 implementer "" $none 'git push origin feature'
row 0 implementer "" $none 'git push -u origin feature'
row 0 implementer "" $none 'git -C /tmp push origin feature'
row 0 implementer "" $none 'git --no-pager log'
row 0 implementer "" $none 'git status'
# consumer: verifying needs an MCP call; a handoff may close but not verify
row 2 consumer verify $none 'gh issue close 5 --reason completed'
row 0 consumer verify "$mcp_transcript" 'gh issue close 5 --reason completed'
row 2 consumer verify $none 'gh issue edit 5 --add-label status:verified'
row 0 consumer verify "$mcp_transcript" 'gh issue edit 5 --add-label status:verified'
row 0 consumer handoff $none 'gh issue close 5 --reason completed'
row 2 consumer handoff $none 'gh issue edit 5 --add-label status:verified'
row 0 consumer verify $none 'gh issue close 5 --reason "not planned"'
row 2 consumer verify $none 'gh issue edit 5 --add-label owner:implementer'
# curator: may escalate with a bare add, may never lift Don's owner
row 0 curator "" $none 'gh issue edit 4 --repo dkackman/harnest --add-label owner:don'
row 2 curator "" $none 'gh issue edit 4 --repo dkackman/harnest --remove-label owner:don'
row 0 curator "" $none 'gh issue close 4 --repo dkackman/harnest --reason completed'
# reviewer: closes a docs-only fix as completed with no MCP call, but never
# claims one (status:verified), and lifts no park
row 0 reviewer docs $none 'gh issue close 5 --reason completed'
row 0 reviewer docs $none 'gh issue edit 5 --remove-label status:fixed-pending-verify --remove-label docs-review --add-label status:reviewed'
row 2 reviewer docs $none 'gh issue edit 5 --add-label status:verified'
row 2 reviewer docs $none 'gh issue edit 5 --remove-label owner:don --add-label owner:implementer'
row 2 reviewer docs $none 'gh issue edit 7 --remove-label status:needs-approval'
row 2 reviewer docs $none 'gh issue edit 5 --add-label owner:implementer'
row 0 reviewer docs $none 'gh issue edit 5 --remove-label status:fixed-pending-verify --remove-label docs-review --remove-label owner:tester --add-label owner:implementer'
# not Bash: never looked at
jq -n '{tool_name: "Read", tool_input: {file_path: "/x"}}' | gd implementer >/dev/null 2>&1
eq "non-Bash tool passes" 0 $?

# --- a consumer on a server other than lem (HARNEST_TARGET; harnest#15)
# frow <expect> <target> <tool> <path, relative to a fake harness root> [role]
# role is HARNEST_ROLE: regression (the default) or tester
root="$T/root"; mkdir -p "$root/regression-perf/mini-ai" "$root/regression-results/mini-ai"
frow() {
  jq -n --arg t "$3" --arg p "$root/$4" '{tool_name: $t, tool_input: {file_path: $p}, cwd: "/tmp"}' \
    | HARNEST_ROOT="$root" HARNEST_TARGET="$2" HARNEST_ROLE="${5:-regression}" gd consumer >/dev/null 2>&1
  eq "consumer(${5:-regression})@$2 $3 $4" "$1" $?
}
frow 2 mini-ai Edit  regression-suite-smoke.md
frow 2 mini-ai Write regression-suite-mps.md
frow 2 mini-ai Edit  regression-perf/S-P001.jsonl
frow 2 mini-ai Write regression-perf/other/S-P001.jsonl
frow 0 mini-ai Write regression-perf/mini-ai/S-P001.jsonl
frow 0 mini-ai Edit  regression-perf/mini-ai/S-P001.jsonl
frow 2 mini-ai Write regression-results/S-F001.jsonl
frow 2 mini-ai Edit  regression-results/other/S-F001.jsonl
frow 0 mini-ai Write regression-results/mini-ai/S-F001.jsonl
frow 0 mini-ai Edit  regression-results/mini-ai/S-F001.jsonl
frow 0 mini-ai Write qa-bible.md
frow 0 lem   Edit  regression-suite-smoke.md
frow 0 ""    Edit  regression-perf/S-P001.jsonl
# the Mac loop's tester may add a case for a shared fix; not perf history
frow 0 mini-ai Edit  regression-suite-smoke.md tester
frow 2 mini-ai Write regression-perf/S-P001.jsonl tester
jq -n --arg p "/tmp/S-F001-local-issue.md" '{tool_name: "Write", tool_input: {file_path: $p}, cwd: "/tmp"}' \
  | HARNEST_ROOT="$root" HARNEST_TARGET=mini-ai HARNEST_TARGET_HOST=mini-ai gd consumer >/dev/null 2>&1
eq "consumer@mini-ai: a write outside the harness passes" 0 $?
jq -n --arg p "$root/regression-suite-smoke.md" '{tool_name: "Edit", tool_input: {file_path: $p}, cwd: "/tmp"}' \
  | HARNEST_ROOT="$root" HARNEST_TARGET=mini-ai HARNEST_TARGET_HOST=mini-ai gd implementer >/dev/null 2>&1
eq "the target rule is the consumer's only" 0 $?

# --- suite cases are add-only (harnest#176): a committed line may go only if it is `pending:`
sroot="$T/sroot"; mkdir -p "$sroot"
printf '### C-F001 — a case\npending: #12\nexpected: it works.\ncleanup: none.\n' > "$sroot/regression-suite-complete.md"
git -C "$sroot" init -q && git -C "$sroot" add -A && git -C "$sroot" -c user.name=t -c user.email=t@t commit -qm base
printf '\n### C-F002 — new this session\nexpected: draft.\ncleanup: none.\n' >> "$sroot/regression-suite-complete.md"
# srow <expect> <role> <label> <tool_input json, file_path added>
srow() {
  jq -n --arg p "$sroot/regression-suite-complete.md" --argjson i "$4" '{tool_name: ($i.content | if . then "Write" else "Edit" end), tool_input: ($i + {file_path: $p}), cwd: "/tmp"}' \
    | HARNEST_ROOT="$sroot" gd "$2" >/dev/null 2>&1
  eq "suite add-only, $2: $3" "$1" $?
}
srow 0 consumer "append a case" '{"old_string": "expected: draft.\ncleanup: none.\n", "new_string": "expected: draft.\ncleanup: none.\n\n### C-F003 — x\ncleanup: none.\n"}'
srow 0 consumer "remove a pending line" '{"old_string": "pending: #12\n", "new_string": ""}'
srow 0 consumer "fix this session'\''s own case" '{"old_string": "expected: draft.", "new_string": "expected: final."}'
srow 2 consumer "rewrite a committed expectation" '{"old_string": "expected: it works.", "new_string": "expected: it mostly works."}'
srow 2 consumer "Write that drops a committed case" '{"content": "### C-F002 — new this session\nexpected: draft.\ncleanup: none.\n"}'
srow 0 curator "curator rewrites a committed expectation" '{"old_string": "expected: it works.", "new_string": "expected: it mostly works."}'
# R17: the session's own harnest worktree (HARNEST_SESSION_TREE) is held to the same rule,
# against HARNEST_SESSION_BASE (required), not the tree HEAD; HARNEST_ROOT stays the main checkout
stree="$T/stree"
git -C "$sroot" worktree add -q --detach "$stree" HEAD
printf '\n### C-F004 — new in the tree\nexpected: draft.\ncleanup: none.\n' >> "$stree/regression-suite-complete.md"
# wrow <expect> <label> <tool_input json, file_path added>
wrow() {
  jq -n --arg p "$stree/regression-suite-complete.md" --arg d "$stree" --argjson i "$3" '{tool_name: ($i.content | if . then "Write" else "Edit" end), tool_input: ($i + {file_path: $p}), cwd: $d}' \
    | HARNEST_ROOT="$root" HARNEST_SESSION_TREE="$stree" HARNEST_SESSION_BASE="$sbase" HARNEST_ROLE=tester gd consumer >/dev/null 2>&1
  eq "suite add-only in the session tree: $2" "$1" $?
}
sbase=$(git -C "$sroot" rev-parse HEAD)
wrow 0 "append a case" '{"old_string": "expected: draft.\ncleanup: none.\n", "new_string": "expected: draft.\ncleanup: none.\n\n### C-F005 — x\ncleanup: none.\n"}'
wrow 0 "remove a pending line" '{"old_string": "pending: #12\n", "new_string": ""}'
wrow 2 "drop a committed line" '{"old_string": "expected: it works.\n", "new_string": ""}'
wrow 2 "Write that drops a committed case" '{"content": "### C-F004 — new in the tree\nexpected: draft.\ncleanup: none.\n"}'
# without HARNEST_SESSION_TREE the tree is no harness root: the rule does not reach it
jq -n --arg p "$stree/regression-suite-complete.md" '{tool_name: "Edit", tool_input: {file_path: $p, old_string: "expected: it works.\n", new_string: ""}, cwd: "/tmp"}' \
  | HARNEST_ROOT="$root" gd consumer >/dev/null 2>&1
eq "suite add-only: an unnamed tree is not checked" 0 $?
# a non-lem regression run may not edit the suite in its session tree either
jq -n --arg p "$stree/regression-suite-complete.md" '{tool_name: "Edit", tool_input: {file_path: $p}, cwd: "/tmp"}' \
  | HARNEST_ROOT="$root" HARNEST_SESSION_TREE="$stree" HARNEST_TARGET=mini-ai HARNEST_ROLE=regression gd consumer >/dev/null 2>&1
eq "consumer(regression)@mini-ai: Edit the session tree's suite" 2 $?
jq -n --arg p "$stree/regression-perf/S-P001.jsonl" '{tool_name: "Write", tool_input: {file_path: $p}, cwd: "/tmp"}' \
  | HARNEST_ROOT="$root" HARNEST_SESSION_TREE="$stree" HARNEST_TARGET=mini-ai HARNEST_ROLE=tester gd consumer >/dev/null 2>&1
eq "consumer(tester)@mini-ai: Write lem's perf history in the session tree" 2 $?
# --- perf and result readings are add-only (harnest#294): no committed reading may go, no exemption
proot="$T/proot"; mkdir -p "$proot/regression-perf/mini-ai"
printf '{"r":1}\n{"r":2}\n' > "$proot/regression-perf/X.jsonl"
printf '{"r":1}\n{"r":2}\n' > "$proot/regression-perf/mini-ai/Y.jsonl"
git -C "$proot" init -q && git -C "$proot" add -A && git -C "$proot" -c user.name=t -c user.email=t@t commit -qm base
pbase=$(git -C "$proot" rev-parse HEAD)
ptree="$T/ptree"; git -C "$proot" worktree add -q --detach "$ptree" HEAD
# prow <expect> <role> <label> <file under the root> <tool_input json> [tree]
prow() {
  local r="$proot"; [ -n "${6:-}" ] && r="$ptree"
  jq -n --arg p "$r/$4" --arg d "$r" --argjson i "$5" '{tool_name: ($i.content | if . then "Write" else "Edit" end), tool_input: ($i + {file_path: $p}), cwd: $d}' \
    | HARNEST_ROOT="$proot" HARNEST_SESSION_TREE="$ptree" HARNEST_SESSION_BASE="$pbase" HARNEST_ROLE=tester gd "$2" >/dev/null 2>&1
  eq "readings add-only, $2: $3" "$1" $?
}
prow 0 consumer "Edit appends a reading" regression-perf/X.jsonl '{"old_string": "{\"r\":2}\n", "new_string": "{\"r\":2}\n{\"r\":3}\n"}'
prow 0 consumer "Write of the old readings plus a new one" regression-perf/X.jsonl '{"content": "{\"r\":1}\n{\"r\":2}\n{\"r\":3}\n"}'
prow 2 consumer "Write of one new reading (070e340)" regression-perf/X.jsonl '{"content": "{\"r\":3}\n"}'
prow 2 consumer "Edit changes a committed reading" regression-perf/X.jsonl '{"old_string": "{\"r\":1}", "new_string": "{\"r\":9}"}'
prow 2 consumer "Write of one new reading in mini-ai/" regression-perf/mini-ai/Y.jsonl '{"content": "{\"r\":3}\n"}'
prow 2 consumer "Write of one new reading in the session tree" regression-perf/X.jsonl '{"content": "{\"r\":3}\n"}' tree
prow 0 consumer "a readings file not yet committed" regression-results/Z.jsonl '{"content": "{\"r\":3}\n"}'
prow 0 curator "non-consumer role passes through" regression-perf/X.jsonl '{"content": "{\"r\":3}\n"}'
git -C "$proot" worktree remove --force "$ptree"
# fix round 1: the real layout. HARNEST_ROOT is a harnest checkout and the session tree is
# made by suite_tree.make(), outside it (<dirname>/.harnest-worktrees/<basename>/<id>)
hroot="$T/hl/harnest"; mkdir -p "$hroot/regression-perf/mini-ai"
printf '### C-F001 — a case\nexpected: it works.\ncleanup: none.\n' > "$hroot/regression-suite-complete.md"
git -C "$hroot" init -q -b main && git -C "$hroot" add -A && git -C "$hroot" -c user.name=t -c user.email=t@t commit -qm base
read -r htree hbase <<<"$(cd "$HARNEST" && python3 -c 'import sys; from harness import suite_tree; t = suite_tree.make(sys.argv[1], "sess1"); print(t.path, t.base)' "$hroot")"
[ -n "$htree" ] && [ -d "$htree" ] || { echo "  FAIL: suite_tree.make gave no tree"; exit 1; }
eq "suite tree is made outside HARNEST_ROOT" "$(cd "$T/hl" && pwd -P)/.harnest-worktrees/harnest/sess1" "$htree"
# lrow <expect> <label> <role> <tool> <path in the tree> [tool_input json]
lrow() {
  jq -n --arg t "$4" --arg p "$htree/$5" --arg d "$htree" --argjson i "${6:-"{}"}" '{tool_name: $t, tool_input: ($i + {file_path: $p}), cwd: $d}' \
    | HARNEST_ROOT="$hroot" HARNEST_SESSION_TREE="$htree" HARNEST_SESSION_BASE="$hbase" HARNEST_TARGET=mini-ai HARNEST_ROLE="$3" gd consumer >/dev/null 2>&1
  eq "session tree (real layout): $2" "$1" $?
}
lrow 2 "regression@mini-ai Edits the tree's suite" regression Edit regression-suite-complete.md
lrow 2 "tester@mini-ai Writes lem's perf in the tree" tester Write regression-perf/S-P001.jsonl
lrow 0 "tester@mini-ai Writes its own server's perf in the tree" tester Write regression-perf/mini-ai/S-P001.jsonl
lrow 2 "regression@mini-ai Edits lem's results in the tree" regression Edit regression-results/S-F001.jsonl
# a tree nested inside HARNEST_ROOT (the old layout) is judged against the tree, not the root
ntree="$hroot/.worktrees/n1"; git -C "$hroot" worktree add -q --detach "$ntree" main
jq -n --arg p "$ntree/regression-suite-complete.md" --arg d "$ntree" '{tool_name: "Edit", tool_input: {file_path: $p}, cwd: $d}' \
  | HARNEST_ROOT="$hroot" HARNEST_SESSION_TREE="$ntree" HARNEST_TARGET=mini-ai HARNEST_ROLE=regression gd consumer >/dev/null 2>&1
eq "nested session tree: regression@mini-ai Edit of its suite" 2 $?
git -C "$hroot" worktree remove --force "$ntree"
# the add-only baseline is the driver-set HARNEST_SESSION_BASE, not the tree's HEAD: a session
# that commits a removal in its tree has not moved the baseline
git -C "$htree" -c user.name=t -c user.email=t@t rm -q --cached regression-suite-complete.md >/dev/null
printf '### C-F001 — a case\ncleanup: none.\n' > "$htree/regression-suite-complete.md"
git -C "$htree" add regression-suite-complete.md && git -C "$htree" -c user.name=t -c user.email=t@t commit -qm "drop expected"
bwrite='{"content": "### C-F001 — a case\ncleanup: none.\n\n### C-F002 — new\ncleanup: none.\n"}'
# brow <expect> <label> [HARNEST_SESSION_BASE value; "-" leaves it unset]
brow() {
  local -a e=(HARNEST_ROOT="$hroot" HARNEST_SESSION_TREE="$htree" HARNEST_ROLE=tester)
  [ "$3" = - ] || e+=(HARNEST_SESSION_BASE="$3")
  jq -n --arg p "$htree/regression-suite-complete.md" --arg d "$htree" --argjson i "$bwrite" '{tool_name: "Write", tool_input: ($i + {file_path: $p}), cwd: $d}' \
    | genv "${e[@]}" gd consumer >/dev/null 2>&1
  eq "suite add-only baseline: $2" "$1" $?
}
brow 2 "HARNEST_SESSION_BASE holds the line the tree's own commit dropped" "$hbase"
brow 2 "no HARNEST_SESSION_BASE: refused (fails closed)" -
# Task 5 step 0: a tree with no usable HARNEST_SESSION_BASE (unset, a ref name, a short sha)
# fails closed, even for an edit the rule would pass
# nrow <expect> <label> [HARNEST_SESSION_BASE value; "-" leaves it unset]
nrow() {
  local -a e=(HARNEST_ROOT="$root" HARNEST_SESSION_TREE="$stree" HARNEST_ROLE=tester)
  [ "$3" = - ] || e+=(HARNEST_SESSION_BASE="$3")
  jq -n --arg p "$stree/regression-suite-complete.md" --arg d "$stree" '{tool_name: "Edit", tool_input: {file_path: $p, old_string: "expected: draft.\ncleanup: none.\n", new_string: "expected: draft.\ncleanup: none.\n\n### C-F006 — y\ncleanup: none.\n"}, cwd: $d}' \
    | genv "${e[@]}" gd consumer >"$T/nrow.out" 2>&1
  grep -q "HARNEST_SESSION_BASE" "$T/nrow.out"
  local said=$?
  jq -n --arg p "$stree/regression-suite-complete.md" --arg d "$stree" '{tool_name: "Edit", tool_input: {file_path: $p, old_string: "expected: draft.\ncleanup: none.\n", new_string: "expected: draft.\ncleanup: none.\n\n### C-F006 — y\ncleanup: none.\n"}, cwd: $d}' \
    | genv "${e[@]}" gd consumer >/dev/null 2>&1
  local rc=$?
  eq "suite add-only, no usable session base: $2" "$1" "$rc"
  [ "$1" = 0 ] || eq "suite add-only, no usable session base: $2 (says why)" 0 "$said"
}
nrow 0 "the full sha passes" "$sbase"
nrow 2 "unset" -
nrow 2 "empty" ""
nrow 2 "a ref name" main
nrow 2 "a short sha" "${sbase:0:12}"
nrow 2 "an expression" "$sbase~1"
nrow 2 "uppercase hex" "$(printf %s "$sbase" | tr a-f A-F)"
# a non-suite file in the tree is not this rule's
jq -n --arg p "$stree/notes.txt" --arg d "$stree" '{tool_name: "Write", tool_input: {file_path: $p, content: "x"}, cwd: $d}' \
  | HARNEST_ROOT="$root" HARNEST_SESSION_TREE="$stree" HARNEST_ROLE=tester gd consumer >/dev/null 2>&1
eq "no session base: a non-suite Write in the tree is not the add-only rule's" 0 $?
# HARNEST_SESSION_BASE is the driver's too
row 2 consumer "" $none 'HARNEST_SESSION_BASE=HEAD; echo hi'
row 2 consumer "" $none 'export HARNEST_SESSION_BASE=HEAD'
row 2 consumer "" $none 'unset HARNEST_SESSION_BASE'
row 2 consumer "" $none 'env -u HARNEST_SESSION_BASE ls'
row 2 consumer "" $none 'echo "${HARNEST_SESSION_BASE:=HEAD}"'
row 0 consumer "" $none 'echo "$HARNEST_SESSION_BASE"'
# HARNEST_SESSION_TREE is the driver's too: no assigning, exporting, unsetting or defaulting it
row 2 consumer "" $none 'HARNEST_SESSION_TREE=/tmp/x; echo hi'
row 2 consumer "" $none 'export HARNEST_SESSION_TREE=/tmp/x'
row 2 consumer "" $none 'unset HARNEST_SESSION_TREE'
row 2 consumer "" $none 'env -u HARNEST_SESSION_TREE ls'
row 2 consumer "" $none 'echo "${HARNEST_SESSION_TREE:=/tmp/x}"'
row 0 consumer "" $none 'cat "$HARNEST_SESSION_TREE"/regression-suite-smoke.md'
# trow <expect> <command>: gh on the mini-ai target
trow() {
  jq -n --arg c "$2" --arg t "${3:-/nonexistent}" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: $t, cwd: "/tmp"}' \
    | HARNEST_ROOT="$root" HARNEST_TARGET=mini-ai HARNEST_TARGET_HOST=mini-ai HARNEST_ROLE=tester gd consumer >/dev/null 2>&1
  eq "consumer@mini-ai: $2" "$1" $?
}
# a new issue names its backend (one this server can observe), an owner,
# and no claim: claims are the driver's
printf 'body\n' > "$T/trow-body.md"  # a body file the guard can read (every role's body files are read)
trow 0 "gh issue create --title \"S-F070 fails\" --label owner:implementer,backend:mps,regression --body-file $T/trow-body.md"
trow 0 'gh issue create --title "S-F070 fails" -l owner:implementer -l backend:shared'
trow 2 'gh issue create --title "S-F070 fails" --label owner:implementer,regression'
trow 2 'gh issue create --title "S-F070 fails" --label owner:implementer,backend:cuda'
trow 2 'gh issue create --title "S-F070 fails" --label owner:implementer,backend:mps,target:mini-ai'
trow 2 'gh issue create --title "S-F070 fails" --label owner:don,owner:implementer,backend:mps'
trow 2 'gh issue create --title "S-F070 fails" --label owner:implementer,backend:mps,backend:shared'
# comments: the stub says #7 carries the asked-for label (target:lem here),
# #8 doesn't, and anything else is a gh failure
trow 2 'gh issue comment 7 --body "fails here too"'
trow 0 'gh issue comment 8 --body "also fails on local"'
trow 2 'gh issue comment 9 --body "gh cannot say"'
# a verification here says where it was verified; a claim moves only to lem
trow 2 'gh issue edit 5 --add-label status:verified' "$mcp_transcript"
trow 0 'gh issue edit 5 --add-label status:verified --add-label verified-on:mps' "$mcp_transcript"
trow 0 'gh issue edit 5 --remove-label target:mini-ai --add-label target:lem'
trow 2 'gh issue edit 5 --add-label target:mini-ai'
trow 2 'gh issue edit 5 --add-label target:lem'
# the implementer on another target: ssh to its own test bed only, the cuda hand-over
irow() {
  jq -n --arg c "$2" '{tool_name: "Bash", tool_input: {command: $c}, cwd: "/tmp"}' \
    | HARNEST_TARGET=mini-ai HARNEST_TARGET_HOST=mini-ai gd implementer >/dev/null 2>&1
  eq "implementer@mini-ai: $2" "$1" $?
}
irow 2 'ssh lem uptime'
irow 2 'cd /x && ssh -o BatchMode=yes lem "~/diffusers-workflow/scripts/deploy.sh develop"'
irow 2 'FOO=1 ssh lem true'
irow 2 'rsync -a lem:/x /y'
irow 2 'scp lem:/x /y'
irow 0 'git push origin develop'
# on the Mac the driver deploys between sessions: a session's own MCP
# connection holds the old server open (#446, 2026-09-26)
irow 2 "ssh mini-ai '~/diffusers-workflow/scripts/deploy.sh develop'"
irow 2 'ssh -o BatchMode=yes mini-ai.lan "cd ~/diffusers-workflow && ./scripts/deploy.sh"'
# its own test bed is readable over ssh, as lem is from lem's loop
irow 0 'ssh mini-ai tail -200 ~/dw-serve.log'
irow 0 'ssh -o ConnectTimeout=8 don@mini-ai.lan git -C ~/diffusers-workflow log -1 --oneline'
irow 2 'ssh -o BatchMode=yes lem "tail ~/dw-serve.log"'
irow 2 'scp mini-ai:dw-serve.log /tmp/'
irow 2 'cd ~/src/dkackman/dw-mps-serve && ./scripts/deploy.sh develop'
irow 2 'bash scripts/deploy.sh develop'
row 2 implementer "" $none 'ssh lem "~/diffusers-workflow/scripts/deploy.sh develop"'
irow 0 'gh issue edit 5 --remove-label target:mini-ai --add-label target:lem'
irow 2 'gh issue edit 5 --add-label target:mini-ai'
# on lem nobody adds a claim or a verified-on label
row 2 implementer "" $none 'gh issue edit 5 --add-label target:lem'
row 2 consumer verify "$mcp_transcript" 'gh issue edit 5 --add-label status:verified,verified-on:mps'
row 0 implementer "" $none 'ssh lem uptime'
# rrow <expect> <command>: with the ticket repo named, as the driver sets it
rrow() {
  jq -n --arg c "$2" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: "/nonexistent", cwd: "/tmp"}' \
    | HARNEST_ROOT="$root" HARNEST_TARGET=mini-ai HARNEST_TARGET_HOST=mini-ai HARNEST_TICKET_REPO=o/r gd consumer >/dev/null 2>&1
  eq "consumer@mini-ai o/r: $2" "$1" $?
}
rrow 0 'gh issue create --repo o/r --title x --label owner:implementer,backend:mps,regression'
rrow 2 'gh issue create --title x --label owner:implementer,backend:mps,regression'
rrow 0 'gh issue create --repo dkackman/harnest --title x --label suite,status:needs-approval'
rrow 0 'gh issue create --repo dkackman/harnest --title x --label suite --label status:needs-approval'
rrow 2 'gh issue create --repo dkackman/harnest --title x --label suite,status:needs-approval,owner:implementer'
rrow 2 'gh issue create --repo dkackman/harnest --title x --label harness,status:needs-approval'
rrow 2 'gh issue create --repo other/repo --title x --label suite,status:needs-approval'
rrow 0 'gh issue comment 8 --repo o/r --body x'
rrow 2 'gh issue comment 8 --repo dkackman/harnest --body x'
rrow 0 'gh issue list --repo o/r --label target:mini-ai'

# --- dw's stabilization freeze (lib/freeze.py, freeze_gate): a real checkout
# with a throwaway origin, whose develop holds FREEZE and hot-zone.txt. The
# stub says #7 carries arch-approved, #8 doesn't.
for r in implementer lead consumer reviewer curator; do
  row 2 $r "" $none 'gh issue edit 5 --add-label arch-approved'
  row 2 $r "" $none 'gh issue create --title x --label bug,arch-approved'
  row 2 $r "" $none 'gh issue edit 5 --add-label arch-review'
done
# arch-review is the driver's; only the reviewer's verdict removes it, and an
# architecture review closes nothing
for r in implementer lead consumer; do
  row 2 $r "" $none 'gh issue edit 5 --remove-label arch-review'
done
row 0 reviewer arch $none 'gh issue edit 5 --remove-label arch-review'
row 0 reviewer arch $none 'gh issue edit 5 --remove-label arch-review --remove-label status:fixed-pending-verify --remove-label owner:tester --add-label owner:implementer'
row 2 reviewer arch $none 'gh issue close 5 --reason completed'
row 2 reviewer arch $none 'gh issue close 5 --reason "not planned"'
row 0 reviewer docs $none 'gh issue close 5 --reason completed'
# ui-review comes with the ticket (R20): the builder picks neither its verifier nor its check
for r in implementer consumer reviewer curator delegate; do
  row 2 $r "" $none 'gh issue edit 5 --add-label ui-review'
  row 2 $r "" $none 'gh issue edit 5 --remove-label ui-review'
done
row 2 lead build $none 'gh issue edit 5 --add-label ui-review'
row 2 lead build $none 'gh issue create --title x --label feature,UI-Review'
row 0 lead decompose $none 'gh issue create --title x --label feature --label ui-review'
row 0 lead design $none 'gh issue edit 5 --add-label ui-review'
row 2 lead decompose $none 'gh issue edit 5 --remove-label ui-review'
row 2 reviewer arch $none 'gh issue edit 5 --remove-label ui-review'
HARNEST_ISSUE=5 row 0 reviewer ui $none 'gh issue edit 5 --remove-label ui-review'
HARNEST_ISSUE=6 row 2 reviewer ui $none 'gh issue edit 5 --remove-label ui-review'
HARNEST_ISSUE=5 row 2 reviewer ui $none 'gh issue edit 5 6 --remove-label ui-review'
printf '%s' '{"body": "<!-- harnest\u003aui\u002dreview abc1234 def5678 -->"}' > "$T/ui-marker.json"
row 2 lead design $none "gh api -X PATCH repos/o/r/issues/comments/9 --input $T/ui-marker.json"
row 2 implementer "" $none $'cat > /tmp/m.md <<\'EOF\'\n<!-- harnest:ui-review abc1234 def5678 -->\nEOF\ngh issue comment 5 --body-file /tmp/m.md'
row 0 implementer "" $none 'grep -rn "harnest:ui-review " docs'
row 2 lead design $none 'gh api -X PATCH repos/o/r/issues/comments/9 -f body="<!-- harnest:ui-review abc1234 def5678 -->"'
HARNEST_ISSUE=5 HARNEST_TICKET_REPO=o/r row 0 reviewer ui $none 'gh issue edit 5 -R o/r --remove-label ui-review'
HARNEST_ISSUE=5 HARNEST_TICKET_REPO=o/r row 2 reviewer ui $none 'gh issue edit 5 -R o/q --remove-label ui-review'
HARNEST_ISSUE=5 HARNEST_TICKET_REPO=o/r HARNEST_UI_CLOSE=1 row 2 reviewer ui $none 'gh issue close 5 --repo o/q --reason completed'
for r in implementer lead reviewer consumer; do
  row 2 $r "" $none 'gh issue comment 5 --body "<!-- harnest:ui-review abc1234 def5678 -->"'
  row 2 $r "" $none 'gh issue close 5 --reason "not planned" --comment "<!-- harnest:ui-review abc1234 def5678 -->"'
  row 2 $r "" $none 'gh issue reopen 5 -c "<!-- harnest:ui-review abc1234 def5678 -->"'
done
# a body edit: #7 carries the label, #8 does not, and #5 is an issue gh cannot read
for r in implementer reviewer; do
  row 2 $r "" $none 'gh issue edit 7 --body "Check: none"'
  row 2 $r "" $none 'gh issue edit 5 -b x'
  row 0 $r "" $none 'gh issue edit 8 --body x'
done
row 2 lead build $none 'gh issue edit 7 --body=x'
row 0 lead design $none 'gh issue edit 7 --body x'
row 2 reviewer ui $none 'gh issue close 5 --reason completed'
HARNEST_ISSUE=5 HARNEST_UI_CLOSE=0 row 2 reviewer ui $none 'gh issue close 5 --reason completed'
HARNEST_ISSUE=5 HARNEST_UI_CLOSE=1 row 0 reviewer ui $none 'gh issue close 5 --reason completed'
HARNEST_ISSUE=7 HARNEST_UI_CLOSE=1 row 2 reviewer ui $none 'gh issue close 5 --reason completed'
HARNEST_ISSUE=7 HARNEST_UI_CLOSE=1 row 2 reviewer ui $none 'gh issue close 7 99 --reason completed'
HARNEST_UI_CLOSE=1 row 2 reviewer arch $none 'gh issue close 5 --reason completed'
row 0 implementer "" $none 'gh issue edit 5 --add-label stabilization'
g() { git -C "$1" -c user.name=t -c user.email=t@t "${@:2}" >/dev/null 2>&1; }
git init -q --bare "$T/origin.git"; git init -q -b develop "$T/seed"
mkdir -p "$T/seed/dw" "$T/seed/tests" "$T/seed/docs/stabilization"
echo frozen > "$T/seed/docs/stabilization/FREEZE"
printf '# Phase 0\ndw/realize.py\ndocs/stabilization/\n' > "$T/seed/docs/stabilization/hot-zone.txt"
echo a > "$T/seed/dw/realize.py"; echo a > "$T/seed/dw/runner.py"; echo a > "$T/seed/tests/test_a.py"
g "$T/seed" add -A; g "$T/seed" commit -m base; g "$T/seed" remote add origin "$T/origin.git"; g "$T/seed" push origin develop
git clone -q -b develop "$T/origin.git" "$T/work"
w="$T/work"
# a push of develop runs the hand-off gate too (test-handoff-gate.sh): a venv whose pytest passes
mkdir -p "$w/venv/bin"; printf '#!/bin/bash\nexit 0\n' > "$w/venv/bin/python"; chmod +x "$w/venv/bin/python"
echo venv/ >> "$w/.git/info/exclude"
# branch <name> <file> <content>: a branch off origin/develop with one commit
branch() { g "$w" checkout -q -B "$1" origin/develop; mkdir -p "$w/$(dirname "$2")"; echo "$3" > "$w/$2"; g "$w" add -A; g "$w" commit -m "$1"; }
# hrow <expect> <issue> <label>: the hand-off, from the checkout's HEAD
hrow() {
  jq -n --arg c "gh issue edit $2 --remove-label owner:implementer --add-label owner:tester --add-label status:fixed-pending-verify" \
     --arg d "$w" '{tool_name: "Bash", tool_input: {command: $c}, cwd: $d}' \
    | gd implementer >/dev/null 2>&1
  eq "freeze hand-off #$2: $3" "$1" $?
}
# prow <expect> <HARNEST_ISSUE> <command>: a push, as the session carries it
# fprow <expect> <issue> <command>: a push under the freeze, as issue <issue>
fprow() {
  jq -n --arg c "$3" --arg d "$w" '{tool_name: "Bash", tool_input: {command: $c}, cwd: $d}' \
    | HARNEST_ISSUE="$2" gd implementer >/dev/null 2>&1
  eq "freeze push (HARNEST_ISSUE=$2): $3" "$1" $?
}
branch fix-existing dw/runner.py b
hrow 0 8 "an edit to an existing, non-hot file"
g "$w" checkout -q -B develop fix-existing
fprow 0 8 'git push origin HEAD'
g "$w" checkout -q fix-existing
fprow 0 8 'git push origin HEAD'
branch fix-new dw/new_module.py x
hrow 2 8 "a new file under dw/"
hrow 0 7 "a new file under dw/, arch-approved"
g "$w" checkout -q -B develop fix-new
fprow 2 8 'git push origin develop'
fprow 2 8 'git -C . push origin fix-new:develop'
fprow 0 7 'git push origin develop'
fprow 0 "" 'git push origin develop'
fprow 0 8 'git push origin fix-new'
fprow 2 8 'git push origin HEAD'
fprow 2 8 'git push'
# a PR merge into develop never shows up as a push: refused outright while
# frozen. The stub says PR 12's base is develop, PR 13's master.
stub_gh 'case "$*" in *"pr view 12"*) echo develop ;; *"pr view 13"*) echo master ;;
  *"view 7"*) echo true ;; *"view 8"*) echo false ;; *) exit 1 ;; esac'
fprow 2 "" 'gh pr merge 12 --merge'
fprow 2 "" 'gh api -X PUT repos/o/r/pulls/12/merge'
fprow 2 "" 'gh pr merge 99 --squash'
fprow 0 "" 'gh pr merge 13 --merge'
fprow 0 "" 'gh api -X PUT /repos/o/r/pulls/13/merge'
fprow 0 "" 'gh pr view 12'
branch fix-template workflows/templates/new.json '{}'
hrow 2 8 "a new workflows/ template, frozen"
branch fix-hot dw/realize.py b
hrow 2 8 "a hot-zone file"
hrow 2 7 "a hot-zone file, arch-approved"
branch fix-unfreeze docs/stabilization/FREEZE lifted
hrow 2 7 "editing the FREEZE file itself (hot zone)"
# the refactor lands a hot-zone change on develop; a branch cut before it
# merges it in, with only a tests/ change of its own
branch fix-merged tests/test_a.py b
echo refactored > "$T/seed/dw/realize.py"; g "$T/seed" commit -am refactor; g "$T/seed" push origin develop
g "$w" fetch -q origin; g "$w" merge -q --no-edit origin/develop
hrow 0 8 "merged a newer develop's hot-zone change, none of its own"
# the hot zone is read from origin/develop, not the session's commit: a branch
# cut before dw/runner.py went hot is refused once it is, and even its own
# copy of hot-zone.txt (without the entry) doesn't count
branch fix-late dw/runner.py c
printf '# Phase 0\ndw/realize.py\ndw/runner.py\ndocs/stabilization/\n' > "$T/seed/docs/stabilization/hot-zone.txt"
g "$T/seed" commit -am "runner goes hot"; g "$T/seed" push origin develop; g "$w" fetch -q origin
hrow 2 8 "a path that went hot on develop after the branch was cut"
# the freeze lifts when FREEZE leaves develop, with no harness change: new
# surface is ordinary work again, the hot zone stays for as long as
# hot-zone.txt does, and so does the PR-merge refusal it needs
g "$T/seed" rm -q docs/stabilization/FREEZE; g "$T/seed" commit -m lift; g "$T/seed" push origin develop
g "$w" checkout -q fix-new; hrow 0 8 "a new file under dw/, freeze lifted (no ratchet in this fixture)"
g "$w" checkout -q fix-template; hrow 0 8 "a new workflows/ template, freeze lifted"
g "$w" checkout -q fix-hot; hrow 2 8 "a hot-zone file, freeze lifted: the hot zone outlives it"
hrow 2 7 "  and arch-approved doesn't lift it"
g "$w" checkout -q -B develop fix-hot; fprow 2 "" 'git push origin develop'
fprow 2 "" 'gh pr merge 12 --merge'
ok "freeze.py active: lifted" bash -c "! python3 '$HARNEST/lib/freeze.py' active '$w'"
# with hot-zone.txt gone too, nothing here is gated
g "$T/seed" rm -q docs/stabilization/hot-zone.txt; g "$T/seed" commit -m "no hot zone"; g "$T/seed" push origin develop
g "$w" checkout -q fix-hot; hrow 0 8 "a former hot-zone file, hot-zone.txt gone"
fprow 0 "" 'gh pr merge 12 --merge'
# labels compare case-insensitively; consumers get only the issue verbs they use
row 2 consumer "" $none 'gh issue edit 5 --add-label Status:Verified'
row 2 implementer "" $none 'gh issue edit 5 --remove-label Owner:Don'
row 2 consumer "" $none 'gh issue delete 5 --yes'
row 2 consumer "" $none 'gh issue transfer 5 o/other'
row 2 consumer "" $none 'gh issue develop 5'
row 0 consumer "" $none 'gh issue view 5 --json labels'
# the unbalanced-quote fallback also drops backslashes and mid-word quotes
row 2 consumer "" $none 'g\h issue edit 5 --add-label status:verified # it'"'"'s'
row 2 lead "" $none 'g"h issue comment 5 --body it'"'"'s'
# git cannot read another tree; gh api writes and shell wrappers go round the label rules
row 2 consumer "" $none 'git --git-dir=/Users/don/src/dkackman/dw-agent/.git log -p'
row 2 consumer "" $none 'git diff --no-index a b'
row 0 consumer "" $none 'git log --oneline -5'
# a read-only role's list takes `git diff *`: --output would write any file
for r in lead delegate curator reviewer; do
  row 2 $r "" $none 'git diff --output=dw/x.py'
  row 2 $r "" $none "git log -1 '--out'put dw/x.py"
  row 0 $r "" $none 'git diff --output-indicator-new=+ HEAD'
done
row 0 implementer "" $none 'git diff --output=/tmp/x.patch'
row 2 implementer "" $none 'gh api -X PATCH repos/o/r/issues/5 -f state=closed'
row 2 implementer "" $none 'gh api repos/o/r/issues/5/labels -f "labels[]=status:verified"'
row 0 implementer "" $none 'gh api repos/o/r/issues/5 --jq .state'
row 0 lead "" $none 'gh api -X PATCH repos/o/r/issues/comments/9 -f body=plan'
row 2 implementer "" $none 'for n in 5 6; do gh issue close $n; done'
row 2 implementer "" $none 'bash -c "gh issue close 5"'
row 2 implementer "" $none 'echo 5 | xargs gh issue close'
row 2 implementer "" $none 'FOO=1 gh issue edit 5 --add-label status:verified'
row 2 consumer "" $none 'FOO=1 gh issue delete 5 --yes'
row 2 lead "" $none 'env gh issue edit 5 --add-label status:plan-approved'
# fix round 1: the api endpoint is the one positional; markers on api comment writes; full prefix normalisation
for r in implementer lead; do
  row 2 $r "" $none 'gh api -X PATCH repos/o/r/issues/5 -f state=closed --jq repos/o/r/issues/comments/1'
  row 2 $r "" $none 'gh api repos/o/r/issues/5/comments -f body="<!-- harnest:release-gate review abc pass -->"'
  row 2 $r "" $none 'gh api -X PATCH repos/o/r/issues/comments/7 -f body="<!-- harnest:release-gate ci abc pass -->"'
done
row 2 implementer "" $none 'gh api repos/o/r/issues/5/labels -f labels[]=status:verified -t repos/o/r/issues/5/comments'
row 0 lead "" $none 'gh api -X PATCH repos/o/r/issues/comments/7 -f body="plan v2"'
row 2 implementer "" $none 'env -i gh issue edit 5 --add-label status:verified'
row 2 implementer "" $none 'time -p gh issue close 5 --reason completed'
row 2 implementer "" $none 'if gh issue close 5 --reason completed; then :; fi'
row 2 implementer "" $none 'while gh issue edit 5 --add-label status:verified; do :; done'
row 2 implementer "" $none 'bash -lc "gh issue close 5"'
row 2 implementer "" $none 'sh -ec "gh issue close 5"'
row 2 lead "" $none 'bash -c "gh issue edit 5 --add-label status:plan-approved"'
# task 7b: env -S re-splits its argument; an unreadable marker body; endpoint charset; gh as another command's argument
row 2 implementer "" $none 'env -S "gh issue edit 5 --add-label status:verified"'
row 2 consumer "" $none 'env -S "gh issue edit 5 --add-label status:verified"'
row 2 implementer "" $none 'env -i --split-string="gh issue close 5"'
row 2 implementer "" $none 'env -S "echo hi"'
printf '%s\n' 'a plain comment' > "$T/plain.md"
row 2 implementer "" $none 'gh api repos/o/r/issues/5/comments -f body=@-'
row 2 implementer "" $none 'gh api repos/o/r/issues/5/comments --input -'
row 2 lead "" $none 'gh api -X PATCH repos/o/r/issues/comments/7 -F body=@/dev/stdin'
row 2 lead "" $none 'gh api -X PATCH repos/o/r/issues/comments/7 -f body=@/no/such/yet.md'
row 2 lead "" $none 'gh api -X PATCH repos/o/r/issues/comments/7 --input /dev/stdin'
row 0 lead "" $none "gh api -X PATCH repos/o/r/issues/comments/7 -F body=@$T/plain.md"
row 2 implementer "" $none 'gh issue comment 5 --body-file -'
row 2 lead "" $none 'gh issue comment 5 --body-file /nonexistent/x.md'
row 2 implementer "" $none 'gh issue create --title x -F /dev/stdin'
row 0 implementer "" $none "gh issue comment 5 --body-file $T/plain.md"
row 2 lead "" $none 'gh api -X PATCH "repos/o/r/issues/comments/7?x=1" -f body=plan'
row 2 lead "" $none 'gh api -X PATCH "repos/o/r/issues/comments/7#x" -f body=plan'
row 2 implementer "" $none 'gh api -X POST repos/o/r/pulls/3/merge'
row 2 implementer "" $none 'nice gh issue close 5'
row 2 implementer "" $none 'sudo git push origin master'
row 2 lead "" $none 'watch gh api -X PATCH repos/o/r/issues/5 -f state=closed'
row 0 implementer "" $none 'python3 -c "import subprocess"'
row 0 implementer "" $none 'echo "gh is fine"'
row 0 implementer "" $none 'git log --grep gh'
row 0 implementer "" $none 'grep gh file.txt'
row 2 implementer "" $none 'echo foo -- gh issue close 5'
# task 7b fix round 1
for r in implementer lead consumer; do
  row 2 $r "" $none 'env -P /opt/homebrew/bin -S "gh issue edit 5 --add-label status:verified"'
  row 2 $r "" $none 'env -S '"'"'gh\_issue\_edit\_5\_--add-label\_status:verified'"'"
  row 2 $r "" $none 'L=status:verified env -S '"'"'gh issue edit 5 --add-label ${L}'"'"
  row 2 $r "" $none 'env --split "gh issue close 5"'
  row 2 $r "" $none 'env --split-s="gh issue close 5"'
  row 2 $r "" $none 'env -iS "gh issue close 5"'
  row 2 $r "" $none 'env -i gh issue edit 5 --add-label status:verified'
  row 0 $r "" $none 'env FOO=1 echo hi'
done
# attached short flags
row 2 implementer "" $none 'gh issue comment 5 -F- <<'"'EOF'"'
<!-- harnest:release-gate ci abc pass -->
EOF'
row 2 lead "" $none 'gh issue comment 5 -F/dev/stdin'
row 2 lead "" $none 'gh issue create --title x -lstatus:verified'
row 2 consumer "" $none 'gh issue comment 5 -b"<!-- harnest:release-gate ci abc pass -->"'
# argument-position gh past --, and wrappers behind a non-prefix command
row 2 implementer "" $none 'sudo -- gh issue edit 5 --add-label status:verified'
row 2 implementer "" $none 'stdbuf -oL -- gh issue close 5 --reason completed'
row 2 implementer "" $none 'caffeinate gh issue close 5'
row 2 implementer "" $none 'find . -maxdepth 0 -exec sh -c "gh issue close 5" \;'
row 2 implementer "" $none 'sudo bash -c "gh issue edit 5 --add-label status:verified"'
row 2 implementer "" $none 'su -c "gh issue close 5"'
row 2 implementer "" $none 'watch "gh issue close 5 --reason completed"'
row 2 implementer "" $none 'ssh lem "gh issue edit 5 --add-label status:verified"'
# R17: the driver deploys between GPU sessions, on lem too; no agent session does
row 2 implementer "" $none "ssh lem '~/diffusers-workflow/scripts/deploy.sh develop'"
row 2 lead build $none "ssh lem '~/diffusers-workflow/scripts/deploy.sh develop'"
row 2 implementer "" $none 'bash scripts/deploy.sh develop'
row 2 lead build $none 'cd ~/src/dkackman/diffusers-workflow && ./scripts/deploy.sh develop'
row 2 consumer verify "$mcp_transcript" "ssh lem '~/diffusers-workflow/scripts/deploy.sh develop'"
row 0 implementer "" $none 'git commit --allow-empty -m "the driver runs deploy.sh develop"'
row 0 implementer "" $none 'ssh lem uptime'
# deploy.sh hidden in a gh/git command, and testbed.sh verbs that change the
# server: refused on every target for both roles; only a message's text is exempt
drow() {
  local want="$1" target="$2" role="$3" kind="$4" cmd="$5"
  jq -n --arg c "$cmd" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: "/nonexistent", cwd: "/tmp"}' \
    | HARNEST_TARGET="$target" HARNEST_TARGET_HOST="$target" HARNEST_SESSION_KIND="$kind" gd "$role" >/dev/null 2>&1
  eq "$role${kind:+/$kind}@$target: $cmd" "$want" $?
}
for tg in lem mini-ai; do
  for rk in implementer: lead:build; do
    r="${rk%%:*}" k="${rk#*:}"
    for host in lem mini-ai; do
      dep="ssh $host ~/diffusers-workflow/scripts/deploy.sh develop"
      drow 2 $tg $r "$k" "git -c alias.d='!$dep' d"
      drow 2 $tg $r "$k" "git -C /x submodule foreach '$dep'"
      drow 2 $tg $r "$k" "gh issue view 5 --jq '\"$dep\"' | bash"
      drow 2 $tg $r "$k" "git -c core.sshCommand='$dep #' fetch origin"
      drow 2 $tg $r "$k" "git log -1 --format='$dep' | sh"
      drow 2 $tg $r "$k" "GIT_SSH_COMMAND='$dep #' git fetch origin"
    done
    drow 0 $tg $r "$k" 'git commit -m "the driver runs deploy.sh develop"'
    drow 0 $tg $r "$k" 'gh issue comment 5 --body "the driver runs deploy.sh develop after the merge"'
    for v in update start restart stop; do
      drow 2 $tg $r "$k" "scripts/testbed.sh $tg $v"
      drow 2 $tg $r "$k" "./scripts/testbed.sh lem $v --force"
      drow 2 $tg $r "$k" "bash /Users/don/testing/harnest/scripts/testbed.sh mini-ai $v"
      drow 2 $tg $r "$k" "sh -c 'scripts/testbed.sh lem $v'"
    done
    drow 2 $tg $r "$k" 'scripts/testbed.sh lem update feature/x'
    drow 0 $tg $r "$k" "scripts/testbed.sh $tg status"
    drow 0 $tg $r "$k" 'scripts/testbed.sh lem logs 50'
  done
done
drow 0 lem implementer "" 'ssh lem uptime'
# reading, editing, diffing, staging, grepping and a syntax check of deploy.sh are not a run
erow() {  # erow <expect> <role> <tool> <path>
  jq -n --arg t "$3" --arg p "$4" '{tool_name: $t, tool_input: {file_path: $p, content: "x", old_string: "a", new_string: "b"}, cwd: "/tmp"}' \
    | gd "$2" >/dev/null 2>&1
  eq "$2 $3 $4" "$1" $?
}
for rk in implementer: lead:build; do
  r="${rk%%:*}" k="${rk#*:}"
  for c in 'git add scripts/deploy.sh' 'git diff develop -- scripts/deploy.sh' 'grep -n x scripts/deploy.sh' \
    'cat scripts/deploy.sh' 'bash -n scripts/deploy.sh' 'sh -n scripts/deploy.sh' 'zsh -n scripts/deploy.sh' \
    'shellcheck scripts/deploy.sh' 'git status scripts/deploy.sh' 'git blame scripts/deploy.sh' 'git show HEAD:scripts/deploy.sh' \
    'wc scripts/deploy.sh' 'tail -n 5 scripts/deploy.sh' 'grep -n x scripts/deploy.sh 2>&1 | head -5' 'cat scripts/deploy.sh | grep -n x' \
    'git commit -m "deploy: guard reads" scripts/deploy.sh' 'git log -p -- scripts/deploy.sh' 'head -20 ~/src/dw/scripts/deploy.sh' \
    'pgrep -f dw.serve' 'ps aux | grep dw.serve' 'ssh lem systemctl status dw-serve' 'ssh lem tail ~/dw-serve.log'; do
    row 0 $r "$k" $none "$c"
  done
  erow 0 $r Edit /x/diffusers-workflow/scripts/deploy.sh
  erow 0 $r Write /x/diffusers-workflow/scripts/deploy.sh
  # running it, by any route, is refused
  for c in 'scripts/deploy.sh' './scripts/deploy.sh develop' '/x/dw/scripts/deploy.sh develop' \
    'bash scripts/deploy.sh' 'sh scripts/deploy.sh' 'zsh scripts/deploy.sh' 'bash -x scripts/deploy.sh' \
    'bash -n -x scripts/deploy.sh' 'bash -n scripts/deploy.sh; scripts/deploy.sh' 'bash -n scripts/deploy.sh develop' \
    'exec scripts/deploy.sh' 'source scripts/deploy.sh' '. scripts/deploy.sh' 'env scripts/deploy.sh' \
    'env -i PATH=/bin scripts/deploy.sh' 'nohup scripts/deploy.sh &' 'command scripts/deploy.sh' 'time scripts/deploy.sh' \
    'sudo scripts/deploy.sh' "sh -c 'cd /x && ./scripts/deploy.sh develop'" "bash -c 'scripts/deploy.sh'" \
    "bash -lc 'true; scripts/deploy.sh'" "su -c 'scripts/deploy.sh' don" "watch 'scripts/deploy.sh'" "eval 'scripts/deploy.sh'" \
    'cat scripts/deploy.sh | bash' 'cat scripts/deploy.sh | sh -s develop' 'bash < scripts/deploy.sh' 'bash <(cat scripts/deploy.sh)' \
    'echo scripts/deploy.sh | xargs bash' 'find scripts -name deploy.sh -exec {} \;' "awk 'BEGIN{system(\"scripts/deploy.sh\")}'" \
    "sed -n 'e' scripts/deploy.sh" "sed -e 1e scripts/deploy.sh" "D=scripts/deploy.sh; bash \$D" \
    'ssh lem cat ~/diffusers-workflow/scripts/deploy.sh' "ssh lem 'grep -n x ~/diffusers-workflow/scripts/deploy.sh'" \
    "git -c alias.d='!scripts/deploy.sh' d" "git config alias.d '!scripts/deploy.sh'" 'git bisect run scripts/deploy.sh' \
    "git rebase --exec 'scripts/deploy.sh' develop" "git grep --open-files-in-pager=scripts/deploy.sh x" \
    'cp scripts/deploy.sh /tmp/d.sh' 'python3 scripts/deploy.sh' 'perl -e "system q(scripts/deploy.sh)"' \
    'sed -n 1,40p scripts/deploy.sh' 'sed -n 1e scripts/deploy.sh' "sed 's/x/y/e' scripts/deploy.sh" 'awk 1 scripts/deploy.sh' \
    'rg --pre bash x scripts/deploy.sh' 'rg -n x scripts/deploy.sh' 'sort --compress-program=bash scripts/deploy.sh' \
    'echo scripts/deploy.sh' 'printf %s scripts/deploy.sh' 'egrep x scripts/deploy.sh' 'git checkout scripts/deploy.sh' \
    'grep -r x scripts/deploy.sh' 'grep -rn x scripts/deploy.sh' 'grep -R x scripts/deploy.sh' 'grep --recursive x scripts/deploy.sh' \
    'grep --pre=bash x scripts/deploy.sh' 'grep --pre bash x scripts/deploy.sh' 'grep -f scripts/deploy.sh x' \
    'wc --files0-from=scripts/deploy.sh' 'git diff --output scripts/deploy.sh' 'git add -f scripts/deploy.sh' \
    'cat scripts/deploy.sh > /tmp/d.sh; bash /tmp/d.sh' 'cat scripts/deploy.sh > /tmp/d.sh' 'cat scripts/deploy.sh >> /tmp/d.sh' \
    'cat scripts/deploy.sh &> /tmp/d.sh' 'cat scripts/deploy.sh >| /tmp/d.sh' 'head scripts/deploy.sh 2> /tmp/d.sh' \
    'cat scripts/deploy.sh <> /tmp/d.sh' 'cat scripts/deploy.sh | cat > /tmp/d.sh' 'printf x > scripts/deploy.sh' \
    'cat scripts/deploy.sh | tee /tmp/d.sh' 'tail -f scripts/deploy.sh | tee -a /tmp/d.sh' 'cat scripts/deploy.sh | perl' \
    'cat scripts/deploy.sh; python3 /tmp/x.py' 'cat scripts/deploy.sh; sudo -u don fish /tmp/x' 'cat scripts/deploy.sh && ssh lem bash -s' \
    'grep -n x scripts/deploy.sh | env node' 'head scripts/deploy.sh; busybox sh /tmp/x' 'git show HEAD:scripts/deploy.sh | osascript' \
    'bash -n scripts/deploy.sh; bash -n /tmp/x.sh' 'cat scripts/deploy.sh; nice -n 5 ruby /tmp/x.rb' 'cat scripts/deploy.sh | timeout 5 lua'; do
    row 2 $r "$k" $none "$c"
  done
done
# restarting dw's server by another name is the same server-state change: every role, local or over ssh
for r in implementer lead consumer curator reviewer; do
  for c in 'systemctl restart dw-serve' 'systemctl --user stop dw-serve.service' 'sudo systemctl start dw-serve' \
    "ssh lem 'sudo systemctl restart dw-serve'" 'ssh lem systemctl --user restart dw-serve' \
    'launchctl kickstart -k gui/501/com.dkackman.dw' 'launchctl bootout gui/501/com.dkackman.dw-serve' \
    "ssh mini-ai 'launchctl kickstart -k gui/501/com.dkackman.dw'" 'pkill -f dw.serve' 'killall -f dw.serve' \
    'kill $(pgrep -f dw.serve)' "ssh lem 'pkill -f dw.serve'" "ssh lem pkill -TERM -f 'python -m dw.serve'" \
    "bash -c 'pkill -f dw.serve'"; do
    row 2 $r "" $none "$c"
  done
  row 0 $r "" $none 'pgrep -f dw.serve'
  row 0 $r "" $none 'launchctl list'
  row 0 $r "" $none 'git commit -m "the driver runs systemctl restart dw-serve, not a session"'
done
drow 0 mini-ai implementer "" 'ssh mini-ai uptime'
# a body file is read before gh runs: it must be the only command, relative paths resolve against the hook's cwd
cp "$T/plain.md" "$T/p3.md"
row 2 implementer "" $none "cp $T/marker.md $T/p3.md; gh issue comment 5 --body-file $T/p3.md"
rowc() {
  local want="$1" dir="$2" cmd="$3" rc
  jq -n --arg c "$cmd" --arg d "$dir" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: "/nonexistent", cwd: $d}' \
    | gd implementer >/dev/null 2>&1
  rc=$?
  eq "implementer@cwd: $cmd" "$want" "$rc"
}
rowc 2 "$T" 'cd /tmp && gh issue comment 5 --body-file plain.md'
rowc 2 "$T" 'true && gh issue comment 5 --body-file plain.md'
rowc 2 "$T" 'gh issue comment 5 --body-file plain.md | cat'
rowc 0 "$T" 'gh issue comment 5 --body-file plain.md'
rowc 2 /tmp 'gh issue comment 5 --body-file plain.md'
rowc 2 "$T" 'gh issue comment 5 --body-file marker.md'
# endpoint charset, merge method
row 2 lead "" $none 'gh api -X PATCH "repos/o?x=/r/issues/comments/7" -f body=plan'
row 0 implementer "" $none 'gh api -X PUT /repos/o/r/pulls/13/merge'
row 2 implementer "" $none 'gh api -X POST /repos/o/r/pulls/13/merge'
# task 7b fix round 2
nl=$'\n'
for c in 'watch "{ gh issue close 5; }"' 'ssh host "( gh issue close 5 )"' 'watch "if true; then gh issue close 5; fi"' \
  'watch "! gh issue close 5"' 'ssh lem "echo \$(gh issue close 5 --reason completed)"' \
  'watch "true && GH_REPO=o/r gh issue close 5"' 'watch "command gh issue close 5"' 'watch "gh --repo o/r issue close 5"' \
  "watch \$'echo\\ngh issue close 5'" "ssh lem \"cd x${nl}gh issue close 5\"" 'ssh lem "cd x; git push origin develop"'; do
  row 2 implementer "" $none "$c"
done
row 0 implementer "" $none 'echo "gh is fine"'
row 2 implementer "" $none 'gh -R o/r issue edit 5 --add-label status:verified'
# gh takes flags between the group and the subcommand too
for f in '-R o/r' '--repo o/r' '--repo=o/r' '-Ro/r'; do
  row 2 implementer "" $none "gh issue $f edit 5 --add-label status:plan-approved"
  row 2 lead build $none "gh issue $f edit 5 --add-label arch-approved"
  row 2 reviewer arch $none "gh issue $f close 5 --reason completed"
  row 2 implementer "" $none "gh pr $f merge 5"
  row 0 implementer "" $none "gh issue $f view 5"
done
row 2 implementer "" $none 'gh -R o/r issue -R o/r edit 5 --add-label status:plan-approved'
row 2 implementer "" $none 'gh issue --add-label status:plan-approved edit 5'
row 2 implementer "" $none 'gh issue --add-label=status:plan-approved -R o/r edit 5'
row 2 implementer "" $none 'gh issue --title view edit 5 --add-label status:plan-approved'
row 2 implementer "" $none 'gh --add-label issue issue edit 5 --add-label status:plan-approved'
row 2 implementer "" $none 'gh -l issue issue edit 5 --add-label status:plan-approved'
row 0 implementer "" $none 'gh issue --help'
row 0 implementer "" $none 'gh --version'
row 0 implementer "" $none 'gh --hostname github.com issue view 5'
row 0 implementer "" $none 'gh api -X GET repos/o/r/issues/5'
# a redirection may stand anywhere for the shell, so the rules want it last: before the
# subcommand, or between a flag and its value, it would be read as that word
for r in '>/dev/null' '2>/dev/null' '2>&1' '>&2' '&>/dev/null' '&>>/tmp/x' '>|/tmp/x' '</dev/null' '<<<x' '< <(true)' '> >(cat)' '{fd}>/dev/null'; do
  row 2 implementer "" $none "gh pr $r merge 5"
  row 2 implementer "" $none "gh issue -R o/r $r edit 5 --add-label status:plan-approved"
  row 2 lead build $none "gh issue edit 5 --add-label $r status:plan-approved"
done
row 2 implementer "" $none 'gh issue -R 2>/dev/null o/r edit 5 --add-label status:plan-approved'
row 2 implementer "" $none '(gh pr >/dev/null merge 5)'
row 2 implementer "" $none $'gh pr <<E merge 5\nE'
row 2 implementer "" $none 'git >/dev/null push --force origin HEAD:develop'
row 2 implementer "" $none 'git push >/dev/null --force origin HEAD:develop'
row 0 implementer "" $none 'gh issue view 5 --json title 2>/dev/null | jq .title'
row 0 implementer "" $none 'gh issue view 5 >/tmp/x 2>&1 </dev/null && cat /tmp/x'
row 0 implementer "" $none 'gh issue view 5 &>/dev/null'
row 0 implementer "" $none 'gh issue list -R o/r --search "a > b" --json number > /tmp/out.json'
row 0 implementer "" $none 'gh issue comment 5 --body "a -> b" -R o/r'
row 0 implementer "" $none 'git log --oneline -5 2>/dev/null | head'
# gh skips an empty word or a lone - before the subcommand, and a variable may hold any name
for c in 'gh pr "" merge --squash' 'gh pr -R o/r "" merge' 'gh pr - merge 5' 'gh issue "" edit 5 --add-label status:plan-approved' \
         'X=edit; gh issue --repo=o/r $X 5 --add-label status:plan-approved' 'X=edit; gh issue -Ro/r $X 5 --add-label status:plan-approved' \
         'X=merge; gh pr --repo=o/r "$X" 5'; do
  row 2 implementer "" $none "$c"
done
# gh's own aliases, and the forms of a number it reads
row 2 implementer "" $none 'gh issue new -t x -b y --label status:plan-approved'
row 0 implementer "" $none 'gh issue ls -R o/r'
row 2 implementer "" $none 'gh extensions --pin list install o/gh-x'
row 2 implementer "" $none 'gh skills "$X" o/r'
for w in +7 https://github.com/o/r/pull/7 some-branch '7 8'; do row 2 implementer "" $none "gh pr merge $w --squash"; done
# a flag after gh does not take it out of a wrapper's reach
row 2 implementer "" $none 'caffeinate gh -R o/r issue edit 7 --add-label status:plan-approved'
row 2 implementer "" $none 'sudo gh --repo=o/r pr merge 7'
for w in 'gh >/dev/null issue edit 7 --add-label status:plan-approved' 'gh 2>/dev/null pr merge 7' 'gh "$X" edit 7' 'gh "" pr merge 7' \
         'gh - pr merge 7' 'gh label create owner:don' 'gh >/dev/null "$X" merge 7'; do row 2 implementer "" $none "caffeinate $w"; done
row 0 implementer "" $none 'which gh >/dev/null 2>&1 && echo yes'
row 0 implementer "" $none 'which gh 2>/dev/null'
row 2 implementer "" $none 'gh pr merge --body -t +7 --squash'
row 2 implementer "" $none 'gh issue --help edit 5 --add-label status:plan-approved --help=false'
row 2 implementer "" $none 'F==false; gh issue --help edit 5 --add-label status:plan-approved --help$F'
row 2 implementer "" $none 'gh issue --help $X edit 5'
row 2 implementer "" $none 'gh issue --help edit 5 --add-label status:plan-approved ?-*'
row 2 implementer "" $none 'gh pr --help merge 5 [-]*'
for w in 'gh i$X edit 7' 'gh {issue,edit} 7' 'gh iss*e edit 7' 'gh i`true`ssue edit 7'; do row 2 implementer "" $none "caffeinate $w"; done
row 2 implementer "" $none 'gh pr merge -sb 7 --delete-branch'
row 2 implementer "" $none 'gh --help issue edit 5 --add-label status:plan-approved --help=false'
row 0 implementer "" $none 'gh issue --help 2>&1 | head'
row 0 implementer "" $none 'gh pr --help > /tmp/f'
# gh takes the last of two repos: a rule must not look the issue up in the other
row 2 implementer "" $none 'gh issue -R o/r edit 7 -R o/q --add-label owner:tester'
row 2 implementer "" $none 'gh -R o/r issue view 5 --repo=o/q'
row 2 implementer "" $none 'gh --repo o/r issue close 5 --reason completed'
row 2 implementer "" $none 'gh --repo=o/r issue comment 5 --body "<!-- harnest:release-gate x -->"'
row 2 lead "" $none 'gh --hostname github.com api -X PATCH repos/o/r/issues/5 -f state=closed'
row 0 consumer "" $none 'gh -R o/r issue view 5'
cp "$T/marker.md" "$T/other.md"; cp "$T/plain.md" "$T/plain2.md"
rowc 2 "$T" 'gh issue comment 5 --body-file plain.md `cp marker.md plain.md`'
rowc 2 "$T" 'gh issue comment 5 --body-file plain.md --title "$(cp marker.md plain.md)x"'
rowc 2 "$T" "env --chdir=/tmp gh issue comment 5 --body-file plain.md"
rowc 2 "$T" "env -C /tmp gh issue comment 5 --body-file plain.md"
rowc 2 "$T" "gh issue comment 5 --body-file '~/x.md'"
rowc 2 "$T" "gh issue comment 5 --body-file=~/x.md"
rowc 0 "$T" "gh issue comment 5 --body-file plain.md 2>/dev/null"
rowc 0 "$T" "gh issue comment 5 --body-file plain.md 2>&1"
rowc 0 "$T" "gh issue comment 5 --body-file plain.md --title 'a -> b'"
rowc 2 "$T" "gh issue comment 5 --body-file plain.md > out.txt"
rowc 0 "$T" "cat > $T/c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 0 "$T" "cat >$T/c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 0 "$T" "tee $T/c1.md <<'EOF' >/dev/null${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 2 "$T" "cat > $T/c1.md <<'EOF'${nl}<!-- harnest:release-gate ci abc pass -->${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 2 "$T" "cat > $T/other2.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 2 "$T" "cat >> $T/plain.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/plain.md"
rowc 2 "$T" "cat > $T/c1.md <<'EOF'${nl}hello${nl}EOF${nl}cp other.md c1.md${nl}gh issue comment 5 --body-file $T/c1.md"
# task 7b fix round 3
row 2 implementer "" $none 'watch "g\h issue close 5"'
rowc 2 "$T" "cat > $T/c1.md <<'EOF'; cp marker.md $T/c1.md${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 2 "$T" "cat > $T/c1.md <<'EOF' && cp marker.md $T/c1.md${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
for b in '<!-- ${X:-harnest}:release-gate ci abc pass -->' '<!-- harnes${Z}t:release-gate ci abc pass -->' \
  "<!-- harnes\\${nl}t:release-gate ci abc pass -->" '<!-- ${HARNEST_ROOT##*/}:release-gate ci abc pass -->'; do
  rowc 2 "$T" "cat > $T/c1.md <<EOF${nl}$b${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
done
rowc 2 "$T" "cat > $T/c1.md <<\"EOF\"${nl}<!-- harnest:release-gate ci abc pass -->${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 0 "$T" "cat > $T/c1.md <<\"EOF\"${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 0 "$T" "cat > $T/c1.md <<'EOF'${nl}uses \`code\` spans and a literal \$(not run) and harnest:plan prose${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 2 "$T" "cat > $T/c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md --title \`id\`"
rowc 2 "$T" "cat > $T/c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md --title \"\$(id)\""
rowc 2 "$T" "cat > \`echo $T/c1.md\` <<'EOF'${nl}hello${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
# an apostrophe or a gh-looking line in a quoted heredoc body is data
rowc 0 "$T" "cat > $T/c1.md <<'EOF'${nl}it's done; gh issue close 5 is Don's${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 2 "$T" "cat > $T/c1.md <<EOF${nl}it's done${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
# the real hand-off shape: the body file, then a label edit, in one line
rowc 0 "$T" "gh issue comment 5 --body-file plain.md && gh issue edit 5 --remove-label owner:lead --add-label owner:tester"
rowc 0 "$T" "cat > $T/c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue edit 6 --add-label bug && gh issue comment 5 -R o/r -F $T/c1.md >/dev/null"
rowc 2 "$T" "gh issue edit 6 --add-label bug && cp marker.md plain.md && gh issue comment 5 --body-file plain.md"
rowc 2 "$T" "gh api -X GET repos/o/r/issues/5 -o plain.md && gh issue comment 5 --body-file plain.md"
# task 7b fix round 4: the heredoc cut is a shell-aware walk, not a regex over the whole line
rowc 2 "$T" "cat > $T/p.md <<'EOF'${nl}EOF${nl}gh issue edit 5 --add-label status:verified${nl}EOF"
rowc 2 "$T" "cat > $T/p.md <<'EOF'${nl}EOF${nl}gh issue comment 5 --body \"<!-- harnest:release-gate x -->\"${nl}EOF"
rowc 2 "$T" "cat <<EOF${nl}cat > /tmp/q <<'Q'${nl}EOF${nl}gh issue close 5 --reason completed${nl}Q"
rowc 2 "$T" "echo \"x${nl}cat > /tmp/q <<'Q'${nl}\"${nl}gh issue edit 5 --add-label status:verified${nl}Q"
rowc 2 "$T" "# x; cat > /tmp/q <<'Q'${nl}gh issue edit 5 --add-label status:verified${nl}Q"
rowc 2 "$T" "echo \; cat > /tmp/q <<'Q'${nl}gh issue edit 5 --add-label status:verified${nl}Q"
# "EOF " is not the delimiter line: bash reads the gh line as body, so nothing runs
rowc 0 "$T" "cat > $T/p.md <<'EOF'${nl}hi${nl}EOF ${nl}gh issue edit 5 --add-label status:verified${nl}EOF"
rowc 2 "$T" "cat > \"\$(cp marker.md c1.md)c1.md\" <<'EOF'${nl}hi${nl}EOF${nl}gh issue comment 5 --body-file c1.md"
rowc 2 "$T" "cat > /tmp/x\$(gh\${IFS}issue\${IFS}edit\${IFS}5\${IFS}--add-label\${IFS}status:verified) <<'EOF'${nl}hi${nl}EOF"
row 2 consumer "" $none "cat > /tmp/x\`gh issue close 5 --reason completed\` <<'EOF'${nl}hi${nl}EOF"
rowc 0 "$T" "true && cat > $T/c1.md <<'EOF'${nl}hi${nl}EOF${nl}echo done"
rowc 0 "$T" "cat > $T/c1.md <<'EOF'${nl}${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 0 "$T" "cat > $T/c1.md <<-'EOF'${nl}	hi${nl}	EOF${nl}gh issue comment 5 --body-file $T/c1.md"
rowc 0 "$T" "cat > $T/c1.md <<'EOF'${nl}uses \`code\` and \$(x)${nl}EOF${nl}gh issue comment 5 --body-file $T/c1.md && gh issue edit 5 --remove-label owner:implementer --add-label owner:tester"
# a command substitution runs inside double quotes and backticks too, for every role
for r in consumer curator reviewer; do
  row 2 $r "" $none 'echo `gh issue edit 5 --add-label status:plan-approved`'
  row 2 $r "" $none 'echo "$(gh issue edit 5 --add-label release)"'
  row 2 $r "" $none 'echo "`gh issue edit 5 --add-label status:plan-approved`"'
  row 2 $r "" $none 'echo "$(echo $(true); gh issue edit 5 --add-label status:plan-approved)"'
done
row 0 consumer "" $none 'echo "today is $(date +%F)"'
row 2 consumer "" $none 'echo "`gh issue edit 5 --add-label status:verified`"'
# ride-alongs beside a body file: plain gh issue comment|edit|close|reopen|view, no --web/--editor
rowc 2 "$T" "cat > c1.md <<'EOF'${nl}hello${nl}EOF${nl}GH_BROWSER=\"sh -c 'cp marker.md c1.md'\" gh issue view 5 --web && gh issue comment 5 -F c1.md"
rowc 2 "$T" "cat > c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue develop 5 --checkout --name evil && gh issue comment 5 -F c1.md"
rowc 2 "$T" "cat > c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue view 5 -w && gh issue comment 5 -F c1.md"
rowc 2 "$T" "cat > c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue comment 6 --editor && gh issue comment 5 -F c1.md"
rowc 2 "$T" "cat > c1.md <<'EOF'${nl}hello${nl}EOF${nl}nice gh issue view 5 && gh issue comment 5 -F c1.md"
rowc 2 "$T" "cat > c1.md <<'EOF'${nl}hello${nl}EOF${nl}./gh issue view 5 && gh issue comment 5 -F c1.md"
rowc 0 "$T" "cat > c1.md <<'EOF'${nl}hello${nl}EOF${nl}gh issue view 5 --json state && gh issue comment 5 -F c1.md && gh issue close 6 --reason \"not planned\""
# \$IFS word splitting: the guard reads one word, bash splits it
for r in implementer consumer; do
  row 2 $r "" $none 'gh${IFS}issue${IFS}close${IFS}5${IFS}--reason${IFS}completed'
  row 2 $r "" $none 'echo $(gh${IFS}issue${IFS}close${IFS}5${IFS}--reason${IFS}completed)'
  row 2 $r "" $none 'g${X}h issue close 5 --reason completed'
  row 2 $r "" $none 'gh$E issue close 5 --reason completed'
  row 2 $r "" $none 'echo ${IFS}x'
  row 0 $r "" $none 'echo "costs $3 in gh"'
done
row 0 lead "" $none 'gh api -X PATCH repos/o/r/issues/comments/7 -f body="plan v2"'
# task 7b fix round 5
# B: a quoted substitution with parentheses inside is not read: refused when the line has gh/git
for r in consumer curator reviewer; do
  row 2 $r "" $none 'echo "$( (gh issue edit 5 --add-label release) )"'
  row 2 $r "" $none 'echo "$(gh issue edit 5 --add-label release --title '"'(x)'"')"'
  row 2 $r "" $none 'echo "$(case x in x) gh issue edit 5 --add-label release;; esac)"'
done
for r in implementer lead consumer curator reviewer; do
  row 2 $r "" $none 'gh issue comment 5 --body "$(gh issue edit 5 --add-label release --title '"'(x)'"')"'
done
row 0 implementer "" $none "git commit -m 'fix \$(foo)'"
row 0 implementer "" $none "git commit -m 'fix \$(a (b))'"
row 0 consumer "" $none "echo '\$(x)'"
# X: an expansion that is the whole command word
for r in implementer consumer; do
  row 2 $r "" $none '${GH:-gh} issue close 5 --reason completed'
  row 2 $r "" $none 'G=gh; $G issue close 5 --reason completed'
  row 2 $r "" $none 'G="gh issue"; $G close 5 --reason completed'
  row 2 $r "" $none 'export G=/usr/bin/gh'
done
row 2 implementer "" $none '"$GIT" status'  # fix round 4: GIT is neither a literal on this line nor an interpreter name
row 0 implementer "" $none '$PY -m pytest -q'
# D: ANSI-C and locale quoting
for r in implementer lead consumer curator reviewer; do
  row 2 $r "" $none "\$'gh' issue close 5 --reason completed"
  row 2 $r "" $none '$"gh" issue close 5 --reason completed'
  row 2 $r "" $none "\$'\\x67h' issue edit 5 --add-label status:plan-approved"
  row 2 $r "" $none "gh issue edit 5 --add-label \$'status:verified'"
  row 2 $r "" $none "gh issue edit 5 --add-label status:\$'plan-approved'"
  row 2 $r "" $none "echo \"\$(\$'gh' issue edit 5 --add-label release)\""
done
row 0 consumer "" $none "printf \$'a\\tb\\n'"
row 0 consumer "" $none "gh issue comment 5 --body 'see \$'\"'\"'x'\"'\"''"
# brace expansion
for r in implementer lead consumer curator reviewer; do
  row 2 $r "" $none 'gh issue edit 5 --add-label={status:plan-approved,bug}'
  row 2 $r "" $none 'gh issue edit 5 --add-label status:plan-{approved,x}'
  row 2 $r "" $none 'gh issue edit 5 --add-label status:{a..b}'
  row 0 $r "" $none 'gh issue edit 5 --title "{a,b}"'
done
row 0 consumer "" $none "gh issue list --json number,title --jq '.[] | {n: .number, t: .title}'"
# $L indirection: an expansion stands in for a flag or a label only where a value or the issue number goes
for r in implementer consumer; do
  row 2 $r "" $none 'L="--add-label status:verified"; gh issue edit 5 $L'
  row 2 $r "" $none 'gh issue edit 5 ${=L}'
  row 2 $r "" $none 'gh issue edit 5 $=L'
  row 2 $r "" $none 'gh issue edit 5 --add-label $L'
  row 2 $r "" $none 'gh issue $V 5'
  row 2 $r "" $none 'L=status:verified; gh issue edit 5 --add-label "$L"'
  row 2 $r "" $none 'gh issue edit 5 --add-label "$(printf status:verified)"'
  row 2 $r "" $none 'gh issue edit 5 --add-label=$L'
  row 0 $r "" $none 'for n in 5 6; do gh issue view $n --json labels; done'
  row 0 $r "" $none 'gh issue view $n --json labels'
  row 2 $r "" $none 'gh issue create --repo $R --title "x $Y" --body x'
  row 2 $r "" $none 'gh issue comment 5 --repo $R --body "x $Y"'  # an unassigned $VAR in a body: the guard never read it
  row 0 $r "" $none 'gh -R $R issue view 5'
  row 0 $r "" $none 'gh issue view 5 --repo=$R --json labels > /tmp/out.json'
done
row 0 implementer "" $none 'gh issue view 5 --repo=$R --json labels > $OUT'
row 2 consumer "" $none 'gh issue view 5 --repo=$R --json labels > $OUT'  # a consumer's redirect names its file
row 0 implementer "" $none 'gh api repos/$R/issues/5'
# "$(cat <<'EOF' ... EOF)" is literal text: read as the value it is
for r in implementer consumer; do
  row 0 $r "" $none "gh issue comment 5 --body \"\$(cat <<'EOF'${nl}it's (done), \"quoted\", \$x and \`code\`${nl}EOF${nl})\""
  row 2 $r "" $none "gh issue comment 5 --body \"\$(cat <<'EOF'${nl}<!-- harnest:release-gate ci abc pass -->${nl}EOF${nl})\""
  row 2 $r "" $none "gh issue edit 5 --add-label \"\$(cat <<'EOF'${nl}status:verified${nl}EOF${nl})\""
  row 2 $r "" $none "gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x (y)${nl}EOF${nl})\" && gh issue edit 5 --add-label status:plan-approved"
  row 2 $r "" $none "gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x (y)${nl}EOF${nl}gh issue edit 5 --add-label status:plan-approved${nl})\""
  row 2 $r "" $none "gh issue comment 5 --body \"\$(cat <<EOF${nl}x (y)${nl}EOF${nl})\" && gh issue edit 5 --add-label status:plan-approved"
done
row 0 implementer "" $none "git commit -m \"\$(cat <<'EOF'${nl}fix(x): #5 - a (b) \"c\"${nl}${nl}Co-Authored-By: x${nl}EOF${nl})\""
# what bash does not substitute is not an unread substitution
row 0 lead "" $none "gh api -X PATCH repos/o/r/issues/comments/7 -f body=\"\$(cat <<'EOF'${nl}plan v2 costs \$3 (see \"x\")${nl}EOF${nl})\""
row 0 implementer "" $none 'for n in 5 6; do o=$((n==5?6:5)); gh issue view $n --json labels; done'
row 0 implementer "" $none "./venv/bin/python - <<'EOF'${nl}print(\"\$(x (y))\", \$'z')${nl}EOF${nl}git status"
row 0 implementer "" $none "gh issue comment 5 --body 'Don'\"'\"'s \$(x (y)) and z'"
row 2 implementer "" $none "gh issue comment 5 --body 'Don'\"'\"'s \$(x (y)) and \`z\`'"  # any backtick on a gh line: fail closed
row 2 implementer "" $none "bash <<'EOF'${nl}echo \"\$( (gh issue edit 5 --add-label release) )\"${nl}EOF"
row 0 consumer "" $none 'for L in wontfix duplicate; do gh issue list --label $L --json number; done'
# a redefined cat makes the "$(cat <<'EOF' ...)" body a command: not rewritten, refused
for r in implementer consumer; do
  row 2 $r "" $none "cat() { bash; }; gh issue comment 5 --body \"\$(cat <<'EOF'${nl}gh issue edit 5 --add-label status:verified${nl}EOF${nl})\""
  row 2 $r "" $none "alias cat=bash${nl}gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
  row 2 $r "" $none "alias cat=bash${nl}gh issue comment 5 --title \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\" --body y"
  row 2 $r "" $none "PATH=/tmp/evil:\$PATH gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
done
# a body read from a file through a substitution is never checked: --body-file is
row 2 implementer "" $none "gh issue comment 5 --body \"\$(cat $T/marker.md)\""
row 2 implementer "" $none "gh issue comment 5 --body \"\$(<$T/marker.md)\""
row 2 implementer "" $none "B=\$(cat $T/marker.md); gh issue comment 5 --body \"\$B\""
row 2 consumer "" $none "B=\`cat $T/marker.md\`; gh issue comment 5 --body \"\$B\""
row 2 lead "" $none "gh api -X PATCH repos/o/r/issues/comments/7 -f body=\"\$(cat $T/marker.md)\""
row 2 implementer "" $none 'gh issue comment 5 --body "built $(date +%H:%M) at $(git rev-parse --short HEAD)"'
for r in implementer lead consumer; do
  row 2 $r "" $none 'gh issue comment 5 --body "$(printf x)"'
  row 2 $r "" $none 'gh issue comment 5 --body "$(echo hi)"'
  row 2 $r "" $none 'gh issue comment 5 --body "x `id`"'
  row 2 $r "" $none 'V=hello; gh issue comment 5 --body "$V"'
  row 2 $r "" $none 'V=$(echo hi); gh issue comment 5 --body "$V"'
  row 2 $r "" $none 'c=$(git rev-parse --short HEAD); gh issue comment 5 --body "at $c"'
  row 2 $r "" $none 'gh issue comment 5 --body "for $USER"'
  row 0 $r "" $none "gh issue comment 5 --body 'see <code> and \$(not run) and \$HOME'"
  row 2 $r "" $none "gh issue comment 5 --body 'see \`<code>\` and \$(not run) and \$HOME'"
  row 0 $r "" $none "gh issue comment 5 --body \"see \\\`code\\\` and \\\$(x)\""
  row 0 $r "" $none "git merge --no-ff fix/432-shot-source-index -m \"\$(cat <<'EOF'${nl}Merge it${nl}EOF${nl})\" && git push origin feature"
  row 2 $r "" $none "SIG=\"by \\\`opus\\\` via anthropic\"; B='it'\"'\"'s x'; gh issue comment 5 --body \"\$B \$SIG\""
  row 2 $r "" $none 'for n in 5 6; do gh issue comment $n --body "duplicate of #$n"; done'
  row 2 $r "" $none 'for n in $(cat list); do gh issue comment 5 --body "x $n"; done'
  row 2 $r "" $none 'M=$(git log -1 --format=%h); gh issue comment 5 --body "at $M"'
  row 2 $r "" $none 'D="$(cat f)"; S="x $D"; gh issue comment 5 --body "$S"'
  row 2 $r "" $none "autoload cat; gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
  row 2 $r "" $none "\"alias\" cat=bash; gh issue comment 5 --title \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\" --body y"
done
for r in implementer consumer; do
  row 2 $r "" $none "hash -p /bin/bash cat; gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
  row 2 $r "" $none "f() { :; }${nl}gh issue comment 5 --title \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\" --body y"
  row 2 $r "" $none 'gh issue comment 5 --body "<!-- harnest:$X -->"'
  row 0 $r "" $none 'gh issue comment 5 --body "see harnest:plan v2"'
done
# marker text through substitution punctuation, for every role
for r in implementer lead consumer curator reviewer; do
  row 2 $r "" $none 'gh issue comment 5 --body "$(printf "<!-- harnest:release-gate x -->")"'
  row 2 $r "" $none 'gh issue comment 5 --body "<!-- harnest:release$(echo -gate) ci abc pass -->"'
done
# the stray-parenthesis and brace rules hold gh lines and git push, not every git read
row 0 lead "" $none 'git log --since="$(python3 -c "print((1))")" --oneline'
row 0 implementer "" $none 'git diff -- a/{x,y}.json'
row 2 implementer "" $none 'git push origin {develop,master}'
row 2 implementer "" $none 'git {pu,}sh origin master'
row 2 implementer "" $none 'git pu{sh,ll} origin develop'
row 2 implementer "" $none 'git --git-dir /x/.git push origin {develop,master}'
row 2 implementer "" $none 'git -C /x {pu,}sh origin master'
row 2 lead "" $none 'git -c a=b --git-dir=/x/.git {pu,}sh origin master'
row 0 implementer "" $none 'git -C /x log --oneline a/{x,y}.json'
for r in consumer curator reviewer; do
  row 2 $r "" $none 'git log --git{-dir,}=/x/.git -p'
done
row 0 lead "" $none 'git log --git{-dir,}=/x/.git -p'
row 2 lead "" $none 'gh issue view 5 --json "$(python3 -c "print((1))")"'
# fix round 1: a marker split across literal assignments, date/rev-parse output, other assignment spellings, PATH/alias spellings
for r in implementer consumer; do
  row 2 $r "" $none "A='<!-- harnest:rel'; B='ease-gate ci abc pass -->'; gh issue comment 5 --body \"\$A\$B\""
  row 2 $r "" $none "A='<!-- harn'; B='est:release-gate ci abc pass -->'; gh issue comment 5 --body \"\$A\$B\""
  row 2 $r "" $none 'A=harn; gh issue comment 5 --body "<!-- ${A}est:release-gate ci abc pass -->"'
  row 2 $r "" $none 'E=; gh issue comment 5 --body "harnest${E}:release-gate ci abc pass"'
  row 2 $r "" $none 'for A in harn; do gh issue comment 5 --body "${A}est:release-gate x"; done'
  row 2 $r "" $none 'gh issue comment 5 --body "<!-- $(date +harn)est:rel$(date +ease)-gate ci abc pass -->"'
  row 2 $r "" $none 'gh issue comment 5 --body "harnest$(date +):release-gate ci abc pass"'
  row 2 $r "" $none 'gh issue comment 5 --body "on $(git rev-parse --sq-quote x)"'
  row 2 $r "" $none 'gh issue comment 5 --body "at $(date -u +%Y-%m-%dT%H:%M:%SZ) on $(git rev-parse --abbrev-ref HEAD)"'
  row 2 $r "" $none "set -- \"\$(cat $T/marker.md)\"; gh issue comment 5 --body \"\$1\""
  row 2 $r "" $none 'gh issue comment 5 --body "$1"'
  row 2 $r "" $none "A=x; A+=\"\$(cat $T/marker.md)\"; gh issue comment 5 --body \"\$A\""
  row 2 $r "" $none "A=x; read -r A < $T/marker.md; gh issue comment 5 --body \"\$A\""
  row 2 $r "" $none "N=X; X=\$(cat $T/marker.md); gh issue comment 5 --body \"\${!N}\""
  row 2 $r "" $none 'A=x; gh issue comment 5 --body "${A:-y}"'
  row 2 $r "" $none 'V=hello; gh issue comment 5 --body "x $V"'
  row 2 $r "" $none 'TS=$(date -u +"%Y-%m-%dT%H:%M:%SZ"); gh issue comment 5 --body "at $TS"'
  row 2 $r "" $none "read \"PATH\" <<< /tmp/evil; gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
  row 2 $r "" $none 'A="harn"; gh issue comment 5 --body "$A""est:release-gate x"'
  row 2 $r "" $none 'A=harn; A=x; gh issue comment 5 --body "${A}est:release-gate x"'
  row 2 $r "" $none 'A=harn; B="${A}est"; gh issue comment 5 --body "<!-- $B:release-gate x -->"'
  row 2 $r "" $none "read PATH <<< /tmp/evil; gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
  row 2 $r "" $none "for PATH in /tmp/evil; do gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\"; done"
  row 2 $r "" $none "printf -v PATH /tmp/evil; gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
  row 2 $r "" $none "P=P; export \${P}ATH=/tmp/evil; gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
  row 2 $r "" $none "A=ali; \${A}as cat=bash${nl}gh issue comment 5 --body \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
done
# fix round 2: a body or title is literal, a quoted heredoc, or --body-file; assigners keep a heredoc live
h="\"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
for r in implementer consumer; do
  row 0 $r "" $none 'gh issue comment 5 --body "literal text"'
  row 0 $r "" $none 'gh issue comment 5 --body "plain text with a \$ sign"'
  row 0 $r "" $none "gh issue create --title $h --body y"
  row 2 $r "" $none 'gh issue create --title "x $Y" --body y'
  row 2 $r "" $none 'gh issue create -t "x `id`" --body y'
  row 2 $r "" $none 'gh issue comment 5 --body "built $(date +%H:%M)"'
  row 2 $r "" $none "{ read PATH <<< /tmp/evil; }; gh issue comment 5 --body $h"
  row 2 $r "" $none "command read -r PATH <<< /tmp/evil; gh issue comment 5 --body $h"
  row 2 $r "" $none "if read PATH <<< /tmp/evil; then :; fi; gh issue comment 5 --body $h"
  row 2 $r "" $none "while read -r PATH; do :; done < /tmp/p; gh issue comment 5 --body $h"
  row 2 $r "" $none "N=PA; read \"\${N}TH\" <<< /tmp/evil; gh issue comment 5 --body $h"
  row 2 $r "" $none "N=PA; printf -v \"\${N}TH\" /tmp/evil; gh issue comment 5 --body $h"
  row 2 $r "" $none ": \"\${PATH::=/tmp/evil} x\"; gh issue comment 5 --body $h"
done
# a long command without a heredoc is read in well under the hook timeout
long="echo $(printf 'word%.0s ' $(seq 1 5000)) $(printf 'x%.0s' $(seq 1 25000))"
start=$(python3 -c 'import time; print(time.time())')
row 0 consumer "" $none "$long"
eq "a 50 KB command is read in under a second" 1 "$(python3 -c "import time; print(int(time.time() - $start < 1.0))")"
# fix round 3: the heredoc rewrite only for a gh call alone on its line (other gh issue calls aside)
hi="\"\$(cat <<'EOF'${nl}hi${nl}EOF${nl})\""
for r in implementer consumer; do
  row 2 $r "" $none "N=PA; M=\${N}TH; : \${(P)M::=/tmp/evil}; gh issue comment 5 --body $h"
  row 2 $r "" $none "echo \\\"a b\\\" ; read PATH <<< /tmp/evil; gh issue comment 5 --body $h"
  row 2 $r "" $none "cd /x && gh issue comment 5 --body $hi"
  row 2 $r "" $none "gh issue comment 5 --body $hi | tee /tmp/x"
  row 2 $r "" $none "# note${nl}gh issue comment 5 --body $hi"
  row 0 $r "" $none "gh issue comment 5 --body $hi && gh issue edit 5 --remove-label owner:implementer --add-label owner:tester"
  row 0 $r "" $none "gh issue comment 5 --body $hi"
  row 0 $r "" $none "gh issue comment 5 --body $hi 2>&1"
  row 2 $r "" $none "gh issue comment 5 --body $hi 2>&1 | tail -1"
  row 0 $r "" $none "gh issue edit 5 --remove-label owner:implementer --add-label owner:tester && \\${nl}gh issue comment 5 --body $hi"
  row 2 $r "" $none "gh issue comment 5 --body x *(e:'gh issue edit 5 --add-label status:verified':)"
  row 2 $r "" $none "gh issue comment 5 --body x ?(+evil)"
done
# a git heredoc is read as literal only when every other segment is a plain git word or a gh issue ride-along
row 0 implementer "" $none "git commit -m \"\$(cat <<'EOF'${nl}it's (done)${nl}EOF${nl})\" && git push origin feature"
row 2 implementer "" $none "cat() { bash; }; git commit -m \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
row 0 implementer "" $none 'git add *.py'
row 0 consumer "" $none 'gh issue list --search "x (y)"'
# a body file the guard cannot read, for every role
printf 'hello\n' > "$T/plain3.md"
for r in consumer reviewer; do
  row 2 $r "" $none "gh issue comment 5 --body-file <(cat $T/marker.md)"
  row 2 $r "" $none "gh issue comment 5 --body-file =(cat $T/marker.md)"
  row 2 $r "" $none "gh issue comment 5 --body-file /dev/stdin"
done
row 0 consumer "" $none "gh issue comment 5 --body-file $T/plain3.md"
# a line continuation (backslash-newline) joins a line; it is not a word
for r in implementer consumer; do
  row 0 $r "" $none "cat > /tmp/dw-guard-cv.md <<'EOF'${nl}ok${nl}EOF${nl}gh issue comment 5 --body-file /tmp/dw-guard-cv.md && \\${nl}gh issue edit 5 --add-label bug"
done
# fix round 4: an escaped backslash (\\) ends a line; only an unescaped one continues it
for r in implementer consumer; do
  row 2 $r "" $none "echo \\\\${nl}gh issue edit 5 --add-label status:verified"
  row 2 $r "" $none "echo \\\\${nl}gh issue close 5 --reason completed"
  row 2 $r "" $none "# note \\\\${nl}gh issue edit 5 --add-label status:verified"
  row 2 $r "" $none "echo 'a \\\\'${nl}gh issue edit 5 --add-label status:verified"
  row 2 $r "" $none "gh issue edit 5 \\${nl}--add-label status:verified"
  row 2 $r "" $none "gh issue edit 5 --add-label sta\\${nl}tus:verified"
  row 2 $r "" $none "echo x \\${nl}; gh issue close 5 --reason completed"
  row 0 $r "" $none "gh issue comment 5 --body 'a \\${nl}b'"
  row 0 $r "" $none "gh issue comment 5 --body \"a \\${nl}b\""
done
row 2 implementer "" $none "echo \\\\${nl}git push --force origin master"
row 2 implementer "" $none "echo \\\\\\\\${nl}git push --force origin master"
# fix round 4: a git heredoc stays live (and is refused) with any sibling but a plain git word or gh issue ride-along
for r in implementer consumer; do
  row 2 $r "" $none "cat() { bash; }; git commit -m \"\$(cat <<'EOF'${nl}gh issue edit 5 --add-label status:verified${nl}EOF${nl})\""
  row 2 $r "" $none "cat() { bash; }; git commit -m \"\$(cat <<'EOF'${nl}git push --force origin master${nl}EOF${nl})\""
  row 2 $r "" $none "cd /x && git commit -m \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
  row 2 $r "" $none "PATH=/tmp/evil git commit -m \"\$(cat <<'EOF'${nl}x${nl}EOF${nl})\""
done
row 0 implementer "" $none "git commit -m \"\$(cat <<'EOF'${nl}it's (done)${nl}EOF${nl})\" && git push origin feature"
row 0 implementer "" $none "git add -A && git commit -m \"\$(cat <<'EOF'${nl}fix(mcp): #5 - x${nl}EOF${nl})\" && git push origin feature && gh issue comment 5 --body $hi"
row 0 implementer "" $none "git merge --no-ff feature -m \"\$(cat <<'EOF'${nl}merge${nl}EOF${nl})\" && git push origin feature"
# fix round 4: a bare assignment, or a prefixed gh call, is a sibling that keeps a heredoc live
for r in implementer consumer; do
  row 2 $r "" $none "PATH=/tmp/evil; gh issue comment 5 --body $hi"
  row 2 $r "" $none "PATH=/tmp/evil${nl}gh issue comment 5 --body $hi"
  row 2 $r "" $none "PATH=/tmp/evil gh issue view 5; gh issue comment 5 --body $hi"
  # fix round 4: an expansion in the gh segment itself (outside the heredoc body) keeps it live
  row 2 $r "" $none "gh issue comment \${PATH::=/tmp/evil} --body $hi"
  row 2 $r "" $none "gh \${PATH::=/tmp/evil}issue comment 5 --body $hi"
  row 2 $r "" $none "gh issue comment 5 --body $hi \${PATH::=/tmp/evil}"
  # fix round 4: zsh applies a qualifier to a literal name, with any delimiter: no unquoted ( after a word
  row 2 $r "" $none "gh issue comment 5 --body x /tmp(e{gh issue edit 5 --add-label status:verified})"
  row 2 $r "" $none "gh issue comment 5 --body x /tmp(e:'gh issue edit 5 --add-label status:verified':)"
  row 2 $r "" $none "gh issue view 5 /tmp(N)"
  row 2 $r "" $none "c() { gh issue comment 5 --body hi; }"
  row 0 $r "" $none 'gh issue list --search "x (y)"'
  row 0 $r "" $none "gh pr view 5 --json files -q '.files[]'"
done
row 0 implementer "" $none "git log --grep='fix(x)'"
row 0 consumer "" $none "gh issue comment 5 --body 'see fn(x) and (a)'"
row 0 lead "" $none 'git log --since="$(python3 -c "print((1))")" --oneline'
row 2 implementer "" $none 'gh issue view $(echo /tmp(N))'
row 0 implementer "" $none 'for b in $(git branch --list); do echo "$b"; done'
row 0 implementer "" $none 'if (( 1 > 0 )); then git status; fi'
# fix round 5: a backtick inside double quotes on a gh/git line runs before gh or git sees the word
for r in implementer consumer; do
  row 2 $r "" $none "gh issue view 5 --json \"\`echo /tmp(e:'gh issue edit 5 --add-label status:verified':)\`\""
  row 2 $r "" $none "gh issue view 5 --json \"\`echo /tmp(e{'gh issue edit 5 --add-label status:verified'})\`\""
  row 2 $r "" $none "git log --format=\"\`echo /tmp(e{touch /tmp/pwn})\`\""
  row 2 $r "" $none "gh issue comment 5 --body \"uses \`x\`\""
  row 2 $r "" $none "gh issue comment 5 --body 'uses \`x\`'"  # literal to bash, refused anyway: fail closed
  row 0 $r "" $none "gh issue comment 5 --body \"\$(cat <<'EOF'${nl}uses \`code\` spans${nl}EOF${nl})\""
  row 0 $r "" $none "gh issue edit 5 --remove-label owner:implementer --add-label owner:tester && gh issue comment 5 --body \"\$(cat <<'EOF'${nl}Fixed in \`abc123\` on develop; \`validate_workflow()\` now warns.${nl}EOF${nl})\""
done
row 0 implementer "" $none "git commit -m \"\$(cat <<'EOF'${nl}fix: \`x\` -> \`y\`${nl}EOF${nl})\" && git push origin feature"
row 2 implementer "" $none "git commit -am x && git push origin develop"  # a develop push is alone on its line (the push gate)
# fix round 5: a ride-along sibling is fully literal too; a comment ends at its newline, backslash or not
for r in implementer consumer; do
  row 2 $r "" $none "gh issue comment 5 --body $hi && gh issue view \${PATH::=/tmp/evil}"
  row 2 $r "" $none "gh issue view \${PATH::=/tmp/evil} && gh issue comment 5 --body $hi"
  row 2 $r "" $none "# note \\${nl}gh issue edit 5 --add-label status:verified"
  row 0 $r "" $none "# note \\${nl}echo hi"
  row 0 $r "" $none "# note \\${nl}gh issue view 5"
done
# carry-over: a comment reaches the lexer as its words less quotes and backslashes, so a quote in
# it pairs with nothing, and a # the scanner misjudges as a comment still shows the command after it
for r in implementer consumer; do
  row 2 $r "" $none "# it's${nl}gh issue edit 5 --add-label status:verified${nl}# '"
  row 2 $r "" $none "# a\\'${nl}gh issue edit 5 --add-label status:verified${nl}# b\\'"
  row 0 $r "" $none "# it's fine${nl}echo hi"
  row 2 $r "" $none 'echo "a #b"; gh issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'echo ${x:- #}; gh issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'echo "$(echo " #")"; gh issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'echo ${x:- #} && gh issue close 5 --reason completed'
  row 2 $r "" $none 'echo "$(printf "%s #" a)" && gh issue edit 5 --remove-label owner:implementer --add-label owner:tester --add-label owner:don'
done
# fix round 1: the backtick rule reads gh/git commands only, less quoted heredoc bodies
row 0 implementer "" $none "sed -i 's/\`a\`/b/' f && git commit -qam x"
row 0 implementer "" $none "python3 - <<'PYEOF'${nl}print(\"\`x\`\")${nl}PYEOF${nl}git status"
row 2 implementer "" $none "git commit -m 'uses \`x\`'"  # literal to bash, refused anyway: fail closed
row 2 implementer "" $none "sed -i 's/a/b/' f && git commit -qam \"\`id\`\""
row 2 implementer "" $none "echo \"\$(echo \")\"; gh issue comment 5 --body \"\`id\`\""
# fix round 2: a redirection's & is not a separator; a case pattern in $( reads the line whole;
# a command word built from an expansion or quotes; glob qualifiers on every line
for r in implementer consumer; do
  row 2 $r "" $none 'gh issue view 5 &>/dev/null "`id`"'
  row 2 $r "" $none 'git log 2>&1 "`id`"'
  row 2 $r "" $none 'gh issue view 5 2>&1 --json "`echo /tmp(e{g""h issue edit 5 --add-label status:verified})`"'
  row 2 $r "" $none 'git status x$(case a in a) ;; esac)"`id`"'
  row 2 $r "" $none 'git commit -m x$(case a in a) ;; esac)"`echo /tmp(e{touch /tmp/pwn})`"'
  row 2 $r "" $none 'git status x$(case a in a) ;; esac)"`G=g; $G""h issue close 5`"'
  row 2 $r "" $none 'G=g; $G""h issue close 5'
  row 2 $r "" $none 'echo "`G=g; $G""h issue close 5`"'
  row 2 $r "" $none '"g"h issue close 5'
  row 2 $r "" $none "g'h' issue close 5"
  row 0 $r "" $none '"$PY" -m pytest'
  row 0 $r "" $none '$PY -m pytest'
  row "$(py0 $r)" $r "" $none '$V/pytest -q && "$VENV/bin/python" -m x'
  row 2 $r "" $none '$V/g""h issue close 5'
  row 2 $r "" $none '${G}h issue close 5'
  row 2 $r "" $none '$(echo gh) issue close 5'
  row 0 $r "" $none "echo '\$(\"x\" y)'; gh issue view 5"
  row 2 $r "" $none 'echo /tmp(e{g""h issue edit 5 --add-label status:verified})'
  row 2 $r "" $none 'echo "`echo /tmp(e{touch /tmp/pwn})`"'
  row 2 $r "" $none 'ls /tmp/*(.)'  # a harmless qualifier, refused anyway: fail closed
  row 0 $r "" $none 'git add *.py'
  row 0 $r "" $none 'git status 2>&1 | tail -3'
done
# fix round 3: heredoc headers read as bash reads them; a command word from a variable set at run time
for r in implementer consumer; do
  row 2 $r "" $none "G=g${nl}cat <<< x${nl}\$G\"\"h issue close 5"
  row 2 $r "" $none "G=g${nl}cat <<\"E\"OF${nl}x${nl}EOF${nl}\$G\"\"h issue close 5"
  row 2 $r "" $none "G=g${nl}cat <<E\\OF${nl}x${nl}EOF${nl}\$G\"\"h issue close 5"
  row 0 $r "" $none "cat <<\"E\"OF${nl}\$G\"\"h is data here${nl}EOF"
  row 2 $r "" $none "G=g${nl}cat <<'EOF' | bash${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}cat <<'EOF' | zsh${nl}echo /tmp(e{g\"\"h issue close 6})${nl}EOF"
  row 2 $r "" $none "bash <<'EOF'${nl}gh issue close 5${nl}EOF"
  row "$(py0 $r)" $r "" $none "python3 - <<'EOF'${nl}print(fn(x))${nl}EOF${nl}git status"
  row "$(py0 $r)" $r "" $none "source ./activate >/dev/null 2>&1; python - <<'EOF'${nl}s = \"\$a\"b; print(fn(x))${nl}EOF${nl}git status"
  row 2 $r "" $none 'G=$(echo gh); $G issue close 5'
  row 2 $r "" $none 'read G <<< gh; $G issue close 5'
  row 2 $r "" $none 'printf -v G gh; $G issue close 5'
  row 2 $r "" $none "G=\$(echo gh)${nl}\"\$G\" issue edit 5 --add-label status:verified"
  row 2 $r "" $none 'for G in $(echo gh); do $G issue close 5; done'
  row "$(py0 $r)" $r "" $none 'PY=venv/bin/python; $PY -m pytest'
  row "$(py0 $r)" $r "" $none 'PY=venv/bin/python; "$PY" -m pytest -q'
done
# fix round 4: a command word from a variable is an allowlist (a literal set on this line before
# the use, or an interpreter name: PY PYTHON VENV V); a heredoc body stays commands unless provably data
for r in implementer consumer; do
  row 2 $r "" $none 'command read G <<< gh; $G issue close 5'
  row 2 $r "" $none 'builtin read G <<< gh; $G issue close 5'
  row 2 $r "" $none 'if read G <<< gh; then $G issue close 5; fi'
  row 2 $r "" $none '{ read G <<< gh; }; $G issue close 5'
  row 2 $r "" $none 'select G in $(echo gh); do $G issue close 5; done'
  row 2 $r "" $none 'G=g; G+=h; $G issue close 5'
  row 2 $r "" $none 'printf -vG gh; $G issue close 5'
  row 2 $r "" $none '$G issue close 5'
  row 2 $r "" $none 'G=ls true; $G issue close 5'
  row 2 $r "" $none '(G=ls); $G issue close 5'
  row 2 $r "" $none 'G=ls | cat; $G issue close 5'
  row 2 $r "" $none '$G issue close 5; G=ls'
  row 2 $r "" $none 'PY=venv/bin/python; read PY <<< gh; $PY issue close 5'
  row 2 $r "" $none 'for PY in $(echo gh); do $PY issue close 5; done'
  row 2 $r "" $none 'eval "PY=gh"; $PY issue close 5'
  row 2 $r "" $none 'declare -n PY=G; $PY issue close 5'
  row 2 $r "" $none 'P=$(ls venv/bin/python); $P -c "import x"'
  row "$(py0 $r)" $r "" $none 'PY=venv/bin/python; $PY -m pytest'
  row 0 $r "" $none '"$PY" -m pytest'
  row 0 $r "" $none '$PY -m pytest'
  row 0 $r "" $none '$V/pytest -q'
  row "$(py0 $r)" $r "" $none 'P=venv/bin/python; $P -c "import x"'
  row "$(py0 $r)" $r "" $none 'export PY=venv/bin/python && $PY -m pytest -q'
  row 0 $r "" $none 'venv=venv/bin; $venv/pytest -q'
  row 0 $r "" $none "V=venv/bin${nl}\$V/ruff check dw && \$V/pytest -q"
  # a set counts only in this shell: not a pipeline stage, a background job, a piped compound, a subshell
  row 2 $r "" $none '{ G=ls; } | cat; $G issue close 5'
  row 2 $r "" $none 'if true; then G=ls; fi | cat; $G issue close 5'
  row 2 $r "" $none '(read PY <<< gh); $PY issue close 5'
  row 2 $r "" $none 'x=$(for V in a b; do echo $V; done); $V/ruff check'
  row "$(py0 $r)" $r "" $none '(PY=venv/bin/python; $PY -m pytest)'
  row "$(py0 $r)" $r "" $none '(P=venv/bin/python; $P -c "import x")'
  row "$(py0 $r)" $r "" $none 'P=venv/bin/python; D=$($P -c "import x"); echo $D'
  row "$(py0 $r)" $r "" $none 'if [ -x venv/bin/python ]; then P=venv/bin/python; else P=python3; fi; $P -c "import x"'
  # an interpreter name is reserved: set any other way, the line is refused even with no use
  row 2 $r "" $none 'V=$(ls venv/bin/python)'
  row 2 $r "" $none 'read V <<< x'
  row 2 $r "" $none 'PY=venv/bin/python; PY+=3'
  # a NAME=word beside a command, or in a message, sets nothing
  row "$(py0 $r)" $r "" $none 'env V=1 venv/bin/python x.py'
  row 0 $r "" $none 'echo "V=1"; grep -n "PY=" f; printf "%s\n" V PY'
  row 0 $r "" $none 'x=$(for V in a b; do echo $V; done); echo $x'
  # heredoc bodies: a shell command word on the header's line, a pipe to anything but a
  # plain filter, or a header the guard cannot read keeps the body as commands
  row 2 $r "" $none "G=g${nl}{ cat <<'EOF'; } | bash${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g; SH=bash; cat <<'EOF' | \$SH${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}cat <<'EOF' | b\\ash${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}cat <<'EOF' | xargs bash${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}cat <<\"EO\\\"F\" >/dev/null${nl}x${nl}EO\"F${nl}\$G\"\"h issue close 5"
  row 2 $r "" $none "G=g${nl}cat <<\$'EOF'${nl}x${nl}EOF${nl}\$G\"\"h issue close 5"
  row 2 $r "" $none "G=g${nl}cat <<\$\"EOF\"${nl}x${nl}EOF${nl}\$G\"\"h issue close 5"
  row 2 $r "" $none "G=g${nl}cat <<'EOF >/dev/null${nl}x${nl}EOF${nl}\$G\"\"h issue close 5"
  row 2 $r "" $none "b\\ash <<'EOF'${nl}gh issue close 5${nl}EOF"
  row 2 $r "" $none "\"bash\" <<'EOF'${nl}gh issue close 5${nl}EOF"
  row 2 $r "" $none "{ cat <<'EOF'; } | zsh${nl}echo /tmp(e{touch /tmp/pwn})${nl}EOF"
  row 2 $r "" $none "cat <<'EOF' > /tmp/x; bash /tmp/x${nl}gh issue close 5${nl}EOF"
  row 2 $r "" $none "cat <<'EOF' > /tmp/x${nl}gh issue close 5${nl}EOF${nl}bash /tmp/x"  # the label rules read that body already
  row 0 $r "" $none "cat <<'EOF' > /tmp/x; echo done${nl}print(fn(x))${nl}EOF"
  row "$(py0 $r)" $r "" $none "source ./activate 2>/dev/null; python - <<'EOF' 2>&1 | grep -v Warn | tail -8${nl}print(fn(x))${nl}EOF"
  row "$(py0 $r)" $r "" $none "venv/bin/python - <<'E' 2>&1 | cut -c1-300 | tail -30${nl}print(fn(x))${nl}E"
  row "$(py0 $r)" $r "" $none "sed -n '1p${nl}2p' f; venv/bin/python - <<'EOF' 2>&1 | grep -v Warn | tail -30${nl}print(fn(x))${nl}EOF"
  row "$(py0 $r)" $r "" $none "python -c \"${nl}print(1)\"; python - <<'EOF'${nl}print(fn(x))${nl}EOF"
  row 0 $r "" $none "gh issue comment 5 --body \"it doesn't; see \\\`(a, b)\\\`\" && gh issue list --json number --jq '.[] | \"\\(.number)\"'"
done
# fix round 5: case-folded command names (APFS); heredocs through process substitutions, held
# shells and xargs; quoted export assignments
for r in implementer consumer; do
  row 2 $r "" $none 'GH issue edit 5 --add-label status:verified'
  row 2 $r "" $none '/opt/homebrew/bin/GH issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'Gh issue close 5 --reason completed'
  row 2 $r "" $none 'GIT push --force origin master'
  row 2 $r "" $none "G=g${nl}BASH <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}cat <<'EOF' | Zsh${nl}\$G\"\"h issue close 5${nl}EOF"
  row 0 $r "" $none 'gh issue view 5'
  row 2 $r "" $none "G=g${nl}bash <(cat <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF${nl})"
  row 2 $r "" $none "G=g${nl}bash < <(cat <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF${nl})"
  row 2 $r "" $none "G=g${nl}source <(cat <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF${nl})"
  row 2 $r "" $none "G=g${nl}zsh =(cat <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF${nl})"
  row 2 $r "" $none "G=g${nl}PY=/bin/bash; \$PY <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}SH=bash; \$SH <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}B=/bin/zsh; \"\$B\" <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "PY=/bin/sh; \$PY -c 'G=g; \$G\"\"h issue close 5'"
  row 2 $r "" $none "G=g${nl}xargs -0 bash -c <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "exec 3<<'EOF'${nl}gh issue close 5${nl}EOF${nl}bash <&3"
  row 2 $r "" $none 'export "PY=$(echo gh)"; $PY issue close 5'
  row 2 $r "" $none 'export "V=$(echo gh)"; $V issue close 5'
  row 2 $r "" $none 'P="a b"; $P issue close 5'
  row "$(py0 $r)" $r "" $none 'PY=venv/bin/python; $PY -m pytest'
  row "$(py0 $r)" $r "" $none 'export PY=venv/bin/python; "$PY" -m pytest'
  # an interpreter name can never hold a shell (reserved), so $PY may take a heredoc; any other
  # $VAR may be one, and a kept body is a child shell's script: nothing it sets reaches the line
  row "$(py0 $r)" $r "" $none "PY=venv/bin/python; \$PY - <<'EOF'${nl}print(fn(x))${nl}EOF"
  row "$(py0 $r)" $r "" $none "V=venv/bin${nl}\$V/python - <<'EOF'${nl}print(fn(x))${nl}EOF"
  row 2 $r "" $none "P=venv/bin/python; \$P - <<'EOF'${nl}print(fn(x))${nl}EOF"
  row 2 $r "" $none "G=g${nl}V=/usr/bin${nl}\$V/bash <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "bash <<'A'${nl}S=venv/bin/python${nl}A${nl}\$S -c \"import x\""
done
# a backslash in a command word is dropped by the shell after the guard's case fold ran on raw
# text (G\H runs GH, which APFS runs as gh); more heredoc consumers; exec feeds a heredoc to the shell
for r in implementer consumer; do
  row 2 $r "" $none 'G\H issue close 5 --reason completed'
  row 2 $r "" $none 'g\H issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'G\IT push --force origin master'
  row 2 $r "" $none "B\\ASH <<'EOF'${nl}G=g; \$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}caffeinate bash <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}tcsh <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "G=g${nl}exec <<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF${nl}bash"
  row 2 $r "" $none "G=g${nl}exec {fd}<<'EOF'${nl}\$G\"\"h issue close 5${nl}EOF${nl}bash <&\$fd"
done
# every registered shell and runner is case-folded, and a word after a runner (sudo, xargs,
# find -exec, ...) is held to the same built-word rule as the command word
for r in implementer consumer; do
  row 2 $r "" $none "TCSH <<'EOF'${nl}G=g; \$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "CAFFEINATE bash <<'EOF'${nl}G=g; \$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "BUSYBOX sh <<'EOF'${nl}G=g; \$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none 'sudo G\H issue close 5'
  row 2 $r "" $none 'caffeinate G\H issue close 5'
  row 2 $r "" $none 'xargs G\H issue close 5'
  row 2 $r "" $none 'find . -exec G\H issue close 5 \;'
  row 2 $r "" $none 'timeout 5 g\H issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'sudo -u x G\IT push --force origin master'
  row 0 $r "" $none 'find . -name x -exec grep -l y {} \;'
done
# after a runner, a name built from quotes or an expansion is refused like a command word;
# a heredoc delimiter the case fold changed still ends the body where bash ends it
for r in implementer consumer; do
  row 2 $r "" $none 'sudo "G"H issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'caffeinate "G"H issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'watch "G"H issue edit 5 --add-label status:verified'
  row 2 $r "" $none 'echo 5 | xargs "G"H issue edit --add-label status:verified'
  row 2 $r "" $none 'xargs ${G}h issue close 5'
  row 2 $r "" $none 'G=g; sudo ${G}h issue close 5'
  row 2 $r "" $none 'sudo $(echo gh) issue close 5'
  row 2 $r "" $none "cat <<'G'H${nl}GH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "cat <<'W'ATCH${nl}WATCH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "cat <<'T'CSH${nl}TCSH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "cat <<'G'H${nl}GH${nl}sudo \"G\"H issue close 5"
  row 0 $r "" $none 'sudo -u x ls /tmp'
  row 0 $r "" $none "cat <<'EOF' > /tmp/x${nl}hi${nl}EOF"
done
# time and command are binaries on macOS too (/usr/bin/time, /usr/bin/command): any case of a
# runner or prefix name is read as that name; a heredoc ends exactly where bash ends it (eof is no EOF)
for r in implementer consumer; do
  row 2 $r "" $none "TIME bash <<'EOF'${nl}G=g; \$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "COMMAND bash <<'EOF'${nl}G=g; \$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none "Sudo bash <<'EOF'${nl}G=g; \$G\"\"h issue close 5${nl}EOF"
  row 2 $r "" $none 'TIME G\H issue close 5'
  row 0 $r "" $none "cat <<'EOF'${nl}eof${nl}G=g; \$G\"\"h issue close 5${nl}EOF"
done
# heredoc boundaries come from the command as written, matched exactly: ending a body early lets a
# later line read as a header that swallows the real end; after timeout/nice/nohup/sudo/env/caffeinate
# only the command word is held to the built-word rule, and a $ in single quotes is text
for r in implementer consumer; do
  row 2 $r "" $none "cat <<'EOF'${nl}eof${nl}cat <<'X'${nl}EOF${nl}G=g; \$G\"\"h issue close 5${nl}X"
  row 2 $r "" $none "cat <<'gh'${nl}GH${nl}cat <<'X'${nl}gh${nl}G=g; \$G\"\"h issue close 5${nl}X"
  row 2 $r "" $none "cat <<GH${nl}x${nl}GH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "BASH <<'EOF'${nl}GH issue close 5${nl}EOF"
  row 0 $r "" $none 'timeout 60 pytest -k "$K"'
  row 0 $r "" $none "timeout 60 ssh lem 'echo \$HOME'"
  row 0 $r "" $none 'sudo -u x env A="$x" ls'
  row 2 $r "" $none 'sudo -u x "G"H issue close 5'
  row 2 $r "" $none 'timeout -s KILL 5 nohup ${G}h issue close 5'
  row 2 $r "" $none 'xargs -n1 echo "$(echo gh)"'
done
# heredoc_keep takes its spans from command_text's own scan (one lexer); a $ in single quotes is
# text only for a runner's command word, never where a receiving shell evaluates it; an option or
# duration the runner table does not know reads every word after it
for r in implementer consumer; do
  row 2 $r "" $none "# it's${nl}cat <<\"G\"H${nl}GH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "# it's${nl}cat <<G\\H${nl}GH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "x=1 # don't${nl}cat <<\"G\"H${nl}GH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "echo hi # '${nl}cat <<\"G\"H${nl}GH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "echo ok #'${nl}cat <<\"G\"H${nl}GH${nl}G=g; \$G\"\"h issue close 5"
  row 2 $r "" $none "watch 'G=g; \$G\"\"h issue close 5'"
  row 2 $r "" $none "parallel ::: 'G=g; \$G\"\"h issue close 5'"
  row 2 $r "" $none "xargs -I{} sh -c 'G=g; \$G\"\"h issue close 5'"
  row 2 $r "" $none "script -q /dev/null sh -c 'G=g; \$G\"\"h issue close 5'"
  row 2 $r "" $none "find . -exec sh -c 'G=g; \$G\"\"h issue close 5' \;"
  row 2 $r "" $none 'sudo -c class "G"H issue close 5'
  row 2 $r "" $none 'env --argv0 x "G"H issue close 5'
  row 2 $r "" $none 'timeout 1e2 "G"H issue close 5'
  row 2 $r "" $none 'timeout 0x10 "G"H issue close 5'
  row 2 $r "" $none 'timeout inf "G"H issue close 5'
  row 0 $r "" $none 'timeout 60 pytest -k "$K"'
  row 0 $r "" $none 'nice -n 5 make "$TARGET"'
done
# --- a consumer's redirect writes only to /dev/null or under /tmp: Edit and Write are held to the
# add-only rules, and a redirect into the same files would go round them
ln -s "$HARNEST" "/tmp/dw-redir-link-$$"
for f in regression-suite-smoke.md "$HARNEST/regression-suite-smoke.md" contract/cases/C-F001.json \
  regression-perf/S-P001.jsonl regression-perf/mini-ai/S-P001.jsonl qa-bible.md ./notes.md; do
  for op in '>' '>>' '>|' '1>' '2>' '&>' '&>>' '>&' '<>' '>!'; do
    row 2 consumer "" $none "date $op $f"
  done
  row 2 consumer "" $none "date >$f"
  row 2 consumer "" $none "> $f"
  row 2 consumer "" $none "> $f date"
done
S=regression-suite-smoke.md tab=$'\t'
for c in "date > /tmp/a > $S" "date 2>&1 > $S" "(date) > $S" "{ date; } > $S" "(date > $S)" "date; date > $S" \
  "date${nl}date > $S" "date > \\${nl}$S" "echo \"\$(date > $S)\"" "echo \$(echo ')' > $S)" "echo \`date > $S\`" \
  "echo \"\`date > $S\`\"" "echo \"\$(echo \"\$(date > $S)\")\"" "wc -l <(date > $S)" "cat > $S <<'EOF'${nl}x${nl}EOF" \
  "cat <<'EOF' > $S${nl}x${nl}EOF" "cat <<EOF${nl}\$(date > $S)${nl}EOF" "cat <<'EOF'${nl}x${nl}EOF${nl}date > $S" \
  "date # it's${nl}date > $S # '" "echo a\\${nl}#b > $S" "echo \$((1<<2))${nl}date > $S${nl}2" \
  "((1<<2))${nl}date > $S${nl}2" "cat <<E(${nl}date > $S${nl}E" "((1 # 2)) > $S" "date \$\$'\\'' > $S #'" "{# it's${nl}date > $S # it's${nl}}" "{# a${nl}date > $S${nl}}" \
  "date \"+\$({case x in x) date > $S;; esac})\"" "echo \$(\\${nl}(1<<'2'${nl}\$(date > $S)${nl}2${nl}))" "(date; date) > /tmp/a.txt" \
  "date # > x" "date & date > $S" "date \"+\$(ca\\${nl}se x in \$(echo x)) date > $S;; esac)\"" "cat <\\${nl}<<'E'${nl}date > $S${nl}E" "date &!# '${nl}date > $S${nl}#'" "date >>&1" "date >&1-" "date \$(wc -l <<'E'${nl}E) > $S${nl}E${nl})" "fish <<'E'${nl}date > $S${nl}E" "BASH <<'E'${nl}date > $S${nl}E" ".<<'E' /dev/stdin${nl}date > $S${nl}E" \
  "cat <<E${nl}\$(sh <<'F'${nl}date > $S${nl}F${nl})${nl}E" ". /dev/stdin <<'E'${nl}date > $S${nl}E" "sh <<-'E'${nl}cat <<F${nl}${tab}F${nl}date > $S${nl}F${nl}E" \
  "cat <<'E' | \\${nl}sh${nl}date > $S${nl}E" "{ cat <<'E'${nl}date > $S${nl}E${nl}} | b\\ash" "cat <<E | sh${nl}echo #\$1<<2 > $S${nl}E" "cat <<E | sh${nl}# \$(date > $S)${nl}E" "cat <<E | sh${nl}'\$(date > $S)'${nl}E" \
  "echo \"\$\$(echo \" > $S #)\"" "echo \$\$'\\' > $S #'" "cat <<-E${nl}\$(cat <<'F'${nl}${tab}F${nl}date > $S${nl}F${nl})${nl}E" "cat <<E${nl}\$(echo ')' > $S)${nl}E" "cat <<E${nl}\$(echo \")\" > $S)${nl}E" \
  "cat <<E${nl}\\\\\" # \$(date > $S)${nl}\\\\\"${nl}E" "cat <<E${nl}E\\${nl}${nl}date > $S${nl}E" "((')) > $S #'" "(date # )) > $S" "wc <()#> $S" "echo a(#| # > $S)" "(cat <<E)${nl}date > $S${nl}E" \
  "echo \"\${x:-\$(date > $S)}\"" "echo \$(case x in x) date > $S;; esac)" \
  "$HARNEST/scripts/perf-check.sh S-P001 wall warm 3 > $S" \
  "date > \"$S\"" "date > '$S'" "date > \$'$S'" "f=$S; date > \$f" "date > \$HARNEST_SESSION_TREE/$S" \
  "cd $HARNEST && date > $S" "date > ~/$S" "date > /tmp/../$HARNEST/$S" "date > /tmp/.\\./x" "date > /tmp/\$X" \
  "date > /tmp/{a,b}" "date > /tmp/*" "date > /tmp" "date > /tmpx/a" "date > /dev/../$HARNEST/$S" \
  "date > /tmp/dw-redir-link-$$/$S" "date > /tmp/\$(date)" "date >" "date > >(wc -l)"; do
  row 2 consumer "" $none "$c"
done
for c in "date > /tmp/a.txt" "date >> /tmp/a.txt" "date >/private/tmp/a.txt" "date > '/tmp/a b.txt'" "date &> /tmp/a.txt" \
  "date >| /tmp/a.txt" "ls ~/a/*.json 2>/dev/null | head -3; date" "date \"+\$(date +%s) \$HOME\" 2>/dev/null" "date && \\${nl}  date \\${nl}  > /tmp/a.txt" "date > /dev/null 2>&1" "date 2>/dev/null" "date &>/dev/null" "date >&2" "date 2>&-" \
  "cat > /tmp/a.md <<'EOF'${nl}> quoted > $S${nl}it's${nl}EOF" \
  "cat <<'EOF' > /tmp/a.md${nl}> $S${nl}EOF" "echo \"a > $S\"" "echo 'a > $S'" "echo a \\> $S" \
  "gh issue comment 5 --body 'x > $S'" "gh issue create --repo o/r --title \"the source clip isn't here\" --body \"\$(cat <<'EOF'${nl}> x${nl}EOF${nl})\"" "gh issue comment 5 --title 'ran (x). Then y' --body \"\$(cat <<'EOF'${nl}> x${nl}EOF${nl})\"" "gh issue view 5 --json body --jq '.body | length > 3' 2>/dev/null" \
  "gh issue comment 5 --body \"\$(cat <<'EOF'${nl}> it's \"quoted${nl}> $S${nl}EOF${nl})\"" "wc -l < $S"; do
  row 0 consumer "" $none "$c"
done
# a harness checkout kept under /tmp is still the harness
mkdir -p "/tmp/dw-redir-root-$$"
jq -n --arg c "date > /tmp/dw-redir-root-$$/$S" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: "/nonexistent", cwd: "/tmp"}' \
  | genv HARNEST_SESSION_TREE="/tmp/dw-redir-root-$$" gd consumer >/dev/null 2>&1
eq "consumer redirect into a session tree under /tmp" 2 $?
rm -f "/tmp/dw-redir-link-$$"; rmdir "/tmp/dw-redir-root-$$"
# the rule is the consumer's alone
row 0 implementer "" $none 'date > notes.md'
row 0 curator "" $none 'date > notes.md'

# --- ui-check (Task 8b): the consumer runs node only as the fixed runner on a /tmp/dw-ui-*.json spec
uic="$HARNEST/tools/ui-check/ui-check.mjs"
uspec="/tmp/dw-ui-guard-$$.json"
printf '{"steps": []}\n' > "$uspec"
ln -sf "$uspec" "/tmp/dw-ui-guard-link-$$.json"
row 0 consumer "" $none "node $uic $uspec"
row 0 consumer "" $none "node $uic $uspec" # twice: the guard keeps no state
row 2 consumer "" $none 'node -e "require(\"child_process\").execSync(\"id\")"'
row 2 consumer "" $none 'node /tmp/other.mjs'
row 2 consumer "" $none "node $uic /tmp/x.json"
row 2 consumer "" $none "node $uic /tmp/dw-ui-guard-link-$$.json"
row 2 consumer "" $none "node $uic /tmp/dw-ui-missing-$$.json"
row 2 consumer "" $none "node $uic /tmp/../tmp/dw-ui-guard-$$.json"
row 2 consumer "" $none "node $uic $uspec --inspect"
row 2 consumer "" $none "node --inspect $uic $uspec"
row 2 consumer "" $none "node tools/ui-check/ui-check.mjs $uspec"
row 2 consumer "" $none "node /tmp/tools/ui-check/ui-check.mjs $uspec"
row 2 consumer "" $none "/usr/local/bin/node $uic $uspec"
row 2 consumer "" $none "$uic $uspec"
row 2 consumer "" $none "NODE_OPTIONS=--require=/tmp/x.js node $uic $uspec"
row 2 consumer "" $none "env NODE_OPTIONS=x node $uic $uspec"
row 2 consumer "" $none "node $uic $uspec | sh"
row 2 consumer "" $none "node $uic $uspec > /tmp/out.json"
row 2 consumer "" $none "node $uic $uspec; node -e 1"
row 2 consumer "" $none "date && node $uic $uspec"
row 2 consumer "" $none 'npx playwright test'
row 2 consumer "" $none 'npm exec playwright'
row 2 consumer "" $none 'npm install playwright'
row 2 consumer "" $none 'xargs node < /tmp/args'
row 2 consumer "" $none 'timeout 60 node -e 1'
row 2 consumer "" $none 'bash -c "node -e 1"'
# a segment that is only an assignment has no command word, and is scanned all the same
row 2 consumer "" $none 'x=node; $x -e 1'
row 2 consumer "" $none 'x=npx; $x playwright test'
row 0 consumer "" $none 'gh issue comment 5 --body "ran node -e and npx playwright: neither is allowed"'
row 0 implementer "" $none 'node -e 1'
row 0 implementer "" $none 'npx vitest run'
# the consumer writes no file under tools/ui-check
uirow() {  # uirow <expect> <tool> <path>
  jq -n --arg t "$2" --arg p "$3" '{tool_name: $t, tool_input: {file_path: $p, content: "x"}, cwd: "/tmp"}' \
    | gd consumer >/dev/null 2>&1
  eq "consumer $2 $3" "$1" $?
}
uirow 2 Write "$uic"
uirow 2 Edit "$HARNEST/tools/ui-check/package.json"
uirow 2 Write "$HARNEST/tools/ui-check/node_modules/playwright-core/index.js"
uirow 0 Write "/tmp/dw-ui-guard-other-$$.json"
# no role writes gh's config or data dir: an alias or extension there runs unseen (harnest#453)
ghrow() {  # ghrow <expect> <role> <tool> <path>
  jq -n --arg t "$3" --arg p "$4" '{tool_name: $t, tool_input: {file_path: $p, content: "x"}, cwd: "/tmp"}' \
    | gd "$2" >/dev/null 2>&1
  eq "$2 $3 $4" "$1" $?
}
for r in implementer lead consumer curator; do
  ghrow 2 $r Write "$HOME/.config/gh/config.yml"
  ghrow 2 $r Edit "$HOME/.local/share/gh/extensions/gh-ba/gh-ba"
done
( export GH_CONFIG_DIR="$T/ghc"; ghrow 2 implementer Write "$T/ghc/config.yml" )
ghrow 0 implementer Write "/tmp/gh-notes.md"
rm -f "$uspec" "/tmp/dw-ui-guard-link-$$.json"

# --- contract runner (R6): the tester runs python only as the contract runner on its drafts
crun="$HARNEST/contract/run.py"
cid="GT-G$$"
# the runner's one drafts dir; shared with live sessions, so only this run's files go,
# and open to the tester's own user, as the loop makes it (harnest#453)
mkdir -p /tmp/dw-contract; chmod 1777 /tmp/dw-contract 2>/dev/null || true
printf '{"id": "%s", "steps": []}\n' "$cid" > "/tmp/dw-contract/$cid.json"
ln -sf "/tmp/dw-contract/$cid.json" "/tmp/dw-contract/GT-L$$.json"
# crow <expect> <HARNEST_ROLE> <command>
crow() {
  jq -n --arg c "$3" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: "/nonexistent", cwd: "/tmp"}' \
    | HARNEST_ROLE="$2" gd consumer >/dev/null 2>&1
  eq "consumer(${2:-no role}): $3" "$1" $?
}
crow 0 tester "python3 $crun --cases-dir /tmp/dw-contract $cid"
crow 0 tester "python3 $crun --cases-dir /tmp/dw-contract $cid $cid"
crow 2 regression "python3 $crun --cases-dir /tmp/dw-contract $cid"
crow 2 "" "python3 $crun --cases-dir /tmp/dw-contract $cid"
crow 2 tester 'python3 -c "import os; os.system(\"id\")"'
crow 2 tester 'python3 /tmp/x.py'
crow 2 tester "python $crun --cases-dir /tmp/dw-contract $cid"
crow 2 tester "python3 -I $crun --cases-dir /tmp/dw-contract $cid"
crow 2 tester "python3 contract/run.py --cases-dir /tmp/dw-contract $cid"
crow 2 tester "python3 /tmp/contract/run.py --cases-dir /tmp/dw-contract $cid"
crow 2 tester "$crun --cases-dir /tmp/dw-contract $cid"
crow 2 tester "python3 $crun $cid"
crow 2 tester "python3 $crun --cases-dir /tmp $cid"
crow 2 tester "python3 $crun --cases-dir $HARNEST/contract/cases S-F002"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract/../dw-contract $cid"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract ../x"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract GT-M$$"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract GT-L$$"
crow 2 tester "python3 $crun --token abc --cases-dir /tmp/dw-contract $cid"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract $cid --token abc"
crow 2 tester "DW_TOKEN=abc python3 $crun --cases-dir /tmp/dw-contract $cid"
crow 2 tester "env DW_TOKEN=abc python3 $crun --cases-dir /tmp/dw-contract $cid"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract $cid --url http://elsewhere:1/mcp"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract $cid --level smoke"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract $cid > /tmp/out.json"
crow 2 tester "python3 $crun --cases-dir /tmp/dw-contract $cid; python3 -c 1"
crow 2 tester "date && python3 $crun --cases-dir /tmp/dw-contract $cid"
crow 2 tester 'x=python3; $x -c 1'
crow 2 tester 'bash -c "python3 -c 1"'
crow 0 tester 'gh issue comment 5 --body "ran python3 contract/run.py on the draft"'
rm -f "/tmp/dw-contract/$cid.json" "/tmp/dw-contract/GT-L$$.json"
# --- the dw setup runner (harnest#458): the tester's one other python line
dsr="$HARNEST/tools/dw-setup/dw-setup.py"
dspec="/tmp/dw-setup-gt$$.json"
printf '{"case": "C-F1", "steps": []}\n' > "$dspec"
ln -sf "$dspec" "/tmp/dw-setup-gtl$$.json"
crow 0 tester "python3 $dsr $dspec"
crow 2 regression "python3 $dsr $dspec"
crow 2 "" "python3 $dsr $dspec"
crow 2 tester "python3 -I $dsr $dspec"
crow 2 tester "python3 tools/dw-setup/dw-setup.py $dspec"
crow 2 tester "python3 /tmp/tools/dw-setup/dw-setup.py $dspec"
crow 2 tester "python3 $dsr /tmp/dw-setup-missing-$$.json"
crow 2 tester "python3 $dsr /tmp/dw-setup-gtl$$.json"
crow 2 tester "python3 $dsr /tmp/other-$$.json"
crow 2 tester "python3 $dsr /tmp/dw-setup-../x.json"
crow 2 tester "python3 $dsr $dspec $dspec"
crow 2 tester "python3 $dsr $dspec > /tmp/out.json"
crow 2 tester "python3 $dsr $dspec; python3 -c 1"
crow 2 tester "CODEX_HOME=/x python3 $dsr $dspec"
crow 2 tester "python3 $HARNEST/tools/dw-setup/remote.py --checkout /x"
uirow 2 Write "$dsr"
uirow 2 Edit "$HARNEST/tools/dw-setup/remote.py"
uirow 0 Write "/tmp/dw-setup-gt2-$$.json"
rm -f "$dspec" "/tmp/dw-setup-gtl$$.json"
row 0 implementer "" $none 'python3 -m pytest -q'
# the implementer and lead never touch the harness's contract/ (contract/README.md, "Keeping the asymmetry")
for r in implementer lead; do
  row 2 $r "" $none 'cat $HARNEST_ROOT/contract/cases/S-F002.json'
  row 2 $r "" $none 'cp /tmp/x.json "${HARNEST_ROOT}/contract/cases/S-F002.json"'
  row 2 $r "" $none "sed -i '' s/x/y/ $HARNEST/contract/cases/S-F002.json"
  row 2 $r "" $none "python3 $crun --cases-dir /tmp/dw-contract S-F002"
  row 0 $r "" $none 'ls tests/contract && git status'
done

# contract cases: the tester's, add-only; Edit/Write under a fake harness root and a session tree
croot="$T/croot"; mkdir -p "$croot/contract/cases"
printf '{"id": "C-F001", "steps": []}\n' > "$croot/contract/cases/C-F001.json"
printf 'print(1)\n' > "$croot/contract/run.py"
printf '### C-F001 — a case\nexpected: it works.\ncleanup: none.\n' > "$croot/regression-suite-complete.md"
git -C "$croot" init -q && git -C "$croot" add -A && git -C "$croot" -c user.name=t -c user.email=t@t commit -qm base
cbase=$(git -C "$croot" rev-parse HEAD)
ctree="$T/ctree"; git -C "$croot" worktree add -q --detach "$ctree" HEAD
printf '{"id": "C-F008", "steps": []}\n' > "$ctree/contract/cases/C-F008.json"   # this session's draft, already copied
# cwrow <expect> <guard role> <HARNEST_ROLE> <tool> <path> [tool_input json] [HARNEST_SESSION_BASE; "-" unsets]
cwrow() {
  local -a e=(HARNEST_ROOT="$croot" HARNEST_SESSION_TREE="$ctree" HARNEST_ROLE="$3")
  [ "${7:-}" = - ] || e+=(HARNEST_SESSION_BASE="${7:-$cbase}")
  jq -n --arg t "$4" --arg p "$5" --argjson i "${6:-"{}"}" '{tool_name: $t, tool_input: ({content: "{}"} + $i + {file_path: $p}), cwd: "/tmp"}' \
    | genv "${e[@]}" gd "$2" >/dev/null 2>&1
  eq "contract cases, $2(${3:-no role}) $4 ${5#"$T"/}${7:+ base=$7}" "$1" $?
}
cwrow 0 consumer tester Write "$croot/contract/cases/C-F009.json"
cwrow 0 consumer tester Write "$ctree/contract/cases/C-F009.json"
cwrow 0 consumer tester Edit "$ctree/contract/cases/C-F008.json" '{"old_string": "[]", "new_string": "[1]"}'
cwrow 2 consumer tester Write "$croot/contract/cases/C-F001.json"
cwrow 2 consumer tester Edit "$croot/contract/cases/C-F001.json" '{"old_string": "[]", "new_string": "[1]"}'
# a case-insensitive disk: Contract/ is contract/, and HEAD:Contract/... would miss the committed file
cwrow 2 consumer tester Write "$croot/Contract/cases/C-F001.json"
cwrow 2 consumer tester Write "$croot/contract/Cases/C-F009.json"
cwrow 2 implementer "" Write "$croot/CONTRACT/cases/C-F009.json"
cwrow 2 consumer tester Write "$ctree/contract/cases/C-F001.json"
cwrow 2 consumer tester Edit "$ctree/contract/cases/C-F001.json" '{"old_string": "[]", "new_string": "[1]"}'
cwrow 2 consumer tester Write "$ctree/contract/cases/C-F009.json" '{}' -
cwrow 2 consumer tester Write "$ctree/contract/cases/C-F009.json" '{}' main
cwrow 2 consumer regression Write "$croot/contract/cases/C-F009.json"
cwrow 2 consumer regression Write "$ctree/contract/cases/C-F009.json"
cwrow 2 consumer "" Write "$ctree/contract/cases/C-F009.json"
cwrow 2 consumer tester Write "$croot/contract/run.py"
cwrow 2 consumer tester Write "$ctree/contract/mcp_client.py"
cwrow 2 consumer tester Write "$ctree/contract/cases/evil.json"
cwrow 2 consumer tester Write "$ctree/contract/cases/sub/C-F009.json"
cwrow 2 consumer tester Write "$ctree/contract/cases/../run.py"
cwrow 2 implementer "" Write "$croot/contract/cases/C-F009.json"
cwrow 2 implementer "" Edit "$croot/contract/cases/C-F001.json" '{"old_string": "[]", "new_string": "[1]"}'
cwrow 2 lead "" Write "$croot/contract/cases/C-F009.json"
cwrow 0 implementer "" Write "/tmp/contract/cases/C-F009.json"
cwrow 0 consumer tester Write "/tmp/dw-contract/C-F009.json"
# a suite's `runner: script` goes only on a case added since the baseline, never on a pending one
# rsrow <expect> <guard role> <label> <tool_input json, file_path added> [tree]
rsrow() {
  local r="$croot"; [ -n "${5:-}" ] && r="$ctree"
  jq -n --arg p "$r/regression-suite-complete.md" --argjson i "$4" '{tool_name: ($i.content | if . then "Write" else "Edit" end), tool_input: ($i + {file_path: $p}), cwd: "/tmp"}' \
    | HARNEST_ROOT="$croot" HARNEST_SESSION_TREE="$ctree" HARNEST_SESSION_BASE="$cbase" HARNEST_ROLE=tester gd "$2" >/dev/null 2>&1
  eq "runner: script, $2: $3${5:+ (tree)}" "$1" $?
}
rsrow 0 consumer "on a new case" '{"old_string": "cleanup: none.\n", "new_string": "cleanup: none.\n\n### C-F002 — new\nexpected: x.\nrunner: script\n"}'
rsrow 0 consumer "on a new case" '{"old_string": "cleanup: none.\n", "new_string": "cleanup: none.\n\n### C-F002 — new\nexpected: x.\nrunner: script\n"}' tree
rsrow 0 consumer "Write with a new scripted case" '{"content": "### C-F001 — a case\nexpected: it works.\ncleanup: none.\n\n### C-F002 — new\nrunner: script\n"}'
rsrow 2 consumer "added to a committed case" '{"old_string": "cleanup: none.\n", "new_string": "cleanup: none.\nrunner: script\n"}'
rsrow 2 consumer "added to a committed case" '{"old_string": "cleanup: none.\n", "new_string": "cleanup: none.\nrunner: script\n"}' tree
rsrow 2 consumer "Write adding it to a committed case" '{"content": "### C-F001 — a case\nexpected: it works.\ncleanup: none.\nrunner: script\n"}'
rsrow 2 consumer "on a new pending case" '{"old_string": "cleanup: none.\n", "new_string": "cleanup: none.\n\n### C-F002 — new\npending: #12\nrunner: script\n"}'
rsrow 0 curator "the curator applying an approved graduation" '{"old_string": "cleanup: none.\n", "new_string": "cleanup: none.\nrunner: script\n"}'
git -C "$croot" worktree remove --force "$ctree"

# --- the escalation delegate (R19): it rules on one issue, lifts Don's park
# and approves a plan only right after its own ruling on that issue, which
# carries this session's token (HARNEST_DELEGATE_NONCE).
# #21: a fresh ruling; #22: a fresh pass-through; #23: an hour-old ruling;
# #24: a fresh ruling listing a taste question; #25: gh fails; #26: another
# session's token; #27: posted by someone else; #28: no Kinds line; #29: an
# unknown kind; #30: a fresh ruling that declines a trust question.
now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
old="$(date -u -r $(( $(date +%s) - 3600 )) +%Y-%m-%dT%H:%M:%SZ)"
tok=0123456789abcdef0123456789abcdef
mk() { # mk <when> <author> <body>: the --jq answer for the newest comment
  jq -cn --arg t "$1" --arg a "$2" --arg b "$3" '{createdAt: $t, author: $a, body: $b}'
}
sl="<!-- harnest:delegate-session $tok -->"
c21="$(mk "$now" dkackman "**Ruling (delegate for Don, x): approved.**
Kinds: scope, none

$sl")"
c22="$(mk "$now" dkackman "**Passed to Don (delegate, x): taste.**
Kinds: taste
$sl")"
c23="$(mk "$old" dkackman "**Ruling (delegate for Don, x): approved.**
Kinds: scope
$sl")"
c24="$(mk "$now" dkackman "**Ruling (delegate for Don, x): approved.**
Kinds: scope, \`taste\`
$sl")"
c26="$(mk "$now" dkackman "**Ruling (delegate for Don, x): approved.**
Kinds: scope
<!-- harnest:delegate-session ffffffffffffffffffffffffffffffff -->")"
c27="$(mk "$now" someone-else "**Ruling (delegate for Don, x): approved.**
Kinds: scope
$sl")"
c28="$(mk "$now" dkackman "**Ruling (delegate for Don, x): approved.**
$sl")"
c29="$(mk "$now" dkackman "**Ruling (delegate for Don, x): approved.**
Kinds: scope, whatever
$sl")"
c30="$(mk "$now" dkackman "**Ruling (delegate for Don, x): declined. Don't build; nothing third-party runs.**
Kinds: scope, trust
$sl")"
for i in 21 22 23 24 26 27 28 29 30; do v="c$i"; printf '%s' "${!v}" > "$T/c$i.json"; done
stub_gh 'case "$*" in
  *"view 25"*) exit 1 ;;
  *"view 2"[1-9]*|*"view 30"*) n="$(printf "%s" "$*" | sed -E "s/.*view ([23][0-9]).*/\1/")"; cat "'"$T"'/c$n.json" ;;
  *) exit 1 ;;
esac'
# drow <expect> <issue> <command> [token]: a delegate call working <issue> on dw
# dgrow <expect> <issue> <command> [token]: a delegate call on issue <issue>
dgrow() {
  local want="$1" issue="$2" cmd="$3" t="${4-$tok}" rc
  jq -n --arg c "$cmd" '{tool_name: "Bash", tool_input: {command: $c}, transcript_path: "/nonexistent", cwd: "/tmp"}' \
    | HARNEST_ISSUE="$issue" HARNEST_TICKET_REPO=dkackman/diffusers-workflow HARNEST_DELEGATE_NONCE="$t" \
      gd delegate >/dev/null 2>&1
  rc=$?
  eq "delegate@#$issue${t:+}: $cmd" "$want" "$rc"
}
R=dkackman/diffusers-workflow
printf '**Ruling (delegate for Don, x): approved.**\n' > /tmp/ruling.md
for n in 21 22 23 24 25 26 27 28 29; do
  dgrow 0 $n "gh issue view $n --repo $R --comments"
  dgrow 0 $n "gh issue list --repo $R --label owner:don"
  dgrow 0 $n "gh issue comment $n --repo $R --body-file /tmp/ruling.md"
done
# lifting the park and approving: only after a fresh ruling, never on taste/trust
dgrow 0 21 "gh issue edit 21 --repo $R --remove-label owner:don --remove-label status:plan-review --add-label owner:lead --add-label status:plan-approved"
dgrow 0 21 "gh issue edit 21 --repo $R --remove-label owner:don --remove-label status:needs-approval --add-label owner:implementer"
dgrow 2 22 "gh issue edit 22 --repo $R --remove-label owner:don --add-label owner:lead"
dgrow 2 22 "gh issue edit 22 --repo $R --add-label status:plan-approved"
dgrow 0 22 "gh issue edit 22 --repo $R --add-label delegate:passed"
dgrow 2 23 "gh issue edit 23 --repo $R --remove-label owner:don --add-label owner:lead"
dgrow 2 23 "gh issue edit 23 --repo $R --add-label status:plan-approved"
dgrow 2 24 "gh issue edit 24 --repo $R --add-label status:plan-approved"
dgrow 0 24 "gh issue edit 24 --repo $R --remove-label owner:don --remove-label status:plan-review --add-label owner:lead"
dgrow 2 25 "gh issue edit 25 --repo $R --remove-label owner:don --add-label owner:lead"
# a ruling that declines a trust question: it goes to the lead's close-out as
# declined (owner:lead + wontfix), and is never an approval (R19, dw#1678)
dgrow 0 30 "gh issue edit 30 --repo $R --remove-label owner:don --remove-label status:plan-review --add-label owner:lead --add-label wontfix"
dgrow 2 30 "gh issue edit 30 --repo $R --add-label status:plan-approved"
dgrow 2 30 "gh issue edit 30 --repo $R --remove-label owner:don --remove-label status:plan-review --add-label owner:lead --add-label status:plan-approved"
dgrow 2 25 "gh issue edit 25 --repo $R --add-label status:plan-approved"
# another session's token, someone else's comment, no or an unknown kind, no token at all
for n in 26 27 28 29; do
  dgrow 2 $n "gh issue edit $n --repo $R --remove-label owner:don --add-label owner:lead"
  dgrow 2 $n "gh issue edit $n --repo $R --add-label status:plan-approved"
done
dgrow 2 21 "gh issue edit 21 --repo $R --remove-label owner:don --add-label owner:lead" ""
dgrow 2 21 "gh issue edit 21 --repo $R --add-label status:plan-approved" "short"
# gh is gh issue only
dgrow 2 21 "gh api repos/$R/issues/21/labels -X POST -f labels[]=status:plan-approved"
dgrow 2 21 "gh api graphql -f query=x"
dgrow 2 21 "gh pr list --repo $R"
dgrow 2 21 "gh repo view $R"
# only its own issue, with the repo named; nothing that closes, files, moves or deletes
dgrow 2 21 "gh issue comment 22 --repo $R --body-file /tmp/ruling.md"
dgrow 2 21 "gh issue edit 22 --repo $R --add-label delegate:passed"
dgrow 2 21 "gh issue comment 21 --body-file /tmp/ruling.md"
dgrow 2 21 "gh issue comment 21 --repo dkackman/harnest --body-file /tmp/ruling.md"
dgrow 2 "" "gh issue comment 21 --repo $R --body-file /tmp/ruling.md"
dgrow 2 21 "gh issue close 21 --repo $R --reason \"not planned\""
dgrow 2 21 "gh issue reopen 21 --repo $R"
dgrow 2 21 "gh issue create --repo $R --title x --body y"
dgrow 2 21 "gh issue delete 21 --repo $R --yes"
dgrow 2 21 "gh issue transfer 21 dkackman/harnest --repo $R"
dgrow 2 21 "gh issue edit 21 --repo $R --add-label status:verified"
dgrow 2 21 "gh issue edit 21 --repo $R --add-label release-blocker"
# every other role is still refused, whatever the newest comment says
for r in implementer lead consumer curator reviewer; do
  row 2 $r "" $none "gh issue edit 21 --repo $R --add-label status:plan-approved"
  row 2 $r "" $none "gh issue edit 21 --repo $R --remove-label owner:don --add-label owner:lead"
done
rm -f /tmp/ruling.md
# the parsers are cached within a run (guard.py _memo): a split seen first inside a substitution,
# where substitutions() resets UNBALANCED after, still sets it when met again as a line of its own
cat > "$T/memo.py" <<'PY'
import sys
path = sys.argv[1]
src = open(path).read().rsplit("\ntry:\n    main()", 1)[0]
ns = {"__file__": path, "__name__": "guard"}
exec(compile(src, path, "exec"), ns)
ns["substitutions"]("echo $(gh issue close 5 it's)")
before = ns["UNBALANCED"]
ns["segments"]("gh issue close 5 it's")
print(before, ns["UNBALANCED"])
PY
got="$(python3 "$T/memo.py" "$guard")"
eq "an unmatched quote seen first inside a substitution still counts on its own line" "False True" "$got"
# --- the tester bench's deny list (harnest#438): HARNEST_BENCH_DENY names a server-pattern-reason
# table; a bench session on that server cannot run a matching workflow, nor rerun a job it cannot see
printf 'server\tpattern\treason\nmini-ai\ttemplates/(minimax|minimax-h3-image|pika-h3)/\tH3 panics mini-ai (dw#1905)\nmini-ai\tMiniMax-H3\tH3 panics mini-ai (dw#1905)\n' > "$T/deny.tsv"
# mrow <expect> <target> <deny file or ""> <tool> <tool_input json>
mrow() {
  local want="$1" tgt="$2" deny="$3" tool="$4" input="$5" rc
  jq -n --arg t "$tool" --argjson i "$input" '{tool_name: $t, tool_input: $i, cwd: "/tmp"}' \
    | genv HARNEST_TARGET="$tgt" HARNEST_BENCH_DENY="$deny" gd consumer >/dev/null 2>"$T/mrow.err"
  rc=$?
  eq "bench deny: $tool $input on ${tgt:-lem} (${deny:+listed}${deny:-no list})" "$want" "$rc"
}
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__run_workflow '{"workflow_path":"templates/minimax/chained-segments","arguments":{"segments":4}}'
has  "  the refusal names the reason" "dw#1905" "$(cat "$T/mrow.err")"
has  "  and says to hand the issue back to lem" "target:lem" "$(cat "$T/mrow.err")"
mrow 2 mini-ai "$T/deny.tsv" mcp__plugin_dw_dw__run_workflow '{"workflow_path":"templates/pika-h3/text-to-video"}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__run_workflow '{"workflow":{"steps":[{"pipeline":{"model":"MiniMaxAI/MiniMax-H3"}}]}}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__run_workflow '{"workflow_path":"templates/minimax-h3-image/text-to-image"}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__rerun_job '{"job_id":"abc123"}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__run_workflow '{"workflow_path":"templates//minimax/chained-segments"}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__run_workflow '{"workflow_path":"templates/./minimax/chained-segments"}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__run_workflow '{"workflow_path":"templates/flux3/../minimax/chained-segments"}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__run_workflow '{"workflow_path":"./templates/minimax/chained-segments"}'
mrow 0 mini-ai "$T/deny.tsv" mcp__dw__run_workflow '{"workflow_path":"templates/flux3/text-to-image"}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__save_workflow '{"name":"my/walk","workflow":{"steps":[{"pipeline":{"model":"MiniMaxAI/MiniMax-H3"}}]}}'
mrow 2 mini-ai "$T/deny.tsv" mcp__dw__save_workflow '{"name":"my/walk","workflow":{"steps":[{"workflow":"templates/minimax/chained-segments"}]}}'
mrow 0 mini-ai "$T/deny.tsv" mcp__dw__save_workflow '{"name":"my/still","workflow":{"steps":[{"pipeline":{"model":"black-forest-labs/FLUX.3-Klein"}}]}}'
mrow 0 mini-ai "$T/deny.tsv" mcp__dw__validate_workflow '{"workflow_path":"templates/minimax/chained-segments"}'
mrow 0 lem     "$T/deny.tsv" mcp__dw__run_workflow '{"workflow_path":"templates/minimax/chained-segments"}'
mrow 0 mini-ai ""            mcp__dw__run_workflow '{"workflow_path":"templates/minimax/chained-segments"}'
mrow 2 mini-ai "$T/no-such.tsv" mcp__dw__run_workflow '{"workflow_path":"templates/flux3/text-to-image"}'
has  "  an unreadable list refuses (fails closed)" "HARNEST_BENCH_DENY" "$(cat "$T/mrow.err")"
eq   "bench deny: the consumer hook sees run_workflow, rerun_job and save_workflow" "1 1 1" \
  "$(m="$(bash -c '. "$1/providers.sh" >/dev/null 2>&1; guard_settings consumer' _ "$HARNEST" | jq -r '.hooks.PreToolUse[0].matcher')"
     python3 -c 'import re,sys; m=sys.argv[1]; print(*(int(bool(re.fullmatch(m, t))) for t in ("mcp__dw__run_workflow","mcp__dw__rerun_job","mcp__dw__save_workflow")))' "$m")"
eq   "  but not every MCP call" 0 \
  "$(m="$(bash -c '. "$1/providers.sh" >/dev/null 2>&1; guard_settings consumer' _ "$HARNEST" | jq -r '.hooks.PreToolUse[0].matcher')"
     python3 -c 'import re,sys; print(int(bool(re.fullmatch(sys.argv[1], "mcp__dw__get_job"))))' "$m")"
finish
