"""Orvima on top of the screen: the sun, its marks, and a sheet to draw on. Windows only.

One thread owns every window here and runs their message loop. The windows are layered: Windows puts a finished
picture on the screen and nothing has to be redrawn when something moves underneath.

What always holds:

- None of them ever takes the keyboard. They are never the active window.
- A click passes through everything except the sun, its words, its menu and, while the person draws, the sheet.
- Marks keep off the windows where a person says yes, and go away if such a window comes up under them.
- Unless the person chose otherwise, they are left out of screenshots, recordings and shared screens. So Orvima
  never reads its own drawing as part of a page.
- Nothing here can approve anything, and nothing here listens to the network.
"""

from __future__ import annotations

import atexit
import contextlib
import ctypes
import logging
import os
import queue
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from . import front_window

if TYPE_CHECKING:
    from .overlay_art import Stroke

log = logging.getLogger("orvima.overlay")

Box = tuple[int, int, int, int]
CLASS = "OrvimaOverlay"
ONLY_WINDOWS = "Drawing on the screen works on Windows only for now."
#: Marks on the screen at one time. The oldest goes when one more comes.
MOST_MARKS = 12
#: The number Windows gives back when the key that calls Orvima is pressed. Esc, while drawing, is 1.
CALL_KEY = 2
DRAW_SECONDS, FADE_SECONDS = .6, .35
GUARD_SECONDS = .25


class Refused(ValueError):
    """It was not drawn, and why, in words for whoever asked."""


# ------------------------------------------------------------ where things go --

class Monitor(NamedTuple):
    name: str
    area: Box
    work: Box  # without the taskbar
    scale: float
    main: bool


def meet(a: Box, b: Box) -> Box | None:
    box = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return box if box[2] > box[0] and box[3] > box[1] else None


def monitor_at(x: float, y: float, monitors: list[Monitor]) -> Monitor:
    """The screen this point is on, or the nearest one."""
    def away(m: Monitor) -> float:
        left, top, right, bottom = m.area
        return max(left - x, 0, x - right + 1) ** 2 + max(top - y, 0, y - bottom + 1) ** 2

    return min(monitors, key=away)


def rest_place(place: dict[str, Any], monitors: list[Monitor]) -> tuple[Monitor, bool, tuple[int, int]]:
    """Where the sun's middle goes: the screen, whether its words go to the right of it, and the point.

    A screen that is unplugged is not forgotten: until it is back the sun sits on the main one.
    """
    main = next((m for m in monitors if m.main), monitors[0])
    screen = next((m for m in monitors if m.name == place.get("screen")), main)
    left, top, right, bottom = screen.work
    in_by, high = round(42 * screen.scale), round(46 * screen.scale)
    if place.get("bottom"):
        return screen, True, ((left + right) // 2, bottom - high)
    at_left = bool(place.get("left"))
    y = top + float(place.get("down", .62)) * (bottom - top)
    y = min(max(y, top + high), max(top + high, bottom - high))
    return screen, at_left, (left + in_by if at_left else right - in_by, round(y))


def place_after_drag(x: int, y: int, monitors: list[Monitor]) -> dict[str, Any]:
    """The nearer side edge of the screen it was let go on, or the middle of its bottom edge."""
    screen = monitor_at(x, y, monitors)
    left, top, right, bottom = screen.work
    down = (y - top) / max(1, bottom - top)
    low = down > .8 and abs(x - (left + right) / 2) < (right - left) * .2
    return {"screen": screen.name, "bottom": low, "left": x - left < right - x,
            "down": round(min(1.0, max(0.0, down)), 4)}


def _inside(a: Box, b: Box) -> bool:
    return a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3]


class Seen(NamedTuple):
    """A window on the screen that hides what is behind it."""

    box: Box
    approves: bool


def cut(box: Box, away: Box) -> list[Box]:
    """What is left of a box when another lies over it."""
    lost = meet(box, away)
    if lost is None:
        return [box]
    left, top, right, bottom = box
    parts = [
        (left, top, right, lost[1]), (left, lost[3], right, bottom),
        (left, lost[1], lost[0], lost[3]), (lost[2], lost[1], right, lost[3]),
    ]
    return [p for p in parts if p[2] > p[0] and p[3] > p[1]]


def approval_spots(stack: list[Seen]) -> list[Box]:
    """The parts of the windows a person says yes in that can be seen. `stack` starts with the topmost window.

    A window behind another one does not count, or Orvima could not draw on anything while its own is open.
    """
    over: list[Box] = []
    spots: list[Box] = []
    for window in stack:
        if window.approves:
            left = [window.box]
            for box in over:
                left = [part for piece in left for part in cut(piece, box)]
            spots += left
        over.append(window.box)
    return spots


# --------------------------------------------------------------- Windows itself --

WM = {
    "DESTROY": 0x02, "CLOSE": 0x10, "SETCURSOR": 0x20, "MOUSEACTIVATE": 0x21, "SETTINGCHANGE": 0x1A,
    "DISPLAYCHANGE": 0x7E, "TIMER": 0x113, "MOUSEMOVE": 0x200, "LBUTTONDOWN": 0x201, "LBUTTONUP": 0x202,
    "RBUTTONUP": 0x205, "CAPTURECHANGED": 0x215, "HOTKEY": 0x312, "DPICHANGED": 0x2E0, "MOUSELEAVE": 0x2A3,
    "WORK": 0x8001,
}
LAYERED, THROUGH, TOPMOST, NO_ACTIVATE, TOOL = 0x80000, 0x20, 0x8, 0x08000000, 0x80
EX_STYLE = -20
LEFT_OUT = 0x11  # WDA_EXCLUDEFROMCAPTURE
_u32: Any = None
_gdi: Any = None


def _load() -> None:
    """The Windows calls with their real types. Handles are 64 bits wide, and ctypes would cut them."""
    global _u32, _gdi
    if _u32 is not None:
        return
    from ctypes import wintypes as w  # noqa: PLC0415

    u32, gdi = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
    LONG, UINT, INT, PTR = ctypes.c_ssize_t, w.UINT, ctypes.c_int, ctypes.c_void_p
    for lib, name, result, args in (
        (u32, "CreateWindowExW", w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, INT, INT, INT, INT, w.HWND,
                                          w.HMENU, w.HINSTANCE, PTR]),
        (u32, "DefWindowProcW", LONG, [w.HWND, UINT, w.WPARAM, w.LPARAM]),
        (u32, "RegisterClassExW", w.ATOM, [PTR]),
        (u32, "DestroyWindow", w.BOOL, [w.HWND]),
        (u32, "ShowWindow", w.BOOL, [w.HWND, INT]),
        (u32, "IsWindowVisible", w.BOOL, [w.HWND]),
        (u32, "IsIconic", w.BOOL, [w.HWND]),
        (u32, "SetWindowPos", w.BOOL, [w.HWND, w.HWND, INT, INT, INT, INT, UINT]),
        (u32, "GetWindowLongPtrW", LONG, [w.HWND, INT]),
        (u32, "SetWindowLongPtrW", LONG, [w.HWND, INT, LONG]),
        (u32, "GetWindowRect", w.BOOL, [w.HWND, ctypes.POINTER(w.RECT)]),
        (u32, "GetClassNameW", INT, [w.HWND, w.LPWSTR, INT]),
        (u32, "InternalGetWindowText", INT, [w.HWND, w.LPWSTR, INT]),
        (u32, "GetWindowThreadProcessId", w.DWORD, [w.HWND, ctypes.POINTER(w.DWORD)]),
        (u32, "UpdateLayeredWindowIndirect", w.BOOL, [w.HWND, PTR]),
        (u32, "SetWindowDisplayAffinity", w.BOOL, [w.HWND, w.DWORD]),
        (u32, "GetWindowDisplayAffinity", w.BOOL, [w.HWND, ctypes.POINTER(w.DWORD)]),
        (u32, "GetMessageW", INT, [ctypes.POINTER(w.MSG), w.HWND, UINT, UINT]),
        (u32, "DispatchMessageW", LONG, [ctypes.POINTER(w.MSG)]),
        (u32, "PostMessageW", w.BOOL, [w.HWND, UINT, w.WPARAM, w.LPARAM]),
        (u32, "SetTimer", ctypes.c_size_t, [w.HWND, ctypes.c_size_t, UINT, PTR]),
        (u32, "KillTimer", w.BOOL, [w.HWND, ctypes.c_size_t]),
        (u32, "RegisterHotKey", w.BOOL, [w.HWND, INT, UINT, UINT]),
        (u32, "UnregisterHotKey", w.BOOL, [w.HWND, INT]),
        (u32, "RegisterWindowMessageW", UINT, [w.LPCWSTR]),
        (u32, "SetCapture", w.HWND, [w.HWND]),
        (u32, "ReleaseCapture", w.BOOL, []),
        (u32, "GetCursorPos", w.BOOL, [ctypes.POINTER(w.POINT)]),
        (u32, "GetAsyncKeyState", ctypes.c_short, [INT]),
        (u32, "LoadCursorW", w.HANDLE, [w.HINSTANCE, PTR]),
        (u32, "SetCursor", w.HANDLE, [w.HANDLE]),
        (u32, "SetThreadDpiAwarenessContext", w.HANDLE, [w.HANDLE]),
        (u32, "SetThreadDesktop", w.BOOL, [w.HANDLE]),
        (u32, "PrintWindow", w.BOOL, [w.HWND, w.HDC, UINT]),
        (u32, "IsZoomed", w.BOOL, [w.HWND]),
        (u32, "FindWindowExW", w.HWND, [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]),
        (gdi, "CreateCompatibleDC", w.HDC, [w.HDC]),
        (gdi, "CreateDIBSection", w.HANDLE, [w.HDC, PTR, UINT, ctypes.POINTER(PTR), w.HANDLE, w.DWORD]),
        (gdi, "SelectObject", w.HANDLE, [w.HDC, w.HANDLE]),
        (gdi, "DeleteObject", w.BOOL, [w.HANDLE]),
        (gdi, "DeleteDC", w.BOOL, [w.HDC]),
    ):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    _u32, _gdi = u32, gdi


