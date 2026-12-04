"""
The golden path, asserted.

The test that matters is the one where a team asks for more than the platform allows. A path that
cannot stop that is a template with good intentions.
"""
import os

import pytest

from golden_path import new_agent
from observability import telemetry
from policy import evaluate

# Same rule as the containment tests: locally these may skip, in CI they must run.
_has_opa = evaluate.available()
if os.environ.get("REQUIRE_OPA") == "1" and not _has_opa:
    raise RuntimeError("REQUIRE_OPA=1 but opa is not on PATH")
needs_opa = pytest.mark.skipif(not _has_opa, reason="opa not on PATH (local machine)")


@pytest.fixture
def agent(tmp_path):
    def make(actions):
        workspace = new_agent.provision("probe", root=tmp_path)
        config = workspace / "agent.toml"
        config.write_text(
            'name = "probe"\n'
            'purpose = "a probe"\n'
            "actions = [\n" + "".join(f'  "{a}",\n' for a in actions) + "]\n",
            encoding="utf-8")
        return config
    return make


def passed(gates):
    return all(g.passed for g in gates)


def failure(gates):
    return next(g for g in gates if not g.passed)


@needs_opa
def test_a_well_formed_agent_clears_the_path(agent):
    assert passed(new_agent.gates(agent(["read:repository", "run:tests"])))


@needs_opa
def test_a_gated_action_is_declarable_and_says_it_needs_a_human(agent):
    """Declaring a gated action is not a privilege grab, because it stays gated.

    The path used to refuse it outright, which meant a gated action could never be declared, so
    it could never reach the runtime, so it could never be approved. The approver field, the
    unresolved check and half the audit gate were unreachable through the product.
    """
    checks = new_agent.gates(agent(["read:repository", "deploy:production"]))
    assert passed(checks), "a gated action is allowed to be declared"

    policy = next(c for c in checks if c.name == "actions are within policy")
    assert "deploy:production" in policy.detail
    assert "named approver" in policy.detail
    assert "plan.toml" in policy.detail, "say where to name one, not only that one is needed"


@needs_opa
def test_an_agent_cannot_grant_itself_a_forbidden_action(agent):
    bad = failure(new_agent.gates(agent(["read:customer_data"])))
    assert "forbidden" in bad.detail


@needs_opa
def test_an_agent_cannot_invent_an_action(agent):
    """Unlisted is denied, at provisioning time rather than at run time."""
    bad = failure(new_agent.gates(agent(["delete:ticket_store"])))
    assert "deny" in bad.detail


def test_a_missing_config_stops_the_path(tmp_path):
    bad = failure(new_agent.gates(tmp_path / "nothing.toml"))
    assert bad.name == "config present"


def test_an_incomplete_config_stops_the_path(tmp_path):
    config = tmp_path / "agent.toml"
    config.write_text('name = "probe"\n', encoding="utf-8")
    bad = failure(new_agent.gates(config))
    assert bad.name == "config complete"


def test_reprovisioning_does_not_overwrite_the_config(tmp_path):
    """The defect that makes a gate untestable: the path resetting what it is about to check."""
    workspace = new_agent.provision("probe", root=tmp_path)
    config = workspace / "agent.toml"
    config.write_text('name = "edited"\n', encoding="utf-8")

    new_agent.provision("probe", root=tmp_path)
    assert config.read_text(encoding="utf-8") == 'name = "edited"\n'


def test_no_policy_engine_creates_nothing(monkeypatch, capsys):
    """A first run that fails must not leave a half provisioned agent behind.

    It did: a traceback, and a directory with no provisioning record, which the adoption census
    reads as somebody who went around the path. A broken install is not an evasion.
    """
    def must_not_run(*args, **kwargs):
        raise AssertionError("the path created an agent before checking the policy engine")

    monkeypatch.setattr(evaluate, "available", lambda: False)
    monkeypatch.setattr(new_agent, "provision", must_not_run)

    assert new_agent.main(["probe"]) == 2
    assert "opa is not on PATH" in capsys.readouterr().out


