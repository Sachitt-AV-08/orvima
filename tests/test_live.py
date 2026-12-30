"""Talking to a run while it works: who wins, who has the mouse, what is dropped."""
from __future__ import annotations

import base64
import io
import json
import sqlite3
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from orvima import crew, device_approvals, front_window, hand, live, own_cursor, remote_desktop
from orvima.api import create_app
from orvima.controls import Control
from orvima.planner import LLMPlanner
from orvima.sentinel_gate import make_gate

APP = front_window.Window(1, 10, "Leave form")
HOME = front_window.Window(2, 20, "Terminal")


def _wait(what, seconds=30.0):  # only a run that is stuck waits this long
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.005)


@pytest.fixture
def pc(monkeypatch):
    """A pretend PC. `did` is everything that reached it."""
    pc = SimpleNamespace(did=[], front=APP, cursor=(0, 0), tick=0, picture="", looks=0)

    def tool(name):
        def run(**args):
            pc.did.append((name, next(iter(args.values()))))
            pc.tick += 1
            return {"ok": True}
        return run

    def look(*_a, **_k):
        pc.looks += 1
        return {"ok": True, "scale_x": 1, "scale_y": 1, "screenshot_b64": pc.picture}

    def desktop_open(target="", peer_id=""):
        return tool("open")(target=target)

    def desktop_click(x=0, y=0, target_label="", peer_id=""):
        pc.cursor = (x, y)
        return tool("click")(target_label=target_label)

    def desktop_type(text="", submit=False, peer_id=""):
        return tool("type")(text=text)

    def desktop_hotkey(keys="", peer_id=""):
        return tool("keys")(keys=keys)

    monitor = remote_desktop._UserInterruptMonitor
    monkeypatch.setattr(monitor, "_read_cursor_pos", staticmethod(lambda: pc.cursor))
    monkeypatch.setattr(monitor, "_last_input", staticmethod(lambda: pc.tick))
    monkeypatch.setattr(monitor, "_is_esc_down", staticmethod(lambda: False))
    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (desktop_open, desktop_click, desktop_type, desktop_hotkey))
    monkeypatch.setattr(remote_desktop, "desktop_snapshot", look)
    monkeypatch.setattr(remote_desktop, "_glance", lambda _pid: {"screenshot_b64": pc.picture})
    monkeypatch.setattr(remote_desktop, "BETWEEN_STEPS_SECONDS", 0)
    monkeypatch.setattr(front_window, "front_window", lambda: pc.front)

    def go_back(window):
        pc.front = window
        return True

    monkeypatch.setattr(front_window, "go_back_to", go_back)
    monkeypatch.setattr(crew, "_LANES", {"screen": threading.Semaphore(1)})
    monkeypatch.setattr(device_approvals, "_HELD", {})
    return pc


class Brain:
    """Answers from a list. An entry may be a function of the goal it is shown."""

    def __init__(self, *steps):
        self.steps, self.goals = list(steps), []

    def decide(self, goal, _history, image_b64=None):
        self.goals.append(goal)
        step = self.steps.pop(0) if self.steps else {"done": True, "summary": "finished"}
        return step(goal) if callable(step) else dict(step)


def _type(text, **more):
    submit = {"submit": True} if more.pop("submit", False) else {}
    return {"tool": "desktop_type", "args": {"text": text, **submit}, **more}


def _click(label, x=5, y=5):
    return {"tool": "desktop_click", "args": {"x": x, "y": y, "target_label": label}}


def _start(*steps, **options):
    brain = Brain(*steps)
    run = live.LiveRun("fill in the form", planner=lambda _stopped: brain, gate=make_gate(), **options).start()
    return run, brain


def _over(run):
    _wait(lambda: not run._busy)
    return run


def test_new_words_beat_a_decision_already_on_its_way(pc):
    thinking, heard = threading.Event(), threading.Event()

    def slow(_goal):
        thinking.set()
        heard.wait(5)
        return _type("Friday")

    run, brain = _start(slow, _type("Monday"))
    thinking.wait(5)
    run.say("make it Monday instead")
    heard.set()
    assert _over(run).status == "done"
    assert pc.did == [("type", "Monday")]
    assert "make it Monday instead" in brain.goals[1]


