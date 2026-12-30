"""Whether a goal is these steps and nothing else, for steps as they are on a PC."""

from __future__ import annotations

import pytest

from orvima.engine.contract import Meaning, Part, Step
from orvima.engine.said import said

PARTS = (Part("Name", "text box"), Part("City", "text box"), Part("Newsletter", "checkbox", "off"),
         Part("Plan", "list box", "Basic"), Part("Save", "button"))


def _did(*meanings):
    return [(Step("x"), m) for m in meanings]


def _write(name, text):
    return Meaning("press", name, part="text box"), Meaning("keys", "ctrl+a"), Meaning("write", name, text, "text box")


FORM = _did(*_write("Name", "Asha"), *_write("City", "Pune"))
NEWS, SAVE = Meaning("press", "Newsletter", part="checkbox"), Meaning("press", "Save", part="button")
GOLD = Meaning("press", "Plan", part="list box"), Meaning("press", "Gold", part="list item")


@pytest.mark.parametrize("goal, done, whole", [
    ("write Asha in Name and Pune in City", FORM, True),
    ("In the address form write Asha in Name and Pune in City", FORM, True),
    ("write Asha in Name and Pune in City in the Address form window.", FORM, True),
    ("write Asha in Name and Pune in City and press Save", FORM, False),
    ("write Asha in Name and Pune in City and press Save", [*FORM, *_did(SAVE)], True),
    ("write Asha in Name and Pune in City", [*FORM, *_did(SAVE)], False),
    ("write Asha in Name and Pune in City and press enter", FORM, False),
    ("write Asha in Name and Pune in City, address form", FORM, False),
    ("write Asha in Name and Pune in City", [*FORM, *_did(Meaning("keys", "enter"))], False),
    ("write Asha in Name and Pune in City", [*FORM, *_did(Meaning("other"))], False),
    ("write Asha in Name and Pune in City", [*FORM, *_did(Meaning("press", "City", part="text box"))], False),
    ("turn on Newsletter", _did(NEWS), True),
    ("turn off Newsletter", _did(NEWS), False),
    ("turn on Newsletter", _did(NEWS, NEWS), False),
    ("choose Gold in Plan and turn on Newsletter", _did(*GOLD, NEWS), True),
    ("choose Silver in Plan and turn on Newsletter", _did(*GOLD, NEWS), False),
    ("press Save", _did(Meaning("read"), SAVE), True),
    ("press Save twice", _did(SAVE), False),
    ("Fill the Address form: name Asha, city Pune", FORM, True),
    ("fill in the address form with name Asha and city Pune", FORM, True),
    ("Fill the Address form: name Asha, city Pune, and save", FORM, False),
    ("Fill the Address form: name Asha, city Pune, phone 5", FORM, False),
    ("Fill the Address form: name Asha Rao, city Pune", FORM, False),
    ("Fill the Address form", FORM, False),
    ("don't fill the Address form: name Asha, city Pune", FORM, False),
    ("name Asha city Pune", _did(*_write("Name", "Asha city Pune")), False),
    ("name: Asha city: Pune", _did(*_write("Name", "Asha city: Pune")), False),
    ("", [], False),
])
def test_only_these_steps_and_nothing_else(goal, done, whole):
    assert said(goal, done, PARTS, "Address form") is whole


def test_a_window_named_like_a_button_does_not_hide_the_button():
    done = _did(*_write("Name", "Asha"))
    assert not said("write Asha in Name and save", done, PARTS, "Save")
    assert not said("write Asha in Name and press Save", done, PARTS, "Save")
