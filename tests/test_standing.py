"""Standing jobs: when they run, what they may touch, when they speak up, what is remembered."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from orvima import crew, mail, notify, standing
from orvima.api import create_app
from orvima.crew import BadPlan, read_plan


@pytest.fixture(autouse=True)
def _own_file(monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_STANDING_DB", str(tmp_path / "standing.sqlite3"))
    monkeypatch.setenv("ORVIMA_NOTIFY", "0")
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")


class Pool:
    """A pretend model: splits into one think task, and decides what to tell from a list."""

    def __init__(self, *verdicts, answer="rain at 5"):
        self.verdicts, self.answer, self.asked = list(verdicts), answer, []

    def ask(self, system, user, *, stopped=None, parse=str):
        self.asked.append((system, user))
        if system == standing._TELL_PROMPT:
            said = self.verdicts.pop(0)
            if isinstance(said, Exception):
                raise said
            return parse(json.dumps(said))
        return parse(json.dumps({"tasks": [{"id": "a", "kind": "think", "goal": "look"}]}))

    def call(self, fn, *, stopped=None, **_):
        slot = SimpleNamespace(service=SimpleNamespace(title="T"), model="m")
        slot.planner = lambda **_k: SimpleNamespace(reply=self._reply)
        return fn(slot), slot

    def _reply(self, system, user):
        self.asked.append((system, user))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _keeper(pool):
    told = []
    gate = SimpleNamespace(pending=lambda: [])
    return standing.Keeper(pool=lambda: pool, store=None, gate=lambda: gate, tell=told.append), told


def _run(keeper, job):
    standing.run_soon(job["id"])
    for thread in keeper.tick():
        thread.join(10)


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("every 2 hours", "2026-12-24 12:00"), ("hourly", "2026-12-24 11:00"),
        ("every 15 minutes", "2026-12-24 10:15"),
        ("weekdays 8am", "2026-12-25 08:00"), ("daily 18:30", "2026-12-24 18:30"),
        ("weekends at 9", "2026-12-26 09:00"),
        ("Monday and Thursday at 9:15pm", "2026-12-24 21:15"), ("every monday 09:00", "2026-12-28 09:00"),
        ("every morning", "2026-12-25 08:00"), ("every day at 12am", "2026-12-25 00:00"),
        ("thursday 10:00", "2026-12-31 10:00"),
    ],
)
def test_when(said, expected):
    now = datetime(2026, 12, 24, 10, 0)  # a Thursday
    got = standing.next_time(standing.read_when(said), now.timestamp())
    assert datetime.fromtimestamp(got).strftime("%Y-%m-%d %H:%M") == expected


@pytest.mark.parametrize(
    "said", ["every 5 minutes", "daily", "friday 25:00", "daily 13pm", "sometimes", "", "every 0 hours"]
)
def test_a_time_that_makes_no_sense_is_refused(said):
    with pytest.raises(ValueError):
        standing.read_when(said)


def test_a_due_job_is_given_out_once_and_a_missed_one_runs_once():
    job = standing.add_job("every 2 hours", "x")
    assert standing._claim_due(time.time()) == []
    late = time.time() + 9 * 3600
    assert [j["id"] for j in standing._claim_due(late)] == [job["id"]]
    assert standing._claim_due(late) == []
    assert standing.jobs()[0]["next_at"] == pytest.approx(late + 7200)


def test_it_speaks_up_only_when_there_is_something_to_say():
    tell = {"tell": True, "title": "Rain at 5", "body": "Take a coat."}
    pool = Pool(tell, {"tell": False}, {"tell": True, "title": "Clear now"})
    keeper, told = _keeper(pool)
    job = standing.add_job("hourly", "say when rain is coming")
    for _ in range(3):
        _run(keeper, job)
    assert [t["title"] for t in told] == ["Rain at 5", "Clear now"]
    assert [n["title"] for n in standing.news()] == ["Clear now", "Rain at 5"]
    assert len(standing.news(everything=True)) == 3
    asked = [user for system, user in pool.asked if system == standing._TELL_PROMPT]
    assert "nothing yet" in asked[0] and "Take a coat." in asked[1] and "Take a coat." in asked[2]


def test_the_same_trouble_is_told_once_and_again_after_it_worked():
    pool = Pool(*[{"tell": False}] * 2, answer=RuntimeError("site down"))
    keeper, told = _keeper(pool)
    job = standing.add_job("hourly", "x")
    _run(keeper, job), _run(keeper, job)
    assert len(told) == 1 and "site down" in told[0]["body"]
    pool.answer = "fine"
    _run(keeper, job)
    pool.answer = RuntimeError("site down")
    _run(keeper, job)
    assert len(told) == 2


def test_with_no_verdict_the_result_is_told_anyway():
    keeper, told = _keeper(Pool(RuntimeError("busy")))
    _run(keeper, standing.add_job("hourly", "x"))
    assert told[0]["body"] == "rain at 5"


def test_a_job_only_looks_unless_given_more(monkeypatch):
    seen = []

    class Quick(crew.Crew):
        def start(self):
            seen.append(self.kinds)
            self.tasks, self.status, self.ended = [], "done", 1.0
            return self

    monkeypatch.setattr(standing, "Crew", Quick)
    keeper, _ = _keeper(Pool({"tell": False}, {"tell": False}))
    _run(keeper, standing.add_job("hourly", "x"))
    standing.remove_job(1)
    _run(keeper, standing.add_job("hourly", "x", ["mail"]))
    assert seen == [("research", "think"), ("research", "think", "mail")]
    with pytest.raises(ValueError):
        standing.add_job("hourly", "x", ["desktop"])
    with pytest.raises(BadPlan):
        read_plan([{"id": "a", "kind": "desktop", "goal": "g"}], standing.LOOKS)


def test_what_a_mail_says_cannot_reach_a_task_that_opens_pages():
    kinds = ("mail", "think", "research")
    mails = {"id": "m", "kind": "mail", "goal": "g"}
    think = {"id": "t", "kind": "think", "goal": "g", "needs": ["m"]}
    alone = {"id": "r", "kind": "research", "goal": "g"}
    assert len(read_plan([mails, think, alone], kinds)) == 3
    for needs in (["m"], ["t"]):
        with pytest.raises(BadPlan):
            read_plan([{**alone, "needs": needs}, think, mails], kinds)
    with pytest.raises(BadPlan):  # nobody asked for mail to be read
        read_plan([mails])


def test_mail_is_read_without_marking_it(monkeypatch):
    class Box:
        def __init__(self, *_a, **_k): ...
        def login(self, *_a): ...
        def logout(self): ...
        def search(self, *_a): return "OK", [b""]
        def select(self, _box, readonly=False): Box.readonly = readonly

    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", Box)
    assert mail.mail_read(user="a@example.com", password="x", host="h")["ok"]
    assert Box.readonly is True


def test_memory_is_what_you_told_it_and_goes_when_you_say():
    fact = standing.remember("  I live   in Pune ")
    pool = Pool({"tell": False}, {"tell": False})
    keeper, _ = _keeper(pool)
    job = standing.add_job("hourly", "weather")
    _run(keeper, job)
    assert sum("I live in Pune" in user for _, user in pool.asked) == 2  # the split and the thinking
    assert standing.forget(fact["id"]) and not standing.facts() and not standing.forget(fact["id"])
    pool.asked.clear()
    _run(keeper, job)
    assert not any("Pune" in user for _, user in pool.asked)
    for bad in ("", "x" * 501):
        with pytest.raises(ValueError):
            standing.remember(bad)


def test_pausing_skips_what_was_missed():
    job = standing.add_job("hourly", "x")
    standing.pause_job(job["id"], True)
    assert not standing._claim_due(time.time() + 99999) and not standing.run_soon(job["id"])
    standing.pause_job(job["id"], False)
    assert standing.jobs()[0]["next_at"] > time.time()


def test_a_question_reaches_you_while_the_job_waits(monkeypatch):
    asking = SimpleNamespace(session_id="s1", id="q1", reason="it wants to press Send")

    class Asking(crew.Crew):
        def start(self):
            self.tasks = [crew.Task("a", "browser", "g", status="done", session_id="s1", result="sent")]
            return self

    monkeypatch.setattr(standing, "Crew", Asking)
    told, box = [], []
    gate = SimpleNamespace(pending=lambda: [asking])

    def tell(row):
        told.append(row)
        box[0].status, box[0].ended = "done", 1.0

    made = Asking.__init__

    def keep(self, *a, **k):
        made(self, *a, **k)
        box.append(self)

    monkeypatch.setattr(Asking, "__init__", keep)
    keeper = standing.Keeper(pool=lambda: Pool({"tell": False}), store=None, gate=lambda: gate, tell=tell)
    _run(keeper, standing.add_job("hourly", "x", ["browser"]))
    assert [t["kind"] for t in told] == ["needs_you"] and "press Send" in told[0]["body"]


def test_over_http():
    client = TestClient(create_app())
    job = client.post("/api/standing", json={"when": "daily 8am", "goal": "brief", "uses": ["mail"]}).json()["job"]
    assert client.get("/api/standing").json()["jobs"][0]["uses"] == ["mail"]
    assert client.post("/api/standing", json={"when": "whenever", "goal": "x"}).status_code == 400
    assert client.post(f"/api/standing/{job['id']}/pause").json()["ok"]
    assert client.delete(f"/api/standing/{job['id']}").json()["ok"]
    assert client.delete(f"/api/standing/{job['id']}").status_code == 404
    fact = client.post("/api/memory", json={"text": "tea, not coffee"}).json()["fact"]
    assert client.get("/api/memory").json()["facts"][0]["text"] == "tea, not coffee"
    assert client.delete(f"/api/memory/{fact['id']}").json()["ok"]
    assert client.get("/api/inbox").json()["news"] == []


@pytest.mark.parametrize("path", ["/api/standing", "/api/inbox", "/api/memory", "/api/live"])
def test_only_the_owner_sees_any_of_it(monkeypatch, path):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "a-long-test-token-for-the-owner")
    assert TestClient(create_app(), client=("203.0.113.9", 1)).get(path).status_code in (401, 403)


def test_the_commands(capsys):
    from orvima.cli import main

    assert main(["every", "weekdays 08:00", "a brief", "--mail"]) == 0
    assert "sends it to the free AI services" in capsys.readouterr().out
    assert main(["every", "now and then", "x"]) == 2
    assert main(["jobs"]) == 0 and main(["jobs", "remove", "1"]) == 0 and main(["jobs", "run", "1"]) == 1
    assert main(["remember", "tea"]) == 0 and main(["forget", "1"]) == 0 and main(["forget", "1"]) == 1
    assert main(["inbox"]) == 0
    assert "nothing new" in capsys.readouterr().out


def test_the_inbox_marks_only_what_it_showed(capsys):
    from orvima.cli import main

    for n in range(60):
        standing._record({"id": 1}, "news", f"news {n}", "")
    assert main(["inbox"]) == 0
    assert "news 59" in capsys.readouterr().out
    assert [r["title"] for r in standing.news()] == [f"news {n}" for n in range(9, -1, -1)]


@pytest.mark.skipif(os.name == "nt", reason="file modes")
def test_nobody_else_on_the_computer_can_read_it():
    standing.remember("tea")
    assert standing._path().stat().st_mode & 0o077 == 0


def test_a_notification_keeps_its_words_out_of_the_command(monkeypatch):
    monkeypatch.delenv("ORVIMA_NOTIFY")
    ran = []

    def fake(command, **options):
        ran.append((command, options["env"]))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(notify.subprocess, "run", fake)
    monkeypatch.setattr(notify.os, "name", "nt")
    assert notify.notify("$(calc)\n';x", "b" * 900)
    command, env = ran[0]
    assert not any("calc" in part for part in command)
    assert env["ORVIMA_TITLE"] == "$(calc) ';x" and len(env["ORVIMA_BODY"]) == 200


def test_the_same_thing_is_remembered_once():
    first = standing.remember("Closed on Sundays")
    assert standing.remember("closed on  sundays")["id"] == first["id"]
    assert len(standing.facts()) == 1
