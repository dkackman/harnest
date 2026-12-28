#!/usr/bin/env bash
# shellcheck disable=SC2034  # MODEL_ENV / MODEL_LABEL / MODEL_CONTEXT_TOKENS / CO_AUTHOR* are read by the sourcing driver
# providers.sh — model/provider resolution and the helpers the drivers
# (run-regression.sh, lib/board.sh and the standalone ones)
# would otherwise duplicate. Sourced, never executed.
#
# Claude Code takes its model from --model, and *where that model lives* from
# ANTHROPIC_BASE_URL. Any endpoint that speaks the Anthropic Messages API
# (/v1/messages) can back a session, so this file is the single place that
# knows what each provider needs in the environment. Adding a provider means
# adding a case here (and in harness/providers.py), not editing each driver.
#
# Functions (contracts in full above each definition):
#
#   is_anthropic_model <model>                  → 0/1
#   resolve_model_env <provider> <model>        sets MODEL_ENV, MODEL_LABEL,
#                                               MODEL_CONTEXT_TOKENS
#   validate_fallback_model <provider> <model>  → 0/1 (stderr on failure)
#   fallback_model_flags <provider> <model>     prints "--fallback-model X"
#   co_author_for <provider> <model>            sets CO_AUTHOR, CO_AUTHOR_EMAIL
#   runtime_note <role> <provider> <model>      prints the "Runtime:" paragraph
#   resolved_model <log-name> <fallback>        the model id the last session
#                                               logged actually ran on
#   refresh_plugin_tree <src> <tree>            detached origin/develop worktree
#   resolve_target                              DW_TARGET → TARGET_SUFFIX, TARGET_HOST/DIR, DW_URL
#   target_health                               "<device> on <host>" from /api/health
#   target_note <server>                        prompt paragraph for a non-lem target
#   deployed_head                               "<branch> @ <sha>" the target runs
#   mcp_config_file <url> <token>               path of a private --mcp-config file
#   release_freeze                              "#<n> <title>" while a release freeze is on
#                                               the consumer roles load dw from
#   acquire_driver_lock <name>                  one lem-touching driver at a time
#   commit_suite_changes <msg> [name] [email] [kind]   commits regression-suite-*.md
#                                               and regression-perf/ (warns if
#                                               the commit removed lines)
#   STREAM_FLAGS                                 array: claude output flags every
#                                               driver passes (stream-json)
#   render_stream <name>                        stdin: claude stream-json →
#                                               $LOGS/<name>.jsonl + readable
#                                               text with per-turn/-session usage
#   CONSUMER_PERMISSION_FLAGS                    array: permission flags for the
#                                               consumer-only roles (tester, regression)
#   RELEASE_PERMISSION_FLAGS                     array: run-release.sh's review and
#                                               notes sessions (read-only, files nothing)
#
# Providers, and why each is more than just a base URL:
#   anthropic  Native Claude Code models, alias or full id. The default. Sets
#              nothing *positive*, but it does scrub ambient routing variables
#              (see the branch) so the label can't lie about where the model
#              was served from.
#   ollama     A model served by Ollama — local, or an Ollama-cloud tag.
#              Ollama serves the Anthropic Messages API at /v1/messages, so
#              nothing needs to sit in front of it. Ollama's own
#              `ollama launch claude` sets a subset of what follows.
#   gateway    Anything else speaking that same API — LiteLLM,
#              claude-code-router, a corporate proxy.
#
# NOTE: these drivers run under the bash 3.2 that macOS ships, so no bash-4
# features, and an empty array must be expanded as ${arr[@]+"${arr[@]}"} or
# `set -u` aborts on it.

KNOWN_PROVIDERS="anthropic ollama gateway"

# The values CO_AUTHOR / CO_AUTHOR_EMAIL had when this file was sourced, i.e.
# what the *user* set. co_author_for consults these, not the live variables,
# so a driver can call it once per role without the first call's derived
# value being mistaken for a user override on the second.
_USER_CO_AUTHOR="${CO_AUTHOR:-}"
_USER_CO_AUTHOR_EMAIL="${CO_AUTHOR_EMAIL:-}"

# is_anthropic_model <model>
# True (0) for anything that names a Claude model: a Claude Code alias
# (opus, sonnet, haiku, fable, default, best, opusplan), an alias with a
# context suffix (opus[1m]), a full id (claude-opus-4-1-20250805), or a
# Bedrock/Vertex id (anthropic.claude-*, us.anthropic.claude-*). Structural on
# purpose — a hand-maintained allowlist went stale the first time a new alias
# or id format appeared.
is_anthropic_model() {
  case "$1" in
    *claude*|opus*|sonnet*|haiku*|fable*|default|best) return 0 ;;
    *) return 1 ;;
  esac
}

# resolve_model_env <provider> <model>
#
# Sets, for the caller:
#   MODEL_ENV    array of words to hand `env` before `claude` — VAR=value
#                assignments and/or `-u VAR` unsets. Consumed as
#                  env ${MODEL_ENV[@]+"${MODEL_ENV[@]}"} claude ...
#   MODEL_LABEL  "<provider>/<model>" — for logs, prompts, commit trailers
#   MODEL_CONTEXT_TOKENS
#                the context window declared to Claude Code for this pair
#                (OLLAMA_CONTEXT_TOKENS / GW_CONTEXT_TOKENS), or empty when
#                the model's native window applies. Drivers use it to decide
#                whether a session's working set needs splitting.
# Returns 1, with a message on stderr naming the knob to fix, when the pair is
# invalid or a provider's required setting is missing. Call it once per role
# at startup so a bad pair fails before the first cycle, not three minutes in.
resolve_model_env() {
  local provider="$1" model="$2"

  MODEL_ENV=()
  MODEL_LABEL="$provider/$model"
  MODEL_CONTEXT_TOKENS=""

  case "$provider" in
    anthropic)
      if ! is_anthropic_model "$model"; then
        echo "run: model '$model' is not an Anthropic model name, but its provider is 'anthropic'." >&2
        echo "     Either set <ROLE>_MODEL to a Claude alias/id, or set PROVIDER" >&2
        echo "     (or <ROLE>_PROVIDER) to ollama|gateway for that model." >&2
        return 1
      fi
      # --model passes straight through and the ambient auth decides the
      # account. But an ANTHROPIC_BASE_URL (or auth token, or per-tier model
      # override) already exported in the shell — say, one left behind by
      # `ollama launch claude` — would silently route every "anthropic/opus"
      # agent somewhere else while the label and the log say Anthropic. So
      # the anthropic branch *unsets* those for the child: the label is then
      # true by construction, and the user's own ANTHROPIC_API_KEY / OAuth
      # login is untouched.
      MODEL_ENV=(
        -u ANTHROPIC_BASE_URL
        -u ANTHROPIC_AUTH_TOKEN
        -u ANTHROPIC_DEFAULT_OPUS_MODEL
        -u ANTHROPIC_DEFAULT_SONNET_MODEL
        -u ANTHROPIC_DEFAULT_HAIKU_MODEL
      )
      ;;

    ollama)
      if is_anthropic_model "$model"; then
        echo "run: model '$model' is an Anthropic model name, which Ollama does not serve." >&2
        echo "     Set <ROLE>_MODEL to the Ollama tag, e.g. gemma4:31b-it-q4_K_M." >&2
        return 1
      fi
      # Ollama has no /v1/messages/count_tokens, and Claude Code otherwise
      # assumes 200k and auto-compacts against a window the model may not
      # have. There is no sane default: too small and the tester's working
      # set doesn't fit, too large and it silently overruns the server-side
      # num_ctx. So the window is declared explicitly, and the Ollama server
      # (OLLAMA_CONTEXT_LENGTH / num_ctx) must be at least this large.
      if [ -z "${OLLAMA_CONTEXT_TOKENS:-}" ]; then
        echo "run: provider 'ollama' needs OLLAMA_CONTEXT_TOKENS — the model's context window in tokens." >&2
        echo "     It must not exceed the Ollama server's own window (OLLAMA_CONTEXT_LENGTH / num_ctx);" >&2
        echo "     Ollama's Claude Code guidance uses 64k, e.g. OLLAMA_CONTEXT_TOKENS=65536." >&2
        return 1
      fi
      case "$OLLAMA_CONTEXT_TOKENS" in
        ''|*[!0-9]*)
          echo "run: OLLAMA_CONTEXT_TOKENS must be a whole number of tokens, got '$OLLAMA_CONTEXT_TOKENS'." >&2
          return 1 ;;
      esac
      MODEL_CONTEXT_TOKENS="$OLLAMA_CONTEXT_TOKENS"
      MODEL_ENV=(
        "ANTHROPIC_BASE_URL=${OLLAMA_BASE_URL:-http://127.0.0.1:11434}"
        # Both, and deliberately overriding rather than inheriting: a real
        # ANTHROPIC_API_KEY exported in the shell would otherwise ride along to
        # Ollama, and in -p mode a present key is always used.
        "ANTHROPIC_AUTH_TOKEN=${OLLAMA_TOKEN:-ollama}"
        "ANTHROPIC_API_KEY=${OLLAMA_TOKEN:-ollama}"
        # Every tier of the model picker points at the same tag, so
        # background/haiku-class calls don't head for api.anthropic.com with a
        # model Ollama has never heard of. Same as `ollama launch claude`.
        "ANTHROPIC_DEFAULT_OPUS_MODEL=$model"
        "ANTHROPIC_DEFAULT_SONNET_MODEL=$model"
        "ANTHROPIC_DEFAULT_HAIKU_MODEL=$model"
        "CLAUDE_CODE_SUBAGENT_MODEL=$model"
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS=$OLLAMA_CONTEXT_TOKENS"
        # No billing to report, no survey worth answering, and the attribution
        # block only misleads a model that didn't write the request.
        "CLAUDE_CODE_ATTRIBUTION_HEADER=0"
        "CLAUDE_CODE_TOTAL_TOKENS_REMINDER=off"
        "CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY=1"
        # A non-first-party base URL turns MCP tool search off by default.
        # This harness is almost entirely MCP calls, so turn it back on.
        "ENABLE_TOOL_SEARCH=true"
      )
      # Off by default: Claude Code already retries without thinking /
      # cache_control when an upstream rejects them, and a reasoning-capable
      # Ollama model should keep its thinking. Set this for a model that errors
      # on those fields rather than ignoring them.
      if [ -n "${OLLAMA_STRICT_SUPPRESS:-}" ]; then
        MODEL_ENV+=(
          "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1"
          "MAX_THINKING_TOKENS=0"
          "DISABLE_PROMPT_CACHING=1"
        )
      fi
      ;;

    gateway)
      # GW_BASE_URL only — deliberately not falling back to an ambient
      # ANTHROPIC_BASE_URL, which would make this error unreachable and the
      # gateway's identity an accident of the launching shell.
      if [ -z "${GW_BASE_URL:-}" ]; then
        echo "run: provider 'gateway' needs GW_BASE_URL — the endpoint that speaks /v1/messages." >&2
        return 1
      fi
      MODEL_ENV=("ANTHROPIC_BASE_URL=$GW_BASE_URL")
      # Without GW_TOKEN the ambient ANTHROPIC_API_KEY is what the gateway
      # receives — set it if that key belongs to Anthropic and not to the
      # gateway.
      if [ -n "${GW_TOKEN:-}" ]; then
        MODEL_ENV+=("ANTHROPIC_AUTH_TOKEN=$GW_TOKEN" "ANTHROPIC_API_KEY=$GW_TOKEN")
      fi
      MODEL_ENV+=("ENABLE_TOOL_SEARCH=true")
      if [ -n "${GW_CONTEXT_TOKENS:-}" ]; then
        MODEL_CONTEXT_TOKENS="$GW_CONTEXT_TOKENS"
        MODEL_ENV+=("CLAUDE_CODE_MAX_CONTEXT_TOKENS=$GW_CONTEXT_TOKENS")
      fi
      ;;

    *)
      echo "run: unknown provider '$provider' (known: $KNOWN_PROVIDERS)" >&2
      return 1
      ;;
  esac

  return 0
}

