from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace
import os
import time
from datetime import date, datetime, timezone

import pytest
from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError
from aiogram.methods import SendMessage
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.bot import messages_uz as msg
from app.bot.validators import validate_patient_name
from app.database.models import OutboxMessage, QueueTicket
from app.services.broadcast_service import BroadcastService
from app.services.ticket_service import CreateStatus, TicketService
from app.workers.outbox_worker import OutboxWorker


@pytest.fixture
def tickets(sm, settings, clock):
    return TicketService(sm, settings, clock)


async def take(tickets: TicketService, tg: int, name: str = "Karimova Saodat", rid=None):
    return await tickets.create_ticket(
        telegram_id=tg,
        username=None,
        first_name="T",
        patient_name=name,
        creation_request_id=rid or uuid.uuid4(),
    )


# ---- ticket number and display -----------------------------------------------------------
async def test_tickets_carry_zero_padded_daily_number(tickets):
    first = await take(tickets, 1)
    second = await take(tickets, 2)
    assert (first.ticket.number_text, second.ticket.number_text) == ("001", "002")
    assert first.ticket.queue_date == date(2026, 9, 28)


async def test_ticket_display_format(tickets):
    result = await take(tickets, 1, name="Vali Valiyev")
    assert msg.ticket_card(result.ticket) == (
        "🎟️ Sizning navbat raqamingiz:\n\n🎟️ Navbat №001\n📅 28.09.26\n\n👤 Bemor: Vali Valiyev"
    )
    assert msg.ticket_body(result.ticket) == "🎟️ Navbat №001\n📅 28.09.26\n\n👤 Bemor: Vali Valiyev"


async def test_ticket_display_has_no_age_doctor_or_state(tickets):
    shown = msg.ticket_card((await take(tickets, 1)).ticket).lower()
    for word in ("yosh", "age", "shifokor", "holati", "kutil", "chaqir", "yakunlan", "oldingiz", "taxminan"):
        assert word not in shown


async def test_daily_sequence_restarts_each_tashkent_day_and_date_is_shown_separately(tickets, clock):
    await take(tickets, 1)
    await take(tickets, 2)
    clock.now = datetime(2026, 9, 29, 7, 0, tzinfo=timezone.utc)
    tomorrow = await take(tickets, 1)
    assert tomorrow.ticket.number_text == "001"
    assert msg.ticket_card(tomorrow.ticket).splitlines()[2:4] == ["🎟️ Navbat №001", "📅 29.09.26"]


# ---- daily limit -------------------------------------------------------------------------
async def test_three_tickets_for_different_patients_then_fourth_rejected(tickets):
    results = [await take(tickets, 5, name=n) for n in ("Ali Valiyev", "Bobur Karimov", "Dilfuza Rashidova")]
    assert [r.status for r in results] == [CreateStatus.CREATED] * 3
    assert [r.ticket.queue_number for r in results] == [1, 2, 3]
    fourth = await take(tickets, 5, name="Yana Biri")
    assert fourth.status is CreateStatus.LIMIT_REACHED and fourth.ticket is None
    assert await tickets.check_availability(5) is CreateStatus.LIMIT_REACHED
    assert await tickets.check_availability(6) is None  # other accounts are unaffected


async def test_availability_check_does_not_consume_the_limit(tickets):
    for _ in range(10):
        assert await tickets.check_availability(5) is None
    assert [r.status for r in [await take(tickets, 5) for _ in range(3)]] == [CreateStatus.CREATED] * 3


async def test_limit_uses_hospital_local_date_not_utc(tickets, clock):
    # 20:00 UTC on 27 Sep is already 01:00 on 28 Sep in Tashkent (UTC+5)
    clock.now = datetime(2026, 9, 27, 20, 0, tzinfo=timezone.utc)
    assert tickets.today().isoformat() == "2026-09-28"
    for _ in range(3):
        await take(tickets, 5)
    clock.now = datetime(2026, 9, 28, 18, 30, tzinfo=timezone.utc)  # 23:30 local, still the 28th
    assert (await take(tickets, 5)).status is CreateStatus.LIMIT_REACHED
    clock.now = datetime(2026, 9, 28, 19, 30, tzinfo=timezone.utc)  # 00:30 local on the 29th
    result = await take(tickets, 5)
    assert result.status is CreateStatus.CREATED and result.ticket.number_text == "001"
    assert result.ticket.queue_date == date(2026, 9, 29)


