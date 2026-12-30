"""The sun and the drawings as real windows, on a hidden Windows desktop: nothing shows, nothing real is pressed."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time

import pytest

from orvima import front_window, overlay, screen_draw, sun, window_only

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows only")

THROUGH, TOPMOST, NO_ACTIVATE, TOOL, LAYERED = 0x20, 0x8, 0x08000000, 0x80, 0x80000
MOVE, DOWN, UP, RIGHT_UP = 0x200, 0x201, 0x202, 0x205


@pytest.fixture(scope="module")
def desktop():
    """A desktop of its own. Windows on it are real, and can neither be seen nor get the person's mouse or keys."""
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.CreateDesktopW.restype = ctypes.c_void_p
    u32.CreateDesktopW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p, *[ctypes.c_uint32] * 2,
                                   ctypes.c_void_p]
    u32.CloseDesktop.argtypes = [ctypes.c_void_p]
    handle = u32.CreateDesktopW(f"OrvimaTest{os.getpid()}", None, None, 0, 0x10000000, None)
    if not handle:
        pytest.skip("this account cannot make a desktop")
    yield handle
    u32.CloseDesktop(handle)


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def stage(desktop, monkeypatch):
    monkeypatch.setattr(front_window, "own_windows_approve", False)
    made = overlay.Stage(desktop=desktop, quiet=True)
    made.clock = Clock()
    made.start()
    monkeypatch.setattr(overlay, "_stage", made)
    yield made
    made.close()
    assert not made._thread.is_alive()


def _style(layer) -> int:
    return overlay._u32.GetWindowLongPtrW(layer.handle, -20)


def _send(stage, layer, message: int, x: int = 0, y: int = 0) -> None:
    at = (y & 0xFFFF) << 16 | (x & 0xFFFF)
    send = ctypes.WinDLL("user32").SendMessageW
    send.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    stage.do(lambda: send(layer.handle, message, 0, at))


def _under(stage, x: int, y: int) -> int:
    """The window Windows would give a click at this point."""
    from ctypes import wintypes as w

    ask = ctypes.WinDLL("user32").WindowFromPoint
    ask.argtypes, ask.restype = [w.POINT], w.HWND
    return stage.do(lambda: ask(w.POINT(x, y))) or 0


def _tick(stage, seconds: float) -> None:
    stage.clock.now += seconds
    stage.do(stage._tick)


@pytest.fixture
def risen(stage):
    said: list = []
    place = {"screen": "", "left": False, "down": .5}
    stage.do(lambda: setattr(stage, "sun", overlay.Sun(
        stage, place=place, opened=lambda: said.append("open"), chose=said.append, placed=said.append)))
    stage.motion = False
    stage.do(stage.sun.rise)
    stage.said = said
    return stage


def _wait(said: list, count: int = 1) -> None:
    end = time.monotonic() + 3
    while len(said) < count and time.monotonic() < end:
        time.sleep(.01)


# --------------------------------------------------------------------- the sun --

def test_the_sun_floats_over_everything_and_never_takes_the_keyboard(risen):
    body, glow = risen.sun.body, risen.sun.glow
    for layer in (body, glow):
        assert _style(layer) & (TOPMOST | NO_ACTIVATE | TOOL | LAYERED) == TOPMOST | NO_ACTIVATE | TOOL | LAYERED
        assert overlay._u32.IsWindowVisible(layer.handle)
    assert _style(glow) & THROUGH and not _style(body) & THROUGH
    assert risen.do(lambda: overlay._u32.DefWindowProcW and risen.got(body.handle, 0x21, 0, 0)) == 3
    active = ctypes.WinDLL("user32").GetActiveWindow
    active.restype = ctypes.c_void_p
    _send(risen, body, DOWN)
    _send(risen, body, UP)
    assert risen.do(active) is None


