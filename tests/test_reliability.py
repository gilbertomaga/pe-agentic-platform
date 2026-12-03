"""
Tests for the incident register and the error budgets.

Two of these matter more than the rest and both guard a direction rather than a number.

`test_a_budget_nobody_can_measure_does_not_read_as_a_budget_with_room` and its companion on the
overall verdict: an unmeasured budget must not recommend shipping. Every accident in the other
direction is the same accident, and it is always the one that lets work continue.

`test_a_spent_budget_does_not_fail_the_build`: the moment a budget fails a build it is a gate,
and gates get routed around by whoever most wants to ship. What survives disagreement is a
recommendation with its evidence attached.

The rest is ordinary: load failures, the window collapsing rule, reconciliation against the
forge. Note that no test here reads `scorecard/runs.json`. That file is build output, the
repository ignores it, and `tests/test_quality.py` fails the build for any test that reads from a
directory the repository ignores, which is a rule this file would otherwise have been the second
to break.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from observability import slo, telemetry
from reliability import budget, incidents

REPO = Path(__file__).resolve().parent.parent

ONE = """
version = "1"

[[incident]]
id = "INC-01"
opened = "2026-01-01T10:00:00Z"
restored_by = "abc1234"
what_happened = "Nothing shipped."
why = "A gate fired."
what_would_have_caught_it = "Building the thing rather than consuming it."
fixed_by = "abc1234"
fix = "Built it."
"""


def written(tmp_path: Path, text: str, name: str = "incidents.toml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def run(conclusion: str, started: str, finished: str, sha: str = "0000000") -> dict:
    return {"conclusion": conclusion, "started": started, "finished": finished, "sha": sha}


@pytest.fixture
def register():
    return incidents.load()


@pytest.fixture
def levels():
    return slo.load()


# ------------------------------------------------------- a postmortem has no person in it

@pytest.mark.parametrize("key", incidents.NEVER)
def test_an_entry_that_names_a_person_does_not_load(tmp_path, key):
    """Not politeness. A register that names people is one people stop filing honestly."""
    with pytest.raises(incidents.IncidentError) as refused:
        incidents.load(written(tmp_path, ONE + f'\n{key} = "someone"\n'))
    assert key in str(refused.value)


def test_the_shipped_register_names_nobody(register):
    text = (REPO / "reliability" / "incidents.toml").read_text(encoding="utf-8").lower()
    for word in incidents.NEVER:
        assert f"{word} =" not in text


def test_an_entry_with_no_finding_does_not_load(tmp_path):
    """`what_would_have_caught_it` is the field the practice is for."""
    text = ONE.replace(
        'what_would_have_caught_it = "Building the thing rather than consuming it."', "")
    with pytest.raises(incidents.IncidentError) as refused:
        incidents.load(written(tmp_path, text))
    assert "what_would_have_caught_it" in str(refused.value)


@pytest.mark.parametrize("field,value", [
    ("id", '"INC-01"'), ("opened", '"2026-01-01T10:00:00Z"'), ("restored_by", '"abc1234"'),
    ("what_happened", '"Nothing shipped."'), ("why", '"A gate fired."'),
])
def test_every_required_field_is_required(tmp_path, field, value):
    with pytest.raises(incidents.IncidentError):
        incidents.load(written(tmp_path, ONE.replace(f"{field} = {value}", "")))


def test_a_finding_that_never_became_a_change_does_not_load(tmp_path):
    text = ONE.replace('fixed_by = "abc1234"', "")
    with pytest.raises(incidents.IncidentError) as refused:
        incidents.load(written(tmp_path, text))
    assert "no_fix_because" in str(refused.value)


def test_a_finding_can_be_open_if_it_says_why(tmp_path):
    text = ONE.replace('fixed_by = "abc1234"', 'no_fix_because = "The fix is the next module."')
    assert incidents.load(written(tmp_path, text))["INC-01"].fixed is False


def test_claiming_both_a_fix_and_a_reason_for_none_does_not_load(tmp_path):
    text = ONE + '\nno_fix_because = "Still open."\n'
    with pytest.raises(incidents.IncidentError):
        incidents.load(written(tmp_path, text))


def test_duplicate_ids_do_not_load(tmp_path):
    with pytest.raises(incidents.IncidentError) as refused:
        incidents.load(written(tmp_path, ONE + ONE.split("version", 1)[1].split("\n", 1)[1]))
    assert "duplicate" in str(refused.value)


def test_a_register_with_no_version_does_not_load(tmp_path):
    with pytest.raises(incidents.IncidentError):
        incidents.load(written(tmp_path, ONE.replace('version = "1"', "")))


def test_a_register_with_no_incidents_does_not_load(tmp_path):
    with pytest.raises(incidents.IncidentError):
        incidents.load(written(tmp_path, 'version = "1"\n'))


def test_a_missing_register_is_a_failure(tmp_path):
    with pytest.raises(incidents.IncidentError):
        incidents.load(tmp_path / "nothing.toml")


def test_a_register_that_does_not_parse_is_a_failure(tmp_path):
    with pytest.raises(incidents.IncidentError):
        incidents.load(written(tmp_path, "version = \n"))


def test_the_shipped_register_loads(register):
    assert len(register.incidents) >= 3
    assert all(i.what_would_have_caught_it for i in register.incidents)
    assert all(i.fixed or i.no_fix_because for i in register.incidents)


# ------------------------------------------------------- incidents come from the forge

def test_consecutive_red_runs_are_one_incident():
    """Three attempts at one problem is one incident. Counting three flatters the mean."""
    history = [run("failure", "2026-01-01T10:00:00Z", "2026-01-01T10:01:00Z"),
               run("failure", "2026-01-01T10:05:00Z", "2026-01-01T10:06:00Z"),
               run("failure", "2026-01-01T10:10:00Z", "2026-01-01T10:11:00Z"),
               run("success", "2026-01-01T10:15:00Z", "2026-01-01T10:20:00Z", "fedcba9876")]
    found = incidents.windows(history)
    assert len(found) == 1
    assert found[0].red_runs == 3
    assert found[0].minutes == 20.0
    assert found[0].restored_by == "fedcba9"


def test_a_green_history_has_no_incidents():
    assert incidents.windows([run("success", "2026-01-01T10:00:00Z", "2026-01-01T10:01:00Z")]) == []


def test_an_incident_still_open_is_not_closed_with_a_time():
    """Red with nothing green after it is not an incident with a duration. It is still running."""
    assert incidents.windows([run("failure", "2026-01-01T10:00:00Z", "2026-01-01T10:01:00Z")]) == []


def test_an_unreadable_timestamp_does_not_lose_the_incident():
    found = incidents.windows([run("failure", "not a time", "x"),
                               run("success", "y", "also not a time")])
    assert len(found) == 1
    assert found[0].minutes == 0.0


def test_an_incident_the_register_does_not_have_is_reported(register):
    history = [run("failure", "2026-06-01T10:00:00Z", "2026-06-01T10:01:00Z"),
               run("success", "2026-06-01T10:10:00Z", "2026-06-01T10:12:00Z", "beefbeef")]
    unaccounted = incidents.reconcile(register, history)
    assert len(unaccounted) == 1
    assert "2026-06-01T10:00:00Z" in unaccounted[0]


def test_an_incident_the_register_has_is_accounted_for(register):
    filed = register.incidents[0]
    history = [run("failure", filed.opened, "2026-01-01T10:01:00Z"),
               run("success", "2026-01-01T10:10:00Z", "2026-01-01T10:12:00Z")]
    assert incidents.reconcile(register, history) == []


def test_mean_time_to_restore_is_none_rather_than_zero_when_there_is_nothing():
    assert incidents.mttr([]) is None


def test_mean_time_to_restore_averages_the_windows():
    history = [run("failure", "2026-01-01T10:00:00Z", "2026-01-01T10:01:00Z"),
               run("success", "2026-01-01T10:10:00Z", "2026-01-01T10:10:00Z"),
               run("failure", "2026-01-02T10:00:00Z", "2026-01-02T10:01:00Z"),
               run("success", "2026-01-02T10:20:00Z", "2026-01-02T10:20:00Z")]
    assert incidents.mttr(incidents.windows(history)) == 15.0


def test_the_document_names_the_unaccounted_incidents(register):
    history = [run("failure", "2026-06-01T10:00:00Z", "2026-06-01T10:01:00Z"),
               run("success", "2026-06-01T10:10:00Z", "2026-06-01T10:12:00Z")]
    document = incidents.render(register, incidents.windows(history),
                                incidents.reconcile(register, history))
    assert "Unaccounted" in document
    assert "2026-06-01T10:00:00Z" in document


def test_the_document_says_so_when_the_history_is_quiet(register):
    assert "No incidents" in incidents.render(register, [], [])


def test_an_unaccounted_incident_fails_the_command(tmp_path, capsys):
    history = tmp_path / "runs.json"
    history.write_text(json.dumps([
        run("failure", "2026-06-01T10:00:00Z", "2026-06-01T10:01:00Z"),
        run("success", "2026-06-01T10:10:00Z", "2026-06-01T10:12:00Z")]), encoding="utf-8")
    assert incidents.main(["--runs", str(history), "--out", str(tmp_path / "out.md")]) == 1
    assert "UNACCOUNTED" in capsys.readouterr().out


def test_an_accounted_history_passes(tmp_path, register):
    history = tmp_path / "runs.json"
    history.write_text(json.dumps([
        run("failure", register.incidents[0].opened, "2026-01-01T10:01:00Z"),
        run("success", "2026-01-01T10:10:00Z", "2026-01-01T10:12:00Z")]), encoding="utf-8")
    assert incidents.main(["--runs", str(history), "--json", str(tmp_path / "out.json")]) == 0
    assert json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))["unaccounted"] == []


def test_the_document_prints_when_nothing_is_asked_for(tmp_path, capsys):
    history = tmp_path / "runs.json"
    history.write_text("[]", encoding="utf-8")
    assert incidents.main(["--runs", str(history)]) == 0
    assert "# Incidents" in capsys.readouterr().out


# --------------------------------------------------------------------- error budgets

def status(objective: slo.Objective, attained: float | None) -> slo.Status:
    return slo.Status(objective, attained, 50, "made up for the test")


def budgets_for(levels, **attained) -> list[budget.Budget]:
    return budget.budgets(levels, {o.id: status(o, attained.get(o.id))
                                   for o in levels.objectives if o.id in attained})


def test_a_ninety_percent_objective_is_a_ten_percent_budget(levels):
    assert budget.Budget(levels["SLO-05"], status(levels["SLO-05"], 1.0)).allowed == pytest.approx(
        0.10)
    assert budget.Budget(levels["SLO-02"], status(levels["SLO-02"], 1.0)).allowed == pytest.approx(
        0.01)


def test_a_budget_with_room_says_how_much(levels):
    one = budget.Budget(levels["SLO-05"], status(levels["SLO-05"], 0.95))
    assert one.remaining == pytest.approx(0.5)
    assert one.pace == budget.SHIP
    assert "50% of a 10% budget left" in one.reading


def test_a_spent_budget_recommends_stabilising(levels):
    one = budget.Budget(levels["SLO-05"], status(levels["SLO-05"], 0.8125))
    assert one.remaining < 0
    assert one.pace == budget.STABILISE
    assert "past it" in one.reading


def test_a_budget_spent_exactly_is_spent(levels):
    one = budget.Budget(levels["SLO-05"], status(levels["SLO-05"], 0.90))
    assert one.remaining == pytest.approx(0.0)
    assert one.pace == budget.STABILISE
    assert "exactly spent" in one.reading


def test_how_far_past_a_budget_is_is_not_rounded_off(levels):
    """Overspent four times over is a different situation from overspent by a tenth."""
    bad = budget.Budget(levels["SLO-05"], status(levels["SLO-05"], 0.5))
    worse = budget.Budget(levels["SLO-05"], status(levels["SLO-05"], 0.0))
    assert bad.remaining == pytest.approx(-4.0)
    assert worse.remaining == pytest.approx(-9.0)


def test_a_budget_nobody_can_measure_does_not_read_as_a_budget_with_room(levels):
    """The one that matters. Unmeasured must not round to healthy, because that lets work go on."""
    one = budget.Budget(levels["SLO-01"], status(levels["SLO-01"], None))
    assert one.remaining is None
    assert one.pace == budget.UNKNOWN
    assert one.reading == "unknown"


def test_an_unmeasured_budget_blocks_the_recommendation_rather_than_rounding_to_ship(levels):
    verdict, why = budget.pace(budgets_for(levels, **{"SLO-01": None, "SLO-05": 0.99}))
    assert verdict == budget.UNKNOWN
    assert "SLO-01" in why


def test_a_spent_budget_decides_it_even_when_others_are_unknown(levels):
    verdict, why = budget.pace(budgets_for(levels, **{"SLO-01": None, "SLO-05": 0.5}))
    assert verdict == budget.STABILISE
    assert "SLO-05" in why


def test_every_budget_with_room_is_the_state_the_mechanism_exists_for(levels):
    verdict, _ = budget.pace(budgets_for(levels, **{"SLO-05": 0.99, "SLO-02": 0.999}))
    assert verdict == budget.SHIP


def test_one_budget_is_counted_in_the_singular(levels):
    _, why = budget.pace(budgets_for(levels, **{"SLO-05": 0.5, "SLO-02": 1.0}))
    assert "1 of 2 budgets is spent" in why


def test_an_objective_with_no_reading_has_no_budget(levels):
    assert [b.objective.id for b in budgets_for(levels, **{"SLO-05": 0.99})] == ["SLO-05"]


def test_the_document_has_a_row_for_every_budget(levels):
    found = budgets_for(levels, **{"SLO-01": None, "SLO-05": 0.8125})
    document = budget.render(levels, found)
    assert "`SLO-01`" in document and "`SLO-05`" in document
    assert "not comparable" in document


def test_the_document_says_what_the_spending_costs_somebody(levels):
    """A breached budget is reported as the symptom, the same as a breached objective."""
    document = budget.render(levels, budgets_for(levels, **{"SLO-05": 0.8125}))
    assert "What is being spent on" in document
    assert levels["SLO-05"].symptom.split(".")[0] in document


def test_the_document_does_not_invent_a_section_when_nothing_is_spent(levels):
    assert "What is being spent on" not in budget.render(
        levels, budgets_for(levels, **{"SLO-05": 0.99}))


def test_the_document_names_the_attributes_with_no_budget(levels):
    """An attribute left out of a budget table reads as covered."""
    document = budget.render(levels, budgets_for(levels, **{"SLO-05": 0.99}))
    assert all(u.attribute in document for u in levels.uncovered)


def test_a_spent_budget_does_not_fail_the_build(tmp_path, capsys):
    """A budget that stops the pipeline is a gate, and gates get routed around."""
    spans = tmp_path / "spans.jsonl"
    spans.write_text("", encoding="utf-8")
    history = tmp_path / "runs.json"
    history.write_text(json.dumps([{"conclusion": "failure"}] * 50), encoding="utf-8")

    assert budget.main(["--telemetry", str(spans), "--runs", str(history),
                        "--out", str(tmp_path / "budgets.md")]) == 0
    assert "stabilise" in capsys.readouterr().out
    assert "stabilise" in (tmp_path / "budgets.md").read_text(encoding="utf-8")


def test_the_command_writes_both_the_document_and_the_numbers(tmp_path):
    spans = tmp_path / "spans.jsonl"
    spans.write_text("", encoding="utf-8")
    history = tmp_path / "runs.json"
    history.write_text(json.dumps([{"conclusion": "success"}] * 50), encoding="utf-8")

    assert budget.main(["--telemetry", str(spans), "--runs", str(history),
                        "--out", str(tmp_path / "b.md"), "--json", str(tmp_path / "b.json")]) == 0
    numbers = json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))
    assert numbers["pace"] == budget.UNKNOWN
    assert numbers["budgets"]["SLO-05"]["remaining"] == pytest.approx(1.0)
    assert numbers["budgets"]["SLO-01"]["remaining"] is None


def test_the_document_prints_when_no_file_is_asked_for(tmp_path, capsys):
    spans = tmp_path / "spans.jsonl"
    spans.write_text("", encoding="utf-8")
    assert budget.main(["--telemetry", str(spans)]) == 0
    assert "# Error budgets" in capsys.readouterr().out


def test_the_budgets_read_the_same_objectives_the_service_levels_do(levels, tmp_path):
    """One source for the numbers. A budget file with its own targets drifts from the SLOs."""
    spans = tmp_path / "spans.jsonl"
    spans.write_text("", encoding="utf-8")
    status_by_id = slo.measure(levels, telemetry.read(spans), None)
    assert {b.objective.id for b in budget.budgets(levels, status_by_id)} == {
        o.id for o in levels.objectives}


def test_asking_the_register_for_an_incident_it_does_not_have_is_an_error(register):
    with pytest.raises(KeyError):
        register["INC-99"]
