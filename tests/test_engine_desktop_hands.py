"""The hands for this PC, on a made-up PC: no window is opened and nothing is pressed."""

from __future__ import annotations

import contextlib
import functools

import pytest

from orvima import controls, front_window, hand, own_cursor
from orvima import remote_desktop as pc
from orvima.controls import Control
from orvima.engine.contract import Meaning, Step
from orvima.engine.desktop_hands import DesktopHands
from orvima.front_window import Window

FORM, MAIL = Window(1, 10, "Address form"), Window(2, 20, "My mail")
GOAL = "In the address form write Asha in Name and Pune in City"


class MadeUpPc:
    def __init__(self) -> None:
        self.front, self.did, self.back = FORM, [], True
        self.held = {"Name": "", "City": ""}
        self.focus, self.words = "", ["Name", "City"]
        self.scale = 2.0

    def controls(self, window: Window | None) -> list[Control]:
        if window is None or window.handle != FORM.handle:
            return [Control("Send", "button", (0, 0, 20, 20))]
        rows = [Control(n, "text box", (100, 100 * i, 200, 100 * i + 40), (), v)
                for i, (n, v) in enumerate(self.held.items(), 1)]
        return [*rows, Control("Close", "button", (300, 0, 320, 20)), Control("Minimize", "button", (260, 0, 280, 20))]

    def snapshot(self) -> dict:
        return {"ok": True, "controls": self.controls(self.front), "scale_x": self.scale, "scale_y": self.scale,
                "screen_text": "ready", "screenshot_b64": "", "device": "local:desktop"}

    def click(self, x=None, y=None, target_label="", **_) -> dict:
        self.did.append(("click", x, y, target_label))
        self.focus = target_label
        return {"ok": True}

    def type(self, text, **_) -> dict:
        self.did.append(("type", text))
        self.held[self.focus] = self.held.get(self.focus, "") + text
        return {"ok": True}

    def open(self, target="", **_) -> dict:
        self.did.append(("open", target))
        self.front = FORM
        return {"ok": True, "window_in_front": True}

    def go_back(self, wanted) -> bool:
        if self.back:
            self.front = wanted
        return self.back


def _tool(name, does):
    @functools.wraps(does)
    def run(*args, **options):
        return does(*args, **options)
    run.__name__ = f"desktop_{name}"
    return run


@pytest.fixture
def made_up(monkeypatch):
    it = MadeUpPc()
    monkeypatch.setattr(front_window, "front_window", lambda: it.front)
    monkeypatch.setattr(front_window, "_windows", lambda: {w.handle: w for w in (FORM, MAIL)})
    monkeypatch.setattr(front_window, "app_of", lambda w: {1: "form", 2: "mail"}[w.handle])
    monkeypatch.setattr(front_window, "go_back_to", it.go_back)
    monkeypatch.setattr(controls, "on_screen", it.controls)
    monkeypatch.setattr(controls, "words", lambda handle: list(it.words))
    monkeypatch.setattr(pc, "desktop_snapshot", it.snapshot)
    monkeypatch.setattr(pc, "REMOTE_TOOLS", tuple(map(_tool, ("click", "type", "open", "hotkey"), (
        it.click, it.type, it.open, lambda keys="": {"ok": True}))))
    monkeypatch.setattr(own_cursor, "wanted", lambda: False)
    return it


def _fill(hands: DesktopHands, rows=(("Name", "Asha"), ("City", "Pune"))):
    first, done = hands.look(), []
    for name, text in rows:
        for step in (Step("desktop_click", {"name": name}), Step("desktop_type", {"text": text})):
            meaning = hands.meaning(step, hands.look())
            assert hands.do(step)["ok"]
            done.append((step, meaning))
    return first, done, hands.look()


