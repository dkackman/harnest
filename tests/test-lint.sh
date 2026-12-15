#!/usr/bin/env bash
# Static checks: every script parses under bash 3.2, shellcheck finds no
# errors, the Python parses, and every env knob a driver reads is named in
# the README or docs/harness/, whose knobs.md is their home (a knob nobody
# can find is a knob nobody sets on purpose).
. "$(dirname "$0")/lib.sh"
cd "$HARNEST" || exit 1
for f in providers.sh run-*.sh measure-base-ctx.sh tests/*.sh; do
  ok "bash -n $f" /bin/bash -n "$f"
done
if command -v shellcheck >/dev/null; then
  ok "shellcheck -S error" shellcheck -S error -s bash providers.sh run-*.sh tests/*.sh
fi
for f in agent-settings/hooks/guard.py tests/fake-gh.py contract/*.py bench/*.py; do
  ok "python parses $f" python3 -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" "$f"
done
# The Python stays ruff-clean (ruff.toml): `ruff check --fix . && ruff format .`
# fixes most of what these find. A missing ruff fails, rather than skips,
# so the check can't quietly stop happening.
if command -v ruff >/dev/null; then
  ok "ruff check (lint)" ruff check --quiet .
  ok "ruff format --check" ruff format --check --quiet .
else
  _report 1 "ruff is not on PATH: brew install ruff (or uv tool install ruff)"
fi
ok "classify.jq compiles" jq -f lib/classify.jq tests/fixtures/empty-board.json
# A suite's Fixtures section (`## Fixtures` to the next `## `) holds no `###`
# heading: harness/suite.py's fixtures_section stops at any heading up to
# `###`, so a sub-heading there would silently cut the section short.
for f in regression-suite-*.md; do
  fails "no ### heading in the Fixtures section of $f" \
    awk '/^```/ { fence = !fence } !fence && /^## / { inside = ($0 ~ /^## Fixtures/) ; next } inside && !fence && /^### / { found = 1 } END { exit !found }' "$f"
done
# The dashboard pages' scripts: the regression page rendered against a
# synthetic fleet state (every outcome and lane status). node is optional:
# the harness doesn't need it, so its absence skips rather than fails.
if command -v node >/dev/null; then
  ok "regression page renders" node tests/fixtures/render-regression.js dashboard/regression.html
fi
# Tokens never ride in an argv: env(1) with a *TOKEN= assignment shows the
# value in ps. A bash prefix assignment (TOKEN=x cmd) does not.
fails "no token passed through env(1)" grep -nE '(^|[;&|(] *)env +([A-Za-z_]+=[^ ]* +)*[A-Za-z_]*TOKEN[A-Za-z_]*=' run-*.sh providers.sh scripts/*.sh
# The same over run-loop.sh with its continuation lines joined, so an env(1)
# split across lines (or after then/do) is caught: the token reaches nested
# drivers through the environment, never env's argv
env_token_lines() {
  awk '/\\$/ { sub(/\\$/, ""); printf "%s", $0; next } { print }' run-loop.sh \
    | grep -E '(^|[;&|(]|then|do)[[:space:]]*env [^#]*DW_TOKEN='
}
fails "run-loop.sh: no DW_TOKEN in an env command line" env_token_lines
# Knobs: ${NAME:-...} reads in the drivers and scripts/*.sh, and
# environ.get("NAME"...) reads in lib/, scripts/ and harness/ Python, less
# the few that aren't settings.
internal="SESSION_HEADER TMPDIR PWD"
knobs() {
  grep -ohE '\$\{[A-Z][A-Z0-9_]+:-' run-*.sh providers.sh scripts/*.sh | sed 's/\${//; s/:-//'
  find lib scripts harness -name '*.py' -not -path '*/__pycache__/*' -print0 \
    | xargs -0 grep -ohE "environ\.get\( *[\"'][A-Z][A-Z0-9_]+[\"']" | sed -E "s/.*[\"']([A-Z0-9_]+)[\"']/\1/"
}
for k in $(knobs | sort -u); do
  case " $internal " in *" $k "*) continue ;; esac
  base="${k#CURATE_BUDGET_}"; [ "$base" = "$k" ] || [ "$base" = USD ] || k2="_$base"
  if grep -qw "$k" README.md docs/harness/*.md || { [ -n "${k2:-}" ] && grep -q "\`${k2}\`" README.md docs/harness/*.md; }; then _report 0 "knob $k"; else _report 1 "knob $k is not in README.md or docs/harness/"; fi
  k2=""
done
# R18: the boundary check probes the live setup, so no line of it may act:
# never deploy.sh or testbed.sh, systemctl only to read (status, show), kill
# only as kill -0 (a signal test that sends nothing)
bc=scripts/r18-boundary-check.sh
if [ ! -f "$bc" ]; then
  _report 1 "boundary check: $bc is missing"
else
  bad="$(grep -nE 'deploy\.sh|testbed\.sh' "$bc"; grep -nE '(^|[[:space:];|&(])systemctl' "$bc" | grep -vE 'systemctl( --user)?( -M [^ ]+)? (status|show)'; grep -nE '(^|[[:space:];|&(])kill( |$)' "$bc" | grep -vE 'kill -0 ')"
  if [ -z "$bad" ]; then _report 0 "boundary check runs nothing"; else _report 1 "boundary check line acts, not probes: $bad"; fi
fi

finish
