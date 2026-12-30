"""Who made you: always the same name, whichever AI answers, and without one."""

import pytest
from fastapi.testclient import TestClient

from orvima import about

ASKED = [
    "who made you", "Who made you?", "who created you", "Who built Orvima?", "hey orvima, who made you?",
    "who is your creator?",
    "who's your maker", "can you tell me who made you",
    "Who developed this app?", "who are your developers", "who owns you",
]
NOT_ASKED = [
    "who made you cry", "who made the iPhone", "who made you think of that",
    "make a page about who made you", "", "who are you",
    "who created you and what is the weather",
]


@pytest.mark.parametrize("text", ASKED)
def test_the_maker_is_named(text):
    assert "A V Sachitt" in about.answer(text)


@pytest.mark.parametrize("text", NOT_ASKED)
def test_other_questions_go_to_the_ai(text):
    assert about.answer(text) == ""


def test_the_chat_says_it_without_an_ai(monkeypatch):
    from orvima import api, planner, pool

    monkeypatch.setattr(planner, "resolve_chat_backend", lambda **_: ("", "", "", ""))
    monkeypatch.setattr(pool, "pool_for_talk", lambda *a, **k: None)
    client = TestClient(api.app)
    ask = {"prompt": "Who made you?"}
    assert client.post("/api/chat", json=ask).json()["reply"] == "A V Sachitt made me."
    said = client.post("/api/chat/stream", json=ask)
    assert said.status_code == 200 and "A V Sachitt made me." in said.text and '"done": true' in said.text


def test_someone_elses_assistant_on_the_api_keeps_its_own_words(monkeypatch):
    from orvima import api, planner, pool

    monkeypatch.setattr(planner, "resolve_chat_backend", lambda **_: ("", "", "", ""))
    monkeypatch.setattr(pool, "pool_for_talk", lambda *a, **k: None)
    ask = {"prompt": "Who made you?", "system": "You are Bo, a shop's helper."}
    out = TestClient(api.app).post("/api/chat", json=ask)
    assert "Sachitt" not in out.text


def test_a_call_says_it_too():
    from orvima import voice_call

    turns = [{"role": "user", "text": "Orvima, who made you?"}]
    assert voice_call._answer(turns) == "A V Sachitt made me."
    assert list(voice_call._answer_bits(turns)) == ["A V Sachitt made me."]