# validate_fallback_model <provider> <fallback_model>
# Returns 0 when <fallback_model> is empty (no fallback) or is a model the
# provider could actually serve: for anthropic it must satisfy
# is_anthropic_model; for ollama it must NOT (Ollama can't serve "opus");
# gateway accepts anything. Returns 1 with a stderr message otherwise. Call
# it at startup, once per role, next to resolve_model_env.
validate_fallback_model() {
  local provider="$1" fallback="$2"
  [ -n "$fallback" ] || return 0
  case "$provider" in
    anthropic)
      if ! is_anthropic_model "$fallback"; then
        echo "run: FALLBACK_MODEL '$fallback' is not an Anthropic model name, but the provider is 'anthropic'." >&2
        return 1
      fi ;;
    ollama)
      if is_anthropic_model "$fallback"; then
        echo "run: FALLBACK_MODEL '$fallback' is an Anthropic model name, which Ollama does not serve." >&2
        return 1
      fi ;;
    gateway) ;;
    *)
      echo "run: unknown provider '$provider' (known: $KNOWN_PROVIDERS)" >&2
      return 1 ;;
  esac
  return 0
}

# fallback_model_flags <provider> <fallback_model>
# Prints the words to splice into the claude command line — "--fallback-model
# <fallback_model>" — or nothing when <fallback_model> is empty. Validates via
# validate_fallback_model first and returns 1 (printing nothing) on failure.
# Typical use (an array, so a name like opus[1m] is never glob-expanded):
#   fb_words="$(fallback_model_flags "$P" "$FALLBACK_MODEL")" || exit 1
#   fb=(); [ -z "$fb_words" ] || read -r -a fb <<<"$fb_words"
#   claude ... ${fb[@]+"${fb[@]}"} ...
fallback_model_flags() {
  local provider="$1" fallback="$2"
  validate_fallback_model "$provider" "$fallback" || return 1
  [ -n "$fallback" ] || return 0
  printf -- '--fallback-model %s\n' "$fallback"
}

# co_author_for <provider> <model>
# Sets CO_AUTHOR and CO_AUTHOR_EMAIL — the Co-Authored-By trailer used by
# commit_suite_changes. That trailer is the one durable record of which model
# edited the suite, so it has to be honest: a non-Anthropic model is never
# attributed to Anthropic, and no address claims a domain it has nothing to
# do with. Whether the model is Claude is decided by is_anthropic_model, not
# by the provider string alone (a gateway can front a Claude id).
#   Claude model:         CO_AUTHOR="Claude (<model>)"            noreply@anthropic.com
#                         (plus " (via <provider>)" when provider != anthropic)
#   anything else:        CO_AUTHOR="<model> (via <provider>)"    noreply@localhost
# A CO_AUTHOR the user exported before sourcing overrides only the name; a
# user-exported CO_AUTHOR_EMAIL overrides only the email. Neither is inferred
# from the other. No alias→version table: the alias is the honest label, and
# a table is wrong the day the alias moves.
# Permission flags for the roles that talk to the MCP server *only* as a
# protocol consumer (tester, regression). Their legitimate surface is small
# and known, so it is enumerated: dw over MCP (ToolSearch loads the deferred
# schemas), the dw skills, the ticket CLI, file tools for the suite files and
# qa-bible, and a couple of read-only shell helpers the prompts mention. Under
# --permission-mode dontAsk anything outside the list is denied outright — a
# headless session never prompts — so this is the fence that makes the
# consumer-only isolation enforced rather than honor-system: no ssh, no curl,
# no python, no git writes (the drivers commit suite edits themselves).
# Write and Edit are path-scoped to what a consumer writes (below). Read is
# not, so a read of the source checkout by absolute path is still on the
# honor system; the role prompts cover that.
# The implementer needs open-ended shell (git, gh, ssh lem, pytest, uv, ...)
# and gets --permission-mode auto (harness/passes/flags.py) instead.
#
# gh is `gh issue` only. `Bash(gh *)` let a consumer read the whole source
# tree (`gh api repos/.../contents`, `gh search code`, `gh repo clone`) and
# delete things (`gh api -X DELETE` - the researcher did, on a comment); every
# logged consumer call was `gh issue ...`. The two dw tools denied outright
# act on the whole server and no suite case or task needs them; the other
# destructive ones (delete_workspace, clear_memory, download_model) are
# exercised by suite cases, so they stay on the prompts' honor system.
#
# guard_settings consumer adds the R3 guard hook (agent-settings/hooks/
# guard.py): closing as completed or adding status:verified is refused in a
# session that has made no mcp__dw__ call, and an owner:* label can only be
# swapped, never stacked. The hook finds the script via HARNEST_HOOKS.
HARNEST_HOOKS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/agent-settings/hooks"
export HARNEST_HOOKS
# The harness checkout, for agents whose cwd is elsewhere (the implementer
# works in SOURCE_DIR) to reach scripts/file-advisory.sh
HARNEST_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export HARNEST_ROOT

# guard_settings <role>
# The --settings JSON that installs the R3 guard hook for <role>
# (consumer, lead, curator). One generator instead of a settings file per
# role that differed only in the role word. The implementer's settings stay
# a file (agent-settings/implementer.json): they also carry its auto-mode
# environment and a longer timeout for the hand-off gate's test run.
# `$HARNEST_HOOKS` stays literal: the hook's shell expands it.
guard_settings() {
  # A consumer's Edit and Write go through the guard too: on a server other
  # than lem (HARNEST_TARGET) it keeps them off lem's suite and perf files,
  # and it holds contract/cases add-only. The lead's design sessions may
  # Write anywhere: the guard keeps them out of contract/ (R6).
  # A consumer's run_workflow, rerun_job and save_workflow go through it too: a tester bench
  # replay (HARNEST_BENCH_DENY) cannot start what its server cannot hold.
  # A consumer also gets reply_size.py after every MCP call: the size of the
  # reply as delivered, which its shell has no way to measure (harnest#422).
  jq -nc --arg role "$1" '{hooks: ({PreToolUse: [{matcher: (if $role == "consumer" then "Bash|Edit|Write|mcp__.*__(run_workflow|rerun_job|save_workflow)" elif $role == "lead" then "Bash|Edit|Write" else "Bash" end), hooks: [
    {type: "command", command: ("python3 \"$HARNEST_HOOKS/guard.py\" " + $role), timeout: 30}]}]}
    + (if $role == "consumer" then {PostToolUse: [{matcher: "mcp__.*", hooks: [
    {type: "command", command: "python3 \"$HARNEST_HOOKS/reply_size.py\"", timeout: 10}]}]} else {} end))}'
}

# No agent reads or replaces the release marker key or its ledger
# (lib/release_mac.py, harnest#140). A Read rule covers Grep and Glob too;
# guard.py refuses a shell command naming the directory or the script, and
# the implementer's own settings deny the same paths.
RELEASE_KEY_RULES=("Read(~/.config/harnest/**)" "Write(~/.config/harnest/**)" "Edit(~/.config/harnest/**)")
RELEASE_KEY_DENY=(--disallowedTools "${RELEASE_KEY_RULES[@]}")

# The dw plugin a consumer loads comes from --plugin-dir (the plugin tree at
# origin/develop). ~/.claude/plugins holds Don's own installed copies, older
# releases a consumer took for the plugin under test: a verify of #1889 read
# 0.24.0-alpha.1 there while alpha.2 was loaded, and parked (harnest#416).
# A Read rule covers Grep and Glob too.
CONSUMER_PLUGIN_CACHE_RULES=("Read(~/.claude/plugins/**)")

CONSUMER_PERMISSION_FLAGS=(
  --settings "$(guard_settings consumer)"
  --permission-mode dontAsk
  --allowedTools
    "mcp__dw__*" "ToolSearch" "Skill" "TodoWrite"
    "Read" "Glob" "Grep"
    # Write and Edit only where a consumer writes: anything else (a script on
    # the allowlist, the guard hook, the drivers) is denied by dontAsk.
    # /tmp is spelled both ways: `//tmp` is an absolute path in Claude Code's
    # rule syntax, `/tmp` is the form the role prompts use; macOS resolves it
    # under /private/tmp.
    "Write(regression-suite-*.md)" "Edit(regression-suite-*.md)"
    # the tester's script cases (R6); guard.py keeps them the tester's, and
    # a committed one unchanged
    "Write(contract/cases/*.json)" "Edit(contract/cases/*.json)"
    "Write(regression-perf/**)" "Edit(regression-perf/**)"
    "Write(qa-bible.md)" "Edit(qa-bible.md)"
    # the bible is git-ignored and lives only in the harness checkout: a
    # tester whose cwd is a suite tree (the loop's) writes it
    # there, by its absolute path (`//` + the path)
    "Write(/$HARNEST_ROOT/qa-bible.md)" "Edit(/$HARNEST_ROOT/qa-bible.md)"
    "Write(/tmp/**)" "Edit(/tmp/**)"
    "Write(//tmp/**)" "Edit(//tmp/**)"
    "Write(/private/tmp/**)" "Edit(/private/tmp/**)"
    "Write(//private/tmp/**)" "Edit(//private/tmp/**)"
    # the UI runner's spec (Task 8b): covered by //tmp/** today, named so the
    # runner's one input stays writable if /tmp is ever narrowed
    "Write(//tmp/dw-ui-*.json)"
    # wc: a case that checks a byte cap (a skill's SKILL.md under 12 KiB) has
    # no other way to measure it - Read, Grep and Glob report no sizes (#182)
    "Bash(gh issue *)" "Bash(date *)" "Bash(file *)" "Bash(wc *)"
    "Bash(git log *)" "Bash(git status*)" "Bash(git diff *)" "Bash(git show *)"
    # by full path: a session cwd may be a worktree whose copy it can write (guard.py refuses ./scripts/)
    "Bash($HARNEST_ROOT/scripts/file-advisory.sh *)"
    "Bash($HARNEST_ROOT/scripts/perf-check.sh *)"
    # dw's web UI, black-box (Task 8b): the fixed, origin-locked Playwright
    # runner, on a JSON spec of steps the tester writes. No other node, npx or
    # npm; guard.py holds the line to exactly this form and the spec to a
    # regular file in /tmp
    "Bash(node $HARNEST_ROOT/tools/ui-check/ui-check.mjs /tmp/dw-ui-*.json)"
    # the contract runner (R6), on the tester's draft cases: a pure MCP
    # client over the session's own token, read from its MCP config file.
    # guard.py holds the line to exactly this form, by the tester only
    "Bash(python3 $HARNEST_ROOT/contract/run.py --cases-dir /tmp/dw-contract *)"
    # the dw setup runner (harnest#458): a case spec of seed files and dw
    # setup flags, sent over the tester's one ssh key to the host, whose
    # forced command runs it under a throwaway HOME. guard.py holds the line
    # to exactly this form, by the tester only
    "Bash(python3 $HARNEST_ROOT/tools/dw-setup/dw-setup.py /tmp/dw-setup-*.json)"
  --disallowedTools
    "mcp__dw__delete_model" "mcp__dw__update_diffusers" "${RELEASE_KEY_RULES[@]}"
    "${CONSUMER_PLUGIN_CACHE_RULES[@]}"
)

