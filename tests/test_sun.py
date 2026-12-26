"""What the sun says, where it sits, what Orvima may draw, and who may tell it to. No window is made here."""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orvima import (
    api_access,
    api_sun,
    device_approvals,
    doing,
    front_window,
    laptop,
    mcp_server,
    overlay,
    planner,
    remote_desktop,
    screen_draw,
    sun,
)
from orvima.api import create_app
from orvima.overlay import Monitor, Seen

art = pytest.importorskip("orvima.overlay_art")
np = pytest.importorskip("numpy")

MAIN = Monitor("A", (0, 0, 1920, 1080), (0, 0, 1920, 1032), 1.0, True)
LEFT = Monitor("B", (-2880, -200, 0, 1600), (-2880, -200, 0, 1528), 1.5, False)


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(sun, "_file", lambda: tmp_path / "sun.json")
    monkeypatch.setattr(sun, "_told", [])
    monkeypatch.setattr(sun, "windows_moves", lambda: True)
    monkeypatch.setattr(doing, "_JOBS", {})
    monkeypatch.setattr(api_sun, "host", None)
    monkeypatch.setattr(device_approvals, "_HELD", {})


# ------------------------------------------------------------------ where it sits --

def test_the_sun_rests_at_the_edge_of_its_screen_at_that_screens_scale():
    screen, left, at = overlay.rest_place({"screen": "A", "left": False, "down": .5}, [MAIN, LEFT])
    assert (screen.name, left, at) == ("A", False, (1920 - 42, 516))
    screen, left, at = overlay.rest_place({"screen": "B", "left": True, "down": 0}, [MAIN, LEFT])
    assert (screen.name, left, at) == ("B", True, (-2880 + 63, -200 + 69))
    assert overlay.rest_place({"screen": "B", "down": 1}, [MAIN, LEFT])[2] == (-63, 1528 - 69)


def test_a_screen_that_is_gone_does_not_take_the_sun_with_it():
    place = {"screen": "B", "left": True, "down": .5}
    assert overlay.rest_place(place, [MAIN])[2] == (42, 516)
    assert overlay.rest_place(place, [MAIN, LEFT])[0].name == "B"  # and it goes home when the screen is back


def test_let_go_it_picks_the_nearer_edge():
    assert overlay.place_after_drag(300, 516, [MAIN, LEFT]) == {
        "screen": "A", "bottom": False, "left": True, "down": .5}
    assert overlay.place_after_drag(-100, 5000, [MAIN, LEFT]) == {
        "screen": "B", "bottom": False, "left": False, "down": 1.0}