def test_touching_the_mouse_or_keyboard_hands_the_pc_back(pc):
    for touch in ("mouse", "keyboard"):
        pc.did.clear()

        def meanwhile(_goal, touch=touch):
            if touch == "mouse":
                pc.cursor = (400, 400)
            else:
                pc.tick += 1
            return _type("two")

        run, _ = _start(_type("one"), meanwhile, _type("three"))
        _wait(lambda run=run: run.status == "paused")
        time.sleep(0.05)
        assert pc.did == [("type", "one")]  # what it chose while they took over never happens
        pc.front, looks = HOME, pc.looks
        run.say("go on")
        assert _over(run).status == "done"
        assert pc.looks > looks and pc.front == APP
        assert pc.did == [("type", "one"), ("type", "three")]


def test_stop_ends_it_even_while_the_model_thinks(pc):
    def forever(stopped):
        def decide(_goal, _history, image_b64=None):
            while not stopped():
                time.sleep(0.005)
            raise RuntimeError("cancelled")
        return SimpleNamespace(decide=decide)

    run = live.LiveRun("type it", planner=forever, gate=make_gate()).start()
    _wait(lambda: run.status == "working")
    run.say("stop")
    assert _over(run).status == "stopped"
    assert not pc.did


def test_a_held_step_runs_once_after_yes(pc):
    run, _ = _start(_click("Send"))
    _wait(lambda: run.status == "needs_ok")
    assert not pc.did
    run.say("yes", spoken=True)
    run.say("Orvima, yes", spoken=True)
    time.sleep(0.05)
    assert run.status == "needs_ok" and not pc.did  # a microphone cannot approve
    run.say("yes")
    assert _over(run).status == "done"
    assert pc.did == [("click", "Send")]


def test_saying_something_else_drops_the_held_step(pc):
    run, brain = _start(_click("Send"), _type("new text"))
    _wait(lambda: run.status == "needs_ok")
    run.say("fix the date first")
    assert _over(run).status == "done"
    assert pc.did == [("type", "new text")]
    assert not device_approvals.pending()
    assert "fix the date first" in brain.goals[-1]


def test_no_means_it_waits_to_hear_what_to_do_instead(pc):
    run, _ = _start(_click("Send"), _type("draft"))
    _wait(lambda: run.status == "needs_ok")
    run.say("no")
    _wait(lambda: run.status == "paused")
    assert not pc.did
    run.say("save it as a draft")
    assert _over(run).status == "done"
    assert pc.did == [("type", "draft")]


@pytest.mark.parametrize("words", ["stop", "wait"])
def test_words_said_just_after_yes_still_win(pc, monkeypatch, words):
    """Bringing the window back takes a moment, and the step came after it."""
    said = []

    def go_back(window):
        if not said:
            said.append(run.say(words))
        pc.front = window
        return True

    monkeypatch.setattr(front_window, "go_back_to", go_back)
    run, _ = _start(_click("Send"))
    _wait(lambda: run.status == "needs_ok")
    run.say("yes")
    _wait(lambda: run.status in ("stopped", "paused"))
    time.sleep(0.05)
    assert said and not pc.did
    run.stop()
    _over(run)


def test_words_said_while_a_step_is_checked_win(pc):
    real = make_gate()

    def check(*args, **options):
        run.say("stop")
        return real.check(*args, **options)

    brain = Brain(_type("a"))
    run = live.LiveRun("type it", planner=lambda _s: brain, gate=SimpleNamespace(check=check))
    assert _over(run.start()).status == "stopped"
    assert not pc.did


def test_a_wait_counts_before_the_first_step(pc):
    screen = crew._LANES["screen"]
    screen.acquire()  # something else has the mouse
    run, _ = _start(_type("a"))
    run.say("wait")
    screen.release()
    time.sleep(0.3)
    assert run.status == "paused" and not pc.did
    run.say("go on")
    assert _over(run).status == "done" and pc.did == [("type", "a")]


