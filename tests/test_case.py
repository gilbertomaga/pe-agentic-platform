"""
The assurance case.

The document is generated, so the tests here are not about its wording. They are about the three
ways a generated assurance case goes back to being a lie: a control in the catalog that no claim
carries, a citation that points at nothing, and a committed document that no longer matches what
the sources render.

The last of those is the only reason the document in `docs/` can be read as current, so it is
tested twice: once against the shipped sources, and once with a change made to the argument to
prove the check actually fails rather than passing on a comparison that never runs.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from assurance import case as case_module
from assurance import catalog as catalog_module

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def catalog():
    return catalog_module.load()


@pytest.fixture
def case(catalog):
    return case_module.load(catalog=catalog)


@pytest.fixture
def run_bundle(catalog):
    """One run's bundle, built here rather than read off disk.

    The first version of these tests read whichever bundle happened to be sitting in the ignored
    output directory, which is local debris: the suite passed on my machine and the first push
    failed in CI on four tests at once. A test that reads the output of some previous run is a
    test about that run, and it is only ever as good as what somebody last left there.
    """
    assessed = [{"control": c.id, "statement": c.statement, "satisfied_by": c.kind,
                 "evidence": c.fact or c.attestation, "maps_to": list(c.maps_to),
                 "unmapped_because": c.unmapped_because, "blocking": c.blocking,
                 "state": {"fact": "held", "attestation": "attested",
                           "gap": "declared_gap"}[c.kind],
                 "detail": f"evidence for {c.id}"}
                for c in catalog.controls]
    by_state: dict[str, int] = {}
    for entry in assessed:
        by_state[entry["state"]] = by_state.get(entry["state"], 0) + 1

    return {
        "bundle_version": 1,
        "subject": {"run_id": "provision-test-probe", "commit": "abc1234", "build": "99",
                    "repository": "pe-agentic-platform"},
        "controls": {
            "catalog": {"version": catalog.version, "framework": catalog.framework,
                        "source": catalog.source},
            "assessed_on": "2026-12-03",
            "exceptions": [],
            "assessed": assessed,
            "summary": {"total": len(assessed), "by_state": dict(sorted(by_state.items())),
                        "blocking_failures": 0},
        },
    }


# ------------------------------------------------- the document says what the sources say

def test_the_committed_document_is_what_the_sources_render():
    """The whole value of a generated case. If this fails, re-render it in the same change."""
    assert case_module.main(["--check"]) == 0


def test_the_check_fails_when_the_argument_moves_and_the_document_does_not(tmp_path, capsys):
    """Mutation. A drift check that cannot fail is a step that prints a tick."""
    moved = tmp_path / "case.toml"
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    moved.write_text(text.replace('title = "Containment is demonstrated, not configured"',
                                  'title = "Containment is fine, probably"'), encoding="utf-8")

    assert case_module.main(["--check", "--case", str(moved)]) == 1
    assert "did not follow" in capsys.readouterr().out


def test_the_check_fails_when_the_document_is_missing(tmp_path):
    assert case_module.main(["--check", "--out", str(tmp_path / "nothing.md")]) == 1


# ----------------------------------------------------- every control is inside the argument

def test_every_control_in_the_catalog_is_carried_by_exactly_one_claim(case, catalog):
    carried = [control for claim in case.claims for control in claim.controls]
    assert sorted(carried) == sorted(c.id for c in catalog.controls)
    assert len(carried) == len(set(carried))


def test_a_control_nobody_claims_is_a_load_failure(tmp_path, catalog):
    """The specific way this document would go back to reading complete while being partial."""
    thinner = tmp_path / "case.toml"
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    thinner.write_text(text.replace('controls = ["DEMO-GV-01"]', 'controls = ["DEMO-TR-01"]'),
                       encoding="utf-8")

    with pytest.raises(case_module.CaseError) as raised:
        case_module.load(thinner, catalog)
    assert "DEMO-GV-01" in str(raised.value)
    assert "no claim carries it" in str(raised.value)


def test_a_control_claimed_twice_is_a_load_failure(tmp_path, catalog):
    doubled = tmp_path / "case.toml"
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    doubled.write_text(text.replace('controls = ["DEMO-GV-01"]',
                                    'controls = ["DEMO-GV-01", "DEMO-TR-01"]'), encoding="utf-8")

    with pytest.raises(case_module.CaseError, match="more than one claim"):
        case_module.load(doubled, catalog)


def test_a_claim_naming_a_control_the_catalog_does_not_define_is_a_load_failure(
        tmp_path, catalog):
    invented = tmp_path / "case.toml"
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    invented.write_text(text.replace('controls = ["DEMO-GV-01"]',
                                     'controls = ["DEMO-GV-01", "DEMO-WISHFUL-01"]'),
                        encoding="utf-8")

    with pytest.raises(case_module.CaseError, match="DEMO-WISHFUL-01"):
        case_module.load(invented, catalog)


def test_a_claim_with_no_controls_is_a_load_failure(tmp_path, catalog):
    empty = tmp_path / "case.toml"
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    empty.write_text(text.replace('controls = ["DEMO-GV-01"]', "controls = []"), encoding="utf-8")

    with pytest.raises(case_module.CaseError, match="names no controls"):
        case_module.load(empty, catalog)


# ------------------------------------------------------------------ the argument is honest

def test_every_claim_states_what_would_defeat_it(case):
    """The field that makes this an assurance case rather than a summary."""
    for claim in case.claims:
        assert len(claim.defeater) > 80, f"{claim.id} has no real defeater"


def test_a_claim_with_no_defeater_is_a_load_failure(tmp_path, catalog):
    silent = tmp_path / "case.toml"
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    start = text.index('defeater = """')
    end = text.index('"""', start + 14) + 3
    silent.write_text(text[:start] + 'defeater = ""' + text[end:], encoding="utf-8")

    with pytest.raises(case_module.CaseError, match="defeater"):
        case_module.load(silent, catalog)