def test_it_can_sit_in_the_middle_of_the_bottom():
    screen, words_right, (x, y) = overlay.rest_place({"screen": "A", "bottom": True}, [MAIN, LEFT])
    left, _top, right, bottom = MAIN.work
    assert (screen.name, words_right, x) == ("A", True, (left + right) // 2) and bottom - 80 < y < bottom
    assert overlay.place_after_drag(x + 100, y, [MAIN, LEFT])["bottom"] is True
    assert overlay.place_after_drag(right - 60, y, [MAIN, LEFT])["bottom"] is False


def test_only_what_can_be_seen_of_the_approval_window_counts():
    page, notes = Seen((100, 100, 500, 500), True), Seen((0, 0, 1920, 1080), False)
    assert overlay.approval_spots([page, notes]) == [(100, 100, 500, 500)]
    assert overlay.approval_spots([notes, page]) == []
    half = Seen((100, 100, 500, 300), False)
    assert overlay.approval_spots([half, page]) == [(100, 300, 500, 500)]
    hole = Seen((200, 200, 300, 300), False)
    left = overlay.approval_spots([hole, page])
    assert sum((b[2] - b[0]) * (b[3] - b[1]) for b in left) == 400 * 400 - 100 * 100
    assert not any(overlay.meet(b, hole.box) for b in left)


@pytest.mark.parametrize(("title", "yes"), [
    ("Orvima", True), ("Orvima Chat - Brave", True), ("orvima \u00b7 approvals", True), ("Nila, in your meeting", True),
    ("Orvima on GitHub - Brave", False), ("Bill - Notepad", False),
])
def test_which_windows_take_a_yes(monkeypatch, title, yes):
    assert overlay._says_yes(title, -1, "") is yes
    assert overlay._says_yes("", -1, "Credential Dialog Xaml Host")
    monkeypatch.setattr(front_window, "own_windows_approve", True)
    assert overlay._says_yes("anything", os.getpid(), "")


# -------------------------------------------------------------------- the pictures --

@pytest.mark.parametrize("screen", [MAIN, LEFT])
@pytest.mark.parametrize("shape", ["circle", "underline", "arrow", "words", "strokes"])
@pytest.mark.parametrize("corner", [(0, 0), (1, 0), (0, 1), (1, 1), (.5, .5)])
def test_a_label_is_always_on_the_screen_and_off_the_thing(screen, shape, corner):
    left, top, right, bottom = screen.work
    x, y = left + 70 + corner[0] * (right - left - 140), top + 20 + corner[1] * (bottom - top - 40)
    target = (round(x - 60), round(y - 12), round(x + 60), round(y + 12))
    mark = overlay.Mark(shape, target, "This is what you pay", lines=[[target[:2], target[2:]]])
    mark.lay_out([MAIN, LEFT])
    words = mark.boxes[-1]
    assert left <= words[0] and words[2] <= right and top <= words[1] and words[3] <= bottom
    assert overlay.meet(words, target) is None
    assert abs((words[3] - words[1]) / screen.scale - 57) < 12  # as tall as the scale asks


def test_a_thing_as_large_as_the_screen_still_gets_its_words():
    mark = overlay.Mark("circle", MAIN.area, "All of it")
    mark.lay_out([MAIN, LEFT])
    assert overlay.meet(mark.boxes[-1], MAIN.work) == mark.boxes[-1]


def test_what_it_draws_round_stays_inside_the_ring():
    for box in ((0, 0, 60, 16), (0, 0, 400, 30), (0, 0, 900, 500)):
        ring = art.round_it(box, 1.0)
        middle = np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2])
        for corner in ((box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3])):
            out = np.array(corner) - middle
            angles = np.arctan2(ring[:, 1] - middle[1], ring[:, 0] - middle[0]) - np.arctan2(out[1], out[0])
            near = ring[np.argmin(np.abs(np.angle(np.exp(1j * angles))))]
            assert np.hypot(*(near - middle)) > np.hypot(*out) - 1.5


