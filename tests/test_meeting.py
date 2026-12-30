"""Nila in a meeting: what counts as being called, what she may write down, and that nothing is sent by voice."""
from __future__ import annotations

import io
import json
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from orvima import api_meeting, meeting
from orvima.api import create_app
from orvima.planner import PlannerReplyError

LINES = [
    "The new price is 120 rupees from the first of February.",
    "Ravi, can you send Meera the new quote by Tuesday?",
    "Let us try it with one shop first.",
    "Who asks the market office?",
]


def _wait(what, seconds=5.0):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.005)


def _notes(**kinds):
    return {"summary": "Prices.", "decisions": [], "tasks": [], "questions": [], **kinds}


def _task(text="Send Meera the new quote", **more):
    return {"id": "", "text": text, "who": "Ravi", "by": "Tuesday", "from": [3], "draftable": True, **more}


@pytest.fixture
def nila(monkeypatch, tmp_path):
    """A pretend AI, ear, voice and post office. `asked` is what the AI was shown."""
    fake = SimpleNamespace(
        notes=_notes(), answer={"say": "The price is 120 rupees."}, asked=[], spoken=[], mails=[],
        draft={"kind": "mail", "to": "", "subject": "New price", "body": "Hello Meera,\nIt is 120 rupees."},
        words="", loudest=0.5, seconds=2.0, mail_result={"ok": True}, hold=None, voice=True,
    )

    def ask(system, user, parse, stopped):
        kinds = {meeting._NOTES_PROMPT: "notes", meeting._ANSWER_PROMPT: "answer", meeting._DRAFT_PROMPT: "draft"}
        kind = kinds[system]
        fake.asked.append((kind, user))
        while fake.hold == kind:
            if stopped():
                raise RuntimeError("cancelled")
            time.sleep(0.005)
        reply = getattr(fake, kind)
        if isinstance(reply, Exception):
            raise reply
        return parse(reply if isinstance(reply, str) else json.dumps(reply))

    def speak(text):
        if not fake.voice:
            raise RuntimeError("no voice")
        fake.spoken.append(text)
        return f"/api/voice/artifacts/{len(fake.spoken):032x}.wav"

    def mail(**what):
        time.sleep(0.05)
        fake.mails.append(what)
        return fake.mail_result

    monkeypatch.setattr(meeting, "_ask", ask)
    monkeypatch.setattr(meeting, "_speak", speak)
    monkeypatch.setattr(meeting, "_mail", mail)
    monkeypatch.setattr(meeting, "_warm", lambda: None)
    monkeypatch.setattr(meeting, "_hear", lambda raw: (fake.words, fake.loudest, fake.seconds))
    monkeypatch.setattr(meeting, "can_send", lambda: True)
    monkeypatch.setattr(meeting, "folder", lambda: tmp_path / "meetings")
    monkeypatch.setattr(meeting, "NOTES_AFTER_SECONDS", 0.02)
    monkeypatch.setattr(meeting, "_MEETINGS", {})
    monkeypatch.setenv("ORVIMA_DOCUMENTS", str(tmp_path / "Documents" / "Orvima"))
    yield fake
    fake.hold = None
    for m in meeting._MEETINGS.values():
        m.end()
        _wait(lambda m=m: m._worker is None)


def _start(lines=()):
    m = meeting.start("Shop meeting")
    _wait(lambda: m.said)  # the hello, which is line 1
    for text in lines:
        m.take(text, "room")
    return m


def _noted(m, nila, notes):
    nila.notes = notes
    m.take("Right.", "room")
    _wait(lambda: not m._unread and not m.busy)


def _with_draft(nila, to="meera@example.com"):
    m = _start([*LINES, "Her address is meera at example dot com."])
    _noted(m, nila, _notes(tasks=[_task()]))
    nila.draft = {**nila.draft, "to": to}
    m.ask_draft(m.notes["tasks"][0]["id"])
    _wait(lambda: m.drafts and not m.busy)
    return m, m.drafts[0]


# ----------------------------------------------------------- being called --


@pytest.mark.parametrize(("heard", "wish"), [
    ("Nila, what did we decide?", "what did we decide?"),
    ("Hey Neela show us three ideas", "show us three ideas"),
    ("Mila, next", "next"),
    ("Nyla's show the notes", "show the notes"),
    ("Nila is Thursday free?", "is Thursday free?"),
    ("What is still open, Nilla?", "What is still open"),
    ("What is still open, Mila?", "What is still open"),
    ("Nila.", ""),
    ("Nila will take the notes today.", None),
    ("I spoke to Nila.", None),
    ("I gave it to Mila.", None),
    ("Vanilla is in the store room.", None),
    ("We should ask the market office.", None),
])
def test_only_her_name_at_the_start_or_the_end_calls_her(heard, wish):
    assert meeting.called(heard) == wish


