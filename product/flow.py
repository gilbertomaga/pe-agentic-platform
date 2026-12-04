"""
The platform team's own flow, and the one number it is not allowed to make up.

The question this answers is not "how fast is the platform team". It is "are the Builders waiting
on the platform team", because a platform team that has become the thing people queue behind has
turned a self service product back into a ticket desk, and it happens gradually and from the
inside looks like being busy and useful.

Two halves, and they are different kinds of evidence.

**The queue** comes from the roadmap. Every open item says what it is blocked by: the platform
team, somebody else, or nothing. That is a structural field rather than a sentence, because
"are we the bottleneck" answered from prose is answered by whoever wrote the prose.

**The clock** comes from the run history the forge keeps about this repository: when a change was
written, when its build started, when it finished. Lead time is written to green. Pipeline time is
started to finished. The share of one in the other says which part of the platform team's own
cycle is spent waiting on its own build.

And then the number this module refuses to produce. **How long a Builder waits on the platform
team is not measurable here, and it is reported as not measurable rather than as zero.** Nothing
has ever waited on this platform because there has only ever been one person using it, so every
wait statistic it could compute is an empty set wearing a healthy number. That is the same
failure the adoption census was caught in, where a clean runner with no agents on it produced a
hundred percent adoption and the number was arithmetically correct and completely wrong. A
measure whose best possible value and whose uninformative value are the same number has to say
which of the two it is looking at, every time, out loud.

So `builder_wait` returns None while the population is unknown, the document prints the reason
where the number would be, and a test asserts that no zero ever appears in that position. The
population is known the day there is an inventory, which is R-16 on the roadmap, and not before.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from golden_path import adoption
from product import roadmap as roadmap_module

#: What the census says when its denominator is the machine that happened to run it. While this
#: is the denominator there is no Builder population, so there is no wait to measure.
ONE_HOST = "this host only"

#: Said where a number would go. Never a zero, which is the point of the whole module.
NOT_MEASURABLE = "not measurable"

#: Above this share of lead time, the platform team's cycle is mostly its own build.
DOMINANT = 0.5


def _when(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


@dataclass(frozen=True)
class Change:
    """One change that cleared every gate, with both of its clocks."""

    sha: str
    written: datetime
    started: datetime
    finished: datetime

    @property
    def lead_minutes(self) -> float:
        return (self.finished - self.written).total_seconds() / 60

    @property
    def pipeline_minutes(self) -> float:
        return (self.finished - self.started).total_seconds() / 60


def changes(runs: list[dict]) -> list[Change]:
    """The green runs whose commit git could date. The rest are dropped rather than guessed."""
    found = []
    for run in runs:
        if run.get("conclusion") != "success":
            continue
        written = _when(run.get("authored", ""))
        started, finished = _when(run.get("started", "")), _when(run.get("finished", ""))
        if not (written and started and finished) or finished < written:
            continue
        found.append(Change(sha=run.get("sha", "")[:7], written=written,
                            started=started, finished=finished))
    return sorted(found, key=lambda c: c.written)


def in_flight(found: list[Change]) -> int:
    """The most changes open at once: written and not yet green.

    Work in progress on a repository with one author is arithmetic rather than a finding, and it
    is reported with that said. It becomes a real number when two people are writing at once.
    """
    most = 0
    for change in found:
        overlapping = len([c for c in found
                           if c.written <= change.written <= c.finished])
        most = max(most, overlapping)
    return most


@dataclass(frozen=True)
class Flow:
    changes: tuple[Change, ...]
    wip: int
    builders: int | None
    denominator: str
    blocked_here: tuple[roadmap_module.Item, ...]
    blocked_elsewhere: tuple[roadmap_module.Item, ...]
    unblocked: tuple[roadmap_module.Item, ...]

    @property
    def lead_minutes(self) -> float | None:
        return statistics.median(c.lead_minutes for c in self.changes) if self.changes else None

    @property
    def pipeline_minutes(self) -> float | None:
        if not self.changes:
            return None
        return statistics.median(c.pipeline_minutes for c in self.changes)

    @property
    def pipeline_share(self) -> float | None:
        """How much of the platform team's own cycle is spent waiting on its own build."""
        lead, pipeline = self.lead_minutes, self.pipeline_minutes
        if lead is None or pipeline is None or lead <= 0:
            return None
        return min(pipeline / lead, 1.0)

    @property
    def constraint(self) -> str:
        share = self.pipeline_share
        if share is None:
            return "not enough history to say"
        if share >= DOMINANT:
            return "the build itself"
        return "the person writing the change"

    @property
    def builder_wait(self) -> None:
        """Deliberately never a number. See the module docstring.

        There is no branch here that returns a figure. A reader looking for the condition under
        which this starts reporting one should not find it, because the condition is a second
        Builder and the code cannot detect that for itself.
        """
        return None

    @property
    def the_team_is_the_queue(self) -> bool:
        return bool(self.blocked_here)


