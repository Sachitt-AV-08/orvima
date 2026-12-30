"""A real browser session on the one engine: the same questions, the same stop, and no AI for a proved job."""

from __future__ import annotations

import threading
import time

import pytest

from orvima.agent import AgentLoop, Session
from orvima.engine import in_session
from orvima.engine.routes import everything
from orvima.sentinel_gate import GateResult


class Page:
    """A form with a name, a city and a Send button."""

    def __init__(self) -> None:
        self.held = {"e1": "", "e2": ""}
        self.sent = 0

    def snapshot(self) -> dict:
        items = [{"ref": r, "tag": "input", "type": "text", "label": n} for r, n in (("e1", "Name"), ("e2", "City"))]
        return {"url": "https://example.com/form", "title": "Form", "body": "",
                "items": [*items, {"ref": "e3", "tag": "button", "label": "Send"}]}

    def eval(self, _js: str) -> dict:
        return {"result": dict(self.held)}

    def fill(self, selector: str, text: str) -> dict:
        ref = next(r for r in self.held if r in selector)
        self.held[ref] = text
        return {"value": text, "verified": True}

    def click(self, selector: str) -> dict:
        self.sent += 1
        return {"verified": True}

    def words_on_target(self, _selector: str) -> list[str]:
        return ["Send"]

    def screenshot(self) -> dict:
        return {"png_b64": ""}


class Planner:
    wants_page = True

    def __init__(self, *steps: dict) -> None:
        self.steps, self.told = list(steps), []

    def decide(self, goal: str, history: list[dict]) -> dict:
        self.told.append((goal, [row["tool"] for row in history]))
        return self.steps.pop(0) if self.steps else {"done": True, "summary": "filled"}


class Gate:
    """Holds every press."""

    def __init__(self) -> None:
        self.asked, self.open = [], []

    def check(self, tool, args, **_) -> GateResult:
        held = tool == "browse_click"
        return GateResult(allowed=not held, pending=held, risk="outward", reason="sends")

    def request_approval(self, _session, tool, args, _result, _page) -> str:
        self.asked.append((tool, args))
        self.open.append(type("Request", (), {"id": "r1"})())
        return "r1"

    def pending(self, _session) -> list:
        return self.open

    def lapsed(self, _request) -> bool:
        return False

    def withdraw(self, _request) -> None:
        self.open.clear()

    def revalidate(self, *_, **__) -> GateResult:
        return GateResult(allowed=True)


GOAL = "write Asha in Name and Pune in City"
FILL = ({"tool": "browse_fill", "args": {"ref": "e1", "text": "Asha"}},
        {"tool": "browse_fill", "args": {"ref": "e2", "text": "Pune"}})
SEND = {"tool": "browse_click", "args": {"ref": "e3"}}


@pytest.fixture(autouse=True)
def one(monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_ENGINE", "one")
    monkeypatch.setenv("ORVIMA_WORK_DB", str(tmp_path / "work.sqlite3"))
    monkeypatch.setenv("ORVIMA_RECIPES_DIR", str(tmp_path / "none"))


def _loop(page: Page, planner: Planner, **options) -> AgentLoop:
    return AgentLoop(Session(id="s1", mode="test", browser=page), planner=planner, **options)


def test_it_is_off_unless_asked_for(monkeypatch):
    for value, on in (("one", True), ("ONE ", True), ("", False), ("0", False), ("yes", False)):
        monkeypatch.setenv("ORVIMA_ENGINE", value)
        assert in_session.wanted() is on
    monkeypatch.delenv("ORVIMA_ENGINE")
    assert not in_session.wanted()


def test_a_proved_job_runs_again_with_other_words_and_no_ai():
    first = _loop(Page(), Planner(*FILL)).run(GOAL)
    assert first["ok"] and first["proved"] and not first["from_memory"]
    page, planner = Page(), Planner()
    again = _loop(page, planner).run("write Ravi in Name and New Delhi in City")
    assert again["ok"] and again["from_memory"] and again["asked_ai"] == 0
    assert planner.told == []
    assert page.held == {"e1": "Ravi", "e2": "New Delhi"}


def test_a_goal_that_is_not_only_the_users_words_is_not_remembered():
    assert _loop(Page(), Planner(*FILL), remembers=False).run(GOAL)["ok"]
    assert everything() == []


def test_the_first_look_is_given_to_a_planner_that_reads_pages():
    planner = Planner(*FILL)
    _loop(Page(), planner).run(GOAL)
    assert planner.told[0] == (GOAL, ["look"])


def test_a_held_press_waits_for_the_person():
    for says, sent in ((True, 1), (False, 0)):
        page, gate = Page(), Gate()
        loop = _loop(page, Planner(SEND), gate=gate, approval_timeout=10)
        loop.resolve_approval("r1", says)
        result = loop.run("press Send")
        assert page.sent == sent
        assert result["ok"] is says and bool(result.get("denied")) is not says
        assert loop.session.status == ("done" if says else "denied")
        assert gate.asked[0][1]["target_label"] == "Send"


def test_a_cancel_while_paused_ends_it_and_nothing_runs():
    page = Page()
    loop = _loop(page, Planner(*FILL))
    begin = loop.session.begin
    loop.session.begin = lambda: (begin(), loop.session.pause())
    out: dict = {}
    run = threading.Thread(target=lambda: out.update(loop.run(GOAL)))
    run.start()
    time.sleep(0.3)
    loop.session.status = "cancelled"
    run.join(5)
    assert not run.is_alive()
    assert out["ok"] is False and loop.session.status == "cancelled"
    assert page.held == {"e1": "", "e2": ""}
