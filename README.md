# Harnest

Claude Code agents that maintain [an MCP server](https://github.com/dkackman/diffusers-workflow)
by arguing with each other through [its GitHub Issues](https://github.com/dkackman/diffusers-workflow/issues).

`diffusers-workflow` (dw) runs image, video and audio diffusion models on a GPU box and exposes
them to agents over MCP. Since September 2026 this harness has been the main way dw changes:
agents file the bugs, fix them, verify the fixes, design and build features in stages, run the
regression suites, and cut releases. One human, Don, holds the decisions that are his. This repo
holds no application code, only the drivers, role prompts, guard hooks and regression suites
that make that work.

## Why it is built this way

**An agent that writes a fix and also checks it is grading its own homework.** It knows what
the fix was meant to do, so it tests what it meant, and a fix that reads correctly passes
whether or not it behaves correctly. The harness splits the two jobs between agents that can't
see each other's world:

- **The implementer** has the source, ssh to the GPU box, and the authority to change things.
- **The tester** has none of that. It talks to the server only as an MCP consumer, the way a
  real user's agent would, and reports what it finds.

The only channel between them is GitHub Issues. Because the tester can't read the code, a fix
can convince it only through the interface: the implementer has to say what changed in terms a
user would see, and the tester has to reproduce the bug and watch it go away. A fix that reads
right but doesn't behave right gets sent back. That asymmetry is the product; every other piece
of the harness exists to keep it intact while the loop runs unattended.

A few principles follow from it, and every change to the harness has to keep them
([`HARNESS-ROADMAP.md`](HARNESS-ROADMAP.md), "Principles"):

- **Issues are the only memory.** Every session is a fresh `claude -p`, one per issue. Nothing
  survives between sessions except the issues, the suite files and the tester's small
  `qa-bible.md`. So any session can be killed, any issue can be resumed by a different model,
  and Don can read exactly what happened and step in at any point.
- **Agents propose, a human approves.** Engine changes, new concepts and changes to the harness
  itself (prompts, drivers, hooks) park with Don. Nothing lets the loop edit its own
  instructions unattended.
- **Tests only grow.** The regression suites are add-only: no agent deletes or weakens a case
  to make a failure go away. The only route is a request a curator rules on, with evidence of
  intent.
- **Measure before and after.** A change that claims to save money or improve quality names
  the number that shows it, and the harness carries the benches and ledgers to produce those
  numbers.

## The architecture

```
                      ┌──────────────── this Mac ────────────────┐
                      │  loop driver (harness/drivers/loop.py)   │
                      │  board → lib/classify.jq → items         │
                      │                                          │
                      │  code pool    lead pool   review/free    │
                      │  (fix, build) (design)    (spec, triage, │
                      │  own worktree own tree     curator, ...) │
                      │                           delegate pool  │
                      └──────┬──────────────────────────┬────────┘
                             │ gh issue                 │ one GPU session
                             ▼                          │ per server
                  ┌─────────────────────┐               ▼
                  │    GitHub Issues    │     ┌──────────────────┐  ┌──────────────────┐
                  │ owner:* is a baton  │     │ lem (CUDA)       │  │ mini-ai (MPS)    │
                  │ status:* is context │     │ dw MCP server    │  │ dw MCP server    │
                  └─────────────────────┘     │ tester: verify,  │  │ tester: verify,  │
                                              │ answer, task     │  │ answer           │
                                              └──────────────────┘  └──────────────────┘
```

**One driver, many lanes.** A single Python process on this Mac drives both GPU servers. Each
server has one GPU slot, for the sessions that load models on it (a tester verifying a fix, its
standing task). Everything else is server-free and runs in pools on the Mac beside them: code
sessions in their own git worktrees, feature design in its own trees, reviews, specs, triage
and the curator. Only the driver deploys, one deploy at a time per server, and no GPU session
runs through one. The rollback is the older bash loop, `run-loop.sh`, which runs the same
passes, bar the UI review, as one numbered cycle per server. It runs only at `AGENT_USERS=0`.

**The protocol is a state machine.** Every open issue carries exactly one `owner:*` label
(`implementer`, `tester`, `lead`, `don`) naming who acts next, plus `status:*` labels as
context. [`lib/classify.jq`](lib/classify.jq) maps each issue on the board to the session that
runs next, or to where it waits. Every queue, the digest, the dashboard and the post-session
audit read that one file, so "what happens to this issue" has one answer.

```
open ──▶ fixed-pending-verify ──▶ verified (closed by the tester, after a real MCP call)
 ▲                │
 └────────────────┘  bounced: the tester says what is still wrong
open ──▶ needs-approval + owner:don ──▶ open | wontfix          (a human decides)
idea ──▶ owner:lead ──▶ plan ──▶ approved ──▶ stages, each built and verified like a fix
```

**The roles.**

| Role | Has | Does |
|---|---|---|
| Implementer | source, ssh to the box, auto-mode shell | triages, fixes, merges to `develop`, hands off |
| Tester | MCP only, the `dw` plugin, `gh issue` | verifies hand-offs, writes acceptance specs, runs a standing creative task that finds bugs |
| Feature lead | read-only source (design); the implementer's tools (build) | designs features with Don in issue comments, decomposes them into stages, builds them |
| Regression agent | MCP only | runs the suites against the live server; files failures and slowdowns |
| Docs reviewer | read-only tree | closes fixes to text the tester can't see; reviews architecture on code hand-offs, and UI refactors against the check their ticket names (`ui-review`) |
| Curator | the suites | rules on requests to change a case; audits the suites weekly |
| Escalation delegate | the issue record | rules on routine asks in Don's queue, passes the rest through |
| Retro, digest, release | logs, the board | propose harness changes; summarize Don's queue; review and gate a release |

**The fence.** Permissions do the separating, not the prompts. No session runs with
`--dangerously-skip-permissions`; a headless session never prompts, so anything not approved
is denied and the denial comes back to the agent. The tester and regression agent run on an
explicit allowlist that leaves out ssh, `curl`, `python` (bar a few fixed runners), `git` writes and every `gh`
subcommand but `gh issue`, since `gh api` would read the source. A `PreToolUse` guard hook
refuses protocol violations at the moment of the call: an implementer closing its own fix,
adding `status:verified`, lifting a park, pushing to `master`, or handing off with failing
tests or lint. Sessions see no user-level plugins, memory or MCP servers. R18 makes the fence hold at the
OS level too: sessions run as separate users, `harnest-tester` for the consumer roles and
`harnest-agent` for the code roles, each with its own credentials, and each dw server gives
`harnest-agent` an account that can read dw but not deploy it. `AGENT_USERS` says how far it goes:
`all` for both users, `consumer` for the tester's alone, `0` for neither. From the loop's checkout
it is `consumer` unless a start says otherwise, and `scripts/loop.zsh` remembers the last start's value.

**Don's queue.** An issue parked with `owner:don` ends with a block naming the decision, its
kind (taste, default, spend, trust, scope, ...), the default and whether it's reversible. An
escalation delegate on Opus rules on the routine kinds and passes the rest through; Don can
overrule any ruling with a comment. `run-digest.sh` and the dashboard list what is waiting,
with the command that carries out each answer.

**Model choice per role is a design decision.** The tester's verdict gates everything, and a
weak verifier fails silently by approving what it can't judge, so it stays on a strong model
pinned by exact id. The implementer's mistakes show up in its patches and get bounced, so it is
safe to vary. The regression agent executes written cases rather than judging fixes, and runs
on Sonnet at about half the cost with no loss in what it files. Every comment names the model
that wrote it, since a verification is only worth what the model behind it was.

## How it improves itself

The loop runs the product; a second set of drivers watches the loop, and each one proposes
rather than applies:

- **Regression suites** grow from every consumer-side path: the tester adds a case after
  verifying a fix, the regression agent adds neighbours to what it covers, and the implementer
  may only *propose* one. A case states intent and expected result; the agent checks the exact
  call shape against the live tool schema on each run. Mechanical cases graduate to a plain MCP
  client and run with no LLM at all.
- **Curation** audits each suite weekly against its time and cost budget and files moves,
  merges and retirements for a ruling.
- **The retro** reads the logs (cost per role, denials, guard refusals, bounces) and files up
  to three evidenced harness proposals a week, then later rules on whether the applied ones
  worked.
- **Replay benches** re-run the implementer and the tester on past issues whose right answer is
  known, so a new model or prompt is measured before it runs live.

## What it has done

Figures as of 2026-12-14 unless dated otherwise; the roadmap has their sources.

- **1,827 issues** on dw, **1,346 closed as verified** by a tester that never saw the code.
- **About 1,460 regression cases** across four levels (smoke, complete, model-specific,
  security), run across both servers' lanes at once by the fleet.
- **0.5.0 released** end to end by `run-release.sh` (2026-09-27): freeze, area reviews,
  signed gates, cut.
- **Cost per closed issue:** $6.50 over the bash loop's 14-day baseline; $4.85 in the first
  measure at four parallel code slots (2026-12-14), at about 56 closes a day against 16.
- **First-pass verification:** 83% of verified issues passed on their first hand-off (to
  2026-11-01); 72% in the month features started building in stages.
- **The escalation delegate:** 65 rulings over 16 days with no overrule from Don (to
  2026-12-13).
- **The tester bench baseline:** the tester bounced 79% of known-bad hand-offs and verified 90%
  of known-good ones, at $1.26 per correct verdict.
- **Regression on Sonnet:** the same smoke run cost $17.85 on Sonnet and $32.64 on Opus, with no
  loss in what was filed (2026-09-21).

## Where to go next

| To | Read |
|---|---|
| Start, stop and watch the loop; the cycle; preconditions; schedules | [docs/harness/operating.md](docs/harness/operating.md) |
| Act on an issue that waits on you; the protocol in brief | [docs/harness/your-moves.md](docs/harness/your-moves.md) |
| Run the regression suites | [docs/harness/regression.md](docs/harness/regression.md) |
| The second server (`mini-ai`), and which loop works which issue | [docs/harness/second-server.md](docs/harness/second-server.md) |
| Features: design, approval, stages | [docs/harness/features.md](docs/harness/features.md) |
| Cut a release | [docs/harness/releasing.md](docs/harness/releasing.md) |
| The implementer and tester replay benches | [docs/harness/benches.md](docs/harness/benches.md) |
| When the models changed, with the numbers before each change | [docs/harness/model-changes.md](docs/harness/model-changes.md) |
| Curation, retro, digest, script cases | [docs/harness/curation.md](docs/harness/curation.md) |
| Logs and the dashboard | [docs/harness/watching.md](docs/harness/watching.md) |
| Every environment variable; models and providers | [docs/harness/knobs.md](docs/harness/knobs.md) |
| Isolation and permissions | [docs/harness/isolation.md](docs/harness/isolation.md), then [permissions.md](docs/harness/permissions.md) |
| Agent sessions as separate OS users (R18): setup, adding a server, the boundary check | [docs/harness/agent-users.md](docs/harness/agent-users.md) |
| Working on the harness itself | [CLAUDE.md](CLAUDE.md), then [components](docs/harness/components.md), [running](docs/harness/running.md), [ticket protocol](docs/harness/ticket-protocol.md), [tests](docs/harness/tests.md) |
| Where it goes next | [HARNESS-ROADMAP.md](HARNESS-ROADMAP.md) |

The few commands you'll use most, run in the loop's checkout, `/Users/Shared/harnest/harnest`
(your own clone is for editing; [operating.md](docs/harness/operating.md) says how the two stay
in step):

```sh
scripts/loop.zsh start | status | log | stop | restart   # the loop, both servers, and the dashboard
./run-digest.sh                                          # everything waiting on you
python3 -m harness.drivers.fleet all                     # every regression level, across servers
tests/run.sh                                             # the harness's own tests, before a driver change
```

## Layout

```
harness/                            the Python drivers: loop, fleet, regression, tester bench; passes and state
run-loop.sh                         the rollback bash loop (AGENT_USERS=0 only): implementer, lead builds, tester, curator review
run-regression.sh / run-features.sh / run-release.sh / run-bench.sh / run-curate.sh / run-retro.sh / run-digest.sh
lib/classify.jq                     the ticket protocol's state machine: issue -> queue
providers.sh                        provider table and shared helpers (isolation, permissions, logging, audits)
agents/<role>/                      role prompts: core.md plus one fragment per session kind
agent-settings/hooks/guard.py       the guard (protocol invariants, the hand-off and push gates)
regression-suite-*.md               the suites, one file per level; regression-perf/ and regression-results/ their history
contract/                           script-run regression cases and their MCP client
bench/                              replay bench cases and results
dashboard/                          the local dashboard, with loop and fleet controls
targets/dw/profile.toml             per-server policy for the Python drivers, and each server's home and HF cache
scripts/agent-*, gh-route, r18-*    R18: launching sessions as agent users, AGENT_ROOT and server setup, the boundary check
docs/harness/                       operating and design docs
tools/ui-check/                     the tester's fixed web-UI runner (playwright-core)
qa-bible.md, logs/                  the tester's memory across sessions; session output (both gitignored)
tests/                              the harness's offline test suite (fake gh, stub ssh and claude)
```
