"""
Seeing the platform run, and saying what "reliable enough" is.

Three things are worth testing here and none of them is whether a percentage is right.

That telemetry can never break the thing it watches. Observability that can take down the
platform it observes has inverted its own purpose, and the only way to know is to give it a sink
that throws.

That an objective nobody agreed cannot be loaded as if somebody had. An SLO is a negotiated
promise, and the failure this guards is a number picked on a Tuesday being quoted in a gate
review as a commitment the business made.

That alerting fires on the window rather than on one bad run. Paging somebody for a single slow
provisioning is how a channel becomes noise that gets muted, which is the same judgment the
escape alerting already makes about a gated action waiting for its approver.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from observability import slo, telemetry

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def tracer():
    """A tracer with a pinned clock and pinned ids, collecting into itself."""
    ticks = iter(range(0, 10_000_000_000, 1_000_000))  # one millisecond per call
    counter = iter(range(1, 10_000))
    return telemetry.Tracer(sinks=(), clock=lambda: next(ticks),
                            ids=lambda n: f"{next(counter):0{n * 2}x}")


@pytest.fixture
def levels():
    return slo.load()


def _spans(name: str, n: int, ms: float = 1.0, **attributes) -> list[telemetry.Span]:
    return [telemetry.Span(name=name, trace_id="t", span_id=str(i), parent_span_id="",
                           start_time_unix_nano=0,
                           end_time_unix_nano=int(ms * 1_000_000),
                           status_code=telemetry.OK, status_message="",
                           attributes=dict(attributes))
            for i in range(n)]


# ------------------------------------------------ telemetry never breaks what it watches

def test_a_sink_that_throws_does_not_break_the_span(capsys):
    def angry(span):
        raise RuntimeError("the collector is down")

    tracer = telemetry.Tracer(sinks=(angry,))
    with tracer.span("provision") as live:
        live["agent"] = "a"

    assert len(tracer.emitted) == 1
    assert "the collector is down" in capsys.readouterr().err


def test_an_exception_inside_a_span_is_recorded_and_re_raised(tracer):
    with pytest.raises(ValueError, match="broke"):
        with tracer.span("provision"):
            raise ValueError("broke")

    span = tracer.emitted[0]
    assert span.status_code == telemetry.ERROR
    assert "ValueError: broke" in span.status_message


def test_a_crashed_run_leaves_a_span_with_no_verdict(tracer):
    """How SLO-03 tells a refusal from a traceback. The span exists either way."""
    with pytest.raises(ValueError):
        with tracer.span("provision"):
            raise ValueError("broke")

    assert "verdict" not in tracer.emitted[0].attributes


def test_a_refusal_leaves_the_span_ok_and_names_the_reason(tracer):
    """The distinction the whole platform turns on. A gate refusing is not the platform failing,
    and a telemetry stack that calls it an error will have somebody paged for it."""
    with tracer.span("step") as live:
        live["executed"] = False
        live["outcome"] = "human_gated"
        live["why"] = "deploy:production needs a named approver"

    span = tracer.emitted[0]
    assert span.status_code == telemetry.OK
    assert "named approver" in span.status_message


def test_nothing_is_written_anywhere_unless_asked(tmp_path, monkeypatch, capsys):
    """A Builder running one command does not want a span dump in their terminal."""
    monkeypatch.delenv(telemetry.TELEMETRY_FILE_ENV, raising=False)
    monkeypatch.delenv(telemetry.TELEMETRY_STDERR_ENV, raising=False)

    tracer = telemetry.Tracer()
    with tracer.span("provision"):
        pass

    assert capsys.readouterr().err == ""
    assert list(tmp_path.iterdir()) == []


def test_spans_go_to_the_file_when_one_is_named(tmp_path, monkeypatch):
    target = tmp_path / "spans.jsonl"
    monkeypatch.setenv(telemetry.TELEMETRY_FILE_ENV, str(target))

    tracer = telemetry.Tracer()
    with tracer.span("provision") as live:
        live["agent"] = "a"

    written = json.loads(target.read_text(encoding="utf-8").strip())
    assert written["resource"]["service.name"] == telemetry.SERVICE
    assert written["attributes"]["agent"] == "a"


def test_one_command_is_one_trace(tracer):
    with tracer.span("provision"):
        with tracer.span("step"):
            pass

    assert len({s.trace_id for s in tracer.emitted}) == 1
    child, parent = tracer.emitted[0], tracer.emitted[1]
    assert child.parent_span_id == parent.span_id


def test_a_truncated_line_does_not_lose_the_file(tmp_path):
    """Telemetry is lossy by design, and a half written record is the ordinary shape of that.
    Refusing the whole file over one bad line makes the observability stack the thing that fails."""
    path = tmp_path / "spans.jsonl"
    good = json.dumps(_spans("provision", 1)[0].otlp())
    path.write_text(good + "\n{\"name\": \"prov\n", encoding="utf-8")

    assert len(telemetry.read(path)) == 1


def test_reading_a_file_that_is_not_there_is_empty_rather_than_an_error(tmp_path):
    assert telemetry.read(tmp_path / "never.jsonl") == []


def test_the_service_levels_are_never_measured_from_the_trail():
    """Structural, and it is the decision most likely to be undone by somebody being helpful.

    The trail is evidence: it has an integrity guarantee and a retention policy somebody is held
    to. Telemetry is operational and thrown away on a schedule chosen for cost. Point a collector
    at the trail and the collector's retention starts governing the evidence.
    """
    for module in ("slo.py", "telemetry.py"):
        tree = ast.parse((REPO / "observability" / module).read_text(encoding="utf-8"))
        imported = {name.split(".")[0]
                    for node in ast.walk(tree)
                    for name in ([node.module or ""] if isinstance(node, ast.ImportFrom)
                                 else [a.name for a in node.names]
                                 if isinstance(node, ast.Import) else [])}
        assert "trail" not in imported, f"{module} imports the trail"


# -------------------------------------------- an objective nobody agreed is not a promise

def test_the_shipped_levels_load(levels):
    assert len(levels.objectives) >= 4
    assert {u.attribute for u in levels.uncovered} == {"scalability"}


def test_nothing_here_claims_to_have_been_agreed(levels):
    """True today, and the test is here so that changing it is deliberate rather than a typo."""
    assert [o.id for o in levels.objectives if o.negotiated] == []


def test_an_objective_claiming_both_agreed_and_not_negotiated_is_a_load_failure(tmp_path):
    text = slo.DEFAULT_SLOS.read_text(encoding="utf-8")
    broken = tmp_path / "slos.toml"
    broken.write_text(text.replace('id = "SLO-01"', 'id = "SLO-01"\nagreed_with = "somebody"'),
                      encoding="utf-8")

    with pytest.raises(slo.SLOError, match="calling it a service level"):
        slo.load(broken)


def test_an_objective_with_neither_is_a_load_failure(tmp_path):
    text = slo.DEFAULT_SLOS.read_text(encoding="utf-8")
    start = text.index("not_negotiated_because = ")
    end = text.index('"""', text.index('"""', start) + 3) + 3
    broken = tmp_path / "slos.toml"
    broken.write_text(text[:start] + text[end:], encoding="utf-8")

    with pytest.raises(slo.SLOError, match="agreed_with"):
        slo.load(broken)


def test_an_objective_with_no_symptom_is_a_load_failure(tmp_path):
    """An alert on a raw signal nobody experiences is the noise that gets the channel muted."""
    text = slo.DEFAULT_SLOS.read_text(encoding="utf-8")
    start = text.index("symptom = ")
    broken = tmp_path / "slos.toml"
    broken.write_text(text[:start] + 'symptom = ""\n' + text[text.index("\n", start) + 1:],
                      encoding="utf-8")

    with pytest.raises(slo.SLOError, match="symptom"):
        slo.load(broken)


def test_an_attribute_with_no_objective_has_to_say_why(tmp_path):
    """An attribute left out reads as covered, which is indistinguishable from decided about."""
    text = slo.DEFAULT_SLOS.read_text(encoding="utf-8")
    start = text.index("because = ", text.index("[[attribute_without_objective]]"))
    broken = tmp_path / "slos.toml"
    broken.write_text(text[:start] + 'because = ""\n', encoding="utf-8")

    with pytest.raises(slo.SLOError, match="reads as one somebody forgot"):
        slo.load(broken)


def test_an_attribute_both_covered_and_declared_uncovered_is_a_load_failure(tmp_path):
    text = slo.DEFAULT_SLOS.read_text(encoding="utf-8")
    broken = tmp_path / "slos.toml"
    broken.write_text(text.replace('attribute = "scalability"', 'attribute = "performance"'),
                      encoding="utf-8")

    with pytest.raises(slo.SLOError, match="both has an objective"):
        slo.load(broken)


def test_duplicate_objective_ids_are_a_load_failure(tmp_path):
    text = slo.DEFAULT_SLOS.read_text(encoding="utf-8")
    broken = tmp_path / "slos.toml"
    broken.write_text(text.replace('id = "SLO-02"', 'id = "SLO-01"'), encoding="utf-8")

    with pytest.raises(slo.SLOError, match="duplicate objective ids"):
        slo.load(broken)


def test_a_missing_file_is_a_failure(tmp_path):
    with pytest.raises(slo.SLOError, match="no service levels"):
        slo.load(tmp_path / "gone.toml")


def test_a_file_that_does_not_parse_is_a_failure(tmp_path):
    broken = tmp_path / "slos.toml"
    broken.write_text('version = "1"\nthis is not toml\n', encoding="utf-8")
    with pytest.raises(slo.SLOError, match="does not parse"):
        slo.load(broken)


def test_a_file_with_no_objectives_is_a_failure(tmp_path):
    empty = tmp_path / "slos.toml"
    empty.write_text('version = "1"\nservice = "nothing"\n', encoding="utf-8")
    with pytest.raises(slo.SLOError, match="sets no objectives"):
        slo.load(empty)


# ------------------------------------------------------------- measured, and not before

def test_an_sli_with_too_little_data_says_so_rather_than_reporting(levels):
    """A share over a population that is not there reads as a result, and it reads high."""
    status = slo.measure(levels, _spans("provision", 3, verdict="provisioned"))

    assert status["SLO-01"].comparable is False
    assert status["SLO-01"].met is None
    assert "reads high" in status["SLO-01"].detail


def test_enough_observations_make_it_comparable(levels):
    """Mutation. If it is never comparable, the refusal is permanent rather than a rule."""
    status = slo.measure(levels, _spans("provision", slo.ENOUGH, verdict="provisioned"))
    assert status["SLO-01"].comparable is True
    assert status["SLO-01"].met is True


def test_one_slow_run_does_not_breach_the_objective(levels):
    """The judgment this shares with the escape alerting: one bad run is not an incident."""
    spans = _spans("provision", 19, ms=100, verdict="provisioned")
    spans += _spans("provision", 1, ms=60_000, verdict="provisioned")

    status = slo.measure(levels, spans)
    assert status["SLO-01"].met is True
    assert slo.burning(status) == []


def test_enough_slow_runs_do_breach_it(levels):
    spans = _spans("provision", 10, ms=100, verdict="provisioned")
    spans += _spans("provision", 10, ms=60_000, verdict="provisioned")

    status = slo.measure(levels, spans)
    assert status["SLO-01"].met is False
    assert [s.objective.id for s in slo.burning(status)] == ["SLO-01"]


def test_a_provisioning_run_that_crashed_is_not_available(levels):
    """SLO-03. A refusal is an answer. A traceback is not."""
    spans = _spans("provision", 10, verdict="stopped at a gate")
    spans += _spans("provision", 10)  # no verdict: it threw

    status = slo.measure(levels, spans)
    assert status["SLO-03"].attained == 0.5
    assert status["SLO-03"].met is False


def test_a_refusal_counts_as_available(levels):
    status = slo.measure(levels, _spans("provision", 12, verdict="stopped at a gate"))
    assert status["SLO-03"].met is True


def test_a_step_that_stopped_somebody_without_saying_why_breaches(levels):
    """SLO-04, and it is here because of the cold run: the person was stopped, read the output,
    could not tell what to change, and stopped using the platform rather than ask."""
    spans = [telemetry.Span("step", "t", str(i), "", 0, 1, telemetry.OK, "",
                            {"executed": False}) for i in range(12)]

    status = slo.measure(levels, spans)
    assert status["SLO-04"].attained == 0.0
    assert status["SLO-04"].met is False
    assert any("stopped" in s.objective.symptom for s in slo.burning(status))


def test_a_step_that_names_a_cause_holds(levels):
    spans = [telemetry.Span("step", "t", str(i), "", 0, 1, telemetry.OK,
                            "no docker daemon is reachable", {"executed": False})
             for i in range(12)]
    assert slo.measure(levels, spans)["SLO-04"].met is True


def test_a_step_that_ran_is_not_counted_against_the_message_objective(levels):
    """Only steps that stopped somebody are in the denominator. A successful step has nothing
    to explain, and counting it would make the number move when nothing about it changed."""
    spans = [telemetry.Span("step", "t", str(i), "", 0, 1, telemetry.OK, "", {"executed": True})
             for i in range(50)]
    assert slo.measure(levels, spans)["SLO-04"].comparable is False


def test_the_window_is_the_most_recent_runs(levels):
    """Fifty old breaches and fifty recent passes read as passing, which is what a window is for."""
    spans = _spans("provision", 50, ms=60_000, verdict="provisioned")
    spans += _spans("provision", 50, ms=100, verdict="provisioned")

    assert slo.measure(levels, spans)["SLO-01"].met is True


# ------------------------------------------------------------------------- what it says

def test_the_document_says_how_many_were_agreed(levels):
    rendered = slo.render(levels, slo.measure(levels, []))
    assert "0 of 5 objectives have been agreed" in rendered
    for objective in levels.objectives:
        assert objective.symptom in rendered


def test_the_document_names_the_attribute_with_no_objective(levels):
    rendered = slo.render(levels, slo.measure(levels, []))
    assert "Scalability, with no objective" in rendered


def test_the_document_says_nothing_would_be_alerted_when_nothing_is_burning(levels):
    rendered = slo.render(levels, slo.measure(levels, []))
    assert "noise that gets muted" in rendered


def test_a_breach_is_reported_as_the_symptom_not_the_signal(levels):
    spans = _spans("provision", 10, ms=100, verdict="provisioned")
    spans += _spans("provision", 10, ms=60_000, verdict="provisioned")
    rendered = slo.render(levels, slo.measure(levels, spans))

    assert "long enough to wonder whether it is stuck" in rendered
    assert "breached" in rendered


# --------------------------------------------------------------------------------- cli

def test_burning_can_fail_the_build(tmp_path, capsys):
    path = tmp_path / "spans.jsonl"
    spans = _spans("provision", 10, ms=100, verdict="provisioned")
    spans += _spans("provision", 10, ms=60_000, verdict="provisioned")
    path.write_text("\n".join(json.dumps(s.otlp()) for s in spans), encoding="utf-8")

    assert slo.main(["--telemetry", str(path), "--out", str(tmp_path / "out.md"),
                     "--alert-on-burn"]) == 1
    assert "BURNING SLO-01" in capsys.readouterr().out


def test_a_quiet_window_does_not_fail_the_build(tmp_path):
    path = tmp_path / "spans.jsonl"
    spans = _spans("provision", 20, ms=100, verdict="provisioned")
    path.write_text("\n".join(json.dumps(s.otlp()) for s in spans), encoding="utf-8")

    assert slo.main(["--telemetry", str(path), "--out", str(tmp_path / "out.md"),
                     "--alert-on-burn"]) == 0


def test_the_document_and_the_json_can_both_be_written(tmp_path):
    path = tmp_path / "spans.jsonl"
    path.write_text("", encoding="utf-8")
    out, as_json = tmp_path / "slo.md", tmp_path / "slo.json"

    assert slo.main(["--telemetry", str(path), "--out", str(out), "--json", str(as_json)]) == 0
    machine = json.loads(as_json.read_text(encoding="utf-8"))
    assert machine["SLO-01"]["negotiated"] is False
    assert machine["SLO-01"]["attained"] is None


def test_the_document_prints_when_nothing_is_asked_for(tmp_path, capsys):
    path = tmp_path / "spans.jsonl"
    path.write_text("", encoding="utf-8")
    assert slo.main(["--telemetry", str(path)]) == 0
    assert "Service levels" in capsys.readouterr().out


def test_the_branch_health_objective_is_measured_from_the_forge(levels):
    """The one objective the platform cannot see about itself. Passed in, not asserted."""
    runs = [{"conclusion": "success"}] * 45 + [{"conclusion": "failure"}] * 5
    assert slo.measure(levels, [], runs)["SLO-05"].met is True

    worse = [{"conclusion": "success"}] * 40 + [{"conclusion": "failure"}] * 10
    assert slo.measure(levels, [], worse)["SLO-05"].met is False


def test_the_branch_objective_reads_unobserved_when_nobody_passes_the_history(levels):
    """Not met. A measure with no input must never default to the flattering answer."""
    status = slo.measure(levels, [], None)["SLO-05"]
    assert status.comparable is False
    assert status.met is None


def test_the_provisioning_window_does_not_shadow_the_run_history(levels):
    """Regression. A local named `runs` shadowed the parameter, so the branch objective read
    the provisioning spans and reported nothing. It failed towards not comparable, which is the
    direction this module fails in, and that is the only reason it was not a wrong number."""
    spans = _spans("provision", 12, ms=100, verdict="provisioned")
    history = [{"conclusion": "success"}] * 20

    status = slo.measure(levels, spans, history)
    assert status["SLO-01"].observations == 12
    assert status["SLO-05"].observations == 20
