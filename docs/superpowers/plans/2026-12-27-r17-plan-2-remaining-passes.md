# R17 plan 2: the remaining passes in Python, then the bash loop goes

Assignment: `HARNESS-ROADMAP.md` R17, "Phase 1b (remaining)". Phase 1b plan 1 ported the code
passes (`harness/passes/code.py`). The live loop still starts everything else as
`lib/run-item.sh`, which sources `run-loop.sh` in item mode.

## Order (one PR each, stacked on the R18 branches, which change the same files)

1. **Shared parts out of `code.py`** (`harness/passes/common.py`): settings, `run_agent`, board
   helpers. No behaviour change: the existing parity tests pass unedited.
2. **Reviewer and delegate** (`reviewer:arch`, `reviewer:docs`, `delegate:rule`, `delegate:suite`).
3. **Tester** (`spec`, `verify`, `handoff`, `answer`, the standing task, closures).
4. **Curator and the feature lead** (`curator`, `lead:design`, `lead:decompose`).
5. **The passes that run no session** (park, park-external, unpark, consolidation, labels).
6. **The deletion**, alone and last: `run-loop.sh`, `lib/run-item.sh`, `lib/features-pass.sh`,
   `HARNEST_SERVER_FREE=0` and the tests that only cover them.

Each of 2 to 5 moves its queues in `PY_PASS`, so each changes the live loop at its next restart.
Until 6 merges, going back is reverting that PR.

## How a port is shown to be the same

The bash pass and the Python one run over the same fake board with a stand-in `claude`, as
`tests/py/test_passes_code.py` does. Compared, not just the prompt: the whole command line, the
prompt file, the working directory, the session's `HARNEST_*` environment, the OS user, the board
afterwards and the files a pass leaves (`<last-session>.land`, `delegate.jsonl`, `closures-seen`,
`task-dry`, the unpark stamps). At `AGENT_USERS=0` and, with a stand-in `sudo`, at `all`, which is
what the live loop runs. Before 6 deletes the bash side, its outputs are saved as fixtures, so the
Python passes keep something fixed to be held to.

## What is not ported

`run-loop.sh`'s own cycle: the lock, drain, deploys, the nightly and the suite commits have been the
Python driver's since 2026-11-22.

## What Don decides

- **When the deletion merges.** After it there is no bash loop to go back to. Recommended: once the
  ports have run live for a few days.

## The other open 1b items

- **Deploys enforced at the deploy site:** already so at `AGENT_USERS=all`. On both servers the
  agents' account cannot write dw's checkout or its `.git`, nor signal the server, so `deploy.sh`
  fails for it under any name; the tester has only a forced command. No key change is needed. At
  `0` and `consumer` the guard's name matching is still the only fence, and the roadmap says so.
- **UI code nobody reviews:** R20 takes refactors that can name an invariant. A visible UI change is
  `ui-check`'s, stubbed writes included (harnest#296). What neither covers stays Don's.
