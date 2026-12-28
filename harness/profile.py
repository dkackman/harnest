"""The target profile (targets/<target>/profile.toml) and the server a run
talks to.

R8's vocabulary: a *target* is the product under test (dw), a *server* one
deployment of it (lem, mini-ai). harnest#15 called a server a "target", and
that name survives where it is a contract: the DW_TARGET knob, the
HARNEST_TARGET env the guard reads, the `target:` labels, and every state
file name.
"""

import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import REPO

DEFAULT_TARGET = "dw"


class ProfileError(Exception):
    """A bad profile, or a knob that doesn't fit it. The message is what the
    bash drivers print on stderr for the same mistake."""


@dataclass(frozen=True)
class Server:
    name: str
    host: str
    dir: str  # the checkout on the host, ~-relative for the remote shell
    backend: str
    port: int
    primary: bool
    token_env: str = ""
    regression_all: tuple = ()
    regression_skip_cases: tuple = ()
    transport: str = "ssh"  # ssh, or local: this machine, no ssh
    url: str = ""  # the MCP endpoint, when not http://<host>:<port>/mcp
    loop: bool = True  # false: regression only; the bash drivers don't know it
    lanes: int = 1
    speed: float = 1.0
    downloads: bool = False
    max_model_gb: float = 0  # 0: no limit
    heavy: bool = True
    deny_models: tuple = ()
    clone_suffix_: object = None
    loop_gpu_slots: int = 1  # R17: loop sessions that may run jobs on it at once
    home: str = ""  # R18: Don's home on the host, what `~` in dir means there
    hf_cache: str = ""  # R18: the host's Hugging Face cache, which its agent user may read

    @property
    def remote_dir(self):
        """dir with `~` as Don's home: what a prompt names, since an agent
        user reaching the host has a `~` of its own (R18)."""
        if self.home and (self.dir == "~" or self.dir.startswith("~/")):
            return self.home + self.dir[1:]
        return self.dir

    @property
    def suffix(self):
        """Appended to state files and the driver lock: "" for the primary,
        so every name a running lem loop holds is unchanged."""
        return "" if self.primary else f".{self.name}"

    @property
    def clone_suffix(self):
        """Appended to the agents' clones (dw-agent-mini-ai, ...)."""
        if self.clone_suffix_ is not None:
            return self.clone_suffix_
        return "" if self.primary else f"-{self.name}"

    @property
    def local(self):
        return self.transport == "local"


@dataclass(frozen=True)
class Level:
    name: str
    file: str
    implies: str = ""


@dataclass
class Profile:
    raw: dict
    servers: list = field(default_factory=list)
    levels: list = field(default_factory=list)
    sets: dict = field(default_factory=dict)  # [suite.sets]: name -> level names

    def get(self, dotted, default=None):
        cur = self.raw
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def server(self, name):
        for s in self.servers:
            if s.name == name:
                return s
        names = " ".join(s.name for s in self.servers)
        raise ProfileError(f"DW_TARGET must be one of: {names} (got '{name}')")

    def level(self, name):
        for lv in self.levels:
            if lv.name == name:
                return lv
        return None

    def choices(self):
        """Every name a regression driver takes: the levels, the sets, all."""
        return [lv.name for lv in self.levels] + list(self.sets) + ["all"]

    def expand(self, name):
        """The level names <name> runs, in order: a level is itself, a set
        its members (read from the profile, so a case added to a member's
        suite file is in the set too), `all` every level. None when unknown."""
        if name == "all":
            return [lv.name for lv in self.levels]
        if name in self.sets:
            return list(self.sets[name])
        return [name] if self.level(name) else None