@contextlib.contextmanager
def _real_pixels() -> Iterator[None]:
    """Real screen pixels for this thread, whatever the program around it asked for."""
    _load()
    before = _u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        yield
    finally:
        if before:
            _u32.SetThreadDpiAwarenessContext(before)


def monitors() -> list[Monitor]:
    """Every screen, in real pixels. The main one starts at 0,0; one to its left has numbers below zero."""
    from ctypes import wintypes as w  # noqa: PLC0415

    class Info(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("area", w.RECT), ("work", w.RECT), ("flags", w.DWORD),
                    ("name", ctypes.c_wchar * 32)]

    found: list[Monitor] = []
    with _real_pixels():
        u32 = ctypes.WinDLL("user32")
        Look = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)
        u32.EnumDisplayMonitors.argtypes = [w.HDC, ctypes.c_void_p, Look, w.LPARAM]
        u32.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.c_void_p]
        dpi_of = ctypes.WinDLL("shcore").GetDpiForMonitor
        dpi_of.argtypes = [w.HMONITOR, ctypes.c_int, ctypes.POINTER(w.UINT), ctypes.POINTER(w.UINT)]

        @Look
        def look(handle: int, _dc: int, _rect: Any, _extra: int) -> bool:
            info = Info(size=ctypes.sizeof(Info))
            if u32.GetMonitorInfoW(handle, ctypes.byref(info)):
                x, y = w.UINT(96), w.UINT(96)
                dpi_of(handle, 0, ctypes.byref(x), ctypes.byref(y))
                a, k = info.area, info.work
                found.append(Monitor(info.name, (a.left, a.top, a.right, a.bottom),
                                     (k.left, k.top, k.right, k.bottom), (x.value or 96) / 96, bool(info.flags & 1)))
            return True

        u32.EnumDisplayMonitors(None, None, look, 0)
    return found


#: Windows' own box for a password. It is not Orvima's to draw on either.
_PASSWORD_BOXES = ("Credential Dialog Xaml Host",)


def _says_yes(title: str, owner: int, kind: str) -> bool:
    """Whether this window is one a person says yes in: Orvima's own, or its page in a browser."""
    name = title.strip().lower()
    return (
        (front_window.own_windows_approve and owner == os.getpid())
        or name == "orvima" or name.startswith((*front_window._APPROVAL_TITLES, "nila, in your meeting"))
        or kind in _PASSWORD_BOXES
    )


def stack() -> list[Seen]:
    """The windows on the screen that hide what is behind them, topmost first. Overlays, ours too, are left out."""
    from ctypes import wintypes as w  # noqa: PLC0415

    found: list[Seen] = []
    with _real_pixels():
        dwm = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
        dwm.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
        Look = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        walk = ctypes.WinDLL("user32").EnumWindows
        walk.argtypes = [Look, w.LPARAM]
        words, owner, box, cloaked = ctypes.create_unicode_buffer(300), w.DWORD(), w.RECT(), w.DWORD()

        @Look
        def look(handle: int, _extra: int) -> bool:
            if not _u32.IsWindowVisible(handle) or _u32.IsIconic(handle):
                return True
            style = _u32.GetWindowLongPtrW(handle, EX_STYLE)
            if style & THROUGH:
                return True
            cloaked.value = 0
            dwm(handle, 14, ctypes.byref(cloaked), 4)
            _u32.GetClassNameW(handle, words, 300)
            kind = words.value
            if cloaked.value or kind == CLASS:
                return True
            if dwm(handle, 9, ctypes.byref(box), ctypes.sizeof(box)):
                _u32.GetWindowRect(handle, ctypes.byref(box))
            if box.right > box.left and box.bottom > box.top:
                words.value = ""
                # Not GetWindowText: inside our own program that waits for the window's thread, which may wait for us.
                _u32.InternalGetWindowText(handle, words, 300)
                _u32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
                found.append(Seen((box.left, box.top, box.right, box.bottom),
                                  # A tip or a sign of our own that takes no focus is no place to answer.
                                  _says_yes(words.value, 0 if style & NO_ACTIVATE else owner.value, kind)))
            return True

        walk(look, 0)
    return found


class Shot(NamedTuple):
    """What a window looks like now: blue, green, red, alpha, premultiplied, and where its top left corner is."""

    picture: Any
    at: tuple[int, int]


def picture_of(handle: int, *, seconds: float = .8) -> Shot | None:
    """A picture of one of our own windows, or None when it does not answer in time."""
    found: list[Shot] = []

    def take() -> None:
        try:
            with _real_pixels():
                found.append(_print(handle))
        except Exception:  # noqa: BLE001 - it then goes without one
            log.info("no picture of the window", exc_info=True)

    # The window draws itself on its own thread, which may be busy. This one is not left waiting for it.
    taking = threading.Thread(target=take, daemon=True, name="orvima-shot")
    taking.start()
    taking.join(seconds)
    return found[0] if found else None


