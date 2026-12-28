# Curation, retro, digest and contract cases

These are standalone, read-only drivers. Each one proposes changes and never applies
them. Harness proposals go to a human. Suite proposals get a ruling from the curator's
review session in the loop (below), which escalates judgment calls to a human.

Started in the loop's checkout without an `AGENT_USERS`, `run-curate.sh`, `run-retro.sh` and
`run-digest.sh` take the running loop's.

- **`run-curate.sh [level]`** runs one Opus session per regression level. It reads the
  suite, its perf history and what recent runs cost per chunk, then files one issue on this
  repo (`suite` + `status:needs-approval`) of proposed moves, merges, contradictions, stale references and retirements
  against a per-level budget. A level is skipped for 7 days after a run, or while its last
  curation issue is still open.
  The first run (harnest#2, applied 2026-09-23) moved 40 cases from smoke to complete,
  leaving smoke at 56 cases against a 30 min / $13 budget. The first measured run after
  it (61 cases, 2026-09-23) took 61 min and $14.53, so smoke's budget is now 65 min / $16.
- **Curator review** (`harness/passes/curator.py`, on the tester's model). One session
  per open `suite` request on this repo, from any agent or from an audit.
  - It applies what the record settles: a stale reference, an expectation that a
    verified or `breaking-change` issue changed on purpose, or a `pending:` case brought
    in line with the plan you approved (with every other `pending:` case of that stage).
  - It denies an edit that would make a failing case pass with no such record.
  - It escalates judgment calls to you with `owner:don`: moves, merges, audit retirements,
    the security suite beyond a stale reference, and anything touching more than 3 cases
    (bar the pending-case kinds), each with its kind. It rules on duplicate requests
    together first, so one question reaches you, not three. The escalation delegate sees an
    escalation before you do ([ticket-protocol.md](ticket-protocol.md)).

  Its rulings appear in `run-digest.sh`'s output; reverse one by reopening it with a
  comment.
- **`run-retro.sh`** reads the logs since the last retro and files up to three evidenced
  proposals on this repo, labeled `harness` + `status:needs-approval`. The logs cover
  cost per role, denials, guard refusals, audit warnings, bounces and bench results.
  `RETRO_EVIDENCE_ONLY=1` prints the evidence without running a session.
  It also posts one `retro-outcome:` comment on each applied proposal closed 5 to 60 days ago,
  saying whether it helped.
  The first (harnest#3, applied) added a "Your shell" section to the tester and regression
  prompts, naming the tool to use for each pattern the fence denies.
- **`run-digest.sh`** writes one line per `owner:don` issue: the ask, a recommendation and
  the command that carries it out, plus the median days parked, and says when a replay
  bench no longer measures the prompt or model that runs now (`harness/bench_status.py`,
  harnest#434). It writes `logs/digest.md`; `DIGEST_ISSUE=N` also posts it on issue N.
- **`contract/run.py`** runs mechanical cases as a plain MCP client, with no LLM.
  The regression drivers use it for any suite case marked `runner: script`. The tester may
  add a case as a script case, after running its JSON once. See
  [`contract/README.md`](../../contract/README.md).
