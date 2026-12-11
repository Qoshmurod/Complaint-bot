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


class DialogWrite(StatesGroup):
    # Citizen pressed "write about this appeal" in My appeals: every message goes to
    # that appeal until they press "Tugatish".
    message = State()
