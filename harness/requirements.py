"""What each regression case needs, and where it may run.

regression-requirements.json, keyed by case ID, records the models, assets
and load a case needs, and a hash of the case's text when that was
decided, and one of each case that text refers to ("setup as in C-F1394").
The suites are never edited for it: it decides only where a case
runs, never whether or what it expects. An entry that is missing, or whose
hashes no longer match, sends the case to the primary only, which
holds every model and may download: incomplete data is slower, never wrong.

Cases that name each other (a `cleanup:` holding an output for a later
case, a `setup:` reusing an earlier one's) are one dependency group: one
lane, in file order. docs/superpowers/specs/2026-10-18-regression-fleet.md.
"""

import fnmatch
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import REPO
from .suite import CASE_HEADING

SIDECAR = REPO / "regression-requirements.json"  # HARNEST_REQUIREMENTS overrides it
LOADS = ("none", "light", "heavy", "exclusive")
_ID = re.compile(r"\b([A-Z]+-[A-Z][0-9]+)\b")
_RANGE = re.compile(r"\b([A-Z]+-[A-Z])([0-9]+)(?:\s*[–-]\s*|\s+(?:to|through)\s+)\1([0-9]+)\b")
_NOTE = re.compile(r"\b(for|by) [A-Z]+-[A-Z][0-9]")
_RECORD = re.compile(r"(source|amended|absorbs):")  # history, not what the case uses
CONTEXT_STEPS = 2  # a case, and the one its setup is built on


_HEADING = re.compile(r"#{1,6}\s")


def case_blocks(suite_file):
    """{case id: its block}, from its heading to the next heading, in file
    order. A heading is `#`s and a space, outside a code fence: a case line
    that starts with an issue reference (`#338: ...`) or a comment in a
    fenced example is not one, and splitting on it cut S-F108 down to its
    title."""
    blocks, cur, lines, fence = {}, None, [], False
    for line in Path(suite_file).read_text(encoding="utf-8").splitlines(keepends=True):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        if not fence and _HEADING.match(line):
            if cur:
                blocks[cur] = "".join(lines)
            m = CASE_HEADING.match(line)
            cur, lines = (m.group(1), [line]) if m else (None, [])
        elif cur:
            lines.append(line)
    if cur:
        blocks[cur] = "".join(lines)
    return blocks


def _range_ids(text, blocks):
    """The cases of <blocks> inside each `C-F825–C-F833` range in <text>."""
    out = set()
    for prefix, first, last in _RANGE.findall(text):
        for c in blocks:
            if c.startswith(prefix) and c[len(prefix) :].isdigit() and int(first) <= int(c[len(prefix) :]) <= int(last):
                out.add(c)
    return out


def _references(blocks):
    """({case: the cases of <blocks> its text names, singly or as a range},
    {case: the cases whose block holds a shared-setup note for it}). Such a
    note (a line opening `**` that names the range of cases it is for) sits
    in the block of the case above it."""
    named, notes = {c: set() for c in blocks}, {c: set() for c in blocks}
    for c, block in blocks.items():
        for line in block.splitlines():
            if line.startswith("**") and _NOTE.search(line):
                for user in _range_ids(line, blocks):
                    notes[user].add(c)
            elif not _RECORD.match(line):
                named[c] |= {x for x in _ID.findall(line) if x in blocks}
        text = "\n".join(x for x in block.splitlines() if not x.startswith("**") and not _RECORD.match(x))
        named[c] |= _range_ids(text, blocks)  # a range can wrap onto the next line
    return named, notes


def context_cases(ids, blocks):
    """The other cases of <blocks> a reader of <ids> needs, in <blocks>
    order: those their text names, up to CONTEXT_STEPS away. The block with
    a case's shared-setup note counts as part of the case, not as a step."""
    named, notes = _references(blocks)

    def with_notes(cases):
        return cases | {n for c in cases for n in notes.get(c, ())}

    seen = edge = with_notes(set(ids))
    for _ in range(CONTEXT_STEPS):
        edge = with_notes({x for c in edge for x in named.get(c, ())}) - seen
        seen = seen | edge
    return [c for c in blocks if c in seen and c not in set(ids)]