def test_every_decision_a_claim_cites_exists(case):
    known = case_module.decision_ids()
    for claim in case.claims:
        assert set(claim.decisions) <= known, f"{claim.id} cites something that is not there"


def test_a_citation_that_points_at_nothing_is_a_load_failure(tmp_path, catalog):
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    bad = tmp_path / "case.toml"
    bad.write_text(text.replace('decisions = ["D12"]', 'decisions = ["D99"]'), encoding="utf-8")

    with pytest.raises(case_module.CaseError, match="D99"):
        case_module.load(bad, catalog)


def test_citations_cannot_be_checked_without_the_decision_log(tmp_path, catalog):
    with pytest.raises(case_module.CaseError, match="no decision log"):
        case_module.load(case_module.DEFAULT_CASE, catalog, tmp_path / "gone.md")


def test_the_case_says_it_is_not_a_compliance_statement(case):
    """The catalog is a demonstration one. A document that lets a reader forget that is worse
    than no document, because it reads as an assurance of something nobody is held to."""
    assert "not a compliance statement" in case.not_claimed


# ------------------------------------------------------------------------- what it renders

def test_the_standing_document_carries_no_run_and_no_state(case, catalog):
    """The argument is standing. The state of one change is not, and mixing them is how a
    document that was true of one build gets read as true of the platform."""
    rendered = case_module.render(case, catalog)
    assert "The state of this change" not in rendered
    for claim in case.claims:
        assert claim.title in rendered
    for control in catalog.controls:
        assert control.id in rendered


def test_the_same_argument_rendered_against_a_run_carries_its_state(case, catalog, run_bundle):
    bundle = run_bundle
    rendered = case_module.render(case, catalog, bundle)

    assert "The state of this change" in rendered
    assert bundle["subject"]["run_id"] in rendered
    assert bundle["controls"]["assessed_on"] in rendered


def test_the_run_view_does_not_soften_a_failing_control(case, catalog, run_bundle):
    """A control that did not hold reads as not held, in the document a risk function is given.
    A summary that rounds a failure into prose is the reason summaries are not evidence."""
    bundle = run_bundle
    for entry in bundle["controls"]["assessed"]:
        entry["state"] = "not_held"
        entry["detail"] = "it did not hold"

    rendered = case_module.render(case, catalog, bundle)
    assert "NOT HELD" in rendered
    assert rendered.count("NOT HELD") == len(bundle["controls"]["assessed"])


