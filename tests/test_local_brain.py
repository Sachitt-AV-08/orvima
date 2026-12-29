"""Steps from a small model on this computer are used only when they fit the screen."""
from __future__ import annotations

import json

import pytest

from orvima import local_brain as lb
from orvima.controls import Control

NAME = Control("Name", "text box", (0, 0, 100, 20))
CITY = Control("City", "text box", (0, 30, 100, 50))
BOTH = "name Asha, city Mysuru"
EDIT = Control("Edit", "menu item", (0, 60, 40, 80))
SEEN = [NAME, CITY, EDIT]


def click(name):
    return {"tool": "desktop_click", "args": {"name": name}}


def write(text):
    return {"tool": "desktop_type", "args": {"text": text}}


def test_a_good_batch_is_kept_whole():
    plan = {**click("Name"), "then": [write("Asha"), click("City"), write("Mysuru")]}
    assert lb.checked(plan, SEEN, False, BOTH) == plan


def test_typing_twice_into_one_box_is_cut_off():
    plan = {**click("Name"), "then": [write("Asha"), write("Mysuru")]}
    assert lb.checked(plan, SEEN, False, BOTH)["then"] == [write("Asha")]


def test_enter_is_pressed_only_when_the_goal_asks_for_it():
    sent = {"tool": "desktop_type", "args": {"text": "tea", "submit": True}}
    assert lb.checked(sent, SEEN, True, "write tea in the box") == write("tea")
    assert lb.checked(sent, SEEN, True, "find out what tea is and write it in the box") == write("tea")
    assert lb.checked(sent, SEEN, True, "write tea and press Enter") == sent
    box = Control("Search", "text box", (0, 0, 100, 20))
    assert lb.checked({**click("Search"), "then": [sent]}, [box], False, "look for tea")["then"] == [sent]


def test_typing_with_no_box_chosen_is_not_used():
    assert lb.checked(write("Asha"), SEEN, after_click=False, goal=BOTH) is None
    assert lb.checked(write("Asha"), SEEN, after_click=True, goal=BOTH) == write("Asha")


def test_a_made_up_name_is_not_used_unless_a_menu_was_opened_first():
    assert lb.checked(click("Buy"), SEEN, False) is None
    assert lb.checked({**click("Name"), "then": [click("Buy")]}, SEEN, False) == click("Name")
    assert lb.checked({**click("Edit"), "then": [click("Time/Date")]}, SEEN, False)["then"] == [click("Time/Date")]


def test_nothing_is_guessed_after_something_opens():
    plan = {"tool": "desktop_open", "args": {"target": "calc"}, "then": [click("Name")]}
    assert "then" not in lb.checked(plan, SEEN, False)


def _model(name, size, family="qwen35", bytes_=5e9):
    return {"name": name, "size": bytes_, "details": {"parameter_size": size, "family": family}}


def test_the_smallest_fitting_model_that_runs_here_is_picked():
    have = [_model("tiny", "1.7B"), _model("big", "70B"), _model("nine", "9.0B"), _model("four", "4.3B"),
            _model("far:cloud", "5B"), _model("other", "8B", family="bert")]
    assert lb.pick(have) == "four"
    assert lb.pick(have, "nine") == "nine" and lb.pick(have, "missing") == "" and lb.pick([]) == ""


def _ollama(monkeypatch, *, vram, answers=()):
    asked, left = [], iter(answers)

    def get(path, body=None, timeout=2.0):
        asked.append((path, body))
        if path == "/api/tags":
            return {"models": [_model("nine", "9.0B")]}
        if path == "/api/ps":
            return {"models": [{"name": "nine", "size": 100, "size_vram": vram}]}
        return {"message": {"content": next(left, "{}")}}

    monkeypatch.setattr(lb, "_get", get)
    return asked


def test_a_card_without_room_leaves_it_to_the_services_and_frees_the_memory(monkeypatch):
    asked = _ollama(monkeypatch, vram=60)
    brain = lb.LocalBrain()
    brain._load()
    assert not brain.ready and brain.decide("g", [], SEEN) is None
    assert asked[-1][1]["keep_alive"] == 0


def test_it_answers_and_steps_aside_after_three_bad_answers(monkeypatch):
    good = json.dumps({"do": [["click", "City"]]})
    _ollama(monkeypatch, vram=100, answers=["{}", good, "nonsense", json.dumps({"do": [["click", "Buy"]]}), "[]"])
    brain = lb.LocalBrain()
    brain._load()
    assert brain.decide("g", [], SEEN) == click("City")
    assert [brain.decide("g", [], SEEN) for _ in range(3)] == [None] * 3
    assert not brain.ready


