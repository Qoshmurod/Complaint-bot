from aiogram.fsm.state import State, StatesGroup


class AppealForm(StatesGroup):
    region = State()
    district = State()
    appeal_type = State()
    full_name = State()
    phone = State()
    body = State()
    attachments = State()
    confirm = State()