# Permission flags for run-release.sh's review and notes sessions (R14
# item 2). Read-only against the release candidate (its cwd, a detached
# worktree), read-only git, `gh issue view`/`list` only - it files nothing:
# it writes findings or notes to the one file its prompt names, and the
# driver, which Don runs, files and labels (the guard refuses
# `release-blocker` from every agent). Write is unscoped by path, as it is
# for the lead; the prompt names the file. Agent is for the per-area sweep
# subagents, which inherit this allowlist. No dw MCP: a review reads code.
# Setting sources are local only, for the reason reviewer() in
# harness/passes/flags.py gives: the dw repo's checked-in project settings would widen this.
RELEASE_PERMISSION_FLAGS=(
  --settings "$(guard_settings lead)"
  --permission-mode dontAsk
  --strict-mcp-config --mcp-config '{"mcpServers":{}}'
  --allowedTools
    "Read" "Glob" "Grep" "Write" "Agent" "ToolSearch" "TodoWrite"
    "Bash(gh issue view *)" "Bash(gh issue list *)" "Bash(date *)" "Bash(wc *)"
    "Bash(git log *)" "Bash(git status*)" "Bash(git diff *)" "Bash(git show *)" "Bash(git blame *)"
  "${RELEASE_KEY_DENY[@]}"
)
RELEASE_TOOLS="Bash,Read,Write,Glob,Grep,ToolSearch,Agent,TodoWrite"
ISOLATION_FLAGS_RELEASE=(--setting-sources local)

# The curator's audit sessions (run-curate.sh): read-only on this repo (no
# Edit/Write: a suite changes only through a review session), gh issue for
# searching history and filing the one proposal, no MCP.
CURATOR_AUDIT_TOOLS="Bash,Read,Glob,Grep,ToolSearch,TodoWrite"
CURATOR_AUDIT_PERMISSION_FLAGS=(
  --permission-mode dontAsk
  --allowedTools "Read" "Glob" "Grep" "ToolSearch" "TodoWrite" "Bash(gh issue *)" "Bash(date *)" "Bash(wc *)"
  "${RELEASE_KEY_DENY[@]}"
)

# The retro session (run-retro.sh): read-only on this repo and its history,
# gh issue for filing up to three proposals, no MCP.
RETRO_TOOLS="Bash,Read,Glob,Grep,ToolSearch,TodoWrite"
RETRO_PERMISSION_FLAGS=(
  --permission-mode dontAsk
  --allowedTools "Read" "Glob" "Grep" "ToolSearch" "TodoWrite"
    "Bash(gh issue *)" "Bash(date *)" "Bash(wc *)" "Bash(git log *)" "Bash(git show *)" "Bash(git diff *)"
  "${RELEASE_KEY_DENY[@]}"
)

# Context every session carries on every turn, and doesn't need. Measured
# 2026-09-19 (measure-base-ctx.sh): a session started with ~42k tokens
# before its first tool call, ~20k of it built-in tool schemas the role is
# denied anyway (Artifact, Workflow, Agent, Monitor, ...), plus ~12 KB from
# user-level SessionStart hooks - the superpowers preamble and the remember
# plugin's dump of Don's own session memory, which was also *capturing* the
# agents' sessions back into .remember/ and re-injecting them everywhere.
# Cost here is cache_read = context x turns, so this is ~25k tokens off
# every turn of a 30-100 turn session.
#
# --setting-sources project,local: no user-level settings, so no user
# plugins, hooks, memory or MCP servers reach an unattended agent. The dw
# plugin still arrives via --plugin-dir; project settings (the source
# checkout's .claude/) still apply to the implementer. Two things the user
# level used to supply are now passed explicitly: effort (effort_flags) and
# the implementer's auto-mode environment (--settings).
ISOLATION_FLAGS=(--setting-sources project,local)

# Auto-memory is not a settings source, so --setting-sources doesn't touch
# it: a sonnet/opus session in the source checkout still loaded
# ~/.claude/projects/<checkout>/memory/MEMORY.md (9.7 KB, ~8k tokens with
# the memory instructions), and the implementer had been *writing* there
# too (implementer-cycle-*.md files in Don's project memory). Every
# driver inherits this from sourcing providers.sh.
export CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
# dw's wait_for_job blocks up to DW_MCP_MAX_WAIT_SECONDS (1800 on lem and
# mini-ai, #546). Claude Code's own limits must outlast it, or the client cuts
# the call off first: MCP_TOOL_TIMEOUT (ms, wall clock; ~28 h unset) and,
# the one that bites, CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT (ms with no progress;
# 5 min unset for an HTTP server such as dw). A little over 1800 s, so dw's
# clamp always answers first.
export MCP_TOOL_TIMEOUT="${MCP_TOOL_TIMEOUT:-1900000}"
export CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT="${CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT:-1900000}"

# A headless session whose turn ends while a background subagent is still
# running waits this long for it, then kills the session. The default is
# 600 s, which cut off stage A's first build (dw#385) mid-integration. The
# prompts say to run subagents in the foreground; this is the backstop.
export CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS="${CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS:-1800000}"

# --tools: the built-in tools a role gets *schemas* for. Everything a role
# actually used across every logged session, and nothing else. MCP tools
# are unaffected (they come from --mcp-config as deferred names).
CONSUMER_TOOLS="Bash,Read,Edit,Write,Glob,Grep,ToolSearch,Skill,TodoWrite"
IMPLEMENTER_TOOLS="Bash,Read,Edit,Write,Glob,Grep,ToolSearch,Skill,Agent,WebFetch,WebSearch,TodoWrite"

# Effort was inherited from ~/.claude/settings.json (effortLevel: medium)
# until ISOLATION_FLAGS cut that off; `medium` is therefore the default that
# preserves what every logged session ran at. One knob per role in the
# drivers (IMPLEMENTER_EFFORT etc.), all defaulting to this.
EFFORT="${EFFORT:-medium}"

# effort_flags <provider> <effort>
# The --effort words for a session, or nothing: the flag is an Anthropic
# request parameter and a non-anthropic provider gets nothing it can't take.
effort_flags() {
  local provider="$1" effort="$2"
  case "$effort" in
    low|medium|high|xhigh|max) ;;
    *) echo "run: effort must be one of low|medium|high|xhigh|max, got '$effort'" >&2; return 1 ;;
  esac
  [ "$provider" = anthropic ] && printf -- '--effort %s' "$effort"
  return 0
}

co_author_for() {
  local provider="$1" model="$2" name email
  if is_anthropic_model "$model"; then
    name="Claude ($model)"
    [ "$provider" = anthropic ] || name="$name (via $provider)"
    email="noreply@anthropic.com"
  else
    name="$model (via $provider)"
    email="noreply@localhost"
  fi
  CO_AUTHOR="${_USER_CO_AUTHOR:-$name}"
  CO_AUTHOR_EMAIL="${_USER_CO_AUTHOR_EMAIL:-$email}"
}

# runtime_note <role> <provider> <model>
# Prints the "Runtime:" paragraph a driver appends to an agent's prompt. Each
# agent is a fresh session, so its model is otherwise unrecorded — a later
# reader can't tell an Opus verification from a 31B one. The list of durable
# things is per role, and matches what each role prompt actually permits: the
# implementer only *proposes* regression cases in a hand-off comment (it has
# no checkout of this repo), so it is not told it edits the suite.
# Roles: implementer, tester, regression, lead, curator, retro. Returns 1 on any other role.
runtime_note() {
  local role="$1" provider="$2" model="$3" examples
  case "$role" in
    implementer) examples="a ticket hand-off comment, a wontfix or needs-info reason, a regression case you propose in a hand-off" ;;
    tester)      examples="a verification comment, a bounce, a new issue, a regression-suite edit" ;;
    regression)  examples="an issue body, a comment on an existing issue"
                 # a run on another server may not edit a suite (target.md)
                 [ -n "$TARGET_SUFFIX" ] || examples="$examples, a suite-file edit" ;;
    lead)        examples="a feature plan and its verdict, an idea's disposition, a stage issue, a hand-off comment, a re-plan" ;;
    curator)     examples="a curation proposal, a ruling on a suite request, an escalation to Don" ;;
    reviewer)    examples="a docs review verdict, a bounce" ;;
    release)     examples="a release review finding, a release-notes draft" ;;
    retro)       examples="a harness proposal and its evidence" ;;
    *) echo "run: runtime_note: unknown role '$role' (implementer|tester|regression|lead|curator|reviewer|release|retro)" >&2; return 1 ;;
  esac
  # An alias (`opus`) moves when a new model ships, so a comment that says
  # "opus" can't later be told apart from the next Opus. Claude Code's own
  # system prompt states the exact model id; the note points the agent at
  # it. A non-Claude model name is already exact.
  local id_hint=""
  is_anthropic_model "$model" \
    && id_hint=" Use the exact model id your system prompt states (e.g. claude-opus-5), not the alias."
  printf '%s\n' \
    "Runtime: you are the $role agent, running as model '$model' via the '$provider'" \
    "provider. Whenever you record something durable that rests on your own" \
    "judgment — $examples —" \
    "name that model and provider in it, so a later reader can tell which model" \
    "produced it.$id_hint"
  # the two roles allowed the web UI runner get its one allowed command line verbatim
  case "$role" in
    tester|regression) printf '%s\n' \
      "The web UI runner (\"Web UI cases\" in your role prompt) is, exactly:" \
      "node $HARNEST_ROOT/tools/ui-check/ui-check.mjs /tmp/dw-ui-<case>.json" \
      "The harness scripts your role prompt names are, exactly:" \
      "$HARNEST_ROOT/scripts/file-advisory.sh --summary ... --description-file ... --severity ..." \
      "$HARNEST_ROOT/scripts/perf-check.sh <case> <metric> <condition> <value>" ;;
  esac
  # and the tester the contract runner's, for its draft script cases (R6)
  [ "$role" != tester ] || printf '%s\n' \
    "The contract runner (\"Script cases\" in your role prompt) is, exactly:" \
    "python3 $HARNEST_ROOT/contract/run.py --cases-dir /tmp/dw-contract <ID>"
  # and its dw setup runner, for cases run from a shell on the host (harnest#458)
  [ "$role" != tester ] || printf '%s\n' \
    "The dw setup runner (\"dw setup cases\" in your role prompt) is, exactly:" \
    "python3 $HARNEST_ROOT/tools/dw-setup/dw-setup.py /tmp/dw-setup-<case>.json"
}

# resolved_model <log-name> <fallback>
# The model id the most recent session logged to $LOGS/<log-name>.jsonl
# actually ran on (its init event), or <fallback> when there is none - so a
# commit trailer says claude-opus-5 rather than the alias that was asked for.
resolved_model() {
  local id
  id="$(grep '"subtype":"init"' "$LOGS/$1.jsonl" 2>/dev/null | tail -n 1 | jq -r '.model // empty' 2>/dev/null || true)"
  printf '%s\n' "${id:-$2}"
}

# DW_TARGET
# Which dw server a driver talks to (harnest#15). Every target is a box the
# driver reaches over ssh and updates with dw's own scripts/deploy.sh, the way
# lem always was; target_row is the one table of them. `lem` (the default) is
# the CUDA box; `mini-ai` the MPS test bed. run-release.sh runs on lem only.
DW_TARGET="${DW_TARGET:-lem}"
TARGET_SUFFIX=""   # set by resolve_target; lem's names until then
TARGET_HOST=""     # resolve_target: the ssh host, which /api/health must name
TARGET_DIR=""      # resolve_target: the dw checkout on that host
TARGET_HOME=""     # resolve_target: Don's home there, what ~ in TARGET_DIR means (R18)
TARGET_HEALTH=""  # target_preflight sets it: "<device> on <host>"
SUITE_EDITS=0     # 1 in the loop: its tester may add cases
LOOP_LOG="$LOGS/loop.log"   # resolve_target sets the target's own; every driver sets LOGS first

# target_row <target>: "<ssh host> <checkout on it> <backend> <Don's home there>", or 1 for an
# unknown target. The checkout is ~-relative, for the remote shell.
# classify.jq's serves() reads only "lem is the CUDA box, every other
# target is a Mac", so a new target here needs no change there unless it
# breaks that.
# shellcheck disable=SC2088  # the ~ is for the remote shell
target_row() {
  case "$1" in
    lem)     echo "lem ~/diffusers-workflow cuda /home/don" ;;
    mini-ai) echo "mini-ai ~/diffusers-workflow mps /Users/don" ;;
    *) return 1 ;;
  esac
}
TARGETS="lem mini-ai"   # what target_row knows, for messages

