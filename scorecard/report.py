"""
The platform as a product: six measures at once, with their denominators attached.

Running a platform as a product means measuring it as one, and the failure this module is written
against is not a missing number. It is a scorecard of five green numbers where the sixth was
quietly dropped because nobody could compute it, read by somebody who now believes the platform
is doing well on everything that matters.

So three rules are in the code rather than in the prose.

A measure the map calls `not_available` cannot carry a value. Not a zero, not a dash, not a
hopeful 1:1. It appears on the scorecard, in its place among the six, saying what it would take to
become a number. A gap in the middle of the six is a finding. A gap at the end of a list of five
is invisible.

Every reading carries its denominator. The reading is built from the measure, so a measure that
did not state one could not have loaded in the first place.

Conflicts are computed, not written. Two measures can both be moving the right way while the pair
of them says something bad, and that is exactly what nobody writes into a summary by hand. The
clearest one here is containment at a hundred percent beside a rising shadow platform: the share
of agent work that is contained is holding still while the share of agent work that reaches the
platform at all is falling.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from golden_path import adoption as adoption_module
from scorecard import collect
from scorecard import measures as measures_module
from trail import trail


@dataclass(frozen=True)
class Reading:
    """One measure, as at one moment, with everything needed to argue about it.

    Three shapes, and the middle one was added after the scorecard reported a hundred percent
    adoption from a runner that had been alive for three minutes. `not_available` means there is
    no source. `not_comparable` means there is a source and this particular reading cannot be
    judged, which is the same distinction, in the same words, the quality gate makes about a
    coverage report from a run that skipped tests. Both fail in the flattering direction if they
    are collapsed into a number.
    """
    measure: measures_module.Measure
    value: str = ""
    detail: str = ""
    #: What it would take to become a number. Required whenever there is no value.
    needs: str = ""
    numbers: dict = field(default_factory=dict)
    #: False when the source exists and this reading was taken somewhere it cannot mean anything.
    comparable: bool = True

    def __post_init__(self) -> None:
        if not self.measure.reportable and self.value:
            raise ValueError(
                f"{self.measure.id} is not available and cannot carry a value. Putting a number "
                "against a measure with no source is how a gap turns into a figure somebody "
                "later quotes.")
        if not self.comparable and self.value:
            raise ValueError(
                f"{self.measure.id} is not comparable and cannot carry a value. A share computed "
                "over a population that does not exist reads as a result, and it reads high.")
        if self.measure.reportable and self.comparable and not self.value:
            raise ValueError(
                f"{self.measure.id} is {self.measure.state} and has no value. A measure that can "
                "be read and was not is a different problem from one that cannot be read, and "
                "the scorecard has to tell them apart.")
        if not self.value and not self.needs:
            raise ValueError(
                f"{self.measure.id} has no value and does not say what it would take to have "
                "one. A blank on a scorecard is read as nothing to report.")

    @property
    def why_blank(self) -> str:
        return "not available" if not self.measure.reportable else "not comparable"

    @property
    def denominator(self) -> str:
        return self.measure.denominator or self.measure.denominator_absent


# ------------------------------------------------------------------------ the measures

def _pct(part: int, whole: int) -> str:
    return f"{part / whole:.0%}" if whole else "no denominator yet"


def _plural(n: int, one: str, many: str = "") -> str:
    return f"{n} {one}" if n == 1 else f"{n} {many or one + 's'}"


def _first_sentence(text: str) -> str:
    """The table carries the short form. The full baseline is in the measure's own section."""
    head = text.split(". ")[0].strip()
    return head if head.endswith(".") else head + "."


#: What a census needs before its share means anything. Without it the denominator is whatever
#: agents happen to be on the machine doing the counting, and on a runner created for this build
#: that is only the agents this build just made.
INVENTORY_NEEDED = ("an inventory of where agents actually are, so the denominator is the "
                    "population rather than whatever is on the machine doing the counting")


def read_adoption(measure, census, inventory=None) -> Reading:
    if inventory is None:
        return Reading(measure, comparable=False, needs=INVENTORY_NEEDED,
                       numbers={"through": len(census.through),
                                "outside": len(census.outside), "total": census.total})
    return Reading(measure,
                   value=f"{_pct(len(census.through), census.total)} of known agents",
                   detail=(f"{len(census.through)} through the path, {len(census.outside)} "
                           f"outside it"),
                   numbers={"through": len(census.through), "outside": len(census.outside),
                            "total": census.total})


