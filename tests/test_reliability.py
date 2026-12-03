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
from reliability import budget, incidents, response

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


def test_the_incident_document_prints_when_nothing_is_asked_for(tmp_path, capsys):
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


def test_the_budget_document_prints_when_no_file_is_asked_for(tmp_path, capsys):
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

# ------------------------------------------------- the response, checked against the repository

RESPONSE = """
version = "1"

[ownership]
owner = "the platform team"
on_call = ""
not_staffed_because = "There is one person and a rota of one is not a rota."

[[stage]]
id = "detection"
name = "Something is wrong"
within = "the run that broke it"
owner = "automated"
how = "The build fails."
proven_by = ["module:reliability.incidents"]
next = "triage"

[[stage]]
id = "triage"
name = "How bad, for whom"
within = "15 minutes"
owner = "the platform team"
how = "Two questions."
manual_because = "The platform does not know who its users are."
next = ""

[[failure_mode]]
id = "FM-01"
what_fails = "A telemetry sink throws"
blast = "view"
hurts = "Nobody, if it is engineered."
designed = "The span is unaffected."
state = "tested"
proven_by = ["test:test_a_sink_that_throws_does_not_break_the_span"]
"""


@pytest.fixture
def plan():
    return response.load()


def spec(tmp_path, text, name="response.toml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_the_shipped_response_loads(plan):
    assert len(plan.stages) == 4
    assert [s.id for s in plan.stages] == ["detection", "triage", "mitigation", "resolution"]
    assert plan.modes


def test_every_failure_that_stops_the_client_is_tested(plan):
    """The rule the file exists to enforce, checked on the real one as well as on a fixture."""
    assert plan.by_blast("client")
    assert all(m.tested for m in plan.by_blast("client"))


def test_a_failure_that_stops_the_client_may_not_be_untested(tmp_path):
    text = RESPONSE.replace('blast = "view"', 'blast = "client"').replace(
        'state = "tested"\nproven_by = ["test:test_a_sink_that_throws_does_not_break_the_span"]',
        'state = "accepted"\nnot_tested_because = "We will get to it."')
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "hurts most" in str(refused.value)


def test_a_failure_that_only_costs_a_builder_can_be_untested(tmp_path):
    text = RESPONSE.replace('blast = "view"', 'blast = "builder"').replace(
        'state = "tested"\nproven_by = ["test:test_a_sink_that_throws_does_not_break_the_span"]',
        'state = "designed_not_tested"\nnot_tested_because = "Nothing has run two at once."')
    assert response.load(spec(tmp_path, text)).modes[0].tested is False


def test_a_test_that_does_not_exist_is_a_load_failure(tmp_path):
    """A runbook goes stale silently, and it is read at the worst possible moment."""
    text = RESPONSE.replace("test_a_sink_that_throws_does_not_break_the_span", "test_renamed")
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "no test named test_renamed" in str(refused.value)


def test_a_workflow_step_that_does_not_exist_is_a_load_failure(tmp_path):
    text = RESPONSE.replace('proven_by = ["module:reliability.incidents"]',
                            'proven_by = ["step:A step nobody added"]')
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "no workflow step" in str(refused.value)


def test_a_module_that_does_not_exist_is_a_load_failure(tmp_path):
    text = RESPONSE.replace("module:reliability.incidents", "module:reliability.nothing")
    with pytest.raises(response.ResponseError):
        response.load(spec(tmp_path, text))


def test_the_steps_this_response_names_are_the_ones_the_workflow_has(plan):
    named = {r.split(":", 1)[1] for s in plan.stages for r in s.proven_by
             if r.startswith("step:")}
    assert named
    assert named <= response._steps(response.REPO)


@pytest.mark.parametrize("reference,why", [
    ("test_with_no_kind", "has no kind"),
    ("note:something", "not a kind of reference"),
])
def test_a_reference_has_to_say_what_kind_it_is(reference, why):
    assert why in response.unresolved(reference)


def test_a_mode_claiming_to_be_tested_has_to_name_a_test(tmp_path):
    text = RESPONSE.replace(
        'proven_by = ["test:test_a_sink_that_throws_does_not_break_the_span"]', "")
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "names no test" in str(refused.value)


def test_a_mode_that_is_not_tested_has_to_say_why(tmp_path):
    text = RESPONSE.replace('state = "tested"', 'state = "accepted"')
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "does not say why not" in str(refused.value)


def test_a_stage_with_nothing_behind_it_and_no_reason_is_a_load_failure(tmp_path):
    text = RESPONSE.replace('manual_because = "The platform does not know who its users are."', "")
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "somebody remembered" in str(refused.value)


def test_a_stage_handing_over_to_nothing_is_a_load_failure(tmp_path):
    text = RESPONSE.replace('next = "triage"', 'next = "escalation"')
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "escalation" in str(refused.value)


def test_no_rota_and_no_reason_for_it_is_a_load_failure(tmp_path):
    text = RESPONSE.replace(
        'not_staffed_because = "There is one person and a rota of one is not a rota."', "")
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "two in the morning" in str(refused.value)


def test_a_staffed_rota_needs_no_excuse(tmp_path):
    text = RESPONSE.replace('on_call = ""', 'on_call = "the platform team, business hours"')
    assert response.load(spec(tmp_path, text)).ownership.staffed is True


def test_a_response_nobody_owns_is_a_load_failure(tmp_path):
    with pytest.raises(response.ResponseError):
        response.load(spec(tmp_path, RESPONSE.replace('owner = "the platform team"', "", 1)))


@pytest.mark.parametrize("field,value", [("blast", "mild"), ("state", "fine")])
def test_a_value_outside_the_vocabulary_is_a_load_failure(tmp_path, field, value):
    text = RESPONSE.replace(f'{field} = "view"' if field == "blast" else 'state = "tested"',
                            f'{field} = "{value}"')
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert field in str(refused.value)


def test_duplicate_stage_ids_are_a_load_failure(tmp_path):
    text = RESPONSE.replace('id = "triage"', 'id = "detection"').replace(
        'next = "triage"', 'next = "detection"')
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "duplicate stage" in str(refused.value)


def test_a_response_with_no_stages_is_a_load_failure(tmp_path):
    with pytest.raises(response.ResponseError):
        response.load(spec(tmp_path, RESPONSE.split("[[stage]]")[0]))


def test_a_response_with_no_failure_modes_is_a_load_failure(tmp_path):
    with pytest.raises(response.ResponseError):
        response.load(spec(tmp_path, RESPONSE.split("[[failure_mode]]")[0]))


def test_a_response_with_no_version_is_a_load_failure(tmp_path):
    with pytest.raises(response.ResponseError):
        response.load(spec(tmp_path, RESPONSE.replace('version = "1"', "", 1)))


def test_a_missing_response_is_a_failure(tmp_path):
    with pytest.raises(response.ResponseError):
        response.load(tmp_path / "nothing.toml")


def test_a_response_that_does_not_parse_is_a_failure(tmp_path):
    with pytest.raises(response.ResponseError):
        response.load(spec(tmp_path, "version = \n"))


def test_the_document_groups_the_modes_by_who_they_cost(plan):
    document = response.render(plan)
    for blast in response.BLAST:
        assert f"### {blast}" in document


def test_the_document_says_which_stage_needs_a_person(plan):
    assert "Needs a person." in response.render(plan)


def test_the_document_says_there_is_no_rota_and_why(plan):
    assert "rota of one is not a rota" in response.render(plan)


def test_the_document_marks_an_untested_mode_rather_than_leaving_it_out(plan):
    untested = [m for m in plan.modes if not m.tested]
    document = response.render(plan)
    for mode in untested:
        assert f"`{mode.id}`" in document
    assert "**Not tested.**" in document


def test_a_broken_response_fails_the_command(tmp_path, capsys):
    broken = spec(tmp_path, RESPONSE.replace(
        "test_a_sink_that_throws_does_not_break_the_span", "test_renamed"))
    assert response.main(["--response", str(broken)]) == 1
    assert "does not hold" in capsys.readouterr().err


def test_the_command_writes_the_document_and_the_states(tmp_path):
    assert response.main(["--out", str(tmp_path / "r.md"),
                          "--json", str(tmp_path / "r.json")]) == 0
    numbers = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert numbers["on_call"] == ""
    assert numbers["modes"]["FM-01"]["blast"] == "client"


def test_the_response_document_prints_when_nothing_is_asked_for(capsys):
    assert response.main([]) == 0
    assert "# Incident response" in capsys.readouterr().out


def test_a_module_whose_package_is_not_there_is_a_load_failure(tmp_path):
    text = RESPONSE.replace("module:reliability.incidents", "module:nosuchpackage.anything")
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "nosuchpackage" in str(refused.value)


def test_a_stage_missing_a_required_field_is_a_load_failure(tmp_path):
    text = RESPONSE.replace('within = "the run that broke it"', "")
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "within" in str(refused.value)


def test_a_failure_mode_missing_a_required_field_is_a_load_failure(tmp_path):
    text = RESPONSE.replace('hurts = "Nobody, if it is engineered."', "")
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "hurts" in str(refused.value)


def test_duplicate_failure_mode_ids_are_a_load_failure(tmp_path):
    text = RESPONSE + RESPONSE.split("[[failure_mode]]")[1].join(["[[failure_mode]]", ""])
    with pytest.raises(response.ResponseError) as refused:
        response.load(spec(tmp_path, text))
    assert "duplicate failure mode" in str(refused.value)


def test_a_group_with_no_failure_modes_is_left_out_rather_than_shown_empty(tmp_path):
    """Only `view` modes in this one. An empty heading reads as a group somebody forgot."""
    document = response.render(response.load(spec(tmp_path, RESPONSE)))
    assert "### view" in document
    assert "### client" not in document
