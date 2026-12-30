"""Starting while the person still talks. No microphone and no speech model: the sound is made up."""

from __future__ import annotations

import time
from types import SimpleNamespace

import numpy as np
import pytest

from orvima import ahead, live
from orvima.sentinel_gate import make_gate


@pytest.mark.parametrize(("words", "place"), [
    ("Open Calculator and work out", "calculator"),
    ("open calculator", "calculator"),
    ("Hey Orvima, please open up the file explorer, then", "file explorer"),
    ("Go to Wikipedia and find", "wikipedia"),
    ("Can you open YouTube and", "youtube"),
    ("Open Calcue", ""),
    ("Don't open calculator", ""),
    ("Do not open Notepad and", ""),
    ("Open Google Docs", ""),
    ("Open Notepad plus plus", ""),
    ("Tell Ravi to open Notepad", ""),
    ("Open the bank website and pay", ""),
    ("Delete my files and open Notepad", ""),
    ("", ""),
])
def test_only_a_sentence_that_begins_by_opening_a_known_place_counts(words, place):
    assert ahead.place_in(words) == place


def _speech(seconds, after=1.5):
    """Loud, then quiet, in tenths of a second."""
    blocks = [np.full(1600, .2, np.float32)] * int(seconds * 10) + [np.zeros(1600, np.float32)] * int(after * 10)
    left = iter([np.zeros(1600, np.float32), *blocks])

    def read():
        time.sleep(.004)  # the readers get their turn
        return next(left)

    return read


def _hear(partials, whole, opens=None, **speech):
    heard = SimpleNamespace(opened=[], during=None)
    said = iter(partials)

    def full(_audio):
        heard.during = list(heard.opened)
        return whole

    heard.out = ahead.hear_job(
        opens or heard.opened.append, read=_speech(speech.get("seconds", 4)),
        quick=lambda _a: next(said, partials[-1]), full=full,
    )
    return heard


def test_the_app_is_opened_before_the_sentence_is_over():
    heard = _hear(["Open Cal", "Open Calculator.", "Open Calculator and"], "Open Calculator and add 2 and 3")
    assert heard.out == ("Open Calculator and add 2 and 3", "calculator")
    assert heard.opened == ["calculator"] and heard.during == ["calculator"], "once, and before the end"


@pytest.mark.parametrize("partials", [
    ["Open Notepad.", "Open Calculator and", "Open the door"],  # heard differently each time
    ["Don't open", "Don't open calculator", "Don't open calculator."],
    ["What is the time"],
])
def test_nothing_is_opened_when_it_is_not_certain(partials):
    heard = _hear(partials, "whatever was said")
    assert heard.out == ("whatever was said", "") and heard.opened == []


def test_an_app_that_would_not_open_is_left_to_the_job():
    def refuse(_place):
        raise PermissionError("no")

    assert _hear(["Open Notepad and"], "Open Notepad and write", refuse).out == ("Open Notepad and write", "")


def test_opening_early_asks_the_safety_gate(monkeypatch):
    opened = []
    monkeypatch.setattr("orvima.remote_desktop.desktop_open", lambda target: opened.append(target) or {"ok": True})
    ahead.open_for(make_gate())("wikipedia")
    assert opened == ["https://www.wikipedia.org"]
    no = SimpleNamespace(check=lambda *_a, **_k: SimpleNamespace(allowed=False, reason="not now"))
    with pytest.raises(PermissionError):
        ahead.open_for(no)("wikipedia")
    assert len(opened) == 1


def test_the_job_is_told_what_is_open_and_the_next_one_is_not():
    run = live.LiveRun("Open Calculator and add 2 and 3", planner=None, gate=make_gate(), opened="calculator")
    assert "Calculator is open already" in run.whole_goal()
    assert "open already" not in live.LiveRun("x", planner=None, gate=make_gate()).whole_goal()