def _print(handle: int) -> Shot:
    from ctypes import wintypes as w  # noqa: PLC0415

    import numpy as np  # noqa: PLC0415

    from . import overlay_art as art  # noqa: PLC0415

    whole, seen = w.RECT(), w.RECT()
    if not _u32.GetWindowRect(handle, ctypes.byref(whole)) or _u32.IsIconic(handle):
        raise OSError("the window is not there")
    dwm = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
    dwm.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
    if dwm(handle, 9, ctypes.byref(seen), ctypes.sizeof(seen)):  # without its invisible edges
        seen = whole
    wide, high = whole.right - whole.left, whole.bottom - whole.top
    head = (ctypes.c_int32 * 10)(40, wide, -high, 1 | 32 << 16, 0, 0, 0, 0, 0, 0)
    bits, dc = ctypes.c_void_p(), _gdi.CreateCompatibleDC(None)
    bitmap = _gdi.CreateDIBSection(dc, head, 0, ctypes.byref(bits), None, 0)
    try:
        if not bitmap:
            raise OSError("there is not enough memory for a picture")
        old = _gdi.SelectObject(dc, bitmap)
        try:
            if not _u32.PrintWindow(handle, dc, 2):  # 2: also what the graphics card draws
                raise OSError("the window did not draw itself")
            made = np.frombuffer(ctypes.string_at(bits, wide * high * 4), np.uint8).reshape(high, wide, 4)
        finally:
            _gdi.SelectObject(dc, old)
    finally:
        if bitmap:
            _gdi.DeleteObject(bitmap)
        _gdi.DeleteDC(dc)
    left, top = max(0, seen.left - whole.left), max(0, seen.top - whole.top)
    made = made[top : top + seen.bottom - seen.top, left : left + seen.right - seen.left].copy()
    made[..., 3] = 255
    if not _u32.IsZoomed(handle):
        round_ = np.asarray(art._rounded((made.shape[1], made.shape[0]), 8 * _scale_of(handle)), np.uint16)[..., None]
        made = (made * round_ // 255).astype(np.uint8)
    return Shot(np.ascontiguousarray(made), (max(seen.left, whole.left), max(seen.top, whole.top)))


def _scale_of(handle: int) -> float:
    ask = ctypes.WinDLL("user32").GetDpiForWindow
    ask.argtypes, ask.restype = [ctypes.c_void_p], ctypes.c_uint
    return (ask(handle) or 96) / 96


def no_shrinking(handle: int, yes: bool) -> None:
    """Whether Windows leaves out its own way of making this window small."""
    ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(
        ctypes.c_void_p(handle), 3, ctypes.byref(ctypes.c_int(yes)), ctypes.c_uint(4)
    )


class _Update(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32), ("to", ctypes.c_void_p), ("at", ctypes.c_void_p), ("extent", ctypes.c_void_p),
        ("dc", ctypes.c_void_p), ("start", ctypes.c_void_p), ("key", ctypes.c_uint32), ("blend", ctypes.c_void_p),
        ("flags", ctypes.c_uint32), ("dirty", ctypes.c_void_p),
    ]


