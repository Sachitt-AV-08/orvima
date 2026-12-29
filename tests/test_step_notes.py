"""What Orvima learns from its own jobs, and what it must never keep or change."""

from __future__ import annotations

import sqlite3

import pytest

from orvima import pool as pool_mod
from orvima import remote_desktop as rd
from orvima import step_notes, work_record
from orvima.pool import SERVICES, ModelPool, Slot

FIRST, SECOND = (Slot(SERVICES[i], "k", f"m{i}", True, 0, seconds=1.0) for i in (0, 1))
SECOND.rank = 1


@pytest.fixture(autouse=True)
def own_file(monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_WORK_DB", str(tmp_path / "work.sqlite3"))
    monkeypatch.delenv("ORVIMA_WORK_RECORD", raising=False)
    monkeypatch.delenv("ORVIMA_LEARN", raising=False)
    step_notes._known.clear()
    step_notes._left_out.clear()
    yield
    step_notes._known.clear()


def job(brain, fits, times=1, *, app="winword", picture=False, status="done", seconds=1.0, name="Bold", kind="button"):
    job_id = work_record.begin("a job", "pc")
    with step_notes.taking(job_id):
        for _ in range(times):
            step_notes.decided(brain, app, picture, seconds)
            step_notes.did("desktop_click", {"target_label": name}, fits, kind)
    work_record.finish(job_id, {"status": status})
    return job_id


def rows():
    with sqlite3.connect(work_record._path()) as db:
        return db.execute("SELECT app, step, name, brain, fits FROM notes").fetchall()


def test_a_step_is_noted_with_who_decided_it():
    job("A m", True)
    assert rows() == [("winword", "click", "Bold", "A m", 1)]


def test_nothing_typed_and_no_name_of_a_person_file_or_page_is_kept():
    job_id = work_record.begin("a job", "pc")
    with step_notes.taking(job_id):
        step_notes.decided("A m", "winword", False, 1.0)
        step_notes.did("desktop_type", {"text": "my secret", "target_label": "my secret"}, True)
        step_notes.did("desktop_click", {"target_label": "Anu Rao"}, True, "list item")
        step_notes.did("desktop_click", {"target_label": "taxes.docx"}, True, "tab")
        step_notes.decided("A m", "whatsapp", False, 1.0)
        step_notes.did("desktop_click", {"target_label": "Anu Rao"}, True, "button")
        step_notes.decided("A m", "msedge", False, 1.0)
        step_notes.did("desktop_click", {"target_label": "Bank of Anu"}, True, "button")
    assert len(rows()) == 5 and {r[2] for r in rows()} == {""}
    assert b"secret" not in work_record._path().read_bytes() and b"Anu" not in work_record._path().read_bytes()


def test_a_right_step_counts_only_when_its_job_ended_well():
    job("A m", True, 5, status="stopped")
    assert step_notes.standing("winword", False) == {}
    step_notes._known.clear()
    job("A m", True, 5)
    job("A m", False, 1, status="failed")
    assert step_notes.standing("winword", False)["A m"][:2] == (5, 6)


def test_too_few_steps_change_nothing_and_another_app_helps_out():
    job("A m", False, step_notes.ENOUGH - 1)
    assert step_notes.standing("winword", False) == {}
    job("A m", True, 6, app="excel")
    assert step_notes.standing("excel", False)["A m"].right == 6
    assert step_notes.standing("winword", False)["A m"].steps == 10, "all apps together, for want of enough here"
    assert step_notes.standing("winword", True) == {}, "pictures are another matter"


def test_the_one_that_does_well_in_this_app_is_asked_first():
    pool = ModelPool([FIRST, SECOND])
    ask = lambda **about: pool.call(lambda s: s.name, timed=False, **about)[0]  # noqa: E731
    assert ask(about="winword") == FIRST.name
    job(FIRST.name, False, 6)
    job(SECOND.name, True, 6)
    assert ask(about="winword") == SECOND.name
    assert ask() == FIRST.name, "nobody said which app"


def test_learning_never_sends_a_picture_to_one_that_gets_none():
    blind = Slot(SERVICES[1], "k", "blind", False, 0, seconds=0.1)
    job(blind.name, True, 20, picture=True)
    job(FIRST.name, False, 20, picture=True)
    assert ModelPool([FIRST, blind]).call(lambda s: s.name, picture=True, timed=False, about="winword")[0] == FIRST.name


def test_one_that_did_badly_is_still_there_when_the_other_is_down():
    job(FIRST.name, False, 20)
    first, second = (Slot(SERVICES[i], "k", f"m{i}", True, 0) for i in (0, 1))

    def ask(slot):
        if slot is second:
            raise pool_mod.PlannerReplyError("no")
        return slot.name

    assert ModelPool([first, second]).call(ask, about="winword")[0] == first.name


class Own:
    model, ready = "small", True

    def __init__(self, says):
        self.says, self.asked = says, 0

    def decide(self, *_):
        self.asked += 1
        return self.says


def test_the_one_on_this_computer_is_left_out_where_it_is_no_help_but_tried_again():
    own = Own(None)
    ask = lambda app: rd._own_answer(own, "g", [], {"controls": []}, app)  # noqa: E731
    job_id = work_record.begin("a job", "pc")
    with step_notes.taking(job_id):
        for _ in range(6):
            ask("excel")
    work_record.finish(job_id, {"status": "done"})
    assert own.asked == 6
    for _ in range(step_notes.TRY_AGAIN):
        ask("excel")
    assert own.asked == 7, "once in every few times"


def test_the_owner_can_turn_it_off_read_it_and_delete_it():
    first = job("A m", True, 5)
    (said,) = step_notes.learned()
    assert said["app"] == "winword" and said["right"] == said["steps"] == 5 and said["counts"]
    step_notes.learn(False)
    job("A m", True, 5)
    assert len(rows()) == 5 and step_notes.standing("winword", False) == {}
    step_notes.learn(True)
    work_record.forget(first)
    assert rows() == [], "a deleted job takes its notes with it"
    job("A m", True, 2)
    assert step_notes.forget() == 2 and work_record.jobs(), "the jobs stay"


def test_no_job_record_means_no_notes(monkeypatch):
    monkeypatch.setenv("ORVIMA_WORK_RECORD", "0")
    job("A m", True, 5)
    monkeypatch.delenv("ORVIMA_WORK_RECORD")
    assert work_record.jobs() == [] and rows() == []


def test_a_file_that_cannot_be_written_never_stops_a_job(monkeypatch, tmp_path):
    job_id = work_record.begin("a job", "pc")
    with step_notes.taking(job_id):
        step_notes.decided("A m", "winword", False, 1.0)
        step_notes.did("desktop_click", {}, True)
        monkeypatch.setenv("ORVIMA_WORK_DB", str(tmp_path))  # a folder
    assert step_notes.standing("other", False) == {}


def test_the_owner_reads_and_deletes_it_over_the_app_too(monkeypatch):
    from fastapi.testclient import TestClient

    from orvima.api import create_app

    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)
    web = TestClient(create_app())
    job("A m", True, 5)
    assert web.get("/api/work/learned").json()["learned"][0]["right"] == 5
    assert web.post("/api/work/learn", json={"on": False}).json()["learning"] is False
    assert web.delete("/api/work/learned").json()["deleted"] == 5 and rows() == []