@pytest.mark.parametrize("how", ["words", "mouse"])
def test_a_long_text_stops_when_the_user_steps_in(pc, monkeypatch, how):
    typed = []

    def desktop_type(text="", submit=False, peer_id=""):
        stepped_in = remote_desktop.STEPPED_IN.get()
        for letter in text:
            if stepped_in():
                return {"ok": False, "error": "you stepped in"}
            typed.append(letter)
            if len(typed) == 3:
                if how == "words":
                    run.say("wait")
                else:
                    pc.cursor = (400, 400)
        return {"ok": True}

    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (desktop_type,))
    brain = Brain(_type("a long text"))
    run = live.LiveRun("type it", planner=lambda _s: brain, gate=make_gate())
    run.start()
    _wait(lambda: run.status == "paused")
    assert typed == list("a l")
    run.stop()
    _over(run)


def test_steps_it_is_sure_of_take_one_thought(pc):
    more = [_click("Surname"), _type("b"), _click("Town"), _type("c")]
    run, brain = _start(_type("a", then=more))
    assert _over(run).status == "done"
    assert [w for _, w in pc.did] == ["a", "Surname", "b", "Town", "c"]
    assert len(brain.goals) == 2


def test_the_rest_of_a_batch_is_dropped_when_the_screen_or_window_changes(pc, monkeypatch):
    monkeypatch.setattr(remote_desktop, "_screen_moved", lambda *_a: True)
    run, _ = _start(_type("a", then=[_click("Next"), _type("b")]))
    _over(run)
    assert pc.did == [("type", "a")]

    pc.did.clear()

    def other_window(_goal):
        return _type("a", then=[_type("b")])

    original = remote_desktop.REMOTE_TOOLS[2]

    def desktop_type(text="", submit=False, peer_id=""):
        pc.front = front_window.Window(9, 9, "Popup")
        return original(text=text)

    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (desktop_type,))
    run, _ = _start(other_window)
    _wait(lambda: not run._busy or run.status == "paused")  # going on or asking first: both are right
    assert pc.did == [("type", "a")]
    run.stop()
    _over(run)


def test_a_risky_step_inside_a_batch_still_asks(pc):
    run, _ = _start(_type("a", then=[_click("Delete account"), _type("b")]))
    _wait(lambda: run.status == "needs_ok")
    assert pc.did == [("type", "a")]
    run.stop()
    assert _over(run).status == "stopped"
    assert pc.did == [("type", "a")]


def test_it_never_types_into_the_window_you_talk_from(pc):
    pc.front = HOME
    run, _ = _start(_type("rm"), home=HOME)
    assert _over(run).status == "done"
    assert not pc.did


def test_a_finished_run_takes_the_next_request(pc):
    run, brain = _start(_type("a"))
    _over(run)
    run.say("now do the same for Meera")
    _over(run)
    assert "now do the same for Meera" in brain.goals[-1] and "fill in the form" in brain.goals[-1]


def test_esc_twice_stops_it(pc, monkeypatch):
    looks = iter([False, True, False, True])

    def pressed():  # by looks, not by the clock, so a slow machine cannot miss a press
        own_thread = threading.current_thread().name.startswith("live-")
        return False if own_thread else next(looks, False)  # the job itself is waiting for the model

    monkeypatch.setattr(remote_desktop._UserInterruptMonitor, "_is_esc_down", staticmethod(pressed))
    gate = threading.Event()
    run, _ = _start(lambda _g: gate.wait(30) or _type("a"))
    _wait(lambda: run._stop)
    gate.set()
    assert _over(run).status == "stopped"
    assert not pc.did


@pytest.mark.parametrize(
    ("words", "spoken", "meant"),
    [
        ("Stop!", True, "stop"), ("hold on", True, "pause"), ("Thank you.", True, "nothing"),
        ("Hey Orvima, use the blue one", True, "say"), ("orvima go on", True, "go"), ("yes", False, "yes"),
        ("stop at the second page", False, "say"), ("no, use Monday", False, "say"), ("don\u2019t", False, "no"),
        ("", False, "nothing"),
    ],
)
def test_what_words_mean(words, spoken, meant):
    assert live.understand(words, spoken=spoken)[0] == meant


def test_the_log_never_repeats_what_was_typed(pc):
    run, _ = _start(_type("hunter2"))
    assert "hunter2" not in json.dumps(_over(run).public())


