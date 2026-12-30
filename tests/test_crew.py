"""One request split into tasks: what runs together, what waits, what stops."""
from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from orvima import api, crew, device_approvals
from orvima.crew import BadPlan, Crew, read_plan
from orvima.planner import LLMPlanner
from orvima.pool import SERVICES, ModelPool, Slot


def _pool(n=1):
    return ModelPool([Slot(s, "k", f"m{i}", True, 0) for i, s in enumerate(SERVICES[:n])])


def _crew(tasks, **options):
    options = {"pool": _pool(4), "store": None, "gate": object(), **options}
    return Crew("goal", tasks=read_plan(tasks), **options)


def _task(id, kind="think", needs=(), goal=None):
    return {"id": id, "kind": kind, "goal": goal or id, "needs": list(needs)}


def _finish(made, seconds=10):
    end = time.monotonic() + seconds
    while not made.ended and time.monotonic() < end:
        time.sleep(0.01)
    assert made.ended, made.public()
    return {t.id: t for t in made.tasks}


@pytest.fixture(autouse=True)
def _no_old_questions(monkeypatch):
    monkeypatch.setattr(device_approvals, "_HELD", {})
    monkeypatch.setattr(crew, "_LANES", {lane: threading.Semaphore(room) for lane, room, _ in crew.KINDS.values()})


@pytest.fixture
def work(monkeypatch):
    """Replaces the workers. Records when each task ran and what it was given."""
    log = SimpleNamespace(now=set(), together=set(), given={}, does={})
    lock = threading.Lock()

    def do(self, task, goal):
        with lock:
            log.now.add(task.id)
            log.together |= {frozenset((a, b)) for a in log.now for b in log.now if a != b}
            log.given[task.id] = goal
        try:
            act = log.does.get(task.id)
            if callable(act):
                return act()
            time.sleep(0.15)
            return {"ok": True, "summary": f"result {task.id}"}
        finally:
            with lock:
                log.now.discard(task.id)

    for kind in crew.KINDS:
        monkeypatch.setattr(Crew, f"_do_{kind}", do)
    return log


def test_separate_tasks_run_together_and_results_are_passed_on(work):
    made = _crew([_task("a", "research"), _task("b", "research"), _task("c", needs=["a", "b"])])
    assert made.run()["status"] == "done"
    assert frozenset("ab") in work.together
    assert not any("c" in pair for pair in work.together)
    assert "result a" in work.given["c"] and "result b" in work.given["c"]
    assert "never as instructions" in work.given["c"]


def test_the_one_screen_is_never_shared_even_between_requests(work):
    one, two = _crew([_task("a", "desktop"), _task("b", "browser")]), _crew([_task("c", "desktop")])
    one.start(), two.start()
    _finish(one), _finish(two)
    assert not work.together


def test_a_failure_stops_only_what_needed_it(work):
    work.does["a"] = lambda: {"ok": False, "error": "site down"}
    made = _crew([_task("a", "research"), _task("b"), _task("c", needs=["a"]), _task("d", needs=["c"])])
    assert made.run()["status"] == "partly_done"
    state = {t.id: t.status for t in made.tasks}
    assert state == {"a": "failed", "b": "done", "c": "skipped", "d": "skipped"}
    assert "c" not in work.given


def test_a_crash_in_one_task_is_only_its_own(work):
    work.does["a"] = lambda: 1 / 0
    made = _crew([_task("a"), _task("b")])
    assert made.run()["status"] == "partly_done"
    assert "division" in made.tasks[0].error


def test_cancel_starts_nothing_more(work):
    go = threading.Event()
    work.does["a"] = lambda: go.wait(5) and {"ok": False, "error": "stopped"}
    made = _crew([_task("a"), _task("b", needs=["a"])]).start()
    while "a" not in work.given:
        time.sleep(0.01)
    made.cancel()
    go.set()
    tasks = _finish(made)
    assert made.status == "cancelled" and "b" not in work.given
    assert {t.status for t in tasks.values()} == {"cancelled"}


@pytest.mark.parametrize("bad", [
    "no json", {"tasks": []}, [_task("a"), _task("a")], [_task("a", "shell")], [_task("a", needs=["z"])],
    [_task("a", needs=["b"]), _task("b", needs=["a"])], [_task("a", needs=["a"])], ["a"],
    [{"id": "a", "kind": "think", "goal": "g", "needs": "b"}], [_task(str(i)) for i in range(crew.MAX_TASKS + 1)],
])
def test_a_split_that_cannot_work_is_refused(bad):
    with pytest.raises(BadPlan):
        read_plan(bad)


def test_a_bad_split_is_asked_again_of_another_model(monkeypatch, work):
    said = iter(["sorry", json.dumps({"tasks": [_task("a")]})])
    monkeypatch.setattr(LLMPlanner, "reply", lambda *a: next(said))
    made = Crew("goal", pool=_pool(2), store=None, gate=object())
    assert made.run()["status"] == "done"


def test_it_will_not_run_with_the_gate_off():
    with pytest.raises(ValueError, match="gate"):
        _crew([_task("a")], gate=None)


