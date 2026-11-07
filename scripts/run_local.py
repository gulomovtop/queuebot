"""Run the bot on your own computer.

Reads ./.env, uses a local throwaway PostgreSQL (stored in ./.localdb) when DATABASE_URL is empty,
applies migrations, then starts the bot. Run from the project root:

    .venv/bin/python scripts/run_local.py
"""
import asyncio
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_env(path: Path) -> None:
    if not path.exists():
        sys.exit(f"Missing {path}. Copy .env.example to .env and fill it in.")
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


load_env(ROOT / ".env")
for required in ("BOT_TOKEN", "ADMIN_TELEGRAM_ID"):
    if not os.environ.get(required) or "replace-me" in os.environ[required]:
        sys.exit(f"Set {required} in .env first.")

server = None
if not os.environ.get("DATABASE_URL") or "localhost:5432/queue_bot" in os.environ["DATABASE_URL"]:
    import pgserver

    server = pgserver.get_server(ROOT / ".localdb", cleanup_mode="stop")
    os.environ["DATABASE_URL"] = server.get_uri()
    print("Using local PostgreSQL in ./.localdb")

subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True)

from app.main import main  # noqa: E402

try:
    asyncio.run(main())
except KeyboardInterrupt:
    pass
finally:
    if server is not None:
        server.cleanup()