# resolve_target
# Validates DW_TARGET and sets:
#   TARGET_SUFFIX  "" for lem, so every name a running loop already holds
#                  is unchanged; ".<target>" otherwise. It is appended to
#                  the driver lock and to per-session state under $LOGS, so
#                  two targets' runs share neither.
#   TARGET_HOST / TARGET_DIR  the target's ssh host and dw checkout
#   DW_URL         the target's endpoint, unless the caller set one
# Returns 1 (stderr) on an unknown target, or a DW_URL naming another host
# (one left over from a lem run would send this target's run at lem, under
# this target's lock, while lem's loop deploys to it).
resolve_target() {
  local row
  row="$(target_row "$DW_TARGET")" \
    || { echo "DW_TARGET must be one of: $TARGETS (got '$DW_TARGET')" >&2; return 1; }
  read -r TARGET_HOST TARGET_DIR _ TARGET_HOME <<<"$row"
  if [ "$DW_TARGET" = lem ]; then TARGET_SUFFIX=""; else TARGET_SUFFIX=".$DW_TARGET"; fi
  LOOP_LOG="$LOGS/loop$TARGET_SUFFIX.log"
  DW_URL="${DW_URL:-http://$TARGET_HOST:8765/mcp}"
  [ "$DW_TARGET" = lem ] || [ "$(short_host "$(url_host "$DW_URL")")" = "$(short_host "$TARGET_HOST")" ] \
    || { echo "DW_TARGET=$DW_TARGET needs a DW_URL on $TARGET_HOST, got $DW_URL (unset DW_URL for the default)" >&2; return 1; }
}

# token_var / resolve_token
# The dw server's Bearer token comes from the environment only, never from
# the repo, and each server has its own: DW_TOKEN_<TARGET> (DW_TOKEN_LEM,
# DW_TOKEN_MINI_AI: the target name upper-cased, "-" as "_"; the Python
# drivers read the same name from each server's token_env in
# targets/dw/profile.toml). DW_TOKEN is the fallback, which is also how a
# driver hands the token it resolved to a child. resolve_token sets DW_TOKEN to the one that applies, and
# returns 1 (stderr) when neither is set: a driver refuses to start rather
# than send a guessed token.
token_var() { printf 'DW_TOKEN_%s\n' "$(printf '%s' "${DW_TARGET:-lem}" | tr 'a-z-' 'A-Z_')"; }

# load_env_file
# The secrets file: HARNEST_ENV_FILE, default .env at the harness root
# (gitignored; .env.example is the template). Read as data, never sourced:
# `KEY=value` lines, an optional `export `, blank lines and `#` comments,
# one pair of matching quotes around a value stripped, no inline comments.
# Only DW_TOKEN and DW_TOKEN_* are taken from it; any other key is ignored
# with a warning, so the file stays secrets only. A variable already set in
# the environment wins, so `DW_TOKEN_LEM=x ./run-regression.sh` still overrides
# it. harness/profile.py's load_env_file reads it the same way.
load_env_file() {
  local f="${HARNEST_ENV_FILE:-$HARNEST_ROOT/.env}" line key val
  [ -f "$f" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"
    case "$line" in ''|'#'*) continue ;; esac
    line="${line#export }"
    case "$line" in *=*) ;; *) continue ;; esac
    key="${line%%=*}"; key="${key%"${key##*[![:space:]]}"}"
    val="${line#*=}"; val="${val#"${val%%[![:space:]]*}"}"; val="${val%"${val##*[![:space:]]}"}"
    case "$key" in
      DW_TOKEN|DW_TOKEN_*) case "$key" in *[!A-Z0-9_]*) echo "$f: '$key' ignored: not a variable name" >&2; continue ;; esac ;;
      *) echo "$f: '$key' ignored: only DW_TOKEN and DW_TOKEN_* are read from it" >&2; continue ;;
    esac
    case "$val" in \"*\") val="${val#\"}"; val="${val%\"}" ;; \'*\') val="${val#\'}"; val="${val%\'}" ;; esac
    [ -n "${!key:-}" ] || export "$key=$val"
  done < "$f"
}

resolve_token() {
  local var; var="$(token_var)"
  load_env_file
  DW_TOKEN="${!var:-${DW_TOKEN:-}}"
  [ -n "$DW_TOKEN" ] && return 0
  echo "no MCP token for DW_TARGET=${DW_TARGET:-lem}: set $var (or DW_TOKEN) in the environment; no token is kept in the repo" >&2
  return 1
}

# url_host <url> / short_host <name>
# The host part of a URL ([::1] unbracketed), and a hostname lowercased and
# cut at its first dot: /api/health says "Mac-mini.lan", hostname(1) may
# say "Mac-mini" or "mac-mini.local".
url_host() {
  local h="${1#*://}"
  h="${h%%/*}"
  case "$h" in
    \[*) h="${h#[}"; h="${h%%]*}" ;;
    *) h="${h%%:*}" ;;
  esac
  printf '%s\n' "$h"
}
short_host() {
  local h="${1%%.*}"
  printf '%s\n' "$h" | tr '[:upper:]' '[:lower:]'
}

# target_health
# One GET of the target's /api/health (DW_URL without its /mcp path).
# Prints "<device> on <hostname>" (e.g. "mps on Mac-mini.lan"), or returns 1
# when nothing answers - the fail-fast a local server needs, since it is
# started by hand and is often simply not running.
target_health() {
  local base="${DW_URL%/}" h
  base="${base%/mcp}"
  # The token goes in on stdin (-H @-; printf is a builtin): never in an
  # argument list ps can show (harnest#440).
  h="$(printf 'Authorization: Bearer %s\n' "${DW_TOKEN:-}" | curl -s -m 5 -H @- "$base/api/health" 2>/dev/null)" || return 1
  jq -er 'select(.status == "ok") | "\(.device) on \(.hostname)"' <<<"$h" 2>/dev/null
}

# target_preflight
# For a target other than lem: sets TARGET_HEALTH ("<device> on <host>")
# and returns 0 only when a server answers at DW_URL and the host it names
# is the target's. A tunnel or a stale DW_URL that reaches some other box
# would otherwise run every level there under this target's lock.
# Prints why on stderr and returns 1 otherwise.
target_preflight() {
  TARGET_HEALTH="$(target_health)" \
    || { echo "no dw server answering at $DW_URL (DW_TARGET=$DW_TARGET): scripts/testbed.sh $DW_TARGET start" >&2; return 1; }
  local host="${TARGET_HEALTH##* on }"
  [ "$(short_host "$host")" = "$(short_host "$TARGET_HOST")" ] \
    || { echo "the server at $DW_URL is $host, not $TARGET_HOST: DW_TARGET=$DW_TARGET runs only against that host" >&2; return 1; }
}

# deployed_head
# What the target is running: for run-regression.sh, the
# commit each level ran against, which a result is only worth knowing
# alongside (the 0.4.0 gates ran four levels across three deploys, and which
# commit each had to be pieced together afterwards). "unknown" on any
# failure. It is the target's checkout, which is what the server runs
# because only deploy.sh moves it.
deployed_head() {
  [ -n "$TARGET_HOST" ] || resolve_target >/dev/null 2>&1 || { echo unknown; return 0; }
  ssh -o ConnectTimeout=8 -o BatchMode=yes "$TARGET_HOST" \
    "cd $TARGET_DIR && echo \"\$(git branch --show-current) @ \$(git rev-parse --short HEAD)\"" 2>/dev/null \
  || echo unknown
}

# target_note <role> <server>
# The rules a <role> session on a server other than lem follows, from
# agents/<role>/target.md with {{TARGET}}, {{SERVER}}, {{URL}}, {{DEPLOY}},
# {{HOST}}, {{SERVER_DIR}} (by absolute path: an agent user's ~ on the host
# is its own) and {{SERVER_HOME}} filled in; prints nothing for lem. <server> is
# TARGET_HEALTH. Each file says why its rules exist; guard.py enforces the
# ones a mistake could not be taken back from.
target_note() {
  [ "${DW_TARGET:-lem}" = lem ] && return 0
  local f="$HARNEST_ROOT/agents/$1/target.md"
  [ -f "$f" ] || { echo "target_note: $f is missing" >&2; return 1; }
  local sdir="$TARGET_DIR"
  [ -z "$TARGET_HOME" ] || sdir="${TARGET_DIR/#\~/$TARGET_HOME}"
  sed -e "s|{{TARGET}}|$DW_TARGET|g" -e "s|{{SERVER}}|$2|g" -e "s|{{URL}}|$DW_URL|g" \
      -e "s|{{DEPLOY}}|$(deploy_cmd)|g" -e "s|{{HOST}}|$TARGET_HOST|g" -e "s|{{SERVER_DIR}}|$sdir|g" -e "s|{{SERVER_HOME}}|$TARGET_HOME|g" "$f"
}

# deploy_cmd / deploy_target
# How a target gets develop: dw's own scripts/deploy.sh in the target's
# checkout, over ssh (fetch, fast-forward, reinstall if pyproject moved,
# wait for a running job, restart, poll health). deploy_cmd is the line
# prompts and the log show (no "|" in it: target_note seds it in);
# deploy_target runs it, logs its last lines, and returns its status.
deploy_cmd() {
  [ -n "$TARGET_HOST" ] || resolve_target >/dev/null 2>&1 || return 1
  echo "ssh -o ConnectTimeout=8 -o BatchMode=yes $TARGET_HOST '$TARGET_DIR/scripts/deploy.sh develop'"
}
deploy_target() {
  local rc
  bash -c "$(deploy_cmd)" > "$LOGS/.deploy$TARGET_SUFFIX.out" 2>&1 && rc=0 || rc=$?
  tail -n 3 "$LOGS/.deploy$TARGET_SUFFIX.out" | sed 's/^/[loop:deploy] /' | tee -a "$LOOP_LOG"
  return "$rc"
}

# lem_loop_running: lem's loop holds its lock now (not a regression run,
# which takes the same lock). Another loop leaves the server-free passes to it.
lem_loop_running() {
  local pid name
  [ -f "$LOGS/.driver.lock/owner" ] || return 1
  read -r pid name < "$LOGS/.driver.lock/owner" || return 1
  [ "$name" = run-loop ] && kill -0 "$pid" 2>/dev/null
}

# refresh_plugin_tree <source_dir> <plugin_tree>
# The dw plugin the consumer roles load (--plugin-dir) comes from a detached
# worktree of <source_dir> pinned to origin/develop - the same commit lem
# deploys - never from <source_dir>'s own working tree, which is on whatever
# branch the last implementer session (or a human) left checked out. That
# gap is the plugin-side twin of the lem one fixed by "always deploy
# develop": on 2026-09-22 the tester was loading skills from a feature
# branch committed eight minutes earlier. The worktree is driver-owned and
# never edited, so it is reset hard every time. Prints the commit it is on;
# returns 1 (and leaves any existing tree alone) if the fetch fails.
refresh_plugin_tree() {
  local src="$1" tree="$2"
  git -C "$src" fetch -q origin develop 2>/dev/null || return 1
  if [ ! -e "$tree/.git" ]; then
    # A tree deleted by hand stays registered, and `worktree add` then
    # refuses the path for good; prune forgets it.
    git -C "$src" worktree prune 2>/dev/null || true
    mkdir -p "$(dirname "$tree")"
    git -C "$src" worktree add -q --detach "$tree" origin/develop >/dev/null 2>&1 || return 1
  fi
  git -C "$tree" checkout -q --detach --force origin/develop 2>/dev/null || return 1
  git -C "$tree" rev-parse --short HEAD
}

# agent_clone_run <cwd> <argv...>
# Runs <argv> in <cwd>, a tree the code agent can write: as the agent user at
# AGENT_USERS=all (python3 -m harness.agent_clone, which sudos), directly as
# this user below it, where the tree is this user's own. Exit code and streams
# pass through. Never run git or a dw venv binary as don in such a tree (R18
# stage 2).
agent_clone_run() {
  local cwd="$1"; shift
  if [ "${AGENT_USERS:-0}" != all ]; then
    ( cd "$cwd" 2>/dev/null && "$@" )
    return
  fi
  PYTHONPATH="$HARNEST_ROOT" python3 -m harness.agent_clone run "$cwd" -- "$@"
}

