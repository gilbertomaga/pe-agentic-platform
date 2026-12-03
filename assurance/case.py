"""
The assurance case: the standing argument, rendered rather than written.

A risk function does not open with "what do you check". It opens with "what are you claiming",
and then "how would you know if that stopped being true". The decision log answers neither. It is
chronological, it is addressed to an engineer, and reading it as an assurance case means holding
eighteen entries in your head and assembling the argument yourself.

So the argument lives in `case.toml`, the controls live in `controls.toml`, and the document is
generated from both. That is the only part of this module that matters, for one reason: a
hand written assurance case is accurate on the day it is written and silently wrong afterwards,
and silently wrong is worse than absent because somebody relied on it. `--check` fails the build
if the committed document and the sources disagree, so the document in this repository is either
current or the build is red.

Two things are enforced when the case loads, and both are failures.

Every control in the catalog is claimed by exactly one claim. A control added later with no claim
would otherwise sit outside the argument while the document still read as complete, which is the
specific way a generated document goes back to lying. Claiming one twice is also a failure,
because then the argument has two places that both think they carry it and neither owns it.

Every decision a claim cites exists. A citation that points at nothing is worse than no citation:
it survives review because nobody follows it.

Two documents come out of the same argument, which is the distinction the word "standing" is
doing in `docs/assurance-case.md`:

  the standing case   the argument and the controls that carry it. No dates, no run, no state.
                      It changes when the platform changes, and the diff is the review.
  the case for a run  the same argument with the state of one change filled in from its bundle.
                      Written beside the bundle, never committed, because it is about one change.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from assurance import catalog as catalog_module

DEFAULT_CASE = Path(__file__).with_name("case.toml")
DEFAULT_DECISIONS = Path(__file__).resolve().parent.parent / "docs" / "decisions.md"
DEFAULT_DOCUMENT = Path(__file__).resolve().parent.parent / "docs" / "assurance-case.md"

#: How a state reads to somebody who does not work here. The bundle's vocabulary is precise and
#: unfamiliar, and an assurance case that makes a reader learn it has failed at its one job.
PLAIN = {
    "held": "held",
    "attested": "accepted by a named person",
    "excepted": "carried, with an expiry",
    "declared_gap": "declared gap",
    "not_held": "NOT HELD",
    "not_evidenced": "NOT EVIDENCED",
}


class CaseError(Exception):
    """The argument and the catalog disagree about what is being claimed."""


@dataclass(frozen=True)
class Claim:
    id: str
    title: str
    claim: str
    because: str
    defeater: str
    controls: tuple[str, ...]
    decisions: tuple[str, ...]


@dataclass(frozen=True)
class Case:
    version: str
    system: str
    about: str
    for_whom: str
    not_claimed: str
    claim: str
    verify: str
    claims: tuple[Claim, ...]


def decision_ids(path: Path = DEFAULT_DECISIONS) -> frozenset[str]:
    """The entries the decision log actually has, so a citation cannot point at nothing."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as missing:
        raise CaseError(
            f"no decision log at {path}, so the citations in the case cannot be checked. "
            "An unchecked citation is the one that points at nothing.") from missing
    return frozenset(re.findall(r"^## (D\d+)\b", text, flags=re.MULTILINE))


def load(path: Path = DEFAULT_CASE,
         catalog: catalog_module.Catalog | None = None,
         decisions: Path = DEFAULT_DECISIONS) -> Case:
    catalog = catalog or catalog_module.load()
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError as missing:
        raise CaseError(f"no assurance case at {path}") from missing
    except tomllib.TOMLDecodeError as broken:
        raise CaseError(f"{path} does not parse: {broken}") from broken

    for field in ("version", "system", "about", "for_whom", "not_claimed", "claim"):
        if not str(raw.get(field, "")).strip():
            raise CaseError(f"{path} does not say its {field}")

    known = decision_ids(decisions)
    claims = []
    for entry in raw.get("claims", []):
        for field in ("id", "title", "claim", "because", "defeater"):
            if not str(entry.get(field, "")).strip():
                raise CaseError(
                    f"a claim in {path} has no {field}. `defeater` is the one that makes this an "
                    "assurance case: a claim with no stated way of being wrong cannot be checked.")

        claim = Claim(
            id=entry["id"], title=entry["title"],
            claim=entry["claim"].strip(),
            because=entry["because"].strip(),
            defeater=entry["defeater"].strip(),
            controls=tuple(entry.get("controls", ())),
            decisions=tuple(entry.get("decisions", ())),
        )
        if not claim.controls:
            raise CaseError(
                f"{claim.id} names no controls. A claim with nothing carrying it is an assertion, "
                "and this document exists to not be one.")
        missing_decisions = [d for d in claim.decisions if d not in known]
        if missing_decisions:
            raise CaseError(
                f"{claim.id} cites {', '.join(missing_decisions)}, which {decisions} does not "
                "have. A citation nobody can follow survives review precisely because nobody "
                "follows it.")
        claims.append(claim)

    if not claims:
        raise CaseError(f"{path} makes no claims")

    _check_coverage(claims, catalog, path)
    return Case(str(raw["version"]), str(raw["system"]),
                raw["about"].strip(), raw["for_whom"].strip(),
                raw["not_claimed"].strip(), raw["claim"].strip(),
                str(raw.get("verify", {}).get("without_trusting_us", "")).strip(),
                tuple(claims))


