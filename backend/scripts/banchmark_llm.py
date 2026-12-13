"""Benchmark candidate Ollama models on simulator-generated incidents.

Run from the backend folder (venv active):
    python scripts/benchmark_llm.py --models qwen2.5:1.5b-instruct qwen2.5:3b-instruct

The monitor's category hint is deliberately withheld so the model must read the evidence.
Close nothing: run it with your normal apps open, so the RAM numbers reflect real headroom.
"""

import argparse
import asyncio
import ctypes
import json
import random
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.ai.evidence import EvidenceBundle  # noqa: E402
from app.ai.fallback import triage_fallback  # noqa: E402
from app.ai.llm_client import LLMInvalidOutput, LLMUnavailable, OllamaClient  # noqa: E402
from app.ai.prompts import TRIAGE_SYSTEM, triage_user_prompt  # noqa: E402
from app.ai.schemas import TriageReport  # noqa: E402
from app.ai.validation import validate_triage  # noqa: E402
from app.simulation.engine import DEFAULT_SERVICE  # noqa: E402
from app.simulation.model import SCENARIOS, ServiceSimulator  # noqa: E402


def available_ram_mb() -> int | None:
    if sys.platform != "win32":
        return None

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(stat)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    return round(stat.ullAvailPhys / 1048576)


class _Clock:
    t = 1_000_000.0

    def __call__(self):
        return self.t


def build_case(scenario: str, seed: int) -> tuple[str, EvidenceBundle]:
    service = DEFAULT_SERVICE[scenario]
    if scenario == "container_crash":
        bundle = EvidenceBundle.from_parts(
            incident_ref="INC-BENCH", service=service, detected_category=None, severity_hint="critical",
            metrics={"health": "unhealthy", "reachable": False},
            logs=[("now", "ERROR", "Health polling failed: process exited (container state: exited)")],
        )
        return scenario, bundle
    clock = _Clock()
    sim = ServiceSimulator(service, rng=random.Random(seed), clock=clock)
    sim.inject(scenario, 900)
    for _ in range(30):
        clock.t += 1
        sim.tick()
    snap = sim.snapshot()
    logs = [(e["ts"], e["level"], e["message"]) for e in sim.logs(limit=500)]
    bundle = EvidenceBundle.from_parts(
        incident_ref="INC-BENCH", service=service, detected_category=None,
        severity_hint="critical" if snap["error_rate"] >= 0.5 else "high",
        metrics={k: snap[k] for k in ("health", "cpu_percent", "memory_percent", "error_rate", "p95_ms")},
        logs=logs,
    )
    return scenario, bundle


async def loaded_size_mb(base_url: str, model: str) -> float | None:
    try:
        async with httpx.AsyncClient(timeout=5) as http:
            data = (await http.get(f"{base_url}/api/ps")).json()
        for m in data.get("models", []):
            if m.get("name") == model or m.get("model") == model:
                return round(m.get("size", 0) / 1048576, 1)
    except Exception:
        pass
    return None


async def unload(base_url: str, model: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            await http.post(f"{base_url}/api/generate", json={"model": model, "keep_alive": 0})
    except Exception:
        pass


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(0.95 * len(s)))]


async def run_model(args, model: str, cases) -> dict:
    client = OllamaClient(base_url=args.base_url, model=model, timeout_seconds=args.timeout,
                          num_ctx=args.num_ctx, keep_alive="5m")
    status = await client.status()
    if not status["reachable"]:
        await client.close()
        return {"model": model, "skipped": "Ollama is not reachable at " + args.base_url}
    if not status["model_installed"]:
        await client.close()
        return {"model": model, "skipped": f"not installed; run: ollama pull {model}"}

    ram_before = available_ram_mb()
    t0 = time.monotonic()
    try:  # warm-up: loads the model; excluded from latency statistics
        await client.generate(TriageReport, TRIAGE_SYSTEM, triage_user_prompt(cases[0][1]), max_tokens=args.max_tokens)
    except (LLMInvalidOutput, LLMUnavailable):
        pass
    load_seconds = round(time.monotonic() - t0, 1)

    rows = []
    for _ in range(args.repeats):
        for scenario, bundle in cases:
            row = {"scenario": scenario}
            try:
                res = await client.generate(TriageReport, TRIAGE_SYSTEM, triage_user_prompt(bundle),
                                            max_tokens=args.max_tokens)
                row.update(ok=True, latency_s=res.latency_ms / 1000, tokens=res.tokens, attempts=res.attempts,
                           category=res.output.category, correct=res.output.category == scenario)
                try:
                    validate_triage(res.output, bundle)
                    row["grounded"] = True
                except ValueError:
                    row["grounded"] = False
            except LLMInvalidOutput:
                row.update(ok=False, error="invalid_output")
            except LLMUnavailable as exc:
                row.update(ok=False, error=f"unavailable: {exc}")
            rows.append(row)
            print(f"  {model:28s} {scenario:28s} {row.get('category', row.get('error')):32s} "
                  f"{row.get('latency_s', 0):6.1f}s")

    model_mb = await loaded_size_mb(args.base_url, model)
    ram_after = available_ram_mb()
    await unload(args.base_url, model)
    await client.close()

    n = len(rows)
    ok_rows = [r for r in rows if r["ok"]]
    lat = [r["latency_s"] for r in ok_rows]
    return {
        "model": model, "calls": n, "load_seconds": load_seconds,
        "valid_json_rate": round(len(ok_rows) / n, 3),
        "category_accuracy": round(sum(1 for r in ok_rows if r["correct"]) / n, 3),
        "grounded_rate": round(sum(1 for r in ok_rows if r["grounded"]) / n, 3),
        "median_latency_s": round(statistics.median(lat), 1) if lat else None,
        "p95_latency_s": round(p95(lat), 1) if lat else None,
        "ollama_loaded_mb": model_mb,
        "free_ram_drop_mb": None if ram_before is None or ram_after is None else ram_before - ram_after,
        "rows": rows,
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["qwen2.5:1.5b-instruct"])
    ap.add_argument("--base-url", default="http://localhost:11434")
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--num-ctx", type=int, default=4096)
    ap.add_argument("--max-tokens", type=int, default=700)
    ap.add_argument("--repeats", type=int, default=1)
    args = ap.parse_args()

    cases = [build_case(s, seed=3) for s in sorted(SCENARIOS)]
    baseline = round(sum(1 for s, b in cases if triage_fallback(b).category == s) / len(cases), 3)
    print(f"Cases: {len(cases)} | deterministic baseline category accuracy: {baseline}")

    results = []
    for model in args.models:
        print(f"\n== {model}")
        results.append(await run_model(args, model, cases))

    print("\nSUMMARY")
    cols = ("model", "valid_json_rate", "category_accuracy", "grounded_rate", "median_latency_s",
            "p95_latency_s", "ollama_loaded_mb", "free_ram_drop_mb", "load_seconds")
    print(" | ".join(cols))
    for r in results:
        print(r["model"] + " | SKIPPED: " + r["skipped"] if "skipped" in r else " | ".join(str(r[c]) for c in cols))

    out_dir = Path(__file__).resolve().parents[1] / "evaluation_results"
    out_dir.mkdir(exist_ok=True)
    path = out_dir / f"llm_benchmark_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps({"baseline_category_accuracy": baseline, "results": results}, indent=2))
    print(f"\nSaved {path}")


if __name__ == "__main__":
    asyncio.run(main())