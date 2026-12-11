"""
The platform as a product.

What is tested here is not whether the numbers are right, which is arithmetic. It is the three
ways a product scorecard stops being honest: a measure that cannot be computed quietly dropped so
the remaining five look complete, a number reported without the thing it is a share of, and two
measures that are each fine while the pair of them is not.

The one that matters most is the first. A gap at the end of a list of five is invisible, and a
scorecard is read by somebody who will not go and check which six were meant.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scorecard import collect, measures as measures_module, report

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def the_map():
    return measures_module.load()


def _run(minutes: int, conclusion: str, sha: str = "abc1234", authored: int | None = None):
    base = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    started = base + timedelta(minutes=minutes)
    return {"sha": sha, "conclusion": conclusion,
            "started": started.isoformat().replace("+00:00", "Z"),
            "finished": (started + timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
            "authored": (started - timedelta(minutes=authored if authored is not None else 1)
                         ).isoformat().replace("+00:00", "Z")}


@pytest.fixture
def runs():
    """Two incidents: one fixed on the second attempt, one on the first."""
    return [_run(0, "success"), _run(10, "failure"), _run(20, "failure"), _run(30, "success"),
            _run(60, "failure"), _run(70, "success"), _run(80, "success")]


@pytest.fixture
def bundle():
    return {"controls": {"summary": {"total": 17, "blocking_failures": 0,
                                     "by_state": {"held": 15, "attested": 1,
                                                  "declared_gap": 1}}}}


#: Any path at all. The readers only ask whether somebody handed over a population, not what is
#: in it, because the census itself has already read it.
AN_INVENTORY = Path("inventory.txt")


class _Census:
    def __init__(self, through=("a",), outside=("b", "c"), stopped=0):
        self.through, self.outside, self.stopped_at_a_gate = through, outside, stopped

    @property
    def total(self):
        return len(self.through) + len(self.outside)


# ------------------------------------------------- a measure with no source stays on the card

def test_a_measure_that_cannot_be_computed_still_appears_among_the_six(the_map, runs, bundle,
                                                                      tmp_path):
    """The failure this module is written against. Five green numbers and a sixth nobody sees."""
    readings = report.assemble(the_map, _Census(), runs, bundle, tmp_path / "none.jsonl")
    rendered = report.render(the_map, readings, "2026-12-03")

    assert "Leverage" in rendered
    assert "not available" in rendered
    assert rendered.count("| **") >= len(the_map.six)


def test_a_measure_with_no_source_cannot_be_given_a_number(the_map):
    """Not a zero, not a dash, not a hopeful 1:1."""
    with pytest.raises(ValueError, match="cannot carry a value"):
        report.Reading(the_map["leverage"], value="1:1")


def test_a_measure_that_could_be_read_and_was_not_is_a_different_failure(the_map):
    with pytest.raises(ValueError, match="has no value"):
        report.Reading(the_map["adoption"])


def test_every_measure_on_the_map_has_something_that_reads_it(the_map, runs, bundle, tmp_path):
    readings = report.assemble(the_map, _Census(), runs, bundle, tmp_path / "none.jsonl")
    assert set(readings) == {m.id for m in the_map.measures}


def test_a_measure_on_the_map_with_no_reader_is_a_failure(the_map, runs, bundle, tmp_path):
    """The gap arriving by the back door: on the map, never computed, silently absent."""
    extra = measures_module.Map(the_map.version, the_map.system,
                                the_map.measures + (measures_module.Measure(
                                    id="invented", name="Invented", asks="?", state="live",
                                    source="nowhere", denominator="nothing",
                                    denominator_absent="", baseline="none", baseline_absent="",
                                    client_baseline="none", client_baseline_absent="",
                                    note="", of_the_six=False, north_star=False),))
    with pytest.raises(RuntimeError, match="invented"):
        report.assemble(extra, _Census(), runs, bundle, tmp_path / "none.jsonl")


# ------------------------------------------------------------- every number says what it is of

def test_every_reading_carries_its_denominator(the_map, runs, bundle, tmp_path):
    readings = report.assemble(the_map, _Census(), runs, bundle, tmp_path / "none.jsonl")
    for reading in readings.values():
        assert reading.denominator, f"{reading.measure.id} reports with no denominator"


def test_the_rendered_card_states_the_denominator_of_each_measure(the_map, runs, bundle,
                                                                  tmp_path):
    readings = report.assemble(the_map, _Census(), runs, bundle, tmp_path / "none.jsonl")
    rendered = report.render(the_map, readings, "2026-12-03")
    for reading in readings.values():
        assert reading.denominator in rendered


# ----------------------------------------------------------------------- the conflicts

def test_containment_at_full_beside_a_shadow_platform_is_surfaced(the_map, runs, bundle,
                                                                  tmp_path):
    """Two measures each reading fine while the pair says the platform is containing less."""
    readings = report.assemble(the_map, _Census(outside=("b", "c")), runs, bundle,
                               tmp_path / "none.jsonl", AN_INVENTORY)
    found = report.conflicts(readings)
    assert any("outside the platform entirely" in c for c in found)


def test_no_shadow_platform_means_no_conflict(the_map, runs, bundle, tmp_path):
    """Mutation. A conflict rule that always fires is a sentence, not a rule."""
    readings = report.assemble(the_map, _Census(outside=()), runs, bundle,
                               tmp_path / "none.jsonl", AN_INVENTORY)
    assert not any("outside the platform entirely" in c for c in report.conflicts(readings))


def test_a_blocking_failure_beside_changes_clearing_is_surfaced(the_map, runs, bundle, tmp_path):
    bundle["controls"]["summary"]["blocking_failures"] = 1
    readings = report.assemble(the_map, _Census(), runs, bundle, tmp_path / "none.jsonl")
    assert any("loosening something" in c for c in report.conflicts(readings))


def test_friction_at_the_gate_is_surfaced_as_a_leading_indicator(the_map, runs, bundle,
                                                                 tmp_path):
    readings = report.assemble(the_map, _Census(stopped=3), runs, bundle,
                               tmp_path / "none.jsonl", AN_INVENTORY)
    assert any("stopped at a gate" in c for c in report.conflicts(readings))


# ------------------------------------------------------------------------ the arithmetic

def test_consecutive_red_runs_are_one_incident(runs):
    """Counting each red run separately turns one problem fixed on the third attempt into three
    incidents with a flattering mean. That is how this measure gets gamed by accident."""
    found = report.incidents(runs)
    assert len(found) == 2
    assert found[0]["minutes"] == 22.0  # first red at +10, green finished at +32
    assert found[1]["minutes"] == 12.0


def test_a_run_history_that_never_went_red_has_no_incidents():
    assert report.incidents([_run(0, "success"), _run(10, "success")]) == []


def test_reliability_says_so_rather_than_claiming_perfection(the_map):
    reading = report.read_reliability(the_map["reliability"],
                                      [_run(0, "success"), _run(10, "success")])
    assert "no incidents yet" in reading.value
    assert "how much has been shipped" in reading.detail


def test_reliability_reports_the_trend_not_only_the_mean(the_map, runs):
    reading = report.read_reliability(the_map["reliability"], runs)
    assert reading.numbers["trend"] == "falling"
    assert reading.numbers["incidents"] == 2


def test_velocity_states_that_lead_time_here_measures_the_pipeline(the_map, runs):
    """The vanity metric this module is supposed to refuse. It is reported with its limit."""
    reading = report.read_velocity(the_map["velocity"], runs)
    assert "not a delivery measure" in reading.detail


def test_containment_names_what_its_denominator_excludes(the_map, tmp_path):
    reading = report.read_containment(the_map["containment"], tmp_path / "none.jsonl",
                                      _Census(outside=("b", "c")))
    assert "2 agents that never came to the platform" in reading.detail


# ------------------------------------------------------------------------- the map itself

def test_the_shipped_map_loads(the_map):
    assert len(the_map.six) == measures_module.THE_SIX
    assert the_map.north_star.id == "adoption"


def test_a_measure_with_no_denominator_and_no_reason_is_a_load_failure(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    start = text.index('denominator = "agents this host can see')
    end = text.index("\n", start) + 1
    broken = tmp_path / "measures.toml"
    broken.write_text(text[:start] + text[end:], encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="denominator"):
        measures_module.load(broken)


def test_a_measure_with_no_baseline_and_no_reason_is_a_load_failure(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    start = text.index('baseline = "zero, on 2026-11-06')
    end = text.index("\n", start) + 1
    broken = tmp_path / "measures.toml"
    broken.write_text(text[:start] + text[end:], encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="baseline"):
        measures_module.load(broken)


def test_a_measure_with_no_client_baseline_and_no_reason_is_a_load_failure(tmp_path):
    """The module's own test is benchmarked to the client's baseline, not to the platform's.

    A measure carrying only its own history reads as though it had been benchmarked, and the
    reader supplies the comparison. Where there is nothing to compare against, the reason is
    the evidence, so it is a required field rather than a blank one.
    """
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    start = text.index("client_baseline_absent = \"\"\"\nThe same gap one layer out")
    end = text.index('"""', text.index("\n", start)) + 4
    broken = tmp_path / "measures.toml"
    broken.write_text(text[:start] + text[end:], encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="client_baseline"):
        measures_module.load(broken)


