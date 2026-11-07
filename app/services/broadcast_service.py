from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.database.models import Broadcast, OutboxMessage, User
from app.services.common import MSG_BROADCAST, Clock, utc_now

AUDIENCE_ALL = "all"


@dataclass(frozen=True)
class BroadcastResult:
    id: int
    recipient_count: int


class BroadcastService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
        clock: Clock = utc_now,
    ) -> None:
        self._sm = sessionmaker
        self._settings = settings
        self._clock = clock

    @staticmethod
    def _recipient_query():
        return select(User.telegram_id).distinct()

    async def count_recipients(self) -> int:
        async with self._sm() as session:
            result = await session.execute(
                select(func.count()).select_from(self._recipient_query().subquery())
            )
            return result.scalar_one()

    async def create(self, text: str) -> BroadcastResult:
        """Record the announcement and queue one outbox delivery per registered user."""
        async with self._sm() as session, session.begin():
            recipients = list((await session.execute(self._recipient_query())).scalars())
            broadcast = Broadcast(audience=AUDIENCE_ALL, text=text, recipient_count=len(recipients))
            session.add(broadcast)
            await session.flush()
            if recipients:
                await session.execute(
                    insert(OutboxMessage),
                    [
                        {
                            "event_key": f"broadcast:{broadcast.id}:{tg_id}",
                            "recipient_telegram_id": tg_id,
                            "message_type": MSG_BROADCAST,
                            "payload": {"text": text},
                            "broadcast_id": broadcast.id,
                            "next_attempt_at": self._clock(),
                        }
                        for tg_id in recipients
                    ],
                )
            return BroadcastResult(broadcast.id, len(recipients))
