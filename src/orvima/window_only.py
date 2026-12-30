"""Black out everything on a screen picture except the window in front.

A picture of the whole screen shows an AI service whatever else is open: chats,
mail, a password manager. The brain works in one window at a time, so that is
all it gets. The picture keeps its size, so its coordinates still fit the screen.

When it cannot be told what belongs to the window, nothing is shown.
"""

from __future__ import annotations

import os
import subprocess
import time
from typing import Any, NamedTuple

from . import front_window

#: Set to 1 to send the whole screen, for example to work across two windows.
WHOLE_SCREEN = "ORVIMA_WHOLE_SCREEN"
TRIES = 4
SETTLE_SECONDS = 0.05

Box = tuple[int, int, int, int]


class Layer(NamedTuple):
    """One window on screen, and whether it belongs to the one in front."""

    box: Box
    ours: bool
    handle: int = 0  # 0 when a click goes through it, or it is not known


def whole_screen_allowed() -> bool:
    return os.environ.get(WHOLE_SCREEN, "").strip().lower() in ("1", "true", "yes", "on")


def _windows_layers(front: int) -> list[Layer]:
    """Every window that can cover something, lowest first."""
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    u32, dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
    u32.GetAncestor.argtypes, u32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    for name in ("IsWindowVisible", "IsIconic", "GetWindowTextLengthW"):
        getattr(u32, name).argtypes = [wintypes.HWND]
    u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    u32.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    ROOT_OWNER, EXSTYLE, CLICK_THROUGH, BOUNDS, CLOAKED, LEFT_OUT = 3, -20, 0x20, 9, 14, 0x11

    def owner(handle: int) -> int:
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        return int(pid.value)

    root, process = u32.GetAncestor(front, ROOT_OWNER) or front, owner(front)
    found: list[Layer] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(handle: int, _extra: int) -> bool:
        if not u32.IsWindowVisible(handle) or u32.IsIconic(handle):
            return True
        cloaked = wintypes.DWORD()
        dwm.DwmGetWindowAttribute(handle, CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True
        kind = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(handle, kind, 64)
        # Its dialogs, and its menus, which often hang outside it. Never the taskbar or
        # another titled window of the same program: that is another document or chat.
        ours = u32.GetAncestor(handle, ROOT_OWNER) == root or (
            owner(handle) == process and not kind.value.startswith("Shell_")
            and (kind.value == "#32768" or not u32.GetWindowTextLengthW(handle))
        )
        affinity = wintypes.DWORD()
        if not ours and u32.GetWindowDisplayAffinity(handle, ctypes.byref(affinity)) and affinity.value == LEFT_OUT:
            return True  # Windows leaves it out of pictures, as it does Orvima's sun, so it hides nothing in this one
        if not ours and u32.GetWindowLongW(handle, EXSTYLE) & CLICK_THROUGH:
            return True  # an overlay you see through; counted, it would hide the whole screen
        r = wintypes.RECT()
        if dwm.DwmGetWindowAttribute(handle, BOUNDS, ctypes.byref(r), ctypes.sizeof(r)):
            raise OSError("cannot tell where a window is")
        if r.right > r.left and r.bottom > r.top:
            through = u32.GetWindowLongW(handle, EXSTYLE) & CLICK_THROUGH
            found.append(Layer((r.left, r.top, r.right, r.bottom), bool(ours), 0 if through else int(handle)))
        return True

    # An error inside the callback does not come out, so check that the walk got to the end.
    ended: list[bool] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def safely(handle: int, extra: int) -> bool:
        try:
            return look(handle, extra)
        except Exception:
            ended.append(False)
            return False

    if not u32.EnumWindows(safely, 0) or ended:
        raise OSError("cannot tell which windows are open")
    return found[::-1]


def _xdotool_layers(front: int) -> list[Layer]:
    done = subprocess.run(
        ["xdotool", "getwindowgeometry", "--shell", str(front)], capture_output=True, text=True, timeout=5
    )
    at = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)
    x, y, w, h = (int(at[k]) for k in ("X", "Y", "WIDTH", "HEIGHT"))
    return [Layer((x, y, x + w, y + h), True)]


def layers(front: front_window.Window) -> list[Layer]:
    return _windows_layers(front.handle) if os.name == "nt" else _xdotool_layers(front.handle)


def only(picture: Any, stack: list[Layer]) -> Any:
    """The picture with only our windows on it, and black where another lies over them."""
    from PIL import Image  # noqa: PLC0415

    shown = Image.new("RGB", picture.size)
    for box, ours, *_ in stack:
        left, top = max(0, box[0]), max(0, box[1])
        right, bottom = min(picture.width, box[2]), min(picture.height, box[3])
        if right <= left or bottom <= top:
            continue
        area = (left, top, right, bottom)
        shown.paste(picture.crop(area).convert("RGB") if ours else (0, 0, 0), area)
    return shown


def grab(take: Any, *, hide: front_window.Window | None = None,
         leave: front_window.Window | None = None) -> tuple[Any, str]:
    """A picture of the window in front, and why it is empty if it is.

    `hide` is the window the user talks to us from. It is never shown, nor is `leave`, a window of the user's that
    the job is not about.
    """
    picture = None
    for _ in range(TRIES):
        try:
            before = front_window.front_window()
            stack = layers(before) if before else None
            picture = take()
            after = front_window.front_window()
            if not (before and after and before.handle == after.handle and layers(after) == stack):
                time.sleep(SETTLE_SECONDS)
                continue  # something moved while the picture was taken
        except Exception:
            picture = picture or take()
            continue
        if hide is not None and before.handle == hide.handle:
            return only(picture, []), (
                "Nothing is shown: the window in front is the one the user talks to you from. Open the app you need."
            )
        if leave is not None and before.handle == leave.handle:
            return only(picture, []), (
                "Nothing is shown: the window in front is the user's own and this job is not about it. Open the app or "
                "page the job needs."
            )
        return only(picture, stack or []), ""
    return only(picture or take(), []), (
        "Nothing is shown: it could not be told which window is in front. Open the app you need."
    )
