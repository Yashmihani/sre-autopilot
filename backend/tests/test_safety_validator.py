import pytest

from app.safety.catalog import CATALOG, MAX_STEPS
from app.safety.validator import PlanContext, check_step, validate_plan
from app.simulation.model import ACTIONS


def ctx(**kw):
    base = dict(service="order-service", managed=True, container_name="sre-order-service",
                incident_status="open", category="high_cpu", service_down=False, seconds_since_action={})
    return PlanContext(**{**base, **kw})


def test_catalog_matches_the_system_wide_action_list():
    assert set(CATALOG) == set(ACTIONS)


def test_catalog_risk_rules():
    for spec in CATALOG.values():
        if spec.id.startswith("restart"):
            assert spec.requires_approval and spec.risk == "high"
        if spec.read_only:
            assert not spec.requires_approval and spec.cooldown_seconds == 0


@pytest.mark.parametrize("bad", ["rm_rf", "exec", "restart_container; id", "RESTART_CONTAINER", "", "docker_stop"])
def test_unknown_actions_are_rejected(bad):
    assert check_step(bad, ctx(service_down=True)) is not None
    steps, rejections = validate_plan([(bad, "x")], ctx())
    assert steps == [] and len(rejections) == 1


def test_target_must_be_a_managed_matching_container():
    assert check_step("clear_test_cache", ctx(managed=False))
    assert check_step("clear_test_cache", ctx(container_name="sre-postgres"))
    assert check_step("clear_test_cache", ctx(container_name=None))
    assert check_step("clear_test_cache", ctx()) is None


def test_resolved_incident_blocks_everything():
    assert check_step("collect_diagnostics", ctx(incident_status="resolved"))


def test_container_restart_only_when_down_and_nothing_else_then():
    assert check_step("restart_container", ctx())  # service is up
    assert check_step("restart_container", ctx(service_down=True)) is None
    for action in CATALOG:
        if action != "restart_container":
            assert check_step(action, ctx(service_down=True))


def test_cooldown():
    assert "cooldown" in check_step("restart_simulated_service", ctx(seconds_since_action={"restart_simulated_service": 30}))
    assert check_step("restart_simulated_service", ctx(seconds_since_action={"restart_simulated_service": 500})) is None
    assert check_step("collect_diagnostics", ctx(seconds_since_action={"collect_diagnostics": 0})) is None


def test_ordering_dedupe_and_step_cap():
    proposed = [("restart_simulated_service", "r"), ("collect_diagnostics", "c"), ("collect_diagnostics", "again"),
                ("clear_test_cache", "k"), ("trigger_health_check", "h"), ("retry_db_connection", "extra")]
    steps, rejections = validate_plan(proposed, ctx())
    assert [s.action for s in steps] == [
        "collect_diagnostics", "trigger_health_check", "clear_test_cache", "restart_simulated_service"]
    assert len(steps) == MAX_STEPS
    reasons = {r.reason.split(":")[0] for r in rejections}
    assert any("duplicate" in r for r in reasons) and any("limited" in r for r in reasons)


def test_step_json_shape():
    steps, _ = validate_plan([("restart_simulated_service", "r" * 500)], ctx())
    data = steps[0].to_json(0)
    assert data["requires_approval"] is True and data["risk"] == "high" and len(data["rationale"]) == 300
    assert data["target"] == "order-service" and data["index"] == 0