# ---- idempotency / concurrency -----------------------------------------------------------
async def test_repeated_confirmation_creates_one_ticket(tickets, sm):
    rid = uuid.uuid4()
    first = await take(tickets, 5, rid=rid)
    again = await take(tickets, 5, rid=rid)
    assert first.status is CreateStatus.CREATED and again.status is CreateStatus.EXISTING
    assert again.ticket.id == first.ticket.id
    async with sm() as s:
        assert len((await s.execute(select(QueueTicket))).scalars().all()) == 1


async def test_repeated_confirmation_after_limit_still_returns_existing(tickets):
    rids = [uuid.uuid4() for _ in range(3)]
    for r in rids:
        await take(tickets, 5, rid=r)
    assert (await take(tickets, 5, rid=rids[2])).status is CreateStatus.EXISTING


async def test_creation_request_id_cannot_be_reused_by_another_account(tickets):
    rid = uuid.uuid4()
    await take(tickets, 5, rid=rid)
    with pytest.raises(ValueError):
        await take(tickets, 6, rid=rid)


async def test_concurrent_users_get_distinct_numbers(tickets):
    results = await asyncio.gather(*(take(tickets, 1000 + i) for i in range(25)))
    assert sorted(r.ticket.queue_number for r in results) == list(range(1, 26))


async def test_concurrent_same_draft_creates_single_ticket(tickets):
    rid = uuid.uuid4()
    results = await asyncio.gather(*(take(tickets, 5, rid=rid) for _ in range(5)))
    assert len({r.ticket.id for r in results}) == 1
    assert [r.status for r in results].count(CreateStatus.CREATED) == 1


async def test_concurrent_requests_from_one_account_never_exceed_limit(tickets, sm):
    results = await asyncio.gather(*(take(tickets, 5) for _ in range(8)))
    assert [r.status for r in results].count(CreateStatus.CREATED) == 3
    async with sm() as s:
        assert len((await s.execute(select(QueueTicket))).scalars().all()) == 3


async def test_db_enforces_unique_date_number(tickets, sm):
    await take(tickets, 1)
    with pytest.raises(IntegrityError):
        async with sm() as s:
            await s.execute(
                text(
                    "INSERT INTO queue_tickets (created_by_user_id, patient_name, queue_date,"
                    " queue_number, creation_request_id) SELECT created_by_user_id, 'X Y', queue_date,"
                    " queue_number, gen_random_uuid() FROM queue_tickets LIMIT 1"
                )
            )
            await s.commit()


async def test_schema_has_no_physical_queue_state(sm):
    async with sm() as s:
        columns = await s.run_sync(
            lambda sync: {c["name"] for c in inspect(sync.connection()).get_columns("queue_tickets")}
        )
        queue_columns = await s.run_sync(
            lambda sync: {c["name"] for c in inspect(sync.connection()).get_columns("daily_queues")}
        )
    assert columns == {
        "id", "created_by_user_id", "patient_name", "queue_date",
        "queue_number", "creation_request_id", "created_at",
    }
    assert queue_columns == {"queue_date", "next_number", "created_at"}


# ---- validation / rendering / privacy ----------------------------------------------------
@pytest.mark.parametrize(
    "name",
    ["Karimova Saodat", "Ro‘ziyev Bekzod", "Ro'ziyev Bekzod", "O`tkir Hoshimov", "Aliyev Jasur", "Умаров Жасур",
     "Қодиров Ғолиб", "Anna-Maria Karimova", "G’ulom"],
)
def test_valid_uzbek_names(name):
    assert validate_patient_name(name) == name


