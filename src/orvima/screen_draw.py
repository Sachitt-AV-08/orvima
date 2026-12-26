"""Tools that show the person something on their own screen: point at it, draw on it, wipe it off.

They never click, type or change anything, and everything drawn fades by itself. The words are plain text on a card
that says "Orvima", never longer than a line or two, so they cannot pass for a message from Windows or for the
question where a person says yes.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import uuid
from typing import Any

from . import front_window, overlay, sun
from .doing import plain

SHAPES = ("circle", "underline", "arrow", "words")
MOST_WORDS, MOST_SAID = 120, 400
MOST_LINES, MOST_POINTS = 12, 300
SHORTEST, LONGEST = 2.0, 60.0
#: How long an app may take to list what is in its window.
FIND_SECONDS = 5.0
_LOCAL = ("", "local", "local:desktop")


def screen_point(
    text: str = "", x: float | None = None, y: float | None = None, width: float = 0, height: float = 0,
    shape: str = "circle", label: str = "", say: str = "", seconds: float = 8, window: str = "",
    peer_id: str = "local:desktop",
) -> dict[str, Any]:
    """Show the person where something is on their screen: draw round it, with a few words beside it.

    It only shows. It never clicks. Give `text`, the words of a button, field or heading in the window in front, or
    the place, or both where several have that name: `x`, `y` is its middle in screen pixels, as desktop_click takes
    them, with its `width` and `height`.
    `shape` is circle, underline, arrow or words (the label alone). `label` is a short plain note. `say` is a line
    spoken in Orvima's voice. It fades after `seconds`, from 2 to 60. Give `window`, part of a window's title, to have
    nothing drawn unless that window is in front: the person may have clicked on another one.
    """
    def show() -> dict[str, Any]:
        front = front_window.front_window()
        title = plain(front.title, 80) if front else ""
        if plain(window) and plain(window).casefold() not in title.casefold():
            raise overlay.Refused(
                f"Nothing was drawn: \u201c{title or 'another window'}\u201d is in front, "
                f"not \u201c{plain(window, 60)}\u201d."
            )
        if shape not in SHAPES:
            raise overlay.Refused(f"shape is one of {', '.join(SHAPES)}")
        note, found = "", ""
        if plain(text):
            near = None if x is None or y is None else (float(x), float(y))
            box, found, others = _find(plain(text, 200), near)
            if others and near is None:
                note = f"{others + 1} things there have that name. This is the first."
        elif x is None or y is None:
            raise overlay.Refused("say what to point at: text, or x and y")
        else:
            box = _box(float(x), float(y), float(width or 0), float(height or 0), shape)
        words = plain(label, MOST_WORDS)
        if shape == "words" and not words:
            raise overlay.Refused("with shape words there has to be a label")
        _put(overlay.Mark(shape, box, words, seconds=_seconds(seconds)))
        what = f"{shape} at \u201c{plain(found, 60)}\u201d" if found else shape
        return {"shown": what, "window": title, **({"note": note} if note else {})}

    return _do(show, say, peer_id)


def screen_draw(
    strokes: list[list[list[float]]], label: str = "", say: str = "", seconds: float = 8,
    peer_id: str = "local:desktop",
) -> dict[str, Any]:
    """Draw lines on the person's screen, to sketch or connect things. It only shows. It never clicks.

    `strokes` is a list of lines, each a list of [x, y] points in screen pixels, as desktop_click takes them: at most
    12 lines of 300 points. `label` is a short plain note beside them, `say` a line spoken in Orvima's voice. It
    fades after `seconds`, from 2 to 60.
    """
    def show() -> dict[str, Any]:
        lines = _lines(strokes)
        every = [p for line in lines for p in line]
        xs, ys = [p[0] for p in every], [p[1] for p in every]
        box = (int(min(xs)), int(min(ys)), int(max(xs)) + 1, int(max(ys)) + 1)
        _put(overlay.Mark("strokes", box, plain(label, MOST_WORDS), lines=lines, seconds=_seconds(seconds)))
        return {"shown": f"{len(lines)} line{'s' if len(lines) != 1 else ''}"}

    return _do(show, say, peer_id)


def screen_clear(peer_id: str = "local:desktop") -> dict[str, Any]:
    """Take what Orvima drew off the person's screen now, and stop the line it is saying."""
    def clear() -> dict[str, Any]:
        now = overlay.running()
        count = now.do(lambda: (len(now.marks), now._drop_marks())[0]) if now is not None else 0
        _hush()
        return {"cleared": count}

    return _do(clear, "", peer_id, always=True)


