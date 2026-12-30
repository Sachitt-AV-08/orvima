"""Risky PC and phone actions wait for a human, and carry on once one says yes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from orvima import android, device_approvals, mcp_guard, remote_desktop
from orvima.api import create_app
from orvima.sentinel_gate import make_gate


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    device_approvals._HELD.clear()
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    monkeypatch.setattr(remote_desktop._UserInterruptMonitor, "_read_cursor_pos", staticmethod(lambda: (0, 0)))
    monkeypatch.setattr(remote_desktop, "desktop_snapshot", lambda *_a, **_k: {"ok": True, "scale_x": 1, "scale_y": 1})


class _Script:
    def __init__(self, *steps):
        self.steps = list(steps)

    def decide(self, _goal, _history, image_b64=None):
        return self.steps.pop(0) if self.steps else {"done": True, "summary": "finished"}


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("desktop_click", {"x": 900, "y": 600}),
        ("desktop_click", {"x": 1, "y": 1, "target_label": "Delete account"}),
        ("desktop_type", {"text": "rm -rf ~"}),
        ("desktop_type", {"text": "hello", "submit": True}),
        ("desktop_type", {"text": "hello\n"}),
        ("desktop_hotkey", {"keys": ["alt", "f4"]}),
        ("desktop_hotkey", {"keys": "enter"}),
        ("desktop_hotkey", {}),
        ("desktop_open", {"target": "powershell"}),
        ("desktop_open", {"target": "C:/x/evil.exe"}),
        ("android_tap_xy", {"x": 5, "y": 5}),
        ("android_tap", {"target": "a7"}),
        ("android_type", {"text": "hi", "submit": True}),
    ],
)
def test_risky_device_actions_are_held(tool, args):
    assert make_gate().check(tool, args).allowed is False


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("desktop_click", {"x": 1, "y": 1, "target_label": "Next page"}),
        ("desktop_type", {"text": "weather in Pune"}),
        ("desktop_hotkey", {"keys": ["ctrl", "c"]}),
        ("desktop_scroll", {"delta": -3}),
        ("desktop_open", {"target": "notepad"}),
        ("desktop_open", {"target": "https://www.youtube.com"}),
        ("android_key", {"key": "home"}),
    ],
)
def test_everyday_device_actions_are_not_held(tool, args):
    assert make_gate().check(tool, args).allowed is True


def test_approving_one_click_does_not_approve_another():
    gate = make_gate()
    args = {"x": 10, "y": 10}
    held = gate.check("desktop_click", args)
    gate.resolve(gate.request_approval("s", "desktop_click", args, held), True)
    assert gate.check("desktop_click", {"x": 900, "y": 10}, session_id="s").allowed is False
    assert gate.check("desktop_click", args, session_id="s").allowed is True
    assert gate.check("desktop_click", args, session_id="s").allowed is False, "one yes is one click"


def _run(monkeypatch, *steps, gate=None):
    clicks = []
    monkeypatch.setattr(
        remote_desktop, "execute_local_input", lambda act, p: clicks.append({"act": act, **p}) or {"ok": True}
    )
    res = remote_desktop.run_remote_brain_goal(
        "local:desktop", "press it", planner=_Script(*steps), gate=gate or make_gate()
    )
    return res, clicks


def test_approve_runs_the_held_action_once_and_continues(monkeypatch):
    first = {"tool": "desktop_click", "args": {"x": 5, "y": 6, "target_label": "Next"}}
    risky = {"tool": "desktop_click", "args": {"x": 50, "y": 60}}
    res, clicks = _run(monkeypatch, first, risky)
    assert res["blocked_by_sentinel"] is True
    assert len(clicks) == 1

    client = TestClient(create_app())
    assert [p["approval_id"] for p in client.get("/api/device/approvals").json()["pending"]] == [res["approval_id"]]
    done = client.post(f"/api/device/approvals/{res['approval_id']}", json={"approved": True}).json()
    assert done["ok"] is True
    assert done["summary"] == "finished"
    assert [c["x"] for c in clicks] == [5, 50]
    again = client.post(f"/api/device/approvals/{res['approval_id']}", json={"approved": True})
    assert again.status_code == 404
    assert len(clicks) == 2


def test_the_next_risky_action_asks_again(monkeypatch):
    a, b = ({"tool": "desktop_click", "args": {"x": x, "y": 1}} for x in (1, 2))
    res, clicks = _run(monkeypatch, a, b)
    after = device_approvals.answer(res["approval_id"], True)
    assert after["blocked_by_sentinel"] is True
    assert after["args"]["x"] == 2
    assert len(clicks) == 1


def test_deny_and_expiry_do_nothing(monkeypatch):
    risky = {"tool": "desktop_click", "args": {"x": 1, "y": 1}}
    res, clicks = _run(monkeypatch, risky)
    assert device_approvals.answer(res["approval_id"], False)["denied"] is True
    res, clicks2 = _run(monkeypatch, risky)
    monkeypatch.setattr(device_approvals, "TTL_SECONDS", -1.0)
    assert device_approvals.answer(res["approval_id"], True) is None
    assert clicks == clicks2 == []


def test_an_approved_click_is_dropped_if_the_screen_changed(monkeypatch):
    import base64
    import io

    from PIL import Image

    def shot(colour):
        buf = io.BytesIO()
        Image.new("RGB", (200, 200), colour).save(buf, "PNG")
        return {"ok": True, "screenshot_b64": base64.b64encode(buf.getvalue()).decode()}

    monkeypatch.setattr(remote_desktop, "desktop_snapshot", lambda *_a, **_k: shot("white"))
    res, clicks = _run(monkeypatch, {"tool": "desktop_click", "args": {"x": 100, "y": 100}})
    monkeypatch.setattr(remote_desktop, "desktop_snapshot", lambda *_a, **_k: shot("black"))
    out = device_approvals.answer(res["approval_id"], True)
    assert "screen changed" in out["error"]
    assert clicks == []


def test_phone_run_resumes_after_approval(monkeypatch):
    done = []
    monkeypatch.setattr(android, "android_snapshot", lambda *_a, **_k: {"ok": True, "device": "p1"})
    monkeypatch.setattr(android, "call_android_tool", lambda t, a, device="": done.append((t, a)) or {"ok": True})
    held = android.run_android_goal(
        "tap it",
        device="p1",
        planner=_Script({"tool": "android_tap_xy", "args": {"x": 3, "y": 4}}),
        gate=make_gate(),
    )
    assert held["blocked_by_sentinel"] is True
    assert done == []
    assert device_approvals.answer(held["approval_id"], True)["ok"] is True
    assert done == [("android_tap_xy", {"x": 3, "y": 4})]


def test_mcp_tools_without_a_browser_pass_the_gate(tmp_path):
    from orvima.agent import Session

    guard = mcp_guard.McpGuard(Session(id="mcp", mode="demo", browser=None), trace_dir=tmp_path)
    sent = []

    def mail_send(to: str, subject: str = "", body: str = "") -> dict:
        sent.append(to)
        return {"ok": True}

    held = guard.execute_tool("mail_send", mail_send, "a@example.com", "hi", "there")
    assert held["held"] is True
    assert sent == []
    guard.gate.resolve(held["approval_id"], True)
    assert guard.execute_tool("mail_send", mail_send, "a@example.com", "hi", "there")["ok"] is True
    assert guard.execute_tool("mail_send", mail_send, "b@example.com", "hi", "there")["held"] is True
    assert sent == ["a@example.com"]