class Layer:
    """One window with a picture of its own. Used only on the stage's thread."""

    def __init__(self, stage: Stage, on: Callable[[str, int, int], int | None] | None = None) -> None:
        self.stage, self.on = stage, on
        self.at, self.size, self.alpha = (0, 0), (0, 0), 255
        self.pixels: Any = None  # the picture itself: change it, then call changed()
        self.shown = False
        style = LAYERED | TOPMOST | NO_ACTIVATE | TOOL | (0 if on else THROUGH)
        self.handle = _u32.CreateWindowExW(style, CLASS, None, 0x80000000, 0, 0, 1, 1, None, None, None, None)
        if not self.handle:
            raise Refused("Windows would not make a window to draw on.")
        self._dc = _gdi.CreateCompatibleDC(None)
        self._bitmap = self._old = None
        stage.layers[self.handle] = self
        self.left_out = self.leave_out(not stage.in_shares)

    def leave_out(self, yes: bool) -> bool:
        """Leave it out of pictures of the screen, or not. False when this Windows cannot."""
        return bool(_u32.SetWindowDisplayAffinity(self.handle, LEFT_OUT if yes else 0)) and yes

    def put(self, picture: Any, at: tuple[int, int]) -> None:
        """Show this picture (premultiplied blue, green, red, alpha) with its top left corner here."""
        import numpy as np  # noqa: PLC0415

        size = (picture.shape[1], picture.shape[0])
        if size != self.size:
            head = (ctypes.c_int32 * 10)(40, size[0], -size[1], 1 | 32 << 16, 0, 0, 0, 0, 0, 0)
            bits = ctypes.c_void_p()
            bitmap = _gdi.CreateDIBSection(self._dc, head, 0, ctypes.byref(bits), None, 0)
            if not bitmap:
                raise Refused("There is not enough memory to draw that large.")
            old = _gdi.SelectObject(self._dc, bitmap)
            self._old = self._old or old
            if self._bitmap:
                self.pixels = None
                _gdi.DeleteObject(self._bitmap)
            self._bitmap, self.size = bitmap, size
            room = (ctypes.c_uint8 * (size[0] * size[1] * 4)).from_address(bits.value)
            self.pixels = np.frombuffer(room, np.uint8).reshape(size[1], size[0], 4)
        self.pixels[...] = picture
        self.at = at
        self.changed()

    def changed(self, part: Box | None = None) -> None:
        """Put the picture on the screen as it is now, or only this part of it."""
        w, h = self.size
        at, size, start = (ctypes.c_long * 2)(*self.at), (ctypes.c_long * 2)(w, h), (ctypes.c_long * 2)(0, 0)
        blend = (ctypes.c_uint8 * 4)(0, 0, max(0, min(255, int(self.alpha))), 1)
        dirty = (ctypes.c_long * 4)(*part) if part else None
        update = _Update(
            ctypes.sizeof(_Update), None, ctypes.addressof(at), ctypes.addressof(size), self._dc,
            ctypes.addressof(start), 0, ctypes.addressof(blend), 2, ctypes.addressof(dirty) if dirty else None,
        )
        if not _u32.UpdateLayeredWindowIndirect(self.handle, ctypes.byref(update)):
            log.info("a picture did not reach the screen: error %s", ctypes.get_last_error())

    def fade(self, alpha: float) -> None:
        if int(alpha) != self.alpha:
            self.alpha = int(alpha)
            self.changed()

    def move(self, at: tuple[int, int]) -> None:
        self.at = at
        _u32.SetWindowPos(self.handle, None, *at, 0, 0, 0x0001 | 0x0004 | 0x0010)  # size, order and focus stay

    def show(self) -> None:
        """Show it over the others, without the keyboard."""
        _u32.SetWindowPos(self.handle, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
        self.shown = True

    def hide(self) -> None:
        _u32.ShowWindow(self.handle, 0)
        self.shown = False

    def pass_clicks(self, yes: bool) -> None:
        style = _u32.GetWindowLongPtrW(self.handle, EX_STYLE)
        _u32.SetWindowLongPtrW(self.handle, EX_STYLE, style | THROUGH if yes else style & ~THROUGH)

    @property
    def takes_clicks(self) -> bool:
        return self.shown and not _u32.GetWindowLongPtrW(self.handle, EX_STYLE) & THROUGH

    @property
    def box(self) -> Box:
        return (*self.at, self.at[0] + self.size[0], self.at[1] + self.size[1])

    def close(self) -> None:
        if not self.handle:
            return
        self.stage.layers.pop(self.handle, None)
        _u32.DestroyWindow(self.handle)
        self.handle, self.shown, self.pixels = 0, False, None
        if self._bitmap:
            _gdi.SelectObject(self._dc, self._old)
            _gdi.DeleteObject(self._bitmap)
        _gdi.DeleteDC(self._dc)


# ----------------------------------------------------------------- the stage --

class Stage:
    """The thread that owns the windows. Everything public may be called from any thread."""

    def __init__(self, *, desktop: int | None = None, quiet: bool = False) -> None:
        #: Another Windows desktop to live on, which is how this is tried without showing anything.
        self._desktop = desktop
        #: Never look at the real mouse or keyboard, nor take a key. For tests.
        self.quiet = quiet
        self.layers: dict[int, Layer] = {}
        self.marks: list[Mark] = []
        self.sun: Sun | None = None
        self.pens: Pens | None = None
        self.pointer: Any = None  # Orvima's own cursor, see own_cursor
        self.in_shares, self.motion = False, True
        self.called: Callable[[], None] | None = None
        self.screens: list[Monitor] = []
        self.cursor: Callable[[], tuple[int, int]] = self._cursor
        self.clock: Callable[[], float] = time.monotonic
        self._work: queue.SimpleQueue[tuple[Callable[[], Any], dict[str, Any], threading.Event]] = queue.SimpleQueue()
        self._ready, self._over = threading.Event(), threading.Event()
        self._trouble: BaseException | None = None
        self._pace, self._guarded = 0, 0.0
        self._main = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="orvima-overlay")

    # From any thread.

    def start(self) -> Stage:
        self._thread.start()
        if not self._ready.wait(10):
            raise Refused("The part that draws on the screen did not start.")
        if self._trouble is not None:
            raise Refused(f"Windows would not let Orvima draw on the screen: {self._trouble}")
        atexit.register(self.close)
        return self

    @property
    def alive(self) -> bool:
        return self._thread.is_alive() and not self._over.is_set()

    def do(self, act: Callable[[], Any], *, wait: bool = True, seconds: float = 8.0) -> Any:
        """Run something on the stage's thread, and give back what it returned or raise what it raised."""
        if threading.current_thread() is self._thread:
            return act()
        if not self.alive:
            raise Refused("The part that draws on the screen has stopped.")
        answer: dict[str, Any] = {}
        done = threading.Event()
        self._work.put((act, answer, done))
        _u32.PostMessageW(self._main, WM["WORK"], 0, 0)
        if not wait:
            return None
        if not done.wait(seconds):
            raise Refused("The screen did not answer in time.")
        if "error" in answer:
            raise answer["error"]
        return answer.get("result")

    def close(self) -> None:
        """Take everything off the screen and end the thread."""
        atexit.unregister(self.close)
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            with contextlib.suppress(Refused):
                self.do(self._leave, wait=False)
            self._thread.join(3)

    def settings(self, chosen: dict[str, Any]) -> None:
        """Follow the person's choices."""
        def act() -> None:
            self.motion = bool(chosen.get("motion", True))
            if self.in_shares != bool(chosen.get("in_shares")):
                self.in_shares = bool(chosen.get("in_shares"))
                for layer in self.layers.values():
                    layer.left_out = layer.leave_out(not self.in_shares)
            if self.pointer is not None and not chosen.get("cursor", True):
                self.pointer.hide()
            if not chosen.get("drawing", True):
                self._drop_marks()
            if self.sun is not None:
                self.sun.settings(chosen)
            self._set_pace()

        self.do(act)

    def add_mark(self, mark: Mark) -> None:
        self.do(lambda: self._add(mark))

    def clear(self) -> int:
        """Take every drawing off the screen, Orvima's and the person's. Returns how many there were."""
        def act() -> int:
            count = len(self.marks) + (len(self.pens.order) if self.pens else 0)
            self._drop_marks()
            if self.pens is not None:
                self.pens.clear()
                if self.pens.kept:
                    self.pens.leave()
            self._set_pace()
            return count

        return self.do(act)

    def draw(self, *, board: bool = False) -> None:
        """Give the person a pen."""
        def act() -> None:
            if self.pens is None or self.pens.kept:
                kept = self.pens
                self.pens = Pens(self, board=board, after=kept)
            elif board != self.pens.board:
                self.pens.press("board")
            self._set_pace()

        self.do(act)

    def stop_drawing(self) -> None:
        def act() -> None:
            if self.pens is not None and not self.pens.kept:
                self.pens.leave()
            self._set_pace()

        self.do(act)

    @property
    def drawing(self) -> bool:
        return self.pens is not None and not self.pens.kept

    def step_aside(self, x: int, y: int) -> contextlib.AbstractContextManager[None]:
        """While Orvima clicks here for the person, let that click reach the app under the sun or the sheet."""
        def under() -> list[Layer]:
            return [
                a for a in self.layers.values()
                if a.takes_clicks and a.box[0] <= x < a.box[2] and a.box[1] <= y < a.box[3]
            ]

        def away() -> list[Layer]:
            found = under()
            for layer in found:
                layer.pass_clicks(True)
            return found

        def back(found: list[Layer]) -> None:
            for layer in found:
                if layer.handle and layer.on:
                    layer.pass_clicks(False)

        @contextlib.contextmanager
        def aside() -> Iterator[None]:
            found = self.do(away)
            try:
                yield
                if found:
                    time.sleep(.08)  # Windows hands out the click a moment after it is asked to
            finally:
                if found:
                    self.do(lambda: back(found))

        return aside()

    @contextlib.contextmanager
    def unseen(self) -> Iterator[None]:
        """Nothing of this is in a picture of the screen taken in here."""
        def away() -> list[tuple[Layer, bool]]:
            changed = []
            for layer in self.layers.values():
                if layer.shown and not layer.left_out:
                    if layer.leave_out(True):
                        changed.append((layer, False))
                    else:  # this Windows cannot leave a window out, so it goes for a moment
                        _u32.ShowWindow(layer.handle, 0)
                        changed.append((layer, True))
            if changed:
                ctypes.WinDLL("dwmapi").DwmFlush()
            return changed

        def back(changed: list[tuple[Layer, bool]]) -> None:
            for layer, hidden in changed:
                if layer.handle and hidden:
                    _u32.ShowWindow(layer.handle, 4)
                elif layer.handle:
                    layer.leave_out(not self.in_shares)

        changed = self.do(away)
        try:
            yield
        finally:
            if changed:
                self.do(lambda: back(changed))

    # On its own thread from here on.

    def _run(self) -> None:
        from ctypes import wintypes as w  # noqa: PLC0415

        try:
            _load()
            if self._desktop and not _u32.SetThreadDesktop(self._desktop):
                raise ctypes.WinError(ctypes.get_last_error())
            _u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            _register_class()
            self._clear_message = _u32.RegisterWindowMessageW("OrvimaClearDrawing")
            self._main = _u32.CreateWindowExW(
                TOOL | NO_ACTIVATE, CLASS, None, 0x80000000, 0, 0, 0, 0, None, None, None, None
            )
            if not self._main:
                raise ctypes.WinError(ctypes.get_last_error())
            _STAGES[self._main] = self
            self.screens = monitors()
            if not self.screens:
                raise OSError("there is no screen")
        except BaseException as exc:
            self._trouble = exc
            self._over.set()
            self._ready.set()
            return
        self._ready.set()
        message = w.MSG()
        try:
            while not self._over.is_set() and _u32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                _u32.DispatchMessageW(ctypes.byref(message))
        finally:
            self._over.set()
            _STAGES.pop(self._main, None)

    def _leave(self) -> None:
        if self.pens is not None:
            self.pens.leave()
        self._drop_marks()
        if self.sun is not None:
            self.sun.close()
        for layer in list(self.layers.values()):
            layer.close()
        _u32.KillTimer(self._main, 1)
        _u32.DestroyWindow(self._main)
        self._over.set()

    def got(self, handle: int, message: int, w: int, extra: int) -> int | None:
        """One message from Windows. None leaves it to Windows' own way."""
        if handle == self._main:
            if message == WM["WORK"]:
                self._do_work()
            elif message == WM["TIMER"]:
                self._tick()
            elif message == WM["HOTKEY"] and w == CALL_KEY:
                if self.called is not None:
                    self.called()
            elif message == WM["HOTKEY"] and self.drawing:
                self.pens.leave()  # type: ignore[union-attr]
                self._set_pace()
            elif message in (WM["DISPLAYCHANGE"], WM["SETTINGCHANGE"]):
                self._screens_changed()
            elif message == self._clear_message:
                self._drop_marks()
            else:
                return None
            return 0
        layer = self.layers.get(handle)
        if layer is None:
            return None
        if message == WM["MOUSEACTIVATE"]:
            return 3  # take the click, not the keyboard
        if layer.on is None:
            return None
        name = _NAMES.get(message)
        if name is None:
            return None
        x, y = ctypes.c_short(extra & 0xFFFF).value, ctypes.c_short(extra >> 16 & 0xFFFF).value
        answer = layer.on(name, x, y)
        self._set_pace()
        return answer

    def _do_work(self) -> None:
        while True:
            try:
                act, answer, done = self._work.get_nowait()
            except queue.Empty:
                return
            try:
                answer["result"] = act()
            except BaseException as exc:  # noqa: BLE001 - it belongs to whoever asked
                answer["error"] = exc
                if not isinstance(exc, Refused):
                    log.warning("the overlay could not do that", exc_info=True)
            done.set()

    def _add(self, mark: Mark) -> None:
        spots = approval_spots(stack())
        mark.lay_out(self.screens)
        if any(meet(box, spot) for box in mark.boxes for spot in spots):
            raise Refused("That is on a window where you say yes or give a password, so nothing is drawn there.")
        while len(self.marks) >= MOST_MARKS:
            self.marks.pop(0).close()
        mark.open(self)
        self.marks.append(mark)
        self._on_top()
        self._set_pace()

    def _on_top(self) -> None:
        """The sun and what it says stay over every mark, so no mark can cover its words."""
        if self.pens is not None:
            self.pens.raise_bar()
        if self.sun is not None:
            self.sun.raise_it()

    def _drop_marks(self) -> None:
        for mark in self.marks:
            mark.close()
        self.marks.clear()

    def _screens_changed(self) -> None:
        now = monitors()
        if not now or now == self.screens:
            return
        self.screens = now
        self._drop_marks()  # what they pointed at has moved
        if self.pointer is not None:
            self.pointer.hide()
        if self.pens is not None:
            self.pens.leave()
        if self.sun is not None:
            self.sun.settle(glide=False)
        self._set_pace()

    def _set_pace(self) -> None:
        """How often it looks after things: not at all when nothing moves and nothing can go wrong."""
        now, wanted = self.clock(), [0]
        if self.sun is not None and self.sun.falling:
            wanted.append(15)
        if any(m.moving(now) for m in self.marks) or (self.sun and self.sun.gliding):
            wanted.append(33)
        if self.sun is not None and self.sun.moves:
            wanted.append(100)
        if (self.sun and self.sun.menu) or self.drawing:
            wanted.append(50)
        if self.pointer is not None and self.pointer.shown:
            wanted.append(15 if self.pointer.moving else int(GUARD_SECONDS * 1000))
        if self.marks or self.pens is not None:
            wanted.append(int(GUARD_SECONDS * 1000))
        pace = min((p for p in wanted if p), default=0)
        if pace != self._pace:
            self._pace = pace
            if pace:
                _u32.SetTimer(self._main, 1, pace, None)
            else:
                _u32.KillTimer(self._main, 1)

    def _tick(self) -> None:
        now = self.clock()
        pointing = self.pointer is not None and self.pointer.shown
        if (self.marks or self.pens is not None or pointing) and now - self._guarded >= GUARD_SECONDS:
            self._guarded = now
            spots = approval_spots(stack())
            for mark in [m for m in self.marks if any(meet(b, s) for b in m.boxes for s in spots)]:
                self.marks.remove(mark)
                mark.close()
            if self.pens is not None and self.pens.kept:
                self.pens.keep_off(spots)
            if pointing:
                self.pointer.keep_off(spots)
        if pointing:
            self.pointer.tick(now)
        for mark in list(self.marks):
            if not mark.tick(now):
                self.marks.remove(mark)
                mark.close()
        if self.sun is not None:
            self.sun.tick(now)
        if self.drawing and self.key_down(0x1B):
            self.pens.leave()  # type: ignore[union-attr]
        self._set_pace()

    def _cursor(self) -> tuple[int, int]:
        from ctypes import wintypes as w  # noqa: PLC0415

        at = w.POINT()
        _u32.GetCursorPos(ctypes.byref(at))
        return at.x, at.y

    def key_down(self, key: int) -> bool:
        return not self.quiet and bool(_u32.GetAsyncKeyState(key) & 0x8000)

    def take_calls(self, called: Callable[[], None] | None) -> bool:
        """Have Windows + Alt + O call this, wherever the person is. False when another program has that key."""
        _u32.UnregisterHotKey(self._main, CALL_KEY)
        self.called = called
        # Windows, Alt, and only once however long it is held.
        return called is None or self.quiet or bool(_u32.RegisterHotKey(self._main, CALL_KEY, 0x4009, ord("O")))

    def take_escape(self, yes: bool) -> None:
        """Esc comes here while the person draws, because the sheet never has the keyboard."""
        if self.quiet:
            return
        if yes:
            _u32.RegisterHotKey(self._main, 1, 0x4000, 0x1B)
        else:
            _u32.UnregisterHotKey(self._main, 1)


