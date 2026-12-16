#!/usr/bin/env python3
"""The tester's `dw setup` runner, on the dw host (harnest#458).

Installed root-owned on the host and run only as the forced command of the
`harnest-tester` account's one ssh key there:

    command="/usr/bin/python3 /usr/local/libexec/harnest/dw-setup-remote.py
             --checkout /home/don/diffusers-workflow",restrict ssh-ed25519 ...

It reads one case spec (JSON) on stdin, makes a fresh temporary HOME, runs the
steps in it, prints one JSON result on stdout, and deletes the HOME. The spec
is data only: it cannot name a command, a seed outside .cursor, .gemini, .codex
or a plain dir of that HOME (no dotfile something reads at start-up), a `stat`
outside <checkout>/venv/bin, or a `dw setup` flag outside SETUP_FLAGS. `dw setup` runs
with HOME set to the temporary dir, CODEX_HOME and every XDG_* unset, no GPU
(CUDA_VISIBLE_DEVICES empty), and a short fixed PATH. The account is not Don's,
so it cannot write the checkout or touch the running dw-serve, and an install
run must say --no-service and --no-open, so setup never installs or starts a
service of its own.

Spec:
    {"case": "C-F1665",
     "steps": [
       {"write": ".cursor/mcp.json", "content": "{...}"},   # a file under HOME
       {"mkdir": ".gemini"},                                 # a dir under HOME
       {"remove": ".cursor/mcp.json"},                       # a file or tree under HOME
       {"setup": ["--yes", "--no-service", "--no-desktop", "--no-code", "--no-open",
                  "--clients", "cursor"]},                   # <checkout>/venv/bin/dw setup ...
       {"setup": ["--status", "--json"], "codex_home": "alt"},  # with CODEX_HOME=<HOME>/alt
       {"stat": "/home/don/diffusers-workflow/venv/bin/dw-mcp"}  # a path in <checkout>/venv/bin
     ]}

Result: {"runner": {...}, "case", "home", "steps": [...], "ok", "cleaned"}. A
`setup` step returns argv, exit, stdout, stderr and the HOME's tree before and
after: each path under HOME with its type, and for a file its size, mode,
sha256, (UTF-8, at most 64 KiB) its text, and for a .json or .toml file whether
it parses. Every other step returns the tree after it. A spec the runner refuses prints {"error": ...} and exits 2.
"""

import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile

VERSION = 1
SPEC_MAX = 256 * 1024
CONTENT_MAX = 64 * 1024
TEXT_MAX = 64 * 1024
TEXT_BUDGET = 1024 * 1024
OUT_MAX = 64 * 1024
MAX_STEPS = 60
MAX_SETUPS = 20
SETUP_SECS = 120
PATH_MAX = 200
CASE_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
SERVER_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
CLIENTS_RE = re.compile(r"[a-z][a-z,]{0,63}")
# `dw setup`'s flags a case may pass (dw/setup_cli.py); --clients takes a value
SETUP_FLAGS = ("--yes", "--no-service", "--no-desktop", "--no-code", "--no-open", "--status", "--uninstall", "--json")
OPS = ("write", "mkdir", "remove", "setup", "stat")
# where a seed may go: the clients' config dirs, or a plain (non-dot) dir such as a
# CODEX_HOME. Never a dotfile or dot dir anything else reads at start-up (.local's
# site-packages, .config, .gitconfig, a shell rc): those would run code in dw setup.
SEED_DIRS = (".cursor", ".gemini", ".codex")
PLAIN_RE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")


class SpecError(Exception):
    pass


def rel_path(p):
    """A path under HOME: relative, plain components, no `..`."""
    if not isinstance(p, str) or not p or len(p) > PATH_MAX:
        raise SpecError("a path under HOME is a non-empty string of at most %d characters: %r" % (PATH_MAX, p))
    if p.startswith("/") or "\\" in p or "\0" in p:
        raise SpecError("a path under HOME is relative, with / between parts: %r" % p)
    parts = p.split("/")
    if any(part in ("", ".", "..") or len(part) > 100 for part in parts):
        raise SpecError("a path under HOME has no empty, . or .. part: %r" % p)
    return parts


