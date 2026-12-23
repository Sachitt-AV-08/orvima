"""Which window a held action was meant for, and getting back to it.

Saying yes on the same PC puts the approval page or terminal in front. Keys go
to whatever is in front, so an approved line of text used to be typed there, and
a terminal runs it. The window is noted when the question is asked. Afterwards it
is brought back, or nothing is done.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from typing import Any, NamedTuple

#: Tools whose effect depends on what is in front.
AIMED_TOOLS = frozenset({"desktop_click", "desktop_type", "desktop_hotkey", "desktop_scroll"})
LOST = (
    "The window this was meant for is no longer in front and could not be brought back, so nothing was done. "
    "Run it again, and approve from your phone or from another window."
)
#: Time for a window to be drawn, and to take the keyboard, once it is in front.
SETTLE_SECONDS = 0.4
#: Windows can refuse once, or the other window can take the front back while it opens.
TRIES = 5


class Window(NamedTuple):
    handle: int
    owner: int  # process id: handles are reused
    title: str


def _user32() -> Any:
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.GetForegroundWindow.restype = wintypes.HWND
    for name in ("IsWindow", "IsIconic", "SetForegroundWindow", "BringWindowToTop", "GetWindowTextLengthW"):
        getattr(u32, name).argtypes = [wintypes.HWND]
    u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    u32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    return u32


def _xdotool(*args: str) -> str:
    done = subprocess.run([shutil.which("xdotool") or "xdotool", *args], capture_output=True, text=True, timeout=5)
    return done.stdout.strip() if done.returncode == 0 else ""


def front_window() -> Window | None:
    """The window in front now, or None if that cannot be told."""
    try:
        if os.name != "nt":
            handle = _xdotool("getactivewindow")
            if not handle:
                return None
            return Window(int(handle), int(_xdotool("getwindowpid", handle) or 0), _xdotool("getwindowname", handle))
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        u32 = _user32()
        handle = u32.GetForegroundWindow()
        if not handle:
            return None
        owner = wintypes.DWORD()
        u32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        title = ctypes.create_unicode_buffer(u32.GetWindowTextLengthW(handle) + 1)
        u32.GetWindowTextW(handle, title, len(title))
        return Window(int(handle), int(owner.value), title.value)
    except Exception:
        return None


def _raise_window(handle: int) -> None:
    if os.name != "nt":
        _xdotool("windowactivate", "--sync", str(handle))
        return
    import ctypes  # noqa: PLC0415

    u32 = _user32()
    if not u32.IsWindow(handle):
        return
    if u32.IsIconic(handle):
        u32.ShowWindow(handle, 9)  # SW_RESTORE
    # Windows lets a program change the front window only if it made the last input
    # or shares input with the one in front. So: a mouse move of nothing, then join.
    u32.mouse_event(0x0001, 0, 0, 0, 0)
    mine = ctypes.WinDLL("kernel32").GetCurrentThreadId()
    front = u32.GetForegroundWindow()
    theirs = u32.GetWindowThreadProcessId(front, None) if front else 0
    joined = bool(theirs and theirs != mine and u32.AttachThreadInput(mine, theirs, True))
    try:
        u32.BringWindowToTop(handle)
        u32.SetForegroundWindow(handle)
    finally:
        if joined:
            u32.AttachThreadInput(mine, theirs, False)


def _plain(title: str) -> str:
    """A title without its unsaved mark or unread count, which change by themselves."""
    return re.sub(r"^(\(\d+\)|[*\u25cf\u2022])\s*", "", title).strip()


def _same(now: Window | None, wanted: Window) -> bool:
    # The title too: another tab of one browser is the same window.
    return now is not None and now[:2] == wanted[:2] and _plain(now.title) == _plain(wanted.title)


def go_back_to(wanted: Window | None) -> bool:
    """Put this window in front again. False means nothing may be typed or clicked."""
    if wanted is None:
        return False
    if _same(front_window(), wanted):
        return True
    for _ in range(TRIES):
        try:
            _raise_window(wanted.handle)
        except Exception:
            return False
        time.sleep(SETTLE_SECONDS)
        if _same(front_window(), wanted):
            return True
    return False