SCREEN_TOOLS = (screen_point, screen_draw, screen_clear)
SCREEN_TOOL_NAMES = frozenset(fn.__name__ for fn in SCREEN_TOOLS)


def in_other_units(args: dict[str, Any], across: float, down: float) -> dict[str, Any]:
    """The same arguments with every place and size multiplied, for a picture that is not as large as the screen."""
    out = dict(args)
    for keys, by in ((("x", "width"), across), (("y", "height"), down)):
        for key in keys:
            if isinstance(out.get(key), (int, float)):
                out[key] = out[key] * by
    if isinstance(out.get("strokes"), list):
        try:
            out["strokes"] = [[[float(p[0]) * across, float(p[1]) * down] for p in line] for line in out["strokes"]]
        except (TypeError, ValueError, IndexError):
            pass  # refused later, with the reason
    return out


# ------------------------------------------------------------------ helpers --

def _do(act: Any, say: str, peer_id: str, *, always: bool = False) -> dict[str, Any]:
    if str(peer_id or "") not in _LOCAL:
        return {"ok": False, "error": "This draws only on the screen of the computer Orvima runs on."}
    if os.name != "nt":
        return {"ok": False, "error": overlay.ONLY_WINDOWS}
    chosen = sun.settings()
    if not chosen["drawing"] and not always:
        return {"ok": False, "error": "The person turned off drawing on the screen in Orvima's Settings."}
    try:
        result = act()
    except ValueError as exc:  # Refused is one
        return {"ok": False, "error": str(exc)}
    except OSError as exc:
        return {"ok": False, "error": f"Windows would not let Orvima draw on the screen: {exc}"}
    return {"ok": True, **result, **(_speak(say, chosen) if plain(say) else {})}


def _put(mark: overlay.Mark) -> None:
    now = overlay.stage()
    if not (0 <= mark.target[2] - mark.target[0] < 100_000 and 0 <= mark.target[3] - mark.target[1] < 100_000):
        raise overlay.Refused("that size makes no sense")
    if not any(overlay.meet(mark.target, m.area) for m in now.screens):
        sizes = "; ".join(f"{m.area[0]},{m.area[1]} to {m.area[2]},{m.area[3]}" for m in now.screens)
        raise overlay.Refused(f"that is not on a screen. The screens go from {sizes}")
    now.settings(sun.settings())
    now.add_mark(mark)


def _seconds(value: Any) -> float:
    try:
        return min(LONGEST, max(SHORTEST, float(value)))
    except (TypeError, ValueError):
        return 8.0


def _box(x: float, y: float, w: float, h: float, shape: str) -> overlay.Box:
    if w < 0 or h < 0 or max(abs(v) for v in (x, y, w, h)) > 100_000 or any(v != v for v in (x, y, w, h)):
        raise overlay.Refused("x, y, width and height have to be ordinary screen pixels")
    w = w or (70 if shape == "underline" else 30)
    h = h or 30
    return (round(x - w / 2), round(y - h / 2), round(x + w / 2), round(y + h / 2))


def _lines(strokes: Any) -> list[list[tuple[float, float]]]:
    wrong = overlay.Refused("strokes is a list of lines, and each line a list of [x, y] points in screen pixels")
    if not isinstance(strokes, (list, tuple)) or not strokes:
        raise wrong
    if len(strokes) > MOST_LINES or any(
        not isinstance(line, (list, tuple)) or not 0 < len(line) <= MOST_POINTS for line in strokes
    ):
        raise overlay.Refused(f"at most {MOST_LINES} lines, each of 1 to {MOST_POINTS} points")
    try:
        lines = [[(float(p[0]), float(p[1])) for p in line] for line in strokes]
    except (TypeError, ValueError, IndexError):
        raise wrong from None
    if any(not abs(v) < 100_000 for line in lines for p in line for v in p):
        raise wrong
    return lines