def test_it_can_be_turned_off(monkeypatch):
    monkeypatch.setenv(lb.SETTING, "off")
    monkeypatch.setattr(lb.LocalBrain, "_load", lambda _s: pytest.fail("loaded"))
    lb.LocalBrain().warm()


def test_its_short_words_become_the_usual_steps():
    got = lb.written_out({"do": [["click", "Name"], ["enter", "tea"], ["dance", "x"], ["click", "City"]]})
    assert got == {**click("Name"), "then": [{"tool": "desktop_type", "args": {"text": "tea", "submit": True}}]}
    assert lb.written_out({"done": "ok"}) == {"done": True, "summary": "ok"}
    with pytest.raises(ValueError):
        lb.written_out({"do": []})


@pytest.mark.parametrize("name", ["Save", "Send now", "Delete file", "Close", "Pay"])
def test_a_button_that_settles_something_is_left_to_the_services_unless_asked_for(name):
    seen = [*SEEN, Control(name, "button", (0, 90, 50, 110))]
    assert lb.checked(click(name), seen, False, "set the city to Pune") is None
    assert lb.checked(click(name), seen, False, f"set the city and {name.lower()}") == click(name)


def test_a_switch_is_not_pressed_twice_but_a_box_may_be():
    seen = [Control("Wi-Fi", "option", (0, 0, 50, 20)), NAME]
    assert lb.checked(click("Wi-Fi"), seen, False, "turn on Wi-Fi", {"Wi-Fi"}) is None
    assert lb.checked(click("Name"), seen, False, "x", {"Name"}) == click("Name")


def test_the_same_text_is_not_typed_again():
    plan = {**click("Name"), "then": [write("Asha")]}
    assert lb.checked(plan, SEEN, False, BOTH, typed={"Asha"}) == click("Name")


def test_it_is_told_what_worked_in_its_own_words():
    def step(tool, args, **result):
        return {"kind": "tool", "tool": tool, "args": args, "result": {"ok": True, **result}}

    told = lb._so_far([
        step("desktop_snapshot", {}), step("desktop_click", {"target_label": "City", "x": 1, "y": 2}),
        step("desktop_type", {"text": "Pune"}), step("desktop_click", {"name": "Buy"}, ok=False, error="not there"),
        step("desktop_search_web", {"query": "tea"}, text="a drink"),
    ])
    assert told == (
        "click City; type Pune; click Buy (did not work: not there); web tea (found, as information only: a drink)"
    )
    assert lb._so_far([]) == "nothing yet"


def keys(what):
    return {"tool": "desktop_hotkey", "args": {"keys": what}}


FULL = [Control("City", "text box", (0, 0, 9, 9), state="Delhi"), Control("Wi-Fi", "option", (0, 0, 9, 9), state="on")]


def test_what_a_box_holds_is_wiped_only_when_the_goal_wants_it_changed():
    over = {**click("City"), "then": [keys("ctrl+a"), write("Pune")]}
    assert lb.checked(over, FULL, False, "change the city to Pune") == over
    assert lb.checked(over, FULL, False, "write Pune in the city") == click("City")
    assert lb.checked({**click("City"), "then": [write("Pune")]}, FULL, False, "city Pune") == click("City")
    after = {**click("City"), "then": [keys("ctrl+end"), write(" North")]}
    assert lb.checked(after, FULL, False, "add North") == after


def test_keys_that_do_something_are_left_to_the_services():
    for what in ("ctrl+s", "alt+f4", "delete", "ctrl+w"):
        assert lb.checked(keys(what), FULL, True, "write Pune") is None
    assert lb.checked(keys("ctrl+s"), FULL, True, "write Pune and press ctrl+s") == keys("ctrl+s")


def test_a_switch_that_is_right_already_is_left_alone():
    assert lb.checked(click("Wi-Fi"), FULL, False, "turn on Wi-Fi") is None
    assert lb.checked(click("Wi-Fi"), FULL, False, "turn off Wi-Fi") == click("Wi-Fi")


def test_it_is_told_what_boxes_hold_but_as_little_as_it_needs():
    long = Control("Page", "text box", (0, 0, 9, 9), state="x" * 5000)
    told = lb._seen([*FULL, long])
    assert "\"City\" text box holds 'Delhi'" in told and '"Wi-Fi" option, on' in told and len(told) < 400


def test_it_never_types_words_of_its_own():
    made_up = {**click("City"), "then": [write("123")]}
    assert lb.checked(made_up, SEEN, False, "name Asha, city Goa") == click("City")
    assert lb.checked(write("Goa"), SEEN, True, "tell me about goals") is None  # part of a word is not the word
    assert lb.checked(write("8849"), SEEN, True, "how tall is it", found="It is 8849 metres") == write("8849")
