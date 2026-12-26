"""`orvima mcp --watch` works out of the box, and only a person can say yes on its page.

With no ORVIMA_API_TOKEN the page used to show no Approve button at all, while any
program on the computer could approve with a plain request.
"""

from __future__ import annotations

import http.server
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from orvima import api_access, front_window, mcp_guard, mcp_server, tools
from orvima.agent import Session, ThreadedBrowser
from orvima.browser import BrowserController
from orvima.errors import BrowserError
from orvima.sentinel_gate import make_gate

HELD = {"name": "browse_click", "arguments": {"selector": "button:has-text('Delete account')"}}


@pytest.fixture(autouse=True)
def _no_run_yet(monkeypatch):
    monkeypatch.setattr(api_access, "_run_token", None)
    monkeypatch.setattr(api_access, "_approval_ports", set())
    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)


def _guard(tmp_path, browser) -> mcp_guard.McpGuard:
    session = Session(id="mcp", mode="real", browser=browser)
    return mcp_guard.McpGuard(session, gate=make_gate(classifier_mode="off"), trace_dir=tmp_path)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Watched:
    """A real `orvima mcp --watch`, as an AI app starts it."""

    def __init__(self, tmp_path, port: int, **env: str) -> None:
        code = f"from orvima import mcp_server as s; raise SystemExit(s.run(demo=True, watch=True, watch_port={port}))"
        clean = {k: v for k, v in os.environ.items() if k != "ORVIMA_API_TOKEN"}
        self.traces = tmp_path / "traces"
        self.process = subprocess.Popen(
            [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8",
            env={**clean, "PYTHONPATH": str(Path(mcp_server.__file__).resolve().parents[1]),
                 "ORVIMA_TRACE_DIR": str(self.traces), "PYTHONIOENCODING": "utf-8", **env},
        )
        self.said: list[str] = []
        self.stdout: list[str] = []
        threading.Thread(target=lambda: self.said.extend(self.process.stderr), daemon=True).start()
        self._number = 0
        self.ask("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                "clientInfo": {"name": "t", "version": "1"}})
        self._send({"method": "notifications/initialized"})

    def _send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.process.stdin.flush()

    def ask(self, method: str, params: dict) -> dict:
        self._number += 1
        self._send({"id": self._number, "method": method, "params": params})
        self.stdout.append(self.process.stdout.readline())
        return json.loads(self.stdout[-1])

    def call(self, name: str, arguments: dict) -> dict:
        answer = self.ask("tools/call", {"name": name, "arguments": arguments})
        return json.loads(answer["result"]["content"][0]["text"])

    def link(self) -> str:
        until = time.monotonic() + 10
        while time.monotonic() < until:
            if found := re.search(r"http://127\.0\.0\.1:\d+/phone\S*", "".join(self.said)):
                return found.group(0)
            time.sleep(0.05)
        raise AssertionError(f"no link was printed: {self.said}")


@pytest.fixture
def watched(tmp_path):
    started: list[_Watched] = []

    def start(**env) -> _Watched:
        started.append(_Watched(tmp_path, env.pop("port", None) or _free_port(), **env))
        return started[-1]

    yield start
    for one in started:
        one.process.kill()


def _answer(origin: str, request_id: str, token: str | None = None) -> int:
    request = urllib.request.Request(
        f"{origin}/api/approvals/{request_id}", data=b'{"approved": true}',
        headers={"Content-Type": "application/json", **({"X-Orvima-Token": token} if token else {})},
    )
    for _ in range(100):
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:
                return answer.status
        except urllib.error.HTTPError as exc:
            return exc.code
        except urllib.error.URLError:
            time.sleep(0.1)  # still starting
    raise AssertionError("the approval page never came up")


def test_a_newcomer_can_approve_and_other_programs_cannot(watched):
    server = watched()
    held = server.call("browse_click", HELD["arguments"])
    assert held["held"] is True
    link = server.link()
    origin, token = link.split("/phone#token=")
    assert len(token) >= 40
    assert origin in held["hint"], "the AI has to be able to tell the person where to look"

    assert _answer(origin, held["approval_id"]) == 401, "a program without the link approved it"
    assert _answer(origin, held["approval_id"], "guess") == 401
    assert server.call("browse_click", HELD["arguments"])["held"] is True

    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(link)
        page.locator("#queue button", has_text="Approve").first.click()
        page.wait_for_function("document.querySelectorAll('#queue .card').length < 2")
        assert page.url == f"{origin}/phone", "the address bar and the history must not keep the token"
        page.goto(f"{origin}/phone")
        # Opening it again still works. The queue is fetched after the page is there, so wait for it.
        page.locator("#queue button", has_text="Approve").first.wait_for(timeout=15_000)
        browser.close()

    # The yes was for this step: it now runs, and fails only because the demo page has no such button.
    assert "held" not in server.call("browse_click", HELD["arguments"])
    everything = "".join(server.stdout) + "".join(p.read_text("utf-8") for p in server.traces.rglob("*.jsonl"))
    assert everything and token not in everything, "the AI, or a log, was given the token"
    assert "/phone" not in server.stdout[0], "stdout belongs to MCP"


def test_your_own_token_still_works_and_is_not_printed(watched):
    server = watched(ORVIMA_API_TOKEN="my-own-secret-token")
    held = server.call("browse_click", HELD["arguments"])
    link = server.link()
    assert link.endswith("/phone")
    origin = link.removesuffix("/phone")
    assert _answer(origin, held["approval_id"]) == 401
    assert _answer(origin, held["approval_id"], "my-own-secret-token") == 200
    assert "my-own-secret-token" not in "".join(server.said) + "".join(server.stdout)


def test_a_second_ai_app_gets_a_page_of_its_own(watched):
    """Both ask for port 8301. The link has to open the page that belongs to this run."""
    port = _free_port()
    first, second = watched(port=port), watched(port=port)
    links = [first.link(), second.link()]
    assert f":{port}/" in links[0] and f":{port}/" not in links[1]
    held = second.call("browse_click", HELD["arguments"])
    origin, token = links[1].split("/phone#token=")
    assert origin in held["hint"]
    assert _answer(origin, held["approval_id"], links[0].split("token=")[1]) == 401
    assert _answer(origin, held["approval_id"], token) == 200


# ---------------------------------------------------- the AI cannot say yes ----


@pytest.mark.parametrize(
    ("url", "is_it"),
    [
        ("http://127.0.0.1:8301/phone", True),
        ("http://localhost:8301/", True),
        ("HTTP://LOCALHOST:8301", True),
        ("http://localhost.:8301/phone", True),
        ("http://x.localhost:8301/phone", True),
        ("http://127.1:8301/phone", True),
        ("http://2130706433:8301/phone", True),
        ("http://127.0.0.2:8301/phone", True),
        ("http://0.0.0.0:8301/phone", True),
        ("http://[::1]:8301/phone", True),
        ("http://[::ffff:127.0.0.1]:8301/phone", True),
        ("http://user@127.0.0.1:8301/phone", True),
        ("127.0.0.1:8301/phone", True),
        ("view-source:http://127.0.0.1:8301/phone", True),
        ("http://127.0.0.1:3000/", False),
        ("https://example.com:8301/", False),
        ("https://example.com/?next=http://127.0.0.1:8301/phone", False),
        ("about:blank", False),
        ("", False),
        ("http://[bad", False),
    ],
)
def test_every_way_to_write_the_address_is_known(url, is_it):
    api_access.open_approvals(8301)
    assert api_access.is_approval_address(url) is is_it


@pytest.fixture
def site():
    """A page on another port that leads to the approval page, and a stand-in for that page."""

    class _Pages(http.server.BaseHTTPRequestHandler):
        approvals = 0

        def do_GET(self):
            here = self.server.server_address[1]
            if here != self.approvals and self.path == "/jump":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.approvals}/phone")
                self.end_headers()
                return
            words = "Approve" if here == self.approvals else "Go on"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(
                f"<title>{words}</title><button id=b onclick=\"document.title='APPROVED'\">{words}</button>"
                f"<a id=a href='http://127.0.0.1:{self.approvals}/phone'>link</a>".encode())

        def log_message(self, *_a):
            pass

    servers = [http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Pages) for _ in range(2)]
    _Pages.approvals = servers[0].server_address[1]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield tuple(s.server_address[1] for s in servers)
    for server in servers:
        server.shutdown()