def load(target=None, path=None):
    """The profile for <target> (HARNEST_PROFILE names a file instead, for
    tests and a second target)."""
    if path is None:
        path = os.environ.get("HARNEST_PROFILE") or REPO / "targets" / (target or DEFAULT_TARGET) / "profile.toml"
    path = Path(path)
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ProfileError(f"profile {path}: {e}") from e
    servers = []
    for i, s in enumerate(raw.get("servers", [])):
        try:
            servers.append(
                Server(
                    name=s["name"],
                    host=s["host"],
                    dir=s["dir"],
                    backend=s["backend"],
                    port=int(s.get("port", 8765)),
                    primary=(i == 0),
                    token_env=s.get("token_env") or "DW_TOKEN_" + re.sub(r"[^A-Z0-9]", "_", s["name"].upper()),
                    regression_all=tuple(s.get("regression_all", ())),
                    regression_skip_cases=tuple(s.get("regression_skip_cases", ())),
                    transport=s.get("transport", "ssh"),
                    url=s.get("url", ""),
                    loop=bool(s.get("loop", True)),
                    lanes=int(s.get("lanes", 1)),
                    speed=float(s.get("speed", 1.0)),
                    downloads=bool(s.get("downloads", False)),
                    max_model_gb=float(s.get("max_model_gb", 0)),
                    heavy=bool(s.get("heavy", True)),
                    deny_models=tuple(s.get("deny_models", ())),
                    clone_suffix_=s.get("clone_suffix"),
                    loop_gpu_slots=int(s.get("loop_gpu_slots", 1)),
                    home=s.get("home", ""),
                    hf_cache=s.get("hf_cache", ""),
                )
            )
        except (KeyError, TypeError, ValueError) as e:
            raise ProfileError(f"profile {path}: server {i}: {e}") from e
        if servers[-1].transport not in ("ssh", "local"):
            raise ProfileError(f"profile {path}: server {servers[-1].name}: transport must be ssh or local")
        if servers[-1].loop_gpu_slots < 1:
            raise ProfileError(f"profile {path}: server {servers[-1].name}: loop_gpu_slots must be at least 1")
        if servers[-1].lanes < 1:
            raise ProfileError(f"profile {path}: server {servers[-1].name}: lanes must be at least 1")
    if not servers:
        raise ProfileError(f"profile {path}: no [[servers]]")
    levels = [
        Level(name=lv["name"], file=lv["file"], implies=lv.get("implies", ""))
        for lv in raw.get("suite", {}).get("levels", [])
    ]
    names = {lv.name for lv in levels}
    sets = {}
    for name, members in raw.get("suite", {}).get("sets", {}).items():
        if name in names or name == "all":
            raise ProfileError(f"profile {path}: suite set {name}: the name is taken by a level")
        if not isinstance(members, list) or not members or not set(members) <= names:
            raise ProfileError(f"profile {path}: suite set {name}: must list levels from [[suite.levels]]")
        sets[name] = tuple(members)
    return Profile(raw=raw, servers=servers, levels=levels, sets=sets)


_ENV_KEY = re.compile(r"DW_TOKEN(_[A-Z0-9_]*)?")


def clone_dir(path, environ=None):
    """A [clones] path (with its suffix): ~-expanded as always, or, with the code
    roles as agent users (R18, AGENT_USERS=all), AGENT_ROOT/clones/<its last name>,
    since the agents can't search /Users/don. At `consumer` the clones stay put: only
    the tester runs as an agent, and it reads the plugin export. A knob that names a
    clone (SOURCE_DIR, ...) is used as given, never passed through here."""
    from . import agent_user

    if agent_user.mode(environ) != "all":
        return os.path.expanduser(path)
    return os.path.join(agent_user.root(environ), "clones", os.path.basename(path.rstrip("/")))


def mirror_dir(path, environ=None):
    """The bare mirror of a [clones] path: with the code roles as agent users (R18,
    AGENT_USERS=all), AGENT_ROOT/mirror/<its last name>.git; otherwise <path> as
    clone_dir gives it."""
    from . import agent_user

    if agent_user.mode(environ) != "all":
        return clone_dir(path, environ)
    return os.path.join(agent_user.root(environ), "mirror", os.path.basename(path.rstrip("/")) + ".git")


