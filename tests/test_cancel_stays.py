"""A cancel must win, whatever the run was writing at that moment.

A run writes its own state as it goes: "awaiting_approval" after it puts a question on the list, and
"running" after a yes. A cancel that landed just before such a write was wiped by it. The first kind
left the run waiting for an answer nobody would give. The second did the step that had been cancelled.
"""

from __future__ import annotations

import threading

import pytest

from orvima.agent import AgentLoop, Session
from orvima.sentinel_gate import make_gate

RISKY = ("browse_click", {"selector": "#pay", "target_label": "Pay now"})


@pytest.fixture
def run():
    gate = make_gate(classifier_mode="off")
    sess = Session(id="s1", mode="real", browser=None)
    sess.status = "running"
    loop = AgentLoop(sess, planner=object(), gate=gate, approval_timeout=5)
    loop._safe_snapshot = lambda: None
    return sess, gate, loop


def _ask(loop):
    said = []
    name, args = RISKY
    asking = threading.Thread(target=lambda: said.append(loop._authorise(1, name, dict(args))), daemon=True)
    asking.start()
    asking.join(4)
    assert not asking.is_alive(), "the run still waits for an answer after it was cancelled"
    return said[0]


def test_a_cancel_just_after_the_question_ends_the_wait(run):
    sess, gate, loop = run
    asked = gate.request_approval

    def ask_then_cancel(*args, **kwargs):
        made = asked(*args, **kwargs)
        sess.status = "cancelled"
        return made

    gate.request_approval = ask_then_cancel
    assert _ask(loop) is False
    assert sess.status == "cancelled"
    assert not gate.pending("s1")


def test_a_cancel_just_after_the_yes_stops_the_step(run):
    sess, gate, loop = run
    checked = gate.revalidate

    def check_then_cancel(*args, **kwargs):
        verdict = checked(*args, **kwargs)
        assert verdict.allowed
        sess.status = "cancelled"
        return verdict

    gate.revalidate = check_then_cancel

    def yes(step, request_id):
        gate.resolve(request_id, True)
        return True

    loop._wait_for_answer = yes
    assert _ask(loop) is False
    assert sess.status == "cancelled"


def test_without_a_cancel_the_yes_still_counts(run):
    sess, gate, loop = run

    def yes(step, request_id):
        gate.resolve(request_id, True)
        return True

    loop._wait_for_answer = yes
    assert _ask(loop) is True
    assert sess.status == "running"


@pytest.mark.parametrize("later", ["running", "awaiting_approval", "paused", "denied", "error", "done"])
def test_only_a_new_run_ends_a_cancel(later):
    sess = Session(id="s1", mode="real", browser=None)
    sess.status = "cancelled"
    sess.status = later
    assert sess.status == "cancelled"
    sess.begin()
    assert sess.status == "running"
