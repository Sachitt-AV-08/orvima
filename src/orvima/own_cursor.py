"""Orvima's own cursor: its ring with the orange dot, flying to what it presses, with a few words beside it.

It is only a picture. Clicks pass through it, it presses nothing itself, and it keeps off the windows where a person
says yes. The dot always points the way it goes. Lives on the stage's thread; call `go`, `rest` and `leave` from any.
"""

from __future__ import annotations

import logging
import math
import os
import time
from functools import lru_cache
from typing import Any

from . import overlay, sun

log = logging.getLogger("orvima.cursor")

#: The way there takes this long at most, and a step waits for it no longer than that.
FLIGHT_SECONDS = 0.16
PULSE_SECONDS = 0.35
#: With nothing to do for this long, it goes.
IDLE_SECONDS = 4.0
SIDE = 64  # pixels of its window, before the screen's own scale
TURNS = 36
_DARK, _DOT, _WHITE = (43, 16, 34), (255, 116, 64), (255, 255, 255)


@lru_cache(maxsize=TURNS * 3)
def _picture(turn: int, side: int) -> Any:
    from PIL import Image, ImageDraw  # noqa: PLC0415

    from . import overlay_art as art  # noqa: PLC0415

    k, room = 4, side * 4
    u, mid = room / 64, room / 2
    glow = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    on = ImageDraw.Draw(glow)
    for r in range(side // 2, 0, -1):
        on.ellipse((side / 2 - r, side / 2 - r, side / 2 + r, side / 2 + r),
                   fill=(*_DOT, round(110 * (1 - 2 * r / side) ** 1.6)))
    big = Image.new("RGBA", (room, room), (*_WHITE, 0))
    pen = ImageDraw.Draw(big)
    ahead = turn * 360 / TURNS

    def ring(width: float, colour: tuple[int, int, int]) -> None:
        out = (13 + width / 2) * u
        pen.arc((mid - out, mid - out, mid + out, mid + out), ahead + 46, ahead + 314, (*colour, 255), round(width * u))
        for end in (46, 314):  # round ends
            a = math.radians(ahead + end)
            x, y, r = mid + 13 * u * math.cos(a), mid + 13 * u * math.sin(a), width / 2 * u
            pen.ellipse((x - r, y - r, x + r, y + r), fill=(*colour, 255))

    ring(9, _WHITE)
    ring(5.5, _DARK)
    a = math.radians(ahead)
    x, y = mid + 14 * u * math.cos(a), mid + 14 * u * math.sin(a)
    for r, colour in ((7.4 * u, _WHITE), (5.6 * u, _DOT)):
        pen.ellipse((x - r, y - r, x + r, y + r), fill=(*colour, 255))
    glow.alpha_composite(big.reduce(k))
    return art.for_window(glow)


@lru_cache(maxsize=24)
def _words(text: str, scale: float) -> Any:
    """A dark pill with white words, as wide as they are."""
    from PIL import Image  # noqa: PLC0415

    from . import overlay_art as art  # noqa: PLC0415

    size = round(14 * scale)
    line = art._line(text, size, 500)
    w, h = line.width + round(24 * scale), line.height + round(8 * scale)
    pill = Image.new("RGBA", (w, h), (*_DARK, 0))
    pill.putalpha(art._rounded((w, h), h / 2).point(lambda v: v * 235 // 255))
    art._write(pill, (round(12 * scale), round(4 * scale)), text, size, 500, _WHITE)
    return art.for_window(pill)


class Pointer:
    """Made and moved on the stage's thread."""

    def __init__(self, stage: Any) -> None:
        self.stage = stage
        self.body, self.card = overlay.Layer(stage), overlay.Layer(stage)
        self.at: tuple[float, float] | None = None
        self.words, self._turn, self._scale = "", 0, 1.0
        self._way: tuple[float, float, tuple[float, float], tuple[float, float]] | None = None
        self._pulse = self._used = 0.0

    @property
    def moving(self) -> bool:
        return self._way is not None or self.stage.clock() - self._pulse < PULSE_SECONDS

    @property
    def shown(self) -> bool:
        return self.body.shown

    def go(self, to: tuple[float, float], words: str, seconds: float) -> bool:
        """Set off. False when it may not be there: it is hidden instead."""
        spots = overlay.approval_spots(overlay.stack())
        if any(overlay._inside((*to, *to), spot) for spot in spots):
            self.hide()
            return False
        now = self.stage.clock()
        self._scale = overlay.monitor_at(*to, self.stage.screens).scale
        first = self.at is None or not self.shown
        start = self.at if not first else self._from()
        self._used, self.words = now, words
        far = math.hypot(to[0] - start[0], to[1] - start[1])
        if far > 3:
            self._turn = round(math.degrees(math.atan2(to[1] - start[1], to[0] - start[0])) / 360 * TURNS) % TURNS
        if self.stage.motion and seconds > 0 and far > 3:
            self._way, self.at = (now, seconds, start, to), start
        else:
            self._way, self.at = None, to
        self._draw()
        if first:
            self.body.show()
        return True

    def _from(self) -> tuple[float, float]:
        """The first time it comes out of the sun, else from the middle of the screen's foot."""
        raised = self.stage.sun
        if raised is not None and raised.up:
            return tuple(map(float, raised.middle))  # type: ignore[return-value]
        left, _top, right, bottom = self.stage.screens[0].work
        return (left + right) / 2, bottom - 40.0

    def pulse(self) -> None:
        self._pulse = self._used = self.stage.clock()

    def _draw(self) -> None:
        side = round(SIDE * self._scale)
        x, y = self.at  # type: ignore[misc]
        picture = _picture(self._turn, side)
        age = (self.stage.clock() - self._pulse) / PULSE_SECONDS
        if self.stage.motion and 0 <= age < 1:
            picture = self._with_wave(picture, side, age)
        self.body.put(picture, (round(x - side / 2), round(y - side / 2)))
        if not self.words:
            self.card.hide()
            return
        card = _words(self.words, self._scale)
        room = overlay.monitor_at(x, y, self.stage.screens).work
        left = x + 22 * self._scale
        if left + card.shape[1] > room[2]:
            left = x - 22 * self._scale - card.shape[1]
        self.card.put(card, (round(left), round(min(y + 16 * self._scale, room[3] - card.shape[0]))))
        if not self.card.shown:
            self.card.show()

    @staticmethod
    def _with_wave(picture: Any, side: int, age: float) -> Any:
        import numpy as np  # noqa: PLC0415

        ys, xs = np.ogrid[:side, :side]
        away = np.hypot(xs - side / 2 + .5, ys - side / 2 + .5) / (side / 2)
        line = np.clip(1 - np.abs(away - (.35 + .6 * age)) * 14, 0, 1) * (1 - age) * 230
        wave = np.dstack([line * c / 255 for c in (*_DOT[::-1], 255)])
        return np.clip(wave + picture * (1 - line[..., None] / 255), 0, 255).astype(np.uint8)

    def tick(self, now: float) -> None:
        if not self.shown:
            return
        if self._way:
            began, seconds, start, to = self._way
            share = min(1.0, (now - began) / seconds)
            eased = 1 - (1 - share) ** 3
            up = math.sin(eased * math.pi) * min(60.0, math.hypot(to[0] - start[0], to[1] - start[1]) * .16)
            self.at = start[0] + (to[0] - start[0]) * eased, start[1] + (to[1] - start[1]) * eased - up
            if share >= 1:
                self._way = None
            self._draw()
        elif now - self._pulse < PULSE_SECONDS + .05:
            self._draw()
        elif now - self._used > IDLE_SECONDS:
            self.hide()

    def keep_off(self, spots: list[Any]) -> None:
        if self.shown and any(overlay.meet(self.body.box, s) or overlay.meet(self.card.box, s) for s in spots):
            self.hide()

    def hide(self) -> None:
        self._way = None
        self.body.hide()
        self.card.hide()

    def close(self) -> None:
        self.body.close()
        self.card.close()


# ------------------------------------------------------------ from any thread --


def wanted() -> bool:
    return os.name == "nt" and sun.settings()["cursor"]


def _on_stage(act: Any, *, start: bool = False) -> Any:
    """Never in the way of a job: when the screen does not answer, the job goes on without it."""
    try:
        stage = overlay.stage() if start else overlay.running()
        if stage is None:
            return None

        def work() -> Any:
            if stage.pointer is None:
                if not start:
                    return None
                stage.pointer = Pointer(stage)
            result = act(stage.pointer)
            stage._set_pace()
            return result

        return stage.do(work, seconds=1.0)
    except Exception:  # noqa: BLE001 - only a picture
        log.info("the cursor could not be shown", exc_info=True)
        return None


def go(x: float, y: float, words: str) -> None:
    """Fly there, and come back when it has arrived."""
    began = time.monotonic()
    if _on_stage(lambda p: p.go((x, y), words, FLIGHT_SECONDS), start=True) and overlay.running().motion:
        time.sleep(max(0.0, FLIGHT_SECONDS - (time.monotonic() - began)))


def pressed(box: tuple[int, int, int, int] | None) -> None:
    """Show the press, and then make room, so that the button's own words can be read."""
    _on_stage(lambda p: p.pulse())
    if box is not None and box[2] - box[0] < 700:
        _on_stage(lambda p: p.go((box[2] + 6, box[3] + 4), p.words, 0.2) if p.shown else None)


def says(words: str) -> None:
    """New words where it is."""
    _on_stage(lambda p: p.go(p.at, words, 0) if p.shown and p.at else None)


def leave() -> None:
    _on_stage(lambda p: p.hide())
