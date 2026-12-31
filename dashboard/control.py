"""The dashboard's controls: start and stop the loop and a regression fleet run.

The rest of the dashboard only reads. This is the one part that acts, so it
is fenced harder than the page:

- Only this machine. A control request must come from a loopback peer with a
  loopback Host (127.0.0.1, ::1 or localhost): a LAN viewer of a
  `--host 0.0.0.0` dashboard sees the page, never the controls.
- Only a browser that opened the unlock link. A proxy or tunnel on this
  machine can make a stranger's request look local (peer and Host both
  loopback), so locality alone is not enough: the controls also need the
  `harnest_control` cookie, set by GET /unlock?key=<key>. The key lives in
  logs/.dashboard-key (0600, kept across restarts; delete it to rotate),
  and serve.py and `scripts/loop.zsh dashboard|status` print the link.
  The cookie is HttpOnly and SameSite=Strict, so no page script and no
  other site's request carries it.
- Only this page. A POST from another web page in the same browser (CSRF)
  is refused four ways: it must carry the per-process token that
  GET /api/control hands out (another origin can't read that response),
  `Content-Type: application/json` (which forces a CORS preflight the
  server never answers), an `Origin` equal to `http://<Host>`, and no
  `Sec-Fetch-Site` other than same-origin.
- Only fixed commands. A request picks from options read from
  targets/dw/profile.toml: server names, level names, a rotate flag, case
  IDs matching the profile's case_id_regex. Nothing it sends becomes a host,
  URL, path, flag or shell word: the argv is built here and run without a
  shell. Stop signals only the drivers the dashboard's own process scan
  finds in this checkout, never a pid the request names.
- One action at a time, and each one, done or refused, is a line in
  logs/dashboard-control.log.

Loop start and stop go through scripts/loop.zsh, so its checks (one driver,
no other holder of a lock, stale stop flags) apply. A regression run is
`python3 -m harness.drivers.fleet [--rotate] <level>`, refused while a fleet
or regression run is up or another driver holds a chosen server's lock
(the fleet would wait on it, invisibly).
"""

import hmac
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from harness import lock as hlock  # noqa: E402
from harness.profile import load  # noqa: E402

LOGS = ROOT / "logs"
AUDIT = LOGS / "dashboard-control.log"
KEY_FILE = LOGS / ".dashboard-key"
COOKIE = "harnest_control"
LOOP_ZSH = ROOT / "scripts" / "loop.zsh"
FLEET_OUT = LOGS / "fleet.stdout"
FLEET_START = LOGS / "fleet" / "start.json"  # the last fleet run started here (failed_start)
STOP_OUT = LOGS / "loop.stdout"
MAX_BODY = 4096
MAX_CASES = 300
TOKEN = secrets.token_urlsafe(32)
ACTIONS = ("loop.start", "loop.stop", "regression.start", "regression.stop")

_busy = threading.Lock()