@pytest.mark.parametrize("name", ["", "   ", "12345", "A", "Ali123", "<b>Ali</b>", "x" * 101, "---", "'''", "Ali 🙂", None])
def test_invalid_names(name):
    assert validate_patient_name(name) is None


async def test_uzbek_names_roundtrip_and_render_escaped(tickets):
    for name in ("Ro‘ziyev Bekzod", "Қодиров Ғолиб"):
        result = await take(tickets, 5, name=name)
        stored = await tickets.get_user_ticket(5, result.ticket.id)
        assert stored.patient_name == name
        assert f"👤 Bemor: {name}" in msg.ticket_card(stored)
    evil = replace(stored, patient_name="<i>x</i> & y")
    rendered = msg.ticket_card(evil)
    assert "<i>" not in rendered and "&lt;i&gt;x&lt;/i&gt; &amp; y" in rendered


async def test_only_creator_can_read_ticket(tickets):
    result = await take(tickets, 5)
    assert await tickets.get_user_ticket(5, result.ticket.id) is not None
    assert await tickets.get_user_ticket(6, result.ticket.id) is None


async def test_my_tickets_lists_only_own_todays_tickets_with_own_patient(tickets, clock):
    await take(tickets, 5, name="Karimova Saodat")
    await take(tickets, 5, name="Aliyev Aziz")
    await take(tickets, 6, name="Boshqa Odam")
    mine = await tickets.list_user_tickets(5)
    assert msg.my_tickets(mine) == (
        "🎟️ Navbat №001\n📅 28.09.26\n\n👤 Bemor: Karimova Saodat\n\n"
        "🎟️ Navbat №002\n📅 28.09.26\n\n👤 Bemor: Aliyev Aziz"
    )
    clock.now = datetime(2026, 9, 29, 7, 0, tzinfo=timezone.utc)
    assert await tickets.list_user_tickets(5) == []  # today only


# ---- today's queue, history, statistics ---------------------------------------------------
async def test_todays_queue_lists_only_today_in_order_and_history_stays(tickets, sm, clock):
    await take(tickets, 1, name="Kecha Birinchi")
    await take(tickets, 2, name="Kecha Ikkinchi")
    clock.now = datetime(2026, 9, 29, 7, 0, tzinfo=timezone.utc)
    for tg, name in ((3, "Ali Aliyev"), (4, "Vali Aliyev"), (3, "Hasan Karimov"), (5, "Madina Karimova")):
        await take(tickets, tg, name=name)
    today = await tickets.list_today_tickets()
    assert [(t.queue_number, t.patient_name) for t in today] == [
        (1, "Ali Aliyev"), (2, "Vali Aliyev"), (3, "Hasan Karimov"), (4, "Madina Karimova")]
    assert msg.todays_queue_screens(today) == [
        "📋 Bugungi navbat\n\nJami: 4 ta\n\n1. Ali Aliyev\n2. Vali Aliyev\n3. Hasan Karimov\n4. Madina Karimova"
    ]
    async with sm() as s:  # yesterday's records are still in PostgreSQL
        names = {t.patient_name for t in (await s.execute(select(QueueTicket))).scalars()}
    assert {"Kecha Birinchi", "Kecha Ikkinchi"} <= names and len(names) == 6


async def test_todays_queue_when_empty_and_when_only_yesterday_has_tickets(tickets, clock):
    assert msg.todays_queue_screens(await tickets.list_today_tickets()) == [
        "📋 Bugungi navbat\n\nBugun hali navbat olinmagan."
    ]
    await take(tickets, 1)
    clock.now = datetime(2026, 9, 29, 7, 0, tzinfo=timezone.utc)
    assert await tickets.list_today_tickets() == []


def test_long_todays_queue_is_split_under_telegram_limit():
    from app.services.common import TicketData

    tickets = [TicketData(i, i, "Muhammadrahimxo‘ja " * 3, date(2026, 9, 28), 1) for i in range(1, 301)]
    screens = msg.todays_queue_screens(tickets)
    assert len(screens) > 1 and all(len(s) <= 4096 for s in screens)
    joined = "\n".join(screens)
    assert joined.count(". Muhammadrahimxo") == 300 and "Jami: 300 ta" in screens[0]


