"""Dev tool: validate and run a manual plan against an incident.
    python scripts/dev_plan.py INC-0001 restart_container
Steps needing approval pause; approve them through the API.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.database.models import Incident  # noqa: E402
from app.database.models.enums import ActorType  # noqa: E402
from app.database.session import SessionLocal, dispose_engine  # noqa: E402
from app.infra.factory import get_adapter  # noqa: E402
from app.safety.plans import create_plan  # noqa: E402
from app.safety.runner import PlanRunner  # noqa: E402


async def main(ref: str, actions: list[str]) -> None:
    settings = get_settings()
    configure_logging("WARNING", json_logs=False)
    adapter = get_adapter()
    try:
        async with SessionLocal() as s:
            incident = await s.scalar(select(Incident).where(Incident.public_id == ref.upper()))
            if incident is None:
                sys.exit(f"Incident {ref} not found")
            outcome = await create_plan(s, adapter, incident, [(a, "manual dev plan") for a in actions],
                                        actor_type=ActorType.USER, actor_id="dev-script")
        for r in outcome.rejections:
            print(f"REJECTED {r.action}: {r.reason}")
        if outcome.plan is None:
            print("No valid steps; nothing to run.")
            return
        print(f"Plan {outcome.plan.id} steps:", [s["action"] for s in outcome.plan.steps])
        runner = PlanRunner(adapter, SessionLocal, settings)
        print("Outcome:", await runner.advance(outcome.plan.id))
    finally:
        await adapter.close()
        await dispose_engine()


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("usage: python scripts/dev_plan.py INC-0001 action [action ...]")
    asyncio.run(main(sys.argv[1], sys.argv[2:]))