from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.bot import messages_uz as msg
from app.bot.callbacks import AdminCb
from app.bot.helpers import edit_or_send
from app.bot.keyboards import admin as kb
from app.bot.states.forms import BroadcastForm
from app.config import Settings
from app.services.broadcast_service import BroadcastService
from app.services.ticket_service import TicketService

MAX_BROADCAST_LEN = 4000


class IsAdmin(BaseFilter):
    """Authorization is evaluated for every update, never inferred from which buttons were shown."""

    async def __call__(self, event: TelegramObject, settings: Settings) -> bool:
        user = getattr(event, "from_user", None)
        return user is not None and user.id == settings.admin_telegram_id


def create_routers():
    """Fresh routers per dispatcher (aiogram routers can only be attached once)."""
    router = Router(name="admin")
    router.message.filter(F.chat.type == ChatType.PRIVATE, IsAdmin())
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE, IsAdmin())

    # Registered after `router`: answers admin callbacks coming from anyone else.
    deny_router = Router(name="admin_deny")

    @deny_router.callback_query(AdminCb.filter())
    async def deny(callback: CallbackQuery) -> None:
        await callback.answer(msg.ACCESS_DENIED, show_alert=True)

    @router.message(Command("admin"))
    async def open_panel(message: Message, state: FSMContext) -> None:
        await state.clear()
        await message.answer(msg.ADMIN_PANEL, reply_markup=kb.panel())

    @router.callback_query(AdminCb.filter(F.action == "menu"))
    async def panel(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.answer()
        await edit_or_send(callback, msg.ADMIN_PANEL, kb.panel())

    @router.callback_query(AdminCb.filter(F.action == "stats"))
    async def stats(callback: CallbackQuery, ticket_service: TicketService) -> None:
        today, total = await ticket_service.count_tickets()
        await callback.answer()
        await edit_or_send(callback, msg.stats_screen(today, total), kb.back_to_panel())

    @router.callback_query(AdminCb.filter(F.action == "today"))
    async def todays_queue(callback: CallbackQuery, ticket_service: TicketService) -> None:
        screens = msg.todays_queue_screens(await ticket_service.list_today_tickets())
        await callback.answer()
        if len(screens) == 1:
            await edit_or_send(callback, screens[0], kb.back_to_panel())
            return
        await edit_or_send(callback, screens[0])
        for screen in screens[1:-1]:
            await callback.bot.send_message(callback.from_user.id, screen)
        await callback.bot.send_message(callback.from_user.id, screens[-1], reply_markup=kb.back_to_panel())

    @router.callback_query(AdminCb.filter(F.action == "bc"))
    async def broadcast_start(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(BroadcastForm.text)
        await callback.answer()
        await edit_or_send(callback, msg.ASK_BROADCAST_TEXT)

    @router.message(BroadcastForm.text, F.text)
    async def broadcast_text(message: Message, state: FSMContext, broadcast_service: BroadcastService) -> None:
        text = message.text.strip()
        if not text or len(text) > MAX_BROADCAST_LEN:
            await message.answer(msg.BROADCAST_TEXT_INVALID)
            return
        count = await broadcast_service.count_recipients()
        await state.update_data(text=text)
        await state.set_state(BroadcastForm.preview)
        await message.answer(msg.broadcast_preview(text, count), reply_markup=kb.broadcast_preview())

    @router.callback_query(AdminCb.filter(F.action == "send"), BroadcastForm.preview)
    async def broadcast_send(callback: CallbackQuery, state: FSMContext, broadcast_service: BroadcastService) -> None:
        data = await state.get_data()
        await state.clear()  # a second tap finds no draft, so the announcement cannot be queued twice
        await callback.answer()
        result = await broadcast_service.create(data["text"])
        await edit_or_send(callback, msg.broadcast_queued(result.recipient_count), kb.back_to_panel())

    @router.callback_query(AdminCb.filter(F.action == "cancel"))
    async def broadcast_cancel(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.answer()
        await edit_or_send(callback, msg.CANCELLED, kb.back_to_panel())

    return router, deny_router
