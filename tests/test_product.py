"""
Tests for the roadmap and for the platform team's own flow.

Two of these carry the component and the rest are ordinary load failures.

`test_the_builder_wait_is_never_reported_as_a_number` and its companion on the rendered
document. The wait a Builder sits in is the whole question this part of the platform exists to
answer, there is no Builder to measure, and every statistic the code could produce about an empty
set comes out looking healthy. The adoption census was caught by exactly this and reported a
hundred percent on a runner with no agents on it. So the answer is the words rather than a
figure, and these two tests are what stop a later edit from turning it back into a zero.

`test_platform_work_may_not_be_ranked_above_builder_work`. Prioritising by value is the easiest
claim in the module to make and the hardest to check, because every backlog item has a
justification written by the person who wanted it. The rule bites on the real file: R-18 is
genuine friction that the platform team pays on every change, and it sits last.

Nothing here reads `scorecard/runs.json`. That file is build output, the repository ignores it,
and `tests/test_quality.py` fails the build for a test that reads from an ignored directory.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from golden_path import adoption
from product import flow, roadmap

REPO = Path(__file__).resolve().parent.parent

FEEDBACK = """
version = "1"

[[feedback]]
id = "FB-01"
from = "person"
role = "somebody who had never seen it"
on = "2026-01-01"
said = "It did not say which file."
became = "R-01"
"""

ROADMAP = """
version = "1"
system = "test"

[[item]]
id = "R-01"
title = "Say which file"
state = "shipped"
worth_to = "builder"
driven_by = "feedback:FB-01"
shipped_on = "2026-01-02"
commit = "abc1234"
"""


def written(tmp_path: Path, roadmap_text: str = ROADMAP,
            feedback_text: str = FEEDBACK) -> tuple[Path, Path]:
    one = tmp_path / "roadmap.toml"
    two = tmp_path / "feedback.toml"
    one.write_text(roadmap_text, encoding="utf-8")
    two.write_text(feedback_text, encoding="utf-8")
    return one, two


def item(**fields) -> str:
    body = "\n".join(f'{k} = {json.dumps(v)}' for k, v in fields.items())
    return f"\n[[item]]\n{body}\n"


def run(conclusion: str, authored: str, started: str, finished: str,
        sha: str = "0000000") -> dict:
    return {"conclusion": conclusion, "authored": authored, "started": started,
            "finished": finished, "sha": sha}


@pytest.fixture
def product():
    return roadmap.load()


@pytest.fixture
def census():
    return adoption.census()


# ------------------------------------------------------------ the real files, as committed

def test_the_committed_roadmap_loads(product):
    assert product.items and product.notes


def test_every_open_item_is_ranked_and_the_ranks_are_unique(product):
    ranks = [i.rank for i in product.open]
    assert ranks == sorted(ranks) == list(dict.fromkeys(ranks))


def test_the_roadmap_has_been_driven_by_somebody_outside_this_repository(product):
    """If nothing external ever drove an item, the loop is a plan with a loop's name."""
    closed = [i for i in product.items if i.state in ("shipped", "retired")]
    assert [i for i in closed if i.external]


def test_the_feedback_register_records_both_kinds_of_source(product):
    heard = roadmap.heard_from(product)
    assert heard["from_people"] and heard["from_instruments"]


def test_something_in_the_register_was_declined(product):
    """A register where everything was accepted is a register nobody read critically."""
    assert [n for n in product.notes if not n.acted_on]


# --------------------------------------------------------------- an item says what put it there

def test_an_item_with_no_driver_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="next", worth_to="builder",
                          rank=1, waiting_on="nothing", blocked_by="nothing")
    with pytest.raises(roadmap.RoadmapError, match="nothing that put it there"):
        roadmap.load(*written(tmp_path, text))


def test_an_item_driven_by_something_that_does_not_exist_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="next", worth_to="builder",
                          driven_by="feedback:FB-99", rank=1, waiting_on="nothing",
                          blocked_by="nothing")
    with pytest.raises(roadmap.RoadmapError, match="no feedback recorded as FB-99"):
        roadmap.load(*written(tmp_path, text))