def seed_path(p):
    """A path a write, mkdir or remove may name: under .cursor, .gemini or .codex, or
    under a first part with no leading dot (a dir for CODEX_HOME)."""
    parts = rel_path(p)
    if parts[0] not in SEED_DIRS and not (PLAIN_RE.fullmatch(parts[0]) and len(parts) >= 1):
        raise SpecError(
            "a seed goes under %s or a plain (non-dot) dir, never another dotfile: %r" % (", ".join(SEED_DIRS), p)
        )
    return parts


def setup_args(args):
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise SpecError("setup takes a list of dw setup's flags (strings)")
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--clients":
            if i + 1 >= len(args) or not CLIENTS_RE.fullmatch(args[i + 1]):
                raise SpecError("--clients takes a comma list of lower-case names")
            i += 2
            continue
        if a.startswith("--clients="):
            if not CLIENTS_RE.fullmatch(a[len("--clients=") :]):
                raise SpecError("--clients takes a comma list of lower-case names")
        elif a not in SETUP_FLAGS:
            raise SpecError("dw setup flag %r is not one a case may pass (%s, --clients)" % (a, ", ".join(SETUP_FLAGS)))
        i += 1
    if "--status" not in args and "--uninstall" not in args:
        missing = [f for f in ("--no-service", "--no-open") if f not in args]
        if missing:
            raise SpecError(
                "an install run passes --no-service and --no-open (missing %s): the runner never "
                "installs a service or opens a browser on the host" % ", ".join(missing)
            )


def validate(spec):
    """Raise SpecError unless spec is a case the runner will run."""
    if not isinstance(spec, dict):
        raise SpecError("the spec is a JSON object")
    extra = set(spec) - {"case", "steps", "server"}
    if extra:
        raise SpecError("unknown spec key(s): %s" % ", ".join(sorted(extra)))
    if not isinstance(spec.get("case"), str) or not CASE_RE.fullmatch(spec["case"]):
        raise SpecError("case is the case id (letters, digits, _ and -)")
    if "server" in spec and (not isinstance(spec["server"], str) or not SERVER_RE.fullmatch(spec["server"])):
        raise SpecError("server is a server name from targets/dw/profile.toml")
    steps = spec.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise SpecError("steps is a list of 1 to %d steps" % MAX_STEPS)
    setups = 0
    for n, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise SpecError("step %d is not an object" % n)
        ops = [k for k in step if k in OPS]
        if len(ops) != 1:
            raise SpecError("step %d has exactly one of %s" % (n, ", ".join(OPS)))
        op = ops[0]
        allowed = {op, "content"} if op == "write" else {op, "codex_home"} if op == "setup" else {op}
        if set(step) - allowed:
            raise SpecError("step %d (%s) has unknown key(s): %s" % (n, op, ", ".join(sorted(set(step) - allowed))))
        if op in ("write", "mkdir", "remove"):
            seed_path(step[op])
        if op == "write":
            c = step.get("content")
            if not isinstance(c, str) or len(c.encode("utf-8")) > CONTENT_MAX:
                raise SpecError("step %d: write's content is a string of at most 64 KiB" % n)
        if op == "setup":
            setup_args(step["setup"])
            if "codex_home" in step:
                rel_path(step["codex_home"])
            setups += 1
        if op == "stat":
            p = step["stat"]
            if not isinstance(p, str) or not p.startswith("/") or "\0" in p or ".." in p.split("/"):
                raise SpecError("step %d: stat takes an absolute path in the checkout's venv/bin, with no .." % n)
    if setups > MAX_SETUPS:
        raise SpecError("at most %d setup steps in one case" % MAX_SETUPS)


