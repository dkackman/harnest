# Permissions

Moved from `CLAUDE.md`. Sections named "below" in this text now live in sibling files: Running → `running.md`, Tests → `tests.md`, Permissions → `permissions.md`, Ticket protocol → `ticket-protocol.md`, the component list → `components.md`.

No agent runs with `--dangerously-skip-permissions`. A headless `claude -p` session never
prompts — a call that would have prompted is denied and the denial comes back to the agent as a
tool result — so the choice is what gets auto-approved vs. auto-denied, per role:

- Tester and regression agent: `--permission-mode dontAsk` + an explicit `--allowedTools` list
  (`consumer_permission_flags` in `harness/session.py`; `CONSUMER_PERMISSION_FLAGS` in
  `providers.sh` is the bash drivers' copy): `mcp__dw__*`, the dw skills, `gh issue`, file
  tools for the suite files and `qa-bible.md`, and a few read-only shell helpers. No `ssh`, `curl`,
  `python` or `node` (bar the fixed contract, dw setup and web-UI runners, below), or `git` writes (the drivers commit suite edits themselves), and no other `gh`
  subcommand — a bare `gh *` let a consumer read the source through `gh api .../contents` or
  `gh repo clone`. `--disallowedTools` denies `delete_model` and `update_diffusers` outright
  (server-wide, used by no case); the other destructive dw tools are exercised by suite cases
  and stay on the prompts. This is what makes
  consumer-only isolation enforced rather than honor-system. `Write`/`Edit` are allowed only on
  the suite files, `contract/cases/*.json`, `regression-perf/**`, `qa-bible.md` and `/tmp`; the remaining gap is that
  `Read` isn't path-scoped, which the role prompts cover. If a cycle shows a
  denial in `logs/tester.log` for something the role legitimately needs, widen the list there,
  deliberately, rather than reaching for the bypass flag.
- Implementer: `--permission-mode auto`. Its shell surface (`git`, `gh`, `ssh lem`, `pytest`,
  `uv`, …) can't be enumerated without breaking a cycle the first time it needs something new,
  so the auto-mode classifier approves routine work and denies destructive or exfiltrating
  actions. The classifier's picture of the environment (trusted repo, `lem`, what "routine"
  means here) is `agent-settings/implementer.json`, passed via `--settings`; it used to be
  inherited from user settings and described a different checkout.
