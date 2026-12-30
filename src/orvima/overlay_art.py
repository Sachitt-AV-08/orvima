"""What Orvima's sun, its words, its marks and its pens look like. Pictures only: no window is made here.

Sizes are in points at 100% and every function takes `scale`, so a 150% screen gets a picture drawn for it and
not a stretched one. Everything returns an RGBA picture; `for_window` turns one into the bytes Windows wants.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from math import cos, pi, sin
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).with_name("overlay_fonts")
INK, PALE, SOFT = (6, 40, 44), (238, 250, 247), (169, 198, 198)
ON_SUN = (38, 11, 1)
#: Orvima's own pen. The person's pens are the others, so it is always plain who drew what.
SUN = (255, 106, 43)
PENS = {"blue": (31, 91, 255), "red": (226, 38, 77), "ink": INK}
BOARD = (244, 251, 250)

Box = tuple[int, int, int, int]


# ------------------------------------------------------------------ words --

@lru_cache(maxsize=32)
def _font(name: str, size: int, weight: int) -> Any:
    font = ImageFont.truetype(str(FONTS / f"geologica-{name}.ttf"), size)
    font.set_variation_by_axes([weight])
    return font


@lru_cache(maxsize=2)
def _letters(name: str) -> frozenset[int]:
    """Which letters a font has. A letter it lacks comes out as the same empty box as this one."""
    font = _font(name, 24, 400)
    missing = bytes(font.getmask("\uffff"))
    return frozenset(
        c for c in (*range(32, 0x250), *range(0x1E00, 0x1F00), *range(0x2010, 0x2045), *range(0x20A0, 0x20C1), 0x2122)
        if chr(c).isspace() or bytes(font.getmask(chr(c))) != missing
    )


def _runs(text: str) -> list[tuple[str, str]] | None:
    """The text cut up by the font that has its letters, or None when Geologica cannot write it."""
    runs: list[tuple[str, str]] = []
    for ch in text:
        name = next((n for n in ("latin", "latin-ext") if ord(ch) in _letters(n)), "")
        if not name:
            return None
        if runs and runs[-1][0] == name:
            runs[-1] = (name, runs[-1][1] + ch)
        else:
            runs.append((name, ch))
    return runs


def _windows_words(text: str, size: int, weight: int) -> Any:
    """Hindi, Tamil, Chinese and the rest, joined up properly by Windows itself. None off Windows."""
    if os.name != "nt":
        return None
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    gdi, u32 = ctypes.WinDLL("gdi32"), ctypes.WinDLL("user32")
    for fn, result, args in (
        (gdi.CreateCompatibleDC, wintypes.HDC, [wintypes.HDC]),
        (gdi.CreateFontW, wintypes.HANDLE, [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]),
        (gdi.CreateDIBSection, wintypes.HANDLE, [
            wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE,
            wintypes.DWORD,
        ]),
        (gdi.SelectObject, wintypes.HANDLE, [wintypes.HDC, wintypes.HANDLE]),
        (gdi.DeleteObject, wintypes.BOOL, [wintypes.HANDLE]),
        (gdi.DeleteDC, wintypes.BOOL, [wintypes.HDC]),
        (gdi.SetTextColor, wintypes.DWORD, [wintypes.HDC, wintypes.DWORD]),
        (gdi.SetBkMode, ctypes.c_int, [wintypes.HDC, ctypes.c_int]),
        (u32.DrawTextW, ctypes.c_int, [
            wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT,
        ]),
    ):
        fn.restype, fn.argtypes = result, args
    dc = gdi.CreateCompatibleDC(None)
    font = gdi.CreateFontW(-size, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")
    old_font, bitmap = gdi.SelectObject(dc, font), None
    try:
        SINGLE, NO_PREFIX, CALC = 0x20, 0x800, 0x400
        room = wintypes.RECT(0, 0, 0, 0)
        u32.DrawTextW(dc, text, -1, ctypes.byref(room), SINGLE | NO_PREFIX | CALC)
        w, h = max(1, room.right), max(1, room.bottom)
        head = (ctypes.c_int32 * 10)(40, w, -h, 1 | 32 << 16, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bitmap = gdi.CreateDIBSection(dc, head, 0, ctypes.byref(bits), None, 0)
        if not bitmap:
            return None
        old = gdi.SelectObject(dc, bitmap)
        gdi.SetTextColor(dc, 0xFFFFFF)
        gdi.SetBkMode(dc, 1)
        u32.DrawTextW(dc, text, -1, ctypes.byref(room), SINGLE | NO_PREFIX)
        gdi.GdiFlush()
        shown = np.frombuffer(ctypes.string_at(bits, w * h * 4), np.uint8).reshape(h, w, 4)[..., 1].copy()
        gdi.SelectObject(dc, old)
        return Image.fromarray(shown, "L")
    finally:
        gdi.SelectObject(dc, old_font)
        gdi.DeleteObject(font)
        if bitmap:
            gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)


def _line(text: str, size: int, weight: int) -> Any:
    """One line of words as a mask, all lines of one size equally high."""
    base = _font("latin", size, weight)
    up, down = base.getmetrics()
    runs = _runs(text)
    if runs is None:
        drawn = _windows_words(text, size, weight)
        if drawn is not None:
            mask = Image.new("L", (drawn.width, max(up + down, drawn.height)))
            mask.paste(drawn, (0, max(0, (up + down - drawn.height) // 2)))
            return mask
        runs = [("latin", text)]
    fonts = [(_font(n, size, weight), part) for n, part in runs]
    wide = sum(f.getlength(part) for f, part in fonts)
    mask, x = Image.new("L", (max(1, int(wide) + 2), up + down)), 0.0
    pen = ImageDraw.Draw(mask)
    for font, part in fonts:
        pen.text((x, up), part, fill=255, font=font, anchor="ls")
        x += font.getlength(part)
    return mask


def wrap(text: str, size: int, weight: int, most: int, lines: int) -> list[str]:
    """The text in at most `lines` lines no wider than `most`. What does not fit ends in an ellipsis."""
    done, now = [], ""
    for word in text.split():
        trial = f"{now} {word}".strip()
        if now and _line(trial, size, weight).width > most:
            done.append(now)
            now = word
        else:
            now = trial
    done.append(now)
    cut = len(done) > lines
    done = done[:lines]
    for i, row in enumerate(done):
        last = cut and i == lines - 1
        while row and _line(row + "\u2026" * last, size, weight).width > most:
            row, last = row[:-1].rstrip(), True
        done[i] = row + "\u2026" * last
    return done


# ---------------------------------------------------------------- glass --

def _smooth(a: float, b: float, x: Any) -> Any:
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _rounded(size: tuple[int, int], radius: float) -> Any:
    mask = Image.new("L", (size[0] * 4, size[1] * 4))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] * 4 - 1, size[1] * 4 - 1), radius * 4, fill=255)
    return mask.reduce(4)


def _pane(size: tuple[int, int], radius: float, scale: float, top: Any, low: Any) -> Any:
    """A pane of ribbed glass: fine upright lines, a light edge on top and a soft slope of colour."""
    w, h = size
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    slope = np.clip((y / h) * .75 + (x / w) * .25, 0, 1)[..., None]
    paint = np.array(top, np.float32) * (1 - slope) + np.array(low, np.float32) * slope
    rib = (x / (9 * scale)) % 1
    paint += (np.where(rib < .12, 13, 0) - _smooth(.55, 1, rib) * 9)[..., None]
    mask = np.asarray(_rounded(size, radius), np.float32) / 255
    inner = np.zeros_like(mask)
    edge = max(1, round(scale))
    small = np.asarray(_rounded((w - 2 * edge, h - 2 * edge), max(1, radius - edge)), np.float32) / 255
    inner[edge : h - edge, edge : w - edge] = small
    line = np.clip(mask - inner, 0, 1)[..., None] * (.42 - .26 * (y / h))[..., None]
    paint = paint * (1 - line) + 255 * line
    out = np.dstack([np.clip(paint, 0, 255), mask * 255])
    return Image.fromarray(out.astype(np.uint8), "RGBA")


def _shadow(size: tuple[int, int], box: Box, radius: float, blur: float, colour: Any, strength: float) -> Any:
    mask = Image.new("L", size)
    mask.paste(_rounded((box[2] - box[0], box[3] - box[1]), radius), box[:2])
    mask = mask.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * strength))
    dark = Image.new("RGBA", size, (*colour, 0))
    dark.putalpha(mask)
    return dark


def _write(on: Any, at: tuple[float, float], text: str, size: int, weight: int, colour: Any) -> int:
    mask = _line(text, size, weight)
    ink = Image.new("RGBA", mask.size, (*colour, 255))
    ink.putalpha(mask)
    on.alpha_composite(ink, (max(0, round(at[0])), max(0, round(at[1]))))
    return mask.width


# ------------------------------------------------------------------ sun --

#: What the sun is doing: at rest, working (the sea rolls over it), waiting for a yes, done, or speaking.
MOODS = ("rest", "working", "waiting", "done", "speaking")
DISC, HALO = 46, 17
WAVE_SECONDS = 4.0


def _sun(disc: int, room: int, mood: str, t: float) -> tuple[Any, Any]:
    """The glow and the sun itself, each on a square with `room` around the disc."""
    over, side = 2 if mood == "working" else 3, disc + 2 * room  # the moving one is drawn often
    n = side * over
    y, x = (np.mgrid[0:n, 0:n].astype(np.float32) + .5) / over
    c, r = side / 2, disc / 2
    d = np.hypot(x - c, y - c)
    swell = 1 + (.05 * sin(t * 11) + .03 * sin(t * 17) if mood == "speaking" else 0)
    r = min(r * swell, side / 2 - 2)
    # The ridges of the website's glass: each one bends what is behind it.
    ridge = disc / 8.5
    a = ((x - c + ridge / 2) / ridge % 1) * 2 - 1
    bx = x + (a * np.abs(a) * 1.55 - a * .45) * ridge * 1.5
    v = np.clip((y - (c - r)) / (2 * r), 0, 1)[..., None]
    gold, orange, deep = (np.array(k, np.float32) for k in ((255, 223, 107), (255, 116, 64), (255, 84, 44)))
    paint = np.where(v < .72, gold + (orange - gold) * _smooth(0, .72, v), orange + (deep - orange) * (v - .72) / .28)
    light = np.exp(-(((bx - c + r * .3) / (r * .62)) ** 2 + ((y - c + r * .42) / (r * .55)) ** 2))[..., None]
    paint = paint + (np.array((255, 246, 208), np.float32) - paint) * light * .62
    if mood == "working":
        turn = 2 * pi * t / WAVE_SECONDS
        for level, swing, teal, solid in ((.22, 2, (64, 182, 184), .82), (.46, -3, (13, 95, 104), .96)):
            top = c + r * level + r * .05 * sin(turn) + r * .085 * np.sin((bx - c) / r * 4.4 + turn * swing + level * 9)
            depth = _smooth(-.7, .7, y - top)[..., None] * solid
            foam = np.exp(-np.abs(y - top) / (disc * .022))[..., None] * .5
            paint = paint * (1 - depth) + np.array(teal, np.float32) * depth
            paint = paint + (np.array((255, 238, 214), np.float32) - paint) * foam
    paint = paint + (_smooth(-.70, -1, a) * 34 - _smooth(.5, 1, a) * 17)[..., None]
    rim = _smooth(r - disc * .055, r - disc * .012, d)[..., None]
    paint = paint + (255 - paint) * rim * (.55 + .3 * (1 - v))
    body = np.dstack([np.clip(paint, 0, 255), _smooth(r + .5, r - .5, d) * 255])
    if mood == "waiting":
        ring = _smooth(1.1, 0, np.abs(d - (r + disc * .115)) - disc * .034)[..., None]
        body = body * (1 - ring) + np.array((255, 255, 255, 255), np.float32) * ring
    glow = np.exp(-(np.maximum(np.hypot(x - c, y - c - disc * .06) - r * .80, 0) / (room * .56)) ** 2)
    glow = glow * _smooth(side / 2, side / 2 - room * .4, np.maximum(np.abs(x - c), np.abs(y - c)))
    warm = np.dstack([np.full_like(d, 255), 142 - 30 * (d / side), np.full_like(d, 66), glow * 176])
    glow_, body_ = (
        Image.fromarray(_reduce(p, over), "RGBA") for p in (warm, body)
    )
    if mood == "done":
        s = disc / 46
        tick = Image.new("L", (side * 4, side * 4))
        path = [((c + px * s) * 4, (c + py * s) * 4) for px, py in ((-9, 1), (-3, 7), (9.5, -6.5))]
        pen = ImageDraw.Draw(tick)
        pen.line(path, fill=255, width=round(4.2 * s * 4), joint="curve")
        for px, py in path:
            e = 2.1 * s * 4
            pen.ellipse((px - e, py - e, px + e, py + e), fill=255)
        mark = Image.new("RGBA", (side, side), (*ON_SUN, 0))
        mark.putalpha(tick.reduce(4))
        body_.alpha_composite(mark)
    return glow_, body_


def _reduce(big: Any, over: int) -> Any:
    """Smaller by averaging, with colour weighed by how solid it is, so edges keep their colour."""
    n = big.shape[0] // over
    solid = big[..., 3:]
    both = np.concatenate([big[..., :3] * solid, solid], axis=2).reshape(n, over, n, over, 4).mean(axis=(1, 3))
    both[..., :3] /= np.maximum(both[..., 3:], .001)
    return np.clip(both + .5, 0, 255).astype(np.uint8)


class SunFrame(NamedTuple):
    glow: Any  # clicks pass through this one
    body: Any
    disc: Box
    words: Box | None


@lru_cache(maxsize=80)
def _sun_at(disc: int, room: int, mood: str, t: float) -> tuple[Any, Any]:
    return _sun(disc, room, mood, t)


def sun_frame(
    scale: float, mood: str = "rest", words: str = "", more: str = "", *, left: bool = False, t: float = 0.0,
    most: int = 270,
) -> SunFrame:
    """The sun, and the words beside it if there are any. `left` is a sun at the left edge, its words to the right."""
    disc, room = round(DISC * scale), round(HALO * scale)
    glow, ball = _sun_at(disc, room, mood, round(t, 3))
    side = disc + 2 * room
    if not words:
        return SunFrame(glow, ball, (room, room, room + disc, room + disc), None)
    pill = _pill(words, more, scale, round(most * scale))
    gap, pad = round((15 if mood == "waiting" else 9) * scale), round(20 * scale)
    high = max(side, pill.height + 2 * pad)
    wide = room + disc + gap + pill.width + pad
    disc_x, disc_y = (room if left else wide - room - disc), (high - disc) // 2
    pill_x, pill_y = (room + disc + gap if left else pad), (high - pill.height) // 2
    box = (pill_x, pill_y, pill_x + pill.width, pill_y + pill.height)
    low = (box[0], box[1] + round(5 * scale), box[2], box[3] + round(5 * scale))
    under = _shadow((wide, high), low, 20 * scale, 7 * scale, (2, 22, 27), .5)
    over = Image.new("RGBA", (wide, high))
    under.alpha_composite(glow, (disc_x - room, disc_y - room))
    over.alpha_composite(pill, box[:2])
    over.alpha_composite(ball, (disc_x - room, disc_y - room))
    return SunFrame(under, over, (disc_x, disc_y, disc_x + disc, disc_y + disc), box)


@lru_cache(maxsize=16)
def _pill(words: str, more: str, scale: float, most: int) -> Any:
    size, small = round(15.5 * scale), round(13.5 * scale)
    rows = [(row, size, 500, PALE) for row in wrap(words, size, 500, most, 2)]
    rows += [(row, small, 400, SOFT) for row in (wrap(more, small, 400, most, 1) if more else [])]
    masks = [_line(text, s, w) for text, s, w, _c in rows]
    pad_x, pad_y = round(16 * scale), round(9 * scale)
    pane = _pane(
        (max(m.width for m in masks) + 2 * pad_x, sum(m.height for m in masks) + 2 * pad_y),
        min(21 * scale, masks[0].height / 2 + pad_y), scale, (13, 63, 71), (6, 36, 41),
    )
    y = pad_y
    for (text, s, w, colour), mask in zip(rows, masks, strict=True):
        _write(pane, (pad_x, y), text, s, w, colour)
        y += mask.height
    return pane


# ---------------------------------------------------------------- marks --

@dataclass
class Stroke:
    points: Any  # (n, 2)
    colour: tuple[int, int, int]
    width: float
    #: The smallest box around it, kept up to date as points are added.
    box: Box = field(init=False)

    def __post_init__(self) -> None:
        self.points = np.asarray(self.points, np.float32).reshape(-1, 2)
        self.box = self._around(self.points)

    def _around(self, points: Any) -> Box:
        room = self.width * .5 + EDGE * self.width + 2
        low, high = points.min(axis=0) - room, points.max(axis=0) + room
        return (int(np.floor(low[0])), int(np.floor(low[1])), int(np.ceil(high[0])), int(np.ceil(high[1])))

    def add(self, points: Any) -> Box:
        """Go on to these points. Returns the part of the picture that changed."""
        more = np.asarray(points, np.float32).reshape(-1, 2)
        changed = self._around(np.vstack([self.points[-1:], more]))
        self.points = np.vstack([self.points, more])
        self.box = join(self.box, changed)
        return changed

    def until(self, share: float) -> Stroke:
        """The first part of it, for drawing it in."""
        if share >= 1 or len(self.points) < 2:
            return self
        steps = np.hypot(*np.diff(self.points, axis=0).T)
        far = np.concatenate([[0], np.cumsum(steps)])
        want = far[-1] * max(0.0, share)
        i = int(np.searchsorted(far, want, side="right"))
        part = self.points[:max(1, i)]
        if i < len(self.points) and steps[i - 1] > 0:
            f = (want - far[i - 1]) / steps[i - 1]
            part = np.vstack([part, self.points[i - 1] + (self.points[i] - self.points[i - 1]) * f])
        return Stroke(part, self.colour, self.width)

    def moved(self, dx: float, dy: float) -> Stroke:
        return Stroke(self.points + np.array([dx, dy], np.float32), self.colour, self.width)


#: How far the pale edge stands out from a line, as a share of its width. It keeps ink readable on any screen.
EDGE = .42


def join(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def meet(a: Box, b: Box) -> Box | None:
    box = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return box if box[2] > box[0] and box[3] > box[1] else None


def _cover(stroke: Stroke, width: float, area: Box, over: int) -> Any:
    """How much of each point of `area` this line covers, 0 to 255."""
    mask = Image.new("L", ((area[2] - area[0]) * over, (area[3] - area[1]) * over))
    pen, half = ImageDraw.Draw(mask), width / 2
    pts = stroke.points
    if len(pts) > 1:  # only the pieces that come near
        low, high = np.minimum(pts[:-1], pts[1:]) - half - 1, np.maximum(pts[:-1], pts[1:]) + half + 1
        near = (low[:, 0] < area[2]) & (high[:, 0] > area[0]) & (low[:, 1] < area[3]) & (high[:, 1] > area[1])
        pairs = np.flatnonzero(near)
    else:
        pairs = np.array([], int)
    at = (pts - np.array(area[:2], np.float32)) * over
    e = half * over
    for i in pairs:  # a line of Pillow's own is thinner when it slants, which shows as notches
        along = at[i + 1] - at[i]
        far = float(np.hypot(*along))
        if far > .01:
            out = np.array([-along[1], along[0]]) / far * e
            pen.polygon([tuple(p) for p in (at[i] + out, at[i + 1] + out, at[i + 1] - out, at[i] - out)], fill=255)
    for i in {0, *pairs.tolist(), *(pairs + 1).tolist()}:
        px, py = at[i]
        pen.ellipse((px - e, py - e, px + e, py + e), fill=255)
    return np.asarray(mask.reduce(over), np.float32) / 255


def ink(strokes: list[Stroke], area: Box, *, board: bool = False) -> Any:
    """The lines inside `area` as premultiplied blue, green, red, alpha, ready for a window."""
    w, h = area[2] - area[0], area[3] - area[1]
    out = np.zeros((h, w, 4), np.float32)
    if board:
        out[...] = (*BOARD[::-1], 255)
    near = [(s, spot) for s in strokes if (spot := meet(s.box, area))]
    for edge in (False,) if board else (True, False):  # every pale edge first, so none cuts through another line
        for s, spot in near:
            cover = _cover(s, s.width * (1 + 2 * EDGE) if edge else s.width, spot, 3)[..., None] * (.85 if edge else 1)
            colour = np.array((255, 255, 255, 255) if edge else (*s.colour[::-1], 255), np.float32)
            part = out[spot[1] - area[1] : spot[3] - area[1], spot[0] - area[0] : spot[2] - area[0]]
            part += (colour - part) * cover
    return np.clip(out + .5, 0, 255).astype(np.uint8)


def round_it(box: Box, scale: float) -> Any:
    """Round a thing, a little past where it began, the way a hand does it."""
    half_w, half_h = (box[2] - box[0]) / 2, (box[3] - box[1]) / 2
    gap = 8 * scale + .06 * min(half_w, half_h)
    rx, ry = half_w + gap * 1.5, half_h + gap * 1.15
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    # An oval if the corners fit in it. Round a long or a large box the sides get straighter until they do.
    power = 2.1
    while power < 30 and (half_w / rx) ** power + (half_h / ry) ** power > 1:
        power *= 1.1
    square, sway = 2 / power, .03 * min(1, 60 * scale / rx)
    rx, ry = rx * (1 + sway), ry * (1 + sway)
    path = []
    for i in range(97):
        turn = -2.2 + i / 96 * 2.12 * pi
        k = 1 + sway * sin(i * .1)
        c, s = cos(turn), sin(turn)
        path.append((cx + rx * k * np.sign(c) * abs(c) ** square, cy + ry * k * np.sign(s) * abs(s) ** square))
    return np.array(path, np.float32)


def under_it(box: Box, scale: float) -> Any:
    x = np.linspace(box[0] - 3 * scale, box[2] + 3 * scale, 40)
    share = np.linspace(0, 1, 40)
    y = box[3] + 5 * scale + 1.6 * scale * np.sin(share * 5.2) - 1.5 * scale * share
    return np.stack([x, y], axis=1)


def at_it(box: Box, tail: tuple[float, float], scale: float) -> list[Any]:
    """A bent arrow from `tail` to the edge of the box, then its head."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    dx, dy = tail[0] - cx, tail[1] - cy
    far = max(1.0, float(np.hypot(dx, dy)))
    half_w, half_h = (box[2] - box[0]) / 2 + 7 * scale, (box[3] - box[1]) / 2 + 7 * scale
    f = min(half_w / abs(dx) if dx else 9e9, half_h / abs(dy) if dy else 9e9, .7)
    tip = np.array([cx + dx * f, cy + dy * f])
    start = np.array(tail, float)
    bend = (tip + start) / 2 + np.array([-dy, dx]) / far * np.hypot(*(start - tip)) * .16
    u = np.linspace(0, 1, 30)[:, None]
    shaft = (1 - u) ** 2 * start + 2 * u * (1 - u) * bend + u**2 * tip
    back = shaft[-7] - tip
    back = back / max(1e-6, np.hypot(*back)) * 17 * scale
    wings = [tip + np.array([back[0] * cos(a) - back[1] * sin(a), back[0] * sin(a) + back[1] * cos(a)])
             for a in (.55, -.55)]
    return [shaft, np.array([wings[0], tip, wings[1]])]


