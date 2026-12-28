# Watching

Everything goes to `logs/loop.log`, which `scripts/loop.zsh log` follows (`logs/loop.mini-ai.log` for mini-ai,
`logs/delegate.log` for the delegate), prefixed by session:
`[implementer:triage]`, `[implementer:#145]`, `[tester:#145]`, `[tester:task]`,
`[tester:closures]`, `[regression:smoke.2]`, `[regression:smoke.sweep]`,
`[lead:#N]`, `[reviewer:#N]`, `[curator:harnest#N]`. Each role also has its own `.log` and a `.jsonl` of the
raw events.

- `grep usage: logs/loop.log`: one line per session, with turns, duration, cost, peak
  context and token totals. Each session also logs a `model:` line with the resolved id.
- `grep '\[audit\]' logs/loop.log`: drift from the protocol, checked after each session.
  It flags an open issue without exactly one `owner:*` label, a `completed` close by
  anyone but the tester or a reviewer, an issue a session left stranded, and a suite commit that removed
  lines. The audit only logs; it repairs nothing.
- `logs/progress.tsv`: the no-progress ledger. An issue that sessions leave unchanged
  `NO_PROGRESS_PARK_AFTER` times in a row (a `progress:` comment citing a new commit SHA is a change) is parked with Don instead of re-run.
  A tester session that recorded newly passed cases is counted apart, on a `:partial` line, and
  parked at `VERIFY_PARTIAL_PARK_AFTER`.
- Whenever the board changes, the driver prints it with one line per open issue:
  number, status, owner and title. The title is marked `[lem]` or `[mini-ai]` with the loop
  that holds the issue (its own claim, else its feature's) and `(parked) ` on a parked issue.
- `python3 dashboard/serve.py` (port 8780, or `--port`/`DASHBOARD_PORT`), then open
  http://127.0.0.1:8780. It's a local page, served from this machine only, that
  refreshes every few seconds. It only reads, except for its Controls (below). `--host 0.0.0.0` shares it on the LAN
  (`http://<this-mac>.local:8780`). Whatever it binds to, it answers only loopback,
  private-range and link-local clients, and only an IP, `localhost` or `.local` in the
  `Host` header, so a port-forward can't publish it and a web page can't reach it through
  DNS rebinding. It shows, most current first:
  - in the header, shared by both pages (`/`, the loop, and `/regression`): tabs between
    the two pages, the page's one-line state, this run's cost and a chip per running driver
    (pid, args and uptime in its tooltip), plus any stop flag, and the Controls button;
  - **Now**: every place work runs, as lanes: each GPU server's slot beside this Mac's code,
    lead, review and delegate lanes. A busy slot names its session, model, time, cost so far
    and its last tool call (what it last said in the tooltip); each lane's foot says what waits
    for it. A GPU lane shows its deploy only when that is news (deploying, failed, behind
    develop). Below them, recent landings and held issues;
  - what needs you, each linked to GitHub: `owner:don` issues on both repos, `harness`
    proposals awaiting approval, and draft security advisories. While the loop driver is
    live this is the loop's own read: its dw half comes from the per-poll board read that the
    Board card shows (every `LOOP_POLL_SECS`, never backed off), and the rest (harnest and
    the advisories) from a fetch the driver makes beside it, at most once a poll. The driver
    writes both to `logs/loop/github.json`, and the when-line says `same read as the board`
    when the two share one read; it adds `harnest/advisories N ago` when that fetch lags the
    dw read by more than 150 s (a rate-limit hold, a hung `gh`). If a good read leaves no
    board file, the Board keeps its last rows and the loop log says so once. With the loop down, stalled, or its file older than 5 min,
    the dashboard asks GitHub itself, the same items through `harness/attention.py`: once the
    loops have been quiet 20 s after a session starts or ends (at most once a minute, at
    least every 5 min). A rate-limit answer holds a fetch for 15 min and keeps the last list,
    and a new item shows in Events. The refresh link asks a live loop for a read
    (`logs/loop/refresh-github`, taken on the driver's next wake, so within a minute; a flag
    the driver cannot remove is ignored and said once in the loop log), and
    with the loop down fetches now. Grouped by repo, urgent labels first; parked issues and
    those waiting on an open blocker are hidden behind a "show" link;
  - beside it, the **Board**: this run's open, closed, spend, cost per close and sessions,
    and a burn-up of the ticket board, a point each time it changes. Its header says how old its read is
    (`board.fetched` in `state.json`);
  - a release's gate log, while one is running;
  - **Sessions**, one tab per log (this Mac, then each target a driver holds): recent
    sessions with their cost; a GPU target's tab adds its current or last session's turns,
    context and last tool call, and, while `run-loop.sh` holds its lock, that run's burn-up;
  - folded, one line until opened (the choice is remembered): **GPU servers & pools**
    (deployed and develop SHAs, deploy history, GPU busy sparklines and 24 h figures, cards,
    pool use);
  - a live tail of any file in `logs/`, with a filter;
  - **Controls**, the same panel from the header button on both pages: start the loop (which servers, drain) and stop it (graceful
    or now), through `scripts/loop.zsh`; start a regression fleet run (level, servers,
    rotate, or a list of case IDs) and stop it with `kill -TERM`. A fleet run refuses to start
    while another regression run is up or another driver holds a chosen server's lock.

  It reads files and `ps`, plus read-only `gh` for that list: no ssh, no lock. The
  controls (`dashboard/control.py`) are the one part that acts, and only for a browser
  on this Mac: a loopback client using `127.0.0.1`, `[::1]` or `localhost`. A LAN viewer
  never sees them. That browser must also have opened the unlock link once:
  `scripts/loop.zsh dashboard` and `status` print it from the key file
  (`http://127.0.0.1:8780/unlock?key=…`). The link sets an HttpOnly, SameSite=Strict
  cookie. The key is in `logs/.dashboard-key` (0600) and survives restarts; delete the file
  and restart the dashboard to rotate it, which locks every browser out. The cookie is what
  stops a proxy or tunnel on this Mac (nginx, ngrok, cloudflared) from handing the controls
  to whoever reaches it: such a proxy makes every request look local. Without the cookie,
  the Controls button opens a "locked" note. The link is printed only to a terminal, never into
  the controls' own output or log. Browsers send `127.0.0.1` cookies to every port on
  it, so another local service could see the cookie; it would be running as you, and so
  could read the key file anyway. Each POST must also carry the page's per-process token,
  `Content-Type: application/json` and a same-origin `Origin`, so another web page can't
  forge one (CSRF). Every option is checked against `targets/dw/profile.toml` (server and
  level names, the case-ID pattern) before a fixed argv runs, with no shell. Stop signals
  only drivers in this checkout that the dashboard's own scan found. The page refuses to
  be framed. Every action, refusals included, is a line in `logs/dashboard-control.log`;
  a fleet run's output goes to `logs/fleet.stdout`. The regression page shows a run started
  here from its first second: "Setting up", then the run itself, or, when it exits before
  its first case, that it never got past setup and its last lines of output
  (`logs/fleet/start.json` holds the start). A run started in a terminal shows there.

  <img width="965" height="832" alt="The dashboard during the 0.5.0 release gates: the release and regression drivers running, lem's current regression session, the Mac loop idle, and the gate log" src="https://github.com/user-attachments/assets/f5ad647f-b65c-48b3-8e7b-cd1de3d57441" />
