"""
Incidents, discovered rather than declared, and postmortems that cannot name a person.

Two decisions carry this module and both are in the loading.

**The incident list comes from the forge.** A red run on the default branch is an incident
whether or not anybody wrote it down, so the register is reconciled against the run history and
an unaccounted window fails. A register of incidents somebody remembered to file is a register of
the incidents that were comfortable to file, and the ones left out are not random: they are the
embarrassing ones and the ones nobody noticed, which are the two kinds worth reading.

**A postmortem has to say what would have caught it, and may not name a person.** The required
field is `what_would_have_caught_it`, and `who`, `blamed` and `responsible` are load failures.
This is not politeness. A register that names people is a register people stop filing honestly,
and once it is unreliable the only remaining source of truth is the forge, which knows that
something went red and nothing about why.

Consecutive red runs are one incident, the same rule the scorecard uses, and for the same reason:
counting each separately turns one problem fixed on the third attempt into three incidents with a
flattering mean. It has a cost, and INC-02 is where it showed: one window held two unrelated
causes and the entry has to carry both.
"""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DEFAULT_REGISTER = Path(__file__).with_name("incidents.toml")

#: Keys that turn a postmortem into an attribution. Refused at load.
NEVER = ("who", "blamed", "responsible", "at_fault")


class IncidentError(Exception):
    """The incident record and the forge disagree about what happened."""


@dataclass(frozen=True)
class Incident:
    id: str
    opened: str
    restored_by: str
    severity: str
    what_happened: str
    why: str
    what_would_have_caught_it: str
    fixed_by: str
    fix: str
    no_fix_because: str

    @property
    def fixed(self) -> bool:
        return bool(self.fixed_by)


@dataclass(frozen=True)
class Register:
    version: str
    incidents: tuple[Incident, ...]

    def __getitem__(self, incident_id: str) -> Incident:
        for incident in self.incidents:
            if incident.id == incident_id:
                return incident
        raise KeyError(incident_id)


def load(path: Path = DEFAULT_REGISTER) -> Register:
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError as missing:
        raise IncidentError(f"no incident register at {path}") from missing
    except tomllib.TOMLDecodeError as broken:
        raise IncidentError(f"{path} does not parse: {broken}") from broken

    if not str(raw.get("version", "")).strip():
        raise IncidentError(f"{path} does not say its version")

    incidents = []
    for entry in raw.get("incident", []):
        named = sorted(k for k in NEVER if k in entry)
        if named:
            raise IncidentError(
                f"{entry.get('id', 'an incident')} names {', '.join(named)}. A postmortem does "
                "not have a person in it. Not out of politeness: a register that names people is "
                "one people stop filing honestly, and an unreliable register leaves the forge as "
                "the only source, which knows that something went red and nothing about why.")

        for field in ("id", "opened", "restored_by", "what_happened", "why",
                      "what_would_have_caught_it"):
            if not str(entry.get(field, "")).strip():
                raise IncidentError(
                    f"{entry.get('id', 'an incident')} has no {field}. "
                    "`what_would_have_caught_it` is the one that matters: who did it is never an "
                    "output, and what would have stopped it reaching anybody is the only answer "
                    "that changes the next one.")

        incident = Incident(
            id=entry["id"], opened=entry["opened"], restored_by=entry["restored_by"],
            severity=str(entry.get("severity", "blocking")),
            what_happened=entry["what_happened"].strip(), why=entry["why"].strip(),
            what_would_have_caught_it=entry["what_would_have_caught_it"].strip(),
            fixed_by=str(entry.get("fixed_by", "")).strip(),
            fix=str(entry.get("fix", "")).strip(),
            no_fix_because=str(entry.get("no_fix_because", "")).strip())

        if bool(incident.fixed_by) == bool(incident.no_fix_because):
            raise IncidentError(
                f"{incident.id} must name either `fixed_by`, the commit that landed the fix, or "
                "`no_fix_because`. A postmortem whose finding never became a change is a "
                "document, and the point of the practice is the change.")

        incidents.append(incident)

    if not incidents:
        raise IncidentError(f"{path} records no incidents")

    ids = [i.id for i in incidents]
    if len(set(ids)) != len(ids):
        raise IncidentError(f"{path} has duplicate incident ids")
    return Register(str(raw["version"]), tuple(incidents))


# --------------------------------------------------------- what the forge says happened

