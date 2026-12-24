"""On a real screen "hello from Orvima" arrived as "hello aaaaaaaaaaa", and was called done."""
from __future__ import annotations

import os

import pytest

from orvima import remote_desktop

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows typing")


@pytest.fixture
def box(monkeypatch, desktop_events):
    """A text box; `garble` is what it makes of the keys."""
    state = {"text": "", "garble": lambda t: t}
    monkeypatch.setattr(remote_desktop, "_win32_box_text", lambda: state["text"])
    monkeypatch.setattr(
        remote_desktop, "_win32_type_text", lambda t: state.update(text=state["text"] + state["garble"](t))
    )
    state["events"] = desktop_events
    return state


@windows_only
def test_text_that_arrived_is_verified(box):
    box["text"] = "hello from Orvima\r\n"
    done = remote_desktop.execute_local_input("type", {"text": "hello from Orvima", "submit": True})
    assert done["ok"] and done["verified"] and box["events"]


@windows_only
@pytest.mark.parametrize("already", ["", "hello from Orvima\r\n"])
def test_garbled_text_is_a_failure_and_enter_is_not_pressed(box, already):
    box.update(text=already, garble=lambda t: t[:6] + "a" * (len(t) - 6))
    done = remote_desktop.execute_local_input("type", {"text": "hello from Orvima", "submit": True})
    assert not done["ok"] and "Enter was not pressed" in done["error"] and not box["events"]


@windows_only
def test_a_box_that_cannot_be_read_is_not_called_verified():
    done = remote_desktop.execute_local_input("type", {"text": "hello"})
    assert done["ok"] and done["verified"] is False


REAL = remote_desktop._win32_type_text


@windows_only
def test_letters_go_one_at_a_time_and_stop_if_the_window_changes(monkeypatch):
    sent, front = [], [7]

    class U32:
        GetForegroundWindow = staticmethod(lambda: front[0])

        @staticmethod
        def SendInput(n, arr, _size):
            sent.append([(k.union.ki.wVk, k.union.ki.wScan) for k in arr])
            if len(sent) == 4:
                front[0] = 8
            return n

    monkeypatch.setattr(remote_desktop.ctypes, "windll", type("W", (), {"user32": U32}))
    monkeypatch.setattr(remote_desktop, "TYPE_SECONDS", 0)
    with pytest.raises(RuntimeError, match="after 4 characters"):
        REAL("h\r\n\U0001f600ito")
    assert sent[0] == [(0, ord("h"))] * 2 and sent[1] == [(13, 0x1C)] * 2
    assert sent[2] == [(0, 0xD83D), (0, 0xDE00)] * 2
