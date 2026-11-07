from __future__ import annotations

import logging

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup

log = logging.getLogger(__name__)


async def edit_or_send(
    callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None
) -> None:
    """Edit the screen in place; fall back to a fresh message. Correctness never depends on the edit."""
    message = callback.message
    if message is not None and hasattr(message, "edit_text"):
        try:
            await message.edit_text(text, reply_markup=markup)
            return
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc):
                return
        except TelegramAPIError:
            log.warning("could not edit message, sending a new one")
    await callback.bot.send_message(callback.from_user.id, text, reply_markup=markup)


async def remove_keyboard(callback: CallbackQuery) -> None:
    message = callback.message
    if message is not None and hasattr(message, "edit_reply_markup"):
        try:
            await message.edit_reply_markup(reply_markup=None)
        except TelegramAPIError:
            pass
