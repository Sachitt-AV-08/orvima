"""A yes is never lost: not when writing it down is slow, and not when it comes at once."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from orvima import device_approvals, live, work_record
from orvima.sentinel_gate import make_gate


@pytest.fixture(autouse=True)
def _own_list(monkeypatch):
    monkeypatch.setattr(device_approvals, "_HELD", {})


def _held():
    why = SimpleNamespace(risk="high", reason="sends")
    return device_approvals.hold("desktop_click", {}, why, lambda: {"ok": True})


@pytest.mark.parametrize("yes", [True, False])
def test_a_slow_disk_does_not_turn_an_answer_into_nobody_answered(monkeypatch, yes):
    monkeypatch.setattr(work_record, "answered", lambda *_a: time.sleep(0.9))
    held = _held()
    threading.Timer(0.15, device_approvals.answer, (held["approval_id"], yes)).start()
    got = device_approvals.wait(held["approval_id"])
    assert got == ({"ok": True} if yes else {**got, "denied": True, "error": "Denied. Nothing was done."})


def test_a_yes_in_the_moment_the_question_appears_counts(monkeypatch):
    run = live.LiveRun("send it", planner=None, gate=make_gate())
    run._busy, run.status = True, "working"
    held, really_wait = _held(), device_approvals.wait

    def late(*args, **more):  # the question is on the screen, but the run has not started to wait yet
        run.say("yes")
        return really_wait(*args, **more)

    monkeypatch.setattr(device_approvals, "wait", late)
    assert run.ask(held) == {"ok": True}
    assert run.status == "working"
