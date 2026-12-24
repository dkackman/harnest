"""A server's state as the driver sees it: what it runs, whether it answers,
and how it is deployed. ssh and curl stay subprocesses (the test seams).
A port of providers.sh's deployed_head, target_health, target_preflight
and deploy_cmd.
"""

import contextlib
import json
import os
import signal
import subprocess

from .profile import short_host

SSH_OPTS = ["-o", "ConnectTimeout=8", "-o", "BatchMode=yes"]
SSH_TIMEOUT = 20


def ssh_error(server):
    """Why `ssh <host> true` fails from a child process, the way a session's
    deploy and the agents' own ssh would run it (harnest#419), or None when the
    server answers. A local server needs no ssh."""
    if server.local:
        return None
    try:
        p = subprocess.run(
            ["ssh", *SSH_OPTS, server.host, "true"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=SSH_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return f"no answer in {SSH_TIMEOUT}s"
    except OSError as e:
        return str(e)
    if p.returncode == 0:
        return None
    # One line, and its end: ssh prints the cause after any warnings.
    return f"exit {p.returncode}: {' '.join(p.stderr.split())[-300:] or 'no error output'}"


def ssh_ok(server) -> bool:
    return ssh_error(server) is None


def deployed_head(server):
    """ "<branch> @ <sha>" the server's checkout is on, or "unknown". The
    checkout is what the server runs: only deploy.sh moves it."""
    cmd = f'cd {server.dir} && echo "$(git branch --show-current) @ $(git rev-parse --short HEAD)"'
    # A local server's checkout is read here; ~ is the remote shell's on ssh.
    argv = (
        ["bash", "-c", cmd.replace("~", os.path.expanduser("~"), 1)]
        if server.local
        else ["ssh", *SSH_OPTS, server.host, cmd]
    )
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    out = p.stdout.rstrip("\n")
    if p.returncode != 0:
        return (out + "\nunknown") if out else "unknown"
    return out


def deploy_cmd(server, branch="develop"):
    """The line prompts and the log show for a deploy."""
    return f"ssh -o ConnectTimeout=8 -o BatchMode=yes {server.host} '{server.dir}/scripts/deploy.sh {branch}'"


DEPLOY_TIMEOUT = 1800


def _deploy_proc(argv, timeout=DEPLOY_TIMEOUT):
    """<argv> in a session of its own, so a Ctrl-C or SIGHUP to the driver's
    terminal never reaches a deploy mid-restart; past <timeout> its whole
    group is killed. Returns (rc, output)."""
    p = subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(p.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.communicate(timeout=5)
        raise
    return p.returncode, out or ""


def run_deploy(server, say, branch="develop", logs=None):
    """deploy_target: run the deploy line in a session of its own, say its
    last 3 output lines, and return (ok, deployed_head). logs, if given,
    gets .deploy<sfx>.out (the server's suffix: one file per server)."""
    try:
        rc, out = _deploy_proc(["bash", "-c", deploy_cmd(server, branch)])
        ok = rc == 0
    except (OSError, subprocess.TimeoutExpired) as e:
        out, ok = f"deploy did not run: {e}", False
    if logs:
        try:
            with open(os.path.join(logs, f".deploy{getattr(server, 'suffix', '')}.out"), "w") as f:
                f.write(out)
        except OSError:
            pass
    for line in out.rstrip("\n").splitlines()[-3:]:
        say(f"[loop:deploy] {line}")
    return ok, deployed_head(server)


def health_json(url, token):
    """The server's /api/health as a dict when it answers ok, else None."""
    base = url.rstrip("/")
    if base.endswith("/mcp"):
        base = base[:-4]
    try:
        p = subprocess.run(
            ["curl", "-s", "-m", "5", "-H", "@-", f"{base}/api/health"],
            input=f"Authorization: Bearer {token}\n",
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    try:
        h = json.loads(p.stdout)
    except ValueError:
        return None
    if not isinstance(h, dict) or h.get("status") != "ok":
        return None
    return h


def running_job(url, token):
    """The id of a job the server is running, or "" when it runs none or
    doesn't answer (deploy.sh's own check, made before it touches the box)."""
    h = health_json(url, token)
    workers = h.get("workers") if h else None
    for w in [h, *workers] if isinstance(workers, list) else [h]:
        if isinstance(w, dict) and w.get("current_job"):
            return str(w["current_job"])
    return ""


def health(url, token):
    """ "<device> on <hostname>" from the server's /api/health, or None when
    nothing answers ok."""
    h = health_json(url, token)
    if h is None:
        return None

    def s(v):
        return "null" if v is None else (v if isinstance(v, str) else json.dumps(v))

    return f"{s(h.get('device'))} on {s(h.get('hostname'))}"


class PreflightError(Exception):
    pass


def preflight(server, url, token):
    """For a secondary server: "<device> on <host>" when a server answers at
    <url> and names the server's own host. A tunnel or a stale DW_URL that
    reaches another box would otherwise run every level there."""
    got = health(url, token)
    if got is None:
        raise PreflightError(
            f"no dw server answering at {url} (DW_TARGET={server.name}): scripts/testbed.sh {server.name} start"
        )
    host = got.rsplit(" on ", 1)[-1]
    if short_host(host) != short_host(server.host):
        raise PreflightError(
            f"the server at {url} is {host}, not {server.host}: DW_TARGET={server.name} runs only against that host"
        )
    return got
