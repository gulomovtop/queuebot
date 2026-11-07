from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pgserver
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.config import Settings, normalize_database_url
from app.database.session import create_engine, create_sessionmaker

ROOT = Path(__file__).resolve().parent.parent
ADMIN_ID = 111


@pytest.fixture(scope="session")
def database_url():
    """A throwaway real PostgreSQL (row locks, partial indexes, SKIP LOCKED need the real thing)."""
    with tempfile.TemporaryDirectory() as tmp:
        server = pgserver.get_server(Path(tmp) / "pg", cleanup_mode="stop")
        uri = server.get_uri()  # postgresql://postgres:@/postgres?host=/tmp/...
        url = normalize_database_url(uri)
        # Build the schema through the real Alembic migration.
        env = {**os.environ, "DATABASE_URL": url}
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=ROOT, env=env, check=True,
        )
        yield url
        server.cleanup()


@pytest.fixture
def settings(database_url) -> Settings:
    return Settings(
        bot_token="123456:TEST",
        admin_telegram_id=ADMIN_ID,
        database_url=database_url,
        doctor_telegram_username="dr_aliyev",
        doctor_contact="+998 90 123 45 67",
        faq_price="150 000 so‘m",
        faq_weekend="Shanba kunlari ishlaymiz, yakshanba dam olish kuni.",
        faq_hours="09:00–18:00",
    )


class FakeClock:
    """Mutable clock; default is 12:00 on 28 Sep 2026 in Tashkent."""

    def __init__(self, when: datetime | None = None):
        self.now = when or datetime(2026, 9, 28, 7, 0, tzinfo=timezone.utc)  # 12:00 Asia/Tashkent

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest_asyncio.fixture
async def sm(database_url):
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    async with engine.begin() as conn:
        await conn.execute(
            text("TRUNCATE outbox_messages, broadcasts, queue_tickets, daily_queues, users RESTART IDENTITY CASCADE")
        )
    yield sessionmaker
    await engine.dispose()
