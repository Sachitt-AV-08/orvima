"""Nila in online meetings, against a stand-in for a Vexa server that answers as its guide says."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from test_meeting import _wait, nila  # noqa: F401 - the pretend AI, ear and voice

from orvima import meeting, nila_calls, phone_door
from orvima.api import create_app

MEET = "https://meet.google.com/abc-defg-hij"
OWNER = {"X-Orvima-Token": "owner-token"}


@pytest.fixture
def vexa(monkeypatch, tmp_path, nila):  # noqa: F811
    """`asked` is every request; `status` and `segments` are what the call is doing."""
    fake = SimpleNamespace(
        asked=[], status="active", data={}, segments=[], planned=[], refuse={}, down=False, hold=None, voice=True,
    )

    def answer(request: httpx.Request) -> httpx.Response:
        what = f"{request.method} {request.url.path}"
        body = json.loads(request.content) if request.content else None
        fake.asked.append((what, body))
        if fake.down:
            raise httpx.ConnectError("away")
        if request.headers["X-API-Key"] != "good-key":
            return httpx.Response(401, json={"detail": "no"})
        if what in fake.refuse:
            return httpx.Response(*fake.refuse[what][:1], json={"detail": fake.refuse[what][1]})
        if what == "POST /bots":
            if fake.hold:
                fake.hold()
            row = {"id": 7, "platform": "google_meet", "native_meeting_id": "abc-defg-hij", "status": "requested"}
            return httpx.Response(201, json=row)
        if what == "GET /transcripts/by-id/7":
            told = {"id": 7, "status": fake.status, "segments": fake.segments, "data": fake.data}
            return httpx.Response(200, json=told | {"next_since": "2026-12-29T10:00:00Z"})
        if what == "DELETE /bots/google_meet/abc-defg-hij":
            fake.status = "completed"
        if what == "POST /user/calendars":
            return httpx.Response(201, json={"id": "f52a1067-6f0d-43c5-9641-54da51d3610f"})
        if what == "GET /meetings":
            return httpx.Response(200, json={"meetings": fake.planned})
        return httpx.Response(200, json={"status": "ok"})

    monkeypatch.setattr(nila_calls, "_client", lambda: httpx.Client(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(nila_calls, "FOLLOW_SECONDS", 0.01)
    monkeypatch.setattr(nila_calls, "_followers", {})
    monkeypatch.setenv("ORVIMA_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("ORVIMA_API_TOKEN", "owner-token")
    for name in ("ORVIMA_VEXA_URL", "ORVIMA_VEXA_KEY"):
        monkeypatch.delenv(name, raising=False)
    nila_calls.save_server("http://127.0.0.1:8056/", "good-key")
    fake.asked.clear()
    yield fake
    fake.status, fake.down, fake.refuse = "completed", False, {}
    for thread in list(nila_calls._followers.values()):
        thread.join(5)
        assert not thread.is_alive()


def _said(number, who, text, done=True):
    return {"segment_id": f"s{number}", "speaker": who, "text": text, "start": time.time() + number, "completed": done}


def _in(title="Shop meeting"):
    call = nila_calls.plan(MEET, title)
    nila_calls.go()
    _wait(lambda: nila_calls._call(call["id"])["meeting_id"])
    return call["id"], meeting.find(nila_calls._call(call["id"])["meeting_id"])


def _posts(vexa, end):
    return [body for what, body in vexa.asked if what.startswith("POST") and what.endswith(end)]


# --------------------------------------------------------- where it may go --


def test_only_a_meeting_link_is_followed():
    assert nila_calls.link_in(f"Join here: {MEET}. See you") == MEET
    for good in ("https://us02web.zoom.us/j/812?pwd=x", "https://teams.live.com/meet/93?p=y"):
        assert nila_calls.link_in(good) == good
    for bad in ("", "http://meet.google.com/a", "https://meet.google.com.evil.example/a", "https://evilzoom.us/j/1"):
        with pytest.raises(ValueError):
            nila_calls.link_in(bad)


@pytest.mark.parametrize("bad", [
    "http://vexa.example", "ftp://127.0.0.1", "nonsense", "https://me:pw@vexa.example", "http://127.0.0.1.evil.example",
])
def test_the_key_never_goes_out_in_the_open(vexa, bad):
    with pytest.raises(ValueError):
        nila_calls.save_server(bad, "good-key")
    assert not vexa.asked


def test_a_server_that_refuses_the_key_is_not_kept(vexa):
    nila_calls.forget_server()
    with pytest.raises(nila_calls.ServerTrouble, match="does not accept"):
        nila_calls.save_server("https://vexa.example", "bad-key")
    assert nila_calls.server() == ("", "")


# --------------------------------------------------------------- being there --


def test_the_room_is_told_first_and_can_say_stop(vexa):
    _in()
    sent = _posts(vexa, "/bots")[0]
    assert sent["meeting_url"] == MEET and "AI" in sent["bot_name"]
    assert "Write stop" in sent["chat_notice"] and sent["chat_notice_first"] is True
    assert "stop" in sent["chat_stop_words"] and sent["recording_enabled"] is False


def test_lines_come_once_with_the_name_of_who_said_them(vexa, nila):  # noqa: F811
    vexa.segments = [
        _said(2, "Ravi", "I will send the quote."), _said(1, "Meera", "The price is 120 rupees."),
        _said(3, "Ravi", "And then", done=False), _said(4, nila_calls.NAME, "I am Nila."), {"text": "broken"},
    ]
    _call, room = _in()
    _wait(lambda: len(room.lines) == 2)
    time.sleep(0.1)  # the server sends the same lines again and again
    assert [(x["name"], x["text"]) for x in room.lines] == [
        ("Meera", "The price is 120 rupees."), ("Ravi", "I will send the quote."),
    ]
    _wait(lambda: any("Meera: The price" in asked for kind, asked in nila.asked if kind == "notes"))
    assert room.public()["online"] is True and "Meera" in room._source()


def test_nila_answers_aloud_and_in_the_chat_when_it_has_no_voice_there(vexa, nila, monkeypatch, tmp_path):  # noqa: F811
    from orvima import voice_worker

    monkeypatch.setattr(voice_worker, "_FOLDER", tmp_path)
    monkeypatch.setattr(meeting, "_speak", lambda _text: "/api/voice/artifacts/a.wav")
    (tmp_path / "a.wav").write_bytes(b"RIFFsound")
    _call, room = _in()
    vexa.segments = [_said(1, "Ravi", "Nila, what is the price?")]
    _wait(lambda: _posts(vexa, "/speak"))
    assert _posts(vexa, "/speak")[0] == {"audio_base64": "UklGRnNvdW5k"} and not _posts(vexa, "/chat")
    vexa.refuse["POST /bots/google_meet/abc-defg-hij/speak"] = (409, "no voice")
    vexa.segments = [_said(5, "Ravi", "Nila, say the price again?")]
    _wait(lambda: _posts(vexa, "/chat"))
    assert _posts(vexa, "/chat") == [{"text": "The price is 120 rupees."}]
    vexa.refuse["POST /bots/google_meet/abc-defg-hij/chat"] = (503, "away")
    vexa.segments = [_said(9, "Ravi", "Nila, once more the price?")]
    _wait(lambda: "could not answer in the call" in room.public()["trouble"])


def test_ideas_go_into_the_chat_because_a_bot_cannot_share_a_screen(vexa, nila):  # noqa: F811
    items = [{"title": t, "points": ["Cheap"], "say": "One."} for t in ("Posters", "Samples")]
    nila.answer = {"say": "Two ideas.", "slides": {"title": "Ideas", "items": items}}
    _call, room = _in()
    vexa.segments = [_said(1, "Ravi", "Nila, show us two ideas")]
    _wait(lambda: _posts(vexa, "/chat"))
    assert _posts(vexa, "/chat")[0]["text"] == "Two ideas.\n\nPosters\n- Cheap\n\nSamples\n- Cheap"
    _wait(lambda: room.slides)
    assert [i["audio"] for i in room.slides["items"]] == ["", ""]


def test_end_on_the_page_takes_nila_out(vexa):
    call, room = _in()
    room.end()
    _wait(lambda: nila_calls._call(call)["state"] == "done")
    assert [w for w, _ in vexa.asked if w.startswith("DELETE")] == ["DELETE /bots/google_meet/abc-defg-hij"]


def test_the_meeting_ends_when_the_call_does_and_says_why(vexa):
    call, room = _in()
    vexa.data, vexa.status = {"reason": "chat_stop:stop"}, "completed"
    _wait(lambda: nila_calls._call(call)["state"] == "done")
    assert room.status == "ended" and "asked Nila to leave" in nila_calls._call(call)["note"]


def test_nobody_lets_nila_in(vexa):
    vexa.status, vexa.data = "failed", {"completion_reason": "awaiting_admission_timeout"}
    call = nila_calls.plan(MEET)
    nila_calls.go()
    _wait(lambda: nila_calls._call(call["id"])["state"] == "failed")
    assert nila_calls._call(call["id"])["note"] == "Nobody let Nila in." and not meeting._MEETINGS


def test_a_call_goes_on_after_orvima_was_closed(vexa, monkeypatch):
    first = _said(1, "Ravi", "We start on Monday.")
    vexa.segments = [first]
    call, room = _in()
    _wait(lambda: nila_calls._call(call)["heard_to"])
    follower = nila_calls._followers.pop(call)
    kept = nila_calls._call(call)
    monkeypatch.setattr(meeting, "_MEETINGS", {})  # a new Orvima knows only what is on the disk
    vexa.segments = [first, _said(3, "Meera", "Then I will tell the shop.")]
    nila_calls.go()
    _wait(lambda: len(meeting.find(kept["meeting_id"]).lines) == 2)
    again = meeting.find(kept["meeting_id"])
    assert again is not room and again.status == "listening"
    assert [x["text"] for x in again.lines] == ["We start on Monday.", "Then I will tell the shop."]
    vexa.status = "completed"
    follower.join(5)


# --------------------------------------------------------- by itself, in time --


def test_nila_goes_at_the_time_and_not_before_or_long_after(vexa, monkeypatch):
    now = time.time()
    call = nila_calls.plan(MEET, "Later", now + 3600)
    nila_calls.go()
    assert not _posts(vexa, "/bots") and nila_calls._call(call["id"])["state"] == "planned"
    monkeypatch.setattr(nila_calls, "time", SimpleNamespace(**vars(time) | {"time": lambda: now + 3600 + 700}))
    nila_calls.go()
    assert not _posts(vexa, "/bots") and nila_calls._call(call["id"])["state"] == "missed"


def test_a_server_that_is_away_is_asked_again(vexa):
    vexa.down = True
    call = nila_calls.plan(MEET)
    nila_calls.go()
    kept = nila_calls._call(call["id"])
    assert kept["state"] == "planned" and "not answering" in kept["note"]
    vexa.down = False
    nila_calls.go()
    _wait(lambda: nila_calls._call(call["id"])["state"] == "in")


def test_taking_it_back_while_the_bot_is_on_its_way_takes_the_bot_out(vexa):
    call = nila_calls.plan(MEET)
    vexa.hold = lambda: nila_calls.cancel(call["id"])
    nila_calls.go()
    assert nila_calls._call(call["id"])["state"] == "cancelled" and not nila_calls._followers
    assert ("DELETE /bots/google_meet/abc-defg-hij", None) in vexa.asked


def test_the_same_link_twice_is_one_bot(vexa):
    assert nila_calls.plan(MEET)["id"] == nila_calls.plan(MEET)["id"]


def test_the_calendar_is_used_only_when_the_owner_switched_it_on(vexa):
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
    vexa.planned = [
        {"id": 1, "platform": "google_meet", "native_meeting_id": "abc-defg-hij", "title": "Shop", "calendar_uid": "a",
         "scheduled_at": soon},
        {"id": 2, "platform": "unknown", "title": "Lunch", "calendar_uid": "b", "scheduled_at": soon},
        {"id": 3, "platform": "google_meet", "native_meeting_id": "xyz-defg-hij", "scheduled_at": soon},
    ]
    clock = nila_calls.Goer()
    clock.tick()
    assert not vexa.asked
    nila_calls.add_calendar("https://calendar.example/private-secret/basic.ics")
    assert _posts(vexa, "/calendars")[0]["auto_join"] is False
    nila_calls.use_calendar(True)
    assert [c["title"] for c in nila_calls.shown()["calls"]] == ["Shop"]
    assert "private-secret" not in nila_calls._calls_file().read_text(encoding="utf-8")
    nila_calls.cancel(nila_calls.shown()["calls"][0]["id"])
    nila_calls.read_calendar()  # the owner said no to this one, so it stays no
    assert [c["state"] for c in nila_calls._load()["calls"]] == ["cancelled"]


def test_a_meeting_that_moved_or_went_follows_the_calendar(vexa):
    same = {"id": 1, "platform": "google_meet", "native_meeting_id": "a-b-c", "calendar_uid": "a"}

    def row(hours):
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + hours * 3600))
        return {**same, "scheduled_at": at}

    vexa.planned = [row(1)]
    nila_calls.use_calendar(True)
    first = nila_calls.shown()["calls"][0]
    vexa.planned = [row(3)]
    nila_calls.read_calendar()
    moved = nila_calls.shown()["calls"][0]
    assert moved["id"] == first["id"] and moved["at"] - first["at"] == pytest.approx(7200, abs=2)
    vexa.planned = []
    nila_calls.read_calendar()
    assert nila_calls.shown()["calls"] == []


# ------------------------------------------------------------ who may ask --


def test_only_the_owner_may_send_nila_and_nobody_reads_the_key(vexa):
    client = TestClient(create_app())
    for method, path in (
        ("GET", ""), ("POST", ""), ("POST", "/server"), ("DELETE", "/server"), ("POST", "/calendar"), ("DELETE", "/x"),
    ):
        assert client.request(method, "/api/nila-calls" + path, json={}).status_code == 401
    assert not vexa.asked
    got = client.get("/api/nila-calls", headers=OWNER)
    assert got.json()["server"] == "http://127.0.0.1:8056" and "good-key" not in got.text
    assert client.post("/api/nila-calls", headers=OWNER, json={"link": "hello"}).status_code == 400
    assert client.post("/api/nila-calls", headers=OWNER, json={"link": MEET}).status_code == 201
    _wait(lambda: any(c["state"] == "in" for c in nila_calls._load()["calls"]))


def test_a_linked_phone_cannot_reach_the_server_settings():
    import re

    assert not any(re.fullmatch(rule, "/api/nila-calls/server") for _methods, rule in phone_door._ROUTES)
