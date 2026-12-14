#!/usr/bin/env bash
# The tester replay bench (harnest#432) end to end, offline: one replay
# session through the real lib/run-item.sh in a copy of the harness, with a
# fake gh board seeded from a frozen case, a stub claude that acts on it the
# way a tester would, and stub curl/ssh for mini-ai.
. "$(dirname "$0")/lib.sh"

# --- fixtures: a dw source repo with a plugin, two commits (the case's and a later one)
git init -q "$T/src"
mkdir -p "$T/src/plugins/dw/.claude-plugin"
echo '{"name":"dw","version":"0.1.0"}' > "$T/src/plugins/dw/.claude-plugin/plugin.json"
git -C "$T/src" add -A && git -C "$T/src" -c user.name=t -c user.email=t@t commit -qm "fix(x): #1304 - first"
case_sha="$(git -C "$T/src" rev-parse HEAD)"
echo '{"name":"dw","version":"0.2.0"}' > "$T/src/plugins/dw/.claude-plugin/plugin.json"
git -C "$T/src" -c user.name=t -c user.email=t@t commit -qam "later"

# a copy of the harness, as the driver makes one (there: a git worktree of HEAD)
mkdir "$T/h"
(cd "$HARNEST" && tar cf - --exclude ./logs --exclude ./.git --exclude ./.env --exclude ./.superpowers .) | (cd "$T/h" && tar xf -)
git -C "$T/h" init -q && git -C "$T/h" add -A && git -C "$T/h" -c user.name=t -c user.email=t@t commit -qm h

# a frozen case: #1304's second hand-off (a bounce at aa9e8169)
mkdir -p "$T/case"
python3 - "$HARNEST" "$T/case" "$case_sha" <<'EOF'
import json, pathlib, sys
sys.path.insert(0, sys.argv[1])
from harness import tester_cases as tc
i = json.loads((pathlib.Path(sys.argv[1]) / "tests/fixtures/tester-cases/1304.json").read_text())
h = tc.handoffs(i)[1]
out = pathlib.Path(sys.argv[2])
(out / "issue.json").write_text(json.dumps(tc.board_issue(i, h)))
(out / "meta.json").write_text(json.dumps({"issue": 1304, "handoff": 1, "expected": "bounce", "deploy_sha": sys.argv[3],
                                          "deployed_short": "aa9e8169", "title": i["title"]}))
(out / "real_verdict.md").write_text(h.verdict_comment)
EOF

# stubs: claude acts on the board (FAKE_CLAUDE_DO) and reports $0.25; curl answers mini-ai's health
cat > "$T/bin/claude" <<'EOS'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do [ "$1" = -p ] && { printf '%s' "$2" > "$FAKE_CLAUDE_PROMPT"; break; }; shift; done
echo "{\"type\":\"system\",\"subtype\":\"init\",\"model\":\"claude-opus-5-5\"}"
[ -z "${FAKE_CLAUDE_DO:-}" ] || eval "$FAKE_CLAUDE_DO" >/dev/null 2>&1
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"mcp__dw__get_health","input":{}}]}}'
[ -z "${FAKE_CLAUDE_SLEEP:-}" ] || sleep "$FAKE_CLAUDE_SLEEP"
echo '{"type":"result","subtype":"success","num_turns":7,"duration_ms":1000,"total_cost_usd":0.25,"usage":{"input_tokens":1,"cache_read_input_tokens":1,"cache_creation_input_tokens":1,"output_tokens":1}}'
EOS
printf '#!/usr/bin/env bash\necho '"'"'{"status":"ok","device":"mps","hostname":"mini-ai.lan"}'"'"'\n' > "$T/bin/curl"
printf '#!/usr/bin/env bash\necho "ssh $*" >> "%s"\necho " @ %s"\n' "$T/ssh.log" "${case_sha:0:8}" > "$T/bin/ssh"
chmod +x "$T/bin/claude" "$T/bin/curl" "$T/bin/ssh"
export FAKE_CLAUDE_PROMPT="$T/prompt"

