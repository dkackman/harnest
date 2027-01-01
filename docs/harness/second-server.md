# Another server: `DW_TARGET=mini-ai`

A second `dw` server, the MPS test bed on the LAN host `mini-ai` (Apple M5 Pro, 64 GB),
runs the loop and the regression suites while lem is busy, and covers MPS. The driver
reaches it over ssh and updates it with dw's own `scripts/deploy.sh`, exactly as it does
lem: both are rows in `target_row` (`providers.sh`) and `[[servers]]` entries in
`targets/dw/profile.toml`. Everything for it is keyed by
`DW_TARGET=mini-ai`, and nothing it does reaches lem. The design is in
[`docs/superpowers/specs/2026-09-26-mac-loop-design.md`](../../docs/superpowers/specs/2026-09-26-mac-loop-design.md).

**One-time setup.** On `mini-ai` (done 2026-10-01; repeat it for a new box):

```sh
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zshenv   # ssh commands don't read .zprofile
brew install python@3.12 node                                   # dw needs Python >= 3.12 (numpy); node builds the UI
git clone -b develop https://github.com/dkackman/diffusers-workflow.git ~/diffusers-workflow
cd ~/diffusers-workflow && INSTALL_PYTHON_VERSION=3.12 bash ./install.sh
(cd ui && npm run build)                                        # deploy.sh rebuilds it only when a pull touches ui/
venv/bin/hf auth login                                          # gated models
scripts/deploy.sh develop                                       # first start: screen session dw-serve, log ~/dw-serve.log
```

