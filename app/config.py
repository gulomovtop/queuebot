from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo


def normalize_database_url(url: str) -> str:
    """Railway provides postgresql:// (or postgres://); SQLAlchemy async needs asyncpg."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    return url


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_telegram_id: int
    database_url: str
    redis_url: str | None = None

    # The queue day is defined by this timezone only, never by the server clock.
    timezone_name: str = "Asia/Tashkent"
    max_tickets_per_user_per_day: int = 3
    outbox_poll_seconds: float = 1.0

    # Static contact / FAQ configuration (never edited through the bot).
    doctor_telegram_username: str = ""
    doctor_contact: str = ""
    faq_price: str = ""
    faq_weekend: str = ""
    faq_hours: str = ""
    faq_location: str = ""

    @property
    def doctor_dm_url(self) -> str | None:
        username = self.doctor_telegram_username.strip().lstrip("@")
        return f"https://t.me/{username}" if username else None

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            bot_token=env["BOT_TOKEN"],
            admin_telegram_id=int(env["ADMIN_TELEGRAM_ID"]),
            database_url=normalize_database_url(env["DATABASE_URL"]),
            redis_url=env.get("REDIS_URL") or None,
            max_tickets_per_user_per_day=int(env.get("MAX_TICKETS_PER_USER_PER_DAY", "3")),
            outbox_poll_seconds=float(env.get("OUTBOX_POLL_SECONDS", "1")),
            doctor_telegram_username=env.get("DOCTOR_TELEGRAM_USERNAME", ""),
            doctor_contact=env.get("DOCTOR_CONTACT", ""),
            faq_price=env.get("FAQ_PRICE", ""),
            faq_weekend=env.get("FAQ_WEEKEND", ""),
            faq_hours=env.get("FAQ_HOURS", ""),
            faq_location=env.get("FAQ_LOCATION", ""),
        )
