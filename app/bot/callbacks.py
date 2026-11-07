from aiogram.filters.callback_data import CallbackData


class VisitorCb(CallbackData, prefix="v"):
    action: str  # yes | back | ok | edit | cancel | tgname
    rid: str = ""  # draft creation_request_id (hex)


class TicketCb(CallbackData, prefix="t"):
    id: int


class AdminCb(CallbackData, prefix="a"):
    action: str  # menu | stats | today | bc | send | cancel


class FaqCb(CallbackData, prefix="f"):
    key: str  # menu | list | nodm | price | weekend | hours | location