def read_shadow(measure, census, inventory=None) -> Reading:
    if inventory is None:
        return Reading(measure, comparable=False, needs=INVENTORY_NEEDED,
                       numbers={"stopped_at_a_gate": census.stopped_at_a_gate})
    return Reading(measure,
                   value=f"{len(census.outside)} outside the path",
                   detail=(f"{census.stopped_at_a_gate} provisioning attempts stopped at a gate, "
                           "which is the friction that sends somebody looking for the way around"),
                   numbers={"outside": len(census.outside),
                            "stopped_at_a_gate": census.stopped_at_a_gate})


def read_leverage(measure) -> Reading:
    return Reading(measure, needs="a second Builder")


def _when(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None


def incidents(runs: list[dict]) -> list[dict]:
    """Consecutive red runs are one incident, not several.

    Counting each red run separately turns a single problem somebody fixed on the third attempt
    into three incidents with a flattering mean, which is how this measure gets gamed without
    anybody deciding to game it.
    """
    found, opened = [], None
    for run in runs:
        if run["conclusion"] == "failure" and opened is None:
            opened = run
        elif run["conclusion"] == "success" and opened is not None:
            start, end = _when(opened["started"]), _when(run["finished"])
            if start and end:
                found.append({"opened": opened["started"], "restored_by": run["sha"][:7],
                              "minutes": round((end - start).total_seconds() / 60, 1)})
            opened = None
    return found


def read_velocity(measure, runs: list[dict]) -> Reading:
    # A run still in flight is not a change that failed and not a change that passed, so it is
    # not in the denominator. SLO-05 reads the same history through the same filter, which is
    # the point: the two are read side by side and have to reconcile. See docs/decisions.md D24.
    in_flight = len(runs) - len(collect.settled(runs))
    runs = collect.settled(runs)
    failures = [r for r in runs if r["conclusion"] == "failure"]
    greens = [r for r in runs if r["conclusion"] == "success"]
    days = {r["started"][:10] for r in runs}

    leads = []
    for run in greens:
        authored, finished = _when(run["authored"]), _when(run["finished"])
        if authored and finished:
            leads.append((finished - authored).total_seconds() / 60)
    leads.sort()
    median = leads[len(leads) // 2] if leads else None

    detail = (f"{len(greens)} changes cleared every gate across {len(days)} active days. "
              f"Lead time median {median:.0f} min over {len(leads)} of them, which on a "
              "repository with one author and no review is the pipeline's own duration and not "
              "a delivery measure. It is reported with that sentence attached rather than left "
              "to be misread.") if median is not None else (
              f"{len(greens)} changes cleared every gate across {len(days)} active days")

    # Said to the reader and not only to the JSON. A denominator quietly smaller than the number
    # of runs is the same shape of problem as the one this filter exists to fix.
    if in_flight:
        detail += (f" {in_flight} run{'s' if in_flight > 1 else ''} had not finished when this "
                   "was read and so is not counted as a change either way, here or on SLO-05.")

    return Reading(measure,
                   value=f"{_pct(len(failures), len(runs))} of changes failed",
                   detail=detail,
                   numbers={"runs": len(runs), "failed": len(failures),
                            "cleared": len(greens), "active_days": len(days),
                            "in_flight": in_flight,
                            "lead_time_median_minutes": round(median, 1) if median else None})


def read_containment(measure, trail_path: Path, census) -> Reading:
    executed = [e for e in trail.read_all(trail_path) if e.get("event") == "executed"]
    return Reading(measure,
                   value=f"{_pct(len(executed), len(executed))} of {_plural(len(executed), 'action')}",
                   detail=("Contained by construction rather than by measurement: nothing can "
                           f"execute outside the runtime. The number that moves is beside it, "
                           f"{len(census.outside)} agents that never came to the platform at all "
                           "and are therefore not in this denominator"),
                   numbers={"through_the_runtime": len(executed),
                            "outside_the_platform": len(census.outside)})


def read_reliability(measure, runs: list[dict]) -> Reading:
    found = incidents(runs)
    if not found:
        return Reading(measure, value="no incidents yet",
                       detail="Nothing has gone red on the default branch, which on a platform "
                              "this young is a statement about how much has been shipped rather "
                              "than about how reliable it is",
                       numbers={"incidents": 0})

    times = [i["minutes"] for i in found]
    trend = ("falling" if len(times) > 1 and times[-1] < times[0]
             else "rising" if len(times) > 1 and times[-1] > times[0] else "flat")
    return Reading(measure,
                   value=f"MTTR {sum(times) / len(times):.1f} min",
                   detail=(f"{len(found)} incidents, {trend}: "
                           + ", ".join(f"{t:.0f} min" for t in times)),
                   numbers={"incidents": len(found),
                            "mttr_minutes": round(sum(times) / len(times), 1),
                            "each_minutes": times, "trend": trend})


def read_assurance(measure, bundle: dict) -> Reading:
    summary = bundle["controls"]["summary"]
    held = summary["by_state"].get("held", 0)
    carried = summary["by_state"].get("excepted", 0)
    gaps = summary["by_state"].get("declared_gap", 0)
    return Reading(measure,
                   value=f"{held} of {summary['total']} controls held",
                   detail=(f"{summary['blocking_failures']} blocking failures, {carried} carried "
                           f"under exception, {gaps} declared gaps. The number to watch is not "
                           "the pass rate, it is how long something sits carried or declared"),
                   numbers={"total": summary["total"], "held": held, "carried": carried,
                            "declared_gaps": gaps,
                            "blocking_failures": summary["blocking_failures"]})


# ------------------------------------------------------------------------- the conflicts

def conflicts(readings: dict[str, Reading]) -> list[str]:
    """Pairs of measures that are each fine and together are not.

    Computed rather than written, because the whole point is the ones nobody would think to put
    in a summary. Each rule states the pair and what it means, not a severity.
    """
    found = []
    contained = readings.get("containment")
    shadow = readings.get("shadow_platform")
    if contained and shadow and not shadow.comparable:
        found.append(
            f"Containment reads {contained.value} and the measure that would make it fall is not "
            "comparable. Nothing can execute outside the runtime, so everything counted here is "
            "contained by construction, and the agents that never came to the platform are not "
            "in the denominator. A containment number whose denominator is not being counted "
            "cannot go down.")
    elif contained and shadow and shadow.numbers.get("outside", 0) > 0:
        found.append(
            f"Containment reads {contained.value} while {shadow.numbers['outside']} agents are "
            "outside the platform entirely. The share of agent work that is contained is holding "
            "still because the denominator excludes everyone who routed around, so containment "
            "cannot fall no matter how far adoption does. Read the two together or neither.")

    velocity = readings.get("velocity")
    assurance = readings.get("assurance")
    if velocity and assurance and assurance.numbers.get("blocking_failures", 0):
        found.append(
            "Changes are clearing the gates while a blocking control is failing, which means "
            "speed is being bought by loosening something. That is the trade the scorecard "
            "exists to make visible rather than to settle.")

    adoption = readings.get("adoption")
    if adoption and shadow and shadow.numbers.get("stopped_at_a_gate", 0):
        found.append(
            f"{shadow.numbers['stopped_at_a_gate']} provisioning attempts stopped at a gate. "
            "Friction is not failure, but it is what a Builder weighs against writing their own, "
            "so a rising number here moves adoption before adoption moves.")
    return found


# ---------------------------------------------------------------------------- assembling

def assemble(the_map: measures_module.Map, census, runs: list[dict], bundle: dict,
             trail_path: Path, inventory: Path | None = None) -> dict[str, Reading]:
    readers = {
        "adoption": lambda m: read_adoption(m, census, inventory),
        "shadow_platform": lambda m: read_shadow(m, census, inventory),
        "leverage": read_leverage,
        "velocity": lambda m: read_velocity(m, runs),
        "containment": lambda m: read_containment(m, trail_path, census),
        "reliability": lambda m: read_reliability(m, runs),
        "assurance": lambda m: read_assurance(m, bundle),
    }
    missing = [m.id for m in the_map.measures if m.id not in readers]
    if missing:
        raise RuntimeError(
            f"the map carries {', '.join(missing)} and nothing here reads it. A measure on the "
            "map with no reader is the gap this module exists to make impossible, arriving by "
            "the back door.")
    return {m.id: readers[m.id](m) for m in the_map.measures}


def render(the_map: measures_module.Map, readings: dict[str, Reading], as_at: str) -> str:
    star = the_map.north_star
    out = ["# The platform as a product", "", f"*{the_map.system}, as at {as_at}*", ""]
    out += ["Six measures, together. A measure with no source appears here saying so, in its "
            "place among the six, because a gap at the end of a list of five is invisible. Every "
            "number carries the thing it is a share of.", ""]

    benchmarked = [m for m in the_map.six if m.benchmarked_to_the_client]
    out += [f"{len(benchmarked)} of the {len(the_map.six)} are benchmarked against something "
            "counted in the client's estate rather than against this platform's own history: "
            + ", ".join(m.name.lower() for m in benchmarked) + ". The rest name the reason "
            "there is nothing to benchmark against, one reason each, because a measure showing "
            "only its own baseline reads as though it had been benchmarked.", ""]

    out += ["| measure | reading | against | state |", "|---|---|---|---|"]
    for measure in the_map.six:
        reading = readings[measure.id]
        value = reading.value or f"**{reading.why_blank}**, needs {reading.needs}"
        star_mark = " (north star)" if measure.north_star else ""
        against = _first_sentence(measure.baseline or measure.baseline_absent)
        out += [f"| **{measure.name}**{star_mark} | {value} | {against} | {measure.state} |"]
    out += [""]

    signal = [m for m in the_map.measures if not m.of_the_six]
    if signal:
        out += ["Watched beside them, because it moves first:", "",
                "| signal | reading |", "|---|---|"]
        out += [f"| **{m.name}** | "
                + (readings[m.id].value
                   or f"**{readings[m.id].why_blank}**, needs {readings[m.id].needs}")
                + " |" for m in signal]
        out += [""]

    tensions = conflicts(readings)
    out += ["## What the six say together", ""]
    if tensions:
        out += [f"{_plural(len(tensions), 'conflict')}, computed from the readings rather "
                "than written:", ""]
        out += [f"{n}. {text}" for n, text in enumerate(tensions, 1)]
    else:
        out += ["No conflicts between the measures were computed from this reading."]
    out += [""]

    out += ["## Each measure", ""]
    for measure in the_map.measures:
        reading = readings[measure.id]
        out += [f"### {measure.name}" + (" (north star)" if measure.north_star else ""), "",
                f"**Asks.** {measure.asks}", ""]
        if reading.value:
            out += [f"**Reads.** {reading.value}. {reading.detail}.", "",
                    f"**Out of.** {reading.denominator}", "",
                    f"**Against.** {measure.baseline}", ""]
        elif not measure.reportable:
            out += [f"**Not available.** {reading.denominator}", "",
                    f"It becomes a number when there is {reading.needs}, and not before.", ""]
        else:
            out += ["**Not comparable.** There is a source and this reading cannot be judged "
                    "from it. The share would be computed over whatever agents are on the "
                    "machine doing the counting, which on a runner created for this build is "
                    "only the agents this build just made, and the number it produces is high "
                    "every time.", "",
                    f"**Would be out of.** {reading.denominator}", "",
                    f"It becomes a number when there is {reading.needs}.", ""]
        out += [f"**In the client's estate.** {measure.client_baseline}"
                if measure.benchmarked_to_the_client
                else f"**Nothing in the client's estate to benchmark against.** "
                     f"{measure.client_baseline_absent}", ""]
        if measure.note:
            out += [measure.note, ""]

    out += ["---", "",
            f"Map version {the_map.version}. The north star is {star.name.lower()}: the others "
            "are healthy or unhealthy in service of it, and a platform with perfect reliability "
            "and no adoption is failing.", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The platform as a product: six measures.")
    parser.add_argument("--runs", type=Path, required=True,
                        help="the run history from scorecard.collect")
    parser.add_argument("--bundle", type=Path, required=True,
                        help="an assurance bundle, for the assurance measure")
    parser.add_argument("--trail", type=Path, default=trail.DEFAULT_TRAIL)
    parser.add_argument("--agents", type=Path, default=adoption_module.AGENTS)
    parser.add_argument("--inventory", type=Path, default=None,
                        help="an externally gathered agent list, which widens the denominator")
    parser.add_argument("--map", dest="map_path", type=Path,
                        default=measures_module.DEFAULT_MEASURES)
    parser.add_argument("--as-at", default="")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--json", dest="as_json", type=Path, default=None)
    args = parser.parse_args(argv)

    the_map = measures_module.load(args.map_path)
    census = adoption_module.census(args.trail, args.agents, args.inventory)
    runs = json.loads(args.runs.read_text(encoding="utf-8"))
    bundle = json.loads(args.bundle.read_text(encoding="utf-8"))

    readings = assemble(the_map, census, runs, bundle, args.trail, args.inventory)
    as_at = args.as_at or datetime.now().date().isoformat()
    document = render(the_map, readings, as_at)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(document, encoding="utf-8")
    if args.as_json:
        args.as_json.parent.mkdir(parents=True, exist_ok=True)
        args.as_json.write_text(json.dumps({
            "as_at": as_at, "map_version": the_map.version,
            "readings": {r.measure.id: {"state": r.measure.state, "value": r.value,
                                        "comparable": r.comparable,
                                        "denominator": r.denominator, "needs": r.needs,
                                        "numbers": r.numbers}
                         for r in readings.values()},
            "conflicts": conflicts(readings),
        }, indent=2, sort_keys=True), encoding="utf-8")
    if not args.out and not args.as_json:
        print(document)
        return 0

    blank = {r.measure.id: r.why_blank for r in readings.values() if not r.value}
    print(f"{len(the_map.six)} measures, {len(blank)} without a number"
          + (f" ({', '.join(f'{k}: {v}' for k, v in blank.items())})" if blank else "")
          + f", {len(conflicts(readings))} conflicts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
