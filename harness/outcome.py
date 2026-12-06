"""What a session's rendered log says about how it ended: providers.sh's
session_died / session_ran / session_ok and sleep_if_rate_limited, plus
run-regression.sh's REGRESSION-* lines. They read the rendered text, not the
events, because that file ($LAST_SESSION) is the contract both the bash and
the Python drivers write, and a died session has no events to read.
"""

import os
import re
import time

# The regression agent's lines (agents/regression/run-cases.md, step 6). A
# leading bullet or backtick is tolerated: a model writes a list as one. A
# case ID must follow, so "REGRESSION-SKIP: none" is not a skip. The one
# copy: the fleet, the dashboard and the results ledger read these.
_ID = r"([A-Z]+-[A-Z][0-9]+)"
RESULT_RE = re.compile(
    r"^[-*` ]*REGRESSION-RESULT:[ \t]*" + _ID + r"[ \t]+(pass|fail|skip|pending)\b[ \t]*(#\d+)?", re.M
)
SKIP_RE = re.compile(r"^[-*` ]*REGRESSION-SKIP:[ \t\f\v]*" + _ID, re.M)
_DIFFERS_RE = re.compile(r"^[-*` ]*REGRESSION-DIFFERS:[ \t\f\v]*[A-Z]+-[A-Z][0-9]", re.M)


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _has_line(text, prefix):
    return any(line.startswith(prefix) for line in text.splitlines())


def died(path):
    """Ended without a final `usage:` line: the claude process went away
    before its result event. A budget cut-off still has one."""
    t = _read(path)
    return t is not None and not _has_line(t, "usage: ")


def ran(path):
    """Reached its result and was not turned away by a rejected rate limit."""
    t = _read(path)
    return t is not None and _has_line(t, "usage: ") and "rate-limit: status=rejected" not in t


def ok(path):
    """Ran to its own end: a usage line, no non-success result, no rejection."""
    t = _read(path)
    return (
        t is not None
        and _has_line(t, "usage: ")
        and not _has_line(t, "result: ")
        and "rate-limit: status=rejected" not in t
    )


# An api_error result the account itself caused: an expired login, a spend or credit
# limit. Every session after it fails the same way until a human acts, so a driver
# stops handing out work rather than draining its queue through it (harnest#407).
# A rate limit with a reset is not here: sleep_if_rate_limited waits that out.
_ACCOUNT_RE = re.compile(
    r"^result: api_error (.*(?:Failed to authenticate|spend limit|credit balance is too low|Invalid API key).*)$",
    re.M,
)


def account_refused_text(text):
    """The provider's message when the account turned the session away (see
    _ACCOUNT_RE) in a rendered log's <text>, else None."""
    m = _ACCOUNT_RE.search(text or "")
    return m.group(1) if m else None


def account_refused(path):
    """account_refused_text on the rendered log at <path>."""
    return account_refused_text(_read(path))


def aborted(path):
    """The regression role prompt's abort line: the MCP server is unreachable."""
    t = _read(path)
    return t is not None and _has_line(t, "REGRESSION-ABORT:")


def regression_counts(path):
    """(skips, differs) lines the agent listed, each naming a case ID."""
    t = _read(path) or ""
    return len(SKIP_RE.findall(t)), len(_DIFFERS_RE.findall(t))


def rejected_until(path):
    """The resets_epoch of the last rejected rate limit in the log, or None."""
    t = _read(path)
    if not t:
        return None
    last = None
    for line in t.splitlines():
        if "rate-limit: status=rejected" in line:
            last = line
    if last is None:
        return None
    m = re.search(r"resets_epoch=([0-9]+)", last)
    return int(m.group(1)) if m else None


def rejected_until_line(line):
    """resets_epoch on one rendered rate-limit line, or None (0 is none)."""
    m = re.search(r"resets_epoch=([0-9]+)", line or "")
    return int(m.group(1)) or None if m else None


def rejected(path):
    """True when the log holds a rejected rate limit (session_ran's check)."""
    return "rate-limit: status=rejected" in (_read(path) or "")


def sleep_if_rate_limited(path, say, now=time.time, sleep=time.sleep):
    """A session started while the account's limit is rejected returns in
    under a second at $0; sleep until the reset it named, plus a minute,
    instead of relaunching (37 such sessions spun on 2026-09-21). A
    rejection naming no reset (0 or missing) sleeps RATE_LIMIT_FALLBACK_SECS
    (300), never nothing. True when the session was rejected: the wait is
    over and the attempt should run again."""
    if not rejected(path):
        return False
    epoch = rejected_until(path)
    if not epoch:
        wait = int(os.environ.get("RATE_LIMIT_FALLBACK_SECS") or 300)
        say(f"[loop] rate limit rejected with no reset time; sleeping {wait}s")
        sleep(wait)
        return True
    wait = epoch + 60 - int(now())
    if wait > 0:
        say(
            f"[loop] rate limit rejected; sleeping {wait}s until {time.strftime('%H:%M:%S', time.localtime(epoch))} + 60s"
        )
        sleep(wait)
    return True
