"""Orvima fills an empty box through Windows, without the keyboard.

Windows can put text in one exact box, made for people who cannot type. It takes a few thousandths of a second, no
letter can get lost or land in another window, and the window need not be in front. Only an empty box is filled this
way: in one that holds something, only a person's keys say where the new text goes. A box that is not sure to take it
gets real keys instead, so nothing here is needed for a job to work.

NVIDIA's NOCA, an open research tool, types like this too. The idea is from there and the code is not.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import time
from collections.abc import Iterator
from contextvars import ContextVar
from typing import Any

from . import controls

_EDIT, _NUMBER, _DOCUMENT = 50004, 50016, 50030
_VALUE, _TEXT = 10002, 10014
#: Where a program's own box takes text like this. Others get real keys.
_KNOWN = ("Win32", "WinForm", "WPF", "XAML", "Chrome")
#: Where it also does when nobody has been in the box. The others only take note of a text when the box is left.
_UNSEEN = ("Win32", "Chrome")
_WEB = "Chrome"  # what every browser built on Chromium says, and every app that is a web page inside
#: How long a page gets to put its own idea of the text back.
SETTLE_SECONDS = 0.3
#: How long a browser gets to list what is in a box it just filled.
PARTS_SECONDS = 0.12
_LIMIT, _CHOOSE, _STYLE, _MANY_LINES = 0x00D5, 0x00B1, -16, 0x0004

_ON: ContextVar[bool] = ContextVar("orvima_fill", default=False)
_LAST: ContextVar[Any] = ContextVar("orvima_filled", default=None)


@contextlib.contextmanager
def allowed(yes: bool) -> Iterator[None]:
    """Within this, text is put in an empty box without the keyboard where that is possible."""
    before, last = _ON.set(yes), _LAST.set(None)
    try:
        yield
    finally:
        _ON.reset(before)
        _LAST.reset(last)


def _plain(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _auto() -> Any:
    auto = controls._automation()
    auto.AutoSetFocus = False  # else Windows brings the window forward first
    return auto


def _pattern(one: Any, which: int) -> Any:
    import comtypes.gen.UIAutomationClient as lib  # noqa: PLC0415

    found = one.GetCurrentPattern(which)
    kind = lib.IUIAutomationValuePattern if which == _VALUE else lib.IUIAutomationTextPattern
    return found.QueryInterface(kind) if found else None


def _classic(one: Any) -> int:
    """The window of a box that is one of Windows' own kind, which answers plain messages. Else 0."""
    return int(one.CurrentNativeWindowHandle or 0) if "edit" in (one.CurrentClassName or "").lower() else 0


def _tell(box: int, what: int, first: int = 0, second: int = 0) -> int | None:
    ask = ctypes.WinDLL("user32").SendMessageTimeoutW
    ask.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t, ctypes.c_uint, ctypes.c_uint,
        ctypes.c_void_p,
    ]
    answer = ctypes.c_size_t()
    return int(answer.value) if ask(box, what, first, second, 2, 500, ctypes.byref(answer)) else None


def _many_lines(box: int) -> bool:
    style = ctypes.WinDLL("user32").GetWindowLongW
    style.argtypes = [ctypes.c_void_p, ctypes.c_int]
    return bool(style(box, _STYLE) & _MANY_LINES)


def _to_the_end(one: Any, text: str) -> None:
    """What is typed next goes behind what was filled in."""
    if box := _classic(one):
        _tell(box, _CHOOSE, len(text) * 2, len(text) * 2)  # past the end means the end
        return
    end = _pattern(one, _TEXT).DocumentRange
    end.MoveEndpointByRange(0, end, 1)
    end.Select()


def _own_text(auto: Any, one: Any) -> bool:
    """Whether a box in a web page is made of parts, as a chat box is. The page is not told when that is filled."""
    return bool(auto.RawViewWalker.GetFirstChildElement(one))


def _made_of_parts_now(auto: Any, one: Any) -> bool:
    """The same, for a box that shows it only once there is something in it. The browser says so a moment later."""
    until = time.monotonic() + PARTS_SECONDS
    while not (parts := _own_text(auto, one)) and time.monotonic() < until:
        time.sleep(0.01)
    return parts