# acquire_driver_lock <name>
# One driver at a time per target (the lock name carries TARGET_SUFFIX, so
# a local run never waits on the loop against lem). run-loop's implementer restarts the
# server mid-cycle (deploy.sh), and a regression run measures timings and
# expects the server to stay up; each driver also keeps per-session state
# under $LOGS. mkdir is atomic, and macOS ships no flock(1). Waits for a
# holder whose pid is alive; takes over a lock whose holder is gone. The
# lock is released on exit by the trap this sets.
# A stale lock is taken over by renaming it aside, which is atomic, and then
# checking that what was renamed is the lock that was judged stale. With a
# bare `rm -rf`, two waiters could both judge it stale, and the second
# one's delete would remove the lock the first had just taken. A lock with
# no owner file older than two minutes is a holder killed between its
# mkdir and its write; it would otherwise be waited on forever.
# A driver started by one that already holds the lock (run-release.sh's
# gates run run-regression.sh) is named by HARNEST_HELD_LOCK, the parent's
# owner line: it runs under the parent's lock rather than waiting on it,
# and leaves releasing it to the parent.
acquire_driver_lock() {
  local lock="$LOGS/.driver.lock$TARGET_SUFFIX" holder waited=0 aside stale
  if [ -n "${HARNEST_HELD_LOCK:-}" ] && [ "$(cat "$lock/owner" 2>/dev/null || true)" = "$HARNEST_HELD_LOCK" ]; then
    echo "[lock] $1 runs under '$HARNEST_HELD_LOCK'" | tee -a "$LOOP_LOG"
    driver_session_dir="$lock"
    driver_traps
    return 0
  fi
  while ! mkdir "$lock" 2>/dev/null; do
    holder="$(cat "$lock/owner" 2>/dev/null || true)"
    stale=0
    if [ -n "$holder" ]; then
      kill -0 "${holder%% *}" 2>/dev/null || stale=1
      if [ "$stale" = 1 ] && live_session_group "$lock"; then
        stale=0  # killed outright (KILL), its claude session is reparented and still on the server
        [ "$waited" -eq 0 ] && echo "[lock] $1: '$holder' is gone but its claude session is still running" | tee -a "$LOOP_LOG"
      fi
    elif [ -n "$(find "$lock" -maxdepth 0 -mmin +2 2>/dev/null)" ]; then
      stale=1
    fi
    if [ "$stale" = 1 ]; then
      aside="$lock.stale.$$"
      if mv "$lock" "$aside" 2>/dev/null; then
        if [ "$(cat "$aside/owner" 2>/dev/null || true)" = "$holder" ]; then
          echo "[lock] taking over a stale lock from '${holder:-no owner}'" | tee -a "$LOOP_LOG"
          rm -rf "$aside"
        else
          # Another waiter took it over first, and this rename moved its
          # live lock. Put it back if the path is still free.
          mv "$aside" "$lock" 2>/dev/null || rm -rf "$aside"
        fi
      fi
      continue
    fi
    [ "$waited" -eq 0 ] && echo "[lock] $1 waiting for '$holder' to finish" | tee -a "$LOOP_LOG"
    waited=1
    sleep 30
  done
  echo "$$ $1" > "$lock/owner"
  driver_lock_dir="$lock"
  driver_session_dir="$lock"
  driver_traps
}

# live_session_group <lock-dir>
# True when a session.<pid> file in the lock names a process group that still
# has a process in it: run_claude_session records its session's group there,
# and a claude child outlives a driver killed with KILL (reparented to init,
# so a child-of-the-old-pid check finds nothing; the group keeps it).
live_session_group() {
  local f g
  for f in "$1"/session.*; do
    [ -r "$f" ] || continue
    g="$(cat "$f" 2>/dev/null || true)"
    [ -n "$g" ] && pgrep -g "$g" >/dev/null 2>&1 && return 0
  done
  return 1
}

# driver_traps
# Every driver's one exit path: TERM, INT and HUP stop the running claude
# session (kill_session_tree) and exit 143, which runs the EXIT trap,
# driver_exit. Without it a TERM left `claude -p` running against the server
# with the lock gone (bash defers a trap until a foreground child returns,
# so run_claude_session runs the session in the background and waits).
driver_traps() {
  trap driver_exit EXIT
  trap 'kill_session_tree; exit 143' TERM INT HUP
}

# kill_session_tree
# TERM the running session's process group (run_claude_session starts it
# under set -m, so the group is the pipeline's pid), or failing that its
# children, then wait up to SESSION_KILL_SECS (default 10) for the group to
# go and KILL what's left. Measured live (2026-10-25): `claude -p` takes a
# second or two to act on TERM while a tool call is in flight, so the driver
# must not return before it has, or the lock is free under a live session;
# a session that never acts on it is KILLed rather than left on the server.
# A no-op when no session runs.
SESSION_PGID=""  # the running session's process group, set by run_claude_session
kill_session_tree() {
  [ -n "$SESSION_PGID" ] || return 0
  local waited=0 limit="${SESSION_KILL_SECS:-10}"
  kill -TERM -- "-$SESSION_PGID" 2>/dev/null || pkill -TERM -P "$SESSION_PGID" 2>/dev/null || true
  # an agent's session (R18): don's TERM reached only the sudo in front of it
  [ -z "${SESSION_AGENT_USER:-}" ] || agent_kill "$SESSION_PGID" 15 "$SESSION_AGENT_USER"
  while pgrep -g "$SESSION_PGID" >/dev/null 2>&1 && [ "$waited" -lt "$((limit * 10))" ]; do
    sleep 0.1; waited=$((waited + 1))
  done
  if pgrep -g "$SESSION_PGID" >/dev/null 2>&1; then
    echo "[driver] session group $SESSION_PGID ignored TERM for ${limit}s; killing it" >&2
    kill -KILL -- "-$SESSION_PGID" 2>/dev/null || true
    [ -z "${SESSION_AGENT_USER:-}" ] || agent_kill "$SESSION_PGID" 9 "$SESSION_AGENT_USER"
  fi
  [ -z "${driver_session_dir:-}" ] || rm -f "$driver_session_dir/session.$$"
  SESSION_PGID=""
}

# driver_exit
# The EXIT trap of every driver: stops a session still running, releases the
# lock it took (if any) and removes its own --mcp-config file, so the token
# isn't left on disk.
driver_exit() {
  kill_session_tree
  [ -z "${driver_lock_dir:-}" ] || rm -rf "$driver_lock_dir"
  rm -f "$LOGS/.mcp.$$.json"
}

# commit_suite_changes <msg> [co_author] [co_author_email] [session_kind]
# Commits any pending changes to regression-suite-*.md, regression-perf/
# (the per-case measurement log the suite files point at) and
# regression-results/ (the drivers' per-case outcome ledger) in $REPO — from any
# source: the tester adding a case this cycle, the regression agent's run
# just now, or an edit made by hand between runs — with <msg> as the subject
# and a Co-Authored-By trailer built from the name/email given (defaulting to
# CO_AUTHOR / CO_AUTHOR_EMAIL, i.e. whatever co_author_for last set). Nothing
# else in the tree is staged. A no-op (returning 0) when nothing is dirty, so
# it is safe to call before and after every run. Echoes <msg> to the terminal
# and $LOGS/loop.log when a commit was made. Needs REPO and LOGS from the
# driver; the driver should call co_author_for for the role that just ran
# *before* this, so the trailer names the model that made the edit.
# Removed lines are audited: a WARNING, except for a commit whose <msg>
# starts `curator:` or whose [session_kind] is curator:review (the curator
# applying an approved request), which is logged at info level.
commit_suite_changes() {
  local msg="$1" name="${2:-${CO_AUTHOR:-}}" email="${3:-${CO_AUTHOR_EMAIL:-}}" kind="${4:-}"
  : "${REPO:?commit_suite_changes: REPO must be set by the driver}"
  : "${LOGS:?commit_suite_changes: LOGS must be set by the driver}"
  if [ -z "$name" ] || [ -z "$email" ]; then
    echo "run: commit_suite_changes: no co-author name/email — call co_author_for <provider> <model> first" >&2
    return 1
  fi
  local paths
  read -r -a paths <<<"$(suite_commit_paths)"   # read -a: the glob goes to git as a pathspec
  ( cd "$REPO" && git diff HEAD --quiet -- "${paths[@]}" \
      && [ -z "$(git ls-files --others --exclude-standard -- "${paths[@]}")" ] ) && return 0
  # The loop against lem and a regression run against another target can
  # commit at once, and git refuses a second writer (.git/index.lock). A
  # commit takes well under a second, so a lock held two minutes is one
  # whose holder died between the mkdir and the rmdir.
  local lock="$LOGS/.suite-commit.lock" tries=0
  until mkdir "$lock" 2>/dev/null; do
    tries=$((tries + 1))
    if [ "$tries" -ge 120 ] || [ -n "$(find "$lock" -maxdepth 0 -mmin +2 2>/dev/null)" ]; then
      rmdir "$lock" 2>/dev/null || true
      tries=0
    fi
    sleep 1
  done
  local rc=0
  commit_suite_changes_locked "$msg" "$name" "$email" "$kind" || rc=$?
  rmdir "$lock" 2>/dev/null || true
  return "$rc"
}

# suite_commit_paths
# What a commit_suite_changes may stage: the suites, the tester's contract
# cases (contract/cases), regression-perf/ and regression-results/ (each
# case's outcome per session). On a server other
# than lem, only that server's own perf and results directories: the suite files and lem's readings
# belong to runs on lem, and a local run's commit would otherwise take the
# loop tester's edit in progress under the local run's name.
suite_commit_paths() {
  if [ -n "$TARGET_SUFFIX" ] && [ "$SUITE_EDITS" = 1 ] && ! lem_loop_running; then
    # The loop on another server: its tester may add a case for a shared
    # fix (agents/tester/target.md), and its readings are its own. While
    # lem's loop runs, its tester may be mid-edit in the same tree, so the
    # suite files are left for lem's loop to commit. A case's contract JSON
    # (contract/cases, R6) goes with the suite files, whichever commits them.
    echo "regression-suite-*.md contract/cases regression-perf/$DW_TARGET regression-results/$DW_TARGET"
  elif [ -n "$TARGET_SUFFIX" ]; then
    echo "regression-perf/$DW_TARGET regression-results/$DW_TARGET"
  else
    echo "regression-suite-*.md contract/cases regression-perf regression-results"
  fi
}

