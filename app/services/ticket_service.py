from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from enum import Enum

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.database.models import QueueTicket, User
from app.services.common import Clock, TicketData, lock_daily_queue, utc_now


class CreateStatus(str, Enum):
    CREATED = "created"
    EXISTING = "existing"
    LIMIT_REACHED = "limit_reached"


@dataclass(frozen=True)
class CreateResult:
    status: CreateStatus
    ticket: TicketData | None = None


class TicketService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
        clock: Clock = utc_now,
    ) -> None:
        self._sm = sessionmaker
        self._settings = settings
        self._clock = clock

    def today(self) -> date:
        return self._clock().astimezone(self._settings.tz).date()

    async def touch_user(self, telegram_id: int, username: str | None, first_name: str | None) -> None:
        async with self._sm() as session, session.begin():
            await self._upsert_user(session, telegram_id, username, first_name)

    @staticmethod
    async def _upsert_user(
        session: AsyncSession, telegram_id: int, username: str | None, first_name: str | None
    ) -> int:
        stmt = pg_insert(User).values(
            telegram_id=telegram_id, username=username, first_name=first_name
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["telegram_id"],
            set_={"username": stmt.excluded.username, "first_name": stmt.excluded.first_name},
        ).returning(User.id)
        return (await session.execute(stmt)).scalar_one()

    async def check_availability(self, telegram_id: int) -> CreateStatus | None:
        """Cheap, non-locking pre-check for the UI. The creation transaction stays authoritative."""
        queue_date = self.today()
        async with self._sm() as session:
            count = await self._count_for_user(session, telegram_id, queue_date)
            if count >= self._settings.max_tickets_per_user_per_day:
                return CreateStatus.LIMIT_REACHED
        return None

    @staticmethod
    async def _count_for_user(session: AsyncSession, telegram_id: int, queue_date: date) -> int:
        result = await session.execute(
            select(func.count())
            .select_from(QueueTicket)
            .join(User, User.id == QueueTicket.created_by_user_id)
            .where(User.telegram_id == telegram_id, QueueTicket.queue_date == queue_date)
        )
        return result.scalar_one()

    async def create_ticket(
        self,
        *,
        telegram_id: int,
        username: str | None,
        first_name: str | None,
        patient_name: str,
        creation_request_id: uuid.UUID,
    ) -> CreateResult:
        queue_date = self.today()
        async with self._sm() as session, session.begin():
            # Lock order everywhere: daily_queues row, then users row.
            queue = await lock_daily_queue(session, queue_date)
            user_id = await self._upsert_user(session, telegram_id, username, first_name)
            await session.execute(select(User.id).where(User.id == user_id).with_for_update())

            existing = (
                await session.execute(
                    select(QueueTicket).where(QueueTicket.creation_request_id == creation_request_id)
                )
            ).scalar_one_or_none()
            if existing is not None:
                if existing.created_by_user_id != user_id:
                    raise ValueError("creation_request_id belongs to another user")
                return CreateResult(
                    CreateStatus.EXISTING, TicketData.from_row(existing, telegram_id)
                )

            count = await self._count_for_user(session, telegram_id, queue_date)
            if count >= self._settings.max_tickets_per_user_per_day:
                return CreateResult(CreateStatus.LIMIT_REACHED)

            number = queue.next_number
            queue.next_number = number + 1
            ticket = QueueTicket(
                created_by_user_id=user_id,
                patient_name=patient_name,
                queue_date=queue_date,
                queue_number=number,
                creation_request_id=creation_request_id,
            )
            session.add(ticket)
            await session.flush()
            return CreateResult(CreateStatus.CREATED, TicketData.from_row(ticket, telegram_id))

    async def count_tickets(self) -> tuple[int, int]:
        """(tickets of the current Asia/Tashkent day, tickets of all time)."""
        async with self._sm() as session:
            today = (
                await session.execute(
                    select(func.count()).select_from(QueueTicket).where(QueueTicket.queue_date == self.today())
                )
            ).scalar_one()
            total = (await session.execute(select(func.count()).select_from(QueueTicket))).scalar_one()
        return today, total

    async def list_today_tickets(self) -> list[TicketData]:
        """Every ticket of the current Asia/Tashkent day, in queue order. Older days are never returned."""
        async with self._sm() as session:
            rows = await session.execute(
                select(QueueTicket, User.telegram_id)
                .join(User, User.id == QueueTicket.created_by_user_id)
                .where(QueueTicket.queue_date == self.today())
                .order_by(QueueTicket.queue_number)
            )
            return [TicketData.from_row(t, tg) for t, tg in rows.all()]

    async def list_user_tickets(self, telegram_id: int) -> list[TicketData]:
        async with self._sm() as session:
            rows = await session.execute(
                select(QueueTicket)
                .join(User, User.id == QueueTicket.created_by_user_id)
                .where(User.telegram_id == telegram_id, QueueTicket.queue_date == self.today())
                .order_by(QueueTicket.queue_number)
            )
            return [TicketData.from_row(t, telegram_id) for t in rows.scalars()]

    async def get_user_ticket(self, telegram_id: int, ticket_id: int) -> TicketData | None:
        """Only the creator may read a ticket's details (fresh from the DB)."""
        async with self._sm() as session:
            ticket = (
                await session.execute(
                    select(QueueTicket)
                    .join(User, User.id == QueueTicket.created_by_user_id)
                    .where(QueueTicket.id == ticket_id, User.telegram_id == telegram_id)
                )
            ).scalar_one_or_none()
            return TicketData.from_row(ticket, telegram_id) if ticket else None