def test_a_broken_microphone_says_so(pc):
    run = SimpleNamespace(_busy=True, said=[])
    run._add = lambda _who, text: run.said.append(text)
    live.listen(run, hear=lambda: {"ok": False, "error": "no device"})
    assert "no device" in run.said[0]


def test_further_steps_are_read_up_to_the_first_bad_one():
    allowed = {"desktop_type", "desktop_click"}
    good = {"tool": "desktop_type", "args": {"text": "b"}}
    raw = json.dumps({**good, "then": [good, {"tool": "rm", "args": {}}, good]})
    assert LLMPlanner._parse(raw, allowed_tools=allowed)["then"] == [good]
    assert "then" not in LLMPlanner._parse(json.dumps({**good, "then": "x"}), allowed_tools=allowed)
    gemini = LLMPlanner.__new__(LLMPlanner)
    gemini._model = "gemini-x"
    both = gemini._in_pixels({**_click("a", 500, 500), "then": [_click("b", 1000, 0)]}, (1280, 720))
    assert (both["args"]["x"], both["then"][0]["args"]["x"]) == (640, 1280)


def test_over_http(pc, monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    monkeypatch.setattr(live, "_RUNS", {})
    real = live.start
    monkeypatch.setattr(
        live, "start", lambda goal, gate: real(goal, planner=lambda _s: Brain(_click("Send")), gate=make_gate())
    )
    client = TestClient(create_app())
    run = client.post("/api/live", json={"text": "send it"}).json()["run"]
    _wait(lambda: live.find(run["id"]).status == "needs_ok")
    assert client.post(f"/api/live/{run['id']}/say", json={"text": "yes"}).status_code == 200
    _wait(lambda: client.get(f"/api/live/{run['id']}").json()["run"]["status"] == "done")
    assert client.post(f"/api/live/{run['id']}/explode").status_code == 422
    assert client.get("/api/live/none").status_code == 404


def _picture(mark=None):
    image = Image.new("L", (400, 300), 255)
    if mark:
        image.paste(0, mark)
    out = io.BytesIO()
    image.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def _early(pc, monkeypatch, *answers, after=None, says=None):
    """A run whose steps come from the small model, and whose pictures are judged by the other."""
    names = [Control(f"box {i}", "button", (i * 50, 0, i * 50 + 40, 20)) for i in range(remote_desktop.ENOUGH_NAMES)]
    monkeypatch.setattr(remote_desktop.controls, "on_screen", lambda _w: names)
    look = remote_desktop.desktop_snapshot
    monkeypatch.setattr(remote_desktop, "desktop_snapshot", lambda *a, **k: {**look(), "controls": names})
    pc.picture = _picture()

    def small(_goal, _history, _seen):
        if not pc.did:
            return _type("a", then=[_type("b")])
        if after:
            after()
        return says

    run = live.LiveRun("fill in the form", planner=lambda _s: brain, gate=make_gate())
    brain = Brain(*answers)
    run.quick = SimpleNamespace(ready=True, decide=small)
    return _over(run.start()), brain


@pytest.mark.parametrize("says", [{"done": True, "summary": "small says done"}, None])
def test_the_picture_is_judged_while_the_small_model_still_thinks(pc, monkeypatch, says):
    run, brain = _early(pc, monkeypatch, {"done": True, "summary": "seen"}, says=says)
    assert (run.status, run.note) == ("done", "seen")
    assert pc.did == [("type", "a"), ("type", "b")] and len(brain.goals) == 1


def test_an_early_yes_does_not_count_when_the_screen_changed_since(pc, monkeypatch):
    def error_shows():
        pc.picture = _picture((50, 50, 200, 90))

    run, brain = _early(
        pc, monkeypatch, {"done": True, "summary": "too early"}, {"done": True, "summary": "looked again"},
        after=error_shows,
    )
    assert run.note == "looked again" and len(brain.goals) == 2


def test_an_early_answer_that_wants_more_steps_is_never_acted_on(pc, monkeypatch):
    run, _brain = _early(pc, monkeypatch, _type("stale"), {"done": True, "summary": "looked again"})
    assert run.note == "looked again" and ("type", "stale") not in pc.did


def test_a_blinking_cursor_is_not_a_change():
    now = {"screenshot_b64": _picture((10, 10, 12, 30))}
    assert remote_desktop._same_picture({"screenshot_b64": _picture()}, now)
    assert not remote_desktop._same_picture({"screenshot_b64": _picture()}, {"screenshot_b64": ""})


def test_a_job_leaves_notes_of_who_got_which_step_right(pc, monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_WORK_DB", str(tmp_path / "work.sqlite3"))
    monkeypatch.delenv("ORVIMA_WORK_RECORD", raising=False)
    monkeypatch.setattr(front_window, "app_of", lambda _w: "leaveform")
    brain = Brain(
        {**_click("Name"), "then": [_type("Asha")]},
        {"tool": "desktop_click", "args": {"name": "No such thing"}},
    )
    brain.used = ["Google m"]
    run = live.LiveRun("fill in the form", planner=lambda _stopped: brain, gate=make_gate()).start()
    assert _over(run).status == "done"
    with sqlite3.connect(tmp_path / "work.sqlite3") as db:
        rows = db.execute("SELECT app, step, name, brain, fits FROM notes ORDER BY rowid").fetchall()
    assert [r[1:] for r in rows] == [
        ("click", "", "Google m", 1), ("type", "", "Google m", 1), ("click", "", "Google m", 0)]
    assert {r[0] for r in rows} == {"leaveform"}


@pytest.fixture
def own(pc, monkeypatch):
    """Orvima's own cursor and hand, as notes of what they were asked."""
    own = SimpleNamespace(shown=[], quiet=True)
    names = [Control(n, "button", (i * 100, 0, i * 100 + 80, 40)) for i, n in enumerate(["Save", *"abcdefghijkl"])]
    look = remote_desktop.desktop_snapshot
    monkeypatch.setattr(remote_desktop, "desktop_snapshot", lambda *a, **k: {**look(), "controls": names})
    monkeypatch.setattr(remote_desktop.controls, "on_screen", lambda _w: names)
    monkeypatch.setattr(own_cursor, "wanted", lambda: True)
    monkeypatch.setattr(own_cursor, "go", lambda _x, _y, words: own.shown.append(words))
    monkeypatch.setattr(own_cursor, "says", own.shown.append)
    for name in ("pressed", "leave"):
        monkeypatch.setattr(own_cursor, name, lambda *_: None)

    def desktop_click(x=0, y=0, target_label="", peer_id=""):
        now = hand._NOW.get()
        now.pressed = own.quiet and bool(now.label)
        pc.did.append(("quiet" if now.pressed else "mouse", target_label))
        pc.cursor = pc.cursor if now.pressed else (x, y)
        pc.tick += 1
        return {"ok": True}

    others = [t for t in remote_desktop.REMOTE_TOOLS if t.__name__ != "desktop_click"]
    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (*others, desktop_click))
    return own


def test_its_own_cursor_says_the_step_and_never_what_is_typed(pc, own):
    run, _ = _start(_click("Save"), _type("my secret"))
    assert _over(run).status == "done"
    assert own.shown == ["Pressing Save", "Typing"]
    assert pc.did == [("quiet", "Save"), ("type", "my secret")]


def test_the_mouse_is_the_users_while_buttons_are_pressed_without_it(pc, own):
    def they_move(_goal):
        pc.cursor, pc.tick = (900, 600), pc.tick + 1
        return _type("x")

    run, _ = _start(_click("Save"), they_move)
    assert _over(run).status == "done"


def test_the_same_button_twice_leaves_the_mouse_alone(pc, own, monkeypatch):
    """The two 4s of 44, in one plan and in the next one, while the display goes on."""
    def goes_on(*_):
        pc.picture = _picture((50, 200, 100 + 40 * len(pc.did), 260))

    goes_on()
    monkeypatch.setattr(own_cursor, "pressed", goes_on)
    run, _ = _start({**_click("a", 105), "then": [_click("a", 105), _click("b", 205)]}, _click("b", 205))
    assert _over(run).status == "done"
    assert pc.did == [("quiet", "a"), ("quiet", "a"), ("quiet", "b"), ("quiet", "b")]


def test_a_press_that_did_nothing_is_done_with_the_mouse(pc, own):
    pc.picture = _picture()  # it never changes
    run, _ = _start(_click("Save"), _type("x"), _click("Save"))
    _over(run)
    assert [d for d in pc.did if d[1] == "Save"] == [("quiet", "Save"), ("mouse", "Save")]


def test_it_stops_when_the_user_goes_to_another_window(pc, own, monkeypatch):
    theirs = front_window.Window(3, 30, "Their notes")
    monkeypatch.setattr(front_window, "_windows", lambda: {1: APP, 3: theirs})

    def they_leave(_goal):
        pc.front, pc.tick = theirs, pc.tick + 1
        return _type("x")

    run, _ = _start(_click("Save"), they_leave)
    _wait(lambda: run.status == "paused")
    assert "another window" in run.note and ("type", "x") not in pc.did and pc.front == theirs
    run.stop()


@pytest.mark.parametrize(("then", "filled"), [
    ([_click("Pin"), _type("12"), _click("Save"), _type("x")], [("Pin", "12")]),
    ([_click("Save"), _type("x")], []),  # nothing is pressed in a window that is not looked at
    ([_click("Pin"), _type("12", submit=True)], []),
])
def test_boxes_that_were_next_are_filled_behind_the_window_they_went_to(pc, own, monkeypatch, then, filled):
    theirs, put = front_window.Window(3, 30, "Their notes"), []
    monkeypatch.setattr(front_window, "_windows", lambda: {1: APP, 3: theirs})
    names = [remote_desktop.controls.Control(name, kind, (i * 50, 0, i * 50 + 40, 20)) for i, (name, kind) in
             enumerate([("City", "text box"), ("Pin", "text box"), ("Save", "button")])]
    look = remote_desktop.desktop_snapshot
    monkeypatch.setattr(remote_desktop, "desktop_snapshot", lambda *_a, **_k: {**look(), "controls": names})
    monkeypatch.setattr(remote_desktop.controls, "on_screen", lambda _w: names)
    monkeypatch.setattr(remote_desktop.fill, "behind", lambda handle, box, text: put.append((box.name, text)) or True)

    def desktop_type(text="", submit=False, peer_id=""):
        pc.did.append(("type", text))
        pc.front, pc.tick = theirs, pc.tick + 1
        return {"ok": True}

    others = [t for t in remote_desktop.REMOTE_TOOLS if t.__name__ != "desktop_type"]
    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (*others, desktop_type))
    for step in then:
        if step["tool"] == "desktop_click":
            step["args"] = {"target_label": step["args"]["target_label"]}
    run, _ = _start({"tool": "desktop_click", "args": {"target_label": "City"}, "then": [_type("Pune"), *then]})
    _wait(lambda: run.status == "paused")
    assert put == filled and pc.did == [("quiet", "City"), ("type", "Pune")] and pc.front == theirs
    assert ("filled in 1 more" in run.note) is bool(filled) and "another window" in run.note
    run.stop()


