"""The loop's checkout pushes its own `main` to GitHub (R18).

Since 2026-12-14 the loop runs from its own checkout (/Users/Shared/harnest/harnest), and
everything that lands there (tester and curator suite landings, the nightly regression's
commits) used to stay there. push_main() puts it on GitHub, as Don:

  - nothing new on the loop's side: nothing happens. When GitHub is ahead (Don pushed code),
    the checkout is left behind for Don's `git pull --ff-only` at the next restart: the
    running loop's files never change under it (each item starts from the files as they are then).
  - ahead of GitHub: a plain push. A refused push is retried once after a fresh fetch.
  - diverged: the two are merged in a temporary worktree at GitHub's `main`, outside the
    running checkout, and the merge is pushed. The loop's `main` is then an ancestor of
    GitHub's, so Don's next pull there fast-forwards.

Never a force push. Anything that fails says an [audit] WARNING and leaves the commits
where they are, to be pushed on the next try.
"""

import os
import shutil
import tempfile

from .gitops import git

REMOTE = "origin"
BRANCH = "main"
TRIES = 2
# Where GitHub's main is fetched to: a ref only this code writes (FETCH_HEAD is shared with
# every other fetch in the checkout, and its first line may be another branch).
SYNC_REF = "refs/harnest-sync/main"


class SayOnChange:
    """A say that drops a line equal to the last one it said: an unreachable GitHub or a merge
    that will not go clean is said once, not once a poll."""

    def __init__(self, say):
        self.say, self.last = say, None

    def __call__(self, line):
        if line != self.last:
            self.last = line
            self.say(line)


def _sha(repo, ref):
    p = git("-C", repo, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}")
    return p.stdout.strip() if p.returncode == 0 else ""


def _ancestor(repo, a, b):
    return git("-C", repo, "merge-base", "--is-ancestor", a, b).returncode == 0


def _merge_and_push(repo, local, remote, timeout, say):
    """Merges <local> into <remote> in a temporary worktree and pushes the merge.
    Returns "merged", "conflict" or "rejected"."""
    tmp = tempfile.mkdtemp(prefix="harnest-sync-")
    tree = os.path.join(tmp, "tree")
    try:
        if git("-C", repo, "worktree", "add", "-q", "--detach", tree, remote).returncode != 0:
            say(f"[audit] WARNING: sync: could not make a worktree at {remote[:9]}: {BRANCH} not pushed")
            return "conflict"
        m = git("-C", tree, "merge", "-q", "--no-edit", "-m", f"Merge the loop's {BRANCH} into GitHub's", local)
        if m.returncode != 0:
            git("-C", tree, "merge", "--abort")
            say(
                f"[audit] WARNING: sync: the loop's {BRANCH} ({local[:9]}) and GitHub's ({remote[:9]}) do not merge "
                f"cleanly: not pushed; merge them by hand ({(m.stdout + m.stderr).strip()[:200]})"
            )
            return "conflict"
        merged = git("-C", tree, "rev-parse", "HEAD").stdout.strip()
        p = git("-C", repo, "push", "-q", REMOTE, f"{merged}:refs/heads/{BRANCH}", timeout=timeout)
        return "merged" if p.returncode == 0 else "rejected"
    finally:
        git("-C", repo, "worktree", "remove", "--force", tree)
        shutil.rmtree(tmp, ignore_errors=True)
        git("-C", repo, "worktree", "prune")


def push_main(repo, say, timeout=None):
    """Puts <repo>'s `main` on GitHub. No lock: it pushes exact shas and never moves the local
    `main`, so a landing meanwhile only waits for the next poll. Returns "current" (nothing to
    push), "pushed", "merged", "conflict" or "error"."""
    repo = str(repo)
    for _ in range(TRIES):
        f = git("-C", repo, "fetch", "-q", REMOTE, f"+refs/heads/{BRANCH}:{SYNC_REF}", timeout=timeout)
        if f.returncode != 0:
            say(f"[audit] WARNING: sync: fetch {REMOTE} {BRANCH} failed: {f.stderr.strip()[:200]}; not pushed")
            return "error"
        local, remote = _sha(repo, f"refs/heads/{BRANCH}"), _sha(repo, SYNC_REF)
        if not local or not remote:
            say(f"[audit] WARNING: sync: cannot read {BRANCH} here or on {REMOTE}; not pushed")
            return "error"
        if local == remote or _ancestor(repo, local, remote):
            return "current"
        if _ancestor(repo, remote, local):
            p = git("-C", repo, "push", "-q", REMOTE, f"{local}:refs/heads/{BRANCH}", timeout=timeout)
            if p.returncode == 0:
                say(f"[loop] sync: pushed {BRANCH} {remote[:9]}..{local[:9]} to {REMOTE}")
                return "pushed"
            continue  # refused: GitHub moved meanwhile, fetch again
        r = _merge_and_push(repo, local, remote, timeout, say)
        if r == "merged":
            say(f"[loop] sync: merged the loop's {BRANCH} ({local[:9]}) with {REMOTE}'s ({remote[:9]}) and pushed it")
            return "merged"
        if r == "conflict":
            return "conflict"
    say(f"[audit] WARNING: sync: {REMOTE} refused the push of {BRANCH} {TRIES} times; not pushed, tried again later")
    return "error"