@pytest.mark.parametrize("reference, complaint", [
    ("measure:adoption", ""),
    ("measure:invented", "no measure named invented"),
    ("incident:INC-01", ""),
    ("incident:INC-99", "no incident named INC-99"),
    ("slo:SLO-01", ""),
    ("slo:SLO-99", "no objective named SLO-99"),
    ("feedback:FB-01", ""),
    ("wish:for-a-pony", "not a kind of driver"),
    ("adoption", "has no kind"),
])
def test_every_kind_of_driver_is_resolved_against_the_thing_it_names(reference, complaint):
    why = roadmap.unresolved(reference, {"FB-01"})
    assert complaint in why if complaint else why == ""


# ------------------------------------------------- retiring is not the same as never shipping

def test_retiring_something_that_was_never_shipped_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="retired", worth_to="builder",
                          driven_by="feedback:FB-01", retired_on="2026-02-01",
                          measured_by="Nobody ever used it.")
    with pytest.raises(roadmap.RoadmapError, match="never shipped"):
        roadmap.load(*written(tmp_path, text))


def test_retiring_against_nothing_that_was_counted_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="retired", worth_to="builder",
                          driven_by="feedback:FB-01", shipped_on="2026-01-01",
                          retired_on="2026-02-01")
    with pytest.raises(roadmap.RoadmapError, match="against nothing that was counted"):
        roadmap.load(*written(tmp_path, text))


def test_a_cancelled_item_that_was_shipped_is_a_retirement(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="cancelled", worth_to="builder",
                          driven_by="feedback:FB-01", shipped_on="2026-01-01",
                          cancelled_because="We changed our minds.")
    with pytest.raises(roadmap.RoadmapError, match="It was retired"):
        roadmap.load(*written(tmp_path, text))


def test_the_one_real_retirement_names_what_measured_it(product):
    retired = product.in_state("retired")
    assert retired and all(r.measured_by and r.shipped_on for r in retired)


# ---------------------------------------------------------------- value is who receives it

def test_platform_work_may_not_be_ranked_above_builder_work(tmp_path):
    text = ROADMAP + item(id="R-02", title="Our own comfort", state="next", worth_to="platform",
                          driven_by="feedback:FB-01", rank=1, waiting_on="nothing",
                          blocked_by="nothing") + \
        item(id="R-03", title="Their problem", state="next", worth_to="builder",
             driven_by="feedback:FB-01", rank=2, waiting_on="nothing", blocked_by="nothing")
    with pytest.raises(roadmap.RoadmapError, match="worth only to the platform team"):
        roadmap.load(*written(tmp_path, text))


def test_platform_work_ranked_last_is_fine(tmp_path):
    text = ROADMAP + item(id="R-02", title="Their problem", state="next", worth_to="builder",
                          driven_by="feedback:FB-01", rank=1, waiting_on="nothing",
                          blocked_by="nothing") + \
        item(id="R-03", title="Our own comfort", state="next", worth_to="platform",
             driven_by="feedback:FB-01", rank=2, waiting_on="nothing", blocked_by="nothing")
    assert len(roadmap.load(*written(tmp_path, text)).open) == 2


def test_the_committed_roadmap_keeps_its_own_convenience_last(product):
    """The rule costing something, which is the only state in which it is worth having."""
    platform = [i for i in product.open if i.worth_to == "platform"]
    assert platform and all(i.rank == len(product.open) for i in platform)


@pytest.mark.parametrize("worth", ["", "important", "me"])
def test_an_item_worth_to_nobody_nameable_does_not_load(tmp_path, worth):
    text = ROADMAP + item(id="R-02", title="A thing", state="next", worth_to=worth,
                          driven_by="feedback:FB-01", rank=1, waiting_on="nothing",
                          blocked_by="nothing")
    with pytest.raises(roadmap.RoadmapError, match="worth_to is"):
        roadmap.load(*written(tmp_path, text))


# ------------------------------------------------------------------- the open items are a queue

def test_an_open_item_with_no_rank_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="next", worth_to="builder",
                          driven_by="feedback:FB-01", waiting_on="nothing",
                          blocked_by="nothing")
    with pytest.raises(roadmap.RoadmapError, match="unranked"):
        roadmap.load(*written(tmp_path, text))


def test_two_open_items_may_not_share_a_rank(tmp_path):
    text = ROADMAP + item(id="R-02", title="One", state="next", worth_to="builder",
                          driven_by="feedback:FB-01", rank=1, waiting_on="nothing",
                          blocked_by="nothing") + \
        item(id="R-03", title="Two", state="next", worth_to="builder",
             driven_by="feedback:FB-01", rank=1, waiting_on="nothing", blocked_by="nothing")
    with pytest.raises(roadmap.RoadmapError, match="share a rank"):
        roadmap.load(*written(tmp_path, text))