def test_a_click_while_it_types_stops_it_and_moving_the_mouse_does_not(pc, own, monkeypatch):
    clicks = [False]
    monkeypatch.setattr(remote_desktop._UserInterruptMonitor, "_buttons_down", staticmethod(lambda: clicks[0]))

    def desktop_type(text="", peer_id=""):
        pc.cursor, clicks[0] = (700, 500), text == "two"
        stopped, clicks[0] = remote_desktop.STEPPED_IN.get()(), False
        pc.did.append(("type", "" if stopped else text))
        return {"ok": not stopped}

    others = [t for t in remote_desktop.REMOTE_TOOLS if t.__name__ != "desktop_type"]
    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (*others, desktop_type))
    run, _ = _start(_type("one"), _type("two"))
    _wait(lambda: run.status == "paused")
    assert pc.did == [("type", "one"), ("type", "")]
    run.stop()


def _opening(pc, monkeypatch, window, **says):
    """Opening anything brings this window to the front."""
    def desktop_open(target="", peer_id=""):
        pc.did.append(("open", target))
        pc.front, pc.tick = window or pc.front, pc.tick + 1
        return {"ok": True, **says}

    others = [t for t in remote_desktop.REMOTE_TOOLS if t.__name__ != "desktop_open"]
    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (desktop_open, *others))