def _emptied(value: Any) -> bool:
    value.SetValue("")
    until = time.monotonic() + SETTLE_SECONDS
    while left := _plain(value.CurrentValue or "").strip("\n"):
        if time.monotonic() > until:
            break
        time.sleep(0.02)
    return not left


def takes(auto: Any, one: Any) -> bool:
    """Whether this is an empty box that can be filled like this."""
    kind, made_with = one.CurrentControlType, one.CurrentFrameworkId
    if made_with not in _KNOWN or not one.CurrentIsEnabled or one.CurrentIsPassword:
        return False
    if kind != _EDIT and kind != (_NUMBER if made_with == _WEB else _DOCUMENT):
        return False
    value = _pattern(one, _VALUE)
    if value is None or value.CurrentIsReadOnly or _plain(value.CurrentValue or "").strip("\n"):
        return False
    if not _classic(one) and _pattern(one, _TEXT) is None:
        return False  # then what is typed next could not be put behind it
    return not (made_with == _WEB and _own_text(auto, one))


def _fits(one: Any, text: str) -> bool:
    """Whether the box may hold this much, and more than one line if there is more."""
    if one.CurrentFrameworkId == _WEB:
        many = "multiline=true" in (one.CurrentAriaProperties or "")
    elif box := _classic(one):
        many = one.CurrentControlType == _DOCUMENT or _many_lines(box)
        # Filled like this, a box would hold more than its program allows.
        if len(text) + text.count("\n") > (_tell(box, _LIMIT) or 0):
            return False
    else:
        many = one.CurrentControlType == _DOCUMENT
    return many or "\n" not in text


def _put(auto: Any, one: Any, text: str) -> bool | None:
    """True when it holds the text, False when it holds something else, None when it is as empty as before."""
    text = _plain(text)
    if not text or not takes(auto, one) or not _fits(one, text):
        return None
    value, web = _pattern(one, _VALUE), one.CurrentFrameworkId == _WEB
    with contextlib.suppress(Exception):  # it may have worked and only answered late: what it holds decides
        value.SetValue(text if web else text.replace("\n", "\r\n"))
    until, held = time.monotonic() + SETTLE_SECONDS, ""
    while True:
        try:
            held = _plain(value.CurrentValue or "")
        except Exception:  # noqa: BLE001 - it cannot be said what it holds, so it is not typed a second time
            return False
        if held.removesuffix("\n") == text.removesuffix("\n"):
            break
        if time.monotonic() > until:
            return False if held.strip("\n") else None
        time.sleep(0.02)
    if web and _made_of_parts_now(auto, one):
        return None if _emptied(value) else False
    with contextlib.suppress(Exception):
        _to_the_end(one, text)
    return True


def fill(text: str) -> bool | None:
    """Put the text in the empty box that has the keyboard. None when nothing was done, so keys may do it."""
    if not _ON.get() or os.name != "nt":
        return None
    try:
        auto = _auto()
        one = auto.GetFocusedElement()
        done = _put(auto, one, text) if one else None
    except Exception:  # noqa: BLE001 - it failed before anything was put there
        return None
    if done:
        _LAST.set(one)
    return done


def moved_on() -> bool:
    """Whether the box that was just filled no longer has the keyboard, so Enter would go somewhere else."""
    one = _LAST.get()
    if one is None:
        return False
    try:
        auto = _auto()
        return not auto.CompareElements(auto.GetFocusedElement(), one)
    except Exception:  # noqa: BLE001
        return True


def behind(handle: int, box: controls.Control, text: str) -> bool | None:
    """Put the text in this empty box of this window, wherever the window is. None when nothing was done."""
    if os.name != "nt" or not handle:
        return None
    try:
        auto = _auto()
        kinds = [auto.CreatePropertyCondition(controls._TYPE, kind) for kind in (_EDIT, _NUMBER, _DOCUMENT)]
        found = auto.ElementFromHandle(handle).FindAll(controls._SUBTREE, auto.CreateOrConditionFromArray(kinds))
        wanted, same = controls._plain(box.name), []
        for one in (found.GetElement(i) for i in range(min(found.Length, controls.MOST))):
            if controls._plain(" ".join((one.CurrentName or "").split())[:80]) == wanted:
                same.append(one)
        if len(same) != 1 or same[0].CurrentFrameworkId not in _UNSEEN:
            return None
        return _put(auto, same[0], text)
    except Exception:  # noqa: BLE001
        return None
