"""
Error budgets: what is left of the unreliability the objectives allow, and what that means today.

An objective of ninety percent is a ten percent budget. Spend it slowly and there is room to ship
quickly; spend it and the next thing to work on is reliability. That is the whole mechanism, and
the two ways it goes wrong are both about what happens when the number is missing or disliked.

**A budget nobody can measure is not a full budget.** This is the one that matters. Three of the
five objectives have too little history to report, and the tempting default is to treat an
unmeasured budget as healthy, because that is the answer that lets work continue. It is also the
answer that is wrong in the flattering direction every single time. An unmeasured budget reads
`unknown` here, the pace it recommends is `unknown`, and the document says how many are in that
state, because "we do not know how reliable this is" is a different sentence from "this is
reliable" and only one of them is an argument for shipping.

**It is a tool for a conversation, not a stick.** Nothing here fails a build. A budget that stops
the pipeline is a gate wearing a budget's name, and it gets routed around the first time somebody
disagrees with it, taking the conversation with it. What this produces is a recommendation with
the evidence attached, which is what lets somebody overrule it on the record rather than quietly.

As at the day this was written one budget is measurable and it is spent: SLO-05 is at 81 percent
against 90, so the recommendation is to stabilise. The work being done the day it first said that
is this module, which is the only reason the recommendation and the behaviour agree. The honest
test of an error budget is the first time they do not.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from observability import slo, telemetry

SHIP, STABILISE, UNKNOWN = "ship", "stabilise", "unknown"


@dataclass(frozen=True)
class Budget:
    objective: slo.Objective
    status: slo.Status

    @property
    def allowed(self) -> float:
        """The unreliability the objective permits. A 90% objective is a 10% budget."""
        return 1 - slo.target(self.objective)

    @property
    def remaining(self) -> float | None:
        """The share of the budget still unspent, or None when it cannot be measured.

        It goes negative and is not clamped. Overspent four times over is a different situation
        from overspent by a tenth, and a floor at zero, or at minus one, hides which of the two
        this is in the direction that looks better.
        """
        if self.status.attained is None or self.allowed == 0:
            return None
        return 1 - (1 - self.status.attained) / self.allowed

    @property
    def pace(self) -> str:
        if self.remaining is None:
            return UNKNOWN
        return SHIP if self.remaining > 0 else STABILISE

    @property
    def reading(self) -> str:
        left = self.remaining
        if left is None:
            return "unknown"
        if left > 0:
            return f"{left:.0%} of a {self.allowed:.0%} budget left"
        if left == 0:
            return f"a {self.allowed:.0%} budget, exactly spent"
        return f"spent, and {-left:.0%} past it"


def budgets(levels: slo.Levels, status: dict[str, slo.Status]) -> list[Budget]:
    return [Budget(o, status[o.id]) for o in levels.objectives if o.id in status]


def _count(some: list[Budget], total: int) -> str:
    return f"{len(some)} of {total} budgets {'is' if len(some) == 1 else 'are'}"


def pace(found: list[Budget]) -> tuple[str, str]:
    """What the budgets together say about the pace of change, and why.

    A spent budget decides it. Otherwise an unknown one blocks the recommendation rather than
    being rounded to healthy, because the question is whether reliability is known to be fine.
    """
    spent = [b for b in found if b.pace == STABILISE]
    unknown = [b for b in found if b.pace == UNKNOWN]
    if spent:
        return STABILISE, (
            f"{_count(spent, len(found))} spent "
            f"({', '.join(b.objective.id for b in spent)}). The next thing to work on is "
            "reliability, and shipping something else is a decision somebody should make out "
            "loud rather than by not looking.")
    if unknown:
        return UNKNOWN, (
            f"{_count(unknown, len(found))} not measurable yet "
            f"({', '.join(b.objective.id for b in unknown)}). Not knowing how reliable this is "
            "is a different sentence from it being reliable, and only one of them argues for "
            "shipping faster.")
    return SHIP, ("Every budget has room. This is the state the mechanism exists to let you "
                  "spend: ship, and watch what it costs.")


def render(levels: slo.Levels, found: list[Budget]) -> str:
    verdict, why = pace(found)
    out = ["# Error budgets", "",
           f"**The pace of change: {verdict}.** {why}", "",
           "A budget is what is left of the unreliability an objective allows. None of these "
           "fails a build: a budget that stops the pipeline is a gate wearing a budget's name, "
           "and it gets routed around the first time somebody disagrees with it, taking the "
           "conversation with it.", "",
           "| | objective | attained | budget left | pace |", "|---|---|---|---|---|"]
    for budget in found:
        attained = ("not comparable" if budget.status.attained is None
                    else f"{budget.status.attained:.0%}")
        out += [f"| `{budget.objective.id}` | {budget.objective.objective} | {attained} | "
                f"{budget.reading} | {budget.pace} |"]
    out += [""]

    spent = [b for b in found if b.pace == STABILISE]
    if spent:
        out += ["## What is being spent on", ""]
        for budget in spent:
            out += [f"**`{budget.objective.id}`** {budget.objective.symptom}", "",
                    f"{budget.status.detail}, against {budget.objective.objective} over "
                    f"{budget.objective.window}.", ""]

    if levels.uncovered:
        out += ["## Attributes with no budget", "",
                "An attribute with no objective has no budget either, and saying nothing about "
                "it would read as covered.", ""]
        out += [f"- **{u.attribute}**: {' '.join(u.because.split()).split('.')[0]}. The reasoning "
                "is in the service levels." for u in levels.uncovered]
        out += [""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="What the error budgets say about the pace.")
    parser.add_argument("--telemetry", type=Path, required=True)
    parser.add_argument("--runs", type=Path, default=None)
    parser.add_argument("--slos", type=Path, default=slo.DEFAULT_SLOS)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--json", dest="as_json", type=Path, default=None)
    args = parser.parse_args(argv)

    levels = slo.load(args.slos)
    runs = json.loads(args.runs.read_text(encoding="utf-8")) if args.runs else None
    status = slo.measure(levels, telemetry.read(args.telemetry), runs)
    found = budgets(levels, status)
    document = render(levels, found)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(document, encoding="utf-8")
    if args.as_json:
        verdict, why = pace(found)
        args.as_json.parent.mkdir(parents=True, exist_ok=True)
        args.as_json.write_text(json.dumps({
            "pace": verdict, "why": why,
            "budgets": {b.objective.id: {"allowed": b.allowed, "remaining": b.remaining,
                                         "pace": b.pace} for b in found},
        }, indent=2, sort_keys=True), encoding="utf-8")
    if not args.out and not args.as_json:
        print(document)
        return 0

    verdict, why = pace(found)
    print(f"pace: {verdict}. {why}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