def under_home(home, parts, make_parents):
    """The path of parts under home, refusing a symlink on the way."""
    cur = home
    for part in parts[:-1]:
        cur = os.path.join(cur, part)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            if not make_parents:
                return os.path.join(home, *parts)  # absent: nothing under it to follow
            os.mkdir(cur, 0o755)
            continue
        if not stat.S_ISDIR(st.st_mode):
            raise SpecError("%s is not a plain directory (a symlink or a file)" % cur[len(home) + 1 :])
    return os.path.join(cur, parts[-1])


def parses(name, data):
    """(True, None) or (False, why) for a .json or .toml file; None for any other."""
    try:
        if name.endswith(".json"):
            json.loads(data.decode("utf-8"))
        elif name.endswith(".toml"):
            try:
                import tomllib
            except ImportError:
                return None
            tomllib.loads(data.decode("utf-8"))
        else:
            return None
    except Exception as e:  # any parse failure is the answer
        return False, "%s: %s" % (type(e).__name__, str(e)[:300])
    return True, None


def tree(home, budget):
    """Every path under home: type, and for a file size, mode, sha256 and text."""
    out = {}
    for root, dirs, files in os.walk(home, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + files):
            full = os.path.join(root, name)
            rel = full[len(home) + 1 :]
            st = os.lstat(full)
            if stat.S_ISLNK(st.st_mode):
                out[rel] = {"type": "symlink", "target": os.readlink(full)}
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = {"type": "dir", "mode": oct(st.st_mode & 0o7777)}
            elif stat.S_ISREG(st.st_mode):
                with open(full, "rb") as f:
                    data = f.read()
                entry = {
                    "type": "file",
                    "size": len(data),
                    "mode": oct(st.st_mode & 0o7777),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
                parsed = parses(name, data)
                if parsed is not None:
                    entry["parses"] = parsed[0]
                    if parsed[1]:
                        entry["parse_error"] = parsed[1]
                if len(data) <= TEXT_MAX and budget[0] >= len(data):
                    try:
                        entry["text"] = data.decode("utf-8")
                        budget[0] -= len(data)
                    except UnicodeDecodeError:
                        pass
                out[rel] = entry
            else:
                out[rel] = {"type": "other"}
    return out


def cut(data):
    text = data.decode("utf-8", "replace")
    return text if len(text) <= OUT_MAX else text[:OUT_MAX] + "\n[cut at %d characters]" % OUT_MAX


def setup_env(home, codex_home=None):
    # no GPU: setup needs none, and importing dw would otherwise open a CUDA context beside the server's
    env = {
        "HOME": home,
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "TMPDIR": home,
        "CUDA_VISIBLE_DEVICES": "",
        # nothing under HOME is read as code or config at start-up
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
    }
    for k in ("USER", "LOGNAME"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    if codex_home:  # a path under HOME, which need not exist (C-F1672)
        env["CODEX_HOME"] = os.path.join(home, codex_home)
    return (
        env  # CODEX_HOME unless the step names one, XDG_*, DW_* and the rest of the caller's environment are not passed
    )


def run_setup(dw, home, args, codex_home=None):
    proc = subprocess.Popen(
        [dw, "setup"] + args,
        cwd="/",  # not the seeded tree: nothing is imported from the working dir
        env=setup_env(home, codex_home),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=SETUP_SECS)
        return proc.returncode, cut(out), cut(err), False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate()
        return None, cut(out), cut(err), True


def stat_path(checkout, p):
    """exists/type/executable of a path in <checkout>/venv/bin (where setup's dw-mcp
    lives), never elsewhere: the tester does not see dw's source tree."""
    norm = os.path.normpath(p)
    bindir = os.path.join(checkout, "venv", "bin")
    if not norm.startswith(bindir + "/"):
        raise SpecError("stat takes a path in %s: %r" % (bindir, p))
    try:
        st = os.stat(norm)
    except OSError:
        return {"path": p, "exists": False}
    kind = "dir" if stat.S_ISDIR(st.st_mode) else "file" if stat.S_ISREG(st.st_mode) else "other"
    return {
        "path": p,
        "exists": True,
        "type": kind,
        "symlink": os.path.islink(norm),
        "realpath": os.path.realpath(norm),
        "executable": kind == "file" and os.access(norm, os.X_OK),
    }


def deployed(checkout):
    """The checkout's HEAD commit, read from .git without running git."""
    try:
        git = os.path.join(checkout, ".git")
        with open(os.path.join(git, "HEAD")) as f:
            head = f.read().strip()
        if not head.startswith("ref: "):
            return head
        ref = head[5:]
        try:
            with open(os.path.join(git, ref)) as f:
                return f.read().strip()
        except FileNotFoundError:
            with open(os.path.join(git, "packed-refs")) as f:
                for line in f:
                    if line.rstrip().endswith(" " + ref):
                        return line.split()[0]
    except OSError:
        pass
    return None


def remove_tree(path):
    def retry(func, p, _exc):
        try:
            os.chmod(os.path.dirname(p), 0o700)
            os.chmod(p, 0o700)
        except OSError:
            pass
        func(p)

    shutil.rmtree(path, onerror=retry)


def run(spec, checkout):
    dw = os.path.join(checkout, "venv", "bin", "dw")
    with open(os.path.abspath(__file__), "rb") as f:
        me = hashlib.sha256(f.read()).hexdigest()
    result = {
        "runner": {"version": VERSION, "sha256": me, "checkout": checkout, "deployed": deployed(checkout), "dw": dw},
        "case": spec["case"],
    }
    home = os.path.realpath(tempfile.mkdtemp(prefix="dw-setup-"))
    result["home"] = home
    budget = [TEXT_BUDGET]
    steps, ok = [], True
    try:
        for n, step in enumerate(spec["steps"], 1):
            op = next(k for k in step if k in OPS)
            rec = {"step": n, "op": op}
            try:
                if op == "write":
                    path = under_home(home, seed_path(step["write"]), True)
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        f.write(step["content"])
                    rec["path"] = step["write"]
                elif op == "mkdir":
                    path = under_home(home, seed_path(step["mkdir"]), True)
                    if not os.path.isdir(path) or os.path.islink(path):
                        os.mkdir(path, 0o755)
                    rec["path"] = step["mkdir"]
                elif op == "remove":
                    path = under_home(home, seed_path(step["remove"]), False)
                    if os.path.isdir(path) and not os.path.islink(path):
                        remove_tree(path)
                    elif os.path.lexists(path):
                        os.unlink(path)
                    else:
                        rec["absent"] = True
                    rec["path"] = step["remove"]
                elif op == "setup":
                    rec["argv"] = ["dw", "setup"] + step["setup"]
                    rec["before"] = tree(home, budget)
                    if "codex_home" in step:
                        rec["codex_home"] = os.path.join(home, step["codex_home"])
                    code, out, err, timed_out = run_setup(dw, home, step["setup"], step.get("codex_home"))
                    rec.update({"exit": code, "stdout": out, "stderr": err})
                    if timed_out:
                        rec["timeout_secs"] = SETUP_SECS
                elif op == "stat":
                    rec["stat"] = stat_path(checkout, step["stat"])
                if op != "stat":
                    rec["after"] = tree(home, budget)
            except (SpecError, OSError) as e:
                rec["error"] = str(e)
                ok = False
            steps.append(rec)
            if not ok:
                break
    finally:
        remove_tree(home)
        result["cleaned"] = not os.path.lexists(home)
    result["steps"] = steps
    result["ok"] = ok
    return result


def main(argv):
    if len(argv) != 2 or argv[0] != "--checkout":
        print(json.dumps({"error": "usage: remote.py --checkout <dw checkout> < spec.json"}))
        return 2
    checkout = os.path.normpath(argv[1])
    raw = sys.stdin.buffer.read(SPEC_MAX + 1)
    try:
        if len(raw) > SPEC_MAX:
            raise SpecError("the spec is over 256 KiB")
        try:
            spec = json.loads(raw.decode("utf-8"))
        except ValueError as e:
            raise SpecError("the spec is not JSON: %s" % e) from None
        validate(spec)
    except SpecError as e:
        print(json.dumps({"error": str(e)}))
        return 2
    print(json.dumps(run(spec, checkout), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
