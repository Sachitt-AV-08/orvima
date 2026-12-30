"""What can be pressed in a window, as Windows itself names it.

A picture makes a model guess where a button is. Windows keeps a list of the real
ones for screen readers, with their names and places, so a step can say "Save"
and land on it. The name also comes from the app and not from the model, which is
what the safety check should read. An app that keeps no list still has its picture.
"""

from __future__ import annotations

import contextlib
import os
import re
import threading
import time
from typing import Any, NamedTuple

from . import window_only

#: A window that does not answer Windows for this long is left to its picture.
WAIT_MS = 700
MOST = 400
#: A window with this many menus and boxes over it is read from the top down to here.
DEEPEST = 6
#: Control type ids of UI Automation, and what a person calls them.
KINDS = {
    50000: "button", 50002: "checkbox", 50003: "list box", 50004: "text box", 50005: "link", 50007: "list item",
    50011: "menu item", 50013: "option", 50015: "slider", 50016: "number box", 50019: "tab", 50024: "tree item",
    50031: "button",
}
_DOCUMENT = 50030
_HOLDERS = (50003, 50004, 50016, 50029)  # a link holds its address, which nobody needs here
_MENU_ITEM, _MENU, _LIST_ITEM, _LIST_BOX = 50011, 50009, 50007, 50003
_OPEN = 30070  # whether a list box is unfolded: 1
_NAME, _TYPE, _BOX, _ENABLED, _OFFSCREEN = 30005, 30003, 30001, 30010, 30022
_TEXT = 50020
_ID = 30011  # the name a program gives a part of its own window
#: What a box holds, whether it is a password, whether a switch is on, whether a row is chosen.
_HOLDS, _SECRET, _ON, _CHOSEN = 30045, 30019, 30086, 30079
_CAN_HOLD, _CAN_SWITCH, _CAN_CHOOSE = 30043, 30041, 30036
_LOCKED, _CAN_READ, _CAN_FOCUS = 30046, 30040, 30009
_STATES = (
    _HOLDS, _SECRET, _ON, _CHOSEN, _CAN_HOLD, _CAN_SWITCH, _CAN_CHOOSE, _LOCKED, _CAN_READ, _CAN_FOCUS, _OPEN,
)
_TEXT_PATTERN, _READ_ONLY = 10014, 40015
MOST_HELD = 20000
#: The cells of a sheet come on top of that: a screen shows about a thousand.
MOST_CELLS = 2500
_CELL = 50029
_CELL_NAME = re.compile(r'^"?([A-Z]{1,3})"?\s?(\d{1,7})$')
#: A browser starts to list its page only once somebody asks, and has it a moment later.
_FRAME = re.compile(r"(minimi[sz]e|maximi[sz]e|restore|close|system)\b", re.IGNORECASE)
WAKE_SECONDS = 0.8
_woken: set[int] = set()
_SUBTREE = 7


class Control(NamedTuple):
    name: str
    kind: str
    box: tuple[int, int, int, int]  # left, top, right, bottom, in pixels of the screen
    over: tuple[tuple[int, int, int, int], ...] = ()  # what lies on top of its window
    state: str = ""  # what a box holds, or "on" and "off". It stays on this computer: `said` leaves it out

    @property
    def middle(self) -> tuple[int, int]:
        return (self.box[0] + self.box[2]) // 2, (self.box[1] + self.box[3]) // 2

    def said(self) -> str:
        return f'"{self.name}" {self.kind}'


_mine = threading.local()  # COM belongs to the thread that started it
_first = threading.Lock()  # two threads must not write the wrapper for it at once


def _automation() -> Any:
    if getattr(_mine, "auto", None) is None:
        import comtypes  # noqa: PLC0415
        import comtypes.client  # noqa: PLC0415

        with contextlib.suppress(OSError):  # this thread has COM already
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        with _first:
            lib = comtypes.client.GetModule("UIAutomationCore.dll")
        auto = comtypes.client.CreateObject(lib.CUIAutomation8, interface=lib.IUIAutomation2)
        auto.ConnectionTimeout = auto.TransactionTimeout = WAIT_MS
        _mine.auto = auto
    return _mine.auto