def contexts_of(blocks):
    """{case: {a case it leans on: that one's hash}} for <blocks>: the cases
    it names and its shared-setup note's. One step only: an edit then sends
    about one other case back to the generator, where two steps would send
    every case around a much-named one."""
    named, notes = _references(blocks)
    hashes = {c: block_hash(b) for c, b in blocks.items()}
    return {c: {x: hashes[x] for x in sorted((named[c] | notes[c]) - {c})} for c in blocks}


def contexts(suite_file):
    """contexts_of the suite files beside <suite_file>, and it: a case can
    name one in another suite."""
    suite_file = Path(suite_file)
    blocks = {}
    for f in sorted({*suite_file.parent.glob("regression-suite-*.md"), suite_file}):
        blocks.update(case_blocks(f))
    return contexts_of(blocks)


def block_hash(text):
    """Whitespace-insensitive, so reflowing a paragraph doesn't stale an entry."""
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()[:16]


@dataclass
class Need:
    workflows: tuple = ()  # what the case runs by name; each server validates them
    models: tuple = ()  # every model it loads (inline workflows, and for deny/size rules)
    assets: tuple = ()
    load: str = "light"
    known: bool = False  # an entry exists and matches the case's text
    why_unknown: str = ""

    def union(self, other):
        return Need(
            workflows=tuple(sorted(set(self.workflows) | set(other.workflows))),
            models=tuple(sorted(set(self.models) | set(other.models))),
            assets=tuple(sorted(set(self.assets) | set(other.assets))),
            load=max(self.load, other.load, key=LOADS.index),
            known=self.known and other.known,
            why_unknown=self.why_unknown or other.why_unknown,
        )


def load_sidecar(path=None):
    path = path or os.environ.get("HARNEST_REQUIREMENTS") or SIDECAR
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from e
    return data.get("cases", {}) if isinstance(data, dict) else {}


# A case regression-requirements.json doesn't list yet (it was added since
# the file was generated): dispatched as heavy, so on the primary, where it
# runs rather than going unplaced. The fleet names every such case.
NO_ENTRY = "no requirements entry"


def changed_context(entry, now):
    """The cases <entry> was decided from that have changed, gone or come
    since; <now> is the case's own contexts() row. An entry from before
    these were recorded has none to compare."""
    was = entry.get("context")
    if not isinstance(was, dict):
        return []
    return sorted(c for c in was.keys() | now.keys() if was.get(c) != now.get(c))


def need_for(case_id, block, sidecar, context=None):
    """<context>: contexts() of the suites; without it only the case's own
    text is checked."""
    e = sidecar.get(case_id)
    if not isinstance(e, dict):
        return Need(load="heavy", why_unknown=NO_ENTRY)
    if e.get("hash") != block_hash(block):
        return Need(why_unknown="the case changed since its entry")
    if context is not None and changed_context(e, context.get(case_id, {})):
        return Need(why_unknown="a case it refers to changed since its entry")
    load = e.get("load", "light")
    if load not in LOADS:
        return Need(why_unknown=f"unknown load '{load}'")
    return Need(
        workflows=tuple(e.get("workflows", ())),
        models=tuple(e.get("models", ())),
        assets=tuple(e.get("assets", ())),
        load=load,
        known=True,
    )


@dataclass
class Group:
    cases: list  # case ids, in file order
    need: Need = field(default_factory=Need)

    @property
    def weight(self):
        return len(self.cases)