def test_words_are_wrapped_and_cut_and_every_letter_is_drawn():
    rows = art.wrap("one two three four five six seven eight nine ten " * 4, 16, 500, 200, 3)
    assert len(rows) == 3 and rows[-1].endswith("\u2026")
    assert all(art._line(row, 16, 500).width <= 200 for row in rows)
    assert art.wrap("x" * 400, 16, 500, 200, 2)[0].endswith("\u2026")
    for text in ("Pay \u20b92,184 \u2013 today", "Caf\u00e9 \u0100"):
        assert art._runs(text) is not None
    assert art._runs("\u0928\u092e\u0938\u094d\u0924\u0947") is None  # Windows writes this one
    if os.name == "nt":
        assert art._line("\u0928\u092e\u0938\u094d\u0924\u0947", 20, 500).getbbox()


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_the_sun_keeps_its_size_and_place_in_every_picture(scale):
    rest = art.sun_frame(scale)
    assert abs((rest.disc[2] - rest.disc[0]) / scale - art.DISC) <= 1 and rest.words is None
    for left in (False, True):
        said = art.sun_frame(scale, "waiting", "Needs your yes", "Click to open Orvima", left=left)
        assert (said.words[0] > said.disc[2]) is left and said.glow.size == said.body.size
        assert said.body.getpixel(((said.words[0] + said.words[2]) // 2, said.words[1] + 3))[3] == 255
    bgra = art.for_window(rest.glow)
    assert (bgra[..., :3] <= bgra[..., 3:]).all()  # Windows wants colour already weighed by how solid it is


# -------------------------------------------------------------------- what it says --

def _rows(*what):
    return [{"id": i, "state": s, "words": w, "can_stop": True} for i, s, w in what]


def test_it_says_what_is_going_on_then_done_then_nothing():
    follow = sun.Follow()
    assert follow.look(_rows(("old", "done", "x")), 0, 0) == sun.REST  # finished before anyone looked
    old = ("old", "done", "x")
    assert follow.look(_rows(old, ("a", "working", "Filling in the total")), 0, 1).words == "Filling in the total"
    assert follow.look(_rows(old, ("a", "working", "Typing")), 1, 2) == ("waiting", "Needs your yes",
                                                                        "Click to open Orvima")
    assert follow.look(_rows(old, ("a", "done", "Typing")), 0, 3) == ("done", "Done", "")
    assert follow.look(_rows(old, ("a", "done", "Typing")), 0, 7).mood == "done"
    assert follow.look(_rows(old, ("a", "done", "Typing")), 0, 8.1) == sun.REST


def test_it_never_says_done_when_it_was_not():
    follow = sun.Follow()
    follow.look([], 0, 0)
    assert follow.look(_rows(("a", "failed", "")), 0, 1).words == "It did not finish"
    assert follow.look(_rows(("a", "failed", ""), ("b", "stopped", "")), 0, 2).words == "Stopped"
    assert follow.look(_rows(("c", "held", "")), 0, 20) == sun.REST
    assert follow.look(_rows(("d", "done", ""), ("e", "working", "Typing")), 0, 21).words == "Typing"
    assert follow.look([], 0, 30, speaking=True).mood == "speaking"


def test_words_are_one_plain_line_of_a_sensible_length():
    assert doing.plain("a\nb\t c\u202e\x07") == "a b c"
    assert len(doing.plain("x" * 500)) == 60
    typed = doing.words_for("desktop_type", {"text": "my secret", "target_label": ""})
    assert "secret" not in typed
    assert doing.words_for("desktop_open", {"target": "https://www.example.com/a?token=1"}) == "Opening example.com"
    assert doing.words_for("desktop_click", {"target_label": "Save"}) == "Clicking Save"
    assert doing.words_for("browse_fill", {"text": "4"}) == "Filling it in"


class _Planner:
    def __init__(self, *steps):
        self.steps = list(steps)

    def decide(self, _goal, _history, image_b64=None):
        step = self.steps.pop(0)
        return step() if callable(step) else step


@pytest.fixture
def pc(monkeypatch):
    monkeypatch.setattr(remote_desktop._UserInterruptMonitor, "check_interrupted", lambda self: None)
    monkeypatch.setattr(remote_desktop, "desktop_snapshot", lambda *_a: {"ok": True, "scale_x": 1.5, "scale_y": 1.5})


def test_a_run_on_this_pc_is_noted_step_by_step(pc, monkeypatch, desktop_events):
    seen = []
    click = {"tool": "desktop_click", "args": {"x": 10, "y": 10, "target_label": "Save"}}
    monkeypatch.setattr(remote_desktop, "_win32_click", lambda *a, **k: seen.append(doing.everything()[-1]["words"]))
    if os.name != "nt":
        pytest.skip("clicks through Windows")
    out = remote_desktop.run_remote_brain_goal(
        "local:desktop", "Fill in the form", planner=_Planner(click, {"done": True, "summary": "ok"})
    )
    assert out["ok"] and seen == ["Clicking Save"] and doing.everything()[-1]["state"] == "done"


def test_stop_from_the_sun_ends_the_run_before_its_next_step(pc, desktop_events):
    def think():
        assert doing.stop_everything() == 1
        return {"tool": "desktop_click", "args": {"x": 1, "y": 1, "target_label": "Pay"}}

    out = remote_desktop.run_remote_brain_goal("local:desktop", "Pay it now", planner=_Planner(think, think))
    assert out["error"] == "Stopped by you." and desktop_events == []
    assert doing.everything()[-1]["state"] == "stopped"


def test_stop_turns_down_what_was_waiting_and_never_allows_it():
    done = []
    verdict = type("V", (), {"risk": "outward", "reason": "it pays"})
    device_approvals.hold("desktop_click", {}, verdict, lambda: done.append(1) or {"ok": True})
    assert len(doing.waiting()) == 1
    doing.stop_everything()
    assert doing.waiting() == set() and done == []


def test_nothing_the_sun_can_do_says_yes():
    """The only thing it may answer with is no."""
    here = Path(doing.__file__).parent
    for name in ("doing.py", "sun.py", "overlay.py", "api_sun.py", "screen_draw.py"):
        text = (here / name).read_text(encoding="utf-8")
        for call in re.findall(r"(?:answer|answered_held|resolve|resolve_approval)\(([^)]*)\)", text):
            assert not call or call.endswith("False") or "w.HWND" in call, f"{name}: {call}"
        assert "resolve_approval" not in text and "approved=True" not in text


def test_a_picture_being_made_is_noted_and_cannot_be_stopped_halfway():
    with doing.job("Making your picture"):
        row = doing.everything()[-1]
        assert row["words"] == "Making your picture" and row["can_stop"] is False
    assert doing.everything()[-1]["state"] == "done"


# --------------------------------------------------------------------- the brain --

def test_the_brain_points_in_screen_pixels_whatever_it_was_shown(pc, monkeypatch):
    asked = []
    monkeypatch.setattr(screen_draw, "SCREEN_TOOLS", (_like(screen_draw.screen_point, asked),))
    point = {"tool": "screen_point", "args": {"x": 100, "y": 40, "width": 20, "height": 10, "label": "Here"}}
    out = remote_desktop.run_remote_brain_goal(
        "local:desktop", "Where is Save?", planner=_Planner(point, {"done": True, "summary": "It is there."})
    )
    assert out["ok"] and [asked[0][k] for k in ("x", "y", "width", "height")] == [150, 60, 30, 15]


def _like(fn, asked):
    import functools

    @functools.wraps(fn)
    def stand_in(**args):
        asked.append(args)
        return {"ok": True}

    return stand_in


def test_a_model_that_points_on_a_grid_is_understood():
    made = object.__new__(planner.LLMPlanner)
    made._model, made._provider = "gemini-flash", "gemini"
    asked = {"tool": "screen_point", "args": {"x": 500, "y": 500, "width": 100, "height": 50}}
    assert made._in_pixels(asked, (1280, 720))["args"] == {"x": 640, "y": 360, "width": 128, "height": 36}
    back = made._as_it_points([made._in_pixels(asked, (1280, 720))], (1280, 720))
    assert back[0]["args"] == asked["args"]
    lines = {"tool": "screen_draw", "args": {"strokes": [[[0, 0], [1000, 1000]]]}}
    assert made._in_pixels(lines, (1280, 720))["args"]["strokes"] == [[[0, 0], [1280, 720]]]
    assert "screen_point(text?" in planner._tool_usage("screen_point")


def test_the_tools_are_offered_checked_and_only_show(monkeypatch):
    from orvima import sentinel_gate, tool_annotations

    assert "screen" in mcp_server.parse_packs("all") and mcp_server._needs_guard("screen_point")
    gate = sentinel_gate.make_gate()
    for fn in screen_draw.SCREEN_TOOLS:
        assert gate.check(fn.__name__, {"label": "Pay now", "text": "Delete"}).allowed
        assert tool_annotations.for_tool(fn.__name__).destructive is False
    # Pressing it is another matter, whatever was drawn round it.
    assert not gate.check("desktop_click", {"x": 1, "y": 1, "target_label": "Pay now"}).allowed
    text = Path(screen_draw.__file__).read_text(encoding="utf-8") + Path(overlay.__file__).read_text(encoding="utf-8")
    assert not re.search(r"SendInput|mouse_event|keybd_event|SetCursorPos|SetForegroundWindow|SetFocus", text)


@pytest.mark.skipif(os.name == "nt", reason="everywhere else")
def test_elsewhere_they_say_so_plainly():
    assert screen_draw.screen_point(x=1, y=1) == {"ok": False, "error": overlay.ONLY_WINDOWS}


def test_elsewhere_they_say_so_plainly_as_seen_from_windows(monkeypatch):
    monkeypatch.setattr(screen_draw.os, "name", "posix")
    answers = [screen_draw.screen_point(x=1, y=1), screen_draw.screen_draw([[[1, 1]]]), screen_draw.screen_clear()]
    monkeypatch.undo()
    assert answers == [{"ok": False, "error": overlay.ONLY_WINDOWS}] * 3


def test_the_closest_name_wins():
    parts = [("Total before tax", (0, 0, 9, 9)), ("Total:", (0, 20, 9, 29)), ("Grand total", (0, 40, 9, 49))]
    assert screen_draw._best("total", parts)[1:] == ("Total:", 0)
    assert screen_draw._best("total before", parts)[1] == "Total before tax"
    assert screen_draw._best("nothing", parts) is None
    twice = [("Save", (0, 0, 40, 20)), ("Save", (5, 5, 30, 15)), ("Save", (100, 0, 140, 20))]
    assert screen_draw._best("Save", twice) == ((0, 0, 40, 20), "Save", 1)


# -------------------------------------------------------------- settings and routes --

def test_choices_are_remembered_and_a_broken_file_is_no_trouble(tmp_path):
    told = []
    stop = sun.follow(told.append)
    assert sun.settings()["sun"] is True and sun.settings()["in_shares"] is False
    sun.change(sun=False, place={"screen": "B", "left": True, "down": 7})
    assert sun.settings()["sun"] is False and sun.settings()["place"] == {
        "screen": "B", "bottom": False, "left": True, "down": 1.0}
    assert told[-1]["sun"] is False
    stop()
    (tmp_path / "sun.json").write_text('{"sun": "no", "place": [1], "x": 1}', encoding="utf-8")
    assert sun.settings()["sun"] is True and "x" not in sun.settings()
    (tmp_path / "sun.json").write_text("{", encoding="utf-8")
    assert sun.settings()["place"] == sun.PLACE
    with pytest.raises(ValueError, match="no such setting"):
        sun.change(sunny=True)


def test_it_moves_as_windows_is_set_until_the_person_chooses(monkeypatch):
    monkeypatch.setattr(sun, "windows_moves", lambda: False)
    assert sun.settings()["motion"] is False
    assert sun.change(voice=False)["motion"] is False
    monkeypatch.setattr(sun, "windows_moves", lambda: True)
    assert sun.settings()["motion"] is True  # changing something else did not fix it
    sun.change(motion=False)
    assert sun.settings()["motion"] is False
    monkeypatch.setattr(sun, "windows_moves", lambda: False)
    assert sun.change(motion=True)["motion"] is True and sun.settings()["motion"] is True


class _App:
    def __init__(self):
        self.drew = []

    def draw(self, act):
        if act == "board":
            raise overlay.Refused("no screen")
        self.drew.append(act)


def test_only_the_owner_in_the_app_can_tell_the_sun_anything(monkeypatch):
    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)
    for name, value in (("_run_token", None), ("_locked", False), ("_approval_ports", set())):
        monkeypatch.setattr(api_access, name, value)
    client = TestClient(create_app())
    assert client.get("/api/sun").json()["here"] is False
    assert client.post("/api/sun", json={"sun": False}).status_code == 409
    assert client.post("/api/sun/draw", json={"act": "pen"}).status_code == 409
    api_sun.host = app = _App()
    head = {"X-Orvima-Token": api_access.lock(8311)}
    for ask in (lambda h: client.get("/api/sun", headers=h),
                lambda h: client.post("/api/sun", json={"sun": False}, headers=h),
                lambda h: client.post("/api/sun/draw", json={"act": "pen"}, headers=h)):
        assert ask({}).status_code == 401 and ask({"X-Orvima-Token": "wrong"}).status_code == 401
    assert sun.settings()["sun"] is True and app.drew == []
    done = client.post("/api/sun", json={"sun": False, "motion": False}, headers=head).json()
    assert done["settings"] == {**sun.DEFAULTS, "sun": False, "motion": False}
    assert client.post("/api/sun/draw", json={"act": "pen"}, headers=head).status_code == 200 and app.drew == ["pen"]
    assert client.post("/api/sun/draw", json={"act": "board"}, headers=head).status_code == 409
    for bad in ({"sun": "yes"}, {"place": {}}, {"words": "Approve?"}):
        assert client.post("/api/sun", json=bad, headers=head).status_code == 422, bad


# ------------------------------------------------------------------------ the app --

class _Stage:
    def __init__(self):
        self.did = []
        outer = self

        class _Sun:
            def __getattr__(self, name):
                return lambda *a: outer.did.append(name)

        self.sun = _Sun()

    def do(self, act):
        return act()

    def stop_drawing(self):
        self.did.append("stop_drawing")

    def _drop_marks(self):
        self.did.append("drop")

    def settings(self, _chosen):
        self.did.append("settings")

    key, taken = None, False

    def take_calls(self, called):
        self.key = called
        return called is None or not self.taken

    def draw(self, *, board=False):
        self.did.append(f"draw {board}")


@pytest.fixture
def app(monkeypatch):
    made = object.__new__(laptop.App)
    made.stage, made.leaving, made.shown = _Stage(), False, True
    made.window = type("W", (), {"show": lambda s: made.stage.did.append("window"), "restore": lambda s: None,
                                 "hide": lambda s: None, "minimize": lambda s: made.stage.did.append("minimize")})()
    made.told = []
    made._told = True
    made.tell = made.told.append
    return made


def test_the_shortcut_key_calls_orvima_and_sends_it_away_again(app, monkeypatch):
    ran, owner = [], [os.getpid() + 1]
    app.window.evaluate_js = ran.append
    monkeypatch.setattr(front_window, "front_window", lambda: type("F", (), {"owner": owner[0]})())
    app.called()
    assert "window" in app.stage.did and "orvima-called" in ran[0]
    page = Path(__file__).parents[1] / "web" / "src" / "app" / "(glass)" / "chat" / "page.tsx"
    assert 'addEventListener("orvima-called"' in page.read_text(encoding="utf-8")
    # In front already, the same key puts it away and types nothing.
    app.stage.did.clear()
    owner[0] = os.getpid()
    app.called()
    assert app.stage.did == ["minimize"] and len(ran) == 1


def test_the_shortcut_key_can_be_off_or_taken(app):
    app.stage.taken = True
    app._settings_changed({**sun.DEFAULTS, "place": sun.PLACE})
    assert app.key_taken and app.stage.key is not None
    app._settings_changed({**sun.DEFAULTS, "key": False, "place": sun.PLACE})
    assert not app.key_taken and app.stage.key is None


def test_the_sun_rises_when_the_window_goes_and_sets_when_it_comes_back(app):
    app._away()
    assert app.stage.did == ["rise"]
    app.stage.did.clear()
    app.show()
    # Everything is off the screen before the window where the person says yes is shown.
    assert app.stage.did == ["set", "stop_drawing", "drop", "window"]
    app.stage.did.clear()
    sun.change(sun=False)
    app._away()
    assert app.stage.did == []


def test_the_window_makes_room_when_a_job_opens_an_app(app, monkeypatch):
    shot, quiet = object(), []
    monkeypatch.setattr(overlay, "picture_of", lambda _handle: shot)
    monkeypatch.setattr(overlay, "no_shrinking", lambda _handle, yes: quiet.append(yes))
    monkeypatch.setattr(app, "_handle", lambda: 7)
    app.stage._set_pace = lambda: None
    sun.change(motion=True)
    app.make_room()
    # The hole is there before the window goes, and Windows' own shrinking is only left out meanwhile.
    assert app.stage.did == ["swallow", "minimize"] and quiet == [True, False]
    app.stage.did.clear()
    sun.change(motion=False)
    app.make_room()
    assert app.stage.did == ["minimize"]  # it just steps aside
    app.stage.did.clear()
    for off in ({"hole": False}, {"hole": True, "sun": False}):
        sun.change(**off)
        app.make_room()
    sun.change(sun=True)
    app.shown = False
    app.make_room()
    assert app.stage.did == []


def test_only_the_first_app_a_job_opens_on_this_pc_makes_room(monkeypatch):
    asked = []
    monkeypatch.setattr(doing, "before_opening", [lambda: asked.append(1), lambda: 1 / 0])

    @doing.shown
    def run(peer, goal, **_kw):
        doing.now("desktop_snapshot", {"peer_id": peer})
        assert asked == []
        doing.now("desktop_open", {"peer_id": "peer:other", "target": "notepad"})
        assert asked == []
        doing.now("desktop_open", {"peer_id": peer, "target": "notepad"})
        doing.now("desktop_open", {"peer_id": peer, "target": "calc"})
        return {"ok": True}

    assert run("local:desktop", "write a note")["ok"] and asked == [1]
    doing.now("desktop_open", {"target": "notepad"})  # outside a job
    assert asked == [1]


def test_closing_to_the_tray_raises_it_too(app):
    risen = threading.Event()
    app._away = risen.set
    assert app._closing() is False and risen.wait(3)


def test_what_its_menu_does(app, monkeypatch):
    stopped = []
    monkeypatch.setattr(doing, "stop_everything", lambda store: stopped.append(store))
    monkeypatch.setattr(overlay, "clear_everywhere", lambda: stopped.append("clear"))
    app._settings = sun.follow(app._settings_changed)
    app.chose("board")
    app.chose("stop")
    app.chose("clear")
    app.draw("pen")
    assert app.stage.did == ["draw True", "minimize", "draw False"] and len(stopped) == 2
    app.chose("away")
    assert sun.settings()["sun"] is False and app.stage.did[-1] == "set" and "bring it back" in app.told[-1]


def test_the_app_goes_on_when_the_sun_cannot(app, monkeypatch):
    monkeypatch.setattr(overlay, "stage", lambda: (_ for _ in ()).throw(overlay.Refused("no")))
    app.stage = None
    app._raise_stage()
    assert app.stage is None
    app._away()
    app._back()
    app.chose("draw")


def test_the_installer_carries_the_letters_and_their_licence():
    root = Path(__file__).resolve().parents[1]
    assert '"overlay_fonts"' in (root / "packaging" / "laptop" / "orvima.spec").read_text(encoding="utf-8")
    fonts = root / "src" / "orvima" / "overlay_fonts"
    assert "SIL OPEN FONT LICENSE" in (fonts / "OFL.txt").read_text(encoding="utf-8")
    assert len(list(fonts.glob("*.ttf"))) == 2
    assert json.loads(json.dumps(sun.DEFAULTS)) == sun.DEFAULTS
