"""
The roadmap, and the rule that every item has to say what put it there.

A platform roadmap is the easiest document in this repository to write dishonestly, because
nothing checks it. The measures have sources, the controls have evidence, the incidents are
reconciled against the forge. A roadmap is a list of sentences, and a list of sentences about
what matters to users is indistinguishable, once written down, from a list of what the person
holding the pen found interesting.

So `driven_by` is resolved here, at load, against the four things in this repository that are
already evidence: the scorecard's measures, the feedback register, the incident register and the
service levels. An item pointing at nothing fails the build. This is the same mechanism the
incident response uses on the tests and workflow steps it names, and it is here for the same
reason: a document about the repository goes stale silently, and silence reads as still true.

Four things fail at load.

**An unresolvable driver.** Covered above. It is the rule the whole file exists for.

**Retiring something that was never shipped.** `retired` requires a ship date. Taking out
something nobody was ever offered is cancelling, and calling it retirement is how a platform
claims a discipline it has not practised. There is a `cancelled` state and it costs nothing to
use, which is exactly why the distinction has to be enforced rather than left to good intentions.

**Retiring without something that was counted.** `measured_by` is required on a retirement. The
normal failure here is retiring on a hunch, and it is invisible afterwards: the thing is gone,
nobody can check, and the platform gets credit for a discipline it performed once by instinct.

**Platform work ranked above Builder work.** Among open items, nothing worth only to the platform
team may be ranked above something worth to a Builder or the client. `worth_to` is read as who
receives the value and not who does the work, so platform work that removes a wait a Builder was
sitting in is worth_to builder. Labelling by who does the work is how a platform backlog fills
with the platform team's own conveniences while every item still looks justified.

What is reported rather than failed: where the work came from. A platform that hears only from
its own instruments hears only what it already thought to measure, which is a comfortable kind of
deafness, because the instruments agree with the person who chose them. The split between people
and instruments is on the document every run, and so is the count of shipped items that came from
somebody outside this repository, which is the only evidence that the loop is a loop.
"""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from observability import slo
from reliability import incidents as incidents_module
from scorecard import measures as measures_module

DEFAULT_ROADMAP = Path(__file__).with_name("roadmap.toml")
DEFAULT_FEEDBACK = Path(__file__).with_name("feedback.toml")

#: Who receives the value. Not who does the work, which is the distinction the ordering rule
#: rests on and the one that is easy to let slide.
WORTH = ("builder", "client", "platform")

#: `retired` and `cancelled` are the pair worth keeping apart. See the module docstring.
STATES = ("shipped", "retired", "cancelled", "next")

#: Where a piece of feedback came from. Counted and published, never failed on.
SOURCES = ("person", "instrument")

#: What an open item is waiting on, structurally rather than in prose. The flow report answers
#: "is the platform team the thing anybody waits on" from this field, and a question answered
#: from a sentence about the queue is answered from the sentence.
BLOCKED = ("platform", "elsewhere", "nothing")

OPEN = "next"


class RoadmapError(Exception):
    """The roadmap claims something the repository cannot support."""


@dataclass(frozen=True)
class Note:
    """One thing the platform was told, and what became of it."""

    id: str
    source: str
    role: str
    on: str
    said: str
    became: str
    declined_because: str

    @property
    def acted_on(self) -> bool:
        return bool(self.became)

    @property
    def from_a_person(self) -> bool:
        return self.source == "person"


@dataclass(frozen=True)
class Item:
    id: str
    title: str
    state: str
    worth_to: str
    driven_by: str
    shipped_on: str
    retired_on: str
    commit: str
    measured_by: str
    cancelled_because: str
    waiting_on: str
    blocked_by: str
    rank: int | None
    note: str

    @property
    def open(self) -> bool:
        return self.state == OPEN

    @property
    def external(self) -> bool:
        """Whether somebody outside this repository put it here."""
        return self.driven_by.startswith("feedback:")


@dataclass(frozen=True)
class Product:
    version: str
    system: str
    items: tuple[Item, ...]
    notes: tuple[Note, ...]

    def __getitem__(self, item_id: str) -> Item:
        for item in self.items:
            if item.id == item_id:
                return item
        raise KeyError(item_id)

    @property
    def open(self) -> tuple[Item, ...]:
        return tuple(sorted((i for i in self.items if i.open), key=lambda i: i.rank or 0))

    def in_state(self, state: str) -> tuple[Item, ...]:
        return tuple(i for i in self.items if i.state == state)