async def test_stats_today_and_lifetime(tickets, clock):
    for tg in (1, 2, 3):
        await take(tickets, tg)
    assert await tickets.count_tickets() == (3, 3)
    clock.now = datetime(2026, 9, 29, 7, 0, tzinfo=timezone.utc)
    await take(tickets, 1)
    assert await tickets.count_tickets() == (1, 4)
    assert msg.stats_screen(1, 4) == "📊 Statistika\n\nBugungi navbat: 1 ta\nJami navbatlar: 4 ta"


# ---- Asia/Tashkent is the source of truth --------------------------------------------------
@pytest.fixture
def server_in_other_timezone():
    """Pretend the server runs in a timezone far from Tashkent; the queue day must not move."""
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "Pacific/Auckland"
    time.tzset()
    yield
    if previous is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = previous
    time.tzset()


async def test_midnight_boundary_before_and_after_00_00_tashkent(tickets, clock, server_in_other_timezone):
    # 23:59:59 Tashkent (18:59:59 UTC) is still 28 Sep -> counts toward 28 Sep's limit and sequence
    clock.now = datetime(2026, 9, 28, 18, 59, 59, tzinfo=timezone.utc)
    before = [await take(tickets, 5, name=f"Bemor Bir{i}") for i in range(3)]
    assert [r.ticket.queue_date for r in before] == [date(2026, 9, 28)] * 3
    assert [r.ticket.number_text for r in before] == ["001", "002", "003"]
    assert (await take(tickets, 5)).status is CreateStatus.LIMIT_REACHED
    assert await tickets.count_tickets() == (3, 3)

    # 00:00:00 Tashkent (19:00:00 UTC) is 29 Sep -> fresh limit, sequence restarts at 001
    clock.now = datetime(2026, 9, 28, 19, 0, 0, tzinfo=timezone.utc)
    after = await take(tickets, 5, name="Bemor Yangi")
    assert after.status is CreateStatus.CREATED
    assert (after.ticket.queue_date, after.ticket.number_text) == (date(2026, 9, 29), "001")
    assert [t.patient_name for t in await tickets.list_today_tickets()] == ["Bemor Yangi"]
    assert await tickets.count_tickets() == (1, 4)
    assert msg.ticket_card(after.ticket).splitlines()[3] == "📅 29.09.26"


async def test_utc_date_differs_from_tashkent_date_in_the_evening(tickets, clock, server_in_other_timezone):
    # 21:00 UTC on 28 Sep is already 02:00 on 29 Sep in Tashkent
    clock.now = datetime(2026, 9, 28, 21, 0, tzinfo=timezone.utc)
    result = await take(tickets, 1)
    assert result.ticket.queue_date == date(2026, 9, 29)


def test_hospital_timezone_is_fixed_to_tashkent(settings):
    assert settings.timezone_name == "Asia/Tashkent"


# ---- broadcast + outbox ------------------------------------------------------------------
class FailingBot:
    def __init__(self, exc: Exception):
        self.exc = exc

    async def send_message(self, chat_id, text):
        raise self.exc


class RecordingBot:
    def __init__(self):
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))


async def test_broadcast_goes_to_every_registered_user_once(tickets, sm, settings, clock):
    await tickets.touch_user(900, "idle", "Idle")  # started the bot, never took a ticket
    for n in ("A Aa", "B Bb", "C Cc"):
        await take(tickets, 5, name=n)  # one account, three tickets -> one message
    await take(tickets, 6)
    service = BroadcastService(sm, settings, clock)
    assert await service.count_recipients() == 3
    result = await service.create("Shifokor bugun qabul qilmaydi")
    assert result.recipient_count == 3
    bot = RecordingBot()
    await OutboxWorker(sm, bot, settings, clock).run_once()
    assert sorted(c for c, _ in bot.sent) == [5, 6, 900]
    assert all(t == "📢 Shifokor bugun qabul qilmaydi" for _, t in bot.sent)


