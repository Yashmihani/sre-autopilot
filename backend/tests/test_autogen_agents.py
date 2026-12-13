import pytest
from autogen_core.models import SystemMessage, UserMessage

from app.agents import autogen_agents
from app.agents.autogen_agents import AutoGenMitigationAgent, AutoGenTriageAgent
from app.agents.factory import build_agents
from app.agents.mitigation import MitigationAgent
from app.agents.orchestrator import Orchestrator
from app.agents.triage import TriageAgent
from app.ai.autogen_client import GatewayChatClient
from app.ai.fallback import triage_fallback
from app.ai.gateway import AIGateway
from app.ai.schemas import TriageReport
from tests.test_ai_fallback import bundle_for
from tests.test_orchestrator import FakeClient, build, detect, proposal, snapshot
from tests.test_orchestrator import triage as make_triage


def fallback_gateway():
    return AIGateway(None, provider="fallback")


async def test_client_implements_the_interface_and_returns_structured_json():
    bundle = bundle_for("high_cpu")
    client = GatewayChatClient(fallback_gateway(), TriageReport, lambda: triage_fallback(bundle))
    res = await client.create([SystemMessage(content="sys"), UserMessage(content="hello", source="user")])
    assert res.finish_reason == "stop" and TriageReport.model_validate_json(res.content).category == "high_cpu"
    assert client.last.used_fallback and client.calls == 1
    assert client.model_info["structured_output"] is True and client.model_info["function_calling"] is False
    assert client.total_usage().completion_tokens > 0
    assert client.count_tokens([UserMessage(content="x" * 400, source="user")]) == 100
    assert client.remaining_tokens([UserMessage(content="x" * 400, source="user")]) == 4096 - 100


async def test_client_stream_yields_a_final_create_result():
    bundle = bundle_for("high_cpu")
    client = GatewayChatClient(fallback_gateway(), TriageReport, lambda: triage_fallback(bundle))
    chunks = [c async for c in client.create_stream([UserMessage(content="hi", source="user")])]
    assert len(chunks) == 1 and TriageReport.model_validate_json(chunks[0].content)


async def test_autogen_triage_matches_the_direct_agent_on_the_fallback_path():
    gw = fallback_gateway()
    bundle = bundle_for("db_connection_timeout", "database-service")
    agent = AutoGenTriageAgent(gw)
    res = await agent.investigate(bundle)
    direct = await TriageAgent(gw).investigate(bundle)
    assert agent.last_engine == "autogen"
    assert res.output == direct.output and res.used_fallback and res.fallback_reason == "llm_disabled"


async def test_autogen_agents_use_the_llm_when_it_is_grounded():
    gw = AIGateway(FakeClient(make_triage(), proposal("retry_db_connection")))
    bundle = bundle_for("db_connection_timeout", "database-service")
    t = AutoGenTriageAgent(gw)
    res = await t.investigate(bundle)
    assert t.last_engine == "autogen" and not res.used_fallback and res.model == "fake-model"
    m = AutoGenMitigationAgent(gw)
    plan = await m.propose(res.output, bundle)
    assert m.last_engine == "autogen" and not plan.used_fallback
    assert [a.action for a in plan.output.actions] == ["retry_db_connection"]


async def test_ungrounded_llm_triage_still_falls_back_through_autogen():
    gw = AIGateway(FakeClient(make_triage(evidence_ids=("L999",)), proposal("retry_db_connection")))
    res = await AutoGenTriageAgent(gw).investigate(bundle_for("db_connection_timeout", "database-service"))
    assert res.used_fallback and res.fallback_reason.startswith("failed_validation")


async def test_autogen_mitigation_fallback_playbook():
    gw = fallback_gateway()
    bundle = bundle_for("db_connection_timeout", "database-service")
    plan = await AutoGenMitigationAgent(gw).propose(triage_fallback(bundle), bundle)
    assert "retry_db_connection" in [a.action for a in plan.output.actions]


async def test_unexpected_autogen_failure_falls_back_to_the_direct_agent(monkeypatch):
    async def broken(**kwargs):
        raise RuntimeError("autogen exploded")

    monkeypatch.setattr(autogen_agents, "run_structured_agent", broken)
    agent = AutoGenTriageAgent(fallback_gateway())
    res = await agent.investigate(bundle_for("high_cpu"))
    assert agent.last_engine == "direct" and res.output.category == "high_cpu"


def test_factory_selects_the_engine():
    gw = fallback_gateway()
    t, m = build_agents(gw, "autogen")
    assert isinstance(t, AutoGenTriageAgent) and isinstance(m, AutoGenMitigationAgent)
    t, m = build_agents(gw, "direct")
    assert isinstance(t, TriageAgent) and isinstance(m, MitigationAgent)


async def test_orchestrator_runs_the_whole_pipeline_on_autogen_agents(factory):
    env = build(factory)
    gw = env.gateway
    triage_agent, mitigation_agent = AutoGenTriageAgent(gw), AutoGenMitigationAgent(gw)
    orch = Orchestrator(env.adapter, factory, gw, env.runner, triage=triage_agent, mitigation=mitigation_agent)
    env.monitor.incident_listeners[:] = [orch.on_incident]
    inc = await detect(env, "database-service", "db_connection_timeout")
    st = await snapshot(factory, inc.id)
    assert triage_agent.last_engine == "autogen" and mitigation_agent.last_engine == "autogen"
    assert st.incident.status == "resolved" and st.actions == ["collect_diagnostics", "retry_db_connection"]
    assert st.execs["triage"].output["result"]["category"] == "db_connection_timeout"