def read(handle: int, *, menu_items: bool = False) -> list[Control]:
    """`listed`, asked again for a moment when a window names nothing but its own frame."""
    rows = listed(handle, menu_items=menu_items)
    if menu_items or not rows or handle in _woken or not all(_FRAME.match(c.name) for c in rows):
        return rows
    _woken.add(handle)
    until = time.monotonic() + WAKE_SECONDS
    while all(_FRAME.match(c.name) for c in rows) and time.monotonic() < until:
        time.sleep(0.08)
        rows = listed(handle)
    return rows


def listed(handle: int, *, menu_items: bool = False) -> list[Control]:
    """The named controls on show in this window, a web page's own before the browser's. Empty when unknown.

    `menu_items` asks for only those, and also the ones called off screen: older apps say so of an open menu.
    The choices of an unfolded list box count as such.
    """
    if os.name != "nt" or not handle:
        return []
    try:
        auto = _automation()
        want = auto.CreateCacheRequest()
        for prop in (_NAME, _TYPE, _BOX, *_STATES):
            want.AddProperty(prop)
        kinds = auto.CreateOrConditionFromArray(
            [auto.CreatePropertyCondition(_TYPE, kind) for kind in (*KINDS, _DOCUMENT, _CELL)]
        )
        on_show = auto.CreateAndCondition(
            auto.CreatePropertyCondition(_OFFSCREEN, False), auto.CreatePropertyCondition(_ENABLED, True)
        )
        wanted = auto.CreateAndCondition(kinds, on_show)
        if menu_items:
            choices = [auto.CreatePropertyCondition(_TYPE, kind) for kind in (_MENU_ITEM, _LIST_ITEM, _LIST_BOX)]
            wanted = auto.CreateOrConditionFromArray(choices)
        window = auto.ElementFromHandle(handle)
        found = window.FindAllBuildCache(_SUBTREE, wanted, want)
        rows, pages, unfolded = [], [], False
        cells: list[Control] = []
        named = 0
        for i in range(found.Length):
            one = found.GetElement(i)
            is_cell = one.CachedControlType == _CELL
            named += not is_cell
            if (len(cells) >= MOST_CELLS) if is_cell else (named > MOST):
                continue
            r = one.CachedBoundingRectangle
            box = (r.left, r.top, r.right, r.bottom)
            name = " ".join((one.CachedName or "").split())[:80]
            if is_cell:
                at = _CELL_NAME.match(name)
                if at:  # a sheet's own cells, and not the rows other apps call by this kind
                    cells.append(Control(at[1] + at[2], "cell", box, state=_state(one)))
                continue
            if one.CachedControlType == _LIST_BOX and menu_items:
                unfolded = unfolded or one.GetCachedPropertyValue(_OPEN) == 1
                continue
            if one.CachedControlType == _DOCUMENT:
                written = _written(one)
                if written is None:
                    pages.append(box)  # a page to read, not one to write on
                else:
                    rows.append(Control(name or "Document", "text box", box, state=written))
                continue
            if name and box[2] - box[0] > 2 and box[3] - box[1] > 2:
                rows.append(Control(name, KINDS[one.CachedControlType], box, state=_state(one)))
    except Exception:  # noqa: BLE001 - no list, no COM, or a window that closed: the picture is still there
        return []
    if menu_items and not unfolded:
        rows = [c for c in rows if c.kind != KINDS[_LIST_ITEM]]
    # An editor may list its file and the page in it as two boxes with the same text: the page is the one to click.
    boxes = [c for c in rows if c.kind == "text box"]
    twice = {c for c in boxes for o in boxes if c != o and c.state == o.state and _around(c.box, o.box)}
    rows = [c for c in rows if c not in twice] + cells
    return sorted(rows, key=lambda c: not any(_inside(c.middle, page) for page in pages))


def _around(outer: tuple[int, int, int, int], inner: tuple[int, int, int, int]) -> bool:
    return outer != inner and _inside(inner[:2], outer) and _inside((inner[2] - 1, inner[3] - 1), outer)


def told(seen: list[Control]) -> list[str]:
    """The names for an AI to read. A sheet's empty cells are summed up: there are a thousand of them."""
    cells = [c for c in seen if c.kind == "cell"]
    rows = [c.said() for c in seen if c.kind != "cell"]
    if cells:
        rows.append(f'the cells {cells[0].name} to {cells[-1].name}, each called by its name, like "{cells[0].name}"')
    return rows