commit_suite_changes_locked() {
  local msg="$1" name="$2" email="$3" kind="${4:-}" paths
  read -r -a paths <<<"$(suite_commit_paths)"
  # Again, under the lock: the other writer may have just committed these.
  ( cd "$REPO" && git diff HEAD --quiet -- "${paths[@]}" \
      && [ -z "$(git ls-files --others --exclude-standard -- "${paths[@]}")" ] ) && return 0
  # A directory nothing has written yet (regression-results/mini-ai before
  # that server's first run) is no pathspec git add or commit will take.
  local p kept=()
  for p in "${paths[@]}"; do
    if [[ "$p" == *'*'* ]] || [ -e "$REPO/$p" ] || [ -n "$(git -C "$REPO" ls-files -- "$p")" ]; then kept+=("$p"); fi
  done
  paths=(${kept[@]+"${kept[@]}"})
  git -C "$REPO" add -- "${paths[@]}"
  # Suites only grow and regression-perf/ is append-only, except for an edit
  # the curator approved and applied in a review session. Removed lines
  # are therefore worth a look, not a refusal: the commit goes ahead so the
  # tree stays clean, and the warning names it for review. One removal is
  # the protocol working, not drift: a `pending: #NN` line the tester drops
  # when that feature stage verifies (agents/tester/verify.md, "Verifying a
  # feature"). Those lines alone are not counted, so the warning stays
  # meaningful; any other removed line in the same commit still is.
  local shrunk
  shrunk="$(git -C "$REPO" diff --cached -U0 -- "${paths[@]}" | awk '
      /^\+\+\+ / { f = substr($2, 3); next }
      /^-/ && !/^--- / && !/^-pending: #[0-9]+[[:space:]]*$/ { n[f]++ }
      END { for (k in n) printf "%s(-%s) ", k, n[k] }')"
  git -C "$REPO" commit -q -m "$msg" -m "Co-Authored-By: $name <$email>" -- "${paths[@]}"
  echo "$msg" | tee -a "$LOOP_LOG"
  [ -n "$shrunk" ] || return 0
  # A curator review session applying an approved request is that route, so
  # its removals are logged for the record, not flagged for a human.
  case "$msg|$kind" in
    curator:*|*"|curator:review")
      echo "[audit] curator removed lines from ${shrunk}in $(git -C "$REPO" rev-parse --short HEAD) (an approved suite change)" | tee -a "$LOOP_LOG" ;;
    *)
      echo "[audit] WARNING: $(git -C "$REPO" rev-parse --short HEAD) removed lines from ${shrunk}- cases and readings are add-only unless a human approved the change; review it" | tee -a "$LOOP_LOG" ;;
  esac
}

# STREAM_FLAGS / render_stream <name>
# Every driver runs `claude -p ... "${STREAM_FLAGS[@]}" 2>&1 | render_stream
# <name>` instead of letting claude print plain text. stream-json is the only
# output mode that reports token usage, and usage is what decides whether a
# cycle is affordable: a 3-cycle loop was eating a whole 5-hour allocation
# with no way to tell which role, which turn, or which tool result did it.
# render_stream keeps the raw events in $LOGS/<name>.jsonl (append-only; the
# occasional non-JSON stderr line is kept verbatim, so analyse it with
# `fromjson?`) and prints a readable rendering for <name>.log / loop.log:
#   · ctx=142.3k out=512        one per model turn: the prompt size that turn
#                               (input + cache read + cache write) and output
#   > tool_name {"arg":..}      each tool call, input truncated
#   < 38211 chars               each tool result's size (ERROR when is_error),
#                               which is how an oversized MCP result shows up
#   model: claude-opus-5        once, from the init event: the id an alias
#                               like `opus` resolved to for this session
#   rate-limit: ...             only when the session is throttled / in overage;
#                               carries resets=<iso> for a reader and
#                               resets_epoch=<secs> for sleep_if_rate_limited
#   usage: turns=.. duration=.. cost=.. ctx_peak=.. in=.. cache_read=..
#          cache_write=.. out=..  once, from the final result event
# Thinking blocks are dropped. An event the renderer can't handle prints a
# `render-error:` line instead of stopping jq: a jq exit would close the pipe,
# and claude's output would go with it mid-session. Needs LOGS from the driver.
STREAM_FLAGS=(--output-format stream-json --verbose)

