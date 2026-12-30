"""Orvima's window falling into a black hole that turns into the sun. Pictures only: no window is made here.

The window's own picture is bent, never redrawn: every point is looked up further out along a spiral, as if it were
being pulled in. The hole's radius, the pull and the turn depend only on the distance from the middle, so one small
table per picture is enough and a frame takes a few hundredths of a second.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from math import pi, sqrt
from typing import Any

import numpy as np
from PIL import Image

from . import overlay_art as art

Box = tuple[int, int, int, int]
#: How long it takes, and the largest the hole gets: its radius at 100% scaling.
SECONDS, RADIUS = 1.7, 44
#: When the window is gone and the hole starts to become the sun.
GONE = .80
#: The picture of the hole reaches this many radii from its middle.
REACH = 2.9
_STRIPS = 8
_hands = ThreadPoolExecutor(_STRIPS, thread_name_prefix="orvima-hole")


def _ease(a: float, b: float, t: float) -> float:
    return float(art._smooth(a, b, np.float32(t)))


@lru_cache(maxsize=4)
def _hole(radius: int) -> Any:
    """A black hole seen from a little above its disc of light. Premultiplied, on a square of REACH radii."""
    n = round(radius * REACH) * 2
    y, x = (np.mgrid[0:n, 0:n].astype(np.float32) + .5 - n / 2) / radius
    d, turn = np.hypot(x, y), np.arctan2(y, x)
    gold, orange, deep = (np.array(k, np.float32) for k in ((255, 233, 160), (255, 116, 64), (178, 38, 20)))

    def fire(far: Any, strength: Any) -> tuple[Any, Any]:
        far = np.clip(far, 0, 1)[..., None]
        paint = np.where(far < .4, gold + (orange - gold) * far / .4, orange + (deep - orange) * (far - .4) / .6)
        return paint, np.clip(strength, 0, 1)[..., None]

    # The side of the disc that comes towards you is brighter.
    side = .74 - .26 * np.cos(turn)
    fine = .86 + .14 * np.sin(d * 34 + np.sin(turn * 2) * 1.4)
    # The ring: light from behind the hole, bent around it.
    out = np.zeros((n, n, 4), np.float32)

    def lay(paint: Any, solid: Any) -> None:
        out[..., :3] = out[..., :3] * (1 - solid) + paint * solid
        out[..., 3:] = out[..., 3:] * (1 - solid) + 255 * solid

    halo = np.exp(-np.maximum(d - 1, 0) * 1.7) * art._smooth(REACH, REACH - .9, d) * .62
    lay(*fire(np.full_like(d, .52), halo * side))
    ring = np.exp(-(((d - 1.16) / .13) ** 2)) * side * fine
    lay(*fire(np.abs(d - 1.10) * 2.6, ring * 1.25))
    lay(np.zeros(3, np.float32), art._smooth(1.02, .97, d)[..., None])
    lay(*fire(np.zeros_like(d), np.exp(-(((d - 1.03) / .022) ** 2)) * .9))
    # The disc itself, thin, tipped, and passing in front.
    flat = np.hypot(x, y / .17)
    in_front = np.where(y > -.02, 1, art._smooth(.98, 1.04, d))
    disc = art._smooth(1.08, 1.3, flat) * art._smooth(2.62, 1.7, flat) * in_front
    lay(*fire((flat - 1.15) / 1.6, disc * (.80 - .20 * np.sign(x) * np.minimum(np.abs(x), 1)) * (.88 + .12 * fine)))
    # A little grain, or the soft glow would show as rings.
    out[..., 3] = np.minimum(out[..., 3], 254.4)
    grain = np.random.default_rng(1).random((n, n, 1), np.float32)
    return np.clip(out + grain, 0, 255).astype(np.uint8)


@lru_cache(maxsize=4)
def _sun(radius: int) -> tuple[Any, int]:
    """The sun as large as the hole, premultiplied, and how much room there is around it."""
    room = round(radius * 2 * art.HALO / art.DISC)
    glow, ball = art._sun(radius * 2, room, "rest", 0.0)
    glow.alpha_composite(ball)
    solid = np.asarray(glow, np.float32)
    solid[..., :3] *= solid[..., 3:] / 255
    grain = np.random.default_rng(2).random((*solid.shape[:2], 1), np.float32)
    return np.where(solid[..., 3:] < 254, solid + grain, solid).astype(np.uint8), room


def warm_up(scale: float) -> None:
    """Draw the parts that are always the same ahead of time, so the first fall does not start late."""
    _hole(round(RADIUS * scale))
    _sun(round(RADIUS * scale))


class Fall:
    """One window falling in. `picture` is what the window looks like: blue, green, red, alpha, premultiplied."""

    def __init__(self, picture: Any, at: tuple[int, int], middle: tuple[int, int], room: Box, scale: float) -> None:
        self.radius, self.scale, self.middle = round(RADIUS * scale), scale, middle
        high, wide = picture.shape[:2]
        reach = round(self.radius * REACH) + 2
        corners = [(x - middle[0], y - middle[1]) for x in (at[0], at[0] + wide) for y in (at[1], at[1] + high)]
        self._edge = max(float(np.hypot(*c)) for c in corners)
        reach = max(reach, round(self._edge))  # it swings out as far as its corners
        self.box: Box = (
            max(room[0], min(at[0], middle[0] - reach)), max(room[1], min(at[1], middle[1] - reach)),
            min(room[2], max(at[0] + wide, middle[0] + reach)), min(room[3], max(at[1] + high, middle[1] + reach)),
        )
        # One see-through row and column around it, where everything that is not the window is looked up.
        self._from = np.zeros((high + 2, wide + 2), np.uint32)
        self._from[1:-1, 1:-1] = np.ascontiguousarray(picture).view(np.uint32)[..., 0]
        self._offset = (middle[0] - at[0] + 1, middle[1] - at[1] + 1)
        w, h = self.box[2] - self.box[0], self.box[3] - self.box[1]
        self._x = np.arange(w, dtype=np.float32) + self.box[0] - middle[0] + .5
        self._y = (np.arange(h, dtype=np.float32) + self.box[1] - middle[1] + .5)[:, None]
        self._far = np.sqrt(self._x**2 + self._y**2).astype(np.int32)
        self._most = int(self._far.max()) + 1
        self.picture = np.zeros((h, w, 4), np.uint8)
        self._drawn: Box = (0, 0, w, h)
        #: The part of the picture that the last frame changed.
        self.changed: Box = self._drawn

    def draw(self, share: float) -> Any:
        """The picture at this share of the way, from the untouched window to a small sun."""
        t = min(1.0, max(0.0, share))
        far = sqrt(max(0.0, self._edge**2 - self._pull(t / GONE))) if t < GONE else 0.0
        now = self._square(max(far, self.radius * REACH) + 2)
        before, self._drawn = self._drawn, now
        self.changed = (min(before[0], now[0]), min(before[1], now[1]), max(before[2], now[2]), max(before[3], now[3]))
        left, top, right, bottom = self.changed
        self.picture[top:bottom, left:right] = 0
        if t < GONE:
            self._window(t / GONE, now)
        grown = _ease(0, .22, t)
        if t < GONE + .08:
            shrink = 1 - .25 * _ease(GONE - .1, GONE + .08, t)
            self._lay(_hole(self.radius), self.radius * grown * shrink * REACH, 1.0)
        if t > GONE:
            sun, room = _sun(self.radius)
            to = art.DISC / 2 * self.scale
            size = self.radius * .75 * (1 + .16 * _ease(GONE, GONE + .07, t))
            size += (to - size) * _ease(GONE + .07, 1, t)
            self._lay(sun, size * (self.radius + room) / self.radius, _ease(GONE, GONE + .08, t))
        return self.picture

    def _square(self, half: float) -> Box:
        h, w = self.picture.shape[:2]
        x, y, far = self.middle[0] - self.box[0], self.middle[1] - self.box[1], round(half)
        return max(0, x - far), max(0, y - far), min(w, x + far), min(h, y + far)

    def _pull(self, t: float) -> float:
        # Nothing is lost or squeezed on the way in, as with water going down a drain.
        return (self._edge * 1.03) ** 2 * (t * t * (.35 + .65 * t))

    def _window(self, t: float, part: Box) -> None:
        left, top, right, bottom = part
        far = np.arange(self._most, dtype=np.float32) + .5
        out = np.sqrt(far * far + self._pull(t)) / far
        turn = 2.4 * pi * t**1.3 * np.exp(-far / (95 * self.scale)) + .10 * pi * t * t
        along, across = (out * np.cos(turn)).astype(np.float32), (out * np.sin(turn)).astype(np.float32)
        view, (wide, high) = self.picture.view(np.uint32)[..., 0], (self._from.shape[1], self._from.shape[0])

        flat = self._from.ravel()

        def strip(rows: slice) -> None:
            # Where a point comes from is worked out for every other point. Its neighbours are the same turn away.
            half = slice(rows.start, rows.stop, 2), slice(left, right, 2)
            far, across_x, down_y = self._far[half], self._x[half[1]], self._y[half[0]]
            a, b = along.take(far), across.take(far)
            x0 = across_x * a - down_y * b + self._offset[0]
            y0 = across_x * b + down_y * a + self._offset[1]
            for i in (0, 1):
                for j in (0, 1):
                    out = view[rows.start + i : rows.stop : 2, left + j : right : 2]
                    part = np.s_[: out.shape[0], : out.shape[1]]
                    x, y = x0[part] + (j * a[part] - i * b[part]), y0[part] + (j * b[part] + i * a[part])
                    np.clip(x, 0, wide - 1, out=x)
                    np.clip(y, 0, high - 1, out=y)
                    at = y.astype(np.int32)
                    at *= wide
                    at += x.astype(np.int32)
                    out[...] = flat.take(at)

        step = -(-(bottom - top) // _STRIPS)
        step += step % 2
        list(_hands.map(strip, [slice(i, min(i + step, bottom)) for i in range(top, bottom, step)]))

    def _lay(self, what: Any, half: float, strength: float) -> None:
        """Put a square picture over the middle, `half` pixels to each side."""
        half = round(half)
        if half < 2 or strength <= 0:
            return
        # As CMYK, four plain channels: for RGBA Pillow would multiply by the last one once more.
        made = Image.frombuffer("CMYK", what.shape[1::-1], what.tobytes(), "raw", "CMYK", 0, 1)
        made = made.resize((half * 2, half * 2), Image.BILINEAR)
        cx, cy = self.middle[0] - self.box[0], self.middle[1] - self.box[1]
        h, w = self.picture.shape[:2]
        left, top, right, bottom = max(0, cx - half), max(0, cy - half), min(w, cx + half), min(h, cy + half)
        if right <= left or bottom <= top:
            return
        over = np.asarray(made)[top - cy + half : bottom - cy + half, left - cx + half : right - cx + half]
        over = over[..., [2, 1, 0, 3]].astype(np.uint16) * round(strength * 256) + 128 >> 8
        under = self.picture[top:bottom, left:right]
        under[...] = np.minimum(over + (under * (255 - over[..., 3:]) + 127) // 255, 255)
