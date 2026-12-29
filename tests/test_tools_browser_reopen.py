"""A browser that has closed is opened again, and the MCP server starts without one."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from orvima import agent, mcp_server
from orvima.agent import LazyBrowser, Session, SessionStore, ThreadedBrowser
from orvima.browser import BrowserController
from orvima.errors import BrowserError


class _Fake:
    """A browser that can be closed under Orvima's hands."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.gone = False
        self.closed = 0
        self.thread = threading.get_ident()

    def snapshot(self) -> dict:
        assert threading.get_ident() == self.thread, "called from another thread"
        if self.gone:
            raise BrowserError("Target page, context or browser has been closed")
        return {"url": self.name, "title": self.name, "items": []}

    def screenshot(self) -> dict:
        return {"png_b64": ""}

    def close(self) -> None:
        self.closed += 1
        if self.gone:
            raise RuntimeError("already gone")


@pytest.fixture
def opened():
    made: list[_Fake] = []

    def factory() -> _Fake:
        made.append(_Fake(f"browser-{len(made) + 1}"))
        return made[-1]

    factory.made = made
    return factory


def test_a_closed_browser_is_opened_again_once(opened):
    browser = ThreadedBrowser(opened)
    browser.start()
    assert browser.snapshot()["title"] == "browser-1"
    opened.made[0].gone = True
    assert browser.snapshot()["title"] == "browser-2"
    assert browser.snapshot()["title"] == "browser-2"
    assert opened.made[0].closed == 1, "the old one must be let go, even if letting go fails"
    assert len(opened.made) == 2
    browser.close()
    assert opened.made[1].closed == 1


def test_it_can_happen_again_and_from_another_thread(opened):
    browser = ThreadedBrowser(opened)
    browser.start()
    for i in range(1, 4):
        opened.made[-1].gone = True
        out: list = []
        thread = threading.Thread(target=lambda out=out: out.append(browser.snapshot()["title"]))
        thread.start()
        thread.join(5)
        assert out == [f"browser-{i + 1}"]
    browser.close()


def test_a_browser_that_will_not_reopen_says_why_and_is_tried_again():
    tries: list[int] = []

    def factory():
        tries.append(1)
        if len(tries) == 2:
            raise BrowserError("no browser found")
        return _Fake(f"try-{len(tries)}")

    browser = ThreadedBrowser(factory)
    browser.start()
    browser._real.gone = True
    with pytest.raises(BrowserError, match="no browser found"):
        browser.snapshot()
    assert browser.snapshot()["title"] == "try-3"
    browser.close()


def test_a_browser_orvima_closed_itself_stays_closed(opened):
    browser = ThreadedBrowser(opened)
    browser.start()
    browser.close()
    with pytest.raises(BrowserError, match="closed"):
        browser.snapshot()
    assert len(opened.made) == 1


def test_a_browser_with_no_such_mark_is_left_alone():
    """The demo browser and other stand-ins answer to any name; only a plain True means closed."""

    class _Anything:
        def __getattr__(self, name):
            return lambda *_a, **_k: name

    made: list = []
    browser = ThreadedBrowser(lambda: made.append(_Anything()) or made[-1])
    browser.start()
    assert browser.snapshot() == "snapshot"
    assert len(made) == 1
    browser.close()


@pytest.fixture
def real(tmp_path):
    def launch() -> BrowserController:
        controller = BrowserController(headless=True, base_url="about:blank", profile_dir=str(tmp_path / "profile"))
        controller.start()
        return controller

    browser = ThreadedBrowser(launch)
    browser.start()
    yield browser
    browser.close()


def _quit(browser: ThreadedBrowser) -> BrowserController:
    """Close the browser from its own side, as its X button does."""
    first = browser._real

    def go() -> None:
        with contextlib.suppress(Exception):
            first._context.new_cdp_session(first.page).send("Browser.close")

    browser._on_owner(go)
    return first


def test_a_real_browser_that_was_closed_comes_back(real):
    first = _quit(real)
    page: dict = {}
    until = time.monotonic() + 10
    while not page and time.monotonic() < until:
        with contextlib.suppress(BrowserError):
            page = real.navigate("data:text/html,<title>Back</title>")
    assert page["title"] == "Back"
    assert first.gone is True
    assert real._real is not first


