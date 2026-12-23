"""Split requests in real browsers, with only the model's answers scripted."""
from __future__ import annotations

import http.server
import json
import re
import threading
import time
from pathlib import Path

import pytest

from orvima import api
from orvima.agent import SessionStore
from orvima.browser import bundled_chromium_path, detect_channel
from orvima.crew import Crew, read_plan
from orvima.planner import LLMPlanner
from orvima.pool import SERVICES, ModelPool, Slot

pytestmark = pytest.mark.skipif(
    not detect_channel() and not bundled_chromium_path(), reason="no browser available"
)

SENT: list[str] = []


class _Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/send"):
            SENT.append(self.path)
        city = self.path.strip("/")
        form = f"<form action='/send-{city}'><button>Send payment</button></form>"
        body = f"<title>{city}</title><p>{city} costs 42</p>{form}"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    SENT.clear()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def made(monkeypatch, site):
    store = SessionStore()
    monkeypatch.setattr(api, "store", store)
    monkeypatch.setattr(api, "_gate", None)  # puts the shared one back afterwards
    monkeypatch.setenv("ORVIMA_SENTINEL", "on")
    pool = ModelPool([Slot(s, "k", s.name, True, 0) for s in SERVICES])

    def build(tasks):
        return Crew("g", pool=pool, store=store, gate=api.get_gate(rebuild=True), judge=api.judge_session,
                    tasks=read_plan(tasks))

    yield build
    store.close_all()


def _task(city, site, press=False):
    goal = f"open {site}/{city} and " + ("press send" if press else "read the price")
    return {"id": city, "kind": "research", "goal": goal, "needs": []}


def _model(self, system, user, image=None):
    url = re.search(r"open (\S+) and", user)[1]
    if f"URL: {url}" not in user:
        return json.dumps({"tool": "browse_navigate", "args": {"url": url}})
    if "press send" in user:
        ref = re.search(r"'ref': '(\w+)'[^}]*Send payment", user)[1]
        return json.dumps({"tool": "browse_click", "args": {"ref": ref}})
    return json.dumps({"done": True, "summary": re.search(r"\w+ costs \d+", user)[0]})


def test_two_browsers_work_at_once_and_clean_up(monkeypatch, made, site):
    monkeypatch.setattr(LLMPlanner, "reply", _model)
    crew = made([_task("paris", site), _task("rome", site)])
    result = crew.run()
    assert result["status"] == "done", result
    assert [t["result"] for t in result["tasks"]] == ["paris costs 42", "rome costs 42"]
    a, b = crew.tasks
    assert a.started < b.ended and b.started < a.ended
    assert not crew._store.list()


def test_nothing_is_sent_until_the_user_says_so_for_that_page(monkeypatch, made, site):
    monkeypatch.setattr(LLMPlanner, "reply", _model)
    crew = made([_task("paris", site, press=True), _task("rome", site, press=True)]).start()
    end = time.monotonic() + 60
    while len(crew._gate.pending()) < 2 and time.monotonic() < end and not crew.ended:
        time.sleep(0.05)
    waiting = crew._gate.pending()
    assert len(waiting) == 2, crew.public()
    assert not SENT
    by_id = {t.session_id: t.id for t in crew.tasks}
    for request in waiting:
        yes = by_id[request.session_id] == "rome"
        crew._gate.resolve(request.id, yes)
        api.store.get(request.session_id)._loop.resolve_approval(request.id, yes)
    while not SENT and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(0.5)
    crew.cancel()
    while not crew.ended and time.monotonic() < end:
        time.sleep(0.05)
    assert [s.split("?")[0] for s in SENT] == ["/send-rome"]
    assert crew.tasks[0].status in ("denied", "cancelled")


def test_cancelling_takes_the_question_off_the_list(monkeypatch, made, site):
    monkeypatch.setattr(LLMPlanner, "reply", _model)
    crew = made([_task("paris", site, press=True)]).start()
    end = time.monotonic() + 60
    while not crew._gate.pending() and time.monotonic() < end and not crew.ended:
        time.sleep(0.05)
    assert crew._gate.pending()
    crew.cancel()
    while not crew.ended and time.monotonic() < end:
        time.sleep(0.05)
    assert crew.status == "cancelled" and not crew._gate.pending() and not SENT


def test_private_browsers_leave_nothing_behind(made):
    sess = api.store.create_private()
    folder = Path(sess._folder)
    assert folder.is_dir()
    api.store.delete(sess.id)
    assert not folder.exists()
