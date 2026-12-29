"""What can be pressed in a window, as Windows itself names it.

A picture makes a model guess where a button is. Windows keeps a list of the real
ones for screen readers, with their names and places, so a step can say "Save"
and land on it. The name also comes from the app and not from the model, which is
what the safety check should read. An app that keeps no list still has its picture.
"""

from __future__ import annotations

import contextlib
import os
import threading
from typing import Any, NamedTuple

#: A window that does not answer Windows for this long is left to its picture.
WAIT_MS = 700
MOST = 400
#: Control type ids of UI Automation, and what a person calls them.
KINDS = {
    50000: "button", 50002: "checkbox", 50003: "list box", 50004: "text box", 50005: "link", 50007: "list item",
    50011: "menu item", 50013: "option", 50015: "slider", 50016: "number box", 50019: "tab", 50024: "tree item",
    50031: "button",
}
_DOCUMENT = 50030
_NAME, _TYPE, _BOX, _ENABLED, _OFFSCREEN = 30005, 30003, 30001, 30010, 30022
_SUBTREE = 7


class Control(NamedTuple):
    name: str
    kind: str
    box: tuple[int, int, int, int]  # left, top, right, bottom, in pixels of the screen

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


def read(handle: int) -> list[Control]:
    """The named controls on show in this window, a web page's own before the browser's. Empty when unknown."""
    if os.name != "nt" or not handle:
        return []
    try:
        auto = _automation()
        want = auto.CreateCacheRequest()
        for prop in (_NAME, _TYPE, _BOX):
            want.AddProperty(prop)
        kinds = auto.CreateOrConditionFromArray(
            [auto.CreatePropertyCondition(_TYPE, kind) for kind in (*KINDS, _DOCUMENT)]
        )
        on_show = auto.CreateAndCondition(
            auto.CreatePropertyCondition(_OFFSCREEN, False), auto.CreatePropertyCondition(_ENABLED, True)
        )
        window = auto.ElementFromHandle(handle)
        found = window.FindAllBuildCache(_SUBTREE, auto.CreateAndCondition(kinds, on_show), want)
        rows, pages = [], []
        for i in range(min(found.Length, MOST)):
            one = found.GetElement(i)
            r = one.CachedBoundingRectangle
            box = (r.left, r.top, r.right, r.bottom)
            if one.CachedControlType == _DOCUMENT:
                pages.append(box)
                continue
            name = " ".join((one.CachedName or "").split())[:80]
            if name and box[2] - box[0] > 2 and box[3] - box[1] > 2:
                rows.append(Control(name, KINDS[one.CachedControlType], box))
    except Exception:  # noqa: BLE001 - no list, no COM, or a window that closed: the picture is still there
        return []
    return sorted(rows, key=lambda c: not any(_inside(c.middle, page) for page in pages))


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
    here = [c for c in controls if _inside(point, c.box)]
    return min(here, key=lambda c: (c.box[2] - c.box[0]) * (c.box[3] - c.box[1]), default=None)