def test_she_says_that_she_is_there_and_answers_only_when_called(nila):
    m = _start(LINES)
    assert "taking notes" in m.said["text"] and m.lines[0]["who"] == "nila"
    _wait(lambda: not m._unread)
    assert "answer" not in [k for k, _ in nila.asked]
    m.take("Nila, what is the new price?", "room")
    _wait(lambda: m.said["text"] == "The price is 120 rupees.")
    assert m.said["audio"].startswith("/api/voice/artifacts/") and m.lines[-1]["who"] == "nila"


def test_her_name_and_then_the_question(nila):
    m = _start()
    m.take("Nila?", "room")
    _wait(lambda: m.said["text"] == "Yes?")
    m.take("What is the price?", "room")
    _wait(lambda: any(k == "answer" for k, _ in nila.asked))


def test_a_question_does_not_wait_for_the_notes(nila):
    nila.hold = "notes"
    m = _start(LINES)
    _wait(lambda: m.busy == "notes")
    m.say("What is the price?")
    _wait(lambda: m.said["text"] == "The price is 120 rupees.")
    nila.hold = None
    _wait(lambda: not m._unread)


@pytest.mark.parametrize("words", ["Nila, send it.", "Yes, send the mail, Nila.", "Nila, approve"])
def test_nothing_said_out_loud_or_typed_can_send(nila, words):
    m, draft = _with_draft(nila)
    nila.answer = {"say": "I've sent it.", "act": "send"}
    before = m.said["id"]
    m.take(words, "room")
    m.say("send it")
    m.say("I approve, please send the draft to her")
    _wait(lambda: not m._jobs and not m.busy and m.said["id"] != before)
    _wait(lambda: m.lines[-1]["who"] == "nila")
    assert nila.mails == [] and draft["state"] == "waiting"
    assert not any("I've sent" in x["text"] for x in m.lines)


def test_stop_hushes_an_answer_that_is_on_its_way(nila):
    m = _start(LINES)
    nila.hold = "answer"
    m.take("Nila, what is the price?", "room")
    _wait(lambda: m.busy == "answering")
    m.take("Nila, stop.", "room")
    _wait(lambda: m.busy != "answering")
    assert m.said is None and nila.spoken == [meeting.HELLO] and not m._troubles


# -------------------------------------------------------------- the notes --


def test_notes_keep_only_what_somebody_said(nila):
    m = _start(LINES)
    _noted(m, nila, _notes(
        decisions=[
            {"id": "d9", "text": "The price is 120 rupees from 1 February", "from": [2, 77]},
            {"id": "", "text": "Give 15 percent off", "from": [4]},
            {"id": "", "text": "Open on Sundays", "from": [99]},
        ],
        tasks=[_task(), _task("Call the office", who="Priya", by="9 March", **{"from": [5]})],
    ))
    first, second = m.notes["decisions"]
    assert first["text"].endswith("120 rupees from 1 February") and first["from"] == [2]
    assert second["text"] == "Give [15?] percent off"
    assert (m.notes["tasks"][0]["who"], m.notes["tasks"][0]["by"]) == ("Ravi", "Tuesday")
    assert (m.notes["tasks"][1]["who"], m.notes["tasks"][1]["by"]) == ("", "")


def test_removed_notes_stay_away_and_the_owners_changes_stay(nila):
    m = _start(LINES)
    _noted(m, nila, _notes(
        decisions=[{"id": "", "text": "Try it with one shop first", "from": [4]}],
        tasks=[
            _task(), _task("Print the price list", **{"from": [2]}), _task("Ask the market office", **{"from": [5]}),
        ],
    ))
    quote, price, office = (t["id"] for t in m.notes["tasks"])
    m.change_note(m.notes["decisions"][0]["id"], "remove")
    m.change_note(quote, "edit", "Send Meera and Anu the quote")
    m.change_note(price, "tick")
    _noted(m, nila, _notes(
        decisions=[{"id": "", "text": "Try with one shop first", "from": [4]}],
        tasks=[_task("Send Meera the new quote"), _task("Ask the market office about it", id=office, **{"from": [5]})],
    ))
    assert m.notes["decisions"] == []
    tasks = {t["id"]: t for t in m.notes["tasks"]}
    assert set(tasks) == {quote, price, office}
    assert tasks[quote]["text"] == "Send Meera and Anu the quote"
    assert tasks[price]["done"] and tasks[office]["text"] == "Ask the market office about it"