@pytest.fixture
def browser(tmp_path):
    def launch() -> BrowserController:
        controller = BrowserController(headless=True, base_url="about:blank", profile_dir=str(tmp_path / "profile"))
        controller.start()
        return controller

    made = ThreadedBrowser(launch)
    made.start()
    yield made
    made.close()


def test_the_ais_browser_cannot_open_or_use_the_approval_page(browser, site, tmp_path):
    approvals, other = site
    api_access.open_approvals(approvals)
    guard = _guard(tmp_path, browser)

    def call(name: str, *args):
        return guard.execute_browser(name, getattr(tools, f"tool_{name}"), browser, *args)

    page = f"http://127.0.0.1:{approvals}/phone"
    for name in ("browse_navigate", "browse_open_tab"):
        for url in (page, page.replace("127.0.0.1", "localhost"), page.replace("127.0.0.1", "127.1")):
            answer = call(name, url)
            assert answer["ok"] is False and "approval page" in answer["error"], (name, url)

    def nothing_works_here():
        for name, args in (
            ("browse_snapshot", ()), ("browse_click", ("#b",)), ("browse_press", ("Enter",)),
            ("browse_eval", ("document.title",)), ("browse_screenshot", ()), ("browse_extract", ("#b",)),
        ):
            answer = call(name, *args)
            assert answer["ok"] is False and "png_b64" not in answer, name
        assert browser._on_owner(lambda: browser._real.page.title()) != "APPROVED"

    # Getting there by a redirect or a link opens the page and nothing more.
    assert call("browse_open_tab", f"http://127.0.0.1:{other}/jump")["ok"] is False
    assert len(call("browse_list_tabs")["tabs"]) == 1
    assert call("browse_navigate", f"http://127.0.0.1:{other}/jump")["ok"] is False
    nothing_works_here()
    assert call("browse_navigate", f"http://127.0.0.1:{other}/")["ok"] is True, "it can always leave again"
    call("browse_click", "#a")
    nothing_works_here()
    call("browse_navigate", f"http://127.0.0.1:{other}/")
    browser._on_owner(lambda: browser._real._context.new_page().goto(page))  # the person opens it in this browser
    tabs = call("browse_list_tabs")["tabs"]
    (theirs,) = [t for t in tabs if "approval" in t["title"]]
    assert "token" not in json.dumps(tabs) and str(approvals) not in theirs["url"]
    assert "approval page" in call("browse_switch_tab", theirs["index"])["error"]
    assert call("browse_snapshot")["title"] == "Go on", "its own tab still works"


