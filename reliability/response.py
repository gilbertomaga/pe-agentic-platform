"""
The incident response, checked against the repository it describes.

A runbook is prose, and prose about a system is accurate on the day it is written. The failure
mode of a runbook is not that it is wrong, it is that it goes wrong silently, and the moment its
staleness is discovered is the one moment its cost is highest: somebody is reading it during an
incident. So every mechanism this file names is resolved at load. `test:` has to name a test that
exists, `step:` a workflow step that exists, `module:` something that imports. Renaming a step
breaks the build rather than the response.

**A failure that stops somebody else's work may not sit here untested.** `blast = "client"` plus
anything other than `state = "tested"` is a load failure. "Engineer resilience where failure hurts
most" is a sentence in a slide until something refuses to load, and this is where it refuses. The
three blast values are deliberately coarse, because a nine point severity scale is a scale nobody
agrees on twice; the only question that changes what gets engineered is whether a failure costs
the client their work, costs one Builder their afternoon, or costs nobody anything except the
view of the platform.

**A stage with nothing automating it says so.** Triage is a human judgment about who is affected
and how much, the platform does not know who its users are, and a severity the platform invented
is a severity nobody believes. The honest shape is `manual_because`, which also makes it visible
that triage is the one stage that cannot run while everybody is asleep, which is what makes it
the first thing to staff.

What this does not do: nothing here pages anybody, because there is nobody to page. The ownership
block says that in those words rather than listing a rotation of one, which would make the
document worse than blank by giving somebody something to rely on at two in the morning.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_RESPONSE = Path(__file__).with_name("response.toml")

#: Who a failure costs, coarsest first. The only distinction that changes what gets engineered.
BLAST = ("client", "builder", "view")
STATES = ("tested", "designed_not_tested", "accepted")

_TEST = re.compile(r"^def (test_[A-Za-z0-9_]+)", re.MULTILINE)
_STEP = re.compile(r"^\s+- name: (.+?)\s*$", re.MULTILINE)


class ResponseError(Exception):
    """The response describes something that is not there, or claims something it has not shown."""


@dataclass(frozen=True)
class Ownership:
    owner: str
    on_call: str
    not_staffed_because: str

    @property
    def staffed(self) -> bool:
        return bool(self.on_call)


@dataclass(frozen=True)
class Stage:
    id: str
    name: str
    within: str
    owner: str
    how: str
    proven_by: tuple[str, ...]
    manual_because: str
    next: str

    @property
    def automated(self) -> bool:
        return not self.manual_because


@dataclass(frozen=True)
class FailureMode:
    id: str
    what_fails: str
    blast: str
    hurts: str
    designed: str
    state: str
    proven_by: tuple[str, ...]
    not_tested_because: str

    @property
    def tested(self) -> bool:
        return self.state == "tested"


@dataclass(frozen=True)
class Response:
    version: str
    ownership: Ownership
    stages: tuple[Stage, ...]
    modes: tuple[FailureMode, ...]

    def by_blast(self, blast: str) -> list[FailureMode]:
        return [m for m in self.modes if m.blast == blast]


# ------------------------------------------------ resolving what the response says exists

def _tests(root: Path) -> set[str]:
    found: set[str] = set()
    for path in sorted((root / "tests").glob("test_*.py")):
        found |= set(_TEST.findall(path.read_text(encoding="utf-8")))
    return found


def _steps(root: Path) -> set[str]:
    found: set[str] = set()
    for path in sorted((root / ".github" / "workflows").glob("*.yml")):
        found |= set(_STEP.findall(path.read_text(encoding="utf-8")))
    return found


def unresolved(reference: str, root: Path = REPO) -> str:
    """Empty when the reference names something that exists, otherwise why it does not."""
    kind, _, name = reference.partition(":")
    if not name:
        return f"{reference!r} has no kind. Write test:, step: or module:"
    if kind == "test":
        return "" if name in _tests(root) else f"no test named {name}"
    if kind == "step":
        return "" if name in _steps(root) else f"no workflow step named {name!r}"
    if kind == "module":
        try:
            return "" if importlib.util.find_spec(name) else f"no module named {name}"
        except (ImportError, ValueError):
            return f"no module named {name}"
    return f"{kind!r} is not a kind of reference. Write test:, step: or module:"


def _proven(entry: dict, owner: str, root: Path) -> tuple[str, ...]:
    references = tuple(str(r) for r in entry.get("proven_by", []))
    for reference in references:
        why = unresolved(reference, root)
        if why:
            raise ResponseError(
                f"{owner} names {reference} and {why}. A runbook goes stale silently, and the "
                "moment that is discovered is the moment it costs most, so this is a build "
                "failure rather than a note.")
    return references


def _one_of(entry: dict, field: str, allowed: tuple[str, ...], owner: str) -> str:
    value = str(entry.get(field, "")).strip()
    if value not in allowed:
        raise ResponseError(f"{owner} has {field} {value!r}. One of: {', '.join(allowed)}")
    return value


def load(path: Path = DEFAULT_RESPONSE, root: Path = REPO) -> Response:
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError as missing:
        raise ResponseError(f"no incident response at {path}") from missing
    except tomllib.TOMLDecodeError as broken:
        raise ResponseError(f"{path} does not parse: {broken}") from broken

    if not str(raw.get("version", "")).strip():
        raise ResponseError(f"{path} does not say its version")

    held = raw.get("ownership", {})
    ownership = Ownership(owner=str(held.get("owner", "")).strip(),
                          on_call=str(held.get("on_call", "")).strip(),
                          not_staffed_because=str(held.get("not_staffed_because", "")).strip())
    if not ownership.owner:
        raise ResponseError(f"{path} does not say who owns the response")
    if not ownership.staffed and not ownership.not_staffed_because:
        raise ResponseError(
            "there is no on call rotation and no reason given for not having one. An absent "
            "rota that says nothing reads as an oversight, and a rota of one written down as a "
            "rota is worse than blank, because somebody relies on it at two in the morning.")

    stages = []
    for entry in raw.get("stage", []):
        name = entry.get("id", "a stage")
        for field in ("id", "name", "within", "owner", "how"):
            if not str(entry.get(field, "")).strip():
                raise ResponseError(f"{name} has no {field}")
        stage = Stage(id=entry["id"], name=entry["name"].strip(), within=entry["within"].strip(),
                      owner=entry["owner"].strip(), how=entry["how"].strip(),
                      proven_by=_proven(entry, name, root),
                      manual_because=str(entry.get("manual_because", "")).strip(),
                      next=str(entry.get("next", "")).strip())
        if not stage.proven_by and not stage.manual_because:
            raise ResponseError(
                f"{stage.id} names nothing that performs it and no reason a person has to. A "
                "stage with neither is a stage that happens because somebody remembered.")
        stages.append(stage)

    if not stages:
        raise ResponseError(f"{path} describes no response")

    ids = [s.id for s in stages]
    if len(set(ids)) != len(ids):
        raise ResponseError(f"{path} has duplicate stage ids")
    for stage in stages:
        if stage.next and stage.next not in ids:
            raise ResponseError(f"{stage.id} hands over to {stage.next!r}, which is not a stage")

    modes = []
    for entry in raw.get("failure_mode", []):
        name = entry.get("id", "a failure mode")
        for field in ("id", "what_fails", "hurts", "designed"):
            if not str(entry.get(field, "")).strip():
                raise ResponseError(f"{name} has no {field}")
        mode = FailureMode(
            id=entry["id"], what_fails=entry["what_fails"].strip(),
            blast=_one_of(entry, "blast", BLAST, name), hurts=entry["hurts"].strip(),
            designed=entry["designed"].strip(), state=_one_of(entry, "state", STATES, name),
            proven_by=_proven(entry, name, root),
            not_tested_because=str(entry.get("not_tested_because", "")).strip())

        if mode.tested and not mode.proven_by:
            raise ResponseError(f"{mode.id} claims to be tested and names no test")
        if not mode.tested and not mode.not_tested_because:
            raise ResponseError(f"{mode.id} is not tested and does not say why not")
        if mode.blast == "client" and not mode.tested:
            raise ResponseError(
                f"{mode.id} stops somebody else's work and is {mode.state}. A failure that "
                "costs the client may not sit in this register untested. Engineering resilience "
                "where failure hurts most is a sentence until something refuses to load.")
        modes.append(mode)

    if not modes:
        raise ResponseError(f"{path} names no failure modes")
    mode_ids = [m.id for m in modes]
    if len(set(mode_ids)) != len(mode_ids):
        raise ResponseError(f"{path} has duplicate failure mode ids")

    return Response(str(raw["version"]), ownership, tuple(stages), tuple(modes))


# -------------------------------------------------------------------------- reporting

COSTS = {"client": "Stops somebody else's work. Every one of these is tested, or this file does "
                   "not load.",
         "builder": "Costs one Builder their afternoon.",
         "view": "Costs nobody anything except the view of the platform."}


def render(response: Response) -> str:
    tested = [m for m in response.modes if m.tested]
    out = ["# Incident response", "",
           f"{len(response.stages)} stages, {len(response.modes)} failure modes, "
           f"{len(tested)} tested. Every mechanism named below is resolved when this file loads: "
           "a renamed test or workflow step fails the build rather than the response.", "",
           f"**Owned by {response.ownership.owner}.** "
           + (f"On call: {response.ownership.on_call}."
              if response.ownership.staffed
              else " ".join(response.ownership.not_staffed_because.split())), ""]

    out += ["## Detection to resolution", ""]
    for stage in response.stages:
        out += [f"### {stage.id} · {stage.name}", "",
                f"**Within** {stage.within}. **Owner** {stage.owner}.", "",
                " ".join(stage.how.split()), ""]
        if stage.automated:
            out += ["Backed by: " + ", ".join(f"`{r}`" for r in stage.proven_by), ""]
        else:
            out += ["**Needs a person.** " + " ".join(stage.manual_because.split()), ""]

    out += ["## Failure modes, and what holds them", "",
            "Grouped by who a failure costs, because that is the only distinction that changes "
            "what gets engineered.", ""]
    for blast in BLAST:
        found = response.by_blast(blast)
        if not found:
            continue
        out += [f"### {blast}", "", COSTS[blast], "",
                "| | what fails | engineered response | state |", "|---|---|---|---|"]
        for mode in found:
            first = " ".join(mode.designed.split()).split(".")[0]
            out += [f"| `{mode.id}` | {mode.what_fails} | {first}. | "
                    f"{mode.state.replace('_', ' ')} |"]
        out += [""]
        for mode in found:
            out += [f"**`{mode.id}`** {mode.what_fails}", "",
                    f"*Hurts:* {mode.hurts}", "",
                    " ".join(mode.designed.split()), ""]
            out += ["Proven by: " + ", ".join(f"`{r}`" for r in mode.proven_by), ""] \
                if mode.tested else \
                ["**Not tested.** " + " ".join(mode.not_tested_because.split()), ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="The incident response, checked against the repository it describes.")
    parser.add_argument("--response", type=Path, default=DEFAULT_RESPONSE)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--json", dest="as_json", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        response = load(args.response)
    except ResponseError as broken:
        print(f"the incident response does not hold: {broken}", file=sys.stderr)
        return 1

    document = render(response)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(document, encoding="utf-8")
    if args.as_json:
        args.as_json.parent.mkdir(parents=True, exist_ok=True)
        args.as_json.write_text(json.dumps({
            "stages": [s.id for s in response.stages],
            "on_call": response.ownership.on_call,
            "modes": {m.id: {"blast": m.blast, "state": m.state} for m in response.modes},
        }, indent=2, sort_keys=True), encoding="utf-8")
    if not args.out and not args.as_json:
        print(document)
        return 0

    untested = [m.id for m in response.modes if not m.tested]
    print(f"{len(response.stages)} stages, {len(response.modes)} failure modes, "
          + (f"{len(untested)} not tested ({', '.join(untested)})" if untested
             else "all tested"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