def test_the_very_next_step_after_a_close_works(real):
    """Playwright only hears that the browser closed while it is asked something."""
    _quit(real)
    assert real.snapshot()["url"] == "about:blank"


def test_a_close_that_is_heard_of_only_during_the_look_is_no_failure(real):
    controller = _quit(real)
    really = controller.check_page
    asked = []

    def late() -> bool:
        asked.append(1)
        return really() if len(asked) > 1 else False

    controller.check_page = late
    assert real.snapshot()["url"] == "about:blank"
    assert len(asked) >= 2
    assert real._real is not controller


def test_nothing_is_done_on_a_page_the_caller_has_not_seen(real):
    _quit(real)
    with pytest.raises(BrowserError, match="take a snapshot"):
        real.press("Enter")
    assert real.press("Tab")["url"] == "about:blank", "told once, the caller knows"


def test_a_close_that_is_heard_of_only_during_a_step_is_told_and_not_done_again(real):
    controller = _quit(real)
    really = controller.check_page
    asked = []

    def late() -> bool:
        asked.append(1)
        return really() if len(asked) > 1 else False

    pressed = []

    def press(key: str) -> dict:
        pressed.append(key)
        raise BrowserError("Target page, context or browser has been closed")

    controller.check_page, controller.press = late, press
    with pytest.raises(BrowserError, match="may not have been done.*take a snapshot"):
        real.press("Enter")
    assert pressed == ["Enter"] and real._real is not controller
    assert real.press("Tab")["url"] == "about:blank", "told once, the caller knows"


def test_a_closed_tab_is_replaced_by_another_tab_of_the_same_browser(real):
    real.navigate("data:text/html,<title>First</title>")
    real.open_tab("data:text/html,<title>Second</title>")
    controller = real._real
    real._on_owner(lambda: controller.page.close())
    real.screenshot()  # the live view takes these by itself, so it does not count as having looked
    with pytest.raises(BrowserError, match="take a snapshot"):
        real.press("Enter")
    assert real.snapshot()["title"] == "First"
    assert real._real is controller, "the browser itself was still there"


def test_the_only_tab_can_be_closed_too(real):
    real._on_owner(lambda: real._real.page.close())
    assert real.navigate("data:text/html,<title>New</title>")["title"] == "New"


# ------------------------------------------------------- without a browser ----


class _Server:
    """Keeps the tools it is given, so a test can call them."""

    def __init__(self, _name: str) -> None:
        self.tools: dict = {}

    def tool(self, *, name, description, annotations=None):
        return lambda fn: self.tools.setdefault(name, fn)

    async def run_stdio_async(self) -> None:
        _Server.last = self


@pytest.fixture
def serve(monkeypatch, tmp_path):
    """Run `orvima mcp` up to the point where it would listen, and hand back its tools."""
    monkeypatch.setenv("ORVIMA_TRACE_DIR", str(tmp_path))
    monkeypatch.delenv("ORVIMA_ATTACH", raising=False)
    monkeypatch.setattr(mcp_server, "_server_class", lambda: _Server)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def go(**kwargs) -> dict:
        assert mcp_server.run(**kwargs) == 0
        return _Server.last.tools

    yield go
    asyncio.set_event_loop(None)
    loop.close()


def test_the_server_starts_and_works_without_a_browser(serve, monkeypatch, capsys):
    def none(*_a, **_k):
        raise BrowserError("no browser is installed")

    monkeypatch.setattr(agent, "_make_browser", none)
    offered = serve()
    assert "starting without a browser. no browser is installed" in capsys.readouterr().err
    assert {"math_solve", "mail_draft", "browse_click", "media_generate_image"} <= set(offered)
    assert offered["math_solve"](expression="2x + 3 = 7")["solutions"] == ["2"]
    # A browse_ tool still says what is wrong, and does not end the server.
    for answer in (
        offered["browse_snapshot"](), offered["browse_click"](selector="#b"), offered["browse_press"](key="Enter")
    ):
        assert answer["ok"] is False and "no browser is installed" in answer["error"]
    assert offered["math_solve"](expression="x = 3")["ok"] is True