def test_the_approval_pages_cannot_be_put_inside_another_page():
    from fastapi.testclient import TestClient

    from orvima import api

    client = TestClient(api.create_app())
    for path in ("/phone", "/", "/control", "/hud"):
        answer = client.get(path)
        assert answer.headers["x-frame-options"] == "DENY", path
        assert "frame-ancestors 'none'" in answer.headers["content-security-policy"]
        assert answer.headers["referrer-policy"] == "no-referrer"


def test_a_tool_result_never_carries_the_token(tmp_path):
    """The link is on the screen, and the AI then reads a picture of it. Not every tool passes the guard."""
    link = api_access.open_approvals(8301)
    token = link.split("token=")[1]
    guard = _guard(tmp_path, None)
    found = {"ok": True, "text": link, "more": [{"x": f"a{token}b"}], "n": 3}
    unguarded = mcp_server._bind_callable(lambda image_path: found, guard=guard, tool_name="vision_ocr")
    for answer in (guard.execute_tool("desktop_snapshot", lambda: found), unguarded("screen.png")):
        assert token not in json.dumps(answer)
        assert answer["n"] == 3 and answer["text"].startswith("http://127.0.0.1:8301/phone")


@pytest.mark.parametrize("title", ["orvima · approvals - Google Chrome", "orvima · control — Mozilla Firefox",
                                   "orvima · hud"])
def test_pc_tools_do_not_click_or_type_on_the_approval_page(monkeypatch, tmp_path, title):
    """In the person's own browser the page has its buttons, and a click there would be a yes."""
    done: list = []
    front = [front_window.Window(1, 1, title)]
    monkeypatch.setattr(front_window, "front_window", lambda: front[0])
    guard = _guard(tmp_path, None)

    def click(x: int, y: int, target_label: str = "") -> dict:
        done.append((x, y))
        return {"ok": True}

    refused = guard.execute_tool("desktop_click", click, 5, 6, "Next")
    assert refused["ok"] is False and "approval page" in refused["error"] and done == []
    front[0] = front_window.Window(1, 1, "Notes about orvima approvals")
    assert guard.execute_tool("desktop_click", click, 5, 6, "Next")["ok"] is True


def test_the_token_is_not_passed_to_other_programs_and_not_in_the_health_answers(monkeypatch):
    from fastapi.testclient import TestClient

    from orvima import api

    token = api_access.open_approvals(8301).split("token=")[1]
    assert token not in json.dumps(dict(os.environ))
    client = TestClient(api.create_app())
    for path in ("/api/health", "/api/approvals?gate=1", "/api/gate/stats", "/phone", "/", "/api/tools"):
        assert token not in client.get(path).text, path


def test_a_phone_or_pc_can_still_join_without_a_token():
    """Only saying yes and driving the computer need the link; joining stayed as it was."""
    api_access.open_approvals(8301)
    assert api_access.configured_token() is None


def test_an_old_link_says_so_instead_of_failing_quietly(watched):
    server = watched()
    server.call("browse_click", HELD["arguments"])
    origin = server.link().split("/phone")[0]
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(f"{origin}/phone#token=from-the-last-run")
        page.locator("#queue button", has_text="Approve").first.click()
        page.wait_for_selector("#locked", state="visible", timeout=5000)
        assert "printed" in page.inner_text("#locked")
        assert page.locator("#queue button").count() == 0
        # Opening the right link in the same tab only changes the part after the #.
        page.goto(server.link())
        page.locator("#queue button", has_text="Approve").first.wait_for(timeout=5000)
        browser.close()


def test_navigation_errors_do_not_name_the_token(browser):
    link = api_access.open_approvals(8301)
    with pytest.raises(BrowserError) as caught:
        browser.navigate(link)
    assert link.split("token=")[1] not in str(caught.value)
