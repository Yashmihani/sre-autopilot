from app.safety.catalog import MAX_STEPS
from app.safety.floor import apply_playbook_floor
from tests.test_ai_fallback import PLAYBOOK  # noqa: F401  (ensures the playbook module is importable)
from tests.test_orchestrator import FakeClient, build, detect, proposal, snapshot
from tests.test_orchestrator import triage as make_triage
from app.ai.gateway import AIGateway


def test_missing_escalation_step_is_appended_and_labelled():
    plan, added = apply_playbook_floor("high_cpu", [("clear_test_cache", "model idea")])
    assert added == ["restart_simulated_service"]
    assert plan[0] == ("clear_test_cache", "model idea")
    assert plan[-1][0] == "restart_simulated_service" and plan[-1][1].startswith("[playbook floor]")


def test_plan_that_already_has_the_step_is_untouched():
    original = [("collect_diagnostics", ""), ("restart_simulated_service", "x")]
    plan, added = apply_playbook_floor("high_cpu", original)
    assert plan == original and added == []


def test_categories_without_a_disruptive_floor_are_untouched():
    for category in ("unknown", "elevated_error_rate", "high_latency", "not_a_category"):
        plan, added = apply_playbook_floor(category, [("trigger_health_check", "")])
        assert plan == [("trigger_health_check", "")] and added == []


def test_step_cap_leaves_room_for_the_floor():
    proposed = [("collect_diagnostics", ""), ("trigger_health_check", ""), ("clear_test_cache", ""),
                ("retry_db_connection", "")]
    plan, added = apply_playbook_floor("high_cpu", proposed)
    assert len(plan) == MAX_STEPS and plan[-1][0] == "restart_simulated_service" and added


def test_crash_and_db_floors():
    assert apply_playbook_floor("container_crash", [("trigger_health_check", "")])[1] == ["restart_container"]
    assert apply_playbook_floor("db_connection_timeout", [("retry_db_connection", "")])[1] == [
        "restart_simulated_service"]


async def test_llm_plan_without_a_restart_still_gets_a_recovery_path(factory):
    gateway = AIGateway(FakeClient(make_triage(category="high_cpu"), proposal("clear_test_cache")))
    env = build(factory, gateway)
    inc = await detect(env, "order-service", "high_cpu")
    st = await snapshot(factory, inc.id)
    steps = st.plans[0].steps
    assert [s["action"] for s in steps] == ["clear_test_cache", "restart_simulated_service"]
    assert steps[-1]["rationale"].startswith("[playbook floor]")
    assert "Playbook floor added" in st.plans[0].rationale
    assert st.incident.status == "awaiting_approval"   # the added step still needs a human
    assert not st.execs["mitigation"].used_fallback