#!/usr/bin/env python3
"""Run one `dw setup` case on a dw host, for the tester (harnest#458).

    python3 $HARNEST_ROOT/tools/dw-setup/dw-setup.py /tmp/dw-setup-<case>.json

Checks the spec here (the same validate() the host runs, from remote.py beside
this file), then sends it over ssh to `dw-setup-<server>` (the spec's "server",
default lem): the harnest-tester account's ssh alias for its one key on that
host, whose forced command is remote.py (docs/harness/agent-users.md, "13. The
tester's dw setup runner"). Prints the host's JSON result, plus
"runner_current": whether the host's runner is this checkout's remote.py.
Exit 0 when every step ran, 1 when a step failed or the host could not be
reached, 2 when the spec is refused.
"""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REMOTE = os.path.join(HERE, "remote.py")


def load_remote():
    spec = importlib.util.spec_from_file_location("dw_setup_remote", REMOTE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fail(code, msg, **extra):
    print(json.dumps(dict({"error": msg}, **extra), indent=1))
    return code


def main(argv):
    remote = load_remote()
    if len(argv) != 1:
        return fail(2, "usage: dw-setup.py /tmp/dw-setup-<case>.json")
    path = argv[0]
    try:
        with open(path, "rb") as f:
            raw = f.read(remote.SPEC_MAX + 1)
    except OSError as e:
        return fail(2, "cannot read %s: %s" % (path, e))
    try:
        if len(raw) > remote.SPEC_MAX:
            raise remote.SpecError("the spec is over 256 KiB")
        try:
            spec = json.loads(raw.decode("utf-8"))
        except ValueError as e:
            raise remote.SpecError("the spec is not JSON: %s" % e) from None
        remote.validate(spec)
    except remote.SpecError as e:
        return fail(2, str(e))
    host = "dw-setup-" + spec.get("server", "lem")
    setups = sum(1 for s in spec["steps"] if "setup" in s)
    try:
        proc = subprocess.run(
            ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host],
            input=raw,
            capture_output=True,
            timeout=60 + setups * (remote.SETUP_SECS + 10),
        )
    except subprocess.TimeoutExpired:
        return fail(1, "ssh %s did not answer in time" % host)
    out = proc.stdout.decode("utf-8", "replace")
    try:
        result = json.loads(out)
    except ValueError:
        err = proc.stderr.decode("utf-8", "replace").strip()[-2000:]
        return fail(1, "ssh %s exited %d with no JSON result" % (host, proc.returncode), stderr=err, stdout=out[-2000:])
    if "error" in result:
        return fail(2 if proc.returncode == 2 else 1, result["error"])
    with open(REMOTE, "rb") as f:
        mine = hashlib.sha256(f.read()).hexdigest()
    result["runner_current"] = result.get("runner", {}).get("sha256") == mine
    if not result["runner_current"]:
        result["runner_note"] = (
            "the runner on %s is not this checkout's tools/dw-setup/remote.py: Don reinstalls it "
            "(docs/harness/agent-users.md, step 13). Say so in your report." % host
        )
    print(json.dumps(result, indent=1))
    return 0 if result.get("ok") and result.get("cleaned") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
