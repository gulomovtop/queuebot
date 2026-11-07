"""Handler-level tests: real aiogram dispatcher + routers, mocked Telegram transport, real PostgreSQL."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, TelegramMethod
from aiogram.types import Chat, Message
from sqlalchemy import select

from app.bot.callbacks import AdminCb, FaqCb, TicketCb, VisitorCb
from app.database.models import Broadcast, OutboxMessage, QueueTicket
from app.main import build_dispatcher
from app.workers.outbox_worker import OutboxWorker
from tests.conftest import ADMIN_ID


class MockSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls: list[TelegramMethod] = []

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, SendMessage):
            return Message(
                message_id=len(self.calls),
                date=datetime.now(timezone.utc),
                chat=Chat(id=method.chat_id, type="private"),
                text=method.text,
            )
        return True

    def sent(self, chat_id: int | None = None) -> list[str]:
        return [m.text for m in self.calls if isinstance(m, SendMessage) and (chat_id is None or m.chat_id == chat_id)]

    def edited(self) -> list[str]:
        return [m.text for m in self.calls if isinstance(m, EditMessageText)]

    def alerts(self) -> list[str]:
        return [m.text for m in self.calls if isinstance(m, AnswerCallbackQuery) and m.show_alert]

    def last_markup(self, chat_id: int):
        return [m for m in self.calls if isinstance(m, SendMessage) and m.chat_id == chat_id][-1].reply_markup


class Harness:
    def __init__(self, settings, sm):
        self.session = MockSession()
        self.bot = Bot("123456:TEST", session=self.session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        self.dp = build_dispatcher(settings, sm)
        self.settings, self.sm = settings, sm
        self._n = 0

    @staticmethod
    def _user(uid: int, first_name="Test"):
        return {"id": uid, "is_bot": False, "first_name": first_name}

    async def send(self, uid: int, text: str, first_name="Test"):
        self._n += 1
        message = {
            "message_id": self._n,
            "date": 1_700_000_000,
            "chat": {"id": uid, "type": "private"},
            "from": self._user(uid, first_name),
            "text": text,
        }
        if text.startswith("/"):
            message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        await self.dp.feed_raw_update(self.bot, {"update_id": self._n, "message": message})

    async def press(self, uid: int, data, chat_type="private", first_name="Test"):
        self._n += 1
        await self.dp.feed_raw_update(
            self.bot,
            {
                "update_id": self._n,
                "callback_query": {
                    "id": str(self._n),
                    "from": self._user(uid, first_name),
                    "chat_instance": "ci",
                    "data": data.pack() if hasattr(data, "pack") else data,
                    "message": {"message_id": 1, "date": 1_700_000_000, "chat": {"id": uid, "type": chat_type}, "text": "x"},
                },
            },
        )

    async def press_button(self, uid: int, index: tuple[int, int] = (0, 0), first_name="Test"):
        """Press an inline button of the last message sent to `uid`."""
        row, col = index
        await self.press(uid, self.session.last_markup(uid).inline_keyboard[row][col].callback_data, first_name=first_name)

    async def take_ticket(self, uid: int, name: str, first_name="Test"):
        await self.send(uid, "📋 Navbat olish", first_name)
        await self.press_button(uid)  # ✅ Ha
        await self.send(uid, name, first_name)
        confirm = self.session.last_markup(uid).inline_keyboard[0][0].callback_data
        await self.press(uid, confirm)  # ✅ Tasdiqlash
        return confirm


@pytest.fixture
def h(settings, sm):
    return Harness(settings, sm)


async def tickets_in_db(sm):
    async with sm() as s:
        return (await s.execute(select(QueueTicket).order_by(QueueTicket.id))).scalars().all()


# ---- menu and info -----------------------------------------------------------------------
async def test_main_menu_has_exactly_the_four_buttons(h):
    await h.send(222, "/start")
    keyboard = h.session.last_markup(222).keyboard
    assert [[b.text for b in row] for row in keyboard] == [
        ["📋 Navbat olish", "🎫 Mening navbatim"],
        ["💬 Shifokorga savol", "📞 Bog‘lanish"],
    ]


async def test_contact_comes_from_config(h):
    await h.send(222, "📞 Bog‘lanish")
    assert "+998 90 123 45 67" in h.session.sent(222)[-1]


# ---- Shifokorga savol ---------------------------------------------------------------------
def buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


async def test_first_screen_has_only_two_buttons_and_no_faq_items(h):
    await h.send(222, "💬 Shifokorga savol")
    assert h.session.sent(222)[-1] == "💬 Shifokorga savol"
    first, second = buttons(h.session.last_markup(222))
    assert len(buttons(h.session.last_markup(222))) == 2
    assert first.text == "❓ Ko‘p beriladigan savollar" and first.callback_data == FaqCb(key="list").pack()
    assert second.text == "👨‍⚕️ Shifokorga yozish"
    assert second.url == "https://t.me/dr_aliyev" and second.callback_data is None  # opens the doctor's DM directly
    assert "Qabul narxi" not in h.session.sent(222)[-1]


async def test_faq_list_appears_only_after_pressing_faq_and_has_back(h):
    await h.send(222, "💬 Shifokorga savol")
    await h.press(222, FaqCb(key="list"))
    assert h.session.edited()[-1] == "❓ Ko‘p beriladigan savollar"
    markup = [m for m in h.session.calls if isinstance(m, EditMessageText)][-1].reply_markup
    assert [b.text for b in buttons(markup)] == [
        "💰 Qabul narxi qancha?", "📅 Shanba/Yakshanba ishlaysizmi?",
        "🕐 Qabul vaqti qanday?", "📍 Qayerda qabul qilasiz?", "⬅️ Ortga"]
    assert all(b.url is None for b in buttons(markup))


async def test_faq_back_returns_to_the_two_button_screen(h):
    await h.send(222, "💬 Shifokorga savol")
    await h.press(222, FaqCb(key="list"))
    await h.press(222, FaqCb(key="menu"))
    markup = [m for m in h.session.calls if isinstance(m, EditMessageText)][-1].reply_markup
    assert h.session.edited()[-1] == "💬 Shifokorga savol"
    assert [b.text for b in buttons(markup)] == ["❓ Ko‘p beriladigan savollar", "👨‍⚕️ Shifokorga yozish"]


async def test_faq_answers_are_static_from_config(h):
    await h.send(222, "💬 Shifokorga savol")
    await h.press(222, FaqCb(key="list"))
    await h.press(222, FaqCb(key="price"))
    assert h.session.edited()[-1] == "💰 Qabul narxi qancha?\n\n150 000 so‘m"
    await h.press(222, FaqCb(key="hours"))
    assert h.session.edited()[-1] == "🕐 Qabul vaqti qanday?\n\n09:00–18:00"
    await h.press(222, FaqCb(key="location"))  # not configured in the test settings
    assert "hozircha kiritilmagan" in h.session.edited()[-1]
    # after an answer the user can pick another question or go back
    markup = [m for m in h.session.calls if isinstance(m, EditMessageText)][-1].reply_markup
    assert buttons(markup)[-1].text == "⬅️ Ortga"


async def test_faq_stores_nothing_and_does_not_capture_text(h, sm):
    await h.send(222, "💬 Shifokorga savol")
    await h.send(222, "Menda savol bor")  # the bot is not a chat intermediary
    async with sm() as s:
        from sqlalchemy import text as sql
        tables = {r[0] for r in (await s.execute(sql("select table_name from information_schema.tables where table_schema='public'"))).all()}
    assert tables == {"users", "daily_queues", "queue_tickets", "broadcasts", "outbox_messages", "alembic_version"}
    assert h.session.sent(222) == ["💬 Shifokorga savol"]


async def test_both_buttons_stay_visible_without_doctor_username(settings, sm):
    from dataclasses import replace
    harness = Harness(replace(settings, doctor_telegram_username=""), sm)
    await harness.send(222, "💬 Shifokorga savol")
    first, second = buttons(harness.session.last_markup(222))
    assert [first.text, second.text] == ["❓ Ko‘p beriladigan savollar", "👨‍⚕️ Shifokorga yozish"]
    assert second.url is None and second.callback_data == FaqCb(key="nodm").pack()
    await harness.press(222, FaqCb(key="nodm"))  # pressing it explains instead of silently doing nothing
    assert "hali sozlanmagan" in harness.session.alerts()[-1]


async def test_username_forms_all_produce_the_same_dm_link(settings):
    from dataclasses import replace
    for raw in ("dr_aliyev", "@dr_aliyev", " @dr_aliyev "):
        assert replace(settings, doctor_telegram_username=raw).doctor_dm_url == "https://t.me/dr_aliyev"


# ---- taking a ticket ---------------------------------------------------------------------
async def test_full_flow_double_confirmation_creates_ticket(h, sm):
    await h.send(222, "📋 Navbat olish")
    assert h.session.sent(222)[-1] == "Bugungi navbatni olishga ishonchingiz komilmi?"
    rows = h.session.last_markup(222).inline_keyboard
    assert [b.text for row in rows for b in row] == ["✅ Ha", "⬅️ Ortga"]
    assert await tickets_in_db(sm) == []  # nothing created yet
    await h.press_button(222)  # Ha
    assert "Bemorning ism va familiyasini kiriting" in h.session.edited()[-1]
    await h.send(222, "Vali Valiyev")
    review = h.session.sent(222)[-1]
    assert review == "📋 Ma’lumotlarni tekshiring:\n\n👤 Bemor: Vali Valiyev\n\nMa’lumotlar to‘g‘rimi?"
    assert "yosh" not in review.lower()
    assert [b.text for row in h.session.last_markup(222).inline_keyboard for b in row] == [
        "✅ Tasdiqlash", "✏️ Tahrirlash", "❌ Bekor qilish"]
    assert await tickets_in_db(sm) == []  # review screen creates nothing
    await h.press_button(222)  # Tasdiqlash
    (ticket,) = await tickets_in_db(sm)
    assert (ticket.patient_name, ticket.queue_number) == ("Vali Valiyev", 1)
    today = datetime.now(h.settings.tz).strftime("%d.%m.%y")
    assert h.session.edited()[-1] == f"🎟️ Sizning navbat raqamingiz:\n\n🎟️ Navbat №001\n📅 {today}\n\n👤 Bemor: Vali Valiyev"


async def test_back_and_cancel_create_nothing_and_do_not_count_toward_limit(h, sm):
    for _ in range(5):
        await h.send(222, "📋 Navbat olish")
        await h.press_button(222, (1, 0))  # Ortga
    for _ in range(5):
        await h.send(222, "📋 Navbat olish")
        await h.press_button(222)  # Ha
        await h.send(222, "Ali Valiyev")
        await h.press_button(222, (1, 0))  # Bekor qilish
    assert await tickets_in_db(sm) == []
    for n in ("Ali Valiyev", "Bobur Karimov", "Dilfuza Rashidova"):
        await h.take_ticket(222, n)
    assert len(await tickets_in_db(sm)) == 3  # all three still allowed


async def test_edit_returns_to_name_step_and_new_draft_creates_one_ticket(h, sm):
    await h.send(222, "📋 Navbat olish")
    await h.press_button(222)
    await h.send(222, "Xato Ism")
    await h.press_button(222, (0, 1))  # Tahrirlash
    assert h.session.sent(222)[-1].startswith("👤 Navbat kim uchun olinmoqda?")
    await h.send(222, "To‘g‘ri Ism")
    await h.press_button(222)
    assert [t.patient_name for t in await tickets_in_db(sm)] == ["To‘g‘ri Ism"]


async def test_repeated_confirm_tap_returns_same_ticket(h, sm):
    button = await h.take_ticket(222, "Karimova Saodat")
    await h.press(222, button)
    await h.press(222, button)
    assert len(await tickets_in_db(sm)) == 1


async def test_old_confirm_button_from_replaced_draft_is_rejected(h, sm):
    old = await h.take_ticket(222, "Karimova Saodat")
    await h.send(222, "📋 Navbat olish")
    await h.press_button(222)
    await h.send(222, "Aliyev Aziz")
    await h.press(222, old)  # button of the previous draft
    assert len(await tickets_in_db(sm)) == 1
    assert "Bu so‘rov eskirgan. Iltimos, navbat olishni qaytadan boshlang." in h.session.alerts()


async def test_fourth_ticket_blocked_in_ui_for_the_account(h, sm):
    for n in ("Ali Valiyev", "Bobur Karimov", "Dilfuza Rashidova"):
        await h.take_ticket(222, n)
    await h.send(222, "📋 Navbat olish")
    assert h.session.sent(222)[-1] == "Siz bugun uchun 3 ta navbat oldingiz. Bugun yangi navbat olish mumkin emas."
    assert len(await tickets_in_db(sm)) == 3
    await h.take_ticket(333, "Boshqa Odam")  # other accounts unaffected
    assert len(await tickets_in_db(sm)) == 4


async def test_invalid_name_is_rejected_and_no_age_is_ever_asked(h, sm):
    await h.send(222, "📋 Navbat olish")
    await h.press_button(222)
    await h.send(222, "12345")
    assert "Ism noto‘g‘ri" in h.session.sent(222)[-1]
    await h.send(222, "Ali Valiyev")
    assert "Yosh" not in " ".join(h.session.sent(222) + h.session.edited())
    assert await tickets_in_db(sm) == []


async def test_telegram_name_shortcut_is_optional_and_validated(h):
    await h.send(222, "📋 Navbat olish", first_name="Jasur")
    await h.press_button(222, first_name="Jasur")
    markup = [m for m in h.session.calls if isinstance(m, EditMessageText)][-1].reply_markup
    assert VisitorCb(action="tgname").pack() in [b.callback_data for row in markup.inline_keyboard for b in row]
    await h.press(222, VisitorCb(action="tgname"), first_name="Jasur")
    assert h.session.sent(222)[-1] == "📋 Ma’lumotlarni tekshiring:\n\n👤 Bemor: Jasur\n\nMa’lumotlar to‘g‘rimi?"
    await h.send(333, "📋 Navbat olish", first_name="user12345")
    await h.press_button(333, first_name="user12345")
    markup = [m for m in h.session.calls if isinstance(m, EditMessageText)][-1].reply_markup
    assert VisitorCb(action="tgname").pack() not in [b.callback_data for row in markup.inline_keyboard for b in row]


async def test_stale_gate_buttons_do_nothing(h, sm):
    await h.press(222, VisitorCb(action="yes"))  # no active flow
    assert "Bu so‘rov eskirgan" in h.session.alerts()[-1]
    assert await tickets_in_db(sm) == []


# ---- my tickets --------------------------------------------------------------------------
async def test_my_tickets_shows_each_patient_and_details_only_to_creator(h, sm):
    await h.take_ticket(222, "Karimova Saodat")
    await h.take_ticket(222, "Aliyev Aziz")
    await h.take_ticket(333, "Boshqa Odam")
    today = datetime.now(h.settings.tz).strftime("%d.%m.%y")
    await h.send(222, "🎫 Mening navbatim")
    assert h.session.sent(222)[-1] == (
        f"🎟️ Navbat №001\n📅 {today}\n\n👤 Bemor: Karimova Saodat\n\n"
        f"🎟️ Navbat №002\n📅 {today}\n\n👤 Bemor: Aliyev Aziz")
    await h.press_button(222, (1, 0))  # open the second ticket
    assert h.session.sent(222)[-1] == f"🎟️ Sizning navbat raqamingiz:\n\n🎟️ Navbat №002\n📅 {today}\n\n👤 Bemor: Aliyev Aziz"
    other_id = (await tickets_in_db(sm))[2].id
    await h.press(222, TicketCb(id=other_id))  # someone else's ticket
    assert "Navbat topilmadi." in h.session.alerts()
    await h.send(444, "🎫 Mening navbatim")
    assert h.session.sent(444)[-1] == "Sizda bugun navbat yo‘q."


async def test_no_cancel_button_and_no_queue_state_anywhere_for_patient(h):
    await h.take_ticket(222, "Karimova Saodat")
    await h.send(222, "🎫 Mening navbatim")
    texts = " ".join(h.session.sent(222) + h.session.edited()).lower()
    for word in ("holati", "kutilmoqda", "chaqirilgan", "yakunlangan", "oldingizda", "taxminan", "yosh"):
        assert word not in texts
    labels = [b.text for m in h.session.calls if isinstance(m, SendMessage) and m.chat_id == 222
              and m.reply_markup is not None and hasattr(m.reply_markup, "inline_keyboard")
              for row in m.reply_markup.inline_keyboard for b in row]
    assert not any("Bekor" in label for label in labels if label.startswith("🎟"))


# ---- doctor workflow is gone -------------------------------------------------------------
async def test_doctor_command_and_old_callbacks_do_nothing(h, sm):
    await h.take_ticket(222, "Karimova Saodat")
    before = len(h.session.calls)
    await h.send(ADMIN_ID, "/doctor")
    await h.press(ADMIN_ID, "d:next:20260928:0:0")
    assert len(h.session.calls) == before  # not handled by anything
    assert [t.queue_number for t in await tickets_in_db(sm)] == [1]


# ---- admin -------------------------------------------------------------------------------
async def test_admin_panel_has_only_statistics_and_broadcast(h):
    await h.send(ADMIN_ID, "/admin")
    markup = h.session.last_markup(ADMIN_ID)
    assert [b.text for row in markup.inline_keyboard for b in row] == ["📊 Statistika", "📋 Bugungi navbat", "📢 Broadcast"]


async def test_non_admin_cannot_use_admin_command_or_callbacks(h, sm):
    await h.send(333, "/admin")
    assert h.session.sent(333) == []
    for action in ("menu", "stats", "today", "bc", "send", "cancel"):
        await h.press(333, AdminCb(action=action))
    assert h.session.alerts() == ["⛔ Ruxsat yo‘q."] * 6
    async with sm() as s:
        assert (await s.execute(select(Broadcast))).scalars().all() == []


async def test_admin_callback_from_group_chat_is_rejected(h):
    await h.press(ADMIN_ID, AdminCb(action="stats"), chat_type="group")
    assert h.session.sent() == [] and h.session.edited() == []  # nothing is shown outside a private chat


async def test_statistics_screen(h, sm):
    await h.take_ticket(222, "Karimova Saodat")
    await h.take_ticket(333, "Aliyev Aziz")
    async with sm() as s:  # a ticket from an earlier day counts only toward the lifetime total
        from sqlalchemy import text as sql
        await s.execute(sql("INSERT INTO daily_queues (queue_date) VALUES ('2020-01-01')"))
        await s.execute(sql(
            "INSERT INTO queue_tickets (created_by_user_id, patient_name, queue_date, queue_number, creation_request_id)"
            " VALUES (1, 'Eski Bemor', '2020-01-01', 1, gen_random_uuid())"))
        await s.commit()
    await h.send(ADMIN_ID, "/admin")
    await h.press_button(ADMIN_ID, (0, 0))
    assert h.session.edited()[-1] == "📊 Statistika\n\nBugungi navbat: 2 ta\nJami navbatlar: 3 ta"


async def test_admin_todays_queue_shows_only_todays_names(h, sm):
    await h.send(ADMIN_ID, "/admin")
    await h.press_button(ADMIN_ID, (1, 0))
    assert h.session.edited()[-1] == "📋 Bugungi navbat\n\nBugun hali navbat olinmagan."
    for uid, name in ((222, "Ali Aliyev"), (333, "Vali Aliyev"), (222, "Hasan Karimov"), (444, "Madina Karimova")):
        await h.take_ticket(uid, name)
    async with sm() as s:  # yesterday's patient must not show up
        from sqlalchemy import text as sql
        await s.execute(sql("INSERT INTO daily_queues (queue_date) VALUES ('2020-01-01')"))
        await s.execute(sql(
            "INSERT INTO queue_tickets (created_by_user_id, patient_name, queue_date, queue_number, creation_request_id)"
            " VALUES (1, 'Eski Bemor', '2020-01-01', 1, gen_random_uuid())"))
        await s.commit()
    await h.send(ADMIN_ID, "/admin")
    await h.press_button(ADMIN_ID, (1, 0))
    assert h.session.edited()[-1] == (
        "📋 Bugungi navbat\n\nJami: 4 ta\n\n1. Ali Aliyev\n2. Vali Aliyev\n3. Hasan Karimov\n4. Madina Karimova")
    assert "Eski Bemor" not in h.session.edited()[-1]


async def test_broadcast_preview_confirm_and_delivery(h, sm):
    await h.send(222, "/start")
    await h.send(333, "/start")
    await h.send(ADMIN_ID, "/start")  # the admin is a registered user too
    await h.send(ADMIN_ID, "/admin")
    await h.press_button(ADMIN_ID, (2, 0))  # Broadcast
    await h.send(ADMIN_ID, "Shifokor bugun kasal <b>")
    preview = h.session.sent(ADMIN_ID)[-1]
    assert "&lt;b&gt;" in preview and "3 ta foydalanuvchi" in preview
    assert [b.text for b in h.session.last_markup(ADMIN_ID).inline_keyboard[0]] == ["✅ Yuborish", "❌ Bekor qilish"]
    async with sm() as s:
        assert (await s.execute(select(OutboxMessage))).scalars().all() == []  # nothing before confirmation
    await h.press_button(ADMIN_ID, (0, 0))
    await h.press(ADMIN_ID, h.session.last_markup(ADMIN_ID).inline_keyboard[0][0].callback_data)  # stray tap
    async with sm() as s:
        assert len((await s.execute(select(OutboxMessage))).scalars().all()) == 3  # not queued twice
    await OutboxWorker(sm, h.bot, h.settings).run_once()
    for uid in (222, 333, ADMIN_ID):
        assert "📢 Shifokor bugun kasal &lt;b&gt;" in h.session.sent(uid)


async def test_broadcast_cancel_queues_nothing(h, sm):
    await h.send(222, "/start")
    await h.send(ADMIN_ID, "/admin")
    await h.press_button(ADMIN_ID, (2, 0))
    await h.send(ADMIN_ID, "Xabar")
    await h.press_button(ADMIN_ID, (0, 1))  # Bekor qilish
    await h.press(ADMIN_ID, AdminCb(action="send"))  # cannot be resurrected
    async with sm() as s:
        assert (await s.execute(select(OutboxMessage))).scalars().all() == []


async def test_broadcast_reaches_only_started_users_not_strangers(h, sm):
    await h.send(222, "/start")
    await h.send(ADMIN_ID, "/admin")
    await h.press_button(ADMIN_ID, (2, 0))
    await h.send(ADMIN_ID, "Xabar")
    await h.press_button(ADMIN_ID, (0, 0))
    await OutboxWorker(sm, h.bot, h.settings).run_once()
    assert h.session.sent(222) == [m for m in h.session.sent(222) if m] and "📢 Xabar" in h.session.sent(222)
    assert h.session.sent(999) == []
