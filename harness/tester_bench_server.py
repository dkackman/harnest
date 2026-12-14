"""Hold mini-ai for the tester replay bench, deploy a case's commit, put develop back (harnest#432).

The replay deploys old dw commits to a server the live loop also drives, so:
- it takes that server's driver lock (`logs/.driver.lock<sfx>`) and never
  waits for it: a live holder, the loop above all, is a refusal (`Held`);
- a deploy counts only when deploy.sh succeeded, the server's head is the
  commit asked for, and the preflight answers (a case that fails any of
  these is dropped as undeployable);
- `restore` puts `develop` back, checked by branch and sha, before the
  driver lets go. The R17 loop never redeploys a server just because it is
  on an old commit, so a server left here would be verified against.
"""

from __future__ import annotations

from pathlib import Path

from harness import deploy, lock
from harness.deploy_policy import head_sha

LOCK_NAME = "tester-bench"
RESTORE_FAILED = "logs/tester-bench/RESTORE-FAILED"


class Held(Exception):
    pass


def hold(logs: Path, server, say) -> None:
    path = str(Path(logs) / f".driver.lock{server.suffix}")
    if lock.acquire(path, LOCK_NAME, say, held="", wait=False) is None:
        holder = lock._owner(path)
        pid, _, name = holder.partition(" ")
        raise Held(
            f"{server.name} is held by {name or 'an unnamed holder'} (pid {pid}): "
            f"release it from the loop first (logs/stop-after-cycle{server.suffix})"
        )


def release(logs: Path, server) -> bool:
    return lock.release(str(Path(logs) / f".driver.lock{server.suffix}"))


def deploy_commit(server, sha: str, url: str, token: str, say, logs=None) -> tuple[bool, str]:
    ok, head = deploy.run_deploy(server, say, sha, logs)
    got = head_sha(head)
    if not ok or not got or not sha.startswith(got):
        return False, head
    try:
        deploy.preflight(server, url, token)
    except deploy.PreflightError as e:
        say(f"[tester-bench] preflight after deploying {sha[:10]}: {e}")
        return False, head
    return True, head


def restore(server, url: str, token: str, develop_sha: str, say, tries: int = 3, logs=None) -> bool:
    for i in range(tries):
        ok, head = deploy.run_deploy(server, say, "develop", logs)
        branch = (head or "").strip().splitlines()[-1].split("@", 1)[0].strip() if (head or "").strip() else ""
        got = head_sha(head)
        if ok and branch == "develop" and got and develop_sha.startswith(got):
            try:
                deploy.preflight(server, url, token)
                return True
            except deploy.PreflightError as e:
                say(f"[tester-bench] restore {i + 1}/{tries}: preflight: {e}")
        else:
            say(
                f"[tester-bench] restore {i + 1}/{tries}: {server.name} is on '{(head or '').strip()}', not develop @ {develop_sha[:8]}"
            )
    return False
