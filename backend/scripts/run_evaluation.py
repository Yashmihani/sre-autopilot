"""Run the evaluation. From the backend folder (venv active):

    python scripts/run_evaluation.py --modes baseline llm --repeats 2 --model qwen2.5:1.5b-instruct

One-time setup:
    docker exec sre-postgres psql -U sre -d postgres -c "CREATE DATABASE sre_autopilot_eval"
"""

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

import app.database.models  # noqa: E402,F401
from app.ai.gateway import AIGateway  # noqa: E402
from app.ai.llm_client import OllamaClient  # noqa: E402
from app.ai.prompts import TRIAGE_SYSTEM  # noqa: E402
from app.ai.schemas import TriageReport  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.database.base import Base  # noqa: E402
from app.database.seed import seed_services  # noqa: E402
from app.evaluation.metrics import CAVEATS, per_scenario, misclassifications, render_markdown, summarize, summarize_clean  # noqa: E402
from app.evaluation.runner import Evaluator  # noqa: E402
from app.simulation.model import SCENARIOS  # noqa: E402


async def build_gateway(mode: str, args, settings):
    if mode == "baseline":
        return AIGateway(None, provider="fallback"), None
    client = OllamaClient(base_url=settings.ollama_base_url, model=args.model or settings.ollama_model,
                          timeout_seconds=args.timeout, num_ctx=settings.llm_num_ctx, keep_alive="10m")
    status = await client.status()
    if not status["reachable"]:
        await client.close()
        return None, f"Ollama is not reachable at {settings.ollama_base_url}"
    if not status["model_installed"]:
        await client.close()
        return None, f"model not installed; run: ollama pull {client.model}"
    try:  # load the model once so the first trial's latency is not distorted
        await client.generate(TriageReport, TRIAGE_SYSTEM, "Incident INC-WARMUP on order-service.\nEVIDENCE\n[M1] metrics: health=unknown", max_tokens=60)
    except Exception:
        pass
        return AIGateway(client, provider="ollama", breaker_threshold=10_000), None


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", nargs="+", default=["baseline", "llm"], choices=["baseline", "llm"])
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--scenarios", nargs="+", default=sorted(SCENARIOS))
    ap.add_argument("--clean-trials", type=int, default=5)
    ap.add_argument("--model", default=None)
    ap.add_argument("--engine", default="direct", choices=["direct", "autogen"])
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--seed", type=int, default=100)
    args = ap.parse_args()

    settings = get_settings()
    configure_logging("WARNING", json_logs=False)
    url = make_url(settings.database_url)
    engine = create_async_engine(
        url.set(database=f"{url.database}_eval"),
        poolclass=NullPool,
        connect_args={"timeout": 60},   # default 60 is shared with asyncpg, stated explicitly
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        sys.exit('Cannot use the evaluation database. Create it once with:\n'
                 '  docker exec sre-postgres psql -U sre -d postgres -c "CREATE DATABASE sre_autopilot_eval"\n'
                 f"Underlying error: {exc!r}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        await seed_services(s)
        await s.commit()

    report = {"generated_at": datetime.now().isoformat(timespec="seconds"),
              "config": {"repeats": args.repeats, "scenarios": args.scenarios, "engine": args.engine,
                         "model": args.model or settings.ollama_model, "seed": args.seed},
              "modes": {}, "caveats": CAVEATS}

    print(f"Clean trials ({args.clean_trials}) ...")
    clean_eval = Evaluator(factory, AIGateway(None, provider="fallback"), mode="clean", settings=settings)
    clean = [await clean_eval.run_clean_trial(args.seed + i) for i in range(args.clean_trials)]
    report["clean"] = summarize_clean(clean)

    for mode in args.modes:
        gateway, problem = await build_gateway(mode, args, settings)
        if gateway is None:
            print(f"Skipping {mode}: {problem}")
            continue
        print(f"\n== {mode}")
        ev = Evaluator(factory, gateway, mode=mode, settings=settings, engine=args.engine)

        def progress(t):
            print(f"  {t.scenario:28s} detected={t.detected!s:5} triage={t.triage_category} "
                  f"recovered={t.recovered!s:5} ai={t.triage_latency_ms}ms"
                  + (f" ERROR {t.error}" if t.error else ""))

        trials = await ev.run_all(args.scenarios, args.repeats, args.seed, progress)
        report["modes"][mode] = {"summary": summarize(trials), "per_scenario": per_scenario(trials),
                                 "misclassifications": misclassifications(trials),
                                 "trials": [t.__dict__ for t in trials]}
        await gateway.close()

    out_dir = Path(__file__).resolve().parents[1] / "evaluation_results"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (out_dir / f"eval_{stamp}.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    if report["modes"]:
        md = render_markdown(report)
        (out_dir / f"eval_{stamp}.md").write_text(md, encoding="utf-8")
        print("\n" + md)
    print(f"Saved to {out_dir}\\eval_{stamp}.json / .md")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())