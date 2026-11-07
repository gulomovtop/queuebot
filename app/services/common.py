from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import DailyQueue, OutboxMessage, QueueTicket

Clock = Callable[[], datetime]

MSG_BROADCAST = "broadcast"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class TicketData:
    """Detached snapshot of a ticket, safe to hand to the bot layer."""

    id: int
    queue_number: int
    patient_name: str
    queue_date: date
    creator_telegram_id: int

    @property
    def number_text(self) -> str:
        """Zero-padded daily sequence number, e.g. 007."""
        return f"{self.queue_number:03d}"

    @classmethod
    def from_row(cls, ticket: QueueTicket, creator_telegram_id: int) -> "TicketData":
        return cls(
            id=ticket.id,
            queue_number=ticket.queue_number,
            patient_name=ticket.patient_name,
            queue_date=ticket.queue_date,
            creator_telegram_id=creator_telegram_id,
        )


async def lock_daily_queue(session: AsyncSession, queue_date: date) -> DailyQueue:
    """Get-or-create the day's row and lock it (always the first lock taken)."""
    await session.execute(
        pg_insert(DailyQueue).values(queue_date=queue_date).on_conflict_do_nothing()
    )
    result = await session.execute(
        select(DailyQueue).where(DailyQueue.queue_date == queue_date).with_for_update()
    )
    return result.scalar_one()


async def add_outbox(
    session: AsyncSession,
    *,
    event_key: str,
    recipient_telegram_id: int,
    message_type: str,
    payload: dict[str, Any],
    due_at: datetime,
) -> None:
    await session.execute(
        pg_insert(OutboxMessage)
        .values(
            event_key=event_key,
            recipient_telegram_id=recipient_telegram_id,
            message_type=message_type,
            payload=payload,
            next_attempt_at=due_at,
        )
        .on_conflict_do_nothing(index_elements=["event_key"])
    )
