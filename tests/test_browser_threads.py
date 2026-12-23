"""A session's browser is reached from several threads and one profile opens once."""

from __future__ import annotations

import threading

import pytest

from orvima import agent
from orvima.agent import LazyBrowser, SessionStore, ThreadedBrowser
from orvima.errors import BrowserError


class _ThreadBound:
    """Refuses any thread but its own, as Playwright does."""

    def __init__(self) -> None:
        self.owner = threading.get_ident()
        self.closed = False

    def _check(self) -> None:
        assert threading.get_ident() == self.owner, "called from another thread"

    @property
    def url(self) -> str:
        self._check()
        return "https://x.test/"

    def snapshot(self) -> dict:
        self._check()
        return {"items": []}

    def fail(self) -> None:
        raise BrowserError("no such element")

    def close(self) -> None:
        self._check()
        self.closed = True


def _elsewhere(fn):
    out: list = []
    thread = threading.Thread(target=lambda: out.append(fn()))
    thread.start()
    thread.join(5)
    return out[0]


def test_any_thread_may_use_it():
    browser = ThreadedBrowser(_ThreadBound)
    browser.start()
    assert browser.snapshot() == {"items": []}
    assert _elsewhere(browser.snapshot) == {"items": []}
    assert _elsewhere(lambda: browser.url) == "https://x.test/"
    with pytest.raises(BrowserError, match="no such element"):
        browser.fail()
    _elsewhere(browser.close)
    assert browser._real.closed
    with pytest.raises(BrowserError, match="closed"):
        browser.snapshot()


def test_a_failed_launch_is_reported_when_it_happens():
    def boom():
        raise BrowserError("no browser found")

    with pytest.raises(BrowserError, match="no browser found"):
        ThreadedBrowser(boom).start()


@pytest.fixture
def store(monkeypatch):
    monkeypatch.delenv("ORVIMA_ATTACH", raising=False)

    def make(mode, start_url=""):
        browser = ThreadedBrowser(_ThreadBound)
        browser.start()
        return browser

    monkeypatch.setattr(agent, "_make_browser", make)
    store = SessionStore()
    yield store
    store.close_all()


def test_a_finished_session_hands_over_the_profile(store):
    first = store.create("real")
    first.status = "done"
    second = store.create("real")
    assert first.browser._closed and not second.browser._closed


def test_a_session_in_use_keeps_its_browser(store):
    first = store.create("real")
    first.status = "running"
    with pytest.raises(BrowserError, match="still using the browser"):
        store.create("real")
    assert not first.browser._closed


def test_mcp_uses_the_browser_the_session_already_has(store):
    sess = store.create("real")
    assert LazyBrowser(sess).resolve() is sess.browser
