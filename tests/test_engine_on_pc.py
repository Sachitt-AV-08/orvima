"""PC jobs on the shared engine."""
# ruff: noqa: F811 - pytest takes the fixture `pc` by its name
from __future__ import annotations

import threading

import pytest
from test_live import Brain, _click, _over, _start, _type, _wait, pc  # noqa: F401

from orvima import front_window, live, remote_desktop
from orvima.engine import on_pc
from orvima.sentinel_gate import make_gate


@pytest.fixture(autouse=True)
def _engine_on(monkeypatch):
    monkeypatch.setenv("ORVIMA_ENGINE", "one")


@pytest.mark.parametrize(
    ("goal", "control", "gate", "this_pc", "dry_run", "state", "expected"),
    [
        ("write Ann in Name", object(), object(), True, False, None, True),
        ("write Ann in Name", None, object(), True, False, None, False),
        ("write Ann in Name", object(), None, True, False, None, False),
        ("write Ann in Name", object(), object(), False, False, None, False),
        ("write Ann in Name", object(), object(), True, True, None, False),
        ("write Ann in Name", object(), object(), True, False, {"x": 1}, False),
        ("show me how to do it", object(), object(), True, False, None, False),
        ("circle the button", object(), object(), True, False, None, False),
    ],
)
def test_wanted(goal, control, gate, this_pc, dry_run, state, expected):
    assert on_pc.wanted(
        goal,
        control=control,
        gate=gate,
        this_pc=this_pc,
        dry_run=dry_run,
        state=state,
    ) == expected


def test_wanted_env_not_set(monkeypatch):
    monkeypatch.delenv("ORVIMA_ENGINE", raising=False)
    assert (
        on_pc.wanted("write Ann in Name", control=object(), gate=object(), this_pc=True)
        is False
    )


def test_two_steps_end_done_and_pc_did_holds_both_in_order(pc):
    run, brain = _start(_type("first"), _type("second"))
    assert _over(run).status == "done"
    assert pc.did == [("type", "first"), ("type", "second")]


def test_say_while_thinking_step_not_done_next_goal_contains_new_words(pc):
    thinking = threading.Event()
    heard = threading.Event()

    def slow(_goal):
        thinking.set()
        heard.wait(5)
        return _type("late")

    run, brain = _start(slow, _type("replaced"))
    thinking.wait(5)
    run.say("something else")
    heard.set()
    assert _over(run).status == "done"
    assert ("type", "late") not in pc.did
    assert any("something else" in g for g in brain.goals)


def test_gate_holds_step_user_says_no_nothing_pressed(pc):
    run, _ = _start(_click("Send"))
    _wait(lambda: run.status == "needs_ok")
    assert not pc.did
    run.say("no")
    _wait(lambda: run.status == "paused")
    assert not pc.did
    run.stop()  # left paused, its watcher would take the Esc presses of a later test
    _over(run)


def test_run_stop_while_waiting_for_yes_status_stopped_nothing_pressed(pc):
    run, _ = _start(_click("Send"))
    _wait(lambda: run.status == "needs_ok")
    assert not pc.did
    run.stop()
    assert _over(run).status == "stopped"
    assert not pc.did


def test_typed_text_not_in_log_lines(pc):
    run, _ = _start(_type("zebrafish"))
    _over(run)
    log_texts = [entry.get("text", "") for entry in run.log]
    assert not any("zebrafish" in t for t in log_texts)


def test_orvima_engine_deleted_on_pc_run_never_called(monkeypatch, pc):
    monkeypatch.delenv("ORVIMA_ENGINE", raising=False)

    def fail_run(*_a, **_k):
        raise AssertionError("on_pc.run should not be called")

    monkeypatch.setattr(on_pc, "run", fail_run)
    run, _ = _start(_type("test"))
    assert _over(run).status == "done"
    assert pc.did == [("type", "test")]


def test_failed_step_told_to_brain_history_has_ok_false(pc, monkeypatch):
    def desktop_type(text="", submit=False, peer_id=""):
        return {"ok": False, "error": "x"}

    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (desktop_type,))
    told = []

    class Tells(Brain):
        def decide(self, goal, history, image_b64=None):
            told.append([(r.get("tool"), (r.get("result") or {}).get("ok")) for r in history])
            return super().decide(goal, history, image_b64)

    brain = Tells(_type("first"))
    _over(live.LiveRun("test", planner=lambda _s: brain, gate=make_gate()).start())
    assert ("desktop_type", False) in told[1]


def test_new_words_after_a_pause_are_worked_on(pc):
    """The refused step is told, and what was said instead is done."""
    run, brain = _start(_click("Send"), _type("instead"))
    _wait(lambda: run.status == "needs_ok")
    run.say("no")
    _wait(lambda: run.status == "paused")
    run.say("write instead")
    assert _over(run).status == "done"
    assert pc.did == [("type", "instead")] and "write instead" in brain.goals[-1]


def test_a_window_of_theirs_is_not_asked_about_but_refused(pc):
    pc.front = front_window.Window(5, 5, "Inbox - My mail")
    brain = Brain(*[_click("Archive")] * 3)
    run = live.LiveRun("order a pizza", planner=lambda _s: brain, gate=make_gate()).start()
    _wait(lambda: run.status in ("paused", "needs_ok", "done"))
    assert run.status == "paused" and not pc.did
    run.stop()
    _over(run)
