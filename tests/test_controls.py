"""Clicking by the name Windows gives a button, instead of guessing where it is in a picture."""
from __future__ import annotations

import os
import threading
from types import SimpleNamespace

import pytest

from orvima import controls, front_window, window_only
from orvima import remote_desktop as rd
from orvima.controls import Control

SAVE = Control("&Save", "button", (200, 100, 300, 140))
DELETE = Control("Delete", "button", (320, 100, 420, 140))
ROW = Control("Asha, two new messages", "list item", (0, 200, 600, 260))
LINK = Control("Asha", "link", (20, 210, 80, 250))
SEEN = [SAVE, DELETE, ROW, LINK]


def test_a_name_finds_its_button_however_it_is_written():
    assert controls.find("save", SEEN)[0] is SAVE
    assert controls.find("Asha, two", SEEN)[0] is ROW
    assert controls.find("Save button", SEEN)[0] is SAVE
    assert controls.find('"Asha" link', SEEN)[0] is LINK


def test_two_with_one_name_are_never_guessed_between():
    twin = Control("Delete", "button", (320, 300, 420, 340))
    found, why = controls.find("Delete", [*SEEN, twin])
    assert found is None and "2 things" in why
    inside = Control("Delete", "link", (330, 105, 410, 135))
    assert controls.find("Delete", [*SEEN, inside])[0] is DELETE  # the link that fills the button


@pytest.mark.parametrize("name", ["", "Buy", "Sa"])
def test_a_name_that_is_not_there_is_not_clicked(name):
    assert controls.find(name, SEEN)[0] is None


def test_the_place_is_given_in_the_picture_and_the_name_comes_from_the_app():
    snap = {"controls": SEEN, "scale_x": 2.0, "scale_y": 2.0}
    args, why = rd._aim({"name": "Save", "target_label": "Cancel"}, snap)
    assert (args, why) == ({"x": 125, "y": 60, "target_label": "&Save"}, "")


def test_a_label_without_a_place_is_a_name():
    assert rd._aim({"target_label": "Save"}, {"controls": SEEN})[0] == {"x": 250, "y": 120, "target_label": "&Save"}


def test_a_wrong_label_cannot_hide_a_delete_button():
    args, _ = rd._aim({"x": 370, "y": 120, "target_label": "OK"}, {"controls": SEEN})
    assert args["target_label"] == "Delete"
    args, _ = rd._aim({"x": 900, "y": 900, "target_label": "the gear icon"}, {"controls": SEEN})
    assert args["target_label"] == "the gear icon"


def _run(monkeypatch, steps, *, gate=None, seen=SEEN, picture="", pictures=None, control=None):
    clicked, asked = [], []
    snap = {"ok": True, "controls": seen, "screen_text": "", "screenshot_b64": picture, "scale_x": 1.0, "scale_y": 1.0}
    monkeypatch.setattr(rd, "desktop_snapshot", lambda *_a, **_k: dict(snap))
    monkeypatch.setattr(front_window, "front_window", lambda: front_window.Window(1, 1, "Notes"))
    monkeypatch.setattr(rd, "peer_input", lambda _p, _a, at: clicked.append((at["x"], at["y"])) or {"ok": True})
    monkeypatch.setattr(rd._UserInterruptMonitor, "check_interrupted", lambda *_a, **_k: None)
    left = iter(steps)

    def decide(_goal, history, image_b64=None):
        asked.append([dict(h) for h in history])
        if pictures is not None:
            pictures.append(bool(image_b64))
        return next(left)

    done = rd.run_remote_brain_goal(
        "local:desktop", "tidy my notes", planner=SimpleNamespace(decide=decide), gate=gate, max_steps=5,
        control=control,
    )
    return clicked, asked, done


def test_the_loop_clicks_the_named_button_and_the_brain_was_shown_the_names(monkeypatch):
    clicked, asked, done = _run(
        monkeypatch, [{"tool": "desktop_click", "args": {"name": "Save"}}, {"done": True, "summary": "Saved."}],
    )
    assert clicked == [(250, 120)] and done["ok"]
    assert '"&Save" button' in asked[0][-1]["result"]["items"]


