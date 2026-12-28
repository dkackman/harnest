# lib/release.sh: the pure parts of run-release.sh (roadmap R14 item 2), kept
# apart so tests/test-release.sh can run them offline. Sourced after
# providers.sh; nothing here calls gh, git or ssh.
#
# State lives on the release issue as marker comments, one per gate result:
#
#   <!-- harnest:release-gate <gate> <sha> <result> <ts> <mac> -->
#
# gate    check | ci | preflight | regression | review | security
# sha     the full origin/develop commit it ran against
# result  pass | fail | accepted | carried
#
# `accepted` is Don's decision recorded by `run-release.sh <v> accept`: a gate
# that failed or ran on an earlier commit, taken as good enough for this one.
# `carried` is a pass or acceptance on an earlier commit that the driver
# carried forward, because every commit since was one it may carry across
# (release_carry_ok). A later marker (by its signed ts) for the same gate
# and commit replaces an earlier one.
#
# A known problem Don has accepted for the whole release is a waiver, one
# marker per issue, which every later `check` honours:
#
#   <!-- harnest:release-waive <n> <mac> -->
#
# <mac> is an HMAC under a key only Don's machine holds (lib/release_mac.py,
# harnest#140): every agent posts as the same login, so a marker without a
# valid one is ignored, and a gate without a verified marker has not passed.

# Whether the notes exist is read from docs/RELEASING.md at the commit being
# cut, not from a marker: it is a fact of the tree.
RELEASE_GATES_FOR_CUT="check ci preflight regression review security"
RELEASE_MAC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/release_mac.py"

# release_marker <issue> <gate> <sha> <result> [<ts>]
# <ts> (epoch seconds, default now) orders markers for the same gate and commit.
release_marker() {
  local ts="${5:-$(date +%s)}" mac
  mac="$(python3 "$RELEASE_MAC" sign "release-gate $1 $2 $3 $4 $ts")" || return 1
  printf '<!-- harnest:release-gate %s %s %s %s %s -->\n' "$2" "$3" "$4" "$ts" "$mac"
}

# release_ledger <issue> <marker>: records a marker run-release.sh posted, so
# a reader notices if a comment carrying it is later deleted or edited.
release_ledger() {
  python3 "$RELEASE_MAC" ledger "$1" "$2"
}

# release_gate_results <issue>
# stdin: the release issue's comments as `gh issue view --json comments`
# gives them. stdout: "<gate> <sha> <result>" per gate and commit whose
# marker verifies, the latest signed ts winning. Fails (status 3) when a
# marker in the ledger is no longer on the issue.
release_gate_results() {
  python3 "$RELEASE_MAC" gate-results "$1"
}

# release_gate_ok <gate> <sha>
# stdin: release_gate_results output. True when the gate passed, was
# accepted, or was carried, on exactly this commit.
release_gate_ok() {
  awk -v g="$1" -v s="$2" '$1 == g && $2 == s && ($3 == "pass" || $3 == "accepted" || $3 == "carried") { ok = 1 } END { exit !ok }'
}

# release_waive_marker <issue> <n>
release_waive_marker() {
  local mac
  mac="$(python3 "$RELEASE_MAC" sign "release-waive $1 $2")" || return 1
  printf '<!-- harnest:release-waive %s %s -->\n' "$2" "$mac"
}

# release_waivers <issue>
# stdin: the release issue's comments, as for release_gate_results.
# stdout: the waived issue numbers whose marker verifies, space-separated.
release_waivers() {
  python3 "$RELEASE_MAC" waivers "$1"
}