def _link_text(block):
    """A case's `cleanup:` and `setup:` (or `Setup:`) paragraphs, each to a blank line."""
    out, on = [], False
    for line in block.splitlines():
        if re.match(r"(cleanup|setup):", line, re.IGNORECASE):
            on = True
        elif not line.strip():
            on = False
        if on:
            out.append(line)
    return "\n".join(out)


def groups(suite_file, sidecar, skip=()):
    """The suite's dependency groups, in order of their first case. A case
    naming another case of the same suite joins its group; <skip> (script
    cases, held-back cases) are left out, and so are their links."""
    blocks = case_blocks(suite_file)
    context = contexts(suite_file) if sidecar else None
    ids = [i for i in blocks if i not in skip]
    parent = {i: i for i in ids}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in ids:
        # Only the lines that hand outputs between cases: a body's "same
        # probe as S-F005" is a cross-reference, not a dependency, and
        # linking on it chained a third of the complete suite together.
        for ref in _ID.findall(_link_text(blocks[i])):
            if ref != i and ref in parent:
                parent[find(ref)] = find(i)
    out = {}
    for i in ids:
        r = find(i)
        n = need_for(i, blocks[i], sidecar, context)
        if r in out:
            out[r].cases.append(i)
            out[r].need = out[r].need.union(n)
        else:
            out[r] = Group(cases=[i], need=n)
    return list(out.values())


def select(suite_file, wanted):
    """<wanted>'s cases and every case of their dependency groups, in file
    order (REGRESSION_CASES). An ID not in the file selects nothing."""
    picked = {c for g in groups(suite_file, {}) if set(g.cases) & set(wanted) for c in g.cases}
    return [c for c in case_blocks(suite_file) if c in picked]


def reference_sizes(all_facts):
    """A model's full size: the largest any server reports, from its cache
    or from validate_workflow's downloads_required (a partial cache
    understates it)."""
    sizes = {}
    for f in all_facts:
        for repo, gb in f.models.items():
            sizes[repo] = max(sizes.get(repo, 0), gb)
        for check in f.workflows.values():
            for m in check.get("missing", ()):
                sizes[m["repo"]] = max(sizes.get(m["repo"], 0), float(m.get("gb") or 0))
    return sizes


def workflow_names(sidecar):
    """Every workflow any entry names, for validating once per server."""
    return sorted({w for e in sidecar.values() if isinstance(e, dict) for w in e.get("workflows", ())})


def eligible(need, server, facts, ref_sizes):
    """(True, "") when a group with <need> may run on <server>, else (False, why)."""
    if not need.known:
        return (True, "") if server.primary else (False, f"primary only: {need.why_unknown}")
    if need.load in ("heavy", "exclusive") and not server.heavy:
        return False, f"{need.load} load"
    missing = {}
    for w in need.workflows:
        # A workflow that can't be validated bare (one that takes input
        # media returns no plan without its arguments) says nothing either
        # way: the case's listed models still go through the checks below.
        check = facts.workflows.get(w) or {}
        for m in [] if check.get("error") else check.get("missing", ()):
            missing[m["repo"]] = m
    for repo, m in missing.items():
        if m["blocked"]:
            return False, f"{repo} is licence-gated for this box's Hugging Face token"
        if not server.downloads:
            return False, f"{repo} is not cached ({float(m.get('gb') or 0):.0f} GB to download)"
    for m in sorted(set(need.models) | set(missing)):
        if any(fnmatch.fnmatch(m, pat) for pat in server.deny_models):
            return False, f"{m} is denied here"
        if m not in facts.models and not server.downloads:
            return False, f"{m} is not cached"
        if server.max_model_gb and ref_sizes.get(m, 0) > server.max_model_gb:
            return False, f"{m} is {ref_sizes[m]:.0f} GB, over {server.max_model_gb:g}"
    # The primary takes any case: a fixture it lacks shows up as the agent's
    # own skip or failure there, as in a one-server run.
    for a in () if server.primary else need.assets:
        if a not in facts.assets:
            return False, f"asset {a} is not here"
    return True, ""