@pytest.mark.parametrize(("goal", "title", "opens"), [
    ("Open Calculator and work out 2 and 3", "Their mail", True),
    ("Open Calculator and work out 2 and 3", "Calculator", False),  # it is in front already
    ("fill in the form", "Their mail", False),
])
def test_an_app_the_goal_opens_is_opened_before_any_ai_sees_the_users_window(pc, monkeypatch, goal, title, opens):
    pc.front = front_window.Window(1, 1, title)
    _opening(pc, monkeypatch, front_window.Window(5, 5, "Calculator"))
    brain = Brain(_type("2"))
    run = live.LiveRun(goal, planner=lambda _stopped: brain, gate=make_gate()).start()
    assert _over(run).status == "done"
    assert pc.did == [*([("open", "calculator")] if opens else []), ("type", "2")]


def test_an_app_opened_while_they_spoke_is_not_opened_again(pc):
    run = live.LiveRun("Open Calculator and add", planner=lambda _s: Brain(_type("2")), gate=make_gate(),
                       opened="calculator").start()
    assert _over(run).status == "done" and pc.did == [("type", "2")]


@pytest.fixture
def mail(pc, monkeypatch):
    """The user's mail is in front, and `looks` is whether the brain was shown it each time."""
    pc.front = front_window.Window(2, 20, "Inbox - My mail")
    pc.shown, look = [], remote_desktop.desktop_snapshot

    def see(*_a, **_k):
        alone = remote_desktop.LEFT_ALONE.get()
        hidden = alone is not None and alone.handle == pc.front.handle
        pc.shown.append((pc.front.title, not hidden))
        return {**look(), **({"screen_text": "Nothing is shown: it is the user's own."} if hidden else {})}

    monkeypatch.setattr(remote_desktop, "desktop_snapshot", see)
    monkeypatch.setattr(remote_desktop.controls, "on_screen", lambda _front: [])
    return pc


