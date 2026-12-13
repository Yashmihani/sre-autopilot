import asyncio
import json

import httpx
import pytest

from app.ai.gateway import AIGateway
from app.ai.llm_client import LLMInvalidOutput, LLMResult, LLMUnavailable, OllamaClient
from app.ai.schemas import Hypothesis, TriageReport

REPORT = TriageReport(
    category="high_cpu", severity="high", summary="CPU saturation on order-service",
    hypotheses=[Hypothesis(cause="Hot handler", confidence=0.7, evidence_ids=["M1"])],
)
VALID = REPORT.model_dump_json()


def reply(content):
    return httpx.Response(200, json={"message": {"role": "assistant", "content": content}, "eval_count": 42})


def make_client(handler, timeout=5.0):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OllamaClient(base_url="http://ollama:11434", model="m", timeout_seconds=timeout,
                        num_ctx=2048, keep_alive="1m", client=http)


async def test_success_sends_schema_and_deterministic_options():
    seen = {}

    def handler(request):
        seen["url"], seen["body"] = str(request.url), json.loads(request.content)
        return reply(VALID)

    res = await make_client(handler).generate(TriageReport, "sys", "user")
    assert res.output == REPORT and res.attempts == 1 and res.tokens == 42
    body = seen["body"]
    assert seen["url"].endswith("/api/chat") and body["stream"] is False
    assert body["format"] == TriageReport.model_json_schema()
    assert body["options"]["temperature"] == 0 and body["options"]["num_ctx"] == 2048
    assert body["messages"][0]["role"] == "system"


async def test_invalid_output_is_retried_once_with_a_repair_message():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return reply("not json" if len(calls) == 1 else VALID)

    res = await make_client(handler).generate(TriageReport, "s", "u")
    assert res.attempts == 2 and len(calls[1]["messages"]) == 4


async def test_invalid_twice_raises():
    with pytest.raises(LLMInvalidOutput):
        await make_client(lambda r: reply('{"category": "nope"}')).generate(TriageReport, "s", "u")


async def test_unreachable_and_http_errors_are_unavailable():
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(LLMUnavailable):
        await make_client(down).generate(TriageReport, "s", "u")
    with pytest.raises(LLMUnavailable, match="404"):
        await make_client(lambda r: httpx.Response(404, json={"error": "model not found"})).generate(TriageReport, "s", "u")


async def test_timeout_is_enforced():
    async def slow(request):
        await asyncio.sleep(5)
        return reply(VALID)

    with pytest.raises(LLMUnavailable, match="timed out"):
        await make_client(slow, timeout=0.2).generate(TriageReport, "s", "u")


async def test_single_flight_never_overlaps_calls():
    active = peak = 0

    async def handler(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.05)
        active -= 1
        return reply(VALID)

    client = make_client(handler)
    await asyncio.gather(*(client.generate(TriageReport, "s", "u") for _ in range(3)))
    assert peak == 1


async def test_status_reports_reachability_and_installed_model():
    def handler(request):
        return httpx.Response(200, json={"models": [{"name": "m:latest"}]})

    assert await make_client(handler).status() == {"reachable": True, "model": "m", "model_installed": True}

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    assert (await make_client(down).status())["reachable"] is False


# ---------------- gateway ----------------

class FakeClient:
    model = "fake-model"

    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    async def generate(self, schema, system, user, *, max_tokens=700):
        self.calls += 1
        outcome = self.outcomes[min(self.calls - 1, len(self.outcomes) - 1)]
        if isinstance(outcome, Exception):
            raise outcome
        return LLMResult(output=outcome, model="fake-model", latency_ms=12, attempts=1, tokens=5)

    async def status(self):
        return {"reachable": True, "model": "fake-model", "model_installed": True}


FALLBACK_REPORT = REPORT.model_copy(update={"summary": "from fallback"})


async def run(gateway, **kw):
    return await gateway.run(TriageReport, "s", "u", lambda: FALLBACK_REPORT, **kw)


async def test_gateway_uses_llm_when_healthy():
    res = await run(AIGateway(FakeClient(REPORT)))
    assert not res.used_fallback and res.output == REPORT and res.model == "fake-model"


async def test_gateway_without_client_uses_fallback():
    res = await run(AIGateway(None, provider="fallback"))
    assert res.used_fallback and res.fallback_reason == "llm_disabled" and res.output == FALLBACK_REPORT


async def test_gateway_falls_back_on_unavailable_invalid_and_failed_validation():
    unavailable = await run(AIGateway(FakeClient(LLMUnavailable("down"))))
    assert unavailable.used_fallback and unavailable.fallback_reason.startswith("unavailable")
    invalid = await run(AIGateway(FakeClient(LLMInvalidOutput("bad json"))))
    assert invalid.used_fallback and invalid.fallback_reason.startswith("invalid_output")

    def reject(_):
        raise ValueError("ungrounded")

    rejected = await run(AIGateway(FakeClient(REPORT)), post_validate=reject)
    assert rejected.used_fallback and rejected.fallback_reason.startswith("failed_validation")


async def test_circuit_breaker_opens_skips_the_llm_and_recovers():
    now = [100.0]
    client = FakeClient(LLMUnavailable("down"), LLMUnavailable("down"), LLMUnavailable("down"), REPORT)
    gw = AIGateway(client, breaker_threshold=3, breaker_cooldown=60, clock=lambda: now[0])
    for _ in range(3):
        await run(gw)
    assert client.calls == 3 and gw.breaker_open()

    skipped = await run(gw)
    assert skipped.fallback_reason == "circuit_open" and client.calls == 3

    now[0] += 61  # cooldown over: the next call is tried again
    recovered = await run(gw)
    assert not recovered.used_fallback and client.calls == 4 and not gw.breaker_open()


async def test_invalid_output_does_not_trip_the_breaker():
    gw = AIGateway(FakeClient(LLMInvalidOutput("bad")), breaker_threshold=2)
    for _ in range(5):
        await run(gw)
    assert not gw.breaker_open()


async def test_gateway_status_flags_fallback():
    assert (await AIGateway(None, provider="fallback").status())["fallback_active"] is True
    status = await AIGateway(FakeClient(REPORT)).status()
    assert status["fallback_active"] is False and status["model_installed"] is True