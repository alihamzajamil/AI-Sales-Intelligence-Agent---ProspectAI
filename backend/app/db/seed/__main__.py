"""Load the synthetic demo dataset.

Usage:
    python -m app.db.seed            # refuses if the database already has data
    python -m app.db.seed --reset    # wipe application data first (never in production)
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime

from app.core.config import get_settings
from app.core.passwords import hash_password
from app.db.seed.generator import generate_seed_data
from app.db.seed.loader import SeedError, load_seed_data, reset_database
from app.db.session import create_engine, create_session_factory


async def _run(*, reset: bool, seed: int) -> int:
    settings = get_settings()
    if settings.is_production:
        print("Refusing to load demo data in production.", file=sys.stderr)
        return 2
    if settings.seed_demo_password is None:
        print("SEED_DEMO_PASSWORD must be set (see .env.example).", file=sys.stderr)
        return 2

    # Anchored to "now" so the demo pipeline always looks recent; pass the same reference
    # time to generate_seed_data for byte-identical output (the tests do).
    data = generate_seed_data(seed=seed, reference_time=datetime.now(UTC))
    password_hash = hash_password(settings.seed_demo_password.get_secret_value())

    engine = create_engine(settings)
    try:
        async with create_session_factory(engine)() as session:
            if reset:
                await reset_database(session)
            counts = await load_seed_data(session, data, password_hash=password_hash)
    except SeedError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        await engine.dispose()

    print("Seed data loaded:")
    for table, count in counts.items():
        print(f"  {table:<20} {count}")
    print("Demo users (password from SEED_DEMO_PASSWORD):")
    for user in data.users:
        print(f"  {user.role.value:<10} {user.email}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Load ProspectAI demo data.")
    parser.add_argument("--reset", action="store_true", help="delete existing data first")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default: 42)")
    args = parser.parse_args()
    sys.exit(asyncio.run(_run(reset=args.reset, seed=args.seed)))


if __name__ == "__main__":
    main()