def _live_run(monkeypatch, on_screen):
    monkeypatch.setattr(controls, "on_screen", on_screen)
    monkeypatch.setattr(rd, "APPEAR_SECONDS", 0.05)
    monkeypatch.setattr(rd, "_screen_moved", lambda *_a: True)  # the menu is new, so the picture differs
    control = SimpleNamespace(
        stopped=False, home=None, stop=lambda: None, until_clear=lambda: False, whole_goal=lambda: "g",
        interrupted=lambda: False,
        did=lambda *_a, **_k: None, pause=lambda *_a: None,
    )
    monkeypatch.setattr(rd, "_types_into_own_window", lambda *_a: False)
    plan = {"tool": "desktop_click", "args": {"name": "Save"},
            "then": [{"tool": "desktop_click", "args": {"name": "Time/Date"}}]}
    return _run(monkeypatch, [plan, {"done": True}], control=control)[0]


def test_a_planned_click_finds_a_name_in_the_menu_that_just_opened(monkeypatch):
    item = Control("Time/Date", "menu item", (10, 40, 110, 60))
    assert _live_run(monkeypatch, lambda _front: [item, *SEEN]) == [(250, 120), (60, 50)]


def test_a_planned_click_is_dropped_when_its_menu_never_came(monkeypatch):
    assert _live_run(monkeypatch, lambda _front: SEEN) == [(250, 120)]


def test_a_missing_name_is_told_to_the_brain_and_nothing_is_pressed(monkeypatch):
    clicked, asked, _ = _run(monkeypatch, [{"tool": "desktop_click", "args": {"name": "Buy"}}, {"done": True}])
    assert clicked == [] and any("Buy" in str(h["result"].get("error")) for h in asked[1])


def test_the_check_is_asked_about_the_real_name(monkeypatch):
    judged = []

    def check(tool, args, **_):
        judged.append(args["target_label"])
        return SimpleNamespace(allowed=True)

    _run(
        monkeypatch, [{"tool": "desktop_click", "args": {"x": 370, "y": 120, "target_label": "OK"}}, {"done": True}],
        gate=SimpleNamespace(check=check),
    )
    assert judged == ["Delete"]


def test_a_name_alone_never_clicks_without_the_loop(monkeypatch):
    monkeypatch.setattr(rd, "peer_input", lambda *_a: pytest.fail("clicked"))
    assert rd.desktop_click(name="Save")["ok"] is False


def _stack(monkeypatch, *layers):
    names = {1: [SAVE, DELETE], 2: [Control("Delete all", "menu item", (180, 90, 310, 120))]}
    monkeypatch.setattr(controls, "read", lambda handle, **_: names.get(handle, []))
    monkeypatch.setattr(window_only, "layers", lambda _front: list(layers))
    monkeypatch.setattr(controls, "is_at", lambda _c: False)
    return controls.on_screen(front_window.Window(1, 1, "Notes"))


BASE = window_only.Layer((0, 0, 600, 400), True, 1)


def test_an_open_menu_is_read_and_what_it_covers_is_not(monkeypatch):
    seen = _stack(monkeypatch, BASE, window_only.Layer((170, 80, 315, 200), True, 2))
    assert [c.name for c in seen] == ["Delete all", "Delete"]


def test_a_click_in_a_menu_never_gets_the_name_of_what_is_behind_it(monkeypatch):
    big = Control("Text editor", "text box", (0, 0, 600, 400))
    monkeypatch.setattr(controls, "read", lambda at, menu_items=False: [big] if at == 1 and not menu_items else [])
    menu = window_only.Layer((20, 20, 200, 180), True, 2)
    monkeypatch.setattr(window_only, "layers", lambda _front: [BASE, menu])
    seen = controls.on_screen(front_window.Window(1, 1, "Notes"))
    assert controls.under((100, 100), seen) is None and controls.under((400, 300), seen).name == "Text editor"
    assert rd._aim({"x": 100, "y": 100, "target_label": "Erase"}, {"controls": seen})[0]["target_label"] == "Erase"


def test_menu_items_listed_under_the_window_are_kept_when_windows_finds_them_there(monkeypatch):
    item = Control("Time/Date", "menu item", (180, 90, 310, 120))
    behind = Control("View", "menu item", (180, 125, 310, 150))
    monkeypatch.setattr(
        controls, "read",
        lambda handle, menu_items=False: ([item, behind] if menu_items else [SAVE]) if handle == 1 else [],
    )
    monkeypatch.setattr(controls, "is_at", lambda c: c.name == "Time/Date")
    menu = window_only.Layer((170, 80, 315, 200), True, 2)
    monkeypatch.setattr(window_only, "layers", lambda _front: [BASE, menu])
    seen = controls.on_screen(front_window.Window(1, 1, "Notes"))
    assert [c.name for c in seen] == ["Time/Date"] and controls.under((200, 100), seen).name == "Time/Date"
    stranger = window_only.Layer((170, 80, 315, 200), False, 2)
    monkeypatch.setattr(window_only, "layers", lambda _front: [BASE, stranger])
    assert controls.on_screen(front_window.Window(1, 1, "Notes")) == []