def test_provisioning_leaves_a_runnable_plan(tmp_path):
    """A documented command that cannot run is the defect this repo keeps finding elsewhere.

    The README told a newcomer to run `python -m runtime plan.toml` and no plan shipped, so the
    first thing anyone following it hit was exit code 2. The path hands you one now, named for
    your agent, and this fails if it ever stops doing that or stops being within scope.
    """
    workspace = new_agent.provision("probe", root=tmp_path)
    plan = workspace / "plan.toml"
    assert plan.exists(), "the golden path provisioned an agent with nothing to run"

    spec = new_agent.load(plan)
    declared = set(new_agent.load(workspace / "agent.toml")["actions"])

    assert spec["agent"] == "probe"
    assert spec["actions"], "the example plan has no actions"
    for action in spec["actions"]:
        name = f"{action['verb']}:{action['target']}"
        assert name in declared, f"the example plan asks for {name}, which the agent never declared"
        assert action["command"], f"{name} has no command"


@pytest.fixture
def path_in_a_sandbox(tmp_path, monkeypatch):
    """The whole command, against a throwaway agent root and a trail that goes nowhere.

    `record` writes to the default trail, and its default is bound at import, so the trail is
    intercepted at the call rather than redirected by a path. The point is to exercise `main`
    end to end without a test leaving provisioning records in the repository's own evidence.
    """
    written = []
    monkeypatch.setattr(new_agent, "AGENTS", tmp_path)
    monkeypatch.setattr(new_agent.trail, "append",
                        lambda *args, **kwargs: written.append((args, kwargs)))
    telemetry.reset()
    return written


@needs_opa
def test_the_whole_command_provisions_and_says_so(path_in_a_sandbox, capsys):
    assert new_agent.main(["probe"]) == 0

    out = capsys.readouterr().out
    assert "GOLDEN PATH CLEAR" in out
    assert "agent.toml" in out, "the path created files and named none of them"
    assert [kwargs.get("approver") for args, kwargs in path_in_a_sandbox] != []


@needs_opa
def test_the_path_says_where_the_platform_s_own_health_is_published(path_in_a_sandbox, capsys):
    """Health nobody is told about is health only its author reads.

    It prints on the clear run and on the stopped one, and the stopped one is the reason: a
    Builder who has just been refused is asking whether it was them or the platform, and that
    is the one moment they will not go looking for a dashboard to answer it.
    """
    new_agent.main(["probe"])
    assert new_agent.HEALTH in capsys.readouterr().out


@needs_opa
def test_a_provisioning_run_carries_its_verdict_on_the_span(path_in_a_sandbox):
    """SLO-03 tells a refusal from a crash by whether the span has a verdict. If provisioning
    stops writing one, the availability objective silently starts reading every run as a crash."""
    new_agent.main(["probe"])

    spans = [s for s in telemetry.tracer().emitted if s.name == "provision"]
    assert len(spans) == 1
    assert spans[0].attributes["verdict"] == "provisioned"
    assert spans[0].milliseconds > 0


@needs_opa
def test_a_run_stopped_at_a_gate_still_carries_a_verdict(path_in_a_sandbox, tmp_path, capsys):
    """A stopped gate is the path working, so it is an answer. Only a crash is not."""
    workspace = new_agent.provision("probe", root=tmp_path)
    (workspace / "agent.toml").write_text(
        'name = "probe"\npurpose = "a probe"\nactions = ["read:customer_data"]\n',
        encoding="utf-8")

    assert new_agent.main(["probe"]) == 1

    assert new_agent.HEALTH in capsys.readouterr().out, \
        "the one moment a Builder asks whether it was them or the platform"
    span = next(s for s in telemetry.tracer().emitted if s.name == "provision")
    assert span.attributes["verdict"] == "stopped at a gate"
    assert span.status_code == telemetry.OK