@pytest.mark.parametrize("raw", ["Sure, here are the notes", "[]", '{"summary": "x"}', '{"decisions": ["a"]}'])
def test_a_bad_reply_is_refused_so_that_another_model_is_asked(raw):
    with pytest.raises(PlannerReplyError):
        meeting.read_notes(raw)
    with pytest.raises(PlannerReplyError):
        meeting.read_answer(raw)


def test_when_the_ai_or_the_voice_fails_she_says_so_and_keeps_every_line(nila):
    m = _start()
    nila.notes, nila.voice = PlannerReplyError("bad"), False
    m.take(LINES[0], "room")
    _wait(lambda: "AI is not answering" in m.public()["trouble"])
    m.take(LINES[1], "call")
    nila.answer = RuntimeError("down")
    m.say("What is the price?")
    _wait(lambda: "voice is not working" in m.public()["trouble"])
    assert [x["text"] for x in m.lines[1:3]] == LINES[:2] and m.status == "listening"
    nila.notes, nila.voice = _notes(), True
    m.say("Nila?")
    _wait(lambda: not m.public()["trouble"])


def test_what_whisper_makes_up_and_her_own_voice_are_not_written_down(nila):
    m = _start()
    nila.words, nila.loudest = "Thank you.", 0.02
    assert m.heard(b"", "room") is None
    nila.words = "Orvima, Nila."
    assert m.heard(b"", "room") is None
    nila.words, nila.loudest = "I'm listening and taking notes that everyone can see.", 0.5
    assert m.heard(b"", "call") is None
    nila.words = "Thank you."
    assert m.heard(b"", "room", 3.0)["text"] == "Thank you."


# ------------------------------------------------------------- the slides --


def test_slides_open_move_and_close(nila):
    m = _start()
    ideas = [{"title": f"Idea {n}", "points": ["a", "b", "c", "d"], "say": f"This is idea {n}."} for n in "ABC"]
    nila.answer = {"say": "Here are three ideas.", "slides": {"title": "Saturdays", "items": ideas}}
    m.take("Nila, show us three ideas for busier Saturdays", "room")
    _wait(lambda: m.slides)
    assert [len(i["points"]) for i in m.slides["items"]] == [3, 3, 3] and all(i["audio"] for i in m.slides["items"])
    for words, at in (("Next.", 1), ("Nila, next", 2), ("next", 2), ("Go back.", 1), ("What comes next week?", 1)):
        m.take(words, "room")
        assert m.slides["at"] == at, words
    m.show(at=99)
    assert m.slides["at"] == 2
    m.take("Stop.", "room")
    assert m.slides is None and m.said is None


# ------------------------------------------------------------- the drafts --


def test_a_mail_is_sent_once_by_the_owner(nila):
    m, draft = _with_draft(nila)
    assert draft["to"] == "meera@example.com" and draft["state"] == "waiting"
    with ThreadPoolExecutor(8) as many:
        results = list(many.map(lambda _: m.change_draft(draft["id"], "send"), range(8)))
    assert len(nila.mails) == 1 and sum(r["ok"] for r in results) == 1 and draft["state"] == "sent"
    assert not m.change_draft(draft["id"], "send", body="again")["ok"] and len(nila.mails) == 1


def test_a_mail_needs_an_address_somebody_gave_and_an_account(nila, monkeypatch):
    m, draft = _with_draft(nila, to="meera@madeup.com")
    assert draft["to"] == ""
    assert "address" in m.change_draft(draft["id"], "send")["error"]
    assert not m.change_draft(draft["id"], "send", to="a@example.com, b@example.com")["ok"]
    monkeypatch.setattr(meeting, "can_send", lambda: False)
    assert "No mail account" in m.change_draft(draft["id"], "send", to="meera@example.com")["error"]
    assert nila.mails == [] and draft["to"] == "meera@example.com"


def test_an_unclear_failure_warns_before_a_second_try(nila):
    m, draft = _with_draft(nila)
    nila.mail_result = {"ok": False, "error": "Connection unexpectedly closed"}
    assert "Sent folder" in m.change_draft(draft["id"], "send")["error"]
    nila.mail_result = {"ok": False, "error": "(535, b'not accepted')"}
    assert "not sent" in m.change_draft(draft["id"], "send")["error"]


def test_drafts_leave_a_gap_for_what_nobody_said(nila):
    nila.draft = {
        "kind": "mail", "to": "Meera", "subject": "Price", "body": "1. It is 120.\n2. Boxes of 48.\nWrite to x@y.com"
    }
    _m, draft = _with_draft(nila, to="Meera")
    assert draft["body"] == "1. It is 120.\n2. Boxes of [48?].\nWrite to [email address]"
    assert "brackets" in draft["note"]