async def test_blocked_user_does_not_roll_back_broadcast(tickets, sm, settings, clock):
    await tickets.touch_user(1, None, "A")
    await tickets.touch_user(2, None, "B")
    await BroadcastService(sm, settings, clock).create("Xabar")

    class BlockedForOne(RecordingBot):
        async def send_message(self, chat_id, text):
            if chat_id == 1:
                raise TelegramForbiddenError(SendMessage(chat_id=1, text="x"), "Forbidden: bot was blocked by the user")
            await super().send_message(chat_id, text)

    bot = BlockedForOne()
    await OutboxWorker(sm, bot, settings, clock).run_once()
    assert [c for c, _ in bot.sent] == [2]
    async with sm() as s:
        rows = {r.recipient_telegram_id: r for r in (await s.execute(select(OutboxMessage))).scalars()}
    assert rows[1].status == "failed" and "blocked" in rows[1].last_error
    assert rows[2].status == "sent"


async def test_transient_failure_is_retried_with_backoff_then_sent(tickets, sm, settings, clock):
    await tickets.touch_user(10, None, "A")
    await BroadcastService(sm, settings, clock).create("Xabar")
    failing = OutboxWorker(sm, FailingBot(TelegramNetworkError(SendMessage(chat_id=10, text="x"), "boom")), settings, clock)
    assert await failing.run_once() == 1
    async with sm() as s:
        row = (await s.execute(select(OutboxMessage))).scalar_one()
    assert row.status == "pending" and row.attempt_count == 1 and row.next_attempt_at > clock.now
    assert await failing.run_once() == 0  # not due yet

    clock.now = row.next_attempt_at
    bot = RecordingBot()
    assert await OutboxWorker(sm, bot, settings, clock).run_once() == 1
    assert bot.sent == [(10, "📢 Xabar")]
    async with sm() as s:
        row = (await s.execute(select(OutboxMessage))).scalar_one()
    assert row.status == "sent" and row.sent_at is not None


async def test_gives_up_after_max_attempts(tickets, sm, settings, clock):
    from app.workers.outbox_worker import MAX_ATTEMPTS

    await tickets.touch_user(10, None, "A")
    await BroadcastService(sm, settings, clock).create("Xabar")
    worker = OutboxWorker(sm, FailingBot(TelegramNetworkError(SendMessage(chat_id=10, text="x"), "boom")), settings, clock)
    for _ in range(MAX_ATTEMPTS):
        await worker.run_once()
        async with sm() as s:
            row = (await s.execute(select(OutboxMessage))).scalar_one()
        clock.now = row.next_attempt_at
    assert row.status == "failed" and row.attempt_count == MAX_ATTEMPTS


async def test_pending_broadcast_survives_restart_and_is_sent_once(tickets, sm, settings, clock):
    await tickets.touch_user(10, None, "A")
    await BroadcastService(sm, settings, clock).create("Xabar")
    bot = RecordingBot()
    assert await OutboxWorker(sm, bot, settings, clock).run_once() == 1  # "new process"
    assert await OutboxWorker(sm, bot, settings, clock).run_once() == 0
    assert len(bot.sent) == 1


async def test_two_workers_never_double_send(tickets, sm, settings, clock):
    for tg in range(1, 40):
        await tickets.touch_user(tg, None, "U")
    await BroadcastService(sm, settings, clock).create("Xabar")
    bot = RecordingBot()
    workers = [OutboxWorker(sm, bot, settings, clock) for _ in range(3)]
    for _ in range(3):
        await asyncio.gather(*(w.run_once() for w in workers))
    assert len(bot.sent) == len({c for c, _ in bot.sent}) == 39


async def test_broadcast_html_is_escaped(tickets, sm, settings, clock):
    await tickets.touch_user(10, None, "A")
    await BroadcastService(sm, settings, clock).create("<b>Diqqat</b> & e’lon")
    bot = RecordingBot()
    await OutboxWorker(sm, bot, settings, clock).run_once()
    assert bot.sent == [(10, "📢 &lt;b&gt;Diqqat&lt;/b&gt; &amp; e’lon")]