def test_a_multi_line_reason_does_not_break_a_table(case, catalog, run_bundle):
    bundle = run_bundle
    bundle["controls"]["assessed"][0]["detail"] = "first line\nsecond line\n\nthird"

    rendered = case_module.render(case, catalog, bundle)
    assert "first line second line third" in rendered


def test_a_carried_finding_reads_as_carried_and_names_its_expiry(case, catalog, run_bundle):
    """The register's whole point is that it is visible in what a risk function receives."""
    run_bundle["controls"]["exceptions"] = [{
        "control": "DEMO-SE-02", "findings": ["CVE-2026-00001"], "live": True,
        "reason": "a reason\nwritten over\ntwo paragraphs",
        "raised_by": "somebody",
        "raised_on": "2026-12-01", "expires": "2026-12-31"}]

    rendered = case_module.render(case, catalog, run_bundle)
    assert "2026-12-31" in rendered
    assert "a reason written over two paragraphs" in rendered


def test_the_document_names_the_gap_and_the_expiring_attestation(case, catalog):
    rendered = case_module.render(case, catalog)
    for control in catalog.controls:
        if control.kind == "gap":
            assert control.gap.split(".")[0] in rendered
        if control.kind == "attestation":
            assert f"expires {control.valid_days} days" in rendered


def test_unmapped_controls_each_say_why(case, catalog):
    """An auditor reads the mapping. Silence about it reads as mapped."""
    rendered = case_module.render(case, catalog)
    for control in catalog.controls:
        if not control.maps_to:
            assert control.unmapped_because in rendered


def test_rendering_is_deterministic(case, catalog):
    assert case_module.render(case, catalog) == case_module.render(case, catalog)


def test_writing_the_document_then_checking_it_passes(tmp_path):
    out = tmp_path / "assurance-case.md"
    assert case_module.main(["--out", str(out)]) == 0
    assert case_module.main(["--check", "--out", str(out)]) == 0


def test_the_build_checks_the_document_against_the_sources():
    """Structural. A drift check that exists and is never run is a file nobody reads.

    This is the whole mechanism: without a step in CI, the generated document is exactly as
    stale as a hand written one, and worse, because it reads as if it could not be.
    """
    workflows = [w.read_text(encoding="utf-8")
                 for w in (REPO / ".github" / "workflows").glob("*.yml")]
    assert any("assurance.case --check" in text for text in workflows)


# ----------------------------------------------------------- the sources have to be there

def test_a_missing_case_is_a_failure_rather_than_an_empty_document(tmp_path, catalog):
    with pytest.raises(case_module.CaseError, match="no assurance case"):
        case_module.load(tmp_path / "gone.toml", catalog)


def test_a_case_that_does_not_parse_is_a_failure(tmp_path, catalog):
    broken = tmp_path / "case.toml"
    broken.write_text('version = "1"\nthis is not toml\n', encoding="utf-8")
    with pytest.raises(case_module.CaseError, match="does not parse"):
        case_module.load(broken, catalog)


def test_a_case_that_does_not_say_what_it_claims_is_a_failure(tmp_path, catalog):
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    start = text.index('\nclaim = """')
    end = text.index('"""', start + 12) + 3
    silent = tmp_path / "case.toml"
    silent.write_text(text[:start] + '\nclaim = ""' + text[end:], encoding="utf-8")

    with pytest.raises(case_module.CaseError, match="does not say its claim"):
        case_module.load(silent, catalog)


def test_a_case_with_no_claims_is_a_failure(tmp_path, catalog):
    text = case_module.DEFAULT_CASE.read_text(encoding="utf-8")
    empty = tmp_path / "case.toml"
    empty.write_text(text[:text.index("[[claims]]")], encoding="utf-8")

    with pytest.raises(case_module.CaseError, match="makes no claims"):
        case_module.load(empty, catalog)


def test_the_run_view_can_be_rendered_from_the_command_line(tmp_path, run_bundle):
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps(run_bundle), encoding="utf-8")

    out = tmp_path / "run.md"
    assert case_module.main(["--bundle", str(bundle), "--out", str(out)]) == 0
    assert "The state of this change" in out.read_text(encoding="utf-8")