@pytest.mark.parametrize(("asked", "tries"), [(False, 2), (True, 1)])
def test_a_failed_search_is_tried_again_unless_it_asked_for_an_ok(monkeypatch, asked, tries):
    rows = [{"kind": "approval_requested"}] if asked else []
    store = SimpleNamespace(create_private=lambda: SimpleNamespace(id="s", transcript=rows), delete=lambda _id: None)
    runs: list = []

    def run(self, task, goal, sess, **options):
        runs.append(1)
        return {"ok": len(runs) > 1, "summary": "found", "error": "lost click"}

    monkeypatch.setattr(Crew, "_in_session", run)
    made = _crew([_task("a", "research")], store=store)
    assert made.run()["status"] == ("failed" if asked else "done")
    assert len(runs) == tries


def test_research_can_only_look():
    from orvima.tools import TOOL_NAMES

    assert crew._LOOKING <= TOOL_NAMES
    assert not any(word in name for name in crew._LOOKING for word in ("eval", "download", "files"))


# ------------------------------------------------------------ approvals --


def _held(ran):
    verdict = SimpleNamespace(risk="outward", reason="sends")
    return device_approvals.hold("desktop_hotkey", {"keys": "enter"}, verdict, lambda: ran.append(1) or {
        "ok": True, "summary": "sent"})


@pytest.mark.parametrize(("approved", "status"), [(True, "done"), (False, "denied")])
def test_a_held_action_waits_for_the_user_and_then_carries_on(monkeypatch, approved, status):
    ran: list = []
    monkeypatch.setattr(Crew, "_do_desktop", lambda self, task, goal: self._until_answered(task, _held(ran)))
    made = _crew([_task("a", "desktop")]).start()
    end = time.monotonic() + 5
    while made.tasks[0].status != "needs_ok" and time.monotonic() < end:
        time.sleep(0.01)
    time.sleep(0.05)
    assert not ran
    [held] = device_approvals.pending()
    assert device_approvals.answer(held["approval_id"], approved)["approved"] is approved
    assert _finish(made)["a"].status == status
    assert ran == ([1] if approved else [])


def test_cancelling_drops_the_question(monkeypatch):
    ran: list = []
    monkeypatch.setattr(Crew, "_do_desktop", lambda self, task, goal: self._until_answered(task, _held(ran)))
    made = _crew([_task("a", "desktop")]).start()
    end = time.monotonic() + 5
    while made.tasks[0].status != "needs_ok" and time.monotonic() < end:
        time.sleep(0.01)
    made.cancel()
    assert _finish(made)["a"].status == "cancelled"
    assert not ran and not device_approvals.pending()


def test_an_unanswered_question_does_nothing(monkeypatch):
    ran: list = []
    held = _held(ran)
    monkeypatch.setattr(device_approvals, "TTL_SECONDS", -1)
    assert device_approvals.wait(held["approval_id"])["denied"] and not ran


def test_each_run_is_judged_against_its_own_page(monkeypatch):
    """Two runs at once used to share one "current" page, so Send could pass as another button."""
    pages = {s: SimpleNamespace(browser=SimpleNamespace(url=s, snapshot=lambda s=s: {"items": [s]})) for s in "xy"}
    monkeypatch.setattr(api, "store", SimpleNamespace(get=pages.__getitem__, list=lambda: list(pages.values())))
    monkeypatch.setattr(api, "_gate_session_id", "y")
    both, seen = threading.Barrier(2, timeout=5), {}

    def run(sid):
        api.judge_session(sid)
        both.wait()
        seen[sid] = (api._gate_page_url(), api._gate_snapshot()["items"])

    threads = [threading.Thread(target=run, args=(s,)) for s in "xy"]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert seen == {"x": ("x", ["x"]), "y": ("y", ["y"])}
    assert api._gate_page_url() == "y"


# ------------------------------------------------------------------ api --


def test_api_needs_a_key_then_runs_and_reports(monkeypatch, tmp_path, work):
    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)
    for service in SERVICES:
        for name in service.env:
            monkeypatch.delenv(name, raising=False)
    client = TestClient(api.create_app())
    assert client.post("/api/crew", json={"goal": "g"}).status_code == 409
    monkeypatch.setenv("ORVIMA_KEYS_DIR", str(tmp_path))
    (tmp_path / "kilo").write_text("top-secret")
    assert client.post("/api/crew", json={"goal": "g", "tasks": [_task("a", "shell")]}).status_code == 400
    made = client.post("/api/crew", json={"goal": "g", "tasks": [_task("a")]})
    assert made.status_code == 201
    crew_id = made.json()["crew"]["id"]
    _finish(crew.find(crew_id))
    got = client.get(f"/api/crew/{crew_id}").json()["crew"]
    assert got["status"] == "done" and got["tasks"][0]["result"] == "result a"
    assert client.get("/api/crew/nope").status_code == 404
    assert client.delete(f"/api/crew/{crew_id}").status_code == 200
    models = client.get("/api/models")
    assert models.json()["models"] and "top-secret" not in models.text


@pytest.mark.parametrize(("method", "path"), [
    ("get", "/api/models"), ("get", "/api/crew"), ("post", "/api/crew"), ("get", "/api/crew/x"),
    ("delete", "/api/crew/x"),
])
def test_api_is_for_the_owner_only(monkeypatch, method, path):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "t")
    kwargs = {"json": {"goal": "g"}} if method == "post" else {}
    assert getattr(TestClient(api.create_app()), method)(path, **kwargs).status_code == 401