- Feature lead, design and decompose: `--permission-mode dontAsk` +
  `lead_design()` in `harness/passes/flags.py` (the live loop; `LEAD_DESIGN_PERMISSION_FLAGS` in
  `providers.sh` is `run-loop.sh`'s copy) — read-only against the source
  (`Read`/`Grep`/`Glob`, read-only `git`), read-only `dw` calls, `gh issue`
  `view`/`list`/`create`/`comment`/`edit`/`close`, `WebFetch`,
  `Write` under /tmp only, and one `gh api` PATCH form for the plan comment. It loads no settings
  file ("Settings files and path rules", below). A
  third isolation shape: it sees source, like the implementer, but can never change it.
  Its build and close-out sessions run with the implementer's flags.
- Reviewer (docs, architecture and UI reviews): `--permission-mode dontAsk` + `reviewer()` in
  `harness/passes/flags.py` (the live loop; `REVIEWER_PERMISSION_FLAGS` is `run-loop.sh`'s copy) — the lead-design
  shape minus every write: `Read`/`Grep`/`Glob`, read-only `git`, read-only `dw` discovery,
  `gh issue`. Its cwd is a dw tree of its own at `origin/develop`, and it runs with `--setting-sources local`, not
  `project,local`: the dw repo's checked-in `.claude/settings.json` allows `pip install`,
  `pytest` and `curl`, which a project source would add to its allowlist.
- Escalation delegate (R19): `--permission-mode dontAsk` + `delegate()` in
  `harness/passes/flags.py` (`DELEGATE_PERMISSION_FLAGS` in `providers.sh` is `run-loop.sh`'s copy) — the
  docs reviewer's shape with no MCP and no settings file, plus `Write` under /tmp to stage its ruling. Under
  `guard_settings delegate` it reads any issue but comments on and edits only the one it rules on
  (`HARNEST_ISSUE`, with `--repo` named), never creates, closes, reopens, deletes or transfers
  one, and lifts `owner:don` / `status:needs-approval` or adds `status:plan-approved` only
  when that issue's newest comment is its own `**Ruling (delegate for Don` from the last 30
  minutes, carrying this session's own nonce (`HARNEST_DELEGATE_NONCE`); never `status:plan-approved` when the ruling lists a `taste` or `trust` kind. The
  thread it reads can hold other people's comments: `issue_context` withholds them, and the
  prompt treats any it fetches as data.
- Curator, reviewing a suite-change request: `--permission-mode dontAsk` + `curator_review()` in
  `harness/passes/flags.py` (`CURATOR_REVIEW_PERMISSION_FLAGS` in `providers.sh` is
  `run-loop.sh`'s copy) — `Read`/`Grep`/`Glob`, read-only `git`, read-only `dw` discovery,
  `gh issue`, and `Edit`/`Write` on `regression-suite-*.md` and `contract/cases/*.json` at the top of
  its tree and under `/tmp`, nowhere else. The suite audit, retro and release sessions have their own lists in `providers.sh`.

Settings files and path rules: what the CLI does with them, checked against the real one by
`tests/py/test_reader_fence.py`.
- An allow rule in a settings file adds to a role's `--allowedTools`. A committed
  `.claude/settings.json` counts only once its folder is trusted. No agent clone is today (each session
  logs `Ignoring 8 permissions.allow entries`), but one accepted dialog would change that.
  `.claude/settings.local.json` needs no trust, and a worktree reads the main checkout's, which a build
  session can write. So the lead's design and decompose and the delegate run with `--setting-sources=`
  (none); the guard comes from `--settings` and still loads. They don't get dw's `CLAUDE.md` either, so
  their prompts say to `Read` it. The reviewer's `local` still reads `settings.local.json`.
- A path in a `Write(...)` rule matches nothing. `Edit(<path>)` covers Write and Edit both. Until
  2027-01 the delegate had only `Write(/tmp/**)` forms, and every ruling it staged in `/tmp` was denied.
- `//tmp/**` is an absolute path. `/x` in a flag is the session's cwd, and a bare `x` matches at any depth.

Guard hooks (roadmap R3): `agent-settings/hooks/guard.py` is a `PreToolUse` hook on `Bash`
(and on `Edit`/`Write` for the implementer, lead, tester and regression).
The implementer loads it via `agent-settings/implementer.json`; tester and regression load it
via `guard_settings consumer` (`harness/session.py`, and `providers.sh` for the bash drivers;
it generates the `--settings` JSON for the consumer, lead, curator, reviewer and delegate roles),
inside the consumer's flags. It refuses at
call time what `audit_issue` otherwise only finds afterwards (the main rules; its docstring lists
them all by role):
- `completed` closes and `status:verified` from the implementer;
- lifting a `owner:don`/`needs-approval` park;
- pushes to `master`, force and mirror pushes, and deleting a branch on the remote, from any role, whatever git options precede `push` (`--no-pager`,
  `--git-dir=…`, `-c k=v`, …: every global option is skipped to find the subcommand), and through
  a git alias (resolved in the checkout; `-c alias.*` is refused outright);
- a `gh` flag before the subcommand, other than `-R`/`--repo` and `--hostname` (`gh issue --add-label x edit
  7`): gh accepts it, and it hides the subcommand from every rule. The repo flag is read where it stands, and may be given once;
- a redirection anywhere but at the end of a `gh` or `git` command (`gh pr >x merge 7`), and a `gh`
  subcommand that is not a plain word (empty, `-`, or a variable): the shell and gh skip these, and the
  rules would read them as the subcommand or as a flag's value. gh's aliases (`new`, `ls`) are read as what they name;
- stacking `owner:*` labels (the curator is exempt, and an issue with no owner may get its first);
- labels that are Don's or the driver's to add: `status:plan-approved` (bar the delegate, above),
  `release`, `release-blocker`, `bench-approved`, `arch-approved`, `arch-review`, and `security`
  on an issue, since a security finding goes in a private advisory;
- `ui-review` added by anyone but the lead's design and decompose, or removed by anyone but the UI
  review; the body of a ticket that carries it rewritten by any other role (it names the check the
  change is judged by); a UI review editing or closing any ticket but its own (`HARNEST_ISSUE`); and
  one closing its ticket when the driver found that the tester has to see it (`HARNEST_UI_CLOSE`, set
  by the reviewer pass; [ticket-protocol.md](ticket-protocol.md) says when); and the driver's
  `harnest:ui-review` marker in any agent's text;
- a consumer verifying in a session with no `mcp__dw__*` call. A tester handoff session may
  close as `completed` without one, since it applies a harness-side edit with nothing to verify
  (`HARNEST_SESSION_KIND`, set by the driver). It still can't add `status:verified`;
- in a tester bench replay (`HARNEST_BENCH_DENY`), a `run_workflow` matching a pattern
  `bench/tester-deny.tsv` lists for the session's server, a `save_workflow` of one, or any
  `rerun_job` there: a replay
  runs an old commit without the server's later guards (harnest#438). The consumer's hook
  matcher includes `mcp__.*__(run_workflow|rerun_job|save_workflow)` for this; outside a replay those calls pass;
- `git … --output=<file>` from any role but the implementer: the read-only roles' lists take
  `git diff *`, which would write any file with it;
- `status:verified` from the reviewer, which closes as `completed` without an MCP call
  and marks it `status:reviewed` instead.
- a consumer's shell redirect that can write, unless its target is `/dev/null` or a literal absolute
  path under `/tmp` (outside this harness checkout and the session tree). The add-only rules read only `Edit` and
  `Write`, while the allowlist's path rules for those two also cover a redirect's target, so without
  this a redirect could go round them into the suite files, `contract/cases`, `regression-perf/` or
  `qa-bible.md`. Quoted text handed to a shell, `eval` or `trap` is not read; the consumer allowlist runs none of
  them. The line is read as zsh, the agents' shell, reads it, not as bash 3.2 does.
  A variable, `~`, glob or relative path as the target is refused, and so is a line holding a `>`, quoted
  or not, that is not all plain forms: words, simple quotes, `$NAME`, a `"$(cat <<'EOF' … EOF)"` body, pipes,
  `&&` and `;`, but no comment, group or nested substitution (`REDIRECT_TOKEN` in `guard.py`).

Reply size (harnest#422): `guard_settings consumer` also installs
`agent-settings/hooks/reply_size.py`, a `PostToolUse` hook on `mcp__.*`. It hands the agent one
line of context after each MCP reply, `harness: <tool> reply as delivered: N chars, M bytes
(UTF-8 text)`, which is the size of the reply's text blocks. A consumer's shell can't measure a
reply that arrives inline, and a size case (S-F015) needs the measured figure, not an estimate.
It only measures: it never blocks, and it stays silent on input it can't read.

What it does not cover: a command the hook never sees whole. That means a script the agent
writes and then runs, a `bash -c` string (its obfuscation detectors don't read inside it; for
the implementer and lead, one holding `gh` or `git push` is refused), and a line hidden from its
lexers by a `#` comment or quoting it misreads (harnest#141, the hidden-script class). The consumer roles are held there by their tool allowlists instead:
`Write`/`Edit` are allow-only on the suite files, `contract/cases/*.json`, `regression-perf/**`,
`qa-bible.md` and `/tmp/**`, so a consumer can write a file under `/tmp`, but its `Bash`
allowlist runs no file it wrote, and `dontAsk` denies the rest. The files it writes that
something reads are data for a fixed runner, which executes no code from them:
- a `/tmp/dw-ui-*.json` spec for the web-UI runner (`Bash(node
  $HARNEST_ROOT/tools/ui-check/ui-check.mjs /tmp/dw-ui-*.json)`, Task 8b; components.md,
  `ui-check`). The guard refuses every other `node`, `npx` or `npm` and any write under
  `tools/ui-check`.
- a `/tmp/dw-setup-<case>.json` spec for the dw setup runner (harnest#458; `Bash(python3
  $HARNEST_ROOT/tools/dw-setup/dw-setup.py /tmp/dw-setup-*.json)`). It sends the spec over the
  tester's one ssh key to a dw host, where the key's forced command, a root-owned copy of
  `tools/dw-setup/remote.py`, runs `dw setup` under a throwaway `HOME`. A spec is data only:
  seed files under that `HOME`, `dw setup` flags from a fixed list, and a `stat` inside the
  checkout. The guard allows that one line to the tester only, with the spec a regular file in
  `/tmp` that the session's own user wrote, and refuses any write under `tools/dw-setup` (agent-users.md, step 13).
- a draft script case, `/tmp/dw-contract/<ID>.json`, for the contract runner (R6; `Bash(python3
  $HARNEST_ROOT/contract/run.py --cases-dir /tmp/dw-contract *)`), which the tester runs once
  before it copies the case to `contract/cases/<ID>.json` beside the prose case. The runner is
  an MCP client and nothing else: it reads the session's own token from the MCP config file the
  driver names in `HARNEST_MCP_CONFIG` (never the command line), calls only the server at
  `DW_URL`, never sends a step that calls a tool the consumer is denied (`delete_model`,
  `update_diffusers`), and cancels a job a refusal step was handed. So a draft reaches nothing
  the tester's own MCP calls could not. The guard allows that one line to the tester only
  (`HARNEST_ROLE`), the drafts a regular file in a real `/tmp/dw-contract` (which the loop
  opens to every session user at start, mode 1777) that the session's own user wrote, and refuses every
  other `python` word on a consumer line. Under `contract/` it lets the tester write only
  `contract/cases/<ID>.json`, and only a case the add-only baseline does not hold (the
  session tree's `HARNEST_SESSION_BASE`, else `HEAD`): a committed case is never changed by a
  session. It also refuses a `runner: script` line added to a committed suite case (graduating
  one is Don's, contract/README.md) or to a `pending:` case. The regression agent writes no
  contract case, and the implementer and lead touch nothing under the harness's `contract/`
  (no `Edit`/`Write`, no `Bash` line naming it): their settings run the guard on `Edit` and
  `Write` too. The driver commits `contract/cases` with the suite files (`suite_commit_paths`,
  `suite_tree.DEFAULT_PATHS`), under the same removed-lines audit.

It also gates the implementer's hand-off. The tree must be clean, `ruff` must pass on the
changed files, the UI's `npm run check`/`lint`/`test` must pass when `ui/` changed (about
15 s; absolute, since CI now holds `develop` to them), and no test may fail that passed on `HARNEST_BASE_COMMIT` (origin/develop
when the session began, set by the driver). The gate is relative because
`develop` isn't always green. When `ui/` changed it also builds the UI and runs its
Playwright e2e (harnest#298), relative too: a test failing on HEAD and not on the base is
refused. HEAD runs first, and the base (in a worktree) only when HEAD fails something, its
failures then kept per base commit in `.git` (`harnest-base-e2e-<base>`); a green run is one
build and about 5 minutes of e2e. A base that can't run e2e at all (no Chromium, no report)
skips it; a HEAD that can't where the base could is refused. The implementer's hook timeout
is 1800 s for it, so the gate does not time out mid-run. The fixture server's fixed port (8971) means two hand-offs on one box
take turns on `/tmp/harnest-dw-e2e.lock` (`HARNEST_E2E_LOCK`), and one that waits over 300 s is refused, to be
retried. The result is stamped per tree in the worktree's git dir, and a stamp counts for any base
the stamped one descends from. The base's pytest and e2e failures are kept per base commit in the
checkout's common git dir (`git rev-parse --git-common-dir`), so its worktrees share one base run.
The same gate runs on a push to `develop` (R17 1b). What is gated: `git push <remote> <src>:develop`
in any spelling of the destination (`develop`, `refs/heads/develop`, `git -C <dir>`); a bare
`git push [<remote>]` or `git push <remote> HEAD` from a checkout on `develop`; and any push with
no `:dst` whose real destination is `develop`: the guard resolves `@{push}` (`git push`,
`git push <remote>`, `git push <remote> HEAD`) or `<branch>@{push}` (`git push <remote> <branch>`)
in the push's checkout, so a branch whose upstream or pushRemote is `develop` under
`push.default=upstream`/`tracking` is gated whatever its name. A git alias is resolved first
(`git config --get alias.<sub>` in the checkout, for a subcommand that isn't built in, chains
too), and its expansion is judged as the push it is. Git global options before `push` never hide
it: every one is skipped to find the subcommand, for every role. It gates the commit being pushed (in a temporary worktree when it
isn't HEAD) against `develop`'s tip on the remote, read with `git ls-remote` of
`HARNEST_DEVELOP_REMOTE`, run from `/` with no global or system git config
(`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`), so no `url.*.insteadOf` can point it at
another repository. The driver sets that URL from the ticket repo (`TICKET_REPO`, else the target
profile's `ticket_repo`: `https://github.com/<repo>.git`, public), or from Don's own
`HARNEST_DEVELOP_REMOTE`, never from a checkout's config, and never from the checkout's
`origin/develop`, which the session could move; with no ticket repo it sets none. A failure
already on `develop` is not this session's. A denial says nothing landed. A push
that already passed makes the later hand-off label free; a stamp counts for a newer base only when
the commit contains that base. A push that does not contain the base (not a fast-forward) is
refused ("fetch, merge origin/develop, and push again"; the message says "develop's tip", or "the
gate's base" under the fallback below) and stamps nothing: config can force a non-fast-forward, so
it is never left to git. When `HARNEST_DEVELOP_REMOTE` is unset or `ls-remote` fails the push gate
falls back to `HARNEST_BASE_COMMIT` and says so on stderr.

Code slots gate their pushes one at a time (`push_lock`, 2026-12-13): an flock in the checkout's
common git dir, which every code tree shares, held for the gate. The push itself runs after the hook
exits, so a passing gate hands the turn to a detached holder that keeps it until `develop`'s tip on
the remote is the pushed commit, or `HARNEST_PUSH_HOLD_SECS` (90) pass; the next slot then gates
against the tip that push made, instead of losing the race to a push that landed while its gate ran.
A refused gate lets go at once. A slot waits at most 900 s for its turn (inside the hook's 1800 s),
then is refused with "push again in a few minutes"; that is not counted as a refused push.

Every role: no `-c alias.*` or `--config-env alias.*` on any git command line, and no shell alias
(`!…`) whose text runs `git … push`.

Every role, for gh (harnest#453): no `gh alias set/import/delete` and no `gh label` write, and no gh
command whose first word is not a gh built-in (`GH_BUILTINS` in `guard.py`). gh runs a built-in
before an alias or extension of the same name, so an alias or extension written straight into gh's
config or data dir can only run under a new name, and that name is refused. `gh extension` is
allowed only as `list` or `search`. No shell line names `~/.config/gh` or `~/.local/share/gh` or
assigns `GH_CONFIG_DIR`, no gh line changes `HOME`, `XDG_CONFIG_HOME` or `XDG_DATA_HOME`, and no
Edit/Write goes into those dirs. The path and variable rules match names only. A role that runs
as Don (any role at `AGENT_USERS=0`, a code role at `consumer`) can still write files he owns, such as the bench
ledgers.

What the implementer's push refuses outright, before the gate (a push reached through an alias
included):
- a push to `develop` (or a bare/`HEAD` one that follows the current branch) with anything else on
  its line, since the hook sees the line before any of it runs and a `git merge`, `commit`,
  `reset`, `checkout` or `cd` before it would change what is pushed ("run the push as its own
  command");
- `git push --all`/`--branches` and glob refspecs;
- any git global option before `push` except `-C <dir>`, `--no-pager`, `-P`/`-p`/`--paginate`,
  `--literal-pathspecs`, `--no-literal-pathspecs`, `--glob-pathspecs`, `--noglob-pathspecs`,
  `--icase-pathspecs`, `--no-optional-locks` and `--no-replace-objects` (an allowlist: `-c`,
  `--config-env`, `--git-dir`, `--work-tree`, `--namespace`, `--exec-path`, `--bare`, … are refused);
- any environment change on the push's line: an assignment in command position (`HOME=… git
  push`, `XDG_CONFIG_HOME=…`, `GIT_DIR=…`, a line of only `X=y;`), `env` with an assignment or
  option (`env -i`, `env -u HOME`), or `export`/`declare`/`typeset`/`readonly`/`local`/`unset`.
  These change which repository, config or transport git uses while the gate reads the hook's.
  A quoted argument (`git commit -m "HOME=x"`) is not an assignment;
- a git shell alias (`!…`) of any kind ("run the command directly"), and an environment change
  on a line running a git subcommand that isn't built in (an alias can come from `GIT_CONFIG_*`);
- a push from a checkout whose effective config (every level, `git config --get-regexp`) has a
  `remote.*.push`, `remote.*.pushurl`, `remote.*.mirror`, `url.*.pushInsteadOf` or
  `url.*.insteadOf`, naming the key. A host whose `~/.gitconfig` carries such a rewrite refuses
  every implementer push until Don removes it.
And the implementer may not write (`git config k v`, `--add`, `--replace-all`, `set`,
`--rename-section`, any scope) `remote.*`, `url.*`, `push.*`, `alias.*` or
`branch.*.pushRemote|remote|merge`; reads, `--unset` and `--remove-section` pass.

The fence's limits. The guard is a pre-tool hook that parses a line before it runs: a fence
against mistakes and ordinary git habits, not a security boundary. A session that sets out to
push past it still can, by:
- editing `.git/config` or a file it includes directly (Edit, or a shell write): nothing protects
  the file, and only the push-time config check catches the redirect keys it lists, not
  `push.default` or `branch.*.merge` (though the `@{push}` resolution above now follows those to the
  real destination; an alias written there is still resolved at its use);
- a script it writes and then runs, which the hook sees as the script's name;
- `git config --edit`, or `core.editor`/`sequence.editor` running a program of its choosing;
- `~/.ssh/config` host aliasing, which can point `github.com` at another server for an SSH remote
  (ls-remote reads https, the push follows SSH);
- a `cd` earlier on the line to an unrelated clone whose config redirects a push of another branch
  (the config check reads the checkout the hook sees; worktrees share `SOURCE_DIR`'s config, so
  they are covered);
- and under the rollback bash loop (`run-loop.sh`), which never sets `HARNEST_DEVELOP_REMOTE`, the
  push gate falls back to `HARNEST_BASE_COMMIT`.
Hard enforcement is R18's: sessions run as separate OS users (`AGENT_USERS`,
[agent-users.md](agent-users.md)). The default is `0` in a working clone and
`consumer` when the loop starts from `AGENT_ROOT`'s checkout; `all` moves the code roles too. From
`consumer` up, the tester cannot
read the dw source or ssh anywhere, bar its one runner key, which runs only the dw setup runner
(agent-users.md, step 13). At `all`, a code session reaches a server as `harnest-agent`, which
cannot write the checkout, restart `dw-serve` or signal Don's processes; and no
session that runs as an agent user can read Don's home or the loop's `.env`. Agents still hold a credential that can push `develop`;
removing it is R18's phase 2 (`HARNESS-ROADMAP.md`). A tester's suite tree is its to write, so Don's
git there never trusts it. Every git call is pinned to the gitdir that harnest's own metadata
names, with fsmonitor and hooks off and without descending into nested repos. A tree holding a
nested `.git` is not landed. Renumbering reads the commit and writes without following links
(`harness/suite_tree.py`, `harness/gitops.py`; [agent-users.md](agent-users.md), step 12).
`HARNEST_HOOKS` (exported by `providers.sh`, and by `harness/session.py` for the Python drivers) is how the settings files find the script.
The role prompts' cores carry each guard rule as one line under "Enforced by the harness".
`arch_gate` also refuses a hand-off or a push of `develop` whose own commits touch dw's hot zone or, while `docs/stabilization/FREEZE` is on dw's `develop`, add a new surface file without `arch-approved` or worsen a
`scripts/arch_metrics.py` or UI (`ui/scripts/arch-metrics.mjs`) metric (`lib/arch_ratchet.py`, fails closed; off outside the freeze), and a `gh pr merge` into `develop` while any of these is on; only Don's `arch-approved` with a matching `baseline.json` raise waives a rise.

Two deploy paths, and the hand-off must say which one a fix needs (`deploy: server` or `deploy: plugin`). No agent session deploys, on any server (R17): the guard refuses *running* `deploy.sh` (in command position, after `bash`/`sh`/`zsh`/`exec`/`source`/`.`/`env`/`nohup`/`command`/`sudo`, inside a `sh -c`/`bash -c`/`su -c`/`eval` string, anywhere in an ssh remote command, in a `NAME=value` such as `GIT_SSH_COMMAND`, a git alias or `-c` value, or any text piped to a shell or `xargs`) and `scripts/testbed.sh update|start|restart|stop`, and restarting `dw-serve` by another name (`systemctl restart|start|stop dw-serve`, `launchctl kickstart|bootout … dw`, `kill`/`pkill`/`killall` with `dw.serve` on the line, locally or over ssh), for every role, tester included, on every target. Reading, editing, diffing, staging or grepping `deploy.sh` is allowed, and only through `cat`, `head`, `tail`, `wc`, `grep` (not `-r`/`-R`/`--pre`), `git add|diff|log|show|commit|status|blame`, `shellcheck`, Edit/Write, and exactly `bash|sh|zsh -n <path>`, the syntax check. The path must be a plain argument, not an option's value (`-f deploy.sh`, `--opt=…/deploy.sh`; `--` and a `-20` count are not options). Any other command naming it is refused, since it may run it (`sed` `e`, `sort --compress-program`, `rg --pre`, `awk` `system()`). A line that names it is refused outright when any segment writes a file (`>`, `>>`, `&>`, `>|`, `2>`, `<>`; a `>&1` duplication is fine), so an edit is an Edit/Write and never a shell write, or when another segment, past `sudo`/`env`/`nice`/`timeout`/`busybox`/`ssh <host>`, is a shell, an interpreter (`python*`, `node`, `perl`, `ruby`, `php`, `lua`, `osascript`), `xargs`, `parallel`, `source`, `.`, `eval` or `tee` (`runs_deploy` and `deploy_line_runs` in `guard.py`). Only a message's inline text (`git commit -m`, `gh issue|pr --body/--title`, `gh api -f body=`) may name `deploy.sh` in a `gh` command. This is name matching: an agent that copies the script under another name defeats it, which is why R18 adds an OS-level boundary. The driver deploys `develop` between GPU sessions. Server code → the driver runs
`ssh lem '~/diffusers-workflow/scripts/deploy.sh develop'` (in the dw repo: fetch, ff-only pull,
reinstall if `pyproject.toml` changed, wait for a running job, restart via the `dw-serve`
systemd user unit if installed else its `screen` session, poll health — the one call that
replaced ~40 hand-rolled ssh turns per issue and eleven `kill -9`s of the server), tool schemas
refresh automatically; plugin/skill changes → merge to `develop` and push, no restart (the
tester's plugin tree follows `origin/develop`). The driver also reads what each server is running
(`deployed_head`, one ssh; at every housekeeping poll, or each cycle in `run-loop.sh`) and puts it, plus the issue's title/labels/body/latest comments
(`issue_context`, capped), into every per-issue session prompt so neither role spends its first
turns on `gh issue view`. `issue_context` withholds comments by any login other than
`TICKET_OWNER` (a one-line stub instead): the repo is public, `park_external` only vets
who *filed* an issue, and the implementer that reads the prompt runs in auto mode with push
and ssh; every agent posts as `TICKET_OWNER`, so nothing the loop wrote is lost. The role
prompts say the same of comments met via `gh`. The tester must be told what it is actually verifying against
(`DEPLOYED_HEAD`), so the live loop holds a verify until its server runs the fix
(`harness/deploy_policy.py`). `run-loop.sh` refreshes `DEPLOYED_HEAD` between its implementer and
tester passes instead, and its `check_target_on_develop` logs a warning and redeploys `develop` itself (`deploy_target`; `DEPLOY_ON_MISMATCH=0`
to only warn) if the server isn't on `origin/develop` at that point —
the implementer merges every fix into `develop` and the driver deploys `develop` ("Fix" in `agents/implementer/fix.md`, "You never deploy" in the core)
because lem can only be on one commit and several fixes land between deploys; on 2026-09-21
three branch-only deploys (then done by sessions) were wiped by a fourth session's `develop` deploy and had to be
merged by hand before the tester ran. Both are driver-side (one `ls-remote`, the same ssh) —
the tester still reaches lem only over MCP.

Bounce escalation: `handoff_count` (labeled events for `status:fixed-pending-verify` on the
issue's timeline since it was last reopened or handed back by Don (`owner:don` removed), so
earlier hand-offs don't count; a regression is a new issue and starts at zero) is how many fixes the tester has sent back. At `IMPLEMENTER_ESCALATE_AFTER`
(default 2) the issue's next implementer session runs on `IMPLEMENTER_ESCALATE_MODEL`/`IMPLEMENTER_ESCALATE_PROVIDER` (default the tester's)
with a prompt note that the bounce comments are now the spec; at `IMPLEMENTER_PARK_AFTER`
(default 4) the driver parks it `owner:don` + `status:needs-approval` with a comment instead
of launching another session. Two, not one, because a first bounce is usually a spec gap
the bounce comment closes (#265's second round on sonnet cost $0.71 against $4.65 for the
first, and verified); 0 disables either.
