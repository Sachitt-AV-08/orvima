"""Saying yes on the same PC puts another window in front. Approved keys must not go there."""
from __future__ import annotations

import base64
import io
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from orvima import device_approvals, front_window, mcp_guard, remote_desktop
from orvima.front_window import Window
from orvima.mcp_guard import McpGuard
from orvima.sentinel_gate import make_gate

APP, ASKING = Window(10, 1, "notes.txt - Notepad"), Window(20, 2, "Approve?")
REAL = front_window.front_window, front_window._raise_window, front_window._windows


@pytest.fixture
def pc(monkeypatch):
    """A pretend PC that types into whatever is in front."""
    state = SimpleNamespace(front=APP, got=[], stuck=False)

    def raise_window(handle):
        if not state.stuck and handle == APP.handle:
            state.front = APP

    def frame(*_a, **_k):
        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", (640, 360), "white" if state.front == APP else "navy").save(out, "JPEG")
        raw = out.getvalue()
        return {"ok": True, "bytes": raw, "b64": base64.b64encode(raw).decode(), "width": 640, "height": 360,
                "stream_width": 640, "stream_height": 360}

    monkeypatch.setattr(front_window, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(front_window, "front_window", lambda: state.front)
    monkeypatch.setattr(front_window, "_raise_window", raise_window)
    monkeypatch.setattr(remote_desktop, "peer_frame", frame)
    monkeypatch.setattr(remote_desktop, "execute_local_input",
                        lambda action, params=None: state.got.append((state.front.title, action)) or {"ok": True})
    monkeypatch.setattr(remote_desktop._UserInterruptMonitor, "check_interrupted", lambda self: None)
    monkeypatch.setattr(device_approvals, "_HELD", {})
    return state


class _Planner:
    def __init__(self, tool, args):
        self.steps = [{"tool": tool, "args": args}]

    def decide(self, *_a, **_k):
        return self.steps.pop() if self.steps else {"done": True, "summary": "ok"}


ACTIONS = [
    ("desktop_type", {"text": "one\ntwo"}, "type"),
    ("desktop_hotkey", {"keys": "enter"}, "hotkey"),
    ("desktop_click", {"x": 300, "y": 200, "target_label": "Send invoice"}, "click"),
]


@pytest.mark.parametrize(("tool", "args", "action"), ACTIONS)
def test_an_approved_action_goes_to_the_window_it_was_meant_for(pc, tool, args, action):
    held = remote_desktop.run_remote_brain_goal(
        "local:desktop", "press it", planner=_Planner(tool, args), gate=make_gate())
    assert held["blocked_by_sentinel"] and "notes.txt - Notepad" in held["reason"]
    pc.front = ASKING
    assert device_approvals.answer(held["approval_id"], True)["ok"]
    assert pc.got == [(APP.title, action)]


@pytest.mark.parametrize(("tool", "args", "_action"), ACTIONS)
def test_nothing_happens_if_that_window_cannot_be_brought_back(pc, tool, args, _action):
    held = remote_desktop.run_remote_brain_goal(
        "local:desktop", "press it", planner=_Planner(tool, args), gate=make_gate())
    pc.front, pc.stuck = ASKING, True
    outcome = device_approvals.answer(held["approval_id"], True)
    assert not outcome["ok"] and "nothing was done" in outcome["error"]
    assert not pc.got


def test_an_unknown_window_is_not_typed_into(pc):
    pc.front = None
    held = remote_desktop.run_remote_brain_goal(
        "local:desktop", "press it", planner=_Planner(*ACTIONS[0][:2]), gate=make_gate()
    )
    assert not device_approvals.answer(held["approval_id"], True)["ok"] and not pc.got


def test_another_tab_of_the_same_browser_is_not_the_same_place(pc, monkeypatch):
    invoice, asking = Window(5, 5, "Invoice - Edge"), Window(5, 5, "Orvima approvals - Edge")
    pc.front = asking
    assert not front_window.go_back_to(invoice)
    for title in ("(3) Invoice - Edge", "*Invoice - Edge"):
        pc.front = Window(5, 5, title)
        assert front_window.go_back_to(invoice)


@pytest.mark.parametrize("uptime", [5.0, 90_000.0])  # CI found the first: a PC that has just started
@pytest.mark.parametrize("stuck", [False, True])
def test_an_ai_app_using_the_desktop_tools_gets_the_same_care(pc, monkeypatch, tmp_path, stuck, uptime):
    monkeypatch.setattr(mcp_guard, "time", SimpleNamespace(monotonic=lambda: uptime))
    session = SimpleNamespace(id="s", start_url="", log=lambda *a, **k: None, maybe_frame=lambda **k: None,
                              bus=SimpleNamespace(emit=lambda _e: None))
    guard = McpGuard(session, gate=make_gate(), trace_dir=tmp_path)

    def call():
        return guard.execute_tool("desktop_type", remote_desktop.desktop_type, "one\ntwo", False)

    held = call()
    assert held["held"]
    pc.front, pc.stuck = ASKING, stuck
    assert call()["held"]  # it may ask again while waiting
    guard.gate.resolve(held["approval_id"], True)
    assert call()["ok"] is not stuck
    assert pc.got == ([] if stuck else [(APP.title, "type")])


def test_a_yes_with_no_window_on_record_does_nothing(pc, tmp_path):
    session = SimpleNamespace(id="s", start_url="", log=lambda *a, **k: None, maybe_frame=lambda **k: None,
                              bus=SimpleNamespace(emit=lambda _e: None))
    guard = McpGuard(session, gate=make_gate(), trace_dir=tmp_path)
    held = guard.execute_tool("desktop_type", remote_desktop.desktop_type, "one\ntwo", False)
    guard._windows.clear()
    guard.gate.resolve(held["approval_id"], True)
    assert not guard.execute_tool("desktop_type", remote_desktop.desktop_type, "one\ntwo", False)["ok"]
    assert not pc.got


def test_windows_refusing_once_is_not_the_end(pc, monkeypatch):
    tries = []
    monkeypatch.setattr(front_window, "_raise_window",
                        lambda _h: tries.append(1) or (len(tries) == 3 and setattr(pc, "front", APP)))
    pc.front = ASKING
    assert front_window.go_back_to(APP) and len(tries) == 3


def test_an_app_that_opens_behind_is_brought_to_the_front(pc, monkeypatch):
    """The first try on a real screen: Notepad opened, but the keys were aimed at the app in use."""
    monkeypatch.setattr(front_window, "OPEN_SECONDS", 5)
    windows, pc.front = {ASKING.handle: ASKING}, ASKING
    monkeypatch.setattr(front_window, "_windows", lambda: dict(windows))
    monkeypatch.setattr("os.startfile", lambda _t: windows.update({APP.handle: APP}), raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: windows.update({APP.handle: APP}))
    opened = remote_desktop.desktop_open("notepad")
    assert opened["window_in_front"] == APP.title and "note" not in opened


def test_an_app_that_never_shows_is_not_called_in_front(pc, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: None)
    pc.front = ASKING
    opened = remote_desktop.desktop_open("notepad")
    # The name of some other window is nobody's business.
    assert ASKING.title not in str(opened) and "may not be in front" in opened["note"]


def test_the_brain_is_told_which_window_is_in_front(pc):
    seen = []

    class Brain(_Planner):
        def decide(self, _goal, history, **_k):
            seen.append(history[-1]["result"]["window"])
            return {"done": True, "summary": "ok"}

    remote_desktop.run_remote_brain_goal("local:desktop", "press it", planner=Brain("", {}), gate=make_gate())
    assert seen == [f"window in front: {APP.title}"]


def test_keys_are_not_sent_if_another_window_came_up_while_deciding(pc):
    class Brain(_Planner):
        def decide(self, *_a, **_k):
            pc.front = ASKING
            return super().decide()

    done = remote_desktop.run_remote_brain_goal(
        "local:desktop", "press it", planner=Brain("desktop_type", {"text": "hello"}), gate=make_gate()
    )
    assert not pc.got and "Another window" in done["history"][0]["result"]["error"]


@pytest.mark.skipif(os.name != "nt" or not os.environ.get("CI"), reason="moves real windows, so only on CI's own PC")
def test_real_windows_change_places(monkeypatch):
    monkeypatch.setattr(front_window, "front_window", REAL[0])
    monkeypatch.setattr(front_window, "_raise_window", REAL[1])
    monkeypatch.setattr(front_window, "_windows", REAL[2])
    monkeypatch.setattr(front_window, "OPEN_SECONDS", 20)
    show = (
        "import sys,tkinter as t;w=t.Tk();w.title(sys.argv[1]);w.geometry('300x200');"
        "w.after(50,w.focus_force);w.mainloop()"
    )
    opened = []

    def open_window(title):
        opened.append(subprocess.Popen([sys.executable, "-c", show, title]))
        end = time.monotonic() + 20
        while time.monotonic() < end:
            now = front_window.front_window()
            if now and now.title == title:
                return now
            time.sleep(0.1)
        pytest.skip(f"this PC does not put new windows in front; in front is {front_window.front_window()}")

    try:
        app = open_window("orvima test app")
        asking = open_window("orvima test approval")
        for window in (app, asking, app, asking, app):
            assert front_window.go_back_to(window), front_window.front_window()
            assert front_window.front_window().title == window.title
        # One that opens without asking for the front.
        quiet = show.replace("w.after(50,w.focus_force);", "w.lower();")
        front, came = front_window.open_and_wait(
            lambda: opened.append(subprocess.Popen([sys.executable, "-c", quiet, "orvima test quiet"])), "orvima test"
        )
        assert came and front.title == "orvima test quiet", front
        opened[0].kill()
        opened[0].wait()
        assert not front_window.go_back_to(app)
    finally:
        for process in opened:
            process.kill()


def test_an_app_already_open_behind_the_others_is_brought_forward(monkeypatch):
    """Notepad opens a new tab in the window it has, so no new window ever shows up."""
    chat = front_window.Window(1, 10, "Chat")
    state = {"front": chat, "title": "old - Notepad"}
    monkeypatch.setattr(front_window, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(front_window, "OPEN_SECONDS", 2)
    monkeypatch.setattr(front_window, "front_window", lambda: state["front"])
    monkeypatch.setattr(front_window, "_windows", lambda: {1: chat, 2: front_window.Window(2, 20, state["title"])})
    monkeypatch.setattr(front_window, "_raise_window", lambda h: state.update(front=front_window._windows()[h]))
    front, came = front_window.open_and_wait(lambda: state.update(title="new - Notepad"), "notepad.exe")
    assert came and front.title == "new - Notepad"