def _hush() -> None:
    # Loading the voice takes seconds, and a voice that was never loaded is not saying anything.
    voice = sys.modules.get(f"{__package__}.voice")
    if voice is not None:
        voice.hush()


def _speak(words: str, chosen: dict[str, Any]) -> dict[str, Any]:
    """Say it in the background, so what is on the screen and the voice come together."""
    if not chosen["voice"]:
        return {"said": False, "why_silent": "The person turned off speaking with what is shown."}
    from . import voice  # noqa: PLC0415

    if not (voice._EDGE_AVAILABLE and voice._AUDIO_AVAILABLE):
        return {"said": False, "why_silent": 'The voice is not installed: pip install "orvima[voice]"'}
    voice.hush()
    line = plain(words, MOST_SAID)
    threading.Thread(
        target=voice.voice_say, args=(line,), kwargs={"style": "vision"}, daemon=True, name="orvima-says"
    ).start()
    return {"said": True}


# ---------------------------------------------------- finding a thing by its name --

def _find(name: str, near: tuple[float, float] | None = None) -> tuple[overlay.Box, str, int]:
    """Where the thing with these words is in the window in front, its full name, and how many more there are."""
    front = front_window.front_window()
    if front is None:
        raise overlay.Refused("It could not be told which window is in front. Give x and y instead.")
    if front_window.approval_page_in_front():
        raise overlay.Refused("The window in front is the one where the person says yes. Nothing is drawn there.")
    found = _best(name, _parts_of(front.handle), near) or _read_it(name)
    if found is None:
        raise overlay.Refused(
            f"\u201c{plain(name, 60)}\u201d was not found in the window in front. "
            "Take a desktop_snapshot and give x and y."
        )
    return found


def _best(
    name: str, parts: list[tuple[str, overlay.Box]], near: tuple[float, float] | None = None,
) -> tuple[overlay.Box, str, int] | None:
    """The closest name: the same words, then words that start with it, then a name with it inside, shortest first.
    Of several with the same words, the one nearest to `near`."""
    want = " ".join(name.casefold().split())
    ranked = []
    for i, (full, box) in enumerate(parts):
        have = " ".join(full.casefold().split())
        bare = have.rstrip(":*. \u2026")
        rank = 0 if want in (have, bare) else 1 if have.startswith(want) else 2 if want in have else 9
        if rank < 9 and box[2] - box[0] > 1 and box[3] - box[1] > 1:
            away = 0.0 if near is None else abs((box[0] + box[2]) / 2 - near[0]) + abs((box[1] + box[3]) / 2 - near[1])
            ranked.append((rank, len(have) if rank else 0, away, i, full, box))
    if not ranked:
        return None
    ranked.sort(key=lambda r: r[:4])
    rank, _length, _away, _i, full, box = ranked[0]
    # A button and the words inside it are one thing.
    others = [r for r in ranked[1:] if r[0] == rank == 0 and overlay.meet(r[5], box) is None]
    return box, full, len(others)


