from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot import messages_uz as msg
from app.bot.callbacks import AdminCb


def _btn(text: str, action: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=AdminCb(action=action).pack())


def panel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn(msg.BTN_ADMIN_STATS, "stats")],
            [_btn(msg.BTN_ADMIN_TODAY, "today")],
            [_btn(msg.BTN_ADMIN_BROADCAST, "bc")],
        ]
    )


def back_to_panel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn(msg.BTN_BACK, "menu")]])


def broadcast_preview() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_btn(msg.BTN_SEND, "send"), _btn(msg.BTN_CANCEL, "cancel")]]
    )
