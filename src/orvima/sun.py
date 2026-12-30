"""The sun's settings, and what it says about what Orvima is doing.

One small file holds the choices, so that the app and `orvima mcp`, which are two programs, follow the same ones.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

log = logging.getLogger("orvima.sun")

#: Everything can be turned off by itself.
DEFAULTS: dict[str, bool] = {
    "sun": True,  # the sun at the edge of the screen while Orvima's window is away
    "cursor": True,  # Orvima's own cursor flies to what it presses, and leaves your mouse alone where it can
    "drawing": True,  # Orvima may point and draw on the screen
    "voice": True,  # and may say a line out loud with it
    "hole": True,  # when a job opens an app, the window falls into a small black hole and becomes the sun
    "motion": True,  # things move; off, they simply appear. Until the person chooses, as Windows is set
    "key": True,  # Windows + Alt + O calls Orvima from anywhere, and sends it away again
    "in_shares": False,  # other people see the sun and the drawings when you share or record your screen
}
#: Where the sun sits: the screen's name, and the middle of its bottom edge or how far down its left or right one.
PLACE = {"screen": "", "bottom": True, "left": False, "down": .62}

_LOCK = threading.Lock()
_told: list[Callable[[dict[str, Any]], None]] = []


def _file() -> Path:
    return Path.home() / ".orvima" / "sun.json"


def windows_moves() -> bool:
    """Whether "Animation effects" is on in Windows' own settings."""
    if os.name != "nt":
        return True
    on = ctypes.c_int(1)
    ctypes.WinDLL("user32").SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


def _read() -> dict[str, Any]:
    try:
        found = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _tidy(found: dict[str, Any]) -> dict[str, Any]:
    kept: dict[str, Any] = {k: found[k] if isinstance(found.get(k), bool) else v for k, v in DEFAULTS.items()}
    place = found.get("place") if isinstance(found.get("place"), dict) else {}
    down = place.get("down")
    kept["place"] = {
        "screen": str(place.get("screen") or "")[:200],
        # A place remembered before the bottom could be chosen is at a side.
        "bottom": place.get("bottom", "down" not in place) is True,
        "left": place.get("left") is True,
        "down": min(1.0, max(0.0, float(down))) if isinstance(down, (int, float)) else PLACE["down"],
    }
    return kept


def settings() -> dict[str, Any]:
    return _as_it_is(_read())


def _as_it_is(found: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(found.get("motion"), bool):
        found = {**found, "motion": windows_moves()}
    return _tidy(found)


def change(**what: Any) -> dict[str, Any]:
    """Remember these choices and tell whoever follows them. Unknown ones are a mistake in the code."""
    unknown = set(what) - {*DEFAULTS, "place"}
    if unknown:
        raise ValueError(f"no such setting: {', '.join(sorted(unknown))}")
    with _LOCK:
        found = {**_read(), **what}
        now = _as_it_is(found)
        kept = {k: v for k, v in now.items() if k != "motion" or isinstance(found.get("motion"), bool)}
        path = _file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fresh = path.with_suffix(".new")
            fresh.write_text(json.dumps(kept, indent=1), encoding="utf-8")
            os.replace(fresh, path)
        except OSError:
            log.warning("could not remember the sun's settings", exc_info=True)
    for tell in list(_told):
        tell(now)
    return now


def follow(tell: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
    """Be told of every change. Returns a way to stop."""
    _told.append(tell)
    return lambda: _told.remove(tell) if tell in _told else None


# --------------------------------------------------------------- what it says --

class Look(NamedTuple):
    mood: str
    words: str = ""
    more: str = ""


REST = Look("rest")
DONE_SECONDS = 5.0
_ENDED = {"done": Look("done", "Done"), "failed": Look("rest", "It did not finish", "Click to see why"),
          "stopped": Look("rest", "Stopped")}


class Follow:
    """Turns what is going on into what the sun shows, one look at a time."""

    def __init__(self) -> None:
        self._known: set[str] | None = None  # runs that were over the last time it looked
        self._last, self._until = REST, 0.0

    def look(self, rows: list[dict[str, Any]], waiting: int, now: float, *, speaking: bool = False) -> Look:
        over = {r["id"]: r["state"] for r in rows if r["state"] != "working"}
        # What had ended before it first looked is old news.
        fresh = [state for key, state in over.items() if self._known is not None and key not in self._known]
        self._known = set(over)
        busy = [r for r in rows if r["state"] == "working"]
        news = next((s for s in reversed(fresh) if s in _ENDED), "")
        if news and not busy:
            self._last, self._until = _ENDED[news], now + DONE_SECONDS
        if waiting:
            self._until = 0.0
            words = "Needs your yes" if waiting == 1 else f"{waiting} things need your yes"
            return Look("waiting", words, "Click to open Orvima")
        if busy:
            self._until = 0.0
            return Look("working", busy[-1]["words"] or "Working")
        if now < self._until:
            return self._last
        return Look("speaking") if speaking else REST