The server binds to all interfaces on port 8765 (deploy.sh's default), so `minid` reaches
it at `http://mini-ai:8765/mcp`; MPS works from an ssh session, no desktop login needed.
On this machine, the implementer's clone (`dw-agent-mini-ai`, with its venv) is made by
`scripts/agent-root-setup.sh --code-agent` under `AGENT_ROOT/clones` at `AGENT_USERS=all`, and by
`scripts/setup-mac-loop.sh` under `~/src/dkackman` at `0` or `consumer`. A new target is a row in
`target_row` (the shell scripts) and a `[[servers]]` entry in `targets/dw/profile.toml` (the
Python drivers), and `classify.jq`'s `serves()` reads "lem is the CUDA box, every other target is a Mac".

**Running the test bed** (any target, lem too):

```sh
scripts/testbed.sh mini-ai status         # health and the commit it serves
scripts/testbed.sh mini-ai update         # deploy.sh develop: fetch, fast-forward, reinstall, restart
scripts/testbed.sh mini-ai update feat/x  # any branch
scripts/testbed.sh mini-ai stop|start|restart|logs [n]
```

`stop`, `start` and `update` refuse while a loop or regression run holds that target's
driver lock (`--force` overrides), since a restart fails its running cases. When the loop
starts and nothing answers, it deploys `develop` there itself.

**Running it.**

```sh
scripts/loop.zsh start                              # lem and mini-ai; --servers mini-ai for this box alone
DW_TARGET=mini-ai python3 -m harness.drivers.regression smoke   # ./run-regression.sh at AGENT_USERS=0
tail -f logs/loop.mini-ai.log
scripts/sync-fixtures.sh                            # lem's qa-cast media, when lem isn't busy (below)
```

The fallback bash loop is `DW_TARGET=mini-ai SHARED_PASSES=1 ./run-loop.sh` (`SHARED_PASSES=1` while
lem's loop is off).

**Which loop works which issue.** Two label families decide it:

| label | question | set by |
|---|---|---|
| `backend:shared` / `backend:cuda` / `backend:mps` | what is the bug about? | the filer, or triage when it's missing |
| `target:lem` / `target:mini-ai` | which server's loop holds it? | the driver, when a loop takes it, or moves it off a server it doesn't drive (`claim-moved`); kept until it closes |

Only the GPU sessions (`tester:verify`, `answer`, `handoff`, the task and closures) are a
server's. Every other session runs on the Mac and is server-free (R17 1b, Don 2026-12-04;
`server_free` in `lib/classify.jq`): any code or free slot takes it, whatever its claim or
backend, and the claim says only where it is deployed and verified.

| issue | its GPU sessions | its server-free sessions (triage, fix, spec, build, close-out, design, decompose, reviews) |
|---|---|---|
| claimed `target:lem` / `target:mini-ai` | that server's only | any slot; verified on the claim's server |
| unclaimed `backend:cuda` | lem's | any slot; claimed for lem, its repro on lem |
| unclaimed `backend:mps` | the Mac's | any slot; claimed for the Mac, its repro on the Mac |
| unclaimed `backend:shared`, or no backend | lem's (handed off before claims existed) | any slot; claimed for the first driven server |

The loop driver (`harness/drivers/loop.py`) runs a fix, build, close-out or spec with its
verify server's `DW_TARGET` and `DW_URL` whichever slot it is in, so its claim and repro
reach that server; when that server isn't driven, the session works from the code, logs
and tests, and its verify waits for that server. The rollback bash loop (`run-loop.sh`)
claims for its own `DW_TARGET`, so it keeps the rule from before (`HARNEST_SERVER_FREE=0`):
a claimed issue is its holder's loop's, and an unclaimed fix, spec, build or close-out goes
to a loop whose server its backend allows.

- **Claiming.** The loop driver claims a fix as its session starts (the bash loop claims its whole
  queue before triage), and never over another loop's claim. When both claim the same issue in the same moment, the one that reads
  back both labels removes its own. If both do, neither holds it, and it is claimed next
  cycle.
- **Handing over to lem.** A session that finds an issue belongs on lem hands the claim
  over with `--remove-label target:mini-ai --add-label target:lem`. That's the Mac
  implementer for a cuda bug, and the Mac tester for a repro it can't run here: a lem-only
  fixture, CUDA, or a model too big for 64 GB. Both loops deploy `develop`, so lem's
  tester gets the fix.
- **A claim follows the driven servers** (Don, 2026-12-05). When the server holding a GPU
  session's claim (the issue's own, else its feature's, else lem for an unclaimed one) isn't
  driven by the loop (`HARNEST_DRIVEN`, which the driver sets), a driven server takes a
  `backend:shared` or backend-less issue's verify, answer or hand-off instead of letting it
  wait. As the session starts the driver moves the issue's own claim
  (`--remove-label target:<old> --add-label target:<new>`, plus `claim-moved`), comments
  why, and logs `[loop] ... claim moved`; a stage moves without its feature. A busy holder
  keeps its claim, and `backend:cuda` / `backend:mps` never move. A claim moves once: a
  tester that can't run the case on its new server (H3 off lem, a CUDA-only template) hands
  it back to lem (`agents/tester/target.md`, "Verifying here"), and `claim-moved` keeps it
  waiting for lem. Remove `claim-moved` to let it move again. The bash loop never moves one.
- **A contradiction.** A `backend:cuda` issue claimed `target:mini-ai` is `stranded`, and
  the audit flags it.

**What the Mac loop does differently.**
- **Its own state:**
  - its lock is `logs/.driver.lock.mini-ai`. A Mac regression run uses the same lock, so
    the two take turns; neither ever waits on lem's lock.
  - logs: `loop.mini-ai.log` and `<role>.mini-ai.log`;
  - state files: `progress.mini-ai.tsv`, `closures-seen.mini-ai`, `stop-after-cycle.mini-ai`;
  - its implementer clone, `dw-agent-mini-ai`, and its own plugin tree (below). The bash loop
    also has a lead clone, `dw-agent-lead-mini-ai`.
- **Deploy.** Only the driver deploys, between sessions: `deploy_cmd` (`providers.sh`)
  runs `ssh mini-ai '~/diffusers-workflow/scripts/deploy.sh develop'`. The Mac
  implementer merges, pushes and hands off, and the guard refuses it `deploy.sh`.
  A session's own MCP connection keeps the old server from exiting on the `screen`
  restart path (#446, 2026-09-26). Its target section
  ([`agents/implementer/target.md`](../../agents/implementer/target.md)) and
  `agent-settings/implementer.mini-ai.json` say so.
- **Verify.** The tester follows its target section
  ([`agents/tester/target.md`](../../agents/tester/target.md)). A verification here adds
  `verified-on:mps`, meaning CUDA hasn't re-verified the fix.
- **Suite cases.** The Mac tester adds a case only for a verified `backend:shared` fix,
  since every suite runs on lem too. For a `backend:mps` fix it proposes the case in its
  verify comment, until the MPS level exists (harnest#16).
- **Features are claimed whole.** A feature's spec session claims the feature
  (`target:<server>`), and its stages inherit the claim when they build, so every stage
  and the close-out verify on that server (the builds themselves are server-free). A
  feature or stage labeled `backend:cuda` is only ever claimed for lem. To verify one stage
  elsewhere, label the stage `target:<server>`: its own claim beats the feature's.
- **Not on the Mac:** the tester's standing task (its `qa-bible.md` and series media are
  lem's).
- **Server-free passes.** Feature design, docs and architecture review and curator review
  run in one loop only: lem's while it's running, the Mac's otherwise. `SHARED_PASSES=1`
  or `0` overrides that. That is the bash loop's rule; the loop driver runs them in any
  slot.
- **Budget.** `TESTER_BUDGET_USD` defaults to 8 here and 5 on lem, because MPS jobs run
  2-3x slower.
- **Guard** (via `HARNEST_TARGET` and `HARNEST_ROLE`):
  - the Mac implementer may `ssh mini-ai` to read its log and checkout, and nothing
    else: no ssh to lem, no `scp`/`rsync`, no `deploy.sh`;
  - a Mac regression run can't edit a suite file (the Mac tester may);
  - nothing on the Mac writes to lem's perf history;
  - a new issue carries one `backend:mps` or `backend:shared` label, one owner, and no
    `target:` label;
  - no comment on a `target:lem` issue;
  - a Mac verification must add `verified-on:mps`;
  - the only `target:` label an agent may add is the hand-over to lem, and only a Mac
    tester may add `verified-on:`.
- **Release gate.** Every regression filed during the gate blocks it, `backend:mps`
  included.

**A regression run here can't touch lem either.**
- **Identity.** `DW_URL` must name the target's host, so a leftover lem URL is refused.
  Then `/api/health` must answer with that hostname, so a tunnel to lem is refused too.
  The Mac loop runs the same check before it starts.
- **Plugin and commits.** It loads the plugin from its own copy at `origin/develop`
  (`AGENT_ROOT/plugins/mini-ai` with agent users on, the worktree `dw-agent-plugin-mini-ai` at `0`), so lem's `PLUGIN_TREE` is never reset. It commits only
  `regression-perf/mini-ai/` and `regression-results/mini-ai/`, never the suite files or lem's readings, and makes no
  startup commit. (`regression-perf/local/` is history from the earlier local server, on
  other hardware: kept, never compared with.)

The agent follows
[`agents/regression/target.md`](../../agents/regression/target.md), which is added to its
system prompt:
- **Issues:** an open issue for the same case counts as already filed unless it is
  `backend:cuda` or claimed `target:lem`. A failure never becomes a comment on a
  `target:lem` issue. A new one is `owner:implementer` + `backend:mps` (`backend:shared`
  when the case also fails on lem), so the Mac loop can work it.
- **Timing:** figures in case text were measured on lem's CUDA GPU. A reading is judged
  only against `regression-perf/mini-ai/` history, and one that includes a first-time
  download is marked as such.
- **Skipped:** a case whose fixture is missing here, whose expectation is about CUDA
  hardware, or that would load H3 or full-size LTX is listed as
  `REGRESSION-SKIP: <case> <reason> <what>`, not filed.
- **Differs:** an expectation about lem's history or hardware (a quote's `basis`,
  `measured_on`) is listed as `REGRESSION-DIFFERS:`. The driver logs both counts per
  level.
- **Security probes:** Linux-only paths get macOS stand-ins for reads, and leak checks
  also catch `/Users/` and `/private/`.

The Python drivers never hand out a server's `regression_skip_cases` (`targets/dw/profile.toml`),
lem's included. `TARGET_SKIP_CASES`, when set, replaces that list for `harness.drivers.regression`;
the fleet ignores it. `run-regression.sh` reads only `TARGET_SKIP_CASES`, and only on another
target than lem. The list for mini-ai is S-F079, C-F005, C-F007, C-F023 and C-F047, each of which
can run a 64 GB machine out of memory. The single-server drivers log them as skipped. `all` on another target is smoke, complete
and security. `model-specific` runs only when you
name it, since H3 and LTX at full size are a memory risk on 64 GB of unified memory.

**Fixtures.** Most cases that need fixtures use media the tester made on lem
(`asset:qa-cast/...`), and those cases are skipped until the media is here. To copy it,
run this when lem isn't busy:

```sh
scripts/sync-fixtures.sh --dry-run   # what would come across
scripts/sync-fixtures.sh             # copy lem's qa-cast/, uploads/qa-cast/, cast/, reference_sheet.jpg
```

It reads lem at idle priority with a bandwidth cap into a stage here
(`logs/.fixtures-stage`; rsync can't copy remote to remote), then into the test bed's
`common/assets`, never overwriting a file already there. Knobs: `DW_TARGET`,
`FIXTURE_SOURCE`, `DW_TARGET_WORKSPACE`, `FIXTURE_STAGE`, `FIXTURE_BWLIMIT_KBPS`.

`run-release.sh` refuses any target but `lem`.