class Refused(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg


@dataclass
class Command:
    action: str
    argv: list
    env: dict = field(default_factory=dict)  # set (None: removed) over the dashboard's own
    detach: bool = False  # run in the background (output to `out`); else wait for it
    out: Path = None
    summary: str = ""


# ---- who may ask -------------------------------------------------------------


def _loopback(addr):
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_loopback


def _host_name(host):
    """The Host header without its port: 127.0.0.1:8780, [::1]:8780, localhost."""
    host = (host or "").strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def local_viewer(peer, headers):
    """True when the controls are offered at all: a viewer on this machine,
    reaching it by a loopback name (not a .local or LAN address that a
    rebinding or LAN trick could also produce)."""
    host = _host_name(headers.get("Host"))
    return _loopback(peer) and (host == "localhost" or _loopback(host))


_key = None
_key_lock = threading.Lock()


def key(path=None):
    """The unlock key: read from KEY_FILE, or made there (0600) on first use."""
    global _key
    with _key_lock:
        if _key is None or path is not None:
            path = path or KEY_FILE
            try:
                k = path.read_text().strip()
            except OSError:
                k = ""
            if len(k) < 32:
                k = secrets.token_urlsafe(32)
                path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(k + "\n")
            os.chmod(path, 0o600)
            _key = k
        return _key


def key_ok(given):
    return bool(given) and hmac.compare_digest(given.encode(), key().encode())


def unlocked(headers):
    """True when the request carries the cookie the unlock link set."""
    for part in (headers.get("Cookie") or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and key_ok(value):
            return True
    return False


def set_cookie():
    return f"{COOKIE}={key()}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"


def check(peer, headers, method="POST"):
    """Raise Refused unless the request is this page's, on this machine."""
    if not local_viewer(peer, headers):
        raise Refused(403, "controls answer only on this machine (http://127.0.0.1:<port>)")
    if not unlocked(headers):
        raise Refused(403, "controls are locked: open the link `scripts/loop.zsh status` prints")
    site = (headers.get("Sec-Fetch-Site") or "same-origin").lower()
    if site not in ("same-origin", "none"):
        raise Refused(403, "cross-site request")
    origin = headers.get("Origin")
    if origin is not None and origin.lower() != "http://" + (headers.get("Host") or "").lower():
        raise Refused(403, "cross-origin request")
    if method != "POST":
        return
    if origin is None:
        raise Refused(403, "missing Origin")
    if (headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
        raise Refused(415, "Content-Type must be application/json")
    if not hmac.compare_digest((headers.get("X-Harnest-Control") or "").encode(), TOKEN.encode()):
        raise Refused(403, "bad or missing control token; reload the page")


# ---- what may be asked ---------------------------------------------------------


def _drivers(procs):
    """The running drivers that the controls care about, from serve.processes()."""
    loop = [p for p in procs if p["driver"] == "loop"]
    fleet = [p for p in procs if p["driver"] == "fleet"]
    # a regression run on its own, not one a release gate or the loop started
    regression = [p for p in procs if p["driver"] == "regression" and not p.get("parent")]
    return loop, fleet, regression


def options(procs, profile=None):
    """What GET /api/control shows the page: the choices, and what runs now."""
    profile = profile or load()
    loop, fleet, regression = _drivers(procs)
    return {
        "loop_servers": [s.name for s in profile.servers if s.loop],
        "fleet_servers": [s.name for s in profile.servers],
        "levels": profile.choices(),
        "loop": [p["pid"] for p in loop],
        "regression": [p["pid"] for p in fleet + regression],
    }


def _bool(body, key):
    v = body.get(key, False)
    if not isinstance(v, bool):
        raise Refused(400, f"{key}: expected true or false")
    return v


def _servers(body, allowed):
    v = body.get("servers") or []
    if not isinstance(v, list) or not all(isinstance(s, str) for s in v):
        raise Refused(400, "servers: expected a list of names")
    bad = [s for s in v if s not in allowed]
    if bad:
        raise Refused(400, f"servers: unknown {', '.join(sorted(set(bad)))[:200]} (expected: {', '.join(allowed)})")
    # in the profile's order, once each; every one is the same as none
    chosen = [s for s in allowed if s in v]
    return [] if chosen == list(allowed) else chosen


def _cases(body, profile):
    v = body.get("cases") or ""
    if not isinstance(v, str):
        raise Refused(400, "cases: expected a string of case IDs")
    ids = v.replace(",", " ").split()
    if len(ids) > MAX_CASES:
        raise Refused(400, f"cases: at most {MAX_CASES}")
    rx = re.compile(profile.get("suite.case_id_regex", "[A-Z]+-[A-Z][0-9]+"))
    bad = [c for c in ids if not rx.fullmatch(c)]
    if bad:
        raise Refused(400, f"cases: not a case ID: {' '.join(bad[:5])[:120]}")
    return list(dict.fromkeys(ids))


def _held_by_other(profile, names, logs):
    """Servers among `names` whose driver lock a live process holds."""
    held = []
    for s in profile.servers:
        if s.name not in names:
            continue
        owner = hlock._owner(str(logs / f".driver.lock{s.suffix}"))
        if owner and hlock._alive(owner.split(" ", 1)[0]):
            held.append(f"{s.name} ({owner})")
    return held


def plan(body, procs, profile=None, logs=LOGS):
    """The command a request asks for, or Refused. Runs nothing."""
    if not isinstance(body, dict):
        raise Refused(400, "expected a JSON object")
    action = body.get("action")
    if action not in ACTIONS:
        raise Refused(400, f"action: expected one of {', '.join(ACTIONS)}")
    profile = profile or load()
    loop, fleet, regression = _drivers(procs)
    zsh = ["/bin/zsh", str(LOOP_ZSH)]

    if action == "loop.start":
        if loop:
            raise Refused(409, f"the loop is already running (pid {loop[0]['pid']})")
        servers = _servers(body, [s.name for s in profile.servers if s.loop])
        drain = _bool(body, "drain")
        argv = zsh + ["start"] + (["--servers", ",".join(servers)] if servers else [])
        return Command(
            action,
            argv,
            {"DRAIN": "1" if drain else None},
            summary=f"start the loop on {', '.join(servers) or 'every loop server'}{' (drain)' if drain else ''}",
        )

    if action == "loop.stop":
        if not loop:
            raise Refused(409, "the loop is not running")
        now = _bool(body, "now")
        return Command(
            action,
            zsh + ["stop"] + (["--now"] if now else []),
            detach=True,
            out=STOP_OUT,
            summary="stop the loop now (TERM)" if now else "stop the loop after its running sessions",
        )

    if action == "regression.start":
        if fleet or regression:
            raise Refused(409, f"a regression run is already up (pid {(fleet + regression)[0]['pid']})")
        level = body.get("level")
        levels = profile.choices()
        if level not in levels:
            raise Refused(400, f"level: expected one of {', '.join(levels)}")
        names = [s.name for s in profile.servers]
        servers = _servers(body, names)
        rotate = _bool(body, "rotate")
        cases = _cases(body, profile)
        if rotate and cases:
            raise Refused(400, "rotate picks its own cases: leave cases empty")
        held = _held_by_other(profile, servers or names, logs)
        if held:
            raise Refused(
                409,
                f"held by another driver: {'; '.join(held)}. The fleet would wait for it; "
                "stop that driver or leave its server out",
            )
        argv = [sys.executable, "-m", "harness.drivers.fleet"] + (["--rotate"] if rotate else []) + [level]
        env = {
            "FLEET_SERVERS": " ".join(servers) if servers else None,
            "REGRESSION_CASES": " ".join(cases) if cases else None,
            # R18: the fleet takes the loop's own (agent_user.recorded_mode), not this server's
            "AGENT_USERS": None,
        }
        what = f"{len(cases)} case(s) of " if cases else "the rotated slice of " if rotate else ""
        return Command(
            action,
            argv,
            env,
            detach=True,
            out=FLEET_OUT,
            summary=f"run {what}{level} on {', '.join(servers) or 'every server'}",
        )

    # regression.stop
    targets = fleet + regression
    if not targets:
        raise Refused(409, "no regression run is up")
    return Command(
        action,
        [str(p["pid"]) for p in targets],
        summary=f"TERM regression run pid {', '.join(str(p['pid']) for p in targets)}",
    )


# ---- doing it -----------------------------------------------------------------


def audit(peer, body, result, path=None):
    path = path or AUDIT
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        safe = (
            {k: body.get(k) for k in ("action", "servers", "drain", "now", "level", "rotate", "cases")}
            if isinstance(body, dict)
            else None
        )
        with open(path, "a", encoding="utf-8") as f:
            f.write(
                json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "peer": peer, "ask": safe, "result": result})
                + "\n"
            )
    except OSError:
        pass


def _env(cmd):
    env = dict(os.environ)
    for k, v in cmd.env.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return env


_KEY_IN_TEXT = re.compile(r"(key=)[A-Za-z0-9_-]+")


def scrub(text):
    """No unlock key in what is shown or logged (loop.zsh prints it to a terminal only)."""
    return _KEY_IN_TEXT.sub(r"\1<redacted>", text)


def note_start(pid, summary, offset):
    """Record the fleet run just started, so failed_start can tell whether it came up."""
    try:
        FLEET_START.parent.mkdir(parents=True, exist_ok=True)
        tmp = FLEET_START.with_suffix(".tmp")
        tmp.write_text(json.dumps({"at": time.time(), "pid": pid, "summary": summary, "offset": offset}))
        os.replace(tmp, FLEET_START)
    except OSError:
        pass


def _still_fleet(pid):
    """Whether <pid> is a live fleet run. A pid taken by another program is not; one `ps`
    could not name is, so a slow machine never calls a healthy run failed."""
    if not hlock._alive(str(pid)):
        return False
    try:
        cmd = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return True
    return not cmd.stdout.strip() or "harness.drivers.fleet" in cmd.stdout


def failed_start(fleet, start=None, out=None):
    """The last fleet run started here while it has no state of its own: the
    fleet writes logs/fleet/state.json only once its setup is done, so until
    then `fleet` (that file) is the run before. {"status": "starting"} while
    its process lives, {"status": "failed", "reason": <its last lines of
    output>} once it is gone, None when it came up or a later run did."""
    try:
        rec = json.loads((start or FLEET_START).read_text())
        at, pid, offset = float(rec["at"]), int(rec["pid"]), int(rec["offset"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if fleet and (fleet.get("started") or 0) >= at:
        return None
    res = {"at": at, "summary": str(rec.get("summary") or "")}
    if _still_fleet(pid):
        return {**res, "status": "starting"}
    try:
        with open(out or FLEET_OUT, "rb") as f:
            f.seek(offset)
            text = f.read(1 << 20).decode(errors="replace")
    except OSError:
        text = ""
    lines = []
    for line in text.splitlines():
        if _START_LINE.match(line):  # a later start's output
            break
        if line.strip():
            lines.append(line)
    return {**res, "status": "failed", "reason": scrub("\n".join(lines[-6:]))[-2000:]}


_START_LINE = re.compile(r"--- \d\d:\d\d:\d\d dashboard: ")


def execute(cmd, verify_pid=None):
    """Run a planned command; return {"ok", "message"}."""
    if cmd.action == "regression.stop":
        sent = []
        for pid in cmd.argv:
            if verify_pid and not verify_pid(int(pid)):
                continue
            try:
                os.kill(int(pid), 15)
                sent.append(pid)
            except ProcessLookupError:
                pass
        return {"ok": bool(sent), "message": f"sent TERM to {', '.join(sent)}" if sent else "it had already exited"}
    if not cmd.detach:
        try:
            p = subprocess.run(
                cmd.argv,
                cwd=ROOT,
                env=_env(cmd),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "message": "no answer in 60 s; see logs/loop.stdout"}
        text = scrub((p.stdout + p.stderr).strip())
        return {"ok": p.returncode == 0, "message": text[-2000:] or f"exit {p.returncode}"}
    cmd.out.parent.mkdir(parents=True, exist_ok=True)
    with open(cmd.out, "ab") as out:
        out.write(f"\n--- {time.strftime('%H:%M:%S')} dashboard: {cmd.summary} ---\n".encode())
        out.flush()
        offset = out.tell()
        p = subprocess.Popen(
            cmd.argv,
            cwd=ROOT,
            env=_env(cmd),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    if cmd.action == "regression.start":
        note_start(p.pid, cmd.summary, offset)
    threading.Thread(target=p.wait, daemon=True).start()  # reap it; never wait on it here
    time.sleep(1.5)
    if p.poll() not in (None, 0):
        try:
            tail = cmd.out.read_text(errors="replace").splitlines()[-8:]
        except OSError:
            tail = []
        return {"ok": False, "message": scrub(f"exited {p.returncode}:\n" + "\n".join(tail))}
    return {"ok": True, "message": f"{cmd.summary}: pid {p.pid}, output in logs/{cmd.out.name}"}


def act(peer, body, procs, verify_pid=None, runner=None, profile=None):
    """Plan, run and audit one request. Raises Refused (also audited)."""
    if not _busy.acquire(blocking=False):
        raise Refused(409, "another control action is still running")
    try:
        try:
            cmd = plan(body, procs, profile)
        except Refused as e:
            audit(peer, body, f"refused {e.code}: {e.msg}")
            raise
        res = (runner or execute)(cmd, verify_pid)
        audit(peer, body, {"argv": cmd.argv, **res})
        return res
    finally:
        _busy.release()