def test_a_name_becomes_a_place_in_real_pixels(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        assert hands.do(Step("desktop_click", {"name": "City"}))["ok"]
    assert made_up.did == [("click", 150, 220, "City")]


def test_the_gate_is_told_what_windows_calls_it_not_what_the_ai_says(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        seen = hands.judged(Step("desktop_click", {"x": 155, "y": 5, "target_label": "OK", "user_requested": True}))
    assert seen["target_label"] == "Close"
    assert "user_requested" not in seen


def test_nothing_is_done_in_a_window_the_job_is_not_about(made_up):
    made_up.front = MAIL
    with DesktopHands(GOAL) as hands:
        hands.look()
        for step in (Step("desktop_click", {"name": "Send"}), Step("desktop_type", {"text": "x"}),
                     Step("desktop_hotkey", {"keys": "enter"})):
            assert hands.do(step)["ok"] is False
        assert made_up.did == []
        assert hands.do(Step("desktop_open", {"target": "form"}))["ok"]
        hands.look()
        assert hands.do(Step("desktop_click", {"name": "Name"}))["ok"]


def test_nothing_is_done_when_another_window_came_to_the_front(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        made_up.front = MAIL
        assert hands.do(Step("desktop_type", {"text": "Asha"}))["ok"] is False
        made_up.front = None
        assert hands.do(Step("desktop_type", {"text": "Asha"}))["ok"] is False
    assert made_up.did == []


def test_after_a_yes_its_window_comes_back_or_the_job_ends(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        step = Step("desktop_click", {"name": "Name"})
        first = hands.judged(step)
        made_up.front = MAIL  # the page the yes was said on
        assert hands.judged(step) == first
        assert made_up.front == FORM
        made_up.front, made_up.back = MAIL, False
        with pytest.raises(RuntimeError):
            hands.judged(step)
        with pytest.raises(RuntimeError):
            hands.look()


def test_nothing_before_the_first_look(made_up):
    with DesktopHands(GOAL) as hands:
        assert hands.do(Step("desktop_type", {"text": "Asha"}))["ok"] is False
    assert made_up.did == []


def test_the_users_window_is_not_shut_unasked(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        assert hands.do(Step("desktop_click", {"name": "Close"}))["ok"] is False
    with DesktopHands("close the address form") as hands:
        hands.look()
        assert hands.do(Step("desktop_click", {"name": "Close"}))["ok"]


def test_only_its_own_tools(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        assert hands.do(Step("run_remote_node", {}))["ok"] is False
        assert hands.do(Step("desktop_click", {"name": "Nowhere"}))["ok"] is False
    assert made_up.did == []


def test_what_a_step_means_and_back_again(made_up):
    with DesktopHands(GOAL) as hands:
        view = hands.look()
        press = Meaning("press", "Name", part="text box")
        write = Meaning("write", "Name", "Asha", "text box")
        assert hands.meaning(Step("desktop_click", {"name": "Name"}), view) == press
        assert hands.aim(write, view) is None  # nothing has the keyboard yet
        hands.do(hands.aim(press, view))
        assert hands.meaning(Step("desktop_type", {"text": "Asha"}), view) == write
        assert hands.aim(write, view) == Step("desktop_type", {"text": "Asha"})
        assert hands.aim(Meaning("write", "City", "Pune", "text box"), view) is None
        assert hands.aim(Meaning("press", "Name", part="button"), view) is None
        assert hands.meaning(Step("desktop_type", {"text": "a", "submit": True}), view).kind == "other"
        assert hands.meaning(Step("desktop_click", {"name": "Name", "button": "right"}), view).kind == "other"


def test_a_filled_form_is_proved_by_two_keys(made_up):
    asked = []
    with DesktopHands(GOAL, sure=lambda goal, changes: asked.append(changes) or True) as hands:
        first, done, last = _fill(hands)
        assert hands.missing(done, last) == ""
        assert hands.proved(done, first, last)
        assert asked
    for sure in (None, lambda goal, changes: False):
        made_up.held = {"Name": "", "City": ""}
        with DesktopHands(GOAL, sure=sure) as hands:
            first, done, last = _fill(hands)
            assert not hands.proved(done, first, last)


def test_a_box_that_lost_its_text_is_missing_and_not_proved(made_up):
    with DesktopHands(GOAL, sure=lambda *_: True) as hands:
        first, done, _ = _fill(hands)
        made_up.held["City"] = ""
        last = hands.look()
        assert hands.missing(done, last) == "City"
        assert not hands.proved(done, first, last)


def test_an_error_that_came_up_is_not_proved(made_up):
    with DesktopHands(GOAL, sure=lambda *_: True) as hands:
        first, done, last = _fill(hands)
        made_up.words = [*made_up.words, "City is not valid"]
        assert not hands.proved(done, first, last)


def test_what_a_box_holds_is_not_shown_to_the_ai(made_up):
    made_up.held["Name"] = "Secret Person"
    with DesktopHands(GOAL) as hands:
        assert "Secret Person" not in str(hands.look().shown)


def test_the_second_press_of_the_same_name_uses_the_mouse(made_up, monkeypatch):
    used = []

    @contextlib.contextmanager
    def using(label):
        used.append(label)
        own = hand.Hand(label)
        own.pressed = bool(label)
        yield own

    monkeypatch.setattr(own_cursor, "wanted", lambda: True)
    monkeypatch.setattr(hand, "using", using)
    for same, then in ((True, ""), (False, "Name")):  # it changed nothing, or the 4 of 44 on a calculator
        monkeypatch.setattr(pc, "_same_picture", lambda *_a, same=same: same)
        used.clear()
        with DesktopHands(GOAL) as hands:
            hands.look()
            hands.do(Step("desktop_click", {"name": "Name"}))
            hands.do(Step("desktop_click", {"name": "Name"}))
        assert used == ["Name", then]


def test_what_one_job_leaves_alone_does_not_count_for_the_next(made_up):
    made_up.front = MAIL
    with DesktopHands(GOAL) as hands:
        hands.look()
        assert pc.LEFT_ALONE.get() == MAIL
    assert pc.LEFT_ALONE.get() is None


def test_nothing_is_pressed_on_orvimas_own_approval_page(made_up, monkeypatch):
    with DesktopHands(GOAL) as hands:
        hands.look()
        monkeypatch.setattr(front_window, "approval_page_in_front", lambda: True)
        assert hands.do(Step("desktop_click", {"name": "Name"}))["ok"] is False
    assert made_up.did == []


def test_a_look_during_which_the_window_changed_does_not_count(made_up, monkeypatch):
    def changes_meanwhile():
        seen = made_up.snapshot()
        made_up.front = MAIL
        return seen

    with DesktopHands(GOAL) as hands:
        monkeypatch.setattr(pc, "desktop_snapshot", changes_meanwhile)
        with pytest.raises(RuntimeError):
            hands.look()


def test_another_page_in_the_same_window_is_not_proved(made_up):
    with DesktopHands(GOAL, sure=lambda *_: True) as hands:
        first, done, _ = _fill(hands)
        made_up.front = FORM._replace(title="Address form, page 2")
        assert not hands.proved(done, first, hands.look())


def test_a_window_the_user_went_to_is_not_pulled_away_from_them(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        assert hands.do(Step("desktop_click", {"name": "Name"}))["ok"]
        hands.look()
        made_up.front = MAIL
        hands.judged(Step("desktop_type", {"text": "Asha"}))
        assert made_up.front == MAIL
        with pytest.raises(RuntimeError):
            hands.look()
        assert made_up.front == MAIL


def test_a_window_of_another_program_is_not_the_jobs_even_right_after_a_click(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        assert hands.do(Step("desktop_click", {"name": "Name"}))["ok"]
        made_up.front = Window(3, 30, "Chat with a friend")
        with pytest.raises(RuntimeError):
            hands.look()


def test_another_tab_of_the_same_window_gets_no_keys(made_up):
    with DesktopHands(GOAL) as hands:
        hands.look()
        made_up.front = FORM._replace(title="My bank")
        result = hands.do(Step("desktop_type", {"text": "Asha"}))
    assert result["ok"] is False and result["nothing_done"] is True
    assert made_up.did == []


def test_only_what_was_judged_is_pressed(made_up, monkeypatch):
    with DesktopHands(GOAL) as hands:
        hands.look()
        step = Step("desktop_click", {"x": 75, "y": 60})
        assert hands.judged(step)["target_label"] == "Name"
        monkeypatch.setattr(controls, "on_screen", lambda _: [Control("Delete all", "button", (100, 100, 200, 140))])
        assert hands.do(step)["nothing_done"] is True
    assert made_up.did == []


def test_the_ais_own_word_counts_only_in_an_app_windows_knows_no_names_of(made_up, monkeypatch):
    click = Step("desktop_click", {"x": 600, "y": 600, "target_label": "OK"})
    for enough, passed_on in ((1, False), (99, True)):
        monkeypatch.setattr(pc, "ENOUGH_NAMES", enough)
        with DesktopHands(GOAL) as hands:
            hands.look()
            assert ("target_label" in hands.judged(click)) is passed_on


def test_a_yes_does_not_count_when_the_picture_changed_since(made_up, monkeypatch):
    click = Step("desktop_click", {"x": 600, "y": 600})
    for moved in (False, True):
        monkeypatch.setattr(pc, "_screen_moved", lambda *_a, moved=moved: moved)
        with DesktopHands(GOAL) as hands:
            hands.look()
            asked = hands.judged(click)
            hands.look()
            assert (hands.judged(click) != asked) is moved


def test_after_tab_nobody_knows_which_box_has_the_keyboard(made_up, monkeypatch):
    monkeypatch.setattr(pc, "desktop_hotkey", lambda **_: {"ok": True})
    write = Meaning("write", "Name", "Asha", "text box")
    for keys, known in (("ctrl+a", True), (["Ctrl", "A"], True), ("tab", False), ("enter", False)):
        with DesktopHands(GOAL) as hands:
            hands.look()
            hands.do(Step("desktop_click", {"name": "Name"}))
            hands.do(Step("desktop_hotkey", {"keys": keys}))
            assert (hands.aim(write, hands.look()) is not None) is known
