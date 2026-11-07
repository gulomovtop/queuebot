from aiogram.fsm.state import State, StatesGroup


class TicketForm(StatesGroup):
    gate = State()
    name = State()
    confirm = State()


class BroadcastForm(StatesGroup):
    text = State()
    preview = State()
