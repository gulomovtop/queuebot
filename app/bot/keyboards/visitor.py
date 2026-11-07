from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from app.bot import messages_uz as msg
from app.bot.callbacks import FaqCb, TicketCb, VisitorCb


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=msg.BTN_TAKE), KeyboardButton(text=msg.BTN_MY_TICKETS)],
            [KeyboardButton(text=msg.BTN_ASK_DOCTOR), KeyboardButton(text=msg.BTN_CONTACT)],
        ],
        resize_keyboard=True,
    )


def gate() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=msg.BTN_YES, callback_data=VisitorCb(action="yes").pack())],
            [InlineKeyboardButton(text=msg.BTN_BACK, callback_data=VisitorCb(action="back").pack())],
        ]
    )


def name_step(offer_telegram_name: bool) -> InlineKeyboardMarkup:
    rows = []
    if offer_telegram_name:
        rows.append(
            [InlineKeyboardButton(text=msg.BTN_USE_TG_NAME, callback_data=VisitorCb(action="tgname").pack())]
        )
    rows.append([InlineKeyboardButton(text=msg.BTN_CANCEL, callback_data=VisitorCb(action="cancel").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm(rid: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=msg.BTN_CONFIRM, callback_data=VisitorCb(action="ok", rid=rid).pack()),
                InlineKeyboardButton(text=msg.BTN_EDIT, callback_data=VisitorCb(action="edit", rid=rid).pack()),
            ],
            [InlineKeyboardButton(text=msg.BTN_CANCEL, callback_data=VisitorCb(action="cancel").pack())],
        ]
    )


def my_tickets(tickets) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🎟️ №{t.number_text}", callback_data=TicketCb(id=t.id).pack())]
            for t in tickets
        ]
    )


def ask_doctor(doctor_dm_url: str | None) -> InlineKeyboardMarkup:
    """First level: exactly two options. Both are always visible."""
    if doctor_dm_url:
        # Opens the doctor's own Telegram chat; the bot is not an intermediary.
        write = InlineKeyboardButton(text=msg.BTN_WRITE_DOCTOR, url=doctor_dm_url)
    else:
        # DOCTOR_TELEGRAM_USERNAME is not configured: keep the button, explain when pressed.
        write = InlineKeyboardButton(text=msg.BTN_WRITE_DOCTOR, callback_data=FaqCb(key="nodm").pack())
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=msg.BTN_FAQ, callback_data=FaqCb(key="list").pack())],
            [write],
        ]
    )


def faq_questions() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=label, callback_data=FaqCb(key=key).pack())]
        for key, label in msg.FAQ_ITEMS
    ]
    rows.append([InlineKeyboardButton(text=msg.BTN_BACK, callback_data=FaqCb(key="menu").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)