def test_a_new_version_can_not_be_sent_by_a_click_on_the_old_one(nila):
    m, draft = _with_draft(nila)
    nila.answer = {"say": "Here is a shorter one.", "draft": {**nila.draft, "body": "Hi", "task": draft["task_id"]}}
    m.take("Nila, make the mail shorter", "room")
    _wait(lambda: len(m.drafts) == 2)
    assert m.change_draft(draft["id"], "send") == {"ok": False, "error": "This draft is already dropped."}
    assert nila.mails == [] and m.drafts[1]["task_id"] == draft["task_id"]


def test_saving_never_writes_over_a_file(nila, tmp_path):
    m, draft = _with_draft(nila)
    one, two = m.change_draft(draft["id"], "save"), m.change_draft(draft["id"], "save")
    assert one["path"] != two["path"] and len(list((tmp_path / "Documents" / "Orvima").iterdir())) == 2
    with open(one["path"], encoding="utf-8") as file:
        assert file.read().startswith("To: meera@example.com\nSubject: New price\n\nHello Meera,")
    assert not m.change_draft(draft["id"], "send")["ok"] and nila.mails == []


def test_a_quote_asked_for_aloud_is_not_written_twice(nila):
    nila.hold = "notes"  # the answer is quicker than the notes, as it is in a real meeting
    nila.answer = {"say": "I have written it.", "draft": {
        "kind": "mail", "to": "", "subject": "New quote", "body": "Hello Meera, here is the new quote.", "task": ""}}
    m = _start()
    m.take("Nila, write Meera the new quote", "room")
    _wait(lambda: m.drafts)
    assert m.drafts[0]["task_id"] == ""
    said = {"from": [2]}
    nila.notes = _notes(tasks=[_task(**said), _task("Write the plan for the shop", **said)])
    nila.hold = None
    m.take("Good.", "room")
    _wait(lambda: m.notes["tasks"])
    first, other = m.notes["tasks"]
    assert m.drafts[0]["task_id"] == first["id"] != other["id"]
    m.ask_draft(first["id"])
    _wait(lambda: not m._jobs and not m.busy)
    assert len(m.drafts) == 1


def test_the_end_looks_once_more_and_writes_at_most_three_drafts(nila):
    m = _start(LINES)
    names = ("Send Meera the quote", "Write a plan for one shop", "List the market questions", "Summarise the price")
    nila.notes = _notes(tasks=[_task(n, **{"from": [i + 2]}) for i, n in enumerate(names)])
    m.end()
    _wait(lambda: m._worker is None)
    assert len(m.notes["tasks"]) == 4 and len(m.drafts) == 3 and m.status == "ended" and not m.busy


# --------------------------------------------------- the disk and the web --


def test_a_saved_meeting_opens_after_a_restart(nila, monkeypatch, tmp_path):
    m, draft = _with_draft(nila)
    m.change_note(m.notes["tasks"][0]["id"], "tick")
    with m._changed:
        draft["note"] = meeting._SENDING
        m._touch()
    _wait(lambda: not m.busy)
    monkeypatch.setattr(meeting, "_MEETINGS", {})
    again = meeting.find(m.id)
    assert again is not m and again.status == "ended" and again.lines == m.lines and again.notes == m.notes
    assert "Sent folder" in again.drafts[0]["note"]
    assert meeting.recent()[0] == {
        "id": m.id, "title": "Shop meeting", "started": m.started, "status": "ended", "lines": len(m.lines)
    }
    (tmp_path / "meetings" / f"{'a' * 32}.json").write_text("{broken", encoding="utf-8")
    assert meeting.find("a" * 32) is None and len(meeting.recent()) == 1
    for bad in ("../../secrets", "A" * 32, m.id + "\n", ""):
        assert meeting.find(bad) is None
    m.end()
    _wait(lambda: m._worker is None)


def _wav():
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes(b"\0\0" * 1600)
    return out.getvalue()


