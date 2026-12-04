"""
The six performance measures, loaded as data and checked for honesty.

`measures.toml` is the map: what each measure asks, where its number comes from, what it is a
share of, and what movement is measured against. This module loads it and refuses it if any of
those is missing, for the same reason the control catalog refuses a control that says nothing
about its framework mapping. Silence reads as whatever the reader assumes.

Five things fail at load, and all five are failures rather than warnings.

A measure with no denominator and no stated reason there is none. A coverage number without its
denominator is worse than no number: it reads as complete, and the reader supplies the missing
half from their own optimism.

A measure with no baseline and no stated reason there is none. A number with nothing to compare
it against cannot say better or worse, so it gets read as good because it was reported at all.

A measure with no client baseline and no stated reason there is none, which is a separate field
from the one above and fails separately. The module's own test is that the six are benchmarked
to the client's baseline, and a measure showing only the platform's own reads as though it had
been. Two of these have a client baseline and four do not, for four different reasons, and four
reasons written out are worth more than one blank field that every reader fills in differently.

A measure claiming `live` or `derivable` with no source, or `not_available` with one. Those are
the two directions the same lie runs in: a number nobody can trace, and a source quietly ignored.

And the count. Exactly six measures carry `of_the_six`, because the scorecard is six measures at
once and a scorecard with five on it is not short by one, it is a different claim.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MEASURES = Path(__file__).with_name("measures.toml")

#: What is known about a measure today. `derivable` is the honest middle: the data exists and
#: nothing computes it yet, which is a commitment with a named source rather than a promise.
STATES = ("live", "derivable", "not_available")

#: The module's contract. Six measures, together, or it is a different scorecard.
THE_SIX = 6


class MeasureError(Exception):
    """The map is not honest enough to build a scorecard on."""


@dataclass(frozen=True)
class Measure:
    id: str
    name: str
    asks: str
    state: str
    source: str
    denominator: str
    denominator_absent: str
    baseline: str
    baseline_absent: str
    client_baseline: str
    client_baseline_absent: str
    note: str
    of_the_six: bool
    north_star: bool

    @property
    def has_denominator(self) -> bool:
        return bool(self.denominator)

    @property
    def benchmarked_to_the_client(self) -> bool:
        """Whether movement here can be read against something counted in the client's estate."""
        return bool(self.client_baseline)

    @property
    def reportable(self) -> bool:
        """Whether a number can be put against it at all."""
        return self.state != "not_available"


@dataclass(frozen=True)
class Map:
    version: str
    system: str
    measures: tuple[Measure, ...]

    def __getitem__(self, measure_id: str) -> Measure:
        for measure in self.measures:
            if measure.id == measure_id:
                return measure
        raise KeyError(measure_id)

    @property
    def six(self) -> tuple[Measure, ...]:
        return tuple(m for m in self.measures if m.of_the_six)

    @property
    def north_star(self) -> Measure:
        return next(m for m in self.measures if m.north_star)


def _one_of(measure_id: str, field: str, present: str, absent: str, why: str) -> None:
    if bool(present) == bool(absent):
        raise MeasureError(
            f"{measure_id} must name either `{field}` or `{field}_absent`, with the reason there "
            f"is none. Not both and not neither. {why}")


def load(path: Path = DEFAULT_MEASURES) -> Map:
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError as missing:
        raise MeasureError(
            f"no measure map at {path}. The map is written before anything is instrumented, "
            "because instrumenting first means the measures get chosen from whatever the "
            "dashboard happened to make easy.") from missing
    except tomllib.TOMLDecodeError as broken:
        raise MeasureError(f"{path} does not parse: {broken}") from broken

    for field in ("version", "system"):
        if not str(raw.get(field, "")).strip():
            raise MeasureError(f"{path} does not say its {field}")

    measures = []
    for entry in raw.get("measure", []):
        for field in ("id", "name", "asks", "state"):
            if not str(entry.get(field, "")).strip():
                raise MeasureError(f"a measure in {path} has no {field}")

        measure = Measure(
            id=entry["id"], name=entry["name"], asks=entry["asks"].strip(),
            state=entry["state"],
            source=str(entry.get("source", "")).strip(),
            denominator=str(entry.get("denominator", "")).strip(),
            denominator_absent=str(entry.get("denominator_absent", "")).strip(),
            baseline=str(entry.get("baseline", "")).strip(),
            baseline_absent=str(entry.get("baseline_absent", "")).strip(),
            client_baseline=str(entry.get("client_baseline", "")).strip(),
            client_baseline_absent=str(entry.get("client_baseline_absent", "")).strip(),
            note=str(entry.get("note", "")).strip(),
            of_the_six=bool(entry.get("of_the_six", False)),
            north_star=bool(entry.get("north_star", False)),
        )

        if measure.state not in STATES:
            raise MeasureError(
                f"{measure.id} is `{measure.state}`, which is not one of {', '.join(STATES)}. "
                "What is known about a measure is one of three things, and inventing a fourth "
                "is how `not_available` gets softened into something that reads like a number.")

        _one_of(measure.id, "denominator", measure.denominator, measure.denominator_absent,
                "A share without its denominator reads as complete, and the reader fills in the "
                "missing half themselves.")
        _one_of(measure.id, "baseline", measure.baseline, measure.baseline_absent,
                "A number with nothing to compare it against cannot say better or worse, so it "
                "gets read as good because somebody bothered to report it.")
        _one_of(measure.id, "client_baseline",
                measure.client_baseline, measure.client_baseline_absent,
                "The test this scorecard is held to is that the measures are benchmarked to the "
                "client's baseline, and one showing only the platform's own reads as though it "
                "had been. Where there is nothing to benchmark against, the reason is the "
                "evidence, and one blank field is read as whatever the reader already believes.")

        if measure.reportable and not measure.source:
            raise MeasureError(
                f"{measure.id} is `{measure.state}` but names no source. A number nobody can go "
                "and check is an assertion with a decimal point in it.")
        if not measure.reportable and measure.source:
            raise MeasureError(
                f"{measure.id} is `not_available` and names a source anyway. If there is a "
                "source then the measure is derivable, and saying otherwise hides work rather "
                "than a gap.")

        measures.append(measure)

    if not measures:
        raise MeasureError(f"{path} maps no measures")

    ids = [m.id for m in measures]
    if len(set(ids)) != len(ids):
        raise MeasureError(f"{path} has duplicate measure ids")

    six = [m for m in measures if m.of_the_six]
    if len(six) != THE_SIX:
        raise MeasureError(
            f"{len(six)} measures carry `of_the_six` and the scorecard is {THE_SIX} at once. A "
            "scorecard missing one is not short by a number, it is a different claim about the "
            f"platform. Carried: {', '.join(m.id for m in six)}")

    stars = [m for m in measures if m.north_star]
    if len(stars) != 1:
        raise MeasureError(
            f"{len(stars)} measures are marked north star. Exactly one leads, and the others are "
            "healthy or unhealthy in service of it. A platform with perfect reliability and no "
            "adoption is failing, and a scorecard with two north stars cannot say that.")

    return Map(str(raw["version"]), str(raw["system"]), tuple(measures))
