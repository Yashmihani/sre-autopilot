"""Manual seed: python scripts/seed.py  (run from the backend folder)."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.database.seed import run_seed  # noqa: E402
from app.database.session import dispose_engine  # noqa: E402


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=False)
    try:
        await run_seed(settings)
        print("Seed complete.")
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())