# release_drop_waived <waived numbers>
# stdin: problem lines as check builds them ("#N ..."). stdout: the lines
# whose issue is not waived. A line not about one issue is always kept.
release_drop_waived() {
  awk -v w=" $1 " '
    match($0, /^#[0-9]+ /) { n = substr($0, 2, RLENGTH - 2); if (index(w, " " n " ")) next }
    { print }
  '
}

# release_carry_ok <gate> <carryable issue numbers>
# stdin: one line per commit since the gate last passed, tab-separated:
#   <sha> <parent count> <subject> <files, space-separated>
# stdout: each commit the gate may not be carried across. True when there is
# none. A merge is carried (its own commits are judged in the range too). A
# commit that touches only docs/RELEASING.md (the notes) is carried for every
# gate. A commit whose subject names a carryable issue - a closed
# release-blocker that was verified or reviewed - is carried for review and
# security, whose findings the loop fixed and verified, but never for
# regression: the suite is the only check of what that fix did elsewhere.
release_carry_ok() {
  awk -F'\t' -v gate="$1" -v ok=" $2 " '
    $2 > 1 { next }
    $4 == "docs/RELEASING.md" { next }
    gate != "regression" && match($3, /^[a-z]+(\([^)]*\))?!?: #[0-9]+/) {
      n = substr($3, RSTART, RLENGTH); sub(/^.*#/, "", n)
      if (index(ok, " " n " ")) next
    }
    { print substr($1, 1, 10) " " $3; bad = 1 }
    END { exit bad }
  '
}

# release_missing_gates <sha>
# stdin: release_gate_results output. stdout: each gate cut needs that has
# not passed or been accepted on <sha>, space-separated.
release_missing_gates() {
  local results gate missing=""
  results="$(cat)"
  for gate in $RELEASE_GATES_FOR_CUT; do
    printf '%s\n' "$results" | release_gate_ok "$gate" "$1" || missing="$missing $gate"
  done
  printf '%s\n' "${missing# }"
}

# release_board_problems <release_issue> [<parents with a stage closed>]
# stdin: classify_issues rows (number, queue, parent, reason; tab-separated).
# stdout: one line per reason the board isn't ready to release. Work in
# flight - a fix waiting on verification or review, a feature stage being
# built, an issue no queue will pick up - lands in the release half-done.
# Issues with Don are not in flight. Nor is one the freeze holds before
# its work starts (a fix not yet made, a stage, a spec, a design), but the
# freeze also holds a fix already merged and awaiting verification, which
# lands in the release unverified unless it is finished or labeled
# release-blocker first. A feature counts as mid-build only when it is in
# the space-separated list of parents with a stage closed: until then
# nothing of it is on develop.
release_board_problems() {
  awk -F'\t' -v rel="$1" -v started=" ${2:-} " '
    $1 == rel { next }
    $2 == "wait" && match($4, /^release freeze \(#[0-9]+\): not a release-blocker \([a-z]+:[a-z]+ after it\)$/) {
      q = $4; sub(/^.*not a release-blocker \(/, "", q); sub(/ after it\)$/, "", q)
      if (q == "tester:verify" || q == "reviewer:docs" || q == "reviewer:ui")
        print "#" $1 " is merged but unverified (" q ", held by the freeze): let it verify, or label it release-blocker"
      next
    }
    $2 == "tester:verify" || $2 == "reviewer:docs" || $2 == "reviewer:ui" { print "#" $1 " waits on verification (" $2 ")"; next }
    $2 == "lead:build" { print "#" $1 " is a stage being built (a release-blocker)"; next }
    $2 == "wait" && $4 == "building" && index(started, " " $1 " ") { print "#" $1 " is a feature with stages merged and more to build"; next }
    $2 == "stranded" { print "#" $1 " is stranded: " $4; next }
    $2 == "implementer:fix" || $2 == "tester:handoff" || $2 == "tester:answer" || $2 == "tester:spec" { print "#" $1 " is open work in " $2 " (a release-blocker)"; next }
  '
}

# release_open_with_commits <open issue numbers> [<numbers already flagged>]
# stdin: `git log --format='%h %s' origin/master..origin/develop`.
# stdout: one line per open issue that develop carries commits for, which
# ships unfinished whatever its labels say: a stage parked with Don after
# failed verifications, a stage merged under an older plan. A commit is an
# issue's when its subject starts `type(scope): #N` (the implementer's
# convention). An issue a later commit withdraws or reverts, naming it as
# `#N` in a subject that says so, is not flagged.
release_open_with_commits() {
  awk -v open=" $1 " -v flagged=" ${2:-} " '
    { subj = $0; sub(/^[^ ]+ /, "", subj) }
    match(subj, /^[a-z]+(\([^)]*\))?!?: #[0-9]+/) {
      n = substr(subj, RSTART, RLENGTH); sub(/^.*#/, "", n)
      if (!(n in first)) { first[n] = $1 " " subj; order[++k] = n }
    }
    tolower(subj) ~ /withdraw|revert/ {
      s = subj; sub(/^[a-z]+(\([^)]*\))?!?: #[0-9]+/, "", s)
      while (match(s, /#[0-9]+/)) { withdrawn[substr(s, RSTART + 1, RLENGTH - 1)] = 1; s = substr(s, RSTART + RLENGTH) }
    }
    END {
      for (i = 1; i <= k; i++) {
        n = order[i]
        if (index(open, " " n " ") && !index(flagged, " " n " ") && !(n in withdrawn))
          print "#" n " is open, but develop carries its commits (latest " first[n] ")"
      }
    }
  '
}

# release_closing_comments <owner>
# stdin: `gh issue list --json number,title,comments` output. stdout: one
# markdown section per issue with its last comment by <owner> (the loop's
# closing verification, which says what shipped), cut to 1500 characters.
# The notes session reads this rather than calling gh once per issue: gh
# can't combine --json with --comments, and 0.5.0's session fought that.
release_closing_comments() {
  jq -r --arg who "$1" '.[] |
    ([.comments[]? | select(.author.login == $who) | .body] | last // "") as $c |
    "## #\(.number) \(.title)\n\n\(if $c == "" then "(no closing comment)" elif ($c | length) > 1500 then $c[0:1500] + " [...]" else $c end)\n"'
}

# release_findings_valid <file>
# A review session's findings: a JSON array of objects with area, severity
# (blocker | follow-up), security (bool), title, file, detail. True when the
# file is exactly that; an empty array is valid (the area is clean).
release_findings_valid() {
  jq -e 'type == "array" and all(.[];
          type == "object"
          and (.area | type == "string")
          and (.severity == "blocker" or .severity == "follow-up")
          and (.security | type == "boolean")
          and (.title | type == "string" and length > 0)
          and (.file | type == "string")
          and (.detail | type == "string" and length > 0))' "$1" >/dev/null 2>&1
}

# release_insert_notes <releasing_md> <version> <section_file>
# Puts "### <version>" plus the section's body under "## Unreleased" in
# docs/RELEASING.md, replacing an existing "### <version>" section (a
# redraft) rather than adding a second one. The section file holds the body
# only, without the heading.
release_insert_notes() {
  python3 - "$1" "$2" "$3" <<'PYEOF'
import re, sys
path, version, section = sys.argv[1], sys.argv[2], open(sys.argv[3]).read().strip("\n")
text = open(path).read()
block = f"### {version}\n\n{section}\n\n"
existing = re.compile(r"^### " + re.escape(version) + r"\n.*?(?=^### |^## |\Z)", re.M | re.S)
if existing.search(text):
    text = existing.sub(lambda m: block, text, count=1)
else:
    unreleased = re.search(r"^## Unreleased\n", text, re.M)
    if not unreleased:
        sys.exit("no '## Unreleased' heading in " + path)
    rest = text[unreleased.end():]
    first = re.search(r"^### |^## ", rest, re.M)
    at = unreleased.end() + (first.start() if first else len(rest))
    text = text[:at] + block + text[at:]
open(path, "w").write(text)
PYEOF
}

# release_notes_section <releasing_md> <version>
# stdout: the body of the "### <version>" section, for the PR and release.
release_notes_section() {
  awk -v h="### $2" '
    $0 == h { on = 1; next }
    on && (/^### / || /^## /) { exit }
    on { print }
  ' "$1" | sed -e '/./,$!d'
}
