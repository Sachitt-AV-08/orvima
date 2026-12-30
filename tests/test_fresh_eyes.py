"""A second look by somebody who was not there: it can send a job back once, and never says it is done."""
from __future__ import annotations

import threading

import pytest

from orvima import fresh_eyes, live, remote_desktop
from orvima.planner import PlannerReplyError
from orvima.sentinel_gate import make_gate
from tests.test_live import Brain, _click, _over, _type, pc  # noqa: F401

STEPS = [{"tool": "desktop_type", "args": {"text": t}, "result": {"ok": True}} for t in ("Ann", "Bo", "Cy")]


def _row(what, shown, words=""):
    return {"what": what, "shown": shown, "words": words}


@pytest.mark.parametrize("said", ["", "all good", '{"asked": []}', '{"asked": [{"what": "x", "shown": "maybe"}]}',
                                  '{"asked": "yes"}', '{"asked": [{"shown": "yes"}]}'])
def test_an_answer_that_is_no_list_is_not_used(said):
    with pytest.raises(PlannerReplyError):
        fresh_eyes._parse(said)


def test_it_is_told_what_ran_and_not_what_was_meant():
    asked = []
    failed = {"tool": "desktop_click", "args": {"target_label": "Send"}, "result": {"ok": False, "error": "no"}}
    looked = fresh_eyes.FreshEyes(
        lambda role, text, parse: asked.append(text) or [_row("a", "yes")],
        "write three names", [*STEPS, failed], "Ann")
    assert looked.rows(lambda: False) == [_row("a", "yes")]
    assert "typed 'Bo'" in asked[0] and "Send" not in asked[0] and "write three names" in asked[0]


def test_a_late_or_broken_second_look_holds_nobody_up(monkeypatch):
    monkeypatch.setattr(fresh_eyes, "PATIENCE_SECONDS", 0.05)
    never = threading.Event()
    assert fresh_eyes.FreshEyes(lambda *_a, **_k: never.wait(5), "x", STEPS, "Ann").rows(lambda: False) == []
    never.set()

    def broken(*_a, **_k):
        raise RuntimeError

    assert fresh_eyes.FreshEyes(broken, "x", STEPS, "Ann").rows(lambda: False) == []
    assert fresh_eyes.FreshEyes(lambda *_a, **_k: [_row("a", "no")], "x", STEPS, " ").rows(lambda: False) == []


def _run(monkeypatch, looks, *steps):
    monkeypatch.setattr(remote_desktop, "_fresh_look", lambda ask, goal, done, history: fresh_eyes.FreshEyes(
        ask, goal, done, "a form"))
    brain = Brain(*steps)
    brain.asked = 0

    def ask_plain(_role, _text, parse):
        brain.asked += 1
        return looks.pop(0)

    brain.ask_plain = ask_plain
    run = live.LiveRun("fill in the form", planner=lambda _stopped: brain, gate=make_gate()).start()
    _over(run)
    return run, brain


def test_what_is_missing_is_done_after_all(pc, monkeypatch):  # noqa: F811
    looks = [[_row("the name", "yes", "Ann"), _row("the city", "no", "City: empty")], [_row("the city", "yes", "Pune")]]
    run, brain = _run(monkeypatch, looks, _type("Ann"), _click("City"), _type("x"), {"done": True, "summary": "All in"},
                      _type("Pune"))
    assert run.status == "done" and ("type", "Pune") in pc.did and brain.asked == 2 and run.note == "finished"


def test_it_sends_back_once_and_then_says_so(pc, monkeypatch):  # noqa: F811
    looks = [[_row("the city", "no")], [_row("the city", "no", "City: empty")]]
    done = {"done": True, "summary": "All in."}
    run, brain = _run(monkeypatch, looks, _type("Ann"), _click("City"), _type("x"), done, done)
    assert run.status == "done" and brain.asked == 2
    assert run.note.startswith("All in. Please check this yourself: the city")


def test_unsure_is_no_reason_to_go_back(pc, monkeypatch):  # noqa: F811
    run, brain = _run(monkeypatch, [[_row("a sound", "unsure")]], _type("a"), _type("b"), _type("c"),
                      {"done": True, "summary": "All in."})
    assert run.note == "All in" or run.note == "All in."
    assert brain.asked == 1


def test_a_short_job_is_not_looked_at_twice(pc, monkeypatch):  # noqa: F811
    run, brain = _run(monkeypatch, [], _type("a"), {"done": True, "summary": "ok"})
    assert run.status == "done" and brain.asked == 0