def test_an_open_item_that_does_not_say_who_it_waits_on_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="next", worth_to="builder",
                          driven_by="feedback:FB-01", rank=1, blocked_by="nothing")
    with pytest.raises(roadmap.RoadmapError, match="what it waits on"):
        roadmap.load(*written(tmp_path, text))


def test_an_open_item_blocked_by_something_unnameable_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="next", worth_to="builder",
                          driven_by="feedback:FB-01", rank=1, waiting_on="time",
                          blocked_by="the weather")
    with pytest.raises(roadmap.RoadmapError, match="blocked_by is"):
        roadmap.load(*written(tmp_path, text))


def test_a_shipped_item_with_no_commit_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="shipped", worth_to="builder",
                          driven_by="feedback:FB-01", shipped_on="2026-01-01")
    with pytest.raises(roadmap.RoadmapError, match="names no date and commit"):
        roadmap.load(*written(tmp_path, text))


def test_the_same_item_twice_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-01", title="Again", state="shipped", worth_to="builder",
                          driven_by="feedback:FB-01", shipped_on="2026-01-01", commit="abc1234")
    with pytest.raises(roadmap.RoadmapError, match="appears twice"):
        roadmap.load(*written(tmp_path, text))


# -------------------------------------------------------------- feedback has a disposition

def test_feedback_that_neither_became_an_item_nor_was_declined_does_not_load(tmp_path):
    text = FEEDBACK + """
[[feedback]]
id = "FB-02"
from = "person"
role = "somebody"
on = "2026-01-01"
said = "It is slow."
"""
    with pytest.raises(roadmap.RoadmapError, match="either name the roadmap item"):
        roadmap.load(*written(tmp_path, ROADMAP, text))


def test_feedback_that_was_both_acted_on_and_declined_does_not_load(tmp_path):
    text = FEEDBACK.replace('became = "R-01"',
                            'became = "R-01"\ndeclined_because = "We did not want to."')
    with pytest.raises(roadmap.RoadmapError, match="and not both"):
        roadmap.load(*written(tmp_path, ROADMAP, text))


def test_feedback_pointing_at_an_item_that_does_not_exist_does_not_load(tmp_path):
    text = FEEDBACK.replace('became = "R-01"', 'became = "R-99"')
    with pytest.raises(roadmap.RoadmapError, match="not on the roadmap"):
        roadmap.load(*written(tmp_path, ROADMAP, text))


@pytest.mark.parametrize("source", ["", "somebody", "a hunch"])
def test_feedback_from_a_source_that_is_neither_a_person_nor_an_instrument(tmp_path, source):
    text = FEEDBACK.replace('from = "person"', f'from = "{source}"')
    with pytest.raises(roadmap.RoadmapError, match="from is"):
        roadmap.load(*written(tmp_path, ROADMAP, text))


def test_the_same_feedback_twice_does_not_load(tmp_path):
    again = FEEDBACK.split("[[feedback]]", 1)[1]
    with pytest.raises(roadmap.RoadmapError, match="recorded twice"):
        roadmap.load(*written(tmp_path, ROADMAP, FEEDBACK + "[[feedback]]" + again))


def test_feedback_with_nothing_said_does_not_load(tmp_path):
    text = FEEDBACK.replace('said = "It did not say which file."', 'said = ""')
    with pytest.raises(roadmap.RoadmapError, match="records no said"):
        roadmap.load(*written(tmp_path, ROADMAP, text))


# --------------------------------------------------------- the wait that is not a number

def test_the_builder_wait_is_never_reported_as_a_number(product, census):
    """There is no Builder, so every wait this could compute is an empty set reading well."""
    measured = flow.measure([], product, census)
    assert measured.builder_wait is None


def test_the_flow_document_says_not_measurable_where_the_wait_would_be(product, census):
    document = flow.render(flow.measure([], product, census))
    assert f"How long a Builder waits: {flow.NOT_MEASURABLE}" in document
    assert "How long a Builder waits: 0" not in document


def test_a_population_of_one_host_is_not_a_population(product, census):
    assert flow.measure([], product, census).builders is None


