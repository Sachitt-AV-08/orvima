"""The owner's record of work: what is kept, what is not, and that it never gets in the way."""
from __future__ import annotations

import csv
import io
import sqlite3
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from orvima import crew, device_approvals, standing, work_record
from orvima.api import create_app
from orvima.sentinel_gate import make_gate

SURE = SimpleNamespace(risk="high", reason="It sends a message")


@pytest.fixture(autouse=True)
def _own_file(monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_WORK_DB", str(tmp_path / "work.sqlite3"))
    monkeypatch.setenv("ORVIMA_STANDING_DB", str(tmp_path / "standing.sqlite3"))
    monkeypatch.setenv("ORVIMA_NOTIFY", "0")
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    monkeypatch.delenv("ORVIMA_WORK_RECORD", raising=False)


@pytest.fixture
def web():
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _one():
    (job,) = work_record.jobs()
    return job


def test_a_job_its_question_and_the_answer():
    job = work_record.begin("send Meera the October invoice", "pc")
    with work_record.working_on(job):
        held = device_approvals.hold("desktop_click", {"target_label": "Send"}, SURE, lambda: {"ok": True})
    assert _one()["asks"][0]["answer"] == ""
    device_approvals.answer(held["approval_id"], True)
    work_record.finish(job, {"ok": True, "summary": "Sent."})
    got = _one()
    assert (got["status"], got["result"], got["where"]) == ("done", "Sent.", "On this computer")
    assert [(a["what"], a["answer"]) for a in got["asks"]] == [("click “Send”", "yes")]


def test_a_question_outside_any_job_is_not_written_down():
    held = device_approvals.hold("desktop_click", {"target_label": "Send"}, SURE, lambda: {"ok": True})
    device_approvals.answer(held["approval_id"], True)
    assert work_record.jobs() == []


def test_a_question_the_run_dropped_itself_is_not_the_owners_no():
    job = work_record.begin("x", "pc")
    with work_record.working_on(job):
        held = device_approvals.hold("desktop_click", {}, SURE, lambda: {"ok": True})
    device_approvals.answer(held["approval_id"], False, by_owner=False)
    assert _one()["asks"][0]["answer"] == ""


def test_the_browser_gate_is_noted_too():
    gate = make_gate()
    job = work_record.begin("buy milk", "browser")
    with work_record.working_on(job):
        asked = gate.request_approval("s", "browse_click", {"target_label": "Pay ₹60"}, SURE)
    gate.resolve(asked, False)
    assert [(a["what"], a["answer"]) for a in _one()["asks"]] == [("click “Pay ₹60”", "no")]


@pytest.mark.parametrize(
    ("said", "hidden"),
    [
        ("log in, the password is Tiger@99 please", "Tiger@99"), ("my pin: 4821", "4821"),
        ("use sk-abcdefghijklmnop1234", "sk-abcdefghijklmnop1234"), ("pay with 4111 1111 1111 1111", "4111"),
    ],
)
def test_secrets_in_a_request_are_not_kept(said, hidden):
    job = work_record.begin(said, "pc")
    work_record.finish(job, {"ok": True, "summary": said})
    assert hidden not in str(_one()) and "(hidden)" in _one()["goal"]


def test_what_was_typed_is_not_kept():
    job = work_record.begin("x", "pc")
    with work_record.working_on(job):
        device_approvals.hold("desktop_type", {"text": "private words", "target_label": "Note"}, SURE, dict)
    assert _one()["asks"][0]["what"] == "type something"


def test_time_given_back_is_the_owners_number_minus_the_time_it_took():
    job = work_record.begin("x", "pc")
    work_record.finish(job, {"ok": True})
    with sqlite3.connect(work_record._path()) as db:
        db.execute("UPDATE work SET seconds = 120")
    assert _one()["saved_seconds"] is None and work_record.totals([_one()])["saved_seconds"] == 0
    assert work_record.by_hand(job, 15) and _one()["saved_seconds"] == 780
    work_record.by_hand(job, 1)
    assert _one()["saved_seconds"] == -60  # slower than by hand counts against it
    work_record.by_hand(job, None)
    assert _one()["saved_seconds"] is None
    with pytest.raises(ValueError, match="minutes"):
        work_record.by_hand(job, -5)


def test_a_job_that_failed_gives_no_time_back():
    job = work_record.begin("x", "pc")
    work_record.finish(job, {"ok": False, "error": "no window"})
    work_record.by_hand(job, 60)
    assert _one()["status"] == "failed" and _one()["saved_seconds"] is None


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        ({"ok": False, "denied": True}, "refused"), ({"ok": False, "cancelled": True}, "stopped"),
        ({"status": "partly_done"}, "partly_done"), ({"ok": False, "blocked_by_sentinel": True}, "working"),
    ],
)
def test_how_it_ended(outcome, status):
    work_record.finish(work_record.begin("x", "pc"), outcome)
    assert _one()["status"] == status


def test_a_job_left_behind_is_not_shown_as_running():
    job = work_record.begin("x", "pc")
    with sqlite3.connect(work_record._path()) as db:
        db.execute("UPDATE work SET at = at - 90000")
    assert _one()["status"] == "cut_off"
    with sqlite3.connect(work_record._path()) as db:
        db.execute("INSERT INTO asks VALUES ('q', ?, ?, 'click', '')", (job, time.time() - 400))
    assert _one()["status"] == "no_answer"


