from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot import messages_uz as msg
from app.config import Settings
from app.database.models import (
    OUTBOX_FAILED,
    OUTBOX_PENDING,
    OUTBOX_SENT,
    OutboxMessage,
)
from app.services.common import (
    MSG_BROADCAST,
    Clock,
    utc_now,
)

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 6
LEASE_SECONDS = 60
BATCH_SIZE = 20
SEND_PAUSE_SECONDS = 0.05  # stays well under Telegram's ~30 msg/s global limit


@dataclass(frozen=True)
class Claimed:
    id: int
    recipient: int
    message_type: str
    payload: dict[str, Any]
    attempt: int


class OutboxWorker:
    """Sends committed notifications. No DB transaction is open while talking to Telegram."""

    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        bot: Bot,
        settings: Settings,
        clock: Clock = utc_now,
    ) -> None:
        self._sm = sessionmaker
        self._bot = bot
        self._settings = settings
        self._clock = clock

    async def run_forever(self) -> None:
        while True:
            try:
                handled = await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("outbox iteration failed")
                handled = 0
            if handled == 0:
                await asyncio.sleep(self._settings.outbox_poll_seconds)

    async def run_once(self) -> int:
        batch = await self._claim()
        for item in batch:
            await self._deliver(item)
            await asyncio.sleep(SEND_PAUSE_SECONDS)
        return len(batch)

    async def _claim(self) -> list[Claimed]:
        """Lease due rows by pushing next_attempt_at forward; a crash simply lets the lease expire."""
        now = self._clock()
        async with self._sm() as session, session.begin():
            due = (
                select(OutboxMessage.id)
                .where(
                    OutboxMessage.status == OUTBOX_PENDING,
                    OutboxMessage.next_attempt_at <= now,
                )
                .order_by(OutboxMessage.id)
                .limit(BATCH_SIZE)
                .with_for_update(skip_locked=True)
            )
            rows = await session.execute(
                update(OutboxMessage)
                .where(OutboxMessage.id.in_(due))
                .values(
                    next_attempt_at=now + timedelta(seconds=LEASE_SECONDS),
                    attempt_count=OutboxMessage.attempt_count + 1,
                )
                .returning(
                    OutboxMessage.id,
                    OutboxMessage.recipient_telegram_id,
                    OutboxMessage.message_type,
                    OutboxMessage.payload,
                    OutboxMessage.attempt_count,
                )
            )
            return sorted(
                (Claimed(*row) for row in rows.all()), key=lambda c: c.id
            )

    @staticmethod
    def render(item: Claimed) -> str | None:
        if item.message_type == MSG_BROADCAST:
            return msg.broadcast_message(item.payload["text"])
        return None

    async def _deliver(self, item: Claimed) -> None:
        try:
            text = self.render(item)
            if text is None:
                await self._finish(item.id, OUTBOX_FAILED, "cannot render message")
                return
            await self._bot.send_message(item.recipient, text)
        except TelegramForbiddenError as exc:
            await self._finish(item.id, OUTBOX_FAILED, f"blocked: {exc.message}")
        except TelegramRetryAfter as exc:
            await self._retry(item, exc.retry_after + 1, f"rate limited: {exc.retry_after}s")
        except TelegramBadRequest as exc:
            await self._finish(item.id, OUTBOX_FAILED, f"bad request: {exc.message}")
        except (TelegramAPIError, OSError, asyncio.TimeoutError) as exc:
            await self._retry(item, min(5 * 2**item.attempt, 900), repr(exc)[:300])
        except Exception as exc:  # never let one message stop the worker
            log.exception("unexpected outbox delivery error (outbox id %s)", item.id)
            await self._retry(item, min(5 * 2**item.attempt, 900), repr(exc)[:300])
        else:
            await self._finish(item.id, OUTBOX_SENT, None)

    async def _finish(self, outbox_id: int, status: str, error: str | None) -> None:
        values: dict[str, Any] = {"status": status, "last_error": error}
        if status == OUTBOX_SENT:
            values["sent_at"] = self._clock()
        async with self._sm() as session, session.begin():
            await session.execute(
                update(OutboxMessage).where(OutboxMessage.id == outbox_id).values(**values)
            )

    async def _retry(self, item: Claimed, delay_seconds: float, error: str) -> None:
        if item.attempt >= MAX_ATTEMPTS:
            await self._finish(item.id, OUTBOX_FAILED, error)
            return
        async with self._sm() as session, session.begin():
            await session.execute(
                update(OutboxMessage)
                .where(OutboxMessage.id == item.id)
                .values(
                    next_attempt_at=self._clock() + timedelta(seconds=delay_seconds),
                    last_error=error,
                )
            )