_STAGES: dict[int, Stage] = {}
_NAMES = {WM[n]: n for n in ("MOUSEMOVE", "LBUTTONDOWN", "LBUTTONUP", "RBUTTONUP", "CAPTURECHANGED", "SETCURSOR")}
_window_class: Any = None  # kept: Windows calls into it


def _register_class() -> None:
    global _window_class
    if _window_class is not None:
        return
    from ctypes import wintypes as w  # noqa: PLC0415

    Proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    @Proc
    def proc(handle: int, message: int, wide: int, extra: int) -> int:
        # The windows of a thread are all of one stage, so any stage that knows this window is the one.
        for stage in list(_STAGES.values()):
            if handle == stage._main or handle in stage.layers:
                try:
                    answer = stage.got(handle, message, wide, extra)
                except BaseException:  # noqa: BLE001 - an error must not leave a sheet that eats every click
                    log.warning("the overlay stumbled", exc_info=True)
                    with contextlib.suppress(Exception):
                        if stage.pens is not None:
                            stage.pens.leave()
                    answer = 0
                if answer is not None:
                    return answer
                break
        return _u32.DefWindowProcW(handle, message, wide, extra)

    class WindowClass(ctypes.Structure):
        _fields_ = [
            ("size", w.UINT), ("style", w.UINT), ("proc", Proc), ("more", ctypes.c_int), ("extra", ctypes.c_int),
            ("instance", w.HINSTANCE), ("icon", w.HANDLE), ("cursor", w.HANDLE), ("back", w.HANDLE),
            ("menu", w.LPCWSTR), ("name", w.LPCWSTR), ("small", w.HANDLE),
        ]

    made = WindowClass(size=ctypes.sizeof(WindowClass), proc=proc, name=CLASS)
    made.cursor = _u32.LoadCursorW(None, ctypes.c_void_p(32512))
    if not _u32.RegisterClassExW(ctypes.byref(made)) and ctypes.get_last_error() != 1410:  # already there
        raise ctypes.WinError(ctypes.get_last_error())
    _window_class = (made, proc)


# ------------------------------------------------------------------ the sun --