def _check_coverage(claims: list[Claim], catalog: catalog_module.Catalog, path: Path) -> None:
    """Every control carried by exactly one claim. Both directions are failures."""
    claimed: dict[str, list[str]] = {}
    for claim in claims:
        for control in claim.controls:
            claimed.setdefault(control, []).append(claim.id)

    in_catalog = {c.id for c in catalog.controls}

    unknown = sorted(set(claimed) - in_catalog)
    if unknown:
        raise CaseError(
            f"{path} claims {', '.join(unknown)}, which the catalog does not define. The argument "
            "is carried by the controls, so it cannot name one that is not there.")

    unclaimed = sorted(in_catalog - set(claimed))
    if unclaimed:
        raise CaseError(
            f"{', '.join(unclaimed)} is in the catalog and no claim carries it. A control outside "
            "the argument is the way a generated document goes back to being inaccurate: it still "
            "reads as complete.")

    twice = sorted(c for c, owners in claimed.items() if len(owners) > 1)
    if twice:
        raise CaseError(
            f"{', '.join(twice)} is claimed by more than one claim. Two owners is no owner: pick "
            "the claim the control actually carries.")


# ------------------------------------------------------------------------------ rendering

def _oneline(text: str) -> str:
    """Collapse to one line. A reason written as a paragraph breaks a table cell in half."""
    return " ".join(str(text).split())


def _state_of(bundle: dict | None) -> dict[str, dict]:
    if not bundle:
        return {}
    return {entry["control"]: entry for entry in bundle["controls"]["assessed"]}


def _satisfied_by(control: catalog_module.Control) -> str:
    return {"fact": "machine evidence, every change",
            "attestation": f"a person, expiring after {control.valid_days} days",
            "gap": "nothing yet, declared"}[control.kind]


def _table(claim: Claim, by_id: dict[str, catalog_module.Control],
           states: dict[str, dict]) -> list[str]:
    head = ["| control | what it requires | how it is satisfied | stops a change |"]
    rule = ["|---|---|---|---|"]
    if states:
        head = ["| control | what it requires | how it is satisfied | stops a change | state |"]
        rule = ["|---|---|---|---|---|"]

    rows = []
    for control_id in claim.controls:
        control = by_id[control_id]
        row = (f"| `{control_id}` | {control.statement} | {_satisfied_by(control)} "
               f"| {'yes' if control.blocking else 'no'} |")
        if states:
            state = states.get(control_id, {}).get("state", "not reported")
            row += f" {PLAIN.get(state, state)} |"
        rows.append(row)
    return head + rule + rows


def render(case: Case, catalog: catalog_module.Catalog, bundle: dict | None = None) -> str:
    by_id = {c.id: c for c in catalog.controls}
    states = _state_of(bundle)
    out: list[str] = ["# Assurance case", "", f"*{case.system}*", ""]

    out += ["> Generated from `assurance/case.toml` and `assurance/controls.toml`. Editing this "
            "file by hand does nothing: `python -m assurance.case --check` runs on every change "
            "and fails the build if this document and those two disagree.", ""]
    out += [case.about, "", "**Who this is for.** " + case.for_whom, ""]
    out += ["## What is claimed", "", case.claim, ""]
    out += ["## What is not claimed", "", case.not_claimed, ""]

    if bundle:
        out += _run_section(bundle)

    out += ["## The argument", "",
            f"{len(case.claims)} claims carry the one above, and between them they carry every "
            f"control in the catalog. Each states what would make it false, which is the question "
            "to put to any of them.", ""]
    out += ["| | claim | carried by |", "|---|---|---|"]
    out += [f"| **{c.id}** | {c.title} | {', '.join(f'`{x}`' for x in c.controls)} |"
            for c in case.claims]
    out += [""]

    for claim in case.claims:
        out += [f"### {claim.id} · {claim.title}", "",
                f"**The claim.** {claim.claim}", "",
                f"**Why it is argued this way.** {claim.because}", "",
                f"**What would defeat it.** {claim.defeater}", ""]
        out += _table(claim, by_id, states)
        out += [""]
        if states:
            out += [f"- `{cid}`: {_oneline(states[cid]['detail'])}" for cid in claim.controls
                    if cid in states]
            out += [""]
        if claim.decisions:
            out += ["The reasoning is in "
                    + ", ".join(f"[{d}](decisions.md)" for d in claim.decisions)
                    + ".", ""]

    out += _residual(catalog, states)
    out += _mapping(catalog)
    out += ["## Checking this without trusting it", "", case.verify, ""]
    out += ["---", "",
            f"Case version {case.version}, against control catalog `{catalog.version}` "
            f"({catalog.source}).", ""]
    return "\n".join(out)


