from app.ai.gateway import AIGateway
from app.config import Settings
from app.evaluation.metrics import CleanResult, TrialResult, per_scenario, summarize, summarize_clean
from app.evaluation.runner import Evaluator


def trial(**kw):
    base = dict(mode="m", scenario="high_cpu", service="order-service", seed=1, detected=True, mttd_s=30.0,
                monitor_category="high_cpu", triage_category="high_cpu", triage_used_fallback=True,
                triage_latency_ms=10, mitigation_latency_ms=5, recovered=True, mttr_s=40.0)
    return TrialResult(**{**base, **kw})


def test_summary_math():
    ts = [trial(), trial(triage_category="unknown", recovered=False, mttr_s=None, mttd_s=50.0),
          trial(detected=False, mttd_s=None)]
    s = summarize(ts)
    assert s["detection_rate"] == 0.667 and s["root_cause_accuracy"] == 0.5
    assert s["recovery_success_rate"] == 0.5 and s["mean_mttd_s"] == 40.0
    assert s["mean_mttr_s"] == 40.0 and s["mean_ai_latency_ms"] == 15.0
    assert s["mean_mttr_incl_ai_s"] == 40.02 or s["mean_mttr_incl_ai_s"] == 40.01
    assert s["llm_output_used_rate"] == 0.0


def test_empty_inputs_are_none_not_zero():
    s = summarize([])
    assert s["detection_rate"] is None and s["mean_mttd_s"] is None
    assert summarize_clean([])["false_incidents_per_1000_service_ticks"] is None


def test_clean_and_per_scenario():
    c = summarize_clean([CleanResult(1, 30, 150, 0), CleanResult(2, 30, 150, 1)])
    assert c["false_positive_trial_rate"] == 0.5 and c["false_incidents_per_1000_service_ticks"] == 3.33
    assert per_scenario([trial(), trial(recovered=False)])["high_cpu"]["recovered"] == 1


async def test_baseline_pipeline_trials(factory):
    ev = Evaluator(factory, AIGateway(None, provider="fallback"), mode="baseline", settings=Settings(_env_file=None))
    for scenario in ("db_connection_timeout", "high_cpu", "container_crash"):
        r = await ev.run_fault_trial(scenario, seed=11)
        assert r.error is None, r.error
        assert r.detected and r.mttd_s is not None and r.mttd_s > 0, scenario
        assert r.triage_category == scenario and r.triage_used_fallback is True, scenario
        assert r.recovered and r.mttr_s >= r.mttd_s and r.final_status == "resolved", scenario
        assert r.collateral_incidents == 0


async def test_clean_trial_has_no_false_incident(factory):
    ev = Evaluator(factory, AIGateway(None, provider="fallback"), mode="clean", settings=Settings(_env_file=None))
    c = await ev.run_clean_trial(seed=3, ticks=20)
    assert c.incidents == 0 and c.service_ticks == 100