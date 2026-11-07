"""All user-facing (Uzbek, Latin script) strings. Handlers must not hold literals."""
from __future__ import annotations

import html
from datetime import date

from app.config import Settings


def esc(value: object) -> str:
    """Escape user-provided text for Telegram HTML parse mode."""
    return html.escape(str(value), quote=False)


def format_date(d: date) -> str:
    """DD.MM.YY, e.g. 06.10.26."""
    return d.strftime("%d.%m.%y")


# ---- Buttons -----------------------------------------------------------------------------
BTN_TAKE = "📋 Navbat olish"
BTN_MY_TICKETS = "🎫 Mening navbatim"
BTN_ASK_DOCTOR = "💬 Shifokorga savol"
BTN_CONTACT = "📞 Bog‘lanish"
BTN_YES = "✅ Ha"
BTN_BACK = "⬅️ Ortga"
BTN_USE_TG_NAME = "👤 Telegramdagi ismimni ishlatish"
BTN_CANCEL = "❌ Bekor qilish"
BTN_CONFIRM = "✅ Tasdiqlash"
BTN_EDIT = "✏️ Tahrirlash"

BTN_ADMIN_STATS = "📊 Statistika"
BTN_ADMIN_TODAY = "📋 Bugungi navbat"
BTN_ADMIN_BROADCAST = "📢 Broadcast"
BTN_SEND = "✅ Yuborish"
BTN_FAQ = "❓ Ko‘p beriladigan savollar"
BTN_WRITE_DOCTOR = "👨‍⚕️ Shifokorga yozish"

# ---- Visitor -----------------------------------------------------------------------------
MAIN_MENU = (
    "🏥 Shifokor qabuliga navbat\n\n"
    "Navbat raqamini bot orqali olishingiz mumkin.\n\n"
    "⚠️ Shoshilinch tibbiy yordam kerak bo‘lsa, navbat kutmang.\n"
    "Darhol tibbiyot xodimiga yoki tez yordamga murojaat qiling."
)
ASK_SURE = "Bugungi navbatni olishga ishonchingiz komilmi?"
ASK_NAME = "👤 Navbat kim uchun olinmoqda?\n\nBemorning ism va familiyasini kiriting."
NAME_INVALID = (
    "❗ Ism noto‘g‘ri. Iltimos, bemorning ism va familiyasini harflar bilan kiriting."
)
TG_NAME_INVALID = "❗ Telegramdagi ism mos kelmadi. Iltimos, ism va familiyani o‘zingiz kiriting."
CANCELLED = "Bekor qilindi."
DRAFT_EXPIRED = "Bu so‘rov eskirgan. Iltimos, navbat olishni qaytadan boshlang."
LIMIT_REACHED = "Siz bugun uchun 3 ta navbat oldingiz. Bugun yangi navbat olish mumkin emas."
NOT_FOUND = "Navbat topilmadi."
NO_TICKETS = "Sizda bugun navbat yo‘q."


def confirm_details(name: str) -> str:
    return (
        "📋 Ma’lumotlarni tekshiring:\n\n"
        f"👤 Bemor: {esc(name)}\n\n"
        "Ma’lumotlar to‘g‘rimi?"
    )


def ticket_body(ticket) -> str:
    """Number, date and patient only."""
    return (
        f"🎟️ Navbat №{ticket.number_text}\n"
        f"📅 {format_date(ticket.queue_date)}\n\n"
        f"👤 Bemor: {esc(ticket.patient_name)}"
    )


def ticket_card(ticket) -> str:
    return f"🎟️ Sizning navbat raqamingiz:\n\n{ticket_body(ticket)}"


def my_tickets(tickets) -> str:
    if not tickets:
        return NO_TICKETS
    return "\n\n".join(ticket_body(t) for t in tickets)


def contact_info(settings: Settings) -> str:
    if settings.doctor_contact:
        return f"📞 Bog‘lanish\n\n{esc(settings.doctor_contact)}"
    return "📞 Bog‘lanish ma’lumotlari hozircha kiritilmagan."


def broadcast_message(text: str) -> str:
    return f"📢 {esc(text)}"


# ---- Admin -------------------------------------------------------------------------------
ADMIN_PANEL = "🛠 Admin paneli"
ACCESS_DENIED = "⛔ Ruxsat yo‘q."
ASK_BROADCAST_TEXT = "📢 Barcha foydalanuvchilarga yuboriladigan xabar matnini yuboring."
BROADCAST_TEXT_INVALID = "Iltimos, xabarni matn ko‘rinishida yuboring (4000 belgigacha)."


def stats_screen(today: int, total: int) -> str:
    return f"📊 Statistika\n\nBugungi navbat: {today} ta\nJami navbatlar: {total} ta"


TELEGRAM_MESSAGE_LIMIT = 4000  # Telegram caps a message at 4096 characters


def todays_queue_screens(tickets) -> list[str]:
    """Today's patients only, in queue order; split into several messages if the list is long."""
    header = "📋 Bugungi navbat"
    if not tickets:
        return [f"{header}\n\nBugun hali navbat olinmagan."]
    first = f"{header}\n\nJami: {len(tickets)} ta\n"
    lines = [f"{t.queue_number}. {esc(t.patient_name)}" for t in tickets]
    screens, current = [], first
    for line in lines:
        if len(current) + len(line) + 1 > TELEGRAM_MESSAGE_LIMIT:
            screens.append(current)
            current = ""
        current += "\n" + line
    screens.append(current)
    return [screen.strip() for screen in screens]


def broadcast_preview(text: str, count: int) -> str:
    return (
        "📢 Xabar ko‘rinishi:\n\n"
        f"{broadcast_message(text)}\n\n"
        f"Qabul qiluvchilar: {count} ta foydalanuvchi"
    )


def broadcast_queued(count: int) -> str:
    return f"✅ Xabar yuborishga qo‘yildi. Qabul qiluvchilar: {count} ta."


# ---- FAQ ---------------------------------------------------------------------------------
ASK_DOCTOR_MENU = "💬 Shifokorga savol"
FAQ_LIST = "❓ Ko‘p beriladigan savollar"
DOCTOR_DM_NOT_SET = "Shifokorning Telegram manzili hali sozlanmagan. Iltimos, “Bog‘lanish” bo‘limidan foydalaning."
FAQ_NOT_SET = "Bu ma’lumot hozircha kiritilmagan. Iltimos, shifokorga to‘g‘ridan-to‘g‘ri yozing."
FAQ_ITEMS = [
    ("price", "💰 Qabul narxi qancha?"),
    ("weekend", "📅 Shanba/Yakshanba ishlaysizmi?"),
    ("hours", "🕐 Qabul vaqti qanday?"),
    ("location", "📍 Qayerda qabul qilasiz?"),
]


def faq_answer(key: str, settings: Settings) -> str | None:
    """Static answer from configuration; None for an unknown key."""
    answers = {
        "price": settings.faq_price,
        "weekend": settings.faq_weekend,
        "hours": settings.faq_hours,
        "location": settings.faq_location,
    }
    if key not in answers:
        return None
    question = dict(FAQ_ITEMS)[key]
    return f"{question}\n\n{esc(answers[key]) if answers[key] else FAQ_NOT_SET}"