def test_the_routes_are_the_owners_alone(nila, monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "owner-token")
    client = TestClient(create_app())
    base = f"/api/meeting/{'a' * 32}"
    for method, path in (
        ("GET", "/api/meeting"), ("POST", "/api/meeting"), ("GET", base), ("POST", f"{base}/heard"),
        ("POST", f"{base}/say"), ("POST", f"{base}/notes/d1"), ("POST", f"{base}/slides"), ("POST", f"{base}/drafts"),
        ("POST", f"{base}/drafts/w1"), ("POST", f"{base}/end"),
    ):
        assert client.request(method, path, json={}).status_code == 401, path

    client.headers["X-Orvima-Token"] = "owner-token"
    made = client.post("/api/meeting", json={"title": "Shop meeting"})
    assert made.status_code == 201
    base = f"/api/meeting/{made.json()['meeting']['id']}"
    assert set(made.json()["meeting"]) == {
        "id", "title", "status", "busy", "rev", "started", "lines", "notes", "said", "slides", "drafts", "can_send",
        "trouble", "online",
    }
    nila.words = LINES[0]
    got = client.post(f"{base}/heard", files={"file": ("a.wav", _wav())}, data={"who": "call", "at": "0.5"}).json()
    assert got["line"]["who"] == "call" and got["line"]["text"] == LINES[0]
    big = {"file": ("a.wav", b"x" * (api_meeting.MAX_SOUND + 1))}
    assert client.post(f"{base}/heard", files=big).status_code == 413
    assert client.post(f"{base}/say", json={"text": "What is the price?"}).json()["line"]["who"] == "typed"
    assert client.post(f"{base}/notes/d99", json={"act": "remove"}).status_code == 404
    assert client.post(f"{base}/drafts", json={"task_id": "t99"}).status_code == 404
    assert client.post(f"{base}/drafts/w99", json={"act": "send"}).status_code == 404
    assert client.post(f"{base}/slides", json={"close": True}).json()["ok"]
    assert client.post(f"{base}/end").json()["meeting"]["status"] == "ended"
    assert client.post(f"{base}/heard", files={"file": ("a.wav", _wav())}).status_code == 409
    assert len(client.get("/api/meeting").json()["meetings"]) == 1

    monkeypatch.setattr(api_meeting, "PAGE", tmp_path / "meeting.html")
    assert client.get("/meeting").status_code == 503
    (tmp_path / "meeting.html").write_text("<h1>Nila</h1>", encoding="utf-8")
    page = client.get("/meeting")
    assert page.text == "<h1>Nila</h1>" and page.headers["X-Frame-Options"] == "DENY"


def test_the_ear_is_told_her_name(monkeypatch):
    from orvima import voice_call

    seen = []
    pytest.importorskip("faster_whisper")
    loud = io.BytesIO()
    with wave.open(loud, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes((b"\x00\x40" * 40 + b"\x00\xc0" * 40) * 100)
    model = SimpleNamespace(
        transcribe=lambda _a, **o: seen.append(o["hotwords"]) or ([SimpleNamespace(text=" Hi ")], SimpleNamespace())
    )
    monkeypatch.setattr(voice_call, "_get_whisper_model", lambda: model)
    words, loudest, seconds = meeting._hear(loud.getvalue())
    assert words == "Hi" and loudest > 0.3 and seconds == pytest.approx(0.5, abs=0.05)
    assert seen == ["Orvima Nila"] and meeting._hear(_wav())[0] == ""
    with pytest.raises(ValueError):
        meeting._hear(b"not sound")


def test_two_threads_never_think_for_one_meeting(nila):
    m = _start(LINES)
    names = [t.name for t in threading.enumerate() if t.name == f"meeting-{m.id[:8]}"]
    assert len(names) == 1


def test_a_phone_that_has_the_newest_meeting_is_not_sent_it_again(nila, monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "owner-token")
    client = TestClient(create_app())
    m = _start(LINES)
    m.end()
    _wait(lambda: m._worker is None)
    path = f"/api/meeting/{m.id}"
    assert client.get(path, params={"rev": m.rev}).status_code == 401
    client.headers["X-Orvima-Token"] = "owner-token"
    assert client.get(path, params={"rev": m.rev}).json() == {"ok": True, "rev": m.rev}
    assert client.get(path, params={"rev": m.rev - 1}).json()["meeting"]["rev"] == m.rev
    assert client.get(path).json()["meeting"]["rev"] == m.rev


def test_a_piece_of_sound_sent_twice_is_one_line(nila, monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "owner-token")
    client = TestClient(create_app(), headers={"X-Orvima-Token": "owner-token"})
    base = f"/api/meeting/{client.post('/api/meeting', json={}).json()['meeting']['id']}"
    nila.words = LINES[0]

    def post(piece):
        file = {"file": ("a.wav", _wav())}
        return client.post(f"{base}/heard", files=file, data={"piece": piece} if piece else {}).json()["line"]["id"]

    with ThreadPoolExecutor(4) as several:  # the first may still be at work when the phone tries again
        assert len(set(several.map(post, ["one"] * 4))) == 1
    assert len({post("one"), post("two"), post(""), post("")}) == 4
