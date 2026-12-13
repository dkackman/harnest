"""Runs agent-settings/hooks/guard.py once per request, as a fresh process would, without
paying Python's start-up, the stdlib imports and the compile of guard.py each time.

tests/test-guard.sh starts it with two FIFOs and a request directory. For each line (a call number) on the
request FIFO it forks a child that takes the request's cwd, environment (env -0), argv and
stdin, re-imports the harness's own modules (lib/: they may read the environment at import),
runs guard.py's code as __main__ (stdin a pipe, as a hook's is) with stdout and stderr to files, and exits with its status;
the parent answers the child's exit code on the reply FIFO. A child per row keeps rows apart:
nothing one row does reaches the next.

    python3 tests/guard-runner.py <guard.py> <request-fifo> <reply-fifo> <request-dir>
"""

import io
import os
import sys


def main():
    guard, req_fifo, reply_fifo, d = sys.argv[1:5]
    guard = os.path.abspath(guard)
    code = compile(open(guard).read(), guard, "exec")
    lib = os.path.realpath(os.path.join(os.path.dirname(guard), "..", "..", "lib"))
    # Warm the imports and re's cache in the parent with one throwaway call (guard.py runs
    # main() at module level): an empty input, output dropped, its exit caught.
    sys.path.insert(0, lib)
    real = sys.argv, sys.stdin, sys.stdout, sys.stderr
    try:
        sys.argv = [guard, "implementer"]
        sys.stdin = io.StringIO("{}")
        sys.stdout = sys.stderr = io.StringIO()
        exec(code, {"__name__": "__main__", "__file__": guard})
    except SystemExit:
        pass
    finally:
        sys.argv, sys.stdin, sys.stdout, sys.stderr = real
    local = [n for n, m in sys.modules.items() if (getattr(m, "__file__", None) or "").startswith(lib + os.sep)]
    with open(req_fifo) as req, open(reply_fifo, "w") as reply:
        for line in req:
            pid = os.fork()
            if pid == 0:
                os._exit(child(code, guard, d, local))
            _, status = os.waitpid(pid, 0)
            # the request's own number back, so a caller that ever reads another call's
            # answer (out of step) fails loudly instead of taking it
            reply.write(f"{line.strip()} {os.waitstatus_to_exitcode(status)}\n")
            reply.flush()


def child(code, guard, d, local):
    try:
        with open(os.path.join(d, "cwd")) as f:
            os.chdir(f.read())
        with open(os.path.join(d, "env"), "rb") as f:
            env = dict(e.split(b"=", 1) for e in f.read().split(b"\0") if b"=" in e)
        os.environ.clear()
        os.environ.update({k.decode(): v.decode() for k, v in env.items()})
        with open(os.path.join(d, "argv")) as f:
            argv = f.read().split("\n")[:-1]
        # stdin is a pipe, as a hook's is (a file would let /dev/stdin be read twice), fed by
        # a writer of its own so input past the pipe buffer cannot block
        with open(os.path.join(d, "stdin"), "rb") as f:
            data = f.read()
        r, w = os.pipe()
        if os.fork() == 0:
            os.close(r)
            with os.fdopen(w, "wb") as out:
                try:
                    out.write(data)
                except BrokenPipeError:
                    pass
            os._exit(0)
        os.close(w)
        os.dup2(r, 0)
        os.close(r)
        for n, fd in (("stdout", 1), ("stderr", 2)):
            os.dup2(os.open(os.path.join(d, n), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), fd)
        sys.stdin = open(0, closefd=False)
        sys.stdout = open(1, "w", closefd=False)
        sys.stderr = open(2, "w", closefd=False)
        for n in local:
            sys.modules.pop(n, None)
        sys.argv = [guard, *argv]
        exec(code, {"__name__": "__main__", "__file__": guard})
        rc = 0
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        if not isinstance(e.code, int) and e.code is not None:
            print(e.code, file=sys.stderr)
    except BaseException:
        import traceback

        traceback.print_exc()
        rc = 1
    sys.stdout.flush()
    sys.stderr.flush()
    return rc


if __name__ == "__main__":
    main()
