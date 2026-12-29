"""Steps from a small model on this computer are used only when they fit the screen."""
from __future__ import annotations

import json

import pytest

from orvima import local_brain as lb
from orvima.controls import Control

NAME = Control("Name", "text box", (0, 0, 100, 20))
CITY = Control("City", "text box", (0, 30, 100, 50))
EDIT = Control("Edit", "menu item", (0, 60, 40, 80))
SEEN = [NAME, CITY, EDIT]


def click(name):
    return {"tool": "desktop_click", "args": {"name": name}}


def write(text):
    return {"tool": "desktop_type", "args": {"text": text}}


def test_a_good_batch_is_kept_whole():
    plan = {**click("Name"), "then": [write("Asha"), click("City"), write("Mysuru")]}
    assert lb.checked(plan, SEEN, False) == plan


def test_typing_twice_into_one_box_is_cut_off():
    plan = {**click("Name"), "then": [write("Asha"), write("Mysuru")]}
    assert lb.checked(plan, SEEN, False)["then"] == [write("Asha")]


def test_enter_is_pressed_only_when_the_goal_asks_for_it():
    sent = {"tool": "desktop_type", "args": {"text": "tea", "submit": True}}
    assert lb.checked(sent, SEEN, True, "write tea in the box") == write("tea")
    assert lb.checked(sent, SEEN, True, "find out what tea is and write it in the box") == write("tea")
    assert lb.checked(sent, SEEN, True, "write tea and press Enter") == sent
    box = Control("Search", "text box", (0, 0, 100, 20))
    assert lb.checked({**click("Search"), "then": [sent]}, [box], False, "look for tea")["then"] == [sent]


def test_typing_with_no_box_chosen_is_not_used():
    assert lb.checked(write("Asha"), SEEN, after_click=False) is None
    assert lb.checked(write("Asha"), SEEN, after_click=True) == write("Asha")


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
    good = json.dumps(click("City"))
    _ollama(monkeypatch, vram=100, answers=["{}", good, "nonsense", json.dumps(click("Buy")), "[]"])
    brain = lb.LocalBrain()
    brain._load()
    assert brain.decide("g", [], SEEN) == click("City")
    assert [brain.decide("g", [], SEEN) for _ in range(3)] == [None] * 3
    assert not brain.ready


def test_it_can_be_turned_off(monkeypatch):
    monkeypatch.setenv(lb.SETTING, "off")
    monkeypatch.setattr(lb.LocalBrain, "_load", lambda _s: pytest.fail("loaded"))
    lb.LocalBrain().warm()