def test_a_measure_claiming_both_a_client_baseline_and_a_reason_for_none_is_refused(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    broken = tmp_path / "measures.toml"
    broken.write_text(
        text.replace('client_baseline_absent = """\nThe same gap one layer out',
                     'client_baseline = "somewhere"\nclient_baseline_absent = """\n'
                     'The same gap one layer out', 1),
        encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="client_baseline"):
        measures_module.load(broken)


def test_two_of_the_six_are_benchmarked_to_the_client_and_the_rest_say_why_not(the_map):
    """Reported rather than required. The count is the finding, whichever way it goes."""
    benchmarked = [m for m in the_map.six if m.benchmarked_to_the_client]
    assert len(benchmarked) == 2
    assert {m.id for m in benchmarked} == {"adoption", "velocity"}
    for measure in the_map.six:
        assert measure.client_baseline or measure.client_baseline_absent


def test_the_card_says_how_many_are_benchmarked_to_the_client(the_map, runs, bundle, tmp_path):
    readings = report.assemble(the_map, _Census(), runs, bundle, tmp_path / "none.jsonl")
    card = report.render(the_map, readings, "2026-12-04")
    assert "2 of the 6 are benchmarked against something counted in the client's estate" in card
    assert "Nothing in the client's estate to benchmark against" in card


def test_a_not_available_measure_that_names_a_source_is_a_load_failure(tmp_path):
    """If there is a source then it is derivable, and saying otherwise hides work as a gap."""
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    broken = tmp_path / "measures.toml"
    broken.write_text(text.replace('source = ""', 'source = "somewhere"'),
                      encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="names a source anyway"):
        measures_module.load(broken)


def test_a_live_measure_with_no_source_is_a_load_failure(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    start = text.index('source = "golden_path.adoption')
    end = text.index("\n", start) + 1
    broken = tmp_path / "measures.toml"
    broken.write_text(text[:start] + text[end:], encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="names no source"):
        measures_module.load(broken)


def test_a_scorecard_of_five_measures_is_a_load_failure(tmp_path):
    """Not short by one. A different claim about the platform."""
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    broken = tmp_path / "measures.toml"
    broken.write_text(text.replace('id = "leverage"\nof_the_six = true',
                                   'id = "leverage"\nof_the_six = false'), encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="different claim"):
        measures_module.load(broken)


def test_two_north_stars_is_a_load_failure(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    broken = tmp_path / "measures.toml"
    broken.write_text(text.replace('id = "velocity"\nof_the_six = true',
                                   'id = "velocity"\nnorth_star = true\nof_the_six = true'),
                      encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="north star"):
        measures_module.load(broken)


def test_an_invented_state_is_a_load_failure(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    broken = tmp_path / "measures.toml"
    broken.write_text(text.replace('state = "not_available"', 'state = "pending"'),
                      encoding="utf-8")

    with pytest.raises(measures_module.MeasureError, match="not one of"):
        measures_module.load(broken)


def test_a_missing_map_is_a_failure(tmp_path):
    with pytest.raises(measures_module.MeasureError, match="no measure map"):
        measures_module.load(tmp_path / "gone.toml")


def test_a_map_that_does_not_parse_is_a_failure(tmp_path):
    broken = tmp_path / "measures.toml"
    broken.write_text("version = 1\nthis is not toml\n", encoding="utf-8")
    with pytest.raises(measures_module.MeasureError, match="does not parse"):
        measures_module.load(broken)


# ------------------------------------------------------------------------- the collector

def test_the_collector_keeps_only_the_blocking_workflow():
    gathered = collect.runs([
        {"name": "Containment", "conclusion": "success", "headSha": "a" * 40,
         "createdAt": "2026-12-01T09:00:00Z", "updatedAt": "2026-12-01T09:02:00Z"},
        {"name": "Sandbox image", "conclusion": "success", "headSha": "b" * 40,
         "createdAt": "2026-12-01T09:00:00Z", "updatedAt": "2026-12-01T09:05:00Z"},
    ], "Containment")
    assert len(gathered) == 1
    assert gathered[0]["sha"] == "a" * 40


def test_a_run_whose_commit_is_not_here_is_marked_rather_than_dated_from_the_run():
    """A lead time measured from when the pipeline noticed a change is the pipeline's latency
    wearing a delivery measure's name, which is the misread this module is written against."""
    gathered = collect.runs([
        {"name": "Containment", "conclusion": "success", "headSha": "0" * 40,
         "createdAt": "2026-12-01T09:00:00Z", "updatedAt": "2026-12-01T09:02:00Z"}], "Containment")
    assert gathered[0]["authored"] == collect.UNRESOLVED


def test_an_unresolved_commit_is_left_out_of_the_lead_time(the_map):
    runs = [_run(0, "success"), _run(10, "success")]
    runs[0]["authored"] = collect.UNRESOLVED
    reading = report.read_velocity(the_map["velocity"], runs)
    assert reading.numbers["lead_time_median_minutes"] is not None
    assert "over 1 of them" in reading.detail


# --------------------------------------------------------------------------------- cli

def test_the_card_can_be_written_and_read_back(tmp_path, runs, bundle):
    (tmp_path / "runs.json").write_text(json.dumps(runs), encoding="utf-8")
    (tmp_path / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")

    out, as_json = tmp_path / "card.md", tmp_path / "card.json"
    assert report.main(["--runs", str(tmp_path / "runs.json"),
                        "--bundle", str(tmp_path / "bundle.json"),
                        "--trail", str(tmp_path / "none.jsonl"),
                        "--agents", str(tmp_path / "agents"),
                        "--as-at", "2026-12-03",
                        "--out", str(out), "--json", str(as_json)]) == 0

    assert "The platform as a product" in out.read_text(encoding="utf-8")
    machine = json.loads(as_json.read_text(encoding="utf-8"))
    assert machine["readings"]["leverage"]["value"] == ""
    assert machine["readings"]["leverage"]["needs"] == "a second Builder"
    assert machine["as_at"] == "2026-12-03"


def test_the_collector_writes_the_history_from_the_command_line(tmp_path):
    source = tmp_path / "gh.json"
    source.write_text(json.dumps([
        {"name": "Containment", "conclusion": "failure", "headSha": "0" * 40,
         "createdAt": "2026-12-01T09:00:00Z", "updatedAt": "2026-12-01T09:02:00Z"}]),
        encoding="utf-8")

    out = tmp_path / "runs.json"
    assert collect.main(["runs", "--from", str(source), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))[0]["conclusion"] == "failure"


def test_the_card_prints_when_nothing_is_asked_for(tmp_path, runs, bundle, capsys):
    (tmp_path / "runs.json").write_text(json.dumps(runs), encoding="utf-8")
    (tmp_path / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")

    assert report.main(["--runs", str(tmp_path / "runs.json"),
                        "--bundle", str(tmp_path / "bundle.json"),
                        "--trail", str(tmp_path / "none.jsonl"),
                        "--agents", str(tmp_path / "agents")]) == 0
    assert "The platform as a product" in capsys.readouterr().out


def test_a_map_naming_no_measures_is_a_failure(tmp_path):
    empty = tmp_path / "measures.toml"
    empty.write_text('version = "1"\nsystem = "nothing"\n', encoding="utf-8")
    with pytest.raises(measures_module.MeasureError, match="maps no measures"):
        measures_module.load(empty)


def test_a_map_with_two_measures_of_the_same_id_is_a_failure(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    doubled = tmp_path / "measures.toml"
    doubled.write_text(text + """
[[measure]]
id = "adoption"
name = "Adoption again"
asks = "the same thing twice"
state = "live"
source = "the same place"
denominator = "the same denominator"
baseline = "the same baseline"
client_baseline = "the same client baseline"
""", encoding="utf-8")
    with pytest.raises(measures_module.MeasureError, match="duplicate measure ids"):
        measures_module.load(doubled)


def test_a_map_that_does_not_say_its_version_is_a_failure(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    broken = tmp_path / "measures.toml"
    broken.write_text(text.replace('version = "1"', 'version = ""'), encoding="utf-8")
    with pytest.raises(measures_module.MeasureError, match="does not say its version"):
        measures_module.load(broken)


def test_a_measure_with_no_name_is_a_failure(tmp_path):
    text = measures_module.DEFAULT_MEASURES.read_text(encoding="utf-8")
    broken = tmp_path / "measures.toml"
    broken.write_text(text.replace('name = "Leverage"', 'name = ""'), encoding="utf-8")
    with pytest.raises(measures_module.MeasureError, match="has no name"):
        measures_module.load(broken)


def test_a_measure_the_map_does_not_carry_is_a_key_error(the_map):
    with pytest.raises(KeyError):
        the_map["uptime"]


# ------------------------------------ a share over a population that is not there reads high

def test_adoption_is_not_comparable_without_an_inventory(the_map, runs, bundle, tmp_path):
    """The defect this was pushed with. On a runner the agent directory arrives empty, the build
    makes two agents, both come through the path, and the north star reads a hundred percent."""
    readings = report.assemble(the_map, _Census(through=("a", "b"), outside=()), runs, bundle,
                               tmp_path / "none.jsonl")

    assert readings["adoption"].value == ""
    assert readings["adoption"].comparable is False
    assert "inventory" in readings["adoption"].needs


def test_the_shadow_signal_is_not_comparable_without_an_inventory(the_map, runs, bundle,
                                                                  tmp_path):
    """Its healthiest reading and its uninformative one are the same number, zero."""
    readings = report.assemble(the_map, _Census(outside=()), runs, bundle,
                               tmp_path / "none.jsonl")
    assert readings["shadow_platform"].comparable is False


def test_an_inventory_makes_the_same_census_comparable(the_map, runs, bundle, tmp_path):
    """Mutation. If it reads not comparable either way, the rule is a permanent refusal."""
    readings = report.assemble(the_map, _Census(through=("a", "b"), outside=()), runs, bundle,
                               tmp_path / "none.jsonl", AN_INVENTORY)
    assert readings["adoption"].value == "100% of known agents"
    assert readings["adoption"].comparable is True


def test_a_not_comparable_reading_cannot_be_given_a_number(the_map):
    with pytest.raises(ValueError, match="not comparable and cannot carry a value"):
        report.Reading(the_map["adoption"], value="100%", comparable=False, needs="an inventory")


def test_a_blank_reading_has_to_say_what_it_would_take(the_map):
    """A blank on a scorecard is read as nothing to report."""
    with pytest.raises(ValueError, match="does not say what it would take"):
        report.Reading(the_map["adoption"], comparable=False)


def test_the_card_tells_not_available_and_not_comparable_apart(the_map, runs, bundle, tmp_path):
    """One means there is no source. The other means there is one and this reading is useless.
    Collapsing them loses the only difference that tells you whether work would fix it."""
    readings = report.assemble(the_map, _Census(), runs, bundle, tmp_path / "none.jsonl")
    rendered = report.render(the_map, readings, "2026-12-03")

    assert "**not available**, needs a second Builder" in rendered
    assert "**not comparable**, needs an inventory" in rendered


def test_containment_at_full_beside_an_uncounted_shadow_is_surfaced(the_map, runs, bundle,
                                                                    tmp_path):
    """The stronger version of the conflict: the thing that would make containment fall is not
    being measured at all, so the number cannot go down."""
    readings = report.assemble(the_map, _Census(), runs, bundle, tmp_path / "none.jsonl")
    found = report.conflicts(readings)
    assert any("cannot go down" in c for c in found)


# ------------------------------------------------------- a change nobody can judge yet, D24


def test_a_run_still_in_flight_is_not_counted_as_a_change(the_map, runs):
    """The workflow collects its own history while it is running, so its own run has no verdict.

    Counting it is not a rounding error. It is a change in the denominator that nobody can
    judge, and it is always exactly one.
    """
    reading = report.read_velocity(the_map["velocity"], runs + [_run(90, "")])
    assert reading.numbers["runs"] == len(runs)
    assert reading.numbers["in_flight"] == 1


def test_velocity_and_the_green_share_add_up_over_the_same_history(the_map, runs):
    """The test that would have caught what the assessor caught.

    Change failure rate and the share of changes leaving the branch green are read side by side
    by somebody who adds them. They came to 98 because one unfinished run sat in both
    denominators. Neither number was wrong on its own, which is why only the pair showed it.
    """
    from observability import slo

    # Enough settled runs to clear the floor the module reports on, plus the one in flight.
    history = ([_run(i, "success") for i in range(8)]
               + [_run(80, "failure"), _run(85, "failure"), _run(90, "")])
    failed = report.read_velocity(the_map["velocity"], history).numbers
    green = slo.measure(slo.load(), [], history)["SLO-05"]

    assert green.comparable, "the fixture has to clear the observation floor to say anything"
    assert failed["runs"] == green.observations == 10
    assert failed["failed"] / failed["runs"] + green.attained == 1.0


def test_the_card_says_when_a_run_was_set_aside(the_map, runs):
    """A filter nobody can see is the next thing to go wrong, which is the whole of D24."""
    reading = report.read_velocity(the_map["velocity"], runs + [_run(90, "")])
    assert "had not finished when this was read" in reading.detail
    assert "not counted as a change either way" in reading.detail


def test_the_card_stays_quiet_when_nothing_was_set_aside(the_map, runs):
    assert "had not finished" not in report.read_velocity(the_map["velocity"], runs).detail