class Sun:
    """The small sun at the edge of the screen. Lives on the stage's thread; make it with `raise_sun`."""

    def __init__(
        self, stage: Stage, *, place: dict[str, Any], opened: Callable[[], None], chose: Callable[[str], None],
        placed: Callable[[dict[str, Any]], None],
    ) -> None:
        self.stage, self.place = stage, dict(place)
        self._opened, self._chose, self._placed = opened, chose, placed
        self.glow, self.body = Layer(stage), Layer(stage, self._on)
        self.look: tuple[str, str, str] = ("rest", "", "")
        self.can_stop = False
        self.up = False
        self.screen, self.left, self.middle = rest_place(self.place, stage.screens)
        self.menu: Menu | None = None
        self._since = stage.clock()
        self._frame: Any = None
        self._held: tuple[int, int, int, int] | None = None  # where the mouse and the sun were when pressed
        self._dragged = False
        self._glide: tuple[float, tuple[int, int], tuple[int, int]] | None = None
        self._rose: float | None = None
        self._fall: tuple[Layer, Any, float] | None = None  # the window on its way into the hole, and since when
        self._guarded = 0.0

    # What it shows.

    @property
    def moves(self) -> bool:
        return self.up and self.stage.motion and self.look[0] in ("working", "speaking")

    @property
    def gliding(self) -> bool:
        return self._glide is not None or self._rose is not None

    @property
    def falling(self) -> bool:
        return self._fall is not None

    def settings(self, chosen: dict[str, Any]) -> None:
        if chosen.get("place") and self._held is None and chosen["place"] != self.place:
            self.place = dict(chosen["place"])
            self.settle(glide=False)

    def show(self, look: tuple[str, str, str], can_stop: bool = False) -> None:
        self.can_stop = can_stop
        if look != self.look:
            if look[0] != self.look[0]:
                self._since = self.stage.clock()
            self.look = look
            if self.up and not self.falling:
                self.paint()

    def rise(self) -> None:
        if self.up:
            return
        self.up = True
        self.settle(glide=False)
        if self.stage.motion:
            self._rose = self.stage.clock()
            self.glow.alpha = self.body.alpha = 0
        self.paint()
        self.raise_it()

    def swallow(self, shot: Shot) -> None:
        """Rise out of a small black hole that Orvima's window, which looks like this, falls into."""
        if self.up:
            return
        high, wide = shot.picture.shape[:2]
        screen = monitor_at(shot.at[0] + wide / 2, shot.at[1] + high / 2, self.stage.screens)
        chosen, self.place = self.place, {**self.place, "screen": screen.name}
        try:
            self._swallow(shot, screen)
        finally:
            self.place = chosen  # where the window was, for this time only

    def _swallow(self, shot: Shot, screen: Monitor) -> None:
        from . import hole  # noqa: PLC0415

        high, wide = shot.picture.shape[:2]
        self.settle(glide=False)
        box = (*shot.at, shot.at[0] + wide, shot.at[1] + high)
        if not self.stage.motion or any(not _inside(spot, box) for spot in approval_spots(stack())):
            self.rise()
            return
        fall = hole.Fall(shot.picture, shot.at, self.middle, screen.area, screen.scale)
        layer = Layer(self.stage)
        try:
            layer.put(fall.draw(0), fall.box[:2])
        except BaseException:
            layer.close()
            raise
        fall.picture = layer.pixels  # from now on it draws straight into the window
        layer.show()
        self.up = True
        # A moment for the real window to go from under it.
        self._fall = (layer, fall, self.stage.clock() + .12)
        self._guarded = self.stage.clock() + .5

    def _land(self) -> None:
        """The hole has become the sun, or something came up that must not be covered."""
        if self._fall is None:
            return
        layer, self._fall = self._fall[0], None
        if self.up:
            self.paint()
            self.raise_it()
        layer.close()

    def _tick_fall(self, now: float) -> None:
        from . import hole  # noqa: PLC0415

        layer, fall, began = self._fall  # type: ignore[misc]
        share = (now - began) / hole.SECONDS
        if now >= self._guarded:
            self._guarded = now + GUARD_SECONDS
            if any(meet(spot, layer.box) for spot in approval_spots(stack())):
                share = 1.0
        if share >= 1:
            self._land()
        elif share > 0:
            fall.draw(share)
            layer.changed(fall.changed)

    def set(self) -> None:
        self.up = False
        self._land()
        self.up, self._glide, self._rose, self._held = False, None, None, None
        self._close_menu()
        self.glow.hide()
        self.body.hide()
        self.glow.alpha = self.body.alpha = 255

    def close(self) -> None:
        self.set()
        self.glow.close()
        self.body.close()

    def raise_it(self) -> None:
        if self._fall is not None:
            self._fall[0].show()
        elif self.up:
            for layer in (self.glow, self.body, *((self.menu.layer,) if self.menu else ())):
                layer.show()

    def paint(self) -> None:
        from . import overlay_art as art  # noqa: PLC0415

        mood, words, more = self.look
        # In steps, so that a round of waves is drawn once and used again.
        t = round((self.stage.clock() - self._since) * 10) / 10 % art.WAVE_SECONDS if self.moves else 0.0
        self._frame = art.sun_frame(self.screen.scale, mood, words, more, left=self.left, t=t)
        at = self._corner()
        self.glow.put(art.for_window(self._frame.glow), at)
        self.body.put(art.for_window(self._frame.body), at)

    def _corner(self) -> tuple[int, int]:
        disc = self._frame.disc
        return self.middle[0] - (disc[0] + disc[2]) // 2, self.middle[1] - (disc[1] + disc[3]) // 2

    def _go(self, middle: tuple[int, int]) -> None:
        self.middle = middle
        if self._frame is not None:
            at = self._corner()
            self.glow.move(at)
            self.body.move(at)

    def settle(self, *, glide: bool = True) -> None:
        """Go to its place at the edge."""
        self._land()
        before, self._glide = self.middle, None
        self.screen, self.left, there = rest_place(self.place, self.stage.screens)
        if glide and self.stage.motion and self.up:
            self._glide = (self.stage.clock(), before, there)
            self.paint()  # its words may have to change sides
        else:
            self.middle = there
            if self.up:
                self.paint()

    def tick(self, now: float) -> None:
        if self._fall is not None:
            self._tick_fall(now)
            return
        if self._rose is not None:
            share = min(1.0, (now - self._rose) / .25)
            self.glow.fade(255 * share)
            self.body.fade(255 * share)
            if share >= 1:
                self._rose = None
        if self._glide is not None:
            began, start, there = self._glide
            share = min(1.0, (now - began) / .24)
            f = 1 - (1 - share) ** 3
            self._go((round(start[0] + (there[0] - start[0]) * f), round(start[1] + (there[1] - start[1]) * f)))
            if share >= 1:
                self._glide = None
        if self.moves and self._held is None:
            self.paint()
        if self.menu is not None:
            self.menu.watch()

    # What the mouse does.

    def _on(self, what: str, _x: int, _y: int) -> int | None:
        if what == "LBUTTONDOWN":
            self._glide = None
            self._held, self._dragged = (*self.stage.cursor(), *self.middle), False
            _u32.SetCapture(self.body.handle)
        elif what == "MOUSEMOVE" and self._held is not None:
            x, y = self.stage.cursor()
            dx, dy = x - self._held[0], y - self._held[1]
            if self._dragged or max(abs(dx), abs(dy)) > 5 * self.screen.scale:
                self._dragged = True
                self._close_menu()
                self._go((self._held[2] + dx, self._held[3] + dy))
        elif what == "LBUTTONUP" and self._held is not None:
            self._held = None
            _u32.ReleaseCapture()
            if self._dragged:
                self.place = place_after_drag(*self.middle, self.stage.screens)
                self.settle()
                self._tell(self._placed, self.place)
            else:
                self._close_menu()
                self._tell(self._opened)
        elif what == "CAPTURECHANGED" and self._held is not None:
            self._held = None  # Windows took the mouse away halfway
            self.settle()
        elif what == "RBUTTONUP":
            if self.menu is not None:
                self._close_menu()
            else:
                self.menu = Menu(self)
        else:
            return None
        return 0

    def rows(self) -> list[tuple[str, str]]:
        rows = [("stop", "Stop the task")] if self.can_stop else []
        rows += [("open", "Open Orvima"), ("draw", "Draw on the screen"), ("board", "Whiteboard")]
        rows += [("clear", "Clear the drawing"), ("away", "Put the sun away")]
        return rows

    def picked(self, name: str) -> None:
        self._close_menu()
        self._tell(self._chose, name)

    def _close_menu(self) -> None:
        if self.menu is not None:
            self.menu.layer.close()
            self.menu = None

    @staticmethod
    def _tell(who: Callable[..., None], *what: Any) -> None:
        """On a thread of its own: opening Orvima's window can take a while, and the sun must not stand still."""
        threading.Thread(target=who, args=what, daemon=True, name="orvima-sun-said").start()