def _read_it(name: str) -> tuple[overlay.Box, str, int] | None:
    """Read the picture of the window in front, for apps that do not say what is in them. Needs Tesseract."""
    from . import remote_desktop, vision  # noqa: PLC0415

    if not vision._tesseract_available():
        return None
    import tempfile  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    frame = remote_desktop.capture_desktop_frame(fmt="png", max_width=0, only_window=True)
    if not frame.get("ok"):
        return None
    path = Path(tempfile.gettempdir()) / f"orvima-look-{uuid.uuid4().hex}.png"
    try:
        path.write_bytes(frame["bytes"])
        seen = vision.vision_find_text(str(path), name)
    finally:
        path.unlink(missing_ok=True)
    spots = [m for m in seen.get("matches") or [] if "w" in m]
    if not spots:
        return None
    m = spots[0]
    return (m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"]), str(m["text"]), len(spots) - 1


def _parts_of(window: int) -> list[tuple[str, overlay.Box]]:
    """The named parts of a window, as a screen reader would hear them. Empty when the app does not say in time."""
    found: list[tuple[str, overlay.Box]] = []

    def ask() -> None:
        try:
            found.extend(_ask_windows(window))
        except (OSError, ValueError):
            pass  # an app that does not answer; the picture is read instead

    asking = threading.Thread(target=ask, daemon=True, name="orvima-find")
    asking.start()
    asking.join(FIND_SECONDS)
    return list(found) if not asking.is_alive() else []


def _ask_windows(window: int) -> list[tuple[str, overlay.Box]]:
    """UI Automation, called directly: the numbers are the places of its functions in Windows' own tables."""
    from ctypes import wintypes as w  # noqa: PLC0415

    ole, oleaut = ctypes.OleDLL("ole32"), ctypes.WinDLL("oleaut32")
    oleaut.SysFreeString.argtypes = [ctypes.c_void_p]
    PTR, INT = ctypes.c_void_p, ctypes.c_int

    def call(this: Any, place: int, *args: Any, kinds: tuple[Any, ...]) -> None:
        table = ctypes.cast(ctypes.cast(this, ctypes.POINTER(PTR))[0], ctypes.POINTER(PTR))
        answer = ctypes.WINFUNCTYPE(ctypes.c_long, PTR, *kinds)(table[place])(this, *args)
        if answer < 0:
            raise OSError(f"UI Automation said {answer & 0xFFFFFFFF:#x}")

    owned: list[Any] = []

    def new(this: Any, place: int, *args: Any, kinds: tuple[Any, ...] = ()) -> Any:
        out = PTR()
        call(this, place, *args, ctypes.byref(out), kinds=(*kinds, ctypes.POINTER(PTR)))
        if not out:
            raise OSError("UI Automation gave nothing")
        owned.append(out)
        return out

    def guid(text: str) -> Any:
        return (ctypes.c_uint8 * 16).from_buffer_copy(uuid.UUID(text).bytes_le)

    ctypes.windll.ole32.CoInitializeEx(None, 0)
    rows: list[tuple[str, overlay.Box]] = []
    try:
        with overlay._real_pixels():
            uia = PTR()
            ole.CoCreateInstance(
                guid("ff48dba4-60ef-4201-aa87-54103eef594e"), None, 1, guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"),
                ctypes.byref(uia),
            )
            owned.append(uia)
            root = new(uia, 6, window, kinds=(w.HWND,))
            wanted = new(uia, 20)
            for what in (30005, 30001, 30022, 30019):  # name, box, off the screen, password
                call(wanted, 3, what, kinds=(INT,))
            every = new(uia, 18)  # what a person can perceive, without the scaffolding
            found = new(root, 8, 4, every, wanted, kinds=(INT, PTR, PTR))
            count = INT()
            call(found, 3, ctypes.byref(count), kinds=(ctypes.POINTER(INT),))
            for i in range(min(count.value, 5000)):
                part = PTR()
                call(found, 4, i, ctypes.byref(part), kinds=(INT, ctypes.POINTER(PTR)))
                try:
                    hidden, secret, name, box = INT(), INT(), PTR(), w.RECT()
                    call(part, 70, ctypes.byref(hidden), kinds=(ctypes.POINTER(INT),))
                    call(part, 67, ctypes.byref(secret), kinds=(ctypes.POINTER(INT),))
                    call(part, 55, ctypes.byref(name), kinds=(ctypes.POINTER(PTR),))
                    words = ctypes.wstring_at(name) if name else ""
                    oleaut.SysFreeString(name)
                    call(part, 75, ctypes.byref(box), kinds=(ctypes.POINTER(w.RECT),))
                    if words.strip() and not hidden.value and not secret.value:
                        rows.append((words, (box.left, box.top, box.right, box.bottom)))
                finally:
                    call(part, 2, kinds=())
    finally:
        for thing in reversed(owned):
            if thing:
                call(thing, 2, kinds=())  # Release
        ctypes.windll.ole32.CoUninitialize()
    return rows