def history_dir(path, environ=None):
    """A dw clone to read history from, or make a worktree of, for a tool Don runs: SOURCE_DIR
    as given; else his bare mirror of <path> (a [clones] path) where there is one, whatever
    AGENT_USERS is, since only he can write it; else <path>. Its branches are origin/* in
    each. The clones under AGENT_ROOT are the agent's, and no tool of Don's runs git there."""
    from . import agent_user

    e = os.environ if environ is None else environ
    if e.get("SOURCE_DIR"):
        return os.path.expanduser(e["SOURCE_DIR"])
    mirror = os.path.join(agent_user.root(e), "mirror", os.path.basename(path.rstrip("/")) + ".git")
    return mirror if os.path.isdir(mirror) else os.path.expanduser(path)


def load_env_file(path=None, environ=None, warn=None):
    """The secrets file into <environ> (os.environ by default), the way
    providers.sh's load_env_file reads it: HARNEST_ENV_FILE, default .env at
    the harness root; `KEY=value` lines, an optional `export `, `#` comments,
    one pair of matching quotes stripped; only DW_TOKEN and DW_TOKEN_* keys,
    any other ignored with a warning; a variable already set wins."""
    e = os.environ if environ is None else environ
    if path is None:
        path = e.get("HARNEST_ENV_FILE") or REPO / ".env"
    if warn is None:
        warn = lambda m: print(m, file=__import__("sys").stderr)
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.split("\n"):
        line = line.rstrip("\r").lstrip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :]
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key, val = key.rstrip(), val.strip()
        if not key.startswith("DW_TOKEN") or not (key == "DW_TOKEN" or key.startswith("DW_TOKEN_")):
            warn(f"{path}: '{key}' ignored: only DW_TOKEN and DW_TOKEN_* are read from it")
            continue
        if not _ENV_KEY.fullmatch(key):
            warn(f"{path}: '{key}' ignored: not a variable name")
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if not e.get(key):
            e[key] = val


def resolve_token(server, environ=None):
    """The server's Bearer token, from the environment (after the secrets
    file, load_env_file): its own variable (token_env, e.g.
    DW_TOKEN_MINI_AI), else DW_TOKEN. No token is read from the profile."""
    e = os.environ if environ is None else environ
    if environ is None:
        load_env_file()
    token = e.get(server.token_env) or e.get("DW_TOKEN")
    if not token:
        raise ProfileError(
            f"no MCP token for DW_TARGET={server.name}: set {server.token_env} "
            "(or DW_TOKEN) in the environment; no token is kept in the repo"
        )
    return token


def url_host(url):
    """The host part of a URL ([::1] unbracketed)."""
    h = url.split("://", 1)[1] if "://" in url else url
    h = h.split("/", 1)[0]
    if h.startswith("["):
        return h[1:].split("]", 1)[0]
    return h.split(":", 1)[0]


def short_host(name):
    """A hostname lowercased and cut at its first dot: /api/health says
    "Mac-mini.lan", hostname(1) may say "Mac-mini" or "mac-mini.local"."""
    return name.split(".", 1)[0].lower()


def resolve_url(server, dw_url=""):
    """The server's MCP endpoint: DW_URL when set, else its own. A DW_URL
    naming another host is refused on a secondary server: one left over
    from a lem run would send this server's run at lem, under this
    server's lock, while lem's loop deploys to it."""
    url = dw_url or server.url or f"http://{server.host}:{server.port}/mcp"
    host = short_host(url_host(url))
    if server.local and host in ("localhost", "127", "::1"):
        return url
    if not server.primary and host != short_host(server.host):
        raise ProfileError(
            f"DW_TARGET={server.name} needs a DW_URL on {server.host}, got {url} (unset DW_URL for the default)"
        )
    return url


def main(argv):
    """`expand <name>`: the level names it runs, one a line (run-regression.sh
    reads it); exit 2 when the name is neither a level, a set nor all."""
    if len(argv) != 2 or argv[0] != "expand":
        print("usage: python3 -m harness.profile expand <level|set|all>", file=sys.stderr)
        return 2
    try:
        profile = load()
    except ProfileError as e:
        print(e, file=sys.stderr)
        return 1
    levels = profile.expand(argv[1])
    if levels is None:
        print(f"unknown level '{argv[1]}' (expected: {', '.join(profile.choices())})", file=sys.stderr)
        return 2
    print("\n".join(levels))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