def test_an_inventory_gives_the_flow_a_population(tmp_path, product):
    inventory = tmp_path / "agents.txt"
    inventory.write_text("one\ntwo\n", encoding="utf-8")
    counted = adoption.census(inventory=inventory)
    assert flow.measure([], product, counted).builders is not None


# ------------------------------------------------------------- the platform team's own cycle

def test_the_build_s_share_of_the_cycle_is_computed_from_both_clocks(product, census):
    runs = [run("success", "2026-01-01T10:00:00Z", "2026-01-01T10:08:00Z",
                "2026-01-01T10:10:00Z")]
    measured = flow.measure(runs, product, census)
    assert measured.lead_minutes == 10
    assert measured.pipeline_minutes == 2
    assert measured.pipeline_share == pytest.approx(0.2)
    assert measured.constraint == "the person writing the change"


def test_a_cycle_that_is_mostly_the_build_names_the_build_as_the_constraint(product, census):
    runs = [run("success", "2026-01-01T10:00:00Z", "2026-01-01T10:01:00Z",
                "2026-01-01T10:10:00Z")]
    assert flow.measure(runs, product, census).constraint == "the build itself"


def test_a_run_whose_commit_git_could_not_date_is_dropped_rather_than_guessed(product, census):
    runs = [run("success", "commit not in this clone", "2026-01-01T10:00:00Z",
                "2026-01-01T10:10:00Z")]
    assert flow.measure(runs, product, census).changes == ()


def test_a_red_run_is_not_a_change_that_cleared_every_gate(product, census):
    runs = [run("failure", "2026-01-01T10:00:00Z", "2026-01-01T10:01:00Z",
                "2026-01-01T10:10:00Z")]
    assert flow.measure(runs, product, census).changes == ()


def test_with_no_history_the_cycle_reports_nothing_rather_than_zero(product, census):
    measured = flow.measure([], product, census)
    assert measured.lead_minutes is None and measured.pipeline_share is None
    assert measured.constraint == "not enough history to say"


def test_changes_written_before_the_previous_one_went_green_are_in_flight_together():
    found = flow.changes([
        run("success", "2026-01-01T10:00:00Z", "2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z"),
        run("success", "2026-01-01T10:30:00Z", "2026-01-01T10:30:00Z", "2026-01-01T11:30:00Z"),
    ])
    assert flow.in_flight(found) == 2


def test_the_queue_is_split_by_who_is_being_waited_on(product, census):
    measured = flow.measure([], product, census)
    assert len(measured.blocked_here) + len(measured.blocked_elsewhere) + \
        len(measured.unblocked) == len(product.open)


def test_the_platform_team_is_not_currently_the_queue(product, census):
    """Reported as a baseline rather than as a result. It is a queue with one person in it."""
    measured = flow.measure([], product, census)
    assert not measured.the_team_is_the_queue
    assert "queue with one person in it" in flow.render(measured)


# ------------------------------------------------------------------------- the commands

def test_the_roadmap_document_prints_when_nothing_is_asked_for(capsys):
    assert roadmap.main([]) == 0
    assert "# The roadmap" in capsys.readouterr().out


def test_the_flow_document_prints_when_nothing_is_asked_for(capsys):
    assert flow.main([]) == 0
    assert "The platform team's own flow" in capsys.readouterr().out


def test_the_roadmap_writes_a_document_and_its_data(tmp_path):
    out, data = tmp_path / "roadmap.md", tmp_path / "roadmap.json"
    assert roadmap.main(["--out", str(out), "--json", str(data)]) == 0
    assert "## Next, in order" in out.read_text(encoding="utf-8")
    assert json.loads(data.read_text(encoding="utf-8"))["open"]


def test_the_flow_writes_a_document_and_its_data(tmp_path):
    out, data = tmp_path / "flow.md", tmp_path / "flow.json"
    assert flow.main(["--out", str(out), "--json", str(data)]) == 0
    assert json.loads(data.read_text(encoding="utf-8"))["builder_wait"] == flow.NOT_MEASURABLE


def test_a_roadmap_that_does_not_describe_the_repository_fails_the_build(tmp_path, capsys):
    one, two = written(tmp_path, ROADMAP.replace("feedback:FB-01", "feedback:FB-99"))
    assert roadmap.main(["--roadmap", str(one), "--feedback", str(two)]) == 1
    assert "does not describe this repository" in capsys.readouterr().err