def measure(runs: list[dict], product: roadmap_module.Product,
            census: adoption.Census) -> Flow:
    found = changes(runs)
    known = None if census.denominator == ONE_HOST else census.total
    return Flow(
        changes=tuple(found),
        wip=in_flight(found),
        builders=known,
        denominator=census.denominator,
        blocked_here=tuple(i for i in product.open if i.blocked_by == "platform"),
        blocked_elsewhere=tuple(i for i in product.open if i.blocked_by == "elsewhere"),
        unblocked=tuple(i for i in product.open if i.blocked_by == "nothing"),
    )


def render(flow: Flow) -> str:
    lead, pipeline, share = flow.lead_minutes, flow.pipeline_minutes, flow.pipeline_share
    lines = [
        "# The platform team's own flow",
        "",
        "## Is anybody waiting on the platform team",
        "",
        f"**How long a Builder waits: {NOT_MEASURABLE}.** The denominator is "
        f"`{flow.denominator}`, so there is no Builder population and every wait this could "
        "compute is an empty set wearing a healthy number. It is not zero and it is not good. "
        "It becomes a number the day an inventory exists, which is R-16 on the roadmap.",
        "",
    ]

    if flow.the_team_is_the_queue:
        blocked = ", ".join(f"{i.id} {i.title}" for i in flow.blocked_here)
        lines += [f"**{len(flow.blocked_here)} open items are blocked by the platform team**: "
                  f"{blocked}. That is the measure saying to invest in self service rather than "
                  "in working harder.", ""]
    else:
        lines += ["**Nothing on the roadmap is blocked by the platform team.** "
                  f"{len(flow.blocked_elsewhere)} of {len(flow.blocked_elsewhere) + len(flow.unblocked)} "
                  "open items wait on somebody else's calendar or on a second Builder existing. "
                  "That reads well and means little: it is a queue with one person in it, and "
                  "the only honest use of it is as the baseline the day a second person joins.",
                  ""]

    lines += [
        "## The platform team's own cycle",
        "",
        "| | |",
        "|---|---|",
        f"| Changes that cleared every gate | {len(flow.changes)} |",
        f"| Lead time, written to green, median | "
        f"{f'{lead:.1f} min' if lead is not None else NOT_MEASURABLE} |",
        f"| Of which the build itself | "
        f"{f'{pipeline:.1f} min' if pipeline is not None else NOT_MEASURABLE} |",
        f"| The build's share of the cycle | "
        f"{f'{share:.0%}' if share is not None else NOT_MEASURABLE} |",
        f"| Changes open at once, most | {flow.wip} |",
        "",
        f"The constraint on the platform team's own cycle is **{flow.constraint}**.",
        "",
        "Both numbers have the same limit and it is worth stating rather than discovering. On a "
        "repository with one author and no review, lead time is the time that author took plus "
        "the time the build takes. It measures a person and a pipeline, not a delivery system, "
        "and reading it as the second is the vanity metric this discipline warns about. The "
        "share is the part that survives that limit: it is a ratio of two things measured the "
        "same way, so it says something about where the cycle goes even when neither number "
        "generalises.",
        "",
        f"Work in progress of {flow.wip} is arithmetic rather than a finding, for the same "
        "reason. It becomes a real number when two people are writing at once.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="The platform team's own flow, and whether it is the queue.")
    parser.add_argument("--runs", type=Path, help="the run history the forge saw")
    parser.add_argument("--roadmap", type=Path, default=roadmap_module.DEFAULT_ROADMAP)
    parser.add_argument("--feedback", type=Path, default=roadmap_module.DEFAULT_FEEDBACK)
    parser.add_argument("--inventory", type=Path,
                        help="an externally gathered list of agents, which widens the population")
    parser.add_argument("--out", type=Path, help="where to write the document")
    parser.add_argument("--json", dest="as_json", type=Path, help="the same, as data")
    args = parser.parse_args(argv)

    runs: list[dict] = []
    if args.runs and args.runs.exists():
        runs = json.loads(args.runs.read_text(encoding="utf-8"))

    try:
        product = roadmap_module.load(args.roadmap, args.feedback)
    except roadmap_module.RoadmapError as broken:
        print(f"the roadmap does not describe this repository: {broken}", file=sys.stderr)
        return 1

    flow = measure(runs, product, adoption.census(inventory=args.inventory))

    document = render(flow)
    if args.out:
        args.out.write_text(document, encoding="utf-8")
    else:
        print(document)

    if args.as_json:
        args.as_json.write_text(json.dumps({
            "builder_wait": NOT_MEASURABLE,
            "denominator": flow.denominator,
            "changes": len(flow.changes),
            "lead_minutes": round(flow.lead_minutes, 1) if flow.lead_minutes else None,
            "pipeline_minutes": (round(flow.pipeline_minutes, 1)
                                 if flow.pipeline_minutes else None),
            "pipeline_share": (round(flow.pipeline_share, 3)
                               if flow.pipeline_share is not None else None),
            "wip": flow.wip,
            "constraint": flow.constraint,
            "blocked_by_the_platform_team": [i.id for i in flow.blocked_here],
            "blocked_elsewhere": [i.id for i in flow.blocked_elsewhere],
        }, indent=2) + "\n", encoding="utf-8")

    print(f"builder wait: {NOT_MEASURABLE}. "
          f"{len(flow.blocked_here)} open items blocked by the platform team. "
          f"The constraint on its own cycle is {flow.constraint}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
