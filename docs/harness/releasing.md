# Releasing

`run-release.sh <version> <stage>` cuts a diffusers-workflow release (roadmap R14). You
run each stage. The script records each result on the release issue as a marker keyed to
the exact `origin/develop` commit, so a stage can be rerun or resumed. `cut` refuses until
every gate has passed, been accepted, or been carried forward on the commit it merges.
Each marker carries an HMAC under a key on this machine (`lib/release_mac.py`, made 0600 on
first use), because every agent posts as your login: a marker without a valid one is
ignored, and without the key no gate has passed. Back the key up if a release is open:
losing it means rerunning or re-accepting that release's gates. Every marker posted is also
written to `release-ledger.jsonl` beside the key, and a read that finds one gone from the
issue (a deleted or edited comment) stops the stage. The helper refuses to sign inside a
driver's agent session (`HARNEST_ROLE` or `HARNEST_SESSION_KIND` set), and `guard.py` refuses
any agent command naming the key, the ledger or the helper.

Run it in the loop's checkout (`/Users/Shared/harnest/harnest`): the driver lock and stop flags it
reads are that checkout's `logs/`, and there it takes the loop's `AGENT_USERS`
([agent-users.md](agent-users.md), section 14).

```sh
./run-release.sh 0.5.0 freeze      # opens "Release 0.5.0": the loop now moves only release-blockers
./run-release.sh 0.5.0 check       # nothing in flight, lem on develop, master merges cleanly
./run-release.sh 0.5.0 review      # four read-only area reviews; blockers become release-blocker issues
./run-release.sh 0.5.0 notes       # drafts the notes onto release/0.5.0-notes for you to edit and merge
scripts/loop.zsh stop               # every server; returns once the loop has exited, then:
./run-release.sh 0.5.0 gates       # CI + CodeQL, preflight in a worktree, regression (preflight: smoke, security)
./run-release.sh 0.5.0 status      # what passed on which commit
./run-release.sh 0.5.0 accept regression "filed #470-#472, all suite drift"
./run-release.sh 0.5.0 accept check --waive 474,497 "stage 1 ships alone; v2 in 0.6"
./run-release.sh 0.5.0 cut --next 0.6.0-alpha.1   # PR, CI, merge, tag, notes, reopen develop, close the freeze
```

- **Gates are per commit, and some carry.** A fix after the gates moves `develop`, and
  `cut` then wants the gates again on the new commit. `status`, `gates` and `cut` first
  carry a gate forward when every commit since its last pass is one it may cross:
  - the release notes (a commit touching only `docs/RELEASING.md`), for review,
    security and regression;
  - a closed, verified (or reviewed) `release-blocker`'s fix (`type(scope): #N`), for review and
    security only. Regression never carries across code.

  The carried marker lists the commits. ci and preflight always rerun, and so does
  check, since the board moves without develop moving. Anything else takes
  `accept <gate> <why>`: you took an earlier run as good enough.
- **Waive a known problem once.** `accept check --waive <n>,... <why>` records a waiver
  for each issue, and every later `check` drops those issues' problems, so a known,
  accepted problem (a feature shipping one stage early) doesn't fail check on each new
  commit. `status` lists the waivers.
- **lem follows develop.** When lem is behind `origin/develop` (merging the notes moves
  it), `check` and the regression gate deploy develop themselves if no loop holds the
  driver lock. A running loop deploys only when a waiting verify needs a newer commit, so
  with it up, `check` can fail because lem is behind.
- **The gates hold lem.** `gates` takes the driver lock for its whole run, so a loop
  started mid-gate waits instead of redeploying lem. The regression driver
  (`harness.drivers.regression`, or `run-regression.sh` at `AGENT_USERS=0`) runs under
  the lock (`HARNEST_HELD_LOCK` names the holder it may run under). During a freeze the
  curator holds suite-change requests, and `cut` removes any `stop-after-cycle*` flag
  left behind.
- **The freeze doesn't hide merged work.** `check` fails on any open issue develop
  carries commits for (`type(scope): #N` subjects in `master..develop`), whatever its
  labels say, and on a held fix awaiting verification. Let it finish, label it
  `release-blocker` so the loop moves it, or withdraw it in a commit whose subject says
  "withdraw" or "revert" and names `#N`. `notes` gets the same list, plus merged PRs.
- **Stale suite text doesn't block.** A regression agent that finds a case failing only
  because a verified or `breaking-change` issue changed the behaviour on purpose files
  a harness `suite` request, not a ticket. The gate counts tickets, and lists those
  requests separately for the curator. A consumer on the Mac may file that one kind of
  request too (`HARNEST_HARNESS_REPO`, default `dkackman/harnest`, names where). On
  0.5.0, 9 of the 12 tickets the gate filed were suite drift.
- **Real models run on this machine, twice.** dw's `scripts/preflight.sh` (the
  preflight gate) and `scripts/release.sh` (inside `cut`) both run `pytest -m
  integration`: SD 1.5 and mms-tts on the Mac's MPS, from the HF cache. release.sh
  refuses without an accelerator. `gates` refuses only while a loop holds lem, and `cut`
  checks for none: stop the whole loop before both, since its code sessions run on this
  Mac too. The
  release PR's checks, which `cut` waits on, include a Playwright e2e job that runs only
  on PRs into `master`.
- **Security findings stay off the public tracker.** The review files each one as a
  private draft security advisory, and the release issue gets only their count. `cut`
  refuses while one is a blocker, unless you `accept security`.
- **Tested offline:** `freeze`, `check`, `accept` and waivers, carrying, `status`, the
  gates' lock and `cut`'s refusal, plus the marker, findings and notes logic.
- **Run for real:** 0.5.0 (2026-09-27) went from freeze to published tag with this
  script. Waivers and carrying came after it, from what it cost (roadmap R14).

| Variable | Default | Controls |
|---|---|---|
| `RELEASE_TREE` | `~/src/dkackman/dw-agent-release`; `AGENT_ROOT/tools/dw-agent-release` at `AGENT_USERS=all` | the detached worktree the review and preflight run in |
| `RELEASE_PYTHON` | `python3.14` when there is one, else `python3` | at `AGENT_USERS=all`: what makes the venv of the release's own clone, the first time ([agent-users.md](agent-users.md), section 14) |
| `RELEASE_MODEL` / `RELEASE_PROVIDER` | the tester's | the review and notes sessions |
| `RELEASE_EFFORT` | `EFFORT` | their `--effort` |
| `RELEASE_REVIEW_BUDGET_USD` | `8` | per review area (four areas) |
| `RELEASE_NOTES_BUDGET_USD` | `3` | the notes session |
| `RELEASE_REGRESSION_LEVELS` | `preflight` | the levels or sets (`[suite.sets]` in the profile) the regression gate runs; `preflight` is smoke then security. `complete` is left to rotation: `security complete` is the pre-2026-12-13 gate |
| `RELEASE_FORCE` | `0` | `1` reruns a gate or review area that already passed on this commit |
| `RELEASE_KEY_FILE` | `~/.config/harnest/release.key` | the key the gate and waiver markers are signed with; no agent role may read under `~/.config/harnest/` |