class Menu:
    """The sun's menu. Drawn here, because one of Windows' own would take the keyboard from the app in use."""

    def __init__(self, sun: Sun) -> None:
        self.sun, self.over = sun, ""
        self.rows = sun.rows()
        self.layer = Layer(sun.stage, self._on)
        self._down = True  # the click that opened it may still be held
        self._paint()
        w, h = self.layer.size
        room, scale, (x, y) = sun.screen.work, sun.screen.scale, sun.middle
        away = round(22 * scale)
        left = x + away if sun.left else x - away - w
        self.layer.at = (
            min(max(left, room[0]), max(room[0], room[2] - w)), min(max(y - h // 2, room[1]), max(room[1], room[3] - h))
        )
        self.layer.changed()
        self.layer.show()

    def _paint(self) -> None:
        from . import overlay_art as art  # noqa: PLC0415

        panel = art.menu(self.sun.screen.scale, self.rows, self.over)
        self.parts = panel.parts
        self.layer.put(art.for_window(panel.picture), self.layer.at)

    def _on(self, what: str, x: int, y: int) -> int | None:
        name = _part(self.parts, x, y)
        if what == "MOUSEMOVE" and name != self.over:
            self.over = name
            self._paint()
        elif what == "LBUTTONUP" and name:
            self.sun.picked(name)
        else:
            return None
        return 0

    def watch(self) -> None:
        """Close it on Esc, and on a press anywhere else."""
        stage = self.sun.stage
        if stage.key_down(0x1B):
            self.sun._close_menu()
            return
        down = stage.key_down(0x01) or stage.key_down(0x02)
        if down and not self._down:
            x, y = stage.cursor()
            inside = any(a[0] <= x < a[2] and a[1] <= y < a[3] for a in (self.layer.box, self.sun.body.box))
            if not inside:
                self.sun._close_menu()
                return
        self._down = down


def _part(parts: list[tuple[str, Box]], x: int, y: int) -> str:
    return next((n for n, b in parts if b[0] <= x < b[2] and b[1] <= y < b[3]), "")


# -------------------------------------------------------------- Orvima's marks --

@dataclass
class Mark:
    """Something Orvima shows on the screen: a shape at a place, a few words, or both. It fades by itself."""

    shape: str  # circle, underline, arrow, words or strokes
    target: Box
    words: str = ""
    lines: list[Any] = field(default_factory=list)  # for "strokes": lists of points
    seconds: float = 8.0

    def lay_out(self, screens: list[Monitor]) -> None:
        """Work out every line and where the words go, on the screen the target is on."""
        from . import overlay_art as art  # noqa: PLC0415

        x, y = (self.target[0] + self.target[2]) / 2, (self.target[1] + self.target[3]) / 2
        screen = monitor_at(x, y, screens)
        s, room = screen.scale, screen.work
        width = 4.5 * s
        shown = art.for_window(art.label(self.words, s)) if self.words else None
        edge = round(12 * s)  # of shadow around the card
        size = (shown.shape[1] - 2 * edge, shown.shape[0] - 2 * edge) if shown is not None else (0, 0)
        around, gap = self.target, round(8 * s)
        paths: list[Any] = []
        at = (0, 0)
        if self.shape == "arrow":
            to_x = (room[0] + room[2]) / 2 - x or 1.0
            to_y = (room[1] + room[3]) / 2 - y or 1.0
            half_w, half_h = (self.target[2] - self.target[0]) / 2, (self.target[3] - self.target[1]) / 2
            # Mostly sideways, towards the side with more room.
            tail = (x + (half_w + 105 * s) * (1 if to_x > 0 else -1), y + (half_h + 34 * s) * (1 if to_y > 0 else -1))
            paths = art.at_it(self.target, tail, s)
            at = (round(tail[0]) + gap if to_x > 0 else round(tail[0]) - gap - size[0], round(tail[1]) - size[1] // 2)
        elif self.shape == "strokes":
            paths = self.lines
        elif self.shape == "underline":
            paths = [art.under_it(self.target, s)]
        elif self.shape == "circle":
            paths = [art.round_it(self.target, s)]
        self.strokes: list[Stroke] = [art.Stroke(p, art.SUN, width) for p in paths]
        for stroke in self.strokes:
            if self.shape != "arrow":
                around = art.join(around, stroke.box)
        if self.shape != "arrow":
            at = art.place_label(around, size, room, gap)
        at = (min(max(at[0], room[0]), max(room[0], room[2] - size[0])),
              min(max(at[1], room[1]), max(room[1], room[3] - size[1])))
        self._card = shown
        self.boxes: list[Box] = [b for b in (meet(s_.box, screen.area) for s_ in self.strokes) if b]
        self._card_box: Box | None = None
        if shown is not None:
            self.boxes.append((*at, at[0] + size[0], at[1] + size[1]))
            self._card_box = (at[0] - edge, at[1] - edge, at[0] + size[0] + edge, at[1] + size[1] + edge)
        parts = [*self.boxes, *([self._card_box] if self._card_box else [])]
        if not parts:
            raise Refused("There is nothing to draw there.")
        self.window: Box = parts[0]
        for box in parts[1:]:
            self.window = art.join(self.window, box)

    def open(self, stage: Stage) -> None:
        import numpy as np  # noqa: PLC0415

        left, top, right, bottom = self.window
        self.strokes = [s.moved(-left, -top) for s in self.strokes]
        self.layer = Layer(stage)
        self._began, self._shown, self._moves = stage.clock(), 0.0, stage.motion
        self.layer.put(np.zeros((bottom - top, right - left, 4), np.uint8), (left, top))
        if not self._moves:
            self._draw_to(1.0)
        self.layer.show()

    def _so_far(self, share: float) -> list[Stroke]:
        """The lines as far as they are drawn: one after the other, each at the same speed."""
        import numpy as np  # noqa: PLC0415

        lengths = [float(np.hypot(*np.diff(s.points, axis=0).T).sum()) + 1 for s in self.strokes]
        left, found = share * sum(lengths), []
        for stroke, length in zip(self.strokes, lengths, strict=True):
            if left <= 0:
                break
            found.append(stroke.until(left / length))
            left -= length
        return found

    def _draw_to(self, share: float) -> None:
        from . import overlay_art as art  # noqa: PLC0415

        if share <= self._shown:
            return
        whole = (0, 0, *self.layer.size)
        before, now = self._so_far(self._shown), self._so_far(share)
        dirty: Box | None = None
        for i, stroke in enumerate(now):
            old = len(before[i].points) if i < len(before) else 1
            if i < len(before) and before[i] is stroke:
                continue
            fresh = art.Stroke(stroke.points[max(0, old - 2):], stroke.colour, stroke.width).box
            dirty = art.join(dirty, fresh) if dirty else fresh
        if share >= 1 and self._card_box:
            card = tuple(v - self.window[i % 2] for i, v in enumerate(self._card_box))
            dirty = art.join(dirty, card) if dirty else card  # type: ignore[arg-type]
        self._shown = share
        dirty = meet(dirty, whole) if dirty else None
        if dirty is None:
            return
        part = art.ink(now, dirty)
        if share >= 1 and self._card is not None and self._card_box:
            import numpy as np  # noqa: PLC0415

            x, y = self._card_box[0] - self.window[0] - dirty[0], self._card_box[1] - self.window[1] - dirty[1]
            under = part[y : y + self._card.shape[0], x : x + self._card.shape[1]]
            card_ = self._card[: under.shape[0], : under.shape[1]].astype(np.uint16)
            under[:] = (card_ + under.astype(np.uint16) * (255 - card_[..., 3:]) // 255).clip(0, 255).astype(np.uint8)
        self.layer.pixels[dirty[1] : dirty[3], dirty[0] : dirty[2]] = part
        self.layer.changed(dirty)

    def moving(self, now: float) -> bool:
        return self._shown < 1 or (self._moves and now - self._began > self.seconds - FADE_SECONDS)

    def tick(self, now: float) -> bool:
        """False once it is over."""
        age = now - self._began
        if age >= self.seconds:
            return False
        if self._shown < 1:
            share = min(1.0, age / DRAW_SECONDS)
            self._draw_to(1 - (1 - share) ** 2)
        elif self._moves and age > self.seconds - FADE_SECONDS:
            self.layer.fade(255 * (self.seconds - age) / FADE_SECONDS)
        return True

    def close(self) -> None:
        self.layer.close()


# ------------------------------------------------------------ the person's pens --

class Sheet:
    """One screen to draw on."""

    def __init__(self, pens: Pens, screen: Monitor) -> None:
        self.pens, self.screen, self.board = pens, screen, False
        self.strokes: list[Stroke] = []
        self.layer = Layer(pens.stage, self._on)
        self._line: Stroke | None = None
        self._last: tuple[float, float] = (0, 0)
        import numpy as np  # noqa: PLC0415

        area = screen.area
        empty = np.zeros((area[3] - area[1], area[2] - area[0], 4), np.uint8)
        empty[..., 3] = 1  # one step from clear: Windows gives a click to what is under a wholly clear point
        self.layer.put(empty, area[:2])
        self.layer.show()

    def paint(self, part: Box | None = None) -> None:
        from . import overlay_art as art  # noqa: PLC0415

        w, h = self.layer.size
        area = meet(part, (0, 0, w, h)) if part else (0, 0, w, h)
        if area is None:
            return
        for top in range(area[1], area[3], 400):  # in strips, so a whole large screen needs little memory
            strip = (area[0], top, area[2], min(area[3], top + 400))
            drawn = art.ink(self.strokes, strip, board=self.board)
            if not self.board:
                drawn[..., 3][drawn[..., 3] == 0] = 1
            self.layer.pixels[strip[1] : strip[3], strip[0] : strip[2]] = drawn
        self.layer.changed(area)

    def _on(self, what: str, x: int, y: int) -> int | None:
        from . import overlay_art as art  # noqa: PLC0415

        if what == "SETCURSOR":
            _u32.SetCursor(_u32.LoadCursorW(None, ctypes.c_void_p(32515)))
            return 1
        if self.pens.kept:
            return None
        if what == "LBUTTONDOWN":
            self._line = art.Stroke([(x, y)], art.PENS[self.pens.colour], 4.5 * self.screen.scale)
            self._last = (x, y)
            self.strokes.append(self._line)
            self.pens.order.append(self)
            _u32.SetCapture(self.layer.handle)
            self.paint(self._line.box)
        elif what == "MOUSEMOVE" and self._line is not None:
            if (x, y) == self._last:
                return 0
            # Through the middles between points, which rounds the corners a mouse makes.
            start, (cx, cy) = self._line.points[-1], self._last
            end = ((cx + x) / 2, (cy + y) / 2)
            bend = [
                ((1 - u) ** 2 * start[0] + 2 * u * (1 - u) * cx + u * u * end[0],
                 (1 - u) ** 2 * start[1] + 2 * u * (1 - u) * cy + u * u * end[1])
                for u in (.25, .5, .75, 1)
            ]
            self._last = (x, y)
            self.paint(self._line.add(bend))
        elif what in ("LBUTTONUP", "CAPTURECHANGED") and self._line is not None:
            line, self._line = self._line, None
            if what == "LBUTTONUP":
                _u32.ReleaseCapture()
            self.paint(line.add([self._last]))
        else:
            return None
        return 0


class Pens:
    """The person draws: a sheet on every screen and a bar with the pens. Esc or Done ends it."""

    def __init__(self, stage: Stage, *, board: bool = False, after: Pens | None = None) -> None:
        self.stage, self.board, self.kept = stage, False, False
        self.colour, self.over = "blue", ""
        self.order: list[Sheet] = []  # which sheet each line is on, oldest first, for Undo
        self.sheets: list[Sheet] = []
        self.bar: Layer | None = None
        try:
            for screen in stage.screens:
                self.sheets.append(Sheet(self, screen))
            home = stage.sun.screen if stage.sun is not None and stage.sun.up else None
            self.home = next((s for s in self.sheets if s.screen == home), None) or next(
                (s for s in self.sheets if s.screen.main), self.sheets[0]
            )
            if after is not None:  # go on with the drawing that was kept
                for old in after.sheets:
                    mine = next(s for s in self.sheets if s.screen == old.screen)
                    mine.strokes = old.strokes
                    mine.paint()
                    self.order += [mine] * len(old.strokes)
                after.leave()
            self.bar = Layer(stage, self._on)
            self._hold: tuple[int, int, int, int] | None = None
            self._paint_bar()
            w, h = self.bar.size
            room = self.home.screen.work
            self.bar.at = ((room[0] + room[2] - w) // 2, room[3] - h - round(8 * self.home.screen.scale))
            self.bar.changed()
        except BaseException:
            self.leave()
            raise
        if board:
            self.press("board")
        stage.take_escape(True)
        stage.pens = self
        stage._on_top()

    def raise_bar(self) -> None:
        if self.bar is not None and self.bar.handle:
            self.bar.show()

    def _paint_bar(self) -> None:
        from . import overlay_art as art  # noqa: PLC0415

        panel = art.pens(self.home.screen.scale, self.colour, board=self.board, over=self.over)
        self.parts = panel.parts
        assert self.bar is not None
        self.bar.put(art.for_window(panel.picture), self.bar.at)

    def _on(self, what: str, x: int, y: int) -> int | None:
        name = _part(self.parts, x, y)
        if what == "LBUTTONDOWN":
            assert self.bar is not None
            self._hold = (*self.stage.cursor(), *self.bar.at)
            self._pressed, self._slid = name, False
            _u32.SetCapture(self.bar.handle)
        elif what == "MOUSEMOVE":
            if self._hold is not None:  # drag the bar out of the way
                cx, cy = self.stage.cursor()
                dx, dy = cx - self._hold[0], cy - self._hold[1]
                if self._slid or max(abs(dx), abs(dy)) > 6 * self.home.screen.scale:
                    self._slid = True
                    self.bar.move((self._hold[2] + dx, self._hold[3] + dy))  # type: ignore[union-attr]
            elif name != self.over:
                self.over = name
                self._paint_bar()
        elif what in ("LBUTTONUP", "CAPTURECHANGED") and self._hold is not None:
            self._hold = None
            if what == "LBUTTONUP":
                _u32.ReleaseCapture()
                if name and name == self._pressed and not self._slid:
                    self.press(name)
        else:
            return None
        return 0

    def press(self, name: str) -> None:
        """One of the buttons on the bar."""
        from . import overlay_art as art  # noqa: PLC0415

        if name in art.PENS:
            self.colour = name
        elif name == "undo" and self.order:
            sheet = self.order.pop()
            sheet.paint(sheet.strokes.pop().box)
        elif name == "clear":
            self.clear()
        elif name == "board":
            self.board = self.home.board = not self.board
            self.home.paint()
        elif name == "keep":
            self.keep()
            return
        elif name == "done":
            self.leave()
            return
        self._paint_bar()

    def clear(self) -> None:
        self.order.clear()
        for sheet in self.sheets:
            if sheet.strokes:
                sheet.strokes.clear()
                sheet.paint()

    def keep(self) -> None:
        """Leave the drawing up and give the mouse back. A board would hide the apps, so it goes."""
        if not self.order:
            self.leave()
            return
        self.kept = True
        self.stage.take_escape(False)
        for sheet in list(self.sheets):
            if not sheet.strokes:
                sheet.layer.close()
                self.sheets.remove(sheet)
                continue
            if sheet.board:
                sheet.board = self.board = False
                sheet.paint()
            sheet.layer.pass_clicks(True)
            sheet.layer.on = None
        if self.bar is not None:
            self.bar.close()

    def keep_off(self, spots: list[Box]) -> None:
        """A drawing that was kept makes way while a window where a person says yes is under it."""
        for sheet in self.sheets:
            ox, oy = sheet.screen.area[:2]
            lines = [(b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy) for b in (s.box for s in sheet.strokes)]
            covers = any(meet(line, spot) for line in lines for spot in spots)
            if covers and sheet.layer.shown:
                sheet.layer.hide()
            elif not covers and not sheet.layer.shown:
                sheet.layer.show()
                self.stage._on_top()

    def leave(self) -> None:
        self.stage.take_escape(False)
        for sheet in self.sheets:
            sheet.layer.close()
        self.sheets.clear()
        if self.bar is not None:
            self.bar.close()
        if self.stage.pens is self:
            self.stage.pens = None


# ------------------------------------------------------------ for the rest of Orvima --

_stage: Stage | None = None
_making = threading.Lock()


def stage() -> Stage:
    """This program's stage, started the first time it is needed."""
    global _stage
    if os.name != "nt":
        raise Refused(ONLY_WINDOWS)
    with _making:
        if _stage is None or not _stage.alive:
            _stage = Stage().start()
        return _stage


def running() -> Stage | None:
    """The stage if there is one already. Never starts it."""
    return _stage if _stage is not None and _stage.alive else None


@contextlib.contextmanager
def _around(what: Callable[[Stage], contextlib.AbstractContextManager[None]]) -> Iterator[None]:
    """Never in the way of the click or the picture it goes round: if the stage does not answer, go on without."""
    now = running()
    around = what(now) if now is not None else contextlib.nullcontext()
    try:
        around.__enter__()
    except Refused:
        around = contextlib.nullcontext()
    try:
        yield
    finally:
        with contextlib.suppress(Refused):
            around.__exit__(None, None, None)


def step_aside(x: int, y: int) -> contextlib.AbstractContextManager[None]:
    return _around(lambda now: now.step_aside(x, y))


def unseen() -> contextlib.AbstractContextManager[None]:
    return _around(lambda now: now.unseen())


def clear_everywhere() -> int:
    """Clear this program's drawings, and ask other Orvima programs, such as `orvima mcp`, to clear theirs."""
    now = running()
    count = now.clear() if now is not None else 0
    if os.name == "nt":
        _load()
        message, last = _u32.RegisterWindowMessageW("OrvimaClearDrawing"), None
        while last := _u32.FindWindowExW(None, last, CLASS, None):
            _u32.PostMessageW(last, message, 0, 0)
    return count