def _job(goal, *steps):
    brain = Brain(*steps)
    return live.LiveRun(goal, planner=lambda _stopped: brain, gate=make_gate()).start()


def test_nothing_is_done_in_the_users_window_when_the_job_is_not_about_it(mail, monkeypatch):
    _opening(mail, monkeypatch, APP)
    run = _job("order a pizza", _click("Archive"), {"tool": "desktop_open", "args": {"target": "https://shop.example"}},
               _type("pizza"))
    assert _over(run).status == "done"
    assert mail.did == [("open", "https://shop.example"), ("type", "pizza")], "and never Archive"
    assert all(not seen for title, seen in mail.shown if "mail" in title)


def test_a_job_about_that_window_works_in_it_as_before(mail):
    run = _job("type hello", _type("hello"))
    assert _over(run).status == "done" and mail.did == [("type", "hello")] and mail.shown[0][1]


@pytest.mark.parametrize(("answer", "worked"), [("go on", True), ("in this window please", True), ("stop", False)])
def test_the_user_is_asked_when_it_wants_to_work_there_all_the_same(mail, answer, worked):
    run = _job("order a pizza", *[_click("Archive")] * 3, _type("pizza"))
    _wait(lambda: run.status == "paused")
    assert "does not mention it" in run.note and "My mail" in run.note and mail.did == []
    run.say(answer)
    _over(run)
    assert mail.did == ([("type", "pizza")] if worked else [])


def test_other_words_do_not_let_it_in(mail):
    run = _job("order a pizza", *[_click("Archive")] * 4)
    _wait(lambda: run.status == "paused")
    run.say("make it a large one")
    _over(run)
    assert mail.did == []


def test_a_page_that_opens_in_that_same_window_is_part_of_the_job(mail, monkeypatch):
    _opening(mail, monkeypatch, None, window_in_front="Shop - My mail")
    run = _job("order a pizza", {"tool": "desktop_open", "args": {"target": "https://shop.example"}}, _type("pizza"))
    assert _over(run).status == "done" and mail.did[-1] == ("type", "pizza")