@lru_cache(maxsize=16)
def label(text: str, scale: float) -> Any:
    """Orvima's words beside a mark. Always this orange card with its name on it, so it is not taken for Windows."""
    name, size = round(12.5 * scale), round(16 * scale)
    rows = wrap(text, size, 500, round(270 * scale), 3)
    masks = [_line(row, size, 500) for row in rows]
    title = _line("Orvima", name, 600)
    pad_x, pad_y, dot, room = round(15 * scale), round(9 * scale), round(10 * scale), round(12 * scale)
    w = max(title.width + dot + round(6 * scale), *(m.width for m in masks)) + 2 * pad_x
    h = title.height + sum(m.height for m in masks) + 2 * pad_y
    card = _pane((w, h), 17 * scale, scale, (255, 170, 96), (255, 122, 66))
    big = Image.new("L", (dot * 4, dot * 4))
    ImageDraw.Draw(big).ellipse((0, 0, dot * 4 - 1, dot * 4 - 1), fill=255)
    spot = Image.new("RGBA", (dot, dot), (*ON_SUN, 0))
    spot.putalpha(big.reduce(4))
    card.alpha_composite(spot, (pad_x, pad_y + (title.height - dot) // 2))
    _write(card, (pad_x + dot + round(6 * scale), pad_y), "Orvima", name, 600, (92, 32, 8))
    y = pad_y + title.height
    for row, mask in zip(rows, masks, strict=True):
        _write(card, (pad_x, y), row, size, 500, ON_SUN)
        y += mask.height
    low = room + round(4 * scale)
    whole = _shadow(
        (w + 2 * room, h + 2 * room), (room, low, room + w, low + h), 17 * scale, 4.5 * scale, (2, 22, 27), .45
    )
    whole.alpha_composite(card, (room, room))
    return whole


def place_label(target: Box, size: tuple[int, int], room: Box, gap: int) -> tuple[int, int]:
    """Where a label goes: under the thing, else over it, else beside it, and always on the screen."""
    w, h = size
    middle_x = min(max((target[0] + target[2] - w) // 2, room[0]), max(room[0], room[2] - w))
    middle_y = min(max((target[1] + target[3] - h) // 2, room[1]), max(room[1], room[3] - h))
    for x, y in (
        (middle_x, target[3] + gap), (middle_x, target[1] - gap - h),
        (target[2] + gap, middle_y), (target[0] - gap - w, middle_y),
    ):
        if room[0] <= x and x + w <= room[2] and room[1] <= y and y + h <= room[3]:
            return x, y
    return middle_x, max(room[1], room[3] - h)  # a thing as big as the screen: inside it, at the foot


# ----------------------------------------------------------- pens and menu --

_ICONS: dict[str, list[list[tuple[float, float]]]] = {
    "undo": [
        [(8, 5), (4, 9), (8, 13)], [(4, 9), (14, 9), (17.6, 10.2), (19.5, 13), (19, 16.4), (16.6, 18.6), (13, 19)],
    ],
    "clear": [
        [(5, 7), (19, 7)], [(9.5, 7), (10, 4.5), (14, 4.5), (14.5, 7)],
        [(6.8, 7), (7.6, 19.5), (16.4, 19.5), (17.2, 7)],
    ],
    "board": [[(4, 5), (20, 5), (20, 16), (4, 16), (4, 5)], [(9, 20), (12, 16), (15, 20)]],
    "keep": [[(12, 3.5), (12, 14.5)], [(7.5, 10.5), (12, 15), (16.5, 10.5)], [(5, 19.5), (19, 19.5)]],
    "done": [[(5, 12.5), (10, 17.5), (19.5, 7)]],
    "open": [[(5, 9), (5, 19), (15, 19)], [(9, 5), (19, 5), (19, 15), (9, 15), (9, 5)]],
    "draw": [[(5, 19), (6.2, 14.6), (15.8, 5), (19, 8.2), (9.4, 17.8), (5, 19)]],
    "stop": [[(7, 7), (17, 7), (17, 17), (7, 17), (7, 7)]],
    "away": [[(5, 9.5), (12, 16), (19, 9.5)]],
}


def _icon(name: str, size: int, colour: Any, weight: float = 1.8) -> Any:
    mask, k = Image.new("L", (size * 4, size * 4)), size * 4 / 24
    pen, e = ImageDraw.Draw(mask), weight * k / 2
    for path in _ICONS[name]:
        at = [(x * k, y * k) for x, y in path]
        pen.line(at, fill=255, width=round(weight * k), joint="curve")
        for x, y in at:
            pen.ellipse((x - e, y - e, x + e, y + e), fill=255)
    out = Image.new("RGBA", (size, size), (*colour, 0))
    out.putalpha(mask.reduce(4))
    return out


class Panel(NamedTuple):
    picture: Any
    #: What each part does, and where it is.
    parts: list[tuple[str, Box]]


def _with_shadow(pane: Any, parts: list[tuple[str, Box]], radius: float, scale: float) -> Panel:
    room = round(18 * scale)
    w, h = pane.size
    low = room + round(6 * scale)
    whole = _shadow((w + 2 * room, h + 2 * room), (room, low, room + w, low + h), radius, 7 * scale, (2, 22, 27), .55)
    whole.alpha_composite(pane, (room, room))
    return Panel(whole, [(n, (b[0] + room, b[1] + room, b[2] + room, b[3] + room)) for n, b in parts])


def pens(scale: float, colour: str, *, board: bool, over: str = "") -> Panel:
    """The bar with the pens. `over` is the part under the mouse."""
    def pt(v: float) -> int:
        return round(v * scale)

    words = [("undo", "Undo"), ("clear", "Clear"), ("board", "Whiteboard"), ("keep", "Keep it"), ("done", "Done")]
    size = pt(13)
    wide = [max(pt(58), _line(text, size, 500).width + pt(20)) for _n, text in words]
    dots, high = pt(44), pt(62)
    w = pt(10) + dots * len(PENS) + pt(8) + sum(wide) + pt(8)
    pane = _pane((w, high), 22 * scale, scale, (13, 63, 71), (6, 36, 41))
    parts: list[tuple[str, Box]] = []
    x = pt(10)

    def lit(box: Box, colour_: tuple[int, int, int, int]) -> None:
        shape = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), colour_[:3] + (0,))
        shape.putalpha(_rounded(shape.size, 15 * scale).point(lambda v: v * colour_[3] // 255))
        pane.alpha_composite(shape, box[:2])

    for name, rgb in PENS.items():
        box = (x, 0, x + dots, high)
        cx, cy = x + dots / 2, high / 2
        big = Image.new("RGBA", (dots * 4, high * 4))
        pen = ImageDraw.Draw(big)
        for r, fill in ((15 if name == colour else 0, (255, 255, 255, 255)),
                        (12.5 if name == colour else 0, (9, 48, 54, 255)),
                        (10.5, (255, 255, 255, 235)), (9, (*rgb, 255))):
            r *= scale * 4
            pen.ellipse(((cx - x) * 4 - r, cy * 4 - r, (cx - x) * 4 + r, cy * 4 + r), fill=fill)
        if over == name and name != colour:
            lit((x + pt(3), pt(9), x + dots - pt(3), high - pt(9)), (255, 255, 255, 36))
        pane.alpha_composite(big.resize((dots, high), Image.LANCZOS), (x, 0))
        parts.append((name, box))
        x += dots
    x += pt(8)
    for (name, text), across in zip(words, wide, strict=True):
        box = (x, 0, x + across, high)
        inside = (x + pt(2), pt(5), x + across - pt(2), high - pt(5))
        ink_ = PALE
        if name == "done":
            lit(inside, (255, 127, 69, 255))
            ink_ = ON_SUN
        elif name == "board" and board:
            lit(inside, (238, 250, 247, 255))
            ink_ = INK
        elif over == name:
            lit(inside, (255, 255, 255, 36))
        side = pt(22)
        pane.alpha_composite(_icon(name, side, ink_), (x + (across - side) // 2, pt(11)))
        mask = _line(text, size, 500)
        _write(pane, (x + (across - mask.width) / 2, pt(35)), text, size, 500, ink_)
        parts.append((name, box))
        x += across
    return _with_shadow(pane, parts, 22 * scale, scale)


def menu(scale: float, rows: list[tuple[str, str]], over: str = "") -> Panel:
    """The sun's menu: (what it does, words) from top to bottom."""
    def pt(v: float) -> int:
        return round(v * scale)

    size, high = pt(15.5), pt(42)
    w = max(_line(text, size, 400).width for _n, text in rows) + pt(48 + 24)
    pane = _pane((w, high * len(rows) + pt(14)), 20 * scale, scale, (13, 63, 71), (6, 36, 41))
    parts, y = [], pt(7)
    for name, text in rows:
        if over == name:
            shape = Image.new("RGBA", (w - pt(12), high), (255, 255, 255, 0))
            shape.putalpha(_rounded(shape.size, 14 * scale).point(lambda v: v * 38 // 255))
            pane.alpha_composite(shape, (pt(6), y))
        side = pt(21)
        icon = name if name in _ICONS else "open"
        drawn = _icon(icon, side, (255, 176, 110) if name == "stop" else PALE)
        pane.alpha_composite(drawn, (pt(17), y + (high - side) // 2))
        mask = _line(text, size, 400)
        _write(pane, (pt(48), y + (high - mask.height) / 2), text, size, 400, PALE)
        parts.append((name, (0, y, w, y + high)))
        y += high
    return _with_shadow(pane, parts, 20 * scale, scale)


# --------------------------------------------------------------- windows --

def for_window(picture: Any) -> Any:
    """An RGBA picture as premultiplied blue, green, red, alpha."""
    raw = np.asarray(picture, np.uint16)
    solid = raw[..., 3:]
    colour = (raw[..., :3] * solid + 127) // 255
    return np.dstack([colour[..., ::-1], solid]).astype(np.uint8)
