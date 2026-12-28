"""Prompt assembly: providers.sh's role_prompt, runtime_note and target_note."""

from . import REPO
from .providers import is_anthropic_model

AGENTS = REPO / "agents"

# role:kind -> the fragments concatenated, core first (R10).
FRAGMENTS = {
    "implementer:fix": ("core", "fix"),
    "implementer:triage": ("core", "triage"),
    "tester:verify": ("core", "verify", "cases", "mcp-rules"),
    "tester:handoff": ("core", "handoff", "cases"),
    "tester:answer": ("core", "answer"),
    "tester:closures": ("core", "closures"),
    "tester:task": ("core", "closures", "task", "cases", "standing-task", "mcp-rules"),
    "tester:spec": ("core", "spec", "cases", "mcp-rules"),
    "lead:design": ("core", "design"),
    "lead:decompose": ("core", "decompose"),
    "lead:build": ("core", "build"),
    "lead:closeout": ("core", "closeout"),
    "curator:audit": ("core", "audit"),
    "curator:review": ("core", "review"),
    "reviewer:docs": ("core", "docs"),
    "reviewer:arch": ("core", "arch"),
    "reviewer:ui": ("core", "ui"),
    "delegate:rule": ("core", "rule"),
    "release:review": ("core", "review"),
    "release:notes": ("core", "notes"),
    "regression:whole": ("core", "run-cases", "sweep"),
    "regression:chunk": ("core", "run-cases", "chunk"),
    "regression:sweep": ("core", "sweep"),
}


class PromptError(Exception):
    pass


def role_prompt(role, kind, out, agents=AGENTS):
    """Writes <role>'s prompt for a <kind> session to <out>; returns <out>."""
    parts = FRAGMENTS.get(f"{role}:{kind}")
    if parts is None:
        raise PromptError(f"role_prompt: no prompt for {role}:{kind}")
    files = [agents / role / f"{p}.md" for p in parts]
    for f in files:
        if not f.is_file():
            raise PromptError(f"role_prompt: missing agents/{role}/{f.name}")
    with open(out, "wb") as o:
        for f in files:
            o.write(f.read_bytes())
    return out


_EXAMPLES = {
    "implementer": "a ticket hand-off comment, a wontfix or needs-info reason, a regression case you propose in a hand-off",
    "tester": "a verification comment, a bounce, a new issue, a regression-suite edit",
    "regression": "an issue body, a comment on an existing issue",
    "lead": "a feature plan and its verdict, an idea's disposition, a stage issue, a hand-off comment, a re-plan",
    "curator": "a curation proposal, a ruling on a suite request, an escalation to Don",
    "reviewer": "a docs review verdict, a bounce",
    "release": "a release review finding, a release-notes draft",
    "retro": "a harness proposal and its evidence",
}


def runtime_note(role, provider, model, secondary=False):
    """The "Runtime:" paragraph: which model and provider the agent is, so
    what it records durably can be told apart from another model's. A
    regression run on a secondary server may not edit a suite, so it is not
    told it does. No trailing newline (it is interpolated with $(...)).
    The delegate gets none: its prompt already names its model, for its signature."""
    if role == "delegate":
        return ""
    if role not in _EXAMPLES:
        raise PromptError(
            f"run: runtime_note: unknown role '{role}' "
            "(implementer|tester|regression|lead|curator|reviewer|release|retro)"
        )
    examples = _EXAMPLES[role]
    if role == "regression" and not secondary:
        examples += ", a suite-file edit"
    id_hint = (
        " Use the exact model id your system prompt states (e.g. claude-opus-5), not the alias."
        if is_anthropic_model(model)
        else ""
    )
    lines = [
        f"Runtime: you are the {role} agent, running as model '{model}' via the '{provider}'",
        "provider. Whenever you record something durable that rests on your own",
        f"judgment — {examples} —",
        "name that model and provider in it, so a later reader can tell which model",
        f"produced it.{id_hint}",
    ]
    if role in ("tester", "regression"):  # the roles allowed the web UI runner get its command verbatim
        lines += [
            'The web UI runner ("Web UI cases" in your role prompt) is, exactly:',
            f"node {REPO}/tools/ui-check/ui-check.mjs /tmp/dw-ui-<case>.json",
            "The harness scripts your role prompt names are, exactly:",
            f"{REPO}/scripts/file-advisory.sh --summary ... --description-file ... --severity ...",
            f"{REPO}/scripts/perf-check.sh <case> <metric> <condition> <value>",
        ]
    if role == "tester":  # and the tester the contract runner's, for its draft script cases (R6)
        lines += [
            'The contract runner ("Script cases" in your role prompt) is, exactly:',
            f"python3 {REPO}/contract/run.py --cases-dir /tmp/dw-contract <ID>",
            # and its dw setup runner, for cases run from a shell on the host (harnest#458)
            'The dw setup runner ("dw setup cases" in your role prompt) is, exactly:',
            f"python3 {REPO}/tools/dw-setup/dw-setup.py /tmp/dw-setup-<case>.json",
        ]
    return "\n".join(lines)


def target_note(role, values, agents=AGENTS):
    """agents/<role>/target.md with its {{PLACEHOLDERS}} filled in: the rules
    a session on a server other than the primary follows."""
    f = agents / role / "target.md"
    if not f.is_file():
        raise PromptError(f"target_note: {f} is missing")
    text = f.read_text(encoding="utf-8")
    for key in ("TARGET", "SERVER", "URL", "DEPLOY", "HOST", "SERVER_DIR", "SERVER_HOME"):
        text = text.replace("{{" + key + "}}", values.get(key, ""))
    return text