def test_only_the_disc_takes_a_click_and_the_glow_lets_it_through(risen):
    x, y = risen.sun.middle
    assert _under(risen, x, y) == risen.sun.body.handle
    disc = risen.sun._frame.disc
    beyond = (disc[2] - disc[0]) // 2 + 6
    assert _under(risen, x, y + beyond) != risen.sun.body.handle
    assert risen.sun._frame.glow.getpixel(((disc[0] + disc[2]) // 2, disc[3] + 6))[3] > 0  # though it glows there


def test_a_click_opens_and_a_drag_moves_it_to_the_nearer_edge(risen):
    body, main = risen.sun.body, next(m for m in risen.screens if m.main)
    at = [risen.sun.middle]
    risen.cursor = lambda: at[0]
    _send(risen, body, DOWN)
    _send(risen, body, UP)
    _wait(risen.said)
    assert risen.said == ["open"]
    _send(risen, body, DOWN)
    at[0] = (main.work[0] + 200, main.work[1] + 300)
    _send(risen, body, MOVE)
    assert risen.sun.middle == at[0]
    _send(risen, body, UP)
    _wait(risen.said, 2)
    assert risen.said[1]["left"] is True and risen.sun.left
    assert risen.sun.middle[0] - main.work[0] < 100 and abs(risen.sun.middle[1] - at[0][1]) <= 1
    box = overlay._u32.IsWindowVisible(body.handle) and body.box
    assert box[0] >= main.area[0] - 1 and box[2] <= main.area[2]


def test_its_words_grow_inwards_and_a_click_on_them_only_opens(risen):
    risen.do(lambda: risen.sun.show(("waiting", "Needs your yes", "Click to open Orvima"), True))
    words = risen.sun._frame.words
    x, y = risen.sun.body.at[0] + (words[0] + words[2]) // 2, risen.sun.body.at[1] + (words[1] + words[3]) // 2
    assert x < risen.sun.middle[0] and _under(risen, x, y) == risen.sun.body.handle
    _send(risen, risen.sun.body, DOWN)
    _send(risen, risen.sun.body, UP)
    _wait(risen.said)
    assert risen.said == ["open"]
    risen.do(lambda: risen.sun.show(("rest", "", "")))
    assert risen.sun._frame.words is None


def test_the_menu_offers_stop_only_while_something_can_be_stopped(risen):
    body = risen.sun.body
    _send(risen, body, RIGHT_UP)
    assert [n for n, _w in risen.sun.menu.rows] == ["open", "draw", "board", "clear", "away"]
    _send(risen, body, RIGHT_UP)
    assert risen.sun.menu is None
    risen.do(lambda: risen.sun.show(("working", "Filling in the total", ""), True))
    _send(risen, body, RIGHT_UP)
    menu = risen.sun.menu
    assert menu.rows[0] == ("stop", "Stop the task") and _style(menu.layer) & NO_ACTIVATE
    left, top, right, bottom = dict(menu.parts)["stop"]
    _send(risen, menu.layer, MOVE, (left + right) // 2, (top + bottom) // 2)
    assert menu.over == "stop"
    _send(risen, menu.layer, UP, (left + right) // 2, (top + bottom) // 2)
    _wait(risen.said)
    assert risen.said == ["stop"] and risen.sun.menu is None
    words = " ".join(w for _n, w in menu.rows).lower()
    assert not any(bad in words for bad in ("yes", "allow", "approve"))


def test_nothing_ticks_while_nothing_moves(risen):
    assert risen._pace == 0
    risen.do(lambda: (setattr(risen, "motion", True), risen.sun.show(("working", "Typing", "")), risen._set_pace()))
    assert risen._pace == 100
    risen.do(lambda: (risen.sun.show(("rest", "", "")), risen._set_pace()))
    assert risen._pace == 0


def test_the_working_sun_moves_and_the_waves_come_round(risen):
    risen.motion = True
    risen.do(lambda: risen.sun.show(("working", "Typing", "")))
    first = risen.sun.body.pixels.copy()
    _tick(risen, 1.0)
    assert (risen.sun.body.pixels != first).any()
    _tick(risen, 3.0)
    assert (risen.sun.body.pixels == first).all()


def test_all_of_it_is_left_out_of_screenshots_unless_asked(risen):
    from ctypes import wintypes as w

    def affinity(layer) -> int:
        now = w.DWORD(99)
        assert overlay._u32.GetWindowDisplayAffinity(layer.handle, ctypes.byref(now))
        return now.value

    layers = [risen.sun.body, risen.sun.glow]
    assert {affinity(a) for a in layers} == {overlay.LEFT_OUT} and all(a.left_out for a in layers)
    risen.settings({**sun.DEFAULTS, "in_shares": True, "motion": False})
    assert {affinity(a) for a in layers} == {0}
    with overlay.unseen():
        assert {affinity(a) for a in layers} == {overlay.LEFT_OUT}
    assert {affinity(a) for a in layers} == {0}


def test_orvimas_own_click_reaches_the_app_under_the_sun(risen):
    x, y = risen.sun.middle
    with overlay.step_aside(x, y):
        assert _under(risen, x, y) != risen.sun.body.handle
    assert _under(risen, x, y) == risen.sun.body.handle


# --------------------------------------------------------------------- the marks --

def _mark(stage, shape="circle", words="This one", seconds=8.0, at=None):
    main = next(m for m in stage.screens if m.main)
    x, y = at or ((main.work[0] + main.work[2]) // 2, (main.work[1] + main.work[3]) // 2)
    mark = overlay.Mark(shape, (x - 60, y - 12, x + 60, y + 12), words, seconds=seconds)
    stage.add_mark(mark)
    return mark, (x, y)


@pytest.mark.parametrize("shape", ["circle", "underline", "arrow", "words"])
def test_a_mark_draws_itself_lets_clicks_through_and_fades(stage, shape):
    mark, (x, y) = _mark(stage, shape)
    layer = mark.layer
    assert _style(layer) & THROUGH and _style(layer) & NO_ACTIVATE and layer.left_out
    assert not layer.pixels.any()  # nothing yet: it is drawn in
    _tick(stage, .3)
    early = int((layer.pixels[..., 3] > 0).sum())
    _tick(stage, .4)
    whole = int((layer.pixels[..., 3] > 0).sum())
    assert whole > early and (shape == "words" or early > 0)
    for px in range(x - 90, x + 91, 30):
        assert _under(stage, px, y + 20) != layer.handle
    _tick(stage, 7.1)
    assert 0 < layer.alpha < 255
    _tick(stage, .5)
    assert stage.marks == [] and layer.handle == 0 and stage._pace == 0


def test_drawn_in_steps_is_the_same_as_drawn_at_once(stage):
    slow, _ = _mark(stage, "arrow")
    for _i in range(12):
        _tick(stage, .06)
    stage.motion = False
    fast, _ = _mark(stage, "arrow")
    off = abs(slow.layer.pixels.astype(int) - fast.layer.pixels.astype(int))
    assert off.max() <= 60 and (off.max(axis=2) > 8).mean() < .002  # only the joins differ, and hardly


def test_there_are_never_too_many(stage):
    for _i in range(overlay.MOST_MARKS + 3):
        _mark(stage)
    assert len(stage.marks) == overlay.MOST_MARKS and len(stage.layers) == overlay.MOST_MARKS
    assert stage.clear() == overlay.MOST_MARKS and stage.layers == {}


@pytest.fixture
def window(stage):
    """An ordinary window on the hidden desktop, with a button and some words in it."""
    made: list = []

    def make(title: str, box, *children) -> int:
        def act():
            top = overlay._u32.CreateWindowExW(
                0, "STATIC", title, 0x90CF0000, box[0], box[1], box[2] - box[0], box[3] - box[1], None, None, None, None
            )
            for i, (kind, words) in enumerate(children):
                overlay._u32.CreateWindowExW(
                    0, kind, words, 0x50000000, 40, 30 + 50 * i, 160, 30, top, None, None, None)
            return top

        made.append(stage.do(act))
        return made[-1]

    yield make
    stage.do(lambda: [overlay._u32.DestroyWindow(h) for h in made])


@pytest.mark.parametrize("title", ["Orvima", "orvima \u00b7 approvals - Brave", "Nila, in your meeting - Edge"])
def test_nothing_is_drawn_where_a_person_says_yes(stage, window, title):
    main = next(m for m in stage.screens if m.main)
    x, y = (main.work[0] + main.work[2]) // 2, (main.work[1] + main.work[3]) // 2
    stage.motion = False
    early, _ = _mark(stage)
    handle = window(title, (x - 300, y - 200, x + 300, y + 200))
    with pytest.raises(overlay.Refused, match="where you say yes"):
        _mark(stage)
    _tick(stage, .3)  # and what was there before the window came up goes away
    assert stage.marks == [] and early.layer.handle == 0
    far = (x - 300 - main.work[0]) // 2 + main.work[0]
    if x - 300 - main.work[0] > 500:
        _mark(stage, words="", at=(far, y))
    # Behind another window it cannot be seen, so there it does not count.
    window("Bill - Notepad", (x - 320, y - 220, x + 320, y + 220))
    stage.do(lambda: overlay._u32.SetWindowPos(handle, ctypes.c_void_p(1), 0, 0, 0, 0, 0x13))
    _mark(stage)


def _shot(at=(200, 120), size=(600, 400)):
    import numpy as np

    return overlay.Shot(np.full((size[1], size[0], 4), 255, np.uint8), at)


@pytest.fixture
def falling(risen):
    risen.do(risen.sun.set)
    risen.motion = True
    risen.sun.place = {"screen": "", "bottom": True}
    risen.do(lambda: (risen.sun.swallow(_shot()), risen._set_pace()))
    return risen


def test_the_window_falls_in_and_the_sun_is_left(falling):
    from orvima import hole

    lit = falling.sun
    layer, fall, _began = lit._fall
    assert lit.falling and layer.shown and not lit.body.shown and falling._pace == 15
    assert _style(layer) & THROUGH  # the app that is opening gets every click
    assert layer.pixels[120 - layer.at[1] + 200, 200 - layer.at[0] + 300, 3] == 255  # it starts as the window was
    left, _top, right, _bottom = lit.screen.work
    assert lit.middle[0] == (left + right) // 2
    _tick(falling, .12 + hole.SECONDS * .5)
    now = falling.do(layer.pixels.copy)  # on its own thread, or it could be half drawn
    assert now[120 - layer.at[1] + 5, 200 - layer.at[0] + 5, 3] == 0  # its corner has left
    assert now.any() and fall.picture is layer.pixels
    lit.show(("working", "Opening Notes", ""))
    falling.do(lit.raise_it)
    assert not lit.body.shown
    _tick(falling, hole.SECONDS)
    assert not lit.falling and lit.body.shown and not layer.handle and lit.look[1] == "Opening Notes"


def test_orvimas_window_coming_back_ends_the_fall(falling):
    layer = falling.sun._fall[0]
    falling.do(falling.sun.set)
    assert not falling.sun.falling and not layer.handle and not falling.sun.body.shown


def test_the_fall_never_covers_where_a_person_says_yes(falling, monkeypatch):
    monkeypatch.setattr(overlay, "stack", lambda: [overlay.Seen((300, 300, 500, 500), True)])
    _tick(falling, .3)
    assert falling.sun.falling  # Orvima's own window may still be on its way out
    _tick(falling, .3)
    assert not falling.sun.falling and falling.sun.body.shown
    falling.do(falling.sun.set)
    falling.do(lambda: falling.sun.swallow(_shot(at=(900, 600), size=(300, 200))))
    assert not falling.sun.falling and falling.sun.up


def test_a_sign_of_our_own_that_takes_no_focus_does_not_stop_the_fall(stage, window, monkeypatch):
    # Windows puts a small language sign of this very process on some desktops. It once ended every fall.
    monkeypatch.setattr(front_window, "own_windows_approve", True)
    handle = window("", (700, 500, 1000, 700))

    def asks() -> list[bool]:
        return [s.approves for s in stage.do(overlay.stack) if overlay.meet(s.box, (800, 600, 810, 610))]

    assert asks() == [True]
    stage.do(lambda: overlay._u32.SetWindowLongPtrW(handle, overlay.EX_STYLE, overlay.NO_ACTIVATE))
    assert asks() == [False]


@pytest.mark.parametrize("motion", [True, False])
def test_the_sun_goes_back_to_its_own_screen_next_time(risen, motion):
    main = risen.screens[0]
    beside = tuple(v + (main.area[2] if i % 2 == 0 else 0) for i, v in enumerate(main.area))
    risen.screens = [main, main._replace(name="beside", area=beside, work=beside, main=False)]
    risen.do(risen.sun.set)
    risen.motion = motion
    risen.sun.place = {"screen": main.name, "bottom": True}
    risen.do(lambda: risen.sun.swallow(_shot(at=(beside[0] + 100, 100))))
    assert risen.sun.screen.name == "beside"  # where the window was
    risen.do(risen.sun.set)
    risen.do(risen.sun.rise)
    assert risen.sun.screen.name == main.name  # where the person put it


def test_without_movement_the_sun_simply_rises(risen):
    risen.do(risen.sun.set)
    risen.do(lambda: risen.sun.swallow(_shot()))
    assert not risen.sun.falling and risen.sun.body.shown


def test_a_window_that_does_not_answer_has_no_picture():
    assert overlay.picture_of(0) is None


def test_the_sun_stays_over_the_marks(risen):
    _mark(risen, at=risen.sun.middle, words="")
    assert risen.do(lambda: _order(risen))[0] == risen.sun.body.handle


def _order(stage) -> list[int]:
    from ctypes import wintypes as w

    found: list[int] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def look(handle, _extra):
        if handle in stage.layers and overlay._u32.IsWindowVisible(handle):
            found.append(handle)
        return True

    ctypes.WinDLL("user32").EnumWindows(look, 0)
    return found


def test_the_picture_for_the_ai_is_not_blacked_out_by_the_sun(stage, risen, window):
    main = next(m for m in stage.screens if m.main)
    app = window("Bill - Notepad", main.work)
    risen.do(risen.sun.raise_it)
    seen: list = []

    def look():
        with overlay._real_pixels():
            seen.extend(_real_layers(app))

    stage.do(look)
    assert [a for a in seen if not a.ours] == []


_real_layers = window_only._windows_layers


# ------------------------------------------------------------------- the pens --

def _press(stage, name: str) -> None:
    left, top, right, bottom = dict(stage.pens.parts)[name]
    for message in (DOWN, UP):
        _send(stage, stage.pens.bar, message, (left + right) // 2, (top + bottom) // 2)


def _scribble(stage, points) -> None:
    sheet = stage.pens.home.layer
    _send(stage, sheet, DOWN, *points[0])
    for p in points[1:]:
        _send(stage, sheet, MOVE, *p)
    _send(stage, sheet, UP, *points[-1])


def test_the_person_draws_and_takes_it_back(stage):
    stage.draw()
    stage.cursor = lambda: (0, 0)
    pens = stage.pens
    sheet, main = pens.home, pens.home.screen
    assert len(pens.sheets) == len(stage.screens) and stage.drawing
    x, y = main.area[0] + 400, main.area[1] + 300
    assert _under(stage, x, y) == sheet.layer.handle  # clicks go to the sheet
    clear = sheet.layer.pixels.copy()
    assert clear[..., 3].max() == 1 and not clear[..., :3].any()
    _scribble(stage, [(300, 300), (340, 320), (400, 300), (460, 360)])
    assert sheet.layer.pixels[300, 300].tolist() == [255, 91, 31, 255]
    assert len(sheet.strokes) == 1 and tuple(sheet.strokes[0].points[-1]) == (460, 360)
    _press(stage, "red")
    _scribble(stage, [(600, 300)])
    assert sheet.layer.pixels[300, 600].tolist() == [77, 38, 226, 255]
    _press(stage, "undo")
    assert sheet.layer.pixels[300, 600, 3] == 1 and sheet.layer.pixels[300, 300, 3] == 255
    _press(stage, "board")
    assert (sheet.layer.pixels[..., 3] == 255).all()
    _press(stage, "clear")
    assert sheet.strokes == [] and sheet.board
    _press(stage, "board")
    assert (sheet.layer.pixels == clear).all()
    _press(stage, "done")
    assert stage.pens is None and stage.layers == {} and stage._pace == 0


def test_escape_always_leaves(stage):
    stage.draw(board=True)
    _scribble(stage, [(300, 300), (400, 400)])
    overlay._u32.PostMessageW(stage._main, 0x312, 1, 0)  # what Windows sends for the Esc it was asked to watch
    stage.do(lambda: None)
    assert stage.pens is None and stage.layers == {}


def test_the_stumble_of_a_pen_gives_the_screen_back(stage, monkeypatch):
    stage.draw()
    monkeypatch.setattr(overlay.Sheet, "paint", lambda *a: 1 / 0)
    _send(stage, stage.pens.home.layer, DOWN, 10, 10)
    assert stage.pens is None and stage.layers == {}


def test_a_kept_drawing_lets_clicks_through_until_it_is_cleared(stage, window):
    stage.draw(board=True)
    stage.cursor = lambda: (0, 0)
    _scribble(stage, [(500, 400), (700, 400)])
    _press(stage, "keep")
    sheet = stage.pens.sheets[0]
    x, y = sheet.screen.area[0] + 600, sheet.screen.area[1] + 400
    assert not stage.drawing and sheet.layer.pixels[400, 600, 3] == 255 and sheet.layer.pixels[10, 10, 3] <= 1
    assert _under(stage, x, y) != sheet.layer.handle
    window("Orvima", (x - 200, y - 200, x + 200, y + 200))
    _tick(stage, .3)
    assert not overlay._u32.IsWindowVisible(sheet.layer.handle)
    stage.draw()  # going on with it brings the lines along
    assert len(stage.pens.order) == 1 and stage.drawing
    assert stage.clear() == 1
    stage.stop_drawing()
    assert stage.layers == {}


def test_other_programs_marks_are_cleared_too(stage):
    _mark(stage)
    overlay._u32.PostMessageW(stage._main, stage._clear_message, 0, 0)
    stage.do(lambda: None)
    assert stage.marks == []


# ------------------------------------------------------------------- the tools --

@pytest.fixture
def quiet(monkeypatch, tmp_path):
    from orvima import voice

    said: list = []
    monkeypatch.setattr(sun, "_file", lambda: tmp_path / "sun.json")
    monkeypatch.setattr(voice, "voice_say", lambda words, **k: said.append((words, k)))
    monkeypatch.setattr(voice, "hush", lambda: said.append("hush"))
    monkeypatch.setattr(voice, "_EDGE_AVAILABLE", True)
    monkeypatch.setattr(voice, "_AUDIO_AVAILABLE", True)
    return said


def test_nothing_is_drawn_on_a_window_that_was_not_meant(stage, quiet, monkeypatch):
    monkeypatch.setattr(front_window, "front_window", lambda: front_window.Window(1, -1, "Notes - Brave"))
    done = screen_draw.screen_point(x=300, y=200, window="Settings", say="Press here")
    assert not done["ok"] and "Notes - Brave" in done["error"] and not stage.marks and not quiet
    assert screen_draw.screen_point(x=300, y=200, window="notes")["window"] == "Notes - Brave"


def test_pointing_at_a_place(stage, quiet):
    done = screen_draw.screen_point(x=500, y=400, width=80, height=20, label="Press\nhere\u202e", say="This one.")
    done.pop("window")
    assert done == {"ok": True, "shown": "circle", "said": True}
    mark = stage.marks[0]
    assert mark.words == "Press here" and mark.target == (460, 390, 540, 410)
    _wait(quiet, 2)
    assert quiet == ["hush", ("This one.", {"style": "vision"})]
    assert screen_draw.screen_draw([[[10, 10], [200, 200]], [[5, 5]]])["shown"] == "2 lines"
    assert screen_draw.screen_clear() == {"ok": True, "cleared": 2}


@pytest.mark.parametrize(("args", "why"), [
    ({}, "text, or x and y"), ({"x": 1, "y": 1, "shape": "box"}, "shape is one of"),
    ({"x": -90_000, "y": 5}, "not on a screen"), ({"x": float("nan"), "y": 5}, "ordinary screen pixels"),
    ({"x": 5, "y": 5, "width": -4}, "ordinary"), ({"x": 5, "y": 5, "shape": "words"}, "there has to be a label"),
    ({"x": 5, "y": 5, "peer_id": "peer:office"}, "only on the screen"),
])
def test_what_makes_no_sense_is_refused_with_a_reason(stage, quiet, args, why):
    answer = screen_draw.screen_point(**args)
    assert answer["ok"] is False and why in answer["error"] and stage.marks == [] and quiet == []


@pytest.mark.parametrize("strokes", [
    [], "x", [[]], [[[1]]], [[["a", 2]]], [[[1, 2]] * 301], [[[1, 2]]] * 13, [[[float("inf"), 1]]],
])
def test_odd_lines_are_refused(stage, quiet, strokes):
    assert screen_draw.screen_draw(strokes)["ok"] is False and stage.marks == []


def test_the_persons_choices_hold(stage, quiet):
    sun.change(voice=False)
    done = screen_draw.screen_point(x=500, y=400, say="Hello")
    assert done["ok"] and done["said"] is False and quiet == []
    sun.change(drawing=False)
    assert "turned off" in screen_draw.screen_point(x=500, y=400)["error"]
    assert screen_draw.screen_clear()["cleared"] == 1


def test_a_thing_is_found_by_its_name_in_the_window_in_front(stage, quiet, window, monkeypatch):
    app = window("Bill", (200, 200, 700, 600), ("BUTTON", "Pay the bill"), ("STATIC", "Total: 2,184"))
    monkeypatch.setattr(front_window, "front_window", lambda: front_window.Window(app, -1, "Bill"))
    real = screen_draw._ask_windows
    monkeypatch.setattr(screen_draw, "_parts_of", lambda h: _on_desktop(stage, lambda: real(h)))
    names = [n for n, _b in screen_draw._parts_of(app)]
    assert "Pay the bill" in names and "Total: 2,184" in names
    done = screen_draw.screen_point(text="total", shape="underline")
    assert done["ok"] and "Total: 2,184" in done["shown"]
    left, top, right, bottom = stage.marks[0].target
    assert (right - left, bottom - top) == (160, 30)
    assert "was not found" in screen_draw.screen_point(text="Refund")["error"]


def _on_desktop(stage, act):
    """Run on a thread of the hidden desktop: a screen reader's questions stay on one desktop."""
    box: dict = {}

    def run():
        overlay._u32.SetThreadDesktop(stage._desktop)
        try:
            box["got"] = act()
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc

    t = threading.Thread(target=run)
    t.start()
    t.join(10)
    if "error" in box:
        raise box["error"]
    return box["got"]


def test_the_page_where_the_person_says_yes_is_never_searched(stage, quiet, monkeypatch):
    monkeypatch.setattr(front_window, "front_window", lambda: front_window.Window(1, 1, "Orvima Chat - Brave"))
    assert "says yes" in screen_draw.screen_point(text="Allow")["error"]


def test_the_key_that_calls_orvima_is_not_the_one_that_stops_drawing(stage):
    calls = []
    assert stage.do(lambda: stage.take_calls(lambda: calls.append(1)))
    stage.do(lambda: stage.draw())
    stage.do(lambda: stage.got(stage._main, overlay.WM["HOTKEY"], overlay.CALL_KEY, 0))
    assert calls == [1] and stage.drawing
    stage.do(lambda: stage.got(stage._main, overlay.WM["HOTKEY"], 1, 0))
    assert calls == [1] and not stage.drawing
    stage.do(lambda: stage.take_calls(None))
    stage.do(lambda: stage.got(stage._main, overlay.WM["HOTKEY"], overlay.CALL_KEY, 0))
    assert calls == [1]


def test_wiping_the_screen_does_not_load_the_voice(monkeypatch):
    """It took seconds before the first drawing, to stop a voice that had never spoken."""
    monkeypatch.setitem(sys.modules, "orvima.voice", None)  # an import of it would now fail
    screen_draw._hush()


def test_its_own_cursor_flies_shows_the_press_and_goes_when_idle(stage):
    from orvima import own_cursor

    def make():
        stage.pointer = own_cursor.Pointer(stage)
        return stage.pointer.go((400, 300), "Pressing Save", 0.2)

    assert stage.do(make)
    it = stage.pointer
    assert it.shown and _style(it.body) & THROUGH and _style(it.card) & THROUGH, "clicks go through it"
    assert it.at != (400, 300)
    stage.clock.now += 0.3
    stage.do(lambda: it.tick(stage.clock()))
    assert it.at == (400, 300) and it.card.shown
    stage.clock.now += own_cursor.IDLE_SECONDS + 1
    stage.do(lambda: it.tick(stage.clock()))
    assert not it.shown and not it.card.shown


def test_its_own_cursor_keeps_off_a_window_where_you_say_yes(stage, monkeypatch):
    from orvima import own_cursor

    monkeypatch.setattr(overlay, "approval_spots", lambda _s: [(0, 0, 500, 500)])

    def make():
        stage.pointer = own_cursor.Pointer(stage)
        return stage.pointer.go((400, 300), "Pressing Allow", 0.2)

    assert not stage.do(make) and not stage.pointer.shown