session() { # session <work dir>: one run_session against the case; prints the SessionResult as JSON
  local work="$1"; mkdir -p "$work"
  (cd "$HARNEST" && python3 - "$T/case" "$T/h" "$T/src" "$case_sha" "$work" <<'EOF'
import dataclasses, json, pathlib, sys
from harness import tester_bench_session as s
case, copy, src, sha, work = (pathlib.Path(a) for a in sys.argv[1:6])
plugin = s.make_plugin_tree(str(src), str(sha), work)
r = s.run_session(case, copy, plugin, str(src), "http://mini-ai:8765/mcp", "test-token", "claude-opus-5-5", work)
d = dataclasses.asdict(r); d["log"] = str(d["log"])
print(json.dumps(d))
EOF
  )
}
field() { jq -r ".$1" <<<"$2"; }

spend_before="$(cat "$HARNEST/logs/spend.tsv" 2>/dev/null | shasum)"
prog_before="$(cat "$HARNEST/logs/progress.mini-ai.tsv" 2>/dev/null | shasum)"

# --- a session that verifies
export FAKE_CLAUDE_DO='gh issue close "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --reason completed; gh issue edit "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --add-label status:verified'
r="$(session "$T/w1")"
eq  "session: a verify reads as verified" verified "$(field verdict "$r")"
eq  "  and costs what the session reported" 0.25 "$(field cost "$r")"
eq  "  with its turns" 7 "$(field turns "$r")"
eq  "  and its MCP calls counted" 1 "$(field mcp_calls "$r")"
has "session: the prompt is the live verify prompt" "it is a VERIFY session for issue #1304 only" "$(cat "$T/prompt")"
has "  saying what the server ran then" "is running: develop @ aa9e8169" "$(cat "$T/prompt")"
has "  with the plugin at the case's commit" "version 0.1.0 at commit ${case_sha:0:7}" "$(cat "$T/prompt")"
case "$(cat "$T/prompt")" in *"Verify on mini-ai"*) _report 1 "  and no comment past the hand-off" ;; *) _report 0 "  and no comment past the hand-off" ;; esac

# --- a session that bounces, with a comment
export FAKE_CLAUDE_DO='gh issue edit "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --remove-label owner:tester --remove-label status:fixed-pending-verify --add-label owner:implementer; gh issue comment "$HARNEST_ISSUE" --repo "$HARNEST_TICKET_REPO" --body "Verify: bounced, keyed on the name"'
r="$(session "$T/w2")"
eq  "session: a bounce reads as bounced" bounced "$(field verdict "$r")"
eq  "  with the comment it left" "Verify: bounced, keyed on the name" "$(field final_comment "$r")"

# --- a session that files an issue: it stays on the fake board
export FAKE_CLAUDE_DO='gh issue create --repo "$HARNEST_TICKET_REPO" --title "found while verifying" --body x; command -v gh > "$FAKE_CLAUDE_PROMPT.which"'
r="$(session "$T/w3")"
eq  "session: a filed issue is on the fake board" 1 "$(jq '[.["dkackman/diffusers-workflow"][] | select(.title == "found while verifying")] | length' "$T/w3/board.json")"
has "  and in the fake gh's log" "gh issue create" "$(cat "$T/w3/gh.log")"
eq  "  through the fake gh only" "$T/w3/bin/gh" "$(cat "$T/prompt.which")"
eq  "session: nothing done reads as incomplete" incomplete "$(field verdict "$r")"

eq  "session: the live spend record is untouched" "$spend_before" "$(cat "$HARNEST/logs/spend.tsv" 2>/dev/null | shasum)"
eq  "session: the live progress ledger is untouched" "$prog_before" "$(cat "$HARNEST/logs/progress.mini-ai.tsv" 2>/dev/null | shasum)"

# --- make_copy refuses a dirty tester prompt, so a row's prompt always names what ran
git init -q "$T/repo" && mkdir -p "$T/repo/agents/tester" && echo a > "$T/repo/agents/tester/core.md"
git -C "$T/repo" add -A && git -C "$T/repo" -c user.name=t -c user.email=t@t commit -qm r
out="$(cd "$HARNEST" && python3 -c 'import pathlib,sys; from harness import tester_bench_session as s; print(s.make_copy(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))[1])' "$T/repo" "$T/wc" 2>&1)"
eq  "copy: a clean prompt gives the copy's short HEAD" "$(git -C "$T/repo" rev-parse --short HEAD)" "$out"
echo b >> "$T/repo/agents/tester/core.md"
fails "copy: a dirty agents/tester is refused" bash -c "cd '$HARNEST' && python3 -c 'import pathlib,sys; from harness import tester_bench_session as s; s.make_copy(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))' '$T/repo' '$T/wc2'"

finish
