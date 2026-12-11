import pytest

from bot.handlers import admin, appeal, dialog, start, status


@pytest.fixture(autouse=True)
def detach_routers():
    """Module-level routers can be attached to only one Dispatcher; reset between tests."""
    yield
    for mod in (admin, appeal, dialog, start, status):
        mod.router._parent_router = None
    dialog.fallback_router._parent_router = None
