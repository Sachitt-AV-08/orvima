"""A job counts as done without a picture only when code can account for all of it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from orvima import proof
from orvima import remote_desktop as rd
from orvima.controls import Control
from orvima.local_brain import SETTLES

BOX = (0, 0, 9, 9)


def click(name, ok=True):
    return {"tool": "desktop_click", "args": {"target_label": name}, "result": {"ok": ok}}


def write(text, **more):
    return {"tool": "desktop_type", "args": {"text": text, **more}, "result": {"ok": True}}


def form(name="", city="", phone="", news="off"):
    boxes = [Control(n, "text box", BOX, state=v) for n, v in (("Name", name), ("City", city), ("Phone", phone))]
    return [*boxes, Control("News", "checkbox", BOX, state=news), Control("Save", "button", BOX)]


def pad(text=""):
    return [Control("Editor", "text box", BOX, state=text), Control("Edit", "menu item", BOX)]


PUNE = [click("City"), write("Pune")]


def marks(steps, before, after, words=()):
    return proof.left_its_marks(steps, before, after, list(words), SETTLES)


def test_steps_that_can_be_read_back_are_proven():
    assert marks(PUNE, form(), form(city="Pune"))
    assert marks([click("News")], form(), form(news="on"))
    dated = [click("Editor"), write("Hi"), click("Edit"), click("Time/Date")]
    assert marks(dated, pad(), pad("Hi 21:19"))


@pytest.mark.parametrize(("steps", "after", "words"), [
    (PUNE, form(name="Pune"), ()),  # another box
    (PUNE, form(city="PunePune"), ()),  # twice
    (PUNE, form(city="Pun"), ()),  # cut off
    (PUNE, form(city="Pune", phone="1"), ()),  # something else changed too
    (PUNE, form(city="Pune"), ("City is not valid",)),  # the window complains
    (PUNE, [*form(city="Pune"), Control("Retry", "button", BOX)], ()),  # something came up
    ([click("City"), write("Pune", submit=True)], form(city="Pune"), ()),  # Enter may have sent it
    ([*PUNE, click("Save")], form(city="Pune"), ()),  # saving shows elsewhere
    ([click("City", ok=False), *PUNE], form(city="Pune"), ()),
    ([click("News")], form(), ()),  # the switch did not move
    ([click("News"), click("News")], form(news="on"), ()),
    ([{"tool": "desktop_hotkey", "args": {}, "result": {"ok": True}}], form(), ()),
    ([], form(), ()),
])
def test_anything_out_of_place_is_left_to_the_picture(steps, after, words):
    assert not marks(steps, form(), after, words)


def test_a_menu_item_that_changed_nothing_is_not_proven():
    assert not marks([click("Edit"), click("Time/Date")], pad("x"), pad("x"))


@pytest.mark.parametrize("goal", [
    "set the city to Pune", "City is Pune.", 'put "Pune" in city, do not save', "Please enter Pune as my city",
])
def test_a_plain_goal_is_accounted_for(goal):
    assert proof.nothing_left_out(goal, PUNE, form())


@pytest.mark.parametrize("goal", [
    "set the city to Pune and save", "city Pune, phone 12", "city Pune and name Asha", "book a table in city Pune",
    "city Pune in capital letters", "city Pune, then the rest", "city Pune twice", "turn on News, city Pune",
    "put the Pune in city", "put it in city",
])
def test_a_goal_that_wants_anything_more_is_not(goal):
    assert not proof.nothing_left_out(goal, PUNE, form())


def test_words_that_point_at_something_are_not_the_text():
    typed = [click("Name"), write("my name")]
    assert not proof.nothing_left_out("type my name in Name", typed, form())
    assert proof.nothing_left_out('type "my name" in Name', typed, form())


def test_old_content_is_only_added_to_when_asked():
    typed = [click("Editor"), write("eggs")]
    assert not proof.nothing_left_out("write eggs in editor", typed, pad("milk "))
    assert proof.nothing_left_out("add eggs at the end", typed, pad("milk "))


def test_swapped_boxes_and_switches_turned_the_wrong_way_are_caught():
    swapped = [click("Name"), write("Pune"), click("City"), write("Asha")]
    assert not proof.nothing_left_out("name Asha and city Pune", swapped, form())
    assert proof.nothing_left_out("turn off News", [click("News")], form(news="on"))
    assert not proof.nothing_left_out("turn off News", [click("News")], form(news="off"))


def test_both_keys_are_needed_and_the_window_must_be_the_same(monkeypatch):
    monkeypatch.setattr(rd.controls, "words", lambda _h: ["City"])
    window, other = SimpleNamespace(handle=1, title="Form"), SimpleNamespace(handle=2, title="Oops")
    began = rd._Proof({"controls": form()}, window)
    now, asked = {"controls": form(city="Pune")}, []

    def small(says):
        return SimpleNamespace(finished=lambda *a: asked.append(a) or says)

    assert began.holds(small(True), "set the city to Pune", PUNE, [], now, window)
    assert not began.holds(small(False), "set the city to Pune", PUNE, [], now, window)
    assert len(asked) == 2
    assert not began.holds(small(True), "set the city to Pune", PUNE, [], now, other)
    assert not began.holds(small(True), "set the city to Pune and save", PUNE, [], now, window)
    assert len(asked) == 2  # the model is not asked when the rules say no
    monkeypatch.setattr(rd.controls, "words", lambda _h: None)
    assert not began.holds(small(True), "set the city to Pune", PUNE, [], now, window)


def test_what_a_box_holds_is_never_in_what_the_online_brain_is_told():
    seen = [Control("Name", "text box", BOX, state="private words")]
    assert "private" not in str(rd._brain_view({"controls": seen}))


def keys(what):
    return {"tool": "desktop_hotkey", "args": {"keys": what}, "result": {"ok": True}}


def test_replacing_and_adding_are_told_apart():
    over = [click("City"), keys("ctrl+a"), write("Pune")]
    assert marks(over, form(city="Delhi"), form(city="Pune"))
    assert not marks(over, form(city="Delhi"), form(city="DelhiPune"))
    assert proof.nothing_left_out("change the city from Delhi to Pune", over, form(city="Delhi"))
    assert not proof.nothing_left_out("write Pune in city", over, form(city="Delhi"))  # it wiped something
    after = [click("City"), keys("ctrl+end"), write(" North")]
    assert marks(after, form(city="Pune"), form(city="Pune North"))
    assert not marks([click("City"), keys("ctrl+a")], form(city="Pune"), form(city="Pune"))
    assert not marks([click("City"), keys("delete"), write("x")], form(), form(city="x"))


def test_a_choice_from_a_list_is_read_back():
    def meal(now):
        return [*form(), Control("Meal", "list box", BOX, state=now)]

    chose = [click("Meal"), click("Veg")]
    assert marks(chose, meal("None"), meal("Veg"))
    assert not marks(chose, meal("None"), meal("Fish"))
    assert not marks([click("Meal")], meal("None"), meal("None"))
    assert proof.nothing_left_out("choose Veg for the meal", chose, meal("None"))
    assert not proof.nothing_left_out("choose the cheapest meal", chose, meal("None"))


def test_a_switch_nobody_touched_must_not_have_moved():
    assert not marks(PUNE, form(), form(city="Pune", news="on"))
