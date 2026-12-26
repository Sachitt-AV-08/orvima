"""One session has one browser, so it has one run."""

from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient

from orvima import agent, api


class Slow:
    """Scrolls for ever, one step at a time, and counts the steps of each goal."""

    steps: dict[str, int] = {}
    go = threading.Event()

    def decide(self, goal, _history):
        self.steps[goal] = self.steps.get(goal, 0) + 1
        self.go.wait(10)
        time.sleep(0.02)
        return {"tool": "browse_scroll", "args": {"direction": "down"}}


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(agent, "planner_for", lambda _mode: Slow(), raising=False)
    monkeypatch.setattr("orvima.planner.planner_for", lambda _mode: Slow())
    Slow.steps, Slow.go = {}, threading.Event()
    client = TestClient(api.create_app())
    sess = client.post("/api/sessions", json={"mode": "demo"}).json()["session"]["id"]
    yield client, f"/api/sessions/{sess}"
    Slow.go.set()
    client.delete(f"/api/sessions/{sess}")


def _until(true, seconds=5.0):
    end = time.monotonic() + seconds
    while not true() and time.monotonic() < end:
        time.sleep(0.02)
    return true()


def test_a_second_request_waits_for_the_first(web):
    client, session = web
    assert client.post(f"{session}/goal", json={"goal": "first"}).status_code == 200
    assert _until(lambda: Slow.steps.get("first"))
    refused = client.post(f"{session}/goal", json={"goal": "second"})
    assert refused.status_code == 409 and "still working" in refused.json()["detail"]
    client.post(f"{session}/control", json={"action": "pause"})
    assert client.get(f"{session}/result").json()["done"] is False


def test_a_cancelled_run_does_not_come_back_with_the_next(web):
    client, session = web
    client.post(f"{session}/goal", json={"goal": "first"})
    assert _until(lambda: Slow.steps.get("first"))
    client.post(f"{session}/control", json={"action": "cancel"})
    threading.Timer(0.2, Slow.go.set).start()
    assert client.post(f"{session}/goal", json={"goal": "second"}).status_code == 200
    assert _until(lambda: Slow.steps.get("second", 0) > 2)
    assert Slow.steps["first"] == 1


def test_resume_does_not_undo_cancel(web):
    client, session = web
    client.post(f"{session}/goal", json={"goal": "first"})
    assert _until(lambda: Slow.steps.get("first"))
    client.post(f"{session}/control", json={"action": "cancel"})
    assert client.post(f"{session}/control", json={"action": "resume"}).json()["status"] == "cancelled"
    Slow.go.set()
    time.sleep(0.5)
    assert Slow.steps["first"] == 1
