from __future__ import annotations

import uuid

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import messages_uz as msg
from app.bot.callbacks import FaqCb, TicketCb, VisitorCb
from app.bot.helpers import edit_or_send, remove_keyboard
from app.bot.keyboards import visitor as kb
from app.bot.states.forms import TicketForm
from app.bot.validators import validate_patient_name
from app.config import Settings
from app.services.ticket_service import TicketService

def create_routers():
    """Fresh routers per dispatcher (aiogram routers can only be attached once)."""
    router = Router(name="visitor")
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


    def _telegram_name(user) -> str | None:
        full = " ".join(p for p in (user.first_name, user.last_name) if p)
        return validate_patient_name(full)


    @router.message(CommandStart())
    async def start(message: Message, state: FSMContext, ticket_service: TicketService) -> None:
        await state.clear()
        user = message.from_user
        await ticket_service.touch_user(user.id, user.username, user.first_name)
        await message.answer(msg.MAIN_MENU, reply_markup=kb.main_menu())


    @router.message(F.text == msg.BTN_ASK_DOCTOR)
    async def ask_doctor(message: Message, state: FSMContext, settings: Settings) -> None:
        await state.clear()
        await message.answer(msg.ASK_DOCTOR_MENU, reply_markup=kb.ask_doctor(settings.doctor_dm_url))

    @router.callback_query(FaqCb.filter())
    async def faq(callback: CallbackQuery, callback_data: FaqCb, settings: Settings) -> None:
        if callback_data.key == "nodm":
            await callback.answer(msg.DOCTOR_DM_NOT_SET, show_alert=True)
            return
        await callback.answer()
        if callback_data.key == "menu":
            await edit_or_send(callback, msg.ASK_DOCTOR_MENU, kb.ask_doctor(settings.doctor_dm_url))
        elif callback_data.key == "list":
            await edit_or_send(callback, msg.FAQ_LIST, kb.faq_questions())
        else:
            answer = msg.faq_answer(callback_data.key, settings)
            if answer is not None:
                await edit_or_send(callback, answer, kb.faq_questions())

    @router.message(F.text == msg.BTN_CONTACT)
    async def contact(message: Message, state: FSMContext, settings: Settings) -> None:
        await state.clear()
        await message.answer(msg.contact_info(settings))


    @router.message(F.text == msg.BTN_MY_TICKETS)
    async def my_tickets(message: Message, state: FSMContext, ticket_service: TicketService) -> None:
        await state.clear()
        tickets = await ticket_service.list_user_tickets(message.from_user.id)
        await message.answer(msg.my_tickets(tickets), reply_markup=kb.my_tickets(tickets) if tickets else None)


    @router.callback_query(TicketCb.filter())
    async def ticket_details(
        callback: CallbackQuery, callback_data: TicketCb, ticket_service: TicketService
    ) -> None:
        # Always read fresh from the DB; only the creator may open it.
        ticket = await ticket_service.get_user_ticket(callback.from_user.id, callback_data.id)
        if ticket is None:
            await callback.answer(msg.NOT_FOUND, show_alert=True)
            return
        await callback.answer()
        await callback.bot.send_message(callback.from_user.id, msg.ticket_card(ticket))


    # ---- Taking a ticket ---------------------------------------------------------------------


    @router.message(F.text == msg.BTN_TAKE)
    async def take_ticket(message: Message, state: FSMContext, ticket_service: TicketService) -> None:
        await state.clear()
        if await ticket_service.check_availability(message.from_user.id) is not None:
            await message.answer(msg.LIMIT_REACHED)
            return
        await state.set_state(TicketForm.gate)
        await message.answer(msg.ASK_SURE, reply_markup=kb.gate())

    @router.callback_query(VisitorCb.filter(F.action == "back"), TicketForm.gate)
    async def gate_back(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.answer()
        await edit_or_send(callback, msg.MAIN_MENU)

    @router.callback_query(VisitorCb.filter(F.action == "yes"), TicketForm.gate)
    async def gate_yes(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(TicketForm.name)
        await callback.answer()
        await edit_or_send(
            callback, msg.ASK_NAME, kb.name_step(_telegram_name(callback.from_user) is not None)
        )

    async def _show_review(target: Message, state: FSMContext, name: str) -> None:
        rid = uuid.uuid4().hex  # one id per draft: repeated confirmation maps to one ticket
        await state.update_data(patient_name=name, rid=rid)
        await state.set_state(TicketForm.confirm)
        await target.answer(msg.confirm_details(name), reply_markup=kb.confirm(rid))

    @router.callback_query(VisitorCb.filter(F.action == "cancel"))
    async def cancel(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.answer()
        await edit_or_send(callback, msg.CANCELLED)

    @router.callback_query(VisitorCb.filter(F.action == "tgname"), TicketForm.name)
    async def use_telegram_name(callback: CallbackQuery, state: FSMContext) -> None:
        name = _telegram_name(callback.from_user)
        await callback.answer()
        if name is None:
            await callback.bot.send_message(callback.from_user.id, msg.TG_NAME_INVALID)
            return
        await remove_keyboard(callback)
        await _show_review(callback.message, state, name)

    @router.message(TicketForm.name, F.text)
    async def got_name(message: Message, state: FSMContext) -> None:
        name = validate_patient_name(message.text)
        if name is None:
            await message.answer(msg.NAME_INVALID)
            return
        await _show_review(message, state, name)

    @router.callback_query(VisitorCb.filter(F.action == "edit"), TicketForm.confirm)
    async def edit_draft(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(TicketForm.name)
        await callback.answer()
        await remove_keyboard(callback)
        await callback.bot.send_message(
            callback.from_user.id,
            msg.ASK_NAME,
            reply_markup=kb.name_step(_telegram_name(callback.from_user) is not None),
        )


    @router.callback_query(VisitorCb.filter(F.action == "ok"), TicketForm.confirm)
    async def confirm_ticket(
        callback: CallbackQuery,
        callback_data: VisitorCb,
        state: FSMContext,
        ticket_service: TicketService,
    ) -> None:
        data = await state.get_data()
        if data.get("rid") != callback_data.rid:
            await callback.answer(msg.DRAFT_EXPIRED, show_alert=True)
            return
        user = callback.from_user
        result = await ticket_service.create_ticket(
            telegram_id=user.id,
            username=user.username,
            first_name=user.first_name,
            patient_name=data["patient_name"],
            creation_request_id=uuid.UUID(data["rid"]),
        )
        await callback.answer()
        if result.ticket is None:
            await state.clear()
            await edit_or_send(callback, msg.LIMIT_REACHED)
            return
        # The draft stays in FSM so a repeated tap returns the same ticket instead of a new one.
        await edit_or_send(callback, msg.ticket_card(result.ticket))


    @router.callback_query(VisitorCb.filter())
    async def stale_visitor_button(callback: CallbackQuery) -> None:
        await callback.answer(msg.DRAFT_EXPIRED, show_alert=True)

    return router
