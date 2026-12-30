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
from collections.abc import Callable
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
#: How long an app that was just opened gets to show its window.
OPEN_SECONDS = 8.0


#: The pages a person says yes on: their titles start like this in every browser.
_APPROVAL_TITLES = (
    "orvima \u00b7 approvals", "orvima \u00b7 control", "orvima \u00b7 hud", "orvima chat", "nila, in your meeting",
)
#: Set by the laptop app: a window of this very process is one of those pages, whatever its title.
own_windows_approve = False


def approval_page_in_front() -> bool:
    """Whether a click or key now would land on Orvima's own approval page."""
    now = front_window()
    if now is None:
        return False
    return (own_windows_approve and now.owner == os.getpid()) or _plain(now.title).lower().startswith(_APPROVAL_TITLES)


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


def _windows() -> dict[int, Window]:
    """Every titled window on screen, by handle. Empty where that cannot be told."""
    if os.name != "nt":
        return {}
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    u32 = _user32()
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    found: dict[int, Window] = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(handle: int, _extra: int) -> bool:
        if u32.IsWindowVisible(handle):
            title = ctypes.create_unicode_buffer(u32.GetWindowTextLengthW(handle) + 1)
            u32.GetWindowTextW(handle, title, len(title))
            if title.value:
                owner = wintypes.DWORD()
                u32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
                found[int(handle)] = Window(int(handle), int(owner.value), title.value)
        return True

    u32.EnumWindows(look, 0)
    return found


def app_of(window: Window | None) -> str:
    """The program a window belongs to, such as "winword". Empty when that cannot be told. Never its title."""
    if os.name != "nt" or window is None:
        return ""
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    process = k32.OpenProcess(0x1000, False, window.owner)  # only its name may be asked with this
    if not process:
        return ""
    try:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if not k32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
            return ""
        return path.value.rsplit("\\", 1)[-1].lower().removesuffix(".exe")[:40]
    finally:
        k32.CloseHandle(process)


def open_and_wait(start: Callable[[], Any], name: str = "") -> tuple[Window | None, bool]:
    """Open something, then wait until its window is in front.

    Windows opens an app behind the one in use when a background program asks
    for it, so keys sent next went to the wrong app. Returns the window in front
    and whether it is the one that opened.
    """
    first, before = front_window(), _windows()
    start()
    name = name.lower().removesuffix(".exe")
    end = time.monotonic() + OPEN_SECONDS
    while True:
        now = front_window()
        if now and (first is None or now.handle != first.handle):
            return now, True
        # Already in front, and it opened a page or tab in itself.
        if now and first and name and name in now.title.lower() and now.title != first.title:
            return now, True
        # Or an app that was open behind the others, and opened a page or tab in itself.
        new = [
            w for h, w in _windows().items()
            if h not in before or (name and name in w.title.lower() and _plain(w.title) != _plain(before[h].title))
        ]
        new.sort(key=lambda w: name not in w.title.lower())
        if new:
            try:
                _raise_window(new[0].handle)
            except Exception:
                return now, False
        if time.monotonic() >= end:
            return now, False
        time.sleep(SETTLE_SECONDS)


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
