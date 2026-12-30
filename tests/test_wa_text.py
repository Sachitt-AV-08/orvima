"""One WhatsApp message: to that number, with those words, after one yes, or not at all."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from orvima import front_window, wa_text
from orvima.controls import Control
from orvima.sentinel_gate import make_gate

NUMBER = "919876543210"
GOAL = 'Send "On my way" on WhatsApp to +91 98765 43210'


@pytest.mark.parametrize("goal", [
    GOAL, "WhatsApp +919876543210 saying On my way", "text \u201cOn my way\u201d to +91-98765-43210 on whatsapp",
])
def test_a_plain_request_is_understood(goal):
    assert wa_text.wanted(goal) == (NUMBER, "On my way")


@pytest.mark.parametrize("goal", [
    'Send "On my way" on WhatsApp to 98765 43210',  # which country?
    'Send "On my way" on WhatsApp to Anu',
    'Send "On my way" on WhatsApp to +919876543210 and +919876543211',
    'Send "On my way" to +919876543210',
    'Send "On my way" on WhatsApp to +919876543210 every day',
    'Do not send "On my way" on WhatsApp to +919876543210',
    'Send "On my way" or "Late" on WhatsApp to +919876543210',
    'Open WhatsApp and call +919876543210', 'Send "" on WhatsApp to +919876543210',
])
def test_anything_else_is_left_to_the_usual_way(goal):
    assert wa_text.wanted(goal) is None


@pytest.fixture
def app(monkeypatch):
    """A pretend WhatsApp."""
    app = SimpleNamespace(box=f"Type a message to +{NUMBER}", holds="On my way", clicks=[], opened=0, answer=True,
                          asked=[], stop=False, sends=True, name="whatsapp.root")
    window = front_window.Window(1, 1, "WhatsApp")

    def opens(start):
        app.opened += 1

    def seen(_w):
        rows = [Control(app.box, "text box", (0, 0, 100, 20), state=app.holds)]
        return rows + ([Control("Send", "button", (110, 0, 130, 20))] if app.holds else [])

    def click(**args):
        app.clicks.append(args)
        app.holds = "" if app.sends else app.holds
        return {"ok": True}

    def ask(held):
        app.asked.append(held["reason"])
        return {"ok": app.answer}

    monkeypatch.setattr(front_window, "open_and_wait", lambda start, _name: opens(start))
    monkeypatch.setattr(front_window, "front_window", lambda: window)
    monkeypatch.setattr(front_window, "app_of", lambda _w: app.name)
    monkeypatch.setattr(wa_text.controls, "on_screen", seen)
    monkeypatch.setattr(wa_text, "READY_SECONDS", 0.5)
    monkeypatch.setattr(wa_text, "SENT_SECONDS", 0.5)
    app.control = SimpleNamespace(ask=ask, did=lambda _e: None, interrupted=lambda: app.stop, whole_goal=lambda: GOAL)
    app.run = lambda: wa_text.run(wa_text.wanted(GOAL), gate=make_gate(), control=app.control, click=click)
    return app


def test_it_asks_once_with_the_number_and_the_words_then_sends_and_sees_it_went(app):
    assert app.run()["ok"]
    (asked,) = app.asked
    assert f"+{NUMBER}" in asked and "On my way" in asked
    assert app.clicks == [{"x": 120, "y": 10, "target_label": "Send"}]


def test_a_no_opens_and_sends_nothing(app):
    app.answer = False
    assert not app.run()["ok"] and app.opened == 0 and app.clicks == []


@pytest.mark.parametrize("wrong", [
    {"box": "Type a message to +919876543211"}, {"holds": "On my way!"}, {"holds": ""}, {"name": "msedge"},
])
def test_another_number_other_words_or_another_app_is_never_sent_to(app, wrong):
    vars(app).update(wrong)
    said = app.run()
    assert not said["ok"] and "Not sent" in said["error"] and app.clicks == []


def test_a_stop_after_the_yes_sends_nothing(app):
    app.stop = True
    assert app.run()["cancelled"] and app.clicks == []


def test_a_message_that_stays_in_the_box_is_not_called_sent(app):
    app.sends = False
    said = app.run()
    assert not said["ok"] and "could not see" in said["error"] and len(app.clicks) == 1


def test_a_draft_that_was_there_is_not_sent_along(app):
    app.holds = "See you at 5 On my way"
    said = app.run()
    assert "draft" in said["error"] and app.clicks == []