def _run_section(bundle: dict) -> list[str]:
    """The state of one change, against the standing argument above."""
    controls = bundle["controls"]
    subject = bundle["subject"]
    summary = controls["summary"]
    counts = ", ".join(f"{n} {PLAIN.get(state, state)}"
                       for state, n in summary["by_state"].items())
    out = ["## The state of this change", "",
           f"Run `{subject.get('run_id', '?')}`, commit `{subject.get('commit', '?')}`, "
           f"build `{subject.get('build', '?')}`, assessed on {controls['assessed_on']}.", "",
           f"{summary['total']} controls: {counts}. "
           f"{summary['blocking_failures']} blocking failures.", ""]
    live = [e for e in controls.get("exceptions", []) if e.get("live")]
    if live:
        out += [f"Findings being carried under the exception register: {len(live)}. Each is "
                "named, each expires, and each reads `carried` rather than `held` for as long "
                "as it is carried:", ""]
        out += [f"- `{e['control']}` to {e['expires']}, raised by {e['raised_by']}: "
                f"{_oneline(e['reason'])}" for e in live]
        out += [""]
    return out


def _residual(catalog: catalog_module.Catalog, states: dict[str, dict]) -> list[str]:
    """The gaps and the acceptances, pulled out of the catalog so they cannot be forgotten."""
    gaps = [c for c in catalog.controls if c.kind == "gap"]
    attested = [c for c in catalog.controls if c.kind == "attestation"]
    out = ["## What is left over", ""]

    if gaps:
        out += [f"Declared as not met: {len(gaps)} of {len(catalog.controls)} controls. A "
                "declared gap is tracked. A control quietly green because nothing evaluates it "
                "is the one that waits for the audit.", ""]
        for control in gaps:
            out += [f"**`{control.id}`** {control.statement}", "",
                    _oneline(control.gap), ""]
    else:
        out += ["No control is declared as a gap.", ""]

    for control in attested:
        state = states.get(control.id, {})
        out += [f"**`{control.id}`** is carried by a person rather than a machine, and expires "
                f"{control.valid_days} days after it is given. When it expires it is read as not "
                "held, which turns a blocking control red and stops the build. That is the "
                "control working, not a fault.", ""]
        if state.get("detail"):
            out += [f"As at this change: {_oneline(state['detail'])}.", ""]
    return out


def _mapping(catalog: catalog_module.Catalog) -> list[str]:
    """What maps into the client's framework and what honestly does not."""
    by_id = sorted(catalog.controls, key=lambda c: c.id)
    mapped = [c for c in by_id if c.maps_to]
    unmapped = [c for c in by_id if not c.maps_to]
    out = ["## Mapping to the client's framework", "",
           f"{len(mapped)} of {len(catalog.controls)} controls carry a reference into a numbered "
           "requirement set. The rest say why they carry none, because a control that says "
           "nothing about its mapping reads as mapped to whatever the reader assumes.", ""]
    out += ["| control | reference |", "|---|---|"]
    out += [f"| `{c.id}` | {'; '.join(c.maps_to)} |" for c in mapped]
    out += ["", f"The remaining {len(unmapped)}, and the reason each has no reference:", ""]
    out += [f"- **`{c.id}`** {c.unmapped_because}" for c in unmapped]
    out += [""]
    return out


# ----------------------------------------------------------------------------------- cli

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render the standing assurance case from the argument and the catalog.")
    parser.add_argument("--case", type=Path, default=DEFAULT_CASE)
    parser.add_argument("--catalog", type=Path, default=catalog_module.DEFAULT_CATALOG)
    parser.add_argument("--out", type=Path, default=DEFAULT_DOCUMENT)
    parser.add_argument("--bundle", type=Path, default=None,
                        help="fill the standing argument in with the state of one run")
    parser.add_argument("--check", action="store_true",
                        help="fail if the document on disk is not what these sources render")
    args = parser.parse_args(argv)

    catalog = catalog_module.load(args.catalog)
    case = load(args.case, catalog)

    bundle = (json.loads(args.bundle.read_text(encoding="utf-8"))
              if args.bundle else None)

    document = render(case, catalog, bundle)

    if args.check:
        if not args.out.exists():
            print(f"{args.out} does not exist. Render it with --out and commit it.")
            return 1
        if args.out.read_text(encoding="utf-8") != document:
            print(f"{args.out} is not what the argument and the catalog render.\n\n"
                  "Something changed in assurance/case.toml or assurance/controls.toml and the "
                  "document did not follow. Re-render it and commit it in this change:\n\n"
                  "    python -m assurance.case\n\n"
                  "A standing assurance case that lags the platform is worse than none, because "
                  "somebody relied on it.")
            return 1
        print(f"{args.out} is current against the argument and the catalog")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(document, encoding="utf-8")
    print(f"{len(case.claims)} claims over {len(catalog.controls)} controls -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