@dataclass(frozen=True)
class Window:
    """One incident as the forge saw it: first red run to the green one that ended it."""
    opened: str
    restored_by: str
    red_runs: int
    minutes: float


def _when(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None


def windows(runs: list[dict]) -> list[Window]:
    """Every incident the forge knows about. Consecutive red runs are one."""
    found, opened, reds = [], None, 0
    for run in runs:
        if run.get("conclusion") == "failure":
            opened = opened or run
            reds += 1
        elif run.get("conclusion") == "success" and opened is not None:
            start, end = _when(opened["started"]), _when(run["finished"])
            found.append(Window(opened["started"], run["sha"][:7], reds,
                                round((end - start).total_seconds() / 60, 1)
                                if start and end else 0.0))
            opened, reds = None, 0
    return found


def reconcile(register: Register, runs: list[dict]) -> list[str]:
    """Every window the forge has and the register does not. Empty means accounted for."""
    filed = {i.opened for i in register.incidents}
    return [f"a {w.minutes:.0f} minute incident opened {w.opened}, restored by {w.restored_by}, "
            f"has no entry in the register" for w in windows(runs) if w.opened not in filed]


def mttr(found: list[Window]) -> float | None:
    return sum(w.minutes for w in found) / len(found) if found else None


# -------------------------------------------------------------------------- reporting

def render(register: Register, found: list[Window], unaccounted: list[str]) -> str:
    times = [w.minutes for w in found]
    out = ["# Incidents", "",
           "Discovered from the forge and reconciled against the register, so an incident cannot "
           "be left out by not being written down. Every entry says what would have caught it. "
           "None of them says who.", ""]

    if times:
        trend = ("falling" if len(times) > 1 and times[-1] < times[0]
                 else "rising" if len(times) > 1 and times[-1] > times[0] else "flat")
        out += [f"{len(found)} incidents, MTTR {mttr(found):.1f} minutes, {trend}: "
                + ", ".join(f"{t:.0f} min" for t in times), ""]
    else:
        out += ["No incidents in the history given.", ""]

    if unaccounted:
        out += ["## Unaccounted", "",
                "The forge has these and the register does not. Each is an incident nobody "
                "wrote down, which is the only kind a register cannot be trusted to contain.", ""]
        out += [f"- {line}" for line in unaccounted]
        out += [""]

    out += ["| | opened | restored | what would have caught it |", "|---|---|---|---|"]
    for incident in register.incidents:
        first = " ".join(incident.what_would_have_caught_it.split())
        out += [f"| `{incident.id}` | {incident.opened[:16].replace('T', ' ')} | "
                f"`{incident.restored_by}` | {first.split('.')[0]}. |"]
    out += [""]

    for incident in register.incidents:
        out += [f"## {incident.id}", "",
                f"**Opened** {incident.opened}, restored by `{incident.restored_by}`.", "",
                f"**What happened.** {incident.what_happened}", "",
                f"**Why it was possible.** {incident.why}", "",
                f"**What would have caught it.** {incident.what_would_have_caught_it}", ""]
        out += [f"**Fixed by** `{incident.fixed_by}`. {incident.fix}" if incident.fixed
                else f"**Not fixed.** {incident.no_fix_because}", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reconcile the incident register against what the forge saw.")
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--register", type=Path, default=DEFAULT_REGISTER)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--json", dest="as_json", type=Path, default=None)
    args = parser.parse_args(argv)

    register = load(args.register)
    runs = json.loads(args.runs.read_text(encoding="utf-8"))
    found = windows(runs)
    unaccounted = reconcile(register, runs)
    document = render(register, found, unaccounted)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(document, encoding="utf-8")
    if args.as_json:
        args.as_json.parent.mkdir(parents=True, exist_ok=True)
        args.as_json.write_text(json.dumps({
            "incidents": len(found),
            "mttr_minutes": mttr(found),
            "each_minutes": [w.minutes for w in found],
            "unaccounted": unaccounted,
            "filed": [i.id for i in register.incidents],
        }, indent=2, sort_keys=True), encoding="utf-8")
    if not args.out and not args.as_json:
        print(document)
        return 0

    average = mttr(found)
    print(f"{len(found)} incidents, MTTR "
          + (f"{average:.1f} min" if average is not None else "none yet")
          + f", {len(unaccounted)} unaccounted")
    for line in unaccounted:
        print(f"  UNACCOUNTED {line}")
    return 1 if unaccounted else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
