from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat

from app.bot.handlers import admin, visitor
from app.config import Settings
from app.database.session import create_engine, create_sessionmaker
from app.services.broadcast_service import BroadcastService
from app.services.ticket_service import TicketService
from app.workers.outbox_worker import OutboxWorker

log = logging.getLogger(__name__)

FSM_TTL_SECONDS = 24 * 3600


def build_storage(settings: Settings) -> BaseStorage:
    if settings.redis_url:
        from aiogram.fsm.storage.redis import RedisStorage

        return RedisStorage.from_url(
            settings.redis_url, state_ttl=FSM_TTL_SECONDS, data_ttl=FSM_TTL_SECONDS
        )
    log.warning("REDIS_URL not set: using in-memory FSM storage; drafts are lost on restart")
    return MemoryStorage()


def build_dispatcher(settings: Settings, sessionmaker, storage: BaseStorage | None = None) -> Dispatcher:
    dp = Dispatcher(
        storage=storage or MemoryStorage(),
        settings=settings,
        ticket_service=TicketService(sessionmaker, settings),
        broadcast_service=BroadcastService(sessionmaker, settings),
    )
    # Admin routers first so /admin and admin callbacks are never shadowed.
    admin_router, deny_router = admin.create_routers()
    dp.include_routers(admin_router, deny_router, visitor.create_routers())
    return dp


async def _set_commands(bot: Bot, settings: Settings) -> None:
    try:
        await bot.set_my_commands([BotCommand(command="start", description="Boshlash")])
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Boshlash"),
                BotCommand(command="admin", description="Admin paneli"),
            ],
            scope=BotCommandScopeChat(chat_id=settings.admin_telegram_id),
        )
    except Exception:
        log.warning("could not set bot commands", exc_info=True)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    if not settings.doctor_dm_url:
        log.warning("DOCTOR_TELEGRAM_USERNAME is not set: 'Shifokorga yozish' cannot open the doctor's chat")
    engine = create_engine(settings.database_url)
    sessionmaker = create_sessionmaker(engine)
    storage = build_storage(settings)
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(settings, sessionmaker, storage)
    worker = OutboxWorker(sessionmaker, bot, settings)

    await _set_commands(bot, settings)
    worker_task = asyncio.create_task(worker.run_forever(), name="outbox-worker")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        worker_task.cancel()
        await asyncio.gather(worker_task, return_exceptions=True)
        await storage.close()
        await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