def unresolved(reference: str, known_feedback: set[str]) -> str:
    """Empty when the driver names something that exists, otherwise why it does not."""
    kind, _, name = reference.partition(":")
    if not name:
        return f"{reference!r} has no kind. Write measure:, feedback:, incident: or slo:"
    lookups = {
        "measure": (measures_module.load, "no measure named"),
        "incident": (incidents_module.load, "no incident named"),
        "slo": (slo.load, "no objective named"),
    }
    if kind == "feedback":
        return "" if name in known_feedback else f"no feedback recorded as {name}"
    if kind in lookups:
        loader, complaint = lookups[kind]
        try:
            loader()[name]
        except KeyError:
            return f"{complaint} {name}"
        return ""
    return (f"{kind!r} is not a kind of driver. "
            "Write measure:, feedback:, incident: or slo:")


def _notes(raw: dict, path: Path) -> tuple[Note, ...]:
    notes, seen = [], set()
    for entry in raw.get("feedback", []):
        note_id = entry.get("id", "")
        if not note_id:
            raise RoadmapError(f"{path}: a feedback entry with no id")
        if note_id in seen:
            raise RoadmapError(f"{path}: {note_id} is recorded twice")
        seen.add(note_id)

        source = entry.get("from", "")
        if source not in SOURCES:
            raise RoadmapError(
                f"{note_id}: from is {source!r}. Write one of {', '.join(SOURCES)}. "
                "Which of the two it was is the thing this register is counting.")
        for field in ("role", "said"):
            if not entry.get(field, "").strip():
                raise RoadmapError(f"{note_id} records no {field}")

        became = entry.get("became", "")
        declined = entry.get("declined_because", "").strip()
        if bool(became) == bool(declined):
            raise RoadmapError(
                f"{note_id} must either name the roadmap item it became or say why it was "
                "declined, and not both. Feedback with neither is feedback that was collected, "
                "and collecting is the half that gets reported.")

        notes.append(Note(id=note_id, source=source, role=entry["role"].strip(),
                          on=entry.get("on", ""), said=entry["said"].strip(),
                          became=became, declined_because=declined))
    return tuple(notes)


def _state_fields(item: Item) -> None:
    """What each state has to carry before it is allowed to claim itself."""
    if item.state == "shipped" and not (item.shipped_on and item.commit):
        raise RoadmapError(f"{item.id} is shipped and names no date and commit")

    if item.state == "retired":
        if not item.shipped_on:
            raise RoadmapError(
                f"{item.id} is retired and was never shipped. Taking out something nobody was "
                "offered is cancelling. There is a state for it, and the difference is whether "
                "the platform is claiming a discipline it has practised.")
        if not item.retired_on:
            raise RoadmapError(f"{item.id} is retired and names no date")
        if not item.measured_by:
            raise RoadmapError(
                f"{item.id} is retired against nothing that was counted. Retiring on a hunch is "
                "invisible afterwards, because the thing is gone and nobody can check.")

    if item.state == "cancelled":
        if not item.cancelled_because:
            raise RoadmapError(f"{item.id} is cancelled and says nothing about why")
        if item.shipped_on:
            raise RoadmapError(f"{item.id} is cancelled and carries a ship date. It was retired.")

    if item.open:
        if item.rank is None:
            raise RoadmapError(
                f"{item.id} is open and unranked. An unranked roadmap is a backlog, and the "
                "order is the only part of a roadmap anybody acts on.")
        if not item.waiting_on:
            raise RoadmapError(f"{item.id} is open and says nothing about what it waits on")
        if item.blocked_by not in BLOCKED:
            raise RoadmapError(
                f"{item.id}: blocked_by is {item.blocked_by!r}. Write one of "
                f"{', '.join(BLOCKED)}. Whether the platform team is the thing anybody waits on "
                "has to be answerable from the queue rather than from a sentence about it.")


