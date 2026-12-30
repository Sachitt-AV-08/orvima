"""Orvima's own hand: it presses a named button through Windows, so the person's mouse stays where it is.

It goes to an empty text box in the same way.

Windows has a way to press a control without a mouse, made for people who cannot use one. It is used for one plain
left click on a control whose name is known. Everything else, and every app that does not offer it, still gets the
real mouse. Whether a press is allowed is decided before anything here is called.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from . import controls, fill

#: A button that opens a dialog may not answer before the dialog is closed again. It has been pressed all the same.
ANSWER_SECONDS = 0.7
#: How long a box gets to say it has the keyboard.
FOCUS_SECONDS = 0.25
_INVOKE, _CHOOSE, _SWITCH, _GO_IN = 10000, 10010, 10015, -1
#: What each kind of control is pressed by. A list item is left to the mouse: there, choosing is not the same.
_HOW = {
    50000: _INVOKE, 50005: _INVOKE, 50011: _INVOKE, 50031: _INVOKE,  # button, link, menu item, split button
    50002: _SWITCH, 50013: _CHOOSE, 50019: _CHOOSE,  # checkbox, option, tab
    50004: _GO_IN, 50016: _GO_IN, 50030: _GO_IN,  # text box, number box, writing area
}


class Hand:
    def __init__(self, label: str) -> None:
        self.label = label
        self.pressed = False


_NOW: ContextVar[Hand | None] = ContextVar("orvima_hand", default=None)


@contextmanager
def using(label: str) -> Iterator[Hand]:
    """Within this, a click on the control with this name is made without the mouse where that is possible."""
    hand = Hand(label)
    before = _NOW.set(hand)
    try:
        yield hand
    finally:
        _NOW.reset(before)


def click(x: int, y: int) -> bool:
    """Press what is at this point. False when nothing was done, so the mouse may do it."""
    hand = _NOW.get()
    if hand is None or not hand.label or os.name != "nt":
        return False
    answer: dict[str, bool] = {"began": False}
    over = threading.Event()

    def work() -> None:
        try:
            press = _way(x, y, hand.label)
            if press is not None:
                answer["began"] = True  # from here on it may have happened, so the mouse must not do it again
                press()
        except Exception:  # noqa: BLE001 - no way in: the mouse does it
            pass
        finally:
            over.set()

    threading.Thread(target=work, daemon=True, name="orvima-hand").start()
    over.wait(ANSWER_SECONDS)
    if not answer["began"] and not over.is_set():
        over.wait(ANSWER_SECONDS)  # still looking for it, and it must not press after the mouse has
        if not over.is_set() and not answer["began"]:
            answer["began"] = True
    hand.pressed = answer["began"]
    return hand.pressed


def _went_in() -> None:
    """The box has the keyboard already."""


def _way(x: int, y: int, label: str) -> Any:
    """How to press the control called this at this point, or None."""
    from ctypes.wintypes import POINT  # noqa: PLC0415

    auto = controls._automation()
    import comtypes.gen.UIAutomationClient as lib  # noqa: PLC0415

    wanted = controls._plain(label)
    one, up = auto.ElementFromPoint(POINT(int(x), int(y))), auto.ControlViewWalker
    for _ in range(4):  # the words on a button are often a thing of their own inside it
        if not one:
            return None
        how = _HOW.get(one.CurrentControlType)
        if how and controls._plain(one.CurrentName or "") == wanted:
            break
        one = up.GetParentElement(one)
    else:
        return None
    if not one.CurrentIsEnabled:
        return None
    if how == _GO_IN:  # only where the text can follow the same way. Elsewhere a real click says where it goes
        if not fill.takes(auto, one):
            return None
        one.SetFocus()
        until = time.monotonic() + FOCUS_SECONDS
        while not one.CurrentHasKeyboardFocus:
            if time.monotonic() > until:
                return None
            time.sleep(0.01)
        return _went_in
    found = one.GetCurrentPattern(how)
    if not found:
        return None
    if how == _INVOKE:
        return found.QueryInterface(lib.IUIAutomationInvokePattern).Invoke
    if how == _SWITCH:
        return found.QueryInterface(lib.IUIAutomationTogglePattern).Toggle
    return found.QueryInterface(lib.IUIAutomationSelectionItemPattern).Select
