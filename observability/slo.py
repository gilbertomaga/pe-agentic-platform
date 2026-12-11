"""
Service levels: loading them honestly, measuring them from spans, and alerting on burn.

The load checks are the same shape as the control catalog's and for the same reason. An objective
has to name the person who agreed it or say why nobody has, because an SLO is a negotiated
promise and one set alone by the person who built the thing is a target. Targets are fine. The
failure is calling a target a service level, which is how a number somebody picked on a Tuesday
gets quoted in a gate review as a commitment the business made.

A quality attribute with no objective has to say so. An attribute left out reads as covered.

**Measured from spans, never from the trail.** The trail is evidence and has an integrity
guarantee and a retention policy somebody is held to. Telemetry is lossy and thrown away on a
schedule chosen for cost. They describe the same events on purpose and they are not the same
stream, so the SLIs read the telemetry.

**Alerting is on burn, not on breach.** One slow provisioning run is not an incident and paging
somebody for it is how a channel becomes noise that nobody reads, which is the same judgment the
escape alerting already makes about a gated action waiting for its approver. An objective is
breached when the window is breached, and the window is in the file.

**An SLI with too little data says so rather than reporting a percentage of three.** The same
`not_comparable` the scorecard uses, for the same reason: a share over a population that is not
there reads as a result, and it reads high.
"""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from observability import telemetry
from scorecard import collect

DEFAULT_SLOS = Path(__file__).with_name("slos.toml")

#: Below this many observations an SLI is not reported. Picked to be obviously too small rather
#: than statistically derived: the point is to refuse three data points, not to be precise.
ENOUGH = 10


class SLOError(Exception):
    """The service levels are not honest enough to hold anybody to."""


@dataclass(frozen=True)
class Objective:
    id: str
    attribute: str
    name: str
    sli: str
    objective: str
    window: str
    symptom: str
    agreed_with: str
    not_negotiated_because: str

    @property
    def negotiated(self) -> bool:
        return bool(self.agreed_with)


@dataclass(frozen=True)
class Uncovered:
    attribute: str
    because: str


@dataclass(frozen=True)
class Levels:
    version: str
    service: str
    objectives: tuple[Objective, ...]
    uncovered: tuple[Uncovered, ...]

    def __getitem__(self, objective_id: str) -> Objective:
        for objective in self.objectives:
            if objective.id == objective_id:
                return objective
        raise KeyError(objective_id)


def load(path: Path = DEFAULT_SLOS) -> Levels:
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError as missing:
        raise SLOError(f"no service levels at {path}") from missing
    except tomllib.TOMLDecodeError as broken:
        raise SLOError(f"{path} does not parse: {broken}") from broken

    for field in ("version", "service"):
        if not str(raw.get(field, "")).strip():
            raise SLOError(f"{path} does not say its {field}")

    objectives = []
    for entry in raw.get("objective", []):
        for field in ("id", "attribute", "name", "sli", "objective", "window", "symptom"):
            if not str(entry.get(field, "")).strip():
                raise SLOError(
                    f"an objective in {path} has no {field}. `symptom` is required too: an alert "
                    "on a raw signal nobody experiences is the noise that gets the channel muted.")

        objective = Objective(
            id=entry["id"], attribute=entry["attribute"], name=entry["name"],
            sli=entry["sli"].strip(), objective=entry["objective"].strip(),
            window=entry["window"].strip(), symptom=entry["symptom"].strip(),
            agreed_with=str(entry.get("agreed_with", "")).strip(),
            not_negotiated_because=str(entry.get("not_negotiated_because", "")).strip())

        if bool(objective.agreed_with) == bool(objective.not_negotiated_because):
            raise SLOError(
                f"{objective.id} must name either `agreed_with`, the person who agreed it, or "
                "`not_negotiated_because`, with who would have to. An objective nobody agreed is "
                "a target, and the failure is calling it a service level.")

        objectives.append(objective)

    if not objectives:
        raise SLOError(f"{path} sets no objectives")

    ids = [o.id for o in objectives]
    if len(set(ids)) != len(ids):
        raise SLOError(f"{path} has duplicate objective ids")

    uncovered = []
    for entry in raw.get("attribute_without_objective", []):
        if not str(entry.get("because", "")).strip():
            raise SLOError(
                f"{entry.get('attribute', 'an attribute')} is declared as having no objective "
                "and does not say why. An attribute with no objective and no reason reads as one "
                "somebody forgot, which is indistinguishable from one they decided about.")
        uncovered.append(Uncovered(entry["attribute"], entry["because"].strip()))

    covered = {o.attribute for o in objectives}
    doubled = covered & {u.attribute for u in uncovered}
    if doubled:
        raise SLOError(
            f"{', '.join(sorted(doubled))} both has an objective and is declared as having none.")

    return Levels(str(raw["version"]), str(raw["service"]), tuple(objectives), tuple(uncovered))