def test_a_missing_roadmap_is_a_load_failure(tmp_path):
    with pytest.raises(roadmap.RoadmapError, match="no roadmap at"):
        roadmap.load(tmp_path / "nothing.toml", tmp_path / "nothing-either.toml")


def test_a_roadmap_that_does_not_parse_is_a_load_failure(tmp_path):
    with pytest.raises(roadmap.RoadmapError, match="does not parse"):
        roadmap.load(*written(tmp_path, "[[item]\nid = "))


def test_the_flow_reads_a_run_history_from_a_file(tmp_path, capsys):
    runs = tmp_path / "runs.json"
    runs.write_text(json.dumps([run("success", "2026-01-01T10:00:00Z", "2026-01-01T10:01:00Z",
                                    "2026-01-01T10:10:00Z")]), encoding="utf-8")
    assert flow.main(["--runs", str(runs)]) == 0
    assert "the build itself" in capsys.readouterr().out


def test_a_roadmap_the_flow_cannot_load_fails_the_build(tmp_path, capsys):
    one, two = written(tmp_path, ROADMAP.replace("feedback:FB-01", "feedback:FB-99"))
    assert flow.main(["--roadmap", str(one), "--feedback", str(two)]) == 1
    assert "does not describe this repository" in capsys.readouterr().err


# ------------------------------------------------------- the shapes the committed file is not
#
# Every state's required fields, and both render branches the real roadmap does not reach. A
# document that has never printed its empty case prints it for the first time on the day it is
# true, which is the day somebody is reading it for a reason.

def test_an_item_with_no_id_does_not_load(tmp_path):
    text = ROADMAP + "\n[[item]]\ntitle = \"Nameless\"\n"
    with pytest.raises(roadmap.RoadmapError, match="an item with no id"):
        roadmap.load(*written(tmp_path, text))


def test_an_item_with_no_title_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="  ", state="next", worth_to="builder",
                          driven_by="feedback:FB-01", rank=1, waiting_on="x",
                          blocked_by="nothing")
    with pytest.raises(roadmap.RoadmapError, match="has no title"):
        roadmap.load(*written(tmp_path, text))


def test_an_item_in_a_state_the_loader_does_not_know_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="thinking about it",
                          worth_to="builder", driven_by="feedback:FB-01")
    with pytest.raises(roadmap.RoadmapError, match="state is"):
        roadmap.load(*written(tmp_path, text))


def test_a_retirement_with_no_date_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="retired", worth_to="builder",
                          driven_by="feedback:FB-01", shipped_on="2026-01-01",
                          measured_by="Counted.")
    with pytest.raises(roadmap.RoadmapError, match="retired and names no date"):
        roadmap.load(*written(tmp_path, text))


def test_a_cancellation_with_no_reason_does_not_load(tmp_path):
    text = ROADMAP + item(id="R-02", title="A thing", state="cancelled", worth_to="builder",
                          driven_by="feedback:FB-01")
    with pytest.raises(roadmap.RoadmapError, match="says nothing about why"):
        roadmap.load(*written(tmp_path, text))


def test_a_feedback_entry_with_no_id_does_not_load(tmp_path):
    text = FEEDBACK + "\n[[feedback]]\nfrom = \"person\"\nrole = \"x\"\nsaid = \"y\"\n"
    with pytest.raises(roadmap.RoadmapError, match="a feedback entry with no id"):
        roadmap.load(*written(tmp_path, ROADMAP, text))


def test_an_item_can_be_looked_up_by_id(product):
    assert product["R-01"].id == "R-01"
    with pytest.raises(KeyError):
        product["R-00"]


def test_a_roadmap_with_no_retirement_says_so_rather_than_leaving_a_gap(tmp_path):
    document = roadmap.render(roadmap.load(*written(tmp_path)))
    assert "a platform that has retired nothing" in document


def test_a_register_where_nothing_was_declined_says_to_be_suspicious_of_that(tmp_path):
    document = roadmap.render(roadmap.load(*written(tmp_path)))
    assert "worth being suspicious of" in document


def test_a_roadmap_blocked_by_the_platform_team_says_to_invest_in_self_service(tmp_path, census):
    text = ROADMAP + item(id="R-02", title="A thing", state="next", worth_to="builder",
                          driven_by="feedback:FB-01", rank=1, waiting_on="us",
                          blocked_by="platform")
    product = roadmap.load(*written(tmp_path, text))
    document = flow.render(flow.measure([], product, census))
    assert "invest in self service" in document
