import pytest

from bot.handlers import access, admin, appeal, dialog, start, stats, status


@pytest.fixture(autouse=True)
def detach_routers():
    """Module-level routers can be attached to only one Dispatcher; reset between tests."""
    yield
    for mod in (access, admin, appeal, dialog, start, stats, status):
        mod.router._parent_router = None
    dialog.fallback_router._parent_router = None


@pytest.fixture(autouse=True)
def isolated_cwd(tmp_path, monkeypatch):
    """Relative paths (data/files) land in a temp dir, never in the repository."""
    monkeypatch.chdir(tmp_path)