def test_a_broken_file_does_not_stop_the_work(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ORVIMA_WORK_DB", str(tmp_path))  # a folder
    job = work_record.begin("x", "pc")
    with work_record.working_on(job):
        held = device_approvals.hold("desktop_click", {}, SURE, lambda: {"ok": True, "did": 1})
    assert device_approvals.answer(held["approval_id"], True) == {"ok": True, "did": 1}
    work_record.finish(job, {"ok": True})
    assert "work record" in capsys.readouterr().out


def test_turned_off_nothing_is_written(web, monkeypatch):
    assert web.post("/api/work/keep", json={"on": False}).json()["keeping"] is False
    assert work_record.begin("x", "pc") == "" and web.get("/api/work").json()["jobs"] == []
    web.post("/api/work/keep", json={"on": True})
    monkeypatch.setenv("ORVIMA_WORK_RECORD", "0")
    assert work_record.begin("x", "pc") == ""


def test_deleting_leaves_nothing_in_the_file(web):
    job = work_record.begin("something quite private", "pc")
    work_record.begin("another", "pc")
    assert web.delete(f"/api/work/{job}").json()["ok"] and web.delete(f"/api/work/{job}").status_code == 404
    assert b"quite private" not in work_record._path().read_bytes()
    assert web.delete("/api/work").json()["deleted"] == 1 and work_record.jobs() == []


def test_the_spreadsheet_opens_safely_and_reads_well(web):
    work_record.finish(work_record.begin('=HYPERLINK("http://x")', "pc"), {"ok": True, "summary": "₹4,500 எழுதியது"})
    got = web.get("/api/work/sheet")
    assert got.headers["content-type"].startswith("text/csv") and got.content.startswith(b"\xef\xbb\xbf")
    head, row = csv.reader(io.StringIO(got.content.decode("utf-8-sig")))
    assert row[1].startswith("'=") and row[4] == "₹4,500 எழுதியது" and len(head) == len(row)


@pytest.mark.parametrize("path", ["/api/work", "/api/work/sheet", "/api/work/learned"])
def test_nobody_else_reads_it(path, monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "s3cret-s3cret-s3cret")
    web = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    assert web.get(path).status_code in (401, 403)
    assert web.get(path, headers={"X-Orvima-Token": "s3cret-s3cret-s3cret"}).status_code == 200


def test_a_pc_job_that_waits_for_a_yes_ends_after_it(web, monkeypatch):
    from orvima import remote_desktop

    def later():
        time.sleep(0.12)
        return {"ok": True, "summary": "Sent."}

    monkeypatch.setattr(
        remote_desktop, "run_remote_brain_goal",
        lambda *_a, **_k: device_approvals.hold("desktop_click", {"target_label": "Send"}, SURE, later),
    )
    held = web.post("/api/remote/brain", json={"peer_id": "local:desktop", "goal": "send it"}).json()
    assert _one()["status"] == "working"
    web.post(f"/api/device/approvals/{held['approval_id']}", json={"approved": True})
    got = _one()
    assert got["status"] == "done" and got["result"] == "Sent." and got["asks"][0]["answer"] == "yes"
    assert got["seconds"] > 0
    listed = web.get("/api/work").json()
    assert listed["totals"] == {
        "jobs": 1, "done": 1, "asked": 1, "yes": 1, "no": 0, "saved_seconds": 0, "with_a_number": 0,
    }


class Pool:
    def ask(self, _system, _user, *, stopped=None, parse=str):
        return parse('{"tasks": [{"id": "a", "kind": "think", "goal": "look"}]}')

    def call(self, fn, *, stopped=None, **_):
        slot = SimpleNamespace(service=SimpleNamespace(title="T"), model="m")
        slot.planner = lambda **_k: SimpleNamespace(reply=lambda *_a: "rain at 5")
        return fn(slot), slot


def test_a_split_job_and_a_regular_one_are_told_apart():
    crew.Crew("two things", pool=Pool(), store=None, gate=make_gate()).run()
    assert _one()["kind"] == "parts" and _one()["result"] == "rain at 5"
    gate = SimpleNamespace(pending=lambda: [])
    keeper = standing.Keeper(pool=lambda: Pool(), store=None, gate=lambda: gate, tell=lambda _r: None)
    standing.run_soon(standing.add_job("hourly", "say when it rains")["id"])
    for thread in keeper.tick():
        thread.join(10)
    assert work_record.jobs()[0]["kind"] == "regular" and work_record.jobs()[0]["status"] == "done"


def test_two_jobs_at_once_keep_their_own_questions():
    ready = threading.Barrier(2)

    def go(name):
        with work_record.working_on(work_record.begin(name, "pc")):
            ready.wait(5)
            device_approvals.hold("desktop_click", {"target_label": name}, SURE, dict)

    threads = [threading.Thread(target=go, args=(n,)) for n in ("one", "two")]
    [t.start() for t in threads], [t.join(5) for t in threads]
    assert all(j["asks"][0]["what"] == f"click “{j['goal']}”" for j in work_record.jobs())
