"""Simulated logistics service. One image; behaviour chosen by SERVICE_NAME.

Public (read-only):   GET /health  /stats  /logs  /metrics
Control (X-Control-Token): GET|POST|DELETE /chaos   POST /actions/{action}
"""

import asyncio
import hmac
import json
import os
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from model import ACTIONS, SERVICE_NAMES, ServiceSimulator

SERVICE_NAME = os.environ.get("SERVICE_NAME", "")
CONTROL_TOKEN = os.environ.get("SIM_CONTROL_TOKEN", "")
if SERVICE_NAME not in SERVICE_NAMES:
    raise RuntimeError(f"SERVICE_NAME must be one of {SERVICE_NAMES}")
if len(CONTROL_TOKEN) < 8:
    raise RuntimeError("SIM_CONTROL_TOKEN must be set (at least 8 characters)")

sim = ServiceSimulator(SERVICE_NAME)


async def _loop() -> None:
    last_id = 0
    while True:
        sim.tick()
        for entry in sim.logs(since_id=last_id, limit=500):  # structured JSON logs on stdout
            print(json.dumps(entry), flush=True)
            last_id = entry["id"]
        if sim.crashed:
            await asyncio.sleep(0.3)
            os._exit(137)  # a real process death; Docker will not restart it (restart: "no")
        await asyncio.sleep(1.0)


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(_loop())
    yield
    task.cancel()


app = FastAPI(title=f"Simulated {SERVICE_NAME}", lifespan=lifespan, docs_url=None, redoc_url=None)


def _require_token(x_control_token: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_control_token.encode(), CONTROL_TOKEN.encode()):
        raise HTTPException(status_code=401, detail="invalid control token")


class ChaosRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: str = Field(min_length=1, max_length=64)
    duration_seconds: int = Field(default=300, ge=1, le=3600)


@app.get("/health")
def health() -> JSONResponse:
    status = sim.snapshot()["health"]
    return JSONResponse({"status": status, "service": SERVICE_NAME}, status_code=503 if status == "unhealthy" else 200)


@app.get("/stats")
def stats() -> dict:
    return sim.snapshot()


@app.get("/logs")
def logs(since_id: int = Query(default=0, ge=0), limit: int = Query(default=200, ge=1, le=500)) -> list[dict]:
    return sim.logs(since_id, limit)


@app.get("/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    s = sim.snapshot()
    label = f'{{service="{SERVICE_NAME}"}}'
    rows = [
        ("sre_sim_cpu_percent", "gauge", "Simulated CPU utilisation", s["cpu_percent"]),
        ("sre_sim_memory_percent", "gauge", "Simulated memory utilisation", s["memory_percent"]),
        ("sre_sim_error_rate", "gauge", "Error ratio over the recent window", s["error_rate"]),
        ("sre_sim_latency_p95_ms", "gauge", "p95 latency over the recent window", s["p95_ms"]),
        ("sre_sim_healthy", "gauge", "1 if healthy, else 0", 1 if s["health"] == "healthy" else 0),
        ("sre_sim_requests_total", "counter", "Total simulated requests", s["total_requests"]),
        ("sre_sim_errors_total", "counter", "Total simulated failed requests", s["total_errors"]),
    ]
    out = []
    for name, kind, help_text, value in rows:
        out += [f"# HELP {name} {help_text}", f"# TYPE {name} {kind}", f"{name}{label} {value}"]
    return "\n".join(out) + "\n"


@app.get("/chaos", dependencies=[Depends(_require_token)])
def get_chaos() -> dict:
    return {"active": sim.describe_chaos()}


@app.post("/chaos", dependencies=[Depends(_require_token)])
def start_chaos(body: ChaosRequest) -> dict:
    try:
        sim.inject(body.scenario, body.duration_seconds)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"ok": True}


@app.delete("/chaos", dependencies=[Depends(_require_token)])
def stop_chaos() -> dict:
    sim.clear()
    return {"ok": True}


@app.post("/actions/{action}", dependencies=[Depends(_require_token)])
def run_action(action: str) -> dict:
    if action == "restart_container":
        raise HTTPException(status_code=400, detail="restart_container is performed by the container runtime")
    if action not in ACTIONS:
        raise HTTPException(status_code=404, detail="unknown action")
    result = sim.apply_action(action)
    data = dict(result.data)
    data["resolved"] = result.resolved
    return {"ok": result.ok, "message": result.message, "data": data}