def _tidy(text: str) -> str:
    """The text without the empty last line some editors always count."""
    return text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")[:MOST_HELD]


def _written(one: Any) -> str | None:
    """What a writing area holds, such as the page of a word processor. None when it is only for reading."""
    try:
        if not one.GetCachedPropertyValue(_CAN_FOCUS):
            return None
        if one.GetCachedPropertyValue(_CAN_HOLD) and not one.GetCachedPropertyValue(_LOCKED):
            return _tidy(str(one.GetCachedPropertyValue(_HOLDS) or ""))
        if not one.GetCachedPropertyValue(_CAN_READ):
            return None
        import comtypes.gen.UIAutomationClient as lib  # noqa: PLC0415

        whole = one.GetCurrentPattern(_TEXT_PATTERN).QueryInterface(lib.IUIAutomationTextPattern).DocumentRange
        return _tidy(whole.GetText(MOST_HELD)) if whole.GetAttributeValue(_READ_ONLY) is False else None
    except Exception:  # noqa: BLE001 - it does not say, so it is not offered
        return None


def _state(one: Any) -> str:
    try:
        if one.GetCachedPropertyValue(_SECRET):
            return "(hidden)"
        if one.GetCachedPropertyValue(_CAN_SWITCH):
            return {0: "off", 1: "on"}.get(one.GetCachedPropertyValue(_ON), "")
        if one.GetCachedPropertyValue(_CAN_CHOOSE):
            return "on" if one.GetCachedPropertyValue(_CHOSEN) else "off"
        if one.GetCachedPropertyValue(_CAN_HOLD):
            held = one.CachedControlType in _HOLDERS
            return _tidy(str(one.GetCachedPropertyValue(_HOLDS) or "")) if held else ""
    except Exception:  # noqa: BLE001 - an app that does not say: its picture is looked at
        pass
    return ""


def words(handle: int) -> list[str] | None:
    """The plain text on show in this window, such as a message under a box. None when it cannot be known."""
    if os.name != "nt" or not handle:
        return None
    try:
        auto = _automation()
        want = auto.CreateCacheRequest()
        want.AddProperty(_NAME)
        kind = auto.CreatePropertyCondition(_TYPE, _TEXT)
        shown = auto.CreateAndCondition(kind, auto.CreatePropertyCondition(_OFFSCREEN, False))
        found = auto.ElementFromHandle(handle).FindAllBuildCache(_SUBTREE, shown, want)
        if found.Length > MOST:
            return None
        return [t for i in range(found.Length) if (t := " ".join((found.GetElement(i).CachedName or "").split())[:200])]
    except Exception:  # noqa: BLE001
        return None


def labelled(handle: int) -> dict[str, str]:
    """The plain text in this window, by the name the program itself gives each piece of it."""
    if os.name != "nt" or not handle:
        return {}
    try:
        auto = _automation()
        want = auto.CreateCacheRequest()
        want.AddProperty(_NAME)
        want.AddProperty(_ID)
        shown = auto.CreateAndCondition(
            auto.CreatePropertyCondition(_TYPE, _TEXT), auto.CreatePropertyCondition(_OFFSCREEN, False))
        found = auto.ElementFromHandle(handle).FindAllBuildCache(_SUBTREE, shown, want)
        if found.Length > MOST:
            return {}
        rows = [(str(one.GetCachedPropertyValue(_ID) or ""), " ".join((one.CachedName or "").split()))
                for one in (found.GetElement(i) for i in range(found.Length))]
    except Exception:  # noqa: BLE001 - then nothing is said about it
        return {}
    ids = [name for name, _ in rows]
    return {name: text for name, text in rows if name and ids.count(name) == 1}


class Displays:
    """What an app shows of the work so far, such as the number in a calculator.

    Only a piece of text that has changed since the job first saw the window counts, and only a short one. So what a
    page or a chat says is never in it, not even when something new arrives: that is new text, not a changed one.
    """

    MOST_LETTERS, MOST_ROWS, SLOW_SECONDS = 80, 4, 0.25

    def __init__(self) -> None:
        self._first: dict[int, dict[str, str]] = {}
        self._live: dict[int, set[str]] = {}
        self._slow: set[int] = set()

    def now(self, handle: int) -> str:
        if not handle or handle in self._slow:
            return ""
        began = time.monotonic()
        texts = labelled(handle)
        if time.monotonic() - began > self.SLOW_SECONDS:
            self._slow.add(handle)  # a large page: not worth the wait at every look
        first, live = self._first.setdefault(handle, texts), self._live.setdefault(handle, set())
        live |= {name for name, text in texts.items() if name in first and first[name] != text}
        rows = [texts[name] for name in texts if name in live and 0 < len(texts[name]) <= self.MOST_LETTERS]
        return "; ".join(rows) if len(rows) <= self.MOST_ROWS else ""


def on_screen(front: Any) -> list[Control]:
    """The controls that can be reached now: an open menu or box first, and nothing that lies under one."""
    if front is None:
        return []
    try:
        stack = [layer for layer in window_only.layers(front) if layer.handle]
    except Exception:  # noqa: BLE001 - without knowing what covers what, a name could be of something hidden
        return []
    rows: list[Control] = []
    above: list[Any] = []
    nameless: list[tuple[int, int, int, int]] = []  # menus on top that list nothing themselves
    read_so_far = 0
    for layer in reversed(stack):
        if layer.ours and read_so_far < DEEPEST:
            read_so_far += 1
            over = tuple(o.box for o in above)
            own = [c._replace(over=over) for c in read(layer.handle) if not any(_inside(c.middle, box) for box in over)]
            # Some apps list an open menu's items under the window and only draw them in the menu.
            drawn = [
                (c, box) for c in (read(layer.handle, menu_items=True) if nameless else []) for box in nameless
                if _inside(c.box[:2], box) and _inside(c.box[2:], box)
                and (c.kind == KINDS[_LIST_ITEM] or is_at(c))
            ]
            rows = [c._replace(over=tuple(b for b in over if b != box)) for c, box in drawn] + rows + own
            nameless = [] if drawn else nameless + ([layer.box] if not own else [])
        above.append(layer)
    # A browser inside an app is several windows, and each of them lists the same page.
    return list({(c.name, c.kind, c.box): c for c in reversed(rows)}.values())[::-1]


def is_at(control: Control) -> bool:
    """Whether Windows finds this menu item, or the menu it is in, at its own middle."""
    try:
        from ctypes.wintypes import POINT  # noqa: PLC0415

        there = _automation().ElementFromPoint(POINT(*control.middle))
        kind = there.CurrentControlType
        name = " ".join((there.CurrentName or "").split())[:80]
        return kind == _MENU or (kind == _MENU_ITEM and name == control.name)
    except Exception:  # noqa: BLE001 - not known, so not offered
        return False


def _inside(point: tuple[float, float], box: tuple[int, int, int, int]) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def _plain(text: str) -> str:
    return " ".join(text.replace("&", "").casefold().split()).rstrip(".:\u2026 ")


def find(name: str, controls: list[Control]) -> tuple[Control | None, str]:
    """The one control with this name, else why there is none."""
    wanted = _plain(name)
    same = [c for c in controls if wanted and _plain(c.name) == wanted]
    if not same:  # models repeat the line they read: Save button
        same = [c for c in controls if wanted.replace('"', "") == f"{_plain(c.name)} {c.kind}".replace('"', "")]
    if not same:
        same = [c for c in controls if len(wanted) > 3 and _plain(c.name).startswith(wanted)]
    # A list item and the link that fills it are one thing to press.
    apart = [c for i, c in enumerate(same) if not any(_inside(c.middle, o.box) for o in same[:i])]
    if len(apart) == 1:
        return apart[0], ""
    if not apart:
        return None, f"Nothing called {name[:60]!r} is on the screen. Use a name from Elements, or x and y."
    return None, f"{len(apart)} things are called {name[:60]!r}. Say which one with x and y and target_label."


def under(point: tuple[float, float], controls: list[Control]) -> Control | None:
    """The smallest control at this point."""
    here = [c for c in controls if _inside(point, c.box) and not any(_inside(point, box) for box in c.over)]
    return min(here, key=lambda c: (c.box[2] - c.box[0]) * (c.box[3] - c.box[1]), default=None)