# ------------------------------------------------------------------------ measuring them

@dataclass(frozen=True)
class Status:
    objective: Objective
    #: None when there is not enough to judge. Never zero standing in for unknown.
    attained: float | None
    observations: int
    detail: str

    @property
    def comparable(self) -> bool:
        return self.attained is not None

    @property
    def met(self) -> bool | None:
        if self.attained is None:
            return None
        return self.attained >= _target(self.objective.objective)


def target(objective: Objective) -> float:
    """The number an objective holds itself to, as a share. Read from its own sentence."""
    return _target(objective.objective)


def _target(text: str) -> float:
    """The number out of the objective's own sentence, so there is one place it is written."""
    for word in text.replace("%", " ").split():
        try:
            return float(word) / 100
        except ValueError:
            continue
    raise SLOError(f"no percentage in objective text: {text!r}")


def _seconds(text: str) -> float:
    for word in text.split():
        try:
            return float(word)
        except ValueError:
            continue
    raise SLOError(f"no duration in objective text: {text!r}")


def _window(objective: Objective) -> int:
    for word in objective.window.split():
        if word.isdigit():
            return int(word)
    raise SLOError(f"no window size in {objective.id}: {objective.window!r}")


def _status(objective, met: int, total: int, unit: str) -> Status:
    if total < ENOUGH:
        return Status(objective, None, total,
                      f"{total} {unit} observed, under the {ENOUGH} this will report on. A share "
                      "over a population that is not there reads as a result, and it reads high")
    return Status(objective, met / total, total, f"{met} of {total} {unit}")


def measure(levels: Levels, spans: list[telemetry.Span],
            runs: list[dict] | None = None) -> dict[str, Status]:
    """Every objective, against the spans. One function per SLI, named by objective id."""
    def named(name: str) -> list[telemetry.Span]:
        return [s for s in spans if s.name == name]

    def latest(found: list, objective: Objective) -> list:
        return found[-_window(objective):]

    status = {}

    one = levels["SLO-01"]
    # Named for what it holds rather than `runs`, which is the parameter two objectives below.
    # It shadowed it, and SLO-05 then read the provisioning spans as the branch history and
    # reported no observations. It failed towards `not comparable`, which is the direction this
    # module is built to fail in, and that is the only reason it was not a wrong number.
    provisionings = latest(named("provision"), one)
    budget = _seconds(one.objective) * 1000
    status[one.id] = _status(one, sum(1 for s in provisionings if s.milliseconds <= budget),
                             len(provisionings), "provisioning runs")

    two = levels["SLO-02"]
    plans = latest(named("run"), two)
    status[two.id] = _status(
        two, sum(1 for s in plans if s.attributes.get("verdict") != "timeout"), len(plans),
        "plan runs")

    # A verdict on the span is what separates a refusal from a crash. The span is written
    # whichever way the command ends, so a run that threw has a span with no verdict on it
    # rather than no span at all, and the difference is the measure.
    three = levels["SLO-03"]
    answered = latest(named("provision"), three)
    status[three.id] = _status(
        three, sum(1 for s in answered if s.attributes.get("verdict")), len(answered),
        "provisioning runs")

    # Every step that stopped somebody, refusals included. A refusal is the platform working and
    # a refusal nobody can act on is the platform failing, and only the message tells them apart.
    four = levels["SLO-04"]
    stopped = latest([s for s in named("step") if s.attributes.get("executed") is False], four)
    status[four.id] = _status(four, sum(1 for s in stopped if s.status_message.strip()),
                              len(stopped), "steps that stopped somebody")

    # The one objective measured from the forge rather than from the platform's own spans. The
    # platform cannot see its own delivery history and the forge can, so it is passed in, and
    # when nobody passes it the objective reads as unobserved rather than as met.
    five = levels["SLO-05"]
    # Through the same filter the velocity measure uses, and that is the whole reason it is in
    # one place. A run still in flight is not a change that left the branch green and not one
    # that did not, and the workflow collecting this history is itself in flight while it does
    # it. Read the two measures side by side and they now add up. See docs/decisions.md D24.
    branch = collect.settled(runs or [])[-_window(five):]
    status[five.id] = _status(
        five, sum(1 for r in branch if r.get("conclusion") == "success"), len(branch),
        "changes to the default branch")
    return status


