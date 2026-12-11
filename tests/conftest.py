import pytest

from bot.handlers import admin, appeal, start, status


@pytest.fixture(autouse=True)
def detach_routers():
    """Module-level routers can be attached to only one Dispatcher; reset between tests."""
    yield
    for mod in (admin, appeal, start, status):
        mod.router._parent_router = None