def test_the_browser_is_opened_when_it_becomes_possible(serve, monkeypatch):
    tries: list[str] = []

    def second_time_lucky(mode, _start_url=""):
        tries.append(mode)
        if len(tries) == 1:
            raise BrowserError("the profile is in use")
        browser = ThreadedBrowser(lambda: _Fake("late"))
        browser.start()
        return browser

    monkeypatch.setattr(agent, "_make_browser", second_time_lucky)
    offered = serve()
    assert offered["browse_snapshot"]()["title"] == "late"
    assert offered["browse_snapshot"]()["title"] == "late"
    assert tries == ["real", "real"]


def test_other_failures_are_not_hidden(serve, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("a bug, not a missing browser")

    monkeypatch.setattr(agent, "_make_browser", broken)
    with pytest.raises(RuntimeError, match="a bug"):
        serve()


def test_every_tool_group_shares_the_browser_that_opened_late(monkeypatch):
    """One profile opens once: a second browser on it fails, so reading the screen must use the first."""
    made: list = []
    monkeypatch.setattr(agent, "_make_browser", lambda *_a: made.append(_Fake("only")) or made[-1])
    session = Session(id="s", mode="real", browser=None)
    browse_tools, screen_reader = LazyBrowser(session), LazyBrowser(session)
    browse_tools.resolve()
    screen_reader.resolve()
    assert len(made) == 1
    assert session.browser is made[0], "the live view and the MCP resources read it from the session"


def test_a_session_store_still_reports_a_missing_browser(monkeypatch):
    def none(*_a, **_k):
        raise BrowserError("no browser is installed")

    monkeypatch.setattr(agent, "_make_browser", none)
    with pytest.raises(BrowserError):
        SessionStore().create("real")


class _Client:
    """The smallest AI app: starts `orvima mcp` and speaks to it over stdin and stdout."""

    def __init__(self, tmp_path, demo: bool, **env: str) -> None:
        code = f"from orvima import mcp_server as s; raise SystemExit(s.run(demo={demo}, packs='browse,compute'))"
        source = Path(mcp_server.__file__).resolve().parents[1]
        self.process = subprocess.Popen(
            [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8",
            env={**os.environ, "PYTHONPATH": str(source), "ORVIMA_TRACE_DIR": str(tmp_path), **env},
        )
        hello = {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
        assert self.ask(1, "initialize", hello)["result"]["serverInfo"]
        self._send({"method": "notifications/initialized"})

    def _send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.process.stdin.flush()

    def ask(self, number: int, method: str, params: dict) -> dict:
        self._send({"id": number, "method": method, "params": params})
        return json.loads(self.process.stdout.readline())


def test_a_real_server_with_no_browser_on_the_computer_answers(tmp_path):
    client = _Client(
        tmp_path, demo=False, ORVIMA_BROWSER="chromium", PLAYWRIGHT_BROWSERS_PATH=str(tmp_path / "none"),
        ORVIMA_PROFILE=str(tmp_path / "profile"), ORVIMA_HEADLESS="1", ORVIMA_ATTACH="",
    )
    try:
        answer = client.ask(2, "tools/call", {"name": "math_solve", "arguments": {"expression": "2x + 3 = 7"}})
        assert '"2"' in answer["result"]["content"][0]["text"]
        answer = client.ask(3, "tools/call", {"name": "browse_snapshot", "arguments": {}})
        assert "could not start a browser" in answer["result"]["content"][0]["text"]
    finally:
        client.process.kill()


def test_the_server_ends_when_the_ai_app_closes(tmp_path):
    """One left running keeps the browser profile, and the next one then starts without a browser."""
    client = _Client(tmp_path, demo=True)
    client.process.stdin.close()
    try:
        assert client.process.wait(timeout=15) == 0
    except subprocess.TimeoutExpired:
        pytest.fail("the server was still running 15 seconds after its AI app closed")
    finally:
        client.process.kill()