def burning(status: dict[str, Status]) -> list[Status]:
    """What to alert on. The symptom, not the signal, and the window, not one bad run."""
    return [s for s in status.values() if s.met is False]


# ------------------------------------------------------------------------------ reporting

def render(levels: Levels, status: dict[str, Status]) -> str:
    out = ["# Service levels", "", f"*{levels.service}*", ""]
    agreed = [o for o in levels.objectives if o.negotiated]
    out += [f"{len(agreed)} of {len(levels.objectives)} objectives have been agreed with "
            "anybody. The rest are proposals, written with who would have to agree each one, "
            "because an objective set alone by the person who built the platform is a target and "
            "calling a target a service level is how it ends up quoted as a commitment.", ""]

    out += ["| | holds the platform to | objective | attained | agreed |", "|---|---|---|---|---|"]
    for objective in levels.objectives:
        current = status.get(objective.id)
        reading = ("not comparable" if current is None or not current.comparable
                   else f"{current.attained:.0%}" + ("" if current.met else "  **breached**"))
        out += [f"| `{objective.id}` | {objective.name} | {objective.objective} | {reading} | "
                f"{objective.agreed_with or 'no'} |"]
    out += [""]

    burn = burning(status)
    out += ["## What would be alerted", ""]
    if burn:
        out += ["Each of these is a symptom somebody experienced, over the window, not a single "
                "bad run:", ""]
        out += [f"- **{s.objective.id}** {s.objective.symptom} ({s.detail})" for s in burn]
    else:
        out += ["Nothing. An objective is breached over its window, not by one slow run, because "
                "paging somebody for one slow run is how a channel becomes noise that gets muted."]
    out += [""]

    for uncovered in levels.uncovered:
        out += [f"## {uncovered.attribute.title()}, with no objective", "", uncovered.because, ""]

    out += ["## Each objective", ""]
    for objective in levels.objectives:
        current = status.get(objective.id)
        out += [f"### {objective.id} · {objective.name}", "",
                f"**Holds.** {objective.attribute}. {objective.objective}, over "
                f"{objective.window}.", "",
                f"**Measured by.** {objective.sli}", "",
                f"**The symptom.** {objective.symptom}", ""]
        if current:
            out += [f"**Attained.** {current.detail}.", ""]
        out += [f"**Agreed with.** {objective.agreed_with}" if objective.negotiated
                else f"**Nobody has agreed this.** {objective.not_negotiated_because}", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the service levels from the telemetry.")
    parser.add_argument("--telemetry", type=Path, required=True,
                        help="the span file the platform's commands wrote")
    parser.add_argument("--runs", type=Path, default=None,
                        help="the run history, for the one objective the forge knows and the "
                             "platform does not")
    parser.add_argument("--slos", type=Path, default=DEFAULT_SLOS)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--json", dest="as_json", type=Path, default=None)
    parser.add_argument("--alert-on-burn", action="store_true",
                        help="exit non zero if an objective is breached over its window")
    args = parser.parse_args(argv)

    levels = load(args.slos)
    runs = json.loads(args.runs.read_text(encoding='utf-8')) if args.runs else None
    status = measure(levels, telemetry.read(args.telemetry), runs)
    document = render(levels, status)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(document, encoding="utf-8")
    if args.as_json:
        args.as_json.parent.mkdir(parents=True, exist_ok=True)
        args.as_json.write_text(json.dumps({
            o.id: {"attained": s.attained, "observations": s.observations, "met": s.met,
                   "negotiated": o.negotiated, "detail": s.detail}
            for o, s in ((levels[i], s) for i, s in status.items())
        }, indent=2, sort_keys=True), encoding="utf-8")
    if not args.out and not args.as_json:
        print(document)
        return 0

    burn = burning(status)
    unknown = [s.objective.id for s in status.values() if not s.comparable]
    print(f"{len(levels.objectives)} objectives, {len(burn)} burning, "
          f"{len(unknown)} not comparable"
          + (f" ({', '.join(unknown)})" if unknown else ""))
    for breached in burn:
        print(f"  BURNING {breached.objective.id}: {breached.objective.symptom}")
    return 1 if (burn and args.alert_on_burn) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