def _ordering(items: tuple[Item, ...]) -> None:
    """Nothing worth only to the platform sits above Builder or client work."""
    above: list[Item] = []
    for item in items:
        if item.worth_to == "platform":
            above.append(item)
            continue
        blockers = [a.id for a in above]
        if blockers:
            raise RoadmapError(
                f"{item.id} is worth to the {item.worth_to} and is ranked below "
                f"{', '.join(blockers)}, which is worth only to the platform team. Value is who "
                "receives it, not who does the work. Platform work that removes a wait a Builder "
                "was sitting in is worth_to builder, and anything that is genuinely only the "
                "platform team's own comfort goes last.")


def load(roadmap: Path = DEFAULT_ROADMAP, feedback: Path = DEFAULT_FEEDBACK) -> Product:
    try:
        with open(feedback, "rb") as fh:
            raw_feedback = tomllib.load(fh)
        with open(roadmap, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError as missing:
        raise RoadmapError(f"no roadmap at {roadmap} and {feedback}") from missing
    except tomllib.TOMLDecodeError as broken:
        raise RoadmapError(f"the roadmap does not parse: {broken}") from broken

    notes = _notes(raw_feedback, feedback)
    known = {note.id for note in notes}

    items, seen = [], set()
    for entry in raw.get("item", []):
        item_id = entry.get("id", "")
        if not item_id:
            raise RoadmapError(f"{roadmap}: an item with no id")
        if item_id in seen:
            raise RoadmapError(f"{roadmap}: {item_id} appears twice")
        seen.add(item_id)

        if not entry.get("title", "").strip():
            raise RoadmapError(f"{item_id} has no title")
        state = entry.get("state", "")
        if state not in STATES:
            raise RoadmapError(f"{item_id}: state is {state!r}. Write one of {', '.join(STATES)}")
        worth = entry.get("worth_to", "")
        if worth not in WORTH:
            raise RoadmapError(
                f"{item_id}: worth_to is {worth!r}. Write one of {', '.join(WORTH)}, read as who "
                "receives the value rather than who does the work.")

        driver = entry.get("driven_by", "")
        if not driver:
            raise RoadmapError(
                f"{item_id} names nothing that put it there. An item with no evidence behind it "
                "is a preference, and a written preference reads exactly like a need.")
        why = unresolved(driver, known)
        if why:
            raise RoadmapError(f"{item_id} is driven by {driver!r}: {why}")

        item = Item(id=item_id, title=entry["title"].strip(), state=state, worth_to=worth,
                    driven_by=driver, shipped_on=entry.get("shipped_on", ""),
                    retired_on=entry.get("retired_on", ""), commit=entry.get("commit", ""),
                    measured_by=entry.get("measured_by", "").strip(),
                    cancelled_because=entry.get("cancelled_because", "").strip(),
                    waiting_on=entry.get("waiting_on", "").strip(),
                    blocked_by=entry.get("blocked_by", ""), rank=entry.get("rank"), note=entry.get("note", "").strip())
        _state_fields(item)
        items.append(item)

    ranks = [i.rank for i in items if i.open]
    if len(ranks) != len(set(ranks)):
        raise RoadmapError(f"{roadmap}: two open items share a rank, so the order is not one")

    product = Product(version=raw.get("version", ""), system=raw.get("system", ""),
                      items=tuple(items), notes=notes)
    _ordering(product.open)

    for note in notes:
        if note.became and note.became not in seen:
            raise RoadmapError(
                f"{note.id} became {note.became}, which is not on the roadmap. Feedback pointing "
                "at an item that does not exist is how a register of promises forms.")
    return product


def _count(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def heard_from(product: Product) -> dict[str, int]:
    """Where the feedback came from, and how much of it went anywhere."""
    people = [n for n in product.notes if n.from_a_person]
    return {
        "entries": len(product.notes),
        "from_people": len(people),
        "from_instruments": len(product.notes) - len(people),
        "acted_on": len([n for n in product.notes if n.acted_on]),
        "declined": len([n for n in product.notes if not n.acted_on]),
    }


def render(product: Product) -> str:
    heard = heard_from(product)
    shipped = product.in_state("shipped")
    retired = product.in_state("retired")
    cancelled = product.in_state("cancelled")
    external = [i for i in shipped + retired if i.external]

    lines = [
        "# The roadmap",
        "",
        f"{_count(len(shipped), 'item')} shipped, {_count(len(retired), 'retirement')}, "
        f"{_count(len(cancelled), 'item')} cancelled, {_count(len(product.open), 'item')} open.",
        "",
        f"{len(external)} of the {len(shipped) + len(retired)} closed items were put there by "
        "somebody outside this repository rather than by the platform team. That ratio is the "
        "only evidence the loop is a loop and not a plan.",
        "",
        "## Next, in order",
        "",
        "| # | Item | Worth to | Driven by | Waiting on | Blocked by |",
        "|---|---|---|---|---|---|",
    ]
    for item in product.open:
        lines.append(f"| {item.rank} | {item.title} | {item.worth_to} | `{item.driven_by}` "
                     f"| {item.waiting_on} | {item.blocked_by} |")

    lines += ["", "## What was retired, and against what", ""]
    if retired:
        for item in retired:
            lines += [f"**{item.id} {item.title}**, shipped {item.shipped_on}, "
                      f"retired {item.retired_on}.", "", item.measured_by, ""]
    else:
        lines += ["Nothing. Said plainly rather than left blank: a platform that has retired "
                  "nothing has either built only things people wanted or has not looked.", ""]

    if cancelled:
        lines += ["## What was cancelled before it shipped", ""]
        for item in cancelled:
            lines += [f"**{item.id} {item.title}.** {item.cancelled_because}", ""]

    lines += [
        "## Where the work came from",
        "",
        f"{_count(heard['entries'], 'entry', 'entries')} in the feedback register: "
        f"{heard['from_people']} from people, {heard['from_instruments']} from the platform's own "
        f"instruments. {heard['acted_on']} became roadmap items and {heard['declined']} were "
        "declined with a reason.",
        "",
        "A platform that hears only from its instruments hears only what it already thought to "
        "measure. The split is here so that the day it tilts is visible.",
        "",
        "### Declined, with the reason",
        "",
    ]
    declined = [n for n in product.notes if not n.acted_on]
    if declined:
        for note in declined:
            lines += [f"**{note.id}**, from {note.role}. {note.said}", "",
                      f"> {note.declined_because}", ""]
    else:
        lines += ["Nothing was declined, which is worth being suspicious of rather than proud "
                  "of.", ""]

    lines += ["## Shipped", "", "| Item | Worth to | Driven by | On | Commit |",
              "|---|---|---|---|---|"]
    for item in shipped:
        lines.append(f"| {item.title} | {item.worth_to} | `{item.driven_by}` "
                     f"| {item.shipped_on} | `{item.commit}` |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The platform's roadmap, and what drives it.")
    parser.add_argument("--roadmap", type=Path, default=DEFAULT_ROADMAP)
    parser.add_argument("--feedback", type=Path, default=DEFAULT_FEEDBACK)
    parser.add_argument("--out", type=Path, help="where to write the document")
    parser.add_argument("--json", dest="as_json", type=Path, help="the same, as data")
    args = parser.parse_args(argv)

    try:
        product = load(args.roadmap, args.feedback)
    except RoadmapError as broken:
        print(f"the roadmap does not describe this repository: {broken}", file=sys.stderr)
        return 1

    document = render(product)
    if args.out:
        args.out.write_text(document, encoding="utf-8")
    else:
        print(document)

    if args.as_json:
        args.as_json.write_text(json.dumps({
            "version": product.version,
            "system": product.system,
            "heard": heard_from(product),
            "open": [{"rank": i.rank, "id": i.id, "title": i.title, "worth_to": i.worth_to,
                      "driven_by": i.driven_by, "waiting_on": i.waiting_on,
                      "blocked_by": i.blocked_by}
                     for i in product.open],
            "shipped": [i.id for i in product.in_state("shipped")],
            "retired": [{"id": i.id, "measured_by": i.measured_by}
                        for i in product.in_state("retired")],
            "cancelled": [i.id for i in product.in_state("cancelled")],
        }, indent=2) + "\n", encoding="utf-8")

    print(f"{_count(len(product.in_state('shipped')), 'item')} shipped, "
          f"{_count(len(product.in_state('retired')), 'retirement')}, "
          f"{_count(len(product.open), 'open item')}. "
          f"{heard_from(product)['from_people']} of "
          f"{_count(len(product.notes), 'entry', 'entries')} came from a person.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