def test_another_window_on_top_hides_names_but_a_shadow_does_not(monkeypatch):
    assert _stack(monkeypatch, BASE, window_only.Layer((0, 0, 600, 400), False, 9)) == []
    assert len(_stack(monkeypatch, BASE, window_only.Layer((0, 0, 600, 400), True, 0))) == 2


MANY = [*SEEN, *(Control(f"Page {i}", "tab", (i * 50, 0, i * 50 + 40, 20)) for i in range(4))]


def test_names_are_enough_to_click_but_not_to_say_it_is_done(monkeypatch):
    pictures = []
    clicked, asked, done = _run(
        monkeypatch,
        [{"tool": "desktop_click", "args": {"name": "Save"}}, {"done": True}, {"done": True, "summary": "Saved."}],
        seen=MANY, picture="aGk=", pictures=pictures,
    )
    assert clicked == [(250, 120)] and pictures == [False, False, True] and done["summary"] == "Saved."
    assert "No picture" in asked[0][-1]["result"]["screen_text"]


def test_a_brain_that_wants_to_see_gets_the_picture(monkeypatch):
    pictures = []
    _run(monkeypatch, [{"tool": "desktop_snapshot", "args": {}}, {"done": True}], seen=MANY, picture="aGk=",
         pictures=pictures)
    assert pictures == [False, True]


def test_saying_the_same_step_again_makes_it_look(monkeypatch):
    pictures = []
    again = {"tool": "desktop_click", "args": {"name": "Save"}}
    clicked, _, _ = _run(monkeypatch, [again, again, {"done": True}], seen=MANY, picture="aGk=", pictures=pictures)
    assert clicked == [(250, 120)] and pictures == [False, False, True]


def test_a_window_with_few_names_is_always_seen(monkeypatch):
    pictures = []
    _run(monkeypatch, [{"done": True}], picture="aGk=", pictures=pictures)
    assert pictures == [True]


@pytest.mark.skipif(os.name != "nt", reason="the list is kept by Windows")
def test_reading_works_from_any_thread_and_a_closed_window_gives_nothing():
    out = []
    threads = [threading.Thread(target=lambda: out.append(controls.read(0x7FFFFFF0))) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert out == [[], [], []]


class _Thing:
    """What Windows answers about one control."""

    def __init__(self, kind, **props):
        self.CachedControlType, self._props = kind, props

    def GetCachedPropertyValue(self, prop):  # noqa: N802
        return self._props.get({v: k for k, v in vars(controls).items() if isinstance(v, int)}[prop], False)


def test_a_writing_area_is_a_box_and_a_page_to_read_is_not():
    page = _Thing(controls._DOCUMENT, _CAN_FOCUS=True, _CAN_HOLD=True, _HOLDS="Dear Anu\r\nbye\r")
    assert controls._written(page) == "Dear Anu\nbye"
    assert controls._written(_Thing(controls._DOCUMENT, _CAN_FOCUS=True, _CAN_HOLD=True, _LOCKED=True)) is None
    assert controls._written(_Thing(controls._DOCUMENT)) is None


def test_a_password_and_a_link_never_give_what_they_hold():
    assert controls._state(_Thing(50004, _SECRET=True, _CAN_HOLD=True, _HOLDS="hush")) == "(hidden)"
    assert controls._state(_Thing(50005, _CAN_HOLD=True, _HOLDS="https://example.com")) == ""
    assert controls._state(_Thing(50004, _CAN_HOLD=True, _HOLDS="Pune")) == "Pune"
    assert controls._state(_Thing(50002, _CAN_SWITCH=True, _ON=1)) == "on"


def test_the_choices_of_an_open_list_are_offered_though_it_lies_on_top(monkeypatch):
    fish = Control("Fish", "list item", (10, 60, 40, 80))
    outside = Control("Elsewhere", "list item", (10, 400, 40, 420))
    meal = Control("Meal", "list box", (0, 20, 90, 40))

    def read(at, menu_items=False):
        return ([fish, outside] if menu_items else [meal]) if at == 1 else []

    layer = window_only.Layer
    monkeypatch.setattr(window_only, "layers", lambda _f: [
        layer((0, 0, 500, 500), True, 1), layer((0, 50, 90, 100), True, 2),
    ])
    monkeypatch.setattr(controls, "read", read)
    assert [c.name for c in controls.on_screen(object())] == ["Fish", "Meal"]