# shellcheck disable=SC2016  # jq program: the \(...) interpolations are jq's, not the shell's
_STREAM_RENDER_JQ='
  def k: if . == null then "0" elif . >= 1000 then ((. / 100 | round) / 10 | tostring) + "k" else tostring end;
  def usd: ((. // 0) * 100 | round) / 100;
  def ctx: (.input_tokens // 0) + (.cache_creation_input_tokens // 0) + (.cache_read_input_tokens // 0);
  def trunc($n): if length > $n then .[:$n] + "…" else . end;
  def result_len: if type == "string" then length
    elif type == "array" then (map((.text // "") | length) | add) // 0
    else (tojson | length) end;
  foreach inputs as $line ({id: null, max: 0};
    . as $st
    | try (
        (($line | fromjson?) // {type: "raw", line: $line}) as $j
        | .j = $j
        | .newmsg = ($j.type == "assistant" and $j.message.id != .id)
        | if $j.type == "assistant" then
            .id = $j.message.id
            | .max = ([.max, ($j.message.usage | ctx)] | max)
          else . end)
      catch ($st | .j = {type: "raw", line: ("render-error: " + $line)} | .newmsg = false);
    .j as $j
    | try (if $j.type == "raw" then $j.line
      elif $j.type == "system" and $j.subtype == "init" then "model: \($j.model)"
      elif $j.type == "assistant" then
        (if .newmsg then "· ctx=\($j.message.usage | ctx | k) out=\($j.message.usage.output_tokens // 0)" else empty end),
        ($j.message.content[]
          | if .type == "text" then .text
            elif .type == "tool_use" then "> \(.name) \(.input | tojson | trunc(200))"
            else empty end)
      elif $j.type == "user" then
        ($j.message.content
          | if type == "array" then
              .[] | select(.type == "tool_result")
              | "< \(if .is_error then "ERROR " else "" end)\(.content | result_len) chars"
            else empty end)
      elif $j.type == "rate_limit_event" then
        ($j.rate_limit_info
          | if .status != "allowed" or .isUsingOverage then
              "rate-limit: status=\(.status) type=\(.rateLimitType) overage=\(.isUsingOverage) resets=\(.resetsAt // 0 | todate) resets_epoch=\(.resetsAt // 0)"
            else empty end)
      elif $j.type == "result" then
        "usage: turns=\($j.num_turns) duration=\(($j.duration_ms // 0) / 1000 | round)s cost=$\($j.total_cost_usd | usd) ctx_peak=\(.max | k) in=\($j.usage.input_tokens | k) cache_read=\($j.usage.cache_read_input_tokens | k) cache_write=\($j.usage.cache_creation_input_tokens | k) out=\($j.usage.output_tokens | k)",
        (if $j.subtype != "success" then "result: \($j.subtype) \($j.result // "" | tostring | trunc(300))"
         elif $j.is_error == true then "result: \($j.terminal_reason // "error" | tostring) \($j.result // "" | tostring | trunc(300))"
         else empty end),
        ($j.modelUsage // {} | select(length > 1) | to_entries[]
          | "  \(.key): in=\(.value.inputTokens | k) cache_read=\(.value.cacheReadInputTokens | k) cache_write=\(.value.cacheCreationInputTokens | k) out=\(.value.outputTokens | k) cost=$\(.value.costUSD | usd)")
      else empty end) catch "render-error: \(.)")
'

render_stream() {
  : "${LOGS:?render_stream: LOGS must be set by the driver}"
  tee -a "$LOGS/$1.jsonl" | jq -Rn -r --unbuffered "$_STREAM_RENDER_JQ"
}

# sleep_if_rate_limited <rendered-session-log>
# A session that starts while the account's rate limit is rejected returns
# in under a second with turns=1 cost=$0, and a driver that just "continues"
# spins: 2026-09-21 02:50-08:30 the loop launched ~37 such sessions against
# a rejected five-hour window because the ticket board kept reading as
# changed. So after every session the driver hands its rendered output here;
# if the session was rejected, sleep until the reset the event named (plus
# a minute of slack) and log it. A rejection on resume just names the next
# reset, so this can't spin either. A rejection that names no reset
# (resets_epoch 0 or missing) sleeps RATE_LIMIT_FALLBACK_SECS (300) rather
# than not at all, which would spin. Returns 1 when the session was rejected
# (the wait is over: run the attempt again), 0 when it wasn't.
# session_died <rendered-session-log>
# True when a session ended without a final `usage:` line - the claude
# process went away before its result event (2026-09-21 17:26 three
# regression sessions in a row did, in a four-second window, with nothing on
# stderr; the next launch four seconds later was fine). A budget cut-off or
# an autocompact still emits `usage:`, so those are not "died". A rejected
# rate limit does emit it too, and sleep_if_rate_limited owns that case.
# The drivers retry a died session once, after a short pause.
session_died() {
  [ -r "$1" ] && ! grep -q '^usage: ' "$1"
}

# session_ran <rendered-session-log>
# True when the session actually ran: it reached its result event and was
# not turned away by a rejected rate limit. A budget cut-off counts as
# having run. What the no-progress ledger counts: a session that died or
# was never admitted did no work, so it says nothing about the issue.
session_ran() {
  [ -r "$1" ] && grep -q '^usage: ' "$1" && ! grep -q 'rate-limit: status=rejected' "$1"
}

# session_ok <rendered-session-log>
# True when the session ran to its own end: a usage line, no non-success
# result (a budget cut-off, max turns, an error, or an is_error result such
# as an expired login, rendered "result: api_error ..."), and no rejected rate
# limit. A driver that records "this was handled" (mark_closures_seen) does
# so only on this, never just because a session was launched.
session_ok() {
  [ -r "$1" ] && grep -q '^usage: ' "$1" \
    && ! grep -q '^result: ' "$1" \
    && ! grep -q 'rate-limit: status=rejected' "$1"
}
SESSION_RETRY_PAUSE_SECS="${SESSION_RETRY_PAUSE_SECS:-30}"

sleep_if_rate_limited() {
  local f="$1" line epoch now wait
  [ -r "$f" ] || return 0
  line="$(grep 'rate-limit: status=rejected' "$f" | tail -n 1)" || return 0
  [ -n "$line" ] || return 0
  epoch="$(printf '%s\n' "$line" | sed -n 's/.*resets_epoch=\([0-9][0-9]*\).*/\1/p')"
  if [ -z "$epoch" ] || [ "$epoch" = 0 ]; then
    wait="${RATE_LIMIT_FALLBACK_SECS:-300}"
    echo "[loop] rate limit rejected with no reset time; sleeping ${wait}s" | tee -a "$LOOP_LOG"
    sleep "$wait"
    return 1
  fi
  now="$(date +%s)"
  wait=$((epoch + 60 - now))
  if [ "$wait" -gt 0 ]; then
    echo "[loop] rate limit rejected; sleeping ${wait}s until $(date -r "$epoch" '+%H:%M:%S') + 60s" | tee -a "$LOOP_LOG"
    sleep "$wait"
  fi
  return 1
}

# session_flags <provider> <model> <effort> <budget_usd>
# Sets SESSION_FLAGS to the per-session claude flags every driver builds:
# --model, --fallback-model (FALLBACK_MODEL, when set and servable by the
# provider), --effort (anthropic only), --autocompact, and --max-budget-usd
# (omitted for a budget of 0, which means none, in every driver). Returns 1
# with a message on a bad effort or fallback, so a driver that calls it at
# startup fails there, not three minutes in.
session_flags() {
  local provider="$1" model="$2" effort="$3" budget="$4" words
  local -a w=()
  SESSION_FLAGS=(--model "$model")
  words="$(fallback_model_flags "$provider" "${FALLBACK_MODEL:-}")" || return 1
  [ -z "$words" ] || { read -r -a w <<<"$words"; SESSION_FLAGS+=("${w[@]}"); }
  words="$(effort_flags "$provider" "$effort")" || return 1
  [ -z "$words" ] || { read -r -a w <<<"$words"; SESSION_FLAGS+=("${w[@]}"); }
  SESSION_FLAGS+=(--autocompact "${AUTOCOMPACT_TOKENS:-120000}")
  [ "$budget" = 0 ] || SESSION_FLAGS+=(--max-budget-usd "$budget")
}

# run_claude_session <label> <log-name> <cwd> <prompt-file> <prompt> [claude flags...]
# spend_record <label> <rendered-session-log>
# Appends the session's cost to $LOGS/spend.tsv as date, epoch, dollars,
# label and model (the first model: line; `-` when there is none),
# tab-separated. It is the dated record DAY_BUDGET_USD is checked
# against (loop.log carries HH:MM:SS only), and every driver's sessions land
# in it: run_claude_session calls this after each attempt, harness/spend.py
# does the same for the Python drivers. A session with no usage: line (it
# died, or the rate limit turned it away) records nothing.
spend_record() {
  local cost model
  [ -r "$2" ] || return 0
  cost="$(awk '/^usage: / { for (i = 1; i <= NF; i++) if ($i ~ /^cost=\$/) { s += substr($i, 7); f = 1 } }
               END { if (f) printf "%.2f", s }' "$2" 2>/dev/null)" || return 0
  [ -n "$cost" ] || return 0
  model="$(awk '/^model: / { print $2; exit }' "$2" 2>/dev/null)" || model=""
  printf '%s\t%s\t%s\t%s\t%s\n' "$(date +%F)" "$(date +%s)" "$cost" "$1" "${model:--}" >> "$LOGS/spend.tsv" 2>/dev/null || true
}

# recorded_agent_users
# R18: the scheduled drivers (run-retro.sh, run-curate.sh, run-digest.sh) start from launchd,
# whose environment has no AGENT_USERS, so they ran as don whatever the loop ran at. In the live
# loop's checkout they take the loop's own value (harness/agent_user.py recorded_mode), and say so.
# Returns 1 when what is recorded is no mode: never don by accident.
recorded_agent_users() {
  local v
  v="$(PYTHONPATH="$HARNEST_ROOT" python3 -m harness.agent_user recorded "$HARNEST_ROOT")" || return 1
  [ -n "$v" ] || return 0
  [ -n "${AGENT_USERS:-}" ] || echo "AGENT_USERS=$v, as the loop runs" >&2
  export AGENT_USERS="$v"
}

# agent_prepare <role> <cwd> [file...]
# R18: how a session of <role> starts under AGENT_USERS (harness/agent_user.py
# holds the map; this only asks it). Sets AGENT_CWD (the cwd, moved out of
# don's home, which an agent cannot enter), AGENT_FILES (each file, handed
# over to the agent's own directory; the caller removes the copies),
# AGENT_ARGV (the words before `claude`: `env -u` for each name the session
# must not keep, then `sudo -n -u <user> ... agent-exec`; empty when the role
# runs as don) and AGENT_USER (empty for don). The session environment it
# judges is MODEL_ENV and SESSION_ENV on top of the driver's own, and the
# model env's names are the secrets it may keep (a gateway's token). Returns
# 1, saying why on stderr, when the session must not start: an unmapped role,
# a bad AGENT_USERS, a hand-over refused.
agent_prepare() {
  local role="$1" out w secrets="" seen=0
  shift
  AGENT_CWD="$1"; AGENT_ARGV=(); AGENT_FILES=(); AGENT_USER=""
  for w in ${MODEL_ENV[@]+"${MODEL_ENV[@]}"}; do secrets="$secrets,${w%%=*}"; done
  out="$(env ${MODEL_ENV[@]+"${MODEL_ENV[@]}"} ${SESSION_ENV[@]+"${SESSION_ENV[@]}"} PYTHONPATH="$HARNEST_ROOT" \
         python3 -m harness.agent_user prepare --secrets "${secrets#,}" "$role" "$@")" || return 1
  AGENT_CWD="${out%%$'\n'*}"
  out="${out#*$'\n'}"
  while IFS= read -r w; do
    if [ "$seen" = 0 ]; then
      if [ "$w" = "--" ]; then seen=1; else AGENT_FILES+=("$w"); fi
    else
      AGENT_ARGV+=("$w")
    fi
  done <<< "$out"
  [ "${#AGENT_ARGV[@]}" -eq 0 ] || for w in "${!AGENT_ARGV[@]}"; do
    [ "${AGENT_ARGV[$w]}" = "-u" ] && [ "${AGENT_ARGV[$((w - 1))]}" = "-n" ] && AGENT_USER="${AGENT_ARGV[$((w + 1))]}"
  done
  return 0
}

# agent_kill <pgid> <signal number> <user>: signal an agent's session group
# through sudo (don cannot signal its processes; a KILL to the sudo in front
# of it would leave it running).
agent_kill() {
  PYTHONPATH="$HARNEST_ROOT" python3 -m harness.agent_user kill "$1" "$2" "$3" 2>/dev/null || true
}

# mcp_config_is_file <i> <word...>: word <i> is --mcp-config and the next word
# names a file, which an agent user needs handed over. The flag also takes the
# JSON itself (RELEASE_PERMISSION_FLAGS: no server at all), passed as it is.
mcp_config_is_file() {
  local i="$1"
  shift
  [ $((i + 1)) -lt "$#" ] || return 1
  shift "$i"
  [ "$1" = --mcp-config ] || return 1
  case "$2" in "{"*) return 1 ;; esac
}

# One fresh `claude -p` session, the way every driver runs one:
# - the environment is MODEL_ENV (resolve_model_env for this session's pair
#   first) plus SESSION_ENV, an optional array of VAR=value words;
# - output is rendered (render_stream) to $LOGS/<log-name>.log, to
#   $LAST_SESSION (this session alone), and to loop.log prefixed [<label>];
# - a header "=== HH:MM:SS <SESSION_HEADER or label> (<MODEL_LABEL>) ===";
# - a rejected rate limit sleeps until its reset (sleep_if_rate_limited),
#   then the attempt runs once more;
# - a session that died before its result is retried once (session_died).
# - R18: under AGENT_USERS it runs as its role's agent user (agent_prepare;
#   the role is SESSION_ROLE, else the label's prefix), its prompt file and
#   --mcp-config handed over, HARNEST_MCP_CONFIG pointed at the copy, and
#   the copies removed once it is done. A session refused there never starts.
# Always returns 0: callers run it bare under set -e, and read the outcome
# from $LAST_SESSION (session_ok, session_ran, session_died).
SESSION_AGENT_USER=""  # the running session's agent user, for kill_session_tree
run_claude_session() {
  local label="$1" logname="$2" dir="$3" prompt_file="$4" prompt="$5" attempt i
  shift 5
  : "${LAST_SESSION:?run_claude_session: LAST_SESSION must be set by the driver}"
  local -a args=() files=("$prompt_file") senv=()
  [ "$#" -eq 0 ] || args=("$@")
  senv=(${SESSION_ENV[@]+"${SESSION_ENV[@]}"})
  i=0
  while [ "$i" -lt "${#args[@]}" ]; do
    mcp_config_is_file "$i" ${args[@]+"${args[@]}"} && files+=("${args[$((i + 1))]}")
    i=$((i + 1))
  done
  if ! agent_prepare "${SESSION_ROLE:-$label}" "$dir" "${files[@]}" 2>"$LOGS/.agent-prepare.$$"; then
    : > "$LAST_SESSION"
    echo "[$label] not started: $(cat "$LOGS/.agent-prepare.$$" 2>/dev/null)" | tee -a "$LOOP_LOG"
    rm -f "$LOGS/.agent-prepare.$$"
    return 0
  fi
  rm -f "$LOGS/.agent-prepare.$$"
  if [ -n "$AGENT_USER" ]; then
    dir="$AGENT_CWD"; prompt_file="${AGENT_FILES[0]}"
    local k=1 orig
    i=0
    while [ "$i" -lt "${#args[@]}" ]; do
      if mcp_config_is_file "$i" "${args[@]}"; then
        orig="${args[$((i + 1))]}"; args[$((i + 1))]="${AGENT_FILES[$k]}"
        # the tester's UI runner reads the token from the config named here
        [ "${#senv[@]}" -eq 0 ] || for w in "${!senv[@]}"; do
          [ "${senv[$w]}" = "HARNEST_MCP_CONFIG=$orig" ] && senv[$w]="HARNEST_MCP_CONFIG=${AGENT_FILES[$k]}"
        done
        k=$((k + 1))
      fi
      i=$((i + 1))
    done
  fi
  SESSION_AGENT_USER="$AGENT_USER"
  for attempt in 1 2; do
    : > "$LAST_SESSION"
    echo "=== $(date '+%H:%M:%S') ${SESSION_HEADER:-$label} ($MODEL_LABEL)$([ "$attempt" -gt 1 ] && echo " retry") ===" | tee -a "$LOOP_LOG"
    # In the background, in its own process group (set -m), and waited on: a
    # TERM to the driver runs its trap at once and kill_session_tree stops
    # the whole pipeline, claude included (driver_traps).
    set -m
    ( (cd "$dir" && env ${MODEL_ENV[@]+"${MODEL_ENV[@]}"} ${senv[@]+"${senv[@]}"} ${AGENT_ARGV[@]+"${AGENT_ARGV[@]}"} \
        claude -p "$prompt" --append-system-prompt-file "$prompt_file" "${STREAM_FLAGS[@]}" ${args[@]+"${args[@]}"} \
        2>&1 < /dev/null | render_stream "$logname") \
      | tee -a "$LOGS/$logname.log" "$LAST_SESSION" \
      | sed -u "s/^/[$label] /" \
      | tee -a "$LOOP_LOG" ) &
    SESSION_PGID=$!
    set +m
    [ -z "${driver_session_dir:-}" ] || echo "$SESSION_PGID" > "$driver_session_dir/session.$$" 2>/dev/null || true
    wait "$SESSION_PGID" || echo "[$label] session failed, continuing" | tee -a "$LOOP_LOG"
    snapshot_invalidate  # the session may have edited any issue
    [ -z "${driver_session_dir:-}" ] || rm -f "$driver_session_dir/session.$$"
    SESSION_PGID=""
    spend_record "$label" "$LAST_SESSION"
    if ! sleep_if_rate_limited "$LAST_SESSION"; then
      [ "$attempt" -eq 1 ] || break
      echo "[$label] the rate limit turned the session away; running it again" | tee -a "$LOOP_LOG"
      continue
    fi
    session_died "$LAST_SESSION" || break
    [ "$attempt" -eq 1 ] || break
    echo "[$label] session ended without a result; retrying once in ${SESSION_RETRY_PAUSE_SECS}s" | tee -a "$LOOP_LOG"
    sleep "$SESSION_RETRY_PAUSE_SECS"
  done
  [ -z "$AGENT_USER" ] || rm -f "${AGENT_FILES[@]}"
  SESSION_AGENT_USER=""
  return 0
}

# mcp_config_file <url> <token>
# Prints the path of a 0600 file, $LOGS/.mcp.<pid>.json, holding the --mcp-config
# for the dw server (harness/session.py mcp_config writes the same file). The
# JSON is built by jq from the two values, so a quote in either can't break
# out of it, and the token is in a private file, never in a claude argv where
# ps shows it. Files whose pid is dead are swept (a live driver's file, which
# it writes once at startup, is never touched, however old); each driver
# removes its own on exit (trap in the driver, not here: this runs in $( )).
mcp_config_file() {
  local f="$LOGS/.mcp.$$.json" old pid
  mkdir -p "$LOGS"
  for old in "$LOGS"/.mcp.*.json; do
    [ -e "$old" ] || continue
    pid="${old##*/.mcp.}"; pid="${pid%%.*}"
    case "$pid" in ''|*[!0-9]*) continue ;; esac
    kill -0 "$pid" 2>/dev/null || rm -f "$old"
  done
  rm -f "$f"
  ( umask 077
    # The token reaches jq on stdin, not as an argument ps can show (harnest#440).
    printf '%s\n' "$2" | jq -Rnc --arg url "$1" \
      'input as $tok | {mcpServers: {dw: {type: "http", url: $url, headers: {Authorization: ("Bearer " + $tok)}}}}' > "$f" ) || return 1
  chmod 600 "$f"
  printf '%s\n' "$f"
}

# issue_snapshot
# Every open issue on TICKET_REPO, as the input lib/classify.jq reads: the
# fields gh lists, plus `markers`:
# - on a feature or idea issue, the first line of each harnest marker
#   comment by TICKET_OWNER (the plan and its decomposed/specced/
#   spec-questions markers);
# - on an owner:don or owner:lead issue, the derived ones below (a ruling,
#   an overrule, a comment from Don's own session);
# - on an issue filed by another login, `<!-- harnest:external-parked -->`
#   when the loop's housekeeping has parked it once. It is Don's to hand back
#   after that, and a hand-back puts it in the ordinary queues.
# Six gh calls. Returns 1 on any gh failure, and prints nothing then: a
# caller must never read a failed snapshot as an empty board. (gh returns an
# issue's first 100 comments; a feature thread longer than that would lose
# its later markers.)
#
# Cached for SNAPSHOT_TTL_SECS (0: never) in $LOGS/.snapshot<suffix>.json,
# for the driver process tree that wrote it (HARNEST_SNAPSHOT_OWNER, the
# top driver's pid, inherited by its children): an idle cycle listed the
# board 16 times over, four calls each. What keeps a cached board from
# being acted on after it changed: snapshot_invalidate after every session
# (run_claude_session); the Python passes remove the file after their own
# label edits and before the last look at an issue (harness/tickets.py). What
# the cache can miss is an edit from outside this process tree (Don, the
# other loop) for up to the TTL, which the next snapshot then sees.
SNAPSHOT_TTL_SECS="${SNAPSHOT_TTL_SECS:-20}"
: "${HARNEST_SNAPSHOT_OWNER:=$$}"
export HARNEST_SNAPSHOT_OWNER
snapshot_file() { echo "$LOGS/.snapshot${TARGET_SUFFIX-}.json"; }
snapshot_invalidate() { [ -z "${LOGS-}" ] || rm -f "$(snapshot_file)"; }
issue_snapshot() {
  local f snap now
  case "$SNAPSHOT_TTL_SECS" in ''|*[!0-9]*|0) issue_snapshot_read; return ;; esac
  [ -n "${LOGS-}" ] || { issue_snapshot_read; return; }
  f="$(snapshot_file)"; now="$(date +%s)"
  if [ -f "$f" ] && snap="$(jq -ce --arg o "$HARNEST_SNAPSHOT_OWNER" --argjson now "$now" --argjson ttl "$SNAPSHOT_TTL_SECS" \
       'select(.cache.owner == $o and $now - .cache.at < $ttl and $now >= .cache.at) | del(.cache)' "$f" 2>/dev/null)"; then
    printf '%s\n' "$snap"
    return 0
  fi
  snap="$(issue_snapshot_read)" || return 1
  printf '%s\n' "$snap" | jq -c --arg o "$HARNEST_SNAPSHOT_OWNER" --argjson now "$now" '. + {cache: {owner: $o, at: $now}}' \
    > "$f.$$" 2>/dev/null && mv -f "$f.$$" "$f" || rm -f "$f.$$"
  printf '%s\n' "$snap"
}
# issue_snapshot_read: the open issues plus each one's harnest markers (the
# owner's comment first lines that start <!-- harnest:, and four derived
# ones: external-parked, delegate-ruling (a delegate's ruling comment, which
# sends a ruled owner:lead question to the close-out, harnest#400), overrule
# (an `overrule:` comment, R19) and don-session <createdAt> (a comment from
# Don's own session, R19)), and
# `delegate` {on, quiet_secs} from DELEGATE_IN_LOOP (on unless 0) /
# DELEGATE_QUIET_HOURS, which turns on classify.jq's delegate:rule queue, and
# `driven`, the servers the loop driver drives (HARNEST_DRIVEN,
# space-separated; null when unset), for classify.jq's moved claims.
issue_snapshot_read() {
  local issues raw markers dg=false quiet=7200 qh="${DELEGATE_QUIET_HOURS:-2}" driven=null
  [ "${DELEGATE_IN_LOOP:-1}" = 1 ] && dg=true
  [ -n "${HARNEST_DRIVEN:-}" ] && driven="$(printf '%s\n' $HARNEST_DRIVEN | jq -R . | jq -cs .)"
  case "$qh" in ''|*[!0-9]*) ;; *) quiet=$((qh * 3600)) ;; esac
  issues="$(gh issue list --repo "$TICKET_REPO" --state open --limit 500 \
    --json number,title,labels,author,parent,blockedBy,subIssuesSummary,url,updatedAt 2>/dev/null)" || return 1
  # The gh reads first, on their own: a failed one fails the snapshot, so a
  # marker that keeps an issue from the delegate (overrule, don-session) is
  # never silently missing. Piped straight into jq, jq's status hid it.
  raw="$( { gh issue list --repo "$TICKET_REPO" --state open --limit 200 --label feature --json number,comments \
             && gh issue list --repo "$TICKET_REPO" --state open --limit 200 --label idea --json number,comments \
             && gh issue list --repo "$TICKET_REPO" --state open --limit 200 --search "-author:$TICKET_OWNER" --json number,comments \
             && gh issue list --repo "$TICKET_REPO" --state open --limit 200 --label owner:don --json number,comments \
             && gh issue list --repo "$TICKET_REPO" --state open --limit 200 --label owner:lead --json number,comments; } 2>/dev/null)" \
    || return 1
  markers="$(printf '%s\n' "$raw" | jq -s --arg me "$TICKET_OWNER" '[.[][] | {key: (.number | tostring), value:
        [.comments[] | select(.author.login == $me) | . as $c | .body
         | if startswith("Parked for human review: filed by @") then "<!-- harnest:external-parked -->"
           elif startswith("<!-- harnest:") then split("\n")[0]
           elif startswith("**Ruling (delegate for Don") then "<!-- harnest:delegate-ruling -->"
           elif test("^overrule:"; "i") then "<!-- harnest:overrule -->"
           elif test("in Don.s session|from Don.s Claude Code session") then "<!-- harnest:don-session \($c.createdAt) -->"
           else empty end]}]
        | group_by(.key) | map({key: .[0].key, value: (map(.value) | add | unique)}) | from_entries')" || return 1
  printf '%s\n%s\n' "$issues" "$markers" \
    | jq -s --arg me "$TICKET_OWNER" --arg target "${DW_TARGET:-lem}" \
        --argjson dg "$dg" --argjson quiet "$quiet" --argjson driven "$driven" \
        '.[1] as $m | {owner: $me, target: $target, now: (now | floor), delegate: {on: $dg, quiet_secs: $quiet}, driven: $driven,
          issues: [.[0][] | . + {markers: ($m[(.number | tostring)] // [])}]}'
}

# status_board_from
# The status board from a JSON array of open issues on stdin (gh issue list's
# number, title, labels and parent): one line per issue, in the array's order,
#   #NN  status-label  owner-label  title
# The title is marked "[<loop>] " with the loop that holds the issue (its own
# target: claim, else its parent's, lem's when both claim it, as in
# lib/classify.jq) and "(parked) " on a parked issue; the dashboard's loop
# chart reads both. lib/board.sh prints it from here.
status_board_from() {
  jq -r '(map({key: (.number|tostring), value: [.labels[].name | select(startswith("target:")) | ltrimstr("target:")]})
        | from_entries) as $claims
      | .[] | . as $i
      | (($claims[$i.number|tostring] // []) | if length > 0 then . else ($claims[($i.parent.number // 0)|tostring] // []) end) as $t
      | [
      ("#" + (.number|tostring)),
      (([.labels[].name | select(startswith("status:"))]) + ["open"])[0],
      (([.labels[].name | select(startswith("owner:"))]) + ["unowned"])[0],
      ((if $t == [] then "" elif ($t | index("lem")) then "[lem] " else "[" + $t[0] + "] " end)
        + (if any(.labels[]; .name == "parked") then "(parked) " else "" end) + .title)
    ] | @tsv' \
  | awk -F'\t' '{printf "  %-5s %-24s %-18s %s\n", $1, $2, $3, $4}'
}

# classify_issues
# One line per open issue, ascending: number, queue, parent (or -), reason,
# tab-separated, from lib/classify.jq, the protocol's one state machine.
# Returns 1, printing nothing, when the snapshot fails.
HARNEST_LIB="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib"
classify_issues() {
  local snap
  snap="$(issue_snapshot)" || return 1
  printf '%s\n' "$snap" | jq -r -f "$HARNEST_LIB/classify.jq" \
    | jq -r '[.number, .queue, (.parent // "-"), .reason] | @tsv' | sort -n
}

# release_freeze
# "#<n> <title>" of the open `release` issue while a release freeze is on
# (roadmap R14; lib/classify.jq holds every non-blocker at `wait`), nothing
# otherwise. For what no issue queues: the tester's standing task, the
# curator's suite edits and the nightly regression. A board that can't be read
# prints UNKNOWN: the callers hold on any output, because a freeze is the
# state in which running by mistake costs the most.
release_freeze() {
  local rows
  rows="$(classify_issues 2>/dev/null)" || { echo UNKNOWN; return 0; }
  printf '%s\n' "$rows" \
    | awk -F'\t' '$2 == "don" && index($4, "release freeze: ") == 1 { sub(/^release freeze: /, "", $4); print "#" $1 " " $4; exit }'
  return 0
}

# dw_frozen [checkout]
# Succeeds while dw's stabilization freeze is on: docs/stabilization/FREEZE on
# the checkout's origin/develop (fetched). The checkout defaults to the loop's
# mirror (HARNEST_DW_MIRROR), else SOURCE_DIR. lib/freeze.py is the one check;
# guard.py imports it, so the driver and the hook can't disagree.
dw_frozen() {
  python3 "$HARNEST_LIB/freeze.py" active "${1:-${HARNEST_DW_MIRROR:-$SOURCE_DIR}}" 2>/dev/null
}

# only_issues_filter
# stdin: lines whose first field is an issue number and whose optional
# third field is its parent. Keeps the lines ONLY_ISSUES names (the issue
# or its parent), or all of them when it is unset.
only_issues_filter() {
  if [ -z "${ONLY_ISSUES:-}" ]; then cat; return 0; fi
  awk -F'\t' -v only="$ONLY_ISSUES" 'BEGIN { n = split(only, a, /[ ,]+/); for (i = 1; i <= n; i++) if (a[i] != "") want[a[i]] = 1 }
    ($1 in want) || ($3 in want)'
}

# role_prompt <role> <kind> <out-file>
# Writes the system prompt for one kind of session (roadmap R10): the role's
# shared core (identity, fences, labels, trust, guardrails) followed by the
# fragments for that kind only, from agents/<role>/. The driver always knows
# the kind, so no session reads another kind's instructions, and no fence
# depends on something that might not load (which is why this isn't a
# skill). Echoes <out-file>. An unknown pair is an error, not an empty prompt.
HARNEST_AGENTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/agents"
role_prompt() {
  local role="$1" kind="$2" out="$3" p
  # Positional parameters, not a split string, so this works sourced from zsh too.
  case "$role:$kind" in
    implementer:fix)    set -- core fix ;;
    implementer:triage) set -- core triage ;;
    tester:verify)      set -- core verify cases mcp-rules ;;
    tester:handoff)     set -- core handoff cases ;;
    tester:answer)      set -- core answer ;;
    tester:closures)    set -- core closures ;;
    tester:task)        set -- core closures task cases standing-task mcp-rules ;;
    tester:spec)        set -- core spec cases mcp-rules ;;
    lead:design)        set -- core design ;;
    lead:decompose)     set -- core decompose ;;
    lead:build)         set -- core build ;;
    lead:closeout)      set -- core closeout ;;
    curator:audit)      set -- core audit ;;
    curator:review)     set -- core review ;;
    reviewer:docs)      set -- core docs ;;
    reviewer:arch)      set -- core arch ;;
    reviewer:ui)        set -- core ui ;;
    delegate:rule)      set -- core rule ;;
    release:review)     set -- core review ;;
    release:notes)      set -- core notes ;;
    regression:whole)   set -- core run-cases sweep ;;
    regression:chunk)   set -- core run-cases chunk ;;
    regression:sweep)   set -- core sweep ;;
    *) echo "role_prompt: no prompt for $role:$kind" >&2; return 1 ;;
  esac
  for p in "$@"; do
    [ -r "$HARNEST_AGENTS/$role/$p.md" ] || { echo "role_prompt: missing agents/$role/$p.md" >&2; return 1; }
  done
  for p in "$@"; do cat "$HARNEST_AGENTS/$role/$p.md"; done > "$out" || return 1
  echo "$out"
}
