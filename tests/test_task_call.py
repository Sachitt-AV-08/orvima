"""The owner's phone rings when a task ends: who is rung, when, and what is said."""
from __future__ import annotations

import asyncio
import base64
import threading
import time
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orvima import api, cli, crew, device_approvals, task_call, tool_annotations
from orvima.agent import AgentLoop, SessionStore
from orvima.android_daemon import AndroidDaemonHub
from orvima.call_wish import call_wish
from orvima.pool import SERVICES, ModelPool, Slot
from orvima.sentinel_gate import GateResult
from orvima.task_call import Report, TaskCaller, build_report, safe_to_say

WAV = b"RIFF" + b"\0" * 4 + b"WAVE" + bytes(range(256)) * 600


class Phone:
    """The app on the other end of the link."""

    def __init__(self, hub, *, outcome="answered", takes_sound=True, owner=True, device_id="pixel"):
        self.asked: list[tuple[str, dict]] = []
        self.outcome, self.takes_sound, self.hub = outcome, takes_sound, hub
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        hub.register(device_id, ws=self, loop=self.loop, owner=owner)

    async def send_json(self, msg):
        self.asked.append((msg["action"], msg["params"]))
        if msg["action"] == "task_call":
            result = self.outcome() if callable(self.outcome) else self.outcome
            result = result if isinstance(result, dict) else {"ok": True, "outcome": result}
        else:
            result = {"ok": self.takes_sound}
        self.hub.resolve_response({"id": msg["id"], "result": result})

    @property
    def calls(self):
        return [p for a, p in self.asked if a == "task_call"]


@pytest.fixture(autouse=True)
def _alone(monkeypatch):
    """No real phone, server, voice or old state."""
    hub = AndroidDaemonHub()
    monkeypatch.setattr(task_call, "HUB", hub)
    monkeypatch.setattr("orvima.android_daemon.HUB", hub)
    monkeypatch.setattr(task_call, "_speech", lambda text: WAV)
    monkeypatch.setattr(task_call, "_server", _no_server)
    monkeypatch.setattr(task_call, "_held", {})
    monkeypatch.setattr(device_approvals, "_HELD", {})
    task_call._recent.clear()
    task_call._stopped.clear()
    monkeypatch.delenv("ORVIMA_CALL_WHEN_DONE", raising=False)
    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)
    return hub


def _no_server(*_a, **_k):
    raise urllib.error.URLError("refused")


@pytest.fixture
def rung(monkeypatch):
    """Records what would have been rung."""
    got: list[Report] = []

    def ring(report, *, call_id="", patience=0):
        got.append(report)
        return task_call._result("answered")

    monkeypatch.setattr(task_call, "ring", ring)
    return got


def _until(check, seconds=5):
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        time.sleep(0.01)
    assert check()


# ------------------------------------------------------------- the ringing --


def test_the_phone_gets_the_sound_first_and_then_rings(_alone):
    phone = Phone(_alone)
    said = task_call.ring_linked(Report("Task finished", "You asked: x. It is finished."))
    assert said["ok"] and said["outcome"] == "answered" and said["voice"] == "orvima"
    parts, (last, call) = phone.asked[:-1], phone.asked[-1]
    assert last == "task_call" and {a for a, _ in parts} == {"task_call_sound"}
    assert b"".join(base64.b64decode(p["data"]) for _, p in parts) == WAV
    assert [p["seq"] for _, p in parts] == list(range(len(parts))) and len(parts) > 1
    assert call["sound_parts"] == parts[0][1]["total"] == len(parts)
    assert call["text"].endswith("It is finished.") and call["ring_seconds"] == 40


@pytest.mark.parametrize("outcome", ["answered", "declined", "missed"])
def test_it_says_how_the_owner_took_it(_alone, outcome):
    Phone(_alone, outcome=outcome)
    assert task_call.call_owner("It is finished.")["outcome"] == outcome


def test_a_report_that_could_not_be_left_is_not_said_to_be_there(_alone):
    Phone(_alone, outcome={"ok": True, "outcome": "missed", "note": "notifications are off for the Orvima app"})
    said = task_call.call_owner("It is finished.")
    assert said["outcome"] == "missed" and "notifications are off" in said["summary"]
    assert "is in its notifications" not in said["summary"]


def test_without_the_sound_it_still_rings_and_the_phone_speaks(_alone, monkeypatch):
    phone = Phone(_alone, takes_sound=False)
    said = task_call.ring_linked(Report("Task finished", "Done."))
    assert said["outcome"] == "answered" and said["voice"] == "phone"
    assert phone.calls[0]["sound_parts"] == 0
    monkeypatch.setattr(task_call, "_speech", lambda text: None)
    assert task_call.ring_linked(Report("Task finished", "Done."))["voice"] == "phone"


def test_no_phone_linked_is_said_plainly():
    said = task_call.call_owner("It is finished.")
    assert said["ok"] is False and said["outcome"] == "not_reachable"
    assert "server is not running" in said["error"]


def test_an_old_app_is_not_reported_as_rung(_alone):
    Phone(_alone, outcome={"ok": False, "error": "unknown daemon action: task_call"})
    said = task_call.call_owner("It is finished.")
    assert said["outcome"] == "not_reachable" and "update it" in said["error"]


def test_somebody_elses_phone_is_never_rung(_alone):
    guest = Phone(_alone, owner=False, device_id="guest")
    assert task_call.call_owner("Private news.")["outcome"] == "not_reachable"
    assert guest.asked == []
    mine = Phone(_alone, device_id="mine")
    _alone.update_meta("guest", {"model": "just seen"})
    assert task_call.call_owner("Private news.")["outcome"] == "answered"
    assert guest.asked == [] and mine.calls


def test_a_call_that_was_stopped_early_does_not_ring(_alone):
    phone = Phone(_alone)
    task_call.cancel_linked("abc")
    assert task_call.ring_linked(Report("Needs your OK", "x"), call_id="abc")["outcome"] == "cancelled"
    assert phone.calls == []


def test_the_tool_cannot_ring_for_ever(_alone):
    phone = Phone(_alone)
    said = [task_call.call_owner("again") for _ in range(8)]
    assert len(phone.calls) == 6 and "too many calls" in said[-1]["error"]


def test_the_tool_has_a_reason_on_record():
    hints = tool_annotations.for_tool("call_owner")
    assert not hints.read_only and not hints.idempotent and "own linked phone" in hints.why
    assert task_call.call_owner("  ")["ok"] is False


def test_a_phone_that_links_again_is_not_forgotten_with_its_old_link(_alone):
    old, new = object(), object()
    _alone.register("p", ws=old, loop=None, owner=True)
    _alone.register("p", ws=new, loop=None, owner=True)
    _alone.unregister("p", old)
    assert _alone.pick_device(owner_only=True) == "p"
    _alone.unregister("p", new)
    assert _alone.pick_device() is None


# ---------------------------------------------------------- through the server --


def test_a_command_rings_through_the_running_server(_alone, monkeypatch):
    client = TestClient(api.app)
    asked = []

    def server(path, body, *, method, timeout):
        asked.append((method, path))
        reply = client.request(method, path, json=body)
        assert reply.status_code == 200, reply.text
        return reply.json()

    phone = Phone(_alone)
    # The command itself has no link: the phone is linked to the server.
    monkeypatch.setattr(task_call, "_server", server)
    picks = iter([None])
    real = _alone.pick_device
    monkeypatch.setattr(_alone, "pick_device", lambda *a, **k: next(picks, "x") and real(*a, **k))
    said = task_call.ring(Report("Task finished", "It is finished."), call_id="c1")
    assert said["outcome"] == "answered" and asked == [("POST", "/api/phone/call")]
    assert phone.calls[0]["call_id"] == "c1"


def test_the_call_route_is_the_owners(_alone, monkeypatch):
    phone = Phone(_alone)
    monkeypatch.setenv("ORVIMA_API_TOKEN", "t0ken")
    client = TestClient(api.app)
    body = {"text": "hello"}
    assert client.post("/api/phone/call", json=body).status_code == 401
    assert client.post("/api/phone/call", json=body, headers={"X-API-Key": "orv_somebody"}).status_code == 401
    assert phone.asked == []
    said = client.post("/api/phone/call", json=body, headers={"X-Orvima-Token": "t0ken"}).json()
    assert said["outcome"] == "answered"


def test_only_the_owners_link_counts_as_the_owners_phone(_alone, monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "t0ken")
    monkeypatch.setattr("orvima.api_device._has_user_key", lambda _ws: True)
    client = TestClient(api.app)
    with client.websocket_connect("/ws/android/guest", headers={"X-API-Key": "orv_x"}) as ws:
        ws.receive_json()
        assert _alone.pick_device() == "guest" and _alone.pick_device(owner_only=True) is None
    with client.websocket_connect("/ws/android/mine", headers={"X-API-Key": "t0ken"}) as ws:
        ws.receive_json()
        assert _alone.pick_device(owner_only=True) == "mine"


@pytest.mark.parametrize(("code", "hint"), [(401, "ORVIMA_API_TOKEN"), (404, "restart it"), (500, "500")])
def test_a_server_that_refuses_is_explained(monkeypatch, code, hint):
    def server(*_a, **_k):
        raise urllib.error.HTTPError("u", code, "no", {}, None)

    monkeypatch.setattr(task_call, "_server", server)
    said = task_call.call_owner("done")
    assert said["outcome"] == "not_reachable" and hint in said["error"]


# --------------------------------------------------------------- the report --


def test_a_finished_task_says_what_was_asked_and_found():
    said = build_report("find the cheapest train to Pune", {"ok": True, "summary": "The 07:10 is 310 rupees."}, [])
    assert said.headline == "Task finished"
    assert said.text == (
        "You asked: find the cheapest train to Pune. It is finished. The 07:10 is 310 rupees. "
        "Nothing is waiting for you."
    )


@pytest.mark.parametrize("result", [
    {"ok": False, "error": "site down"},
    {"ok": False, "summary": "I booked it"},
    {"summary": "I booked it"},
    {"ok": None, "summary": "I booked it"},
    {},
    {"tasks": [], "status": "failed", "error": "no plan"},
    {"tasks": [{"id": "a", "goal": "g", "status": "failed", "error": "x"}], "status": "failed"},
])
def test_no_success_is_claimed_that_the_result_does_not_show(result):
    said = build_report("book it", result)
    assert said.headline == "Task did not finish"
    assert "It is finished" not in said.text and "ask again" in said.text


def test_a_failure_says_why_and_what_had_already_run():
    rows = [{"tool": "browse_navigate", "result": {"ok": True}}, {"tool": "browse_click", "result": {"ok": False}}]
    error = (
        "step 3 (browse_click) failed and will not be retried [unknown: no rule matched]: Timeout 30000ms exceeded.\n"
        "Call log:\n  - waiting for locator"
    )
    said = build_report("pay the bill", {"ok": False, "error": error}, rows).text
    assert "Step 3, click in the browser, failed: Timeout 30000ms exceeded." in said
    assert "1 step had already run before it stopped." in said
    assert "Call log" not in said and "[" not in said


def test_what_could_not_be_confirmed_is_said():
    said = build_report("send it", {"ok": True, "summary": "Sent."}, [{"result": {"ok": True, "verified": False}}])
    assert "could not confirm the effect of 1 step" in said.text and "Nothing is waiting" not in said.text


def test_a_split_request_lists_what_is_done_and_what_is_not():
    result = {"status": "partly_done", "tasks": [
        {"id": "a", "goal": "look up trains", "status": "done", "result": "Three trains.", "needs": []},
        {"id": "b", "goal": "email Asha", "status": "denied", "error": "Denied. Nothing was done.", "needs": ["a"]},
    ]}
    said = build_report("trains, then email Asha", result)
    assert said.headline == "Task partly finished"
    assert "1 of 2 parts finished" in said.text and "Not done: email Asha, because Denied." in said.text


def test_a_question_names_the_action_and_does_not_claim_it():
    said = task_call.waiting_report("email Asha", "browse_click", "Send", "outward: sends a message")
    assert said.headline == "Needs your OK"
    assert 'need your OK to click "Send" in the browser' in said.text and "It is not done yet" in said.text


def test_a_long_report_stays_a_few_sentences():
    said = build_report("x " * 500, {"ok": True, "summary": "word " * 2000}, [])
    assert len(said.text) <= task_call.MAX_REPORT


@pytest.mark.parametrize("secret", [
    "the password is hunter2", "password: Tr0ub4dor&3", "log in with password swordfish then go on",
    'passphrase "correct horse battery"', "your code is 482913", "482 913 is your one-time code", "OTP 4821",
    "PIN: 0042", "card 4111 1111 1111 1111", "api key sk-abcdefghijklmnop1234", "token=ghp_abcdefghijklmnopqrst12",
    "eyJhbGciOi.eyJzdWIiOi.SflKxwRJSM", "key 9f8e7d6c5b4a39281706f5e4",
    "open https://bob:pw1234@x.in/reset/9f8e7d6c5b4a39281706f5e4?token=abc", "cvv 123", "secret = tomato",
])
def test_secrets_are_not_spoken(secret):
    said = safe_to_say(secret)
    for leak in ("hunter2", "Tr0ub4dor", "swordfish", "correct horse", "482", "4821", "0042", "4111", "abcdefghij",
                 "eyJ", "9f8e7d", "pw1234", "abc", "123", "tomato"):
        if leak in secret:
            assert leak not in said, said
    assert safe_to_say(said) == said


@pytest.mark.parametrize("plain", [
    "The password field is empty", "Reset the password for Netflix", "It costs 1,250 rupees for 3 nights",
    "status code 404", "Saved report-2026-12-quarter-final-v2.pdf", "The token expired", "Flight 6E 2134 at 07:10",
    "It found an issue with the pin on the map",
])
def test_ordinary_words_survive(plain):
    assert safe_to_say(plain) == plain


def test_secrets_never_reach_the_phone(_alone):
    phone = Phone(_alone)
    TaskCaller("log in with password hunter2")._ring(
        lambda: build_report("log in with password hunter2", {"ok": True, "summary": "The code is 482913."}), "c"
    )
    sent = str(phone.calls)
    assert "hunter2" not in sent and "482913" not in sent


# --------------------------------------------------------- when a task rings --


class _Gate:
    """Asks about every click."""

    approval_ttl = 300

    def __init__(self):
        self.open = {}

    def check(self, tool, args, **_k):
        return GateResult(allowed=tool != "browse_click", pending=True, risk="outward", reason="sends a message")

    def request_approval(self, session_id, tool, args, result, snapshot):
        self.open["r1"] = type("R", (), {"id": "r1", "session_id": session_id})()
        return "r1"

    def pending(self, _sid=None):
        return list(self.open.values())

    def lapsed(self, _rid):
        return False

    def withdraw(self, rid):
        self.open.pop(rid, None)

    def revalidate(self, *_a, **_k):
        return GateResult(allowed=True, pending=False, risk="low", reason="")


class _Plan:
    def __init__(self, *steps):
        self.steps = list(steps)

    def decide(self, _goal, _history):
        return self.steps.pop(0)


def _loop(*steps, caller, gate=None, **options):
    return AgentLoop(SessionStore().create(mode="demo"), planner=_Plan(*steps), gate=gate, caller=caller, **options)


CLICK = {"tool": "browse_click", "args": {"selector": "#nope"}}


def test_a_run_rings_when_it_ends(rung):
    caller = TaskCaller("look")
    result = _loop({"done": True, "summary": "Seen."}, caller=caller).run("look")
    caller.wait()
    assert result["ok"] and [r.headline for r in rung] == ["Task finished"]
    assert caller.outcome == "your phone rang and you answered"


def test_a_run_that_fails_rings_too(rung):
    caller = TaskCaller("look")
    _loop({"done": True, "failed": True, "summary": "The site is down."}, caller=caller).run("look")
    caller.wait()
    assert rung[0].headline == "Task did not finish" and "The site is down." in rung[0].text


def test_nothing_rings_unless_asked(rung, monkeypatch):
    _loop({"done": True, "summary": "Seen."}, caller=None).run("look")
    assert task_call.for_owner("x") is None
    monkeypatch.setenv("ORVIMA_CALL_WHEN_DONE", "1")
    assert task_call.for_owner("x") is not None
    # The setting alone does not make a run ring: only the code that knows it is the owner's.
    _loop({"done": True, "summary": "Seen."}, caller=None).run("look")
    assert rung == []


def test_an_unreachable_phone_does_not_change_the_task():
    said = []
    caller = TaskCaller("look", tell=said.append)
    assert _loop({"done": True, "summary": "Seen."}, caller=caller).run("look")["ok"] is True
    caller.wait()
    assert "not reachable" in said[0]


def test_a_broken_call_does_not_break_the_task(monkeypatch):
    monkeypatch.setattr(task_call, "ring", lambda *a, **k: 1 / 0)
    caller = TaskCaller("look")
    assert _loop({"done": True, "summary": "Seen."}, caller=caller).run("look")["ok"] is True
    caller.wait()
    assert "not reachable" in caller.outcome


def _run_until_asked(loop, gate):
    out = {}
    run = threading.Thread(target=lambda: out.update(loop.run("email Asha")), daemon=True)
    run.start()
    _until(lambda: gate.open)
    return run, out


def test_a_question_rings_if_nobody_answers_it_here(rung):
    gate, caller = _Gate(), TaskCaller("email Asha", grace=0.05)
    loop = _loop(CLICK, {"done": True, "summary": "ok"}, caller=caller, gate=gate)
    run, _ = _run_until_asked(loop, gate)
    _until(lambda: rung)
    assert rung[0].headline == "Needs your OK"
    loop.session.status = "cancelled"
    run.join(5)
    caller.wait()
    assert len(rung) == 1, "stopping it yourself needs no call"


def test_a_question_answered_at_once_does_not_ring(rung):
    gate, caller = _Gate(), TaskCaller("email Asha", grace=60)  # a slow computer may need seconds to say no
    loop = _loop(CLICK, caller=caller, gate=gate)
    run, out = _run_until_asked(loop, gate)
    _until(lambda: caller._asking)
    timer = next(iter(caller._asking.values()))
    loop.resolve_approval("r1", False)
    run.join(5)
    timer.join(5)
    assert not timer.is_alive() and not caller._asking, "it waits no longer"
    assert out["denied"] and rung == [], "they said no themselves"


def test_a_question_nobody_answers_is_reported_as_not_done(rung):
    caller = TaskCaller("email Asha", grace=60)
    out = _loop(CLICK, caller=caller, gate=_Gate(), approval_timeout=0.05).run("email Asha")
    caller.wait()
    assert out["denied"] and [r.headline for r in rung] == ["Task did not finish"]
    assert "was not approved" in rung[0].text


def test_the_ringing_stops_when_the_question_is_answered_here(monkeypatch):
    ringing, stopped = threading.Event(), threading.Event()

    def ring(report, *, call_id="", patience=0):
        ringing.set()
        stopped.wait(5)
        return task_call._result("cancelled")

    monkeypatch.setattr(task_call, "ring", ring)
    monkeypatch.setattr(task_call, "cancel", lambda _id: stopped.set())
    answered = TaskCaller("x", grace=0.01).waiting("browse_click")
    assert ringing.wait(5)
    answered(True)
    assert stopped.wait(5)


def test_a_split_request_rings_once_for_the_whole(rung, monkeypatch):
    monkeypatch.setattr(crew.Crew, "_do_think", lambda self, task, goal: {"ok": True, "summary": f"found {task.id}"})
    caller = TaskCaller("two things")
    tasks = crew.read_plan([{"id": i, "kind": "think", "goal": i, "needs": []} for i in "ab"])
    pool = ModelPool([Slot(SERVICES[0], "k", "m", True, 0)])
    crew.Crew("two things", pool=pool, store=None, gate=object(), tasks=tasks, caller=caller).run()
    caller.wait()
    assert len(rung) == 1 and "found a" in rung[0].text and "found b" in rung[0].text


def test_a_part_of_a_request_does_not_report_by_itself(rung):
    task_call.CallerForPart(TaskCaller("x")).finished({"ok": True, "summary": "part"})
    assert rung == []


def test_a_held_phone_action_rings_and_then_reports_the_end(rung, monkeypatch):
    monkeypatch.setenv("ORVIMA_CALL_WHEN_DONE", "1")
    monkeypatch.setattr(task_call, "APPROVAL_GRACE", 0.05)
    held = device_approvals.hold("android_tap", {"target": "Pay"}, GateResult(False, True, "outward", "pays"),
                                 lambda: {"ok": True, "summary": "Paid."})
    monkeypatch.setattr("orvima.android.run_android_goal", lambda *a, **k: held)
    client = TestClient(api.app)
    assert client.post("/api/android/run", json={"goal": "pay"}).json()["blocked_by_sentinel"]
    _until(lambda: len(rung) == 1)
    assert rung[0].headline == "Needs your OK" and "tap on your phone" in rung[0].text
    client.post(f"/api/device/approvals/{held['approval_id']}", json={"approved": True})
    _until(lambda: len(rung) == 2)
    assert rung[1].headline == "Task finished"


def test_the_flag_rings_and_the_command_waits_for_it(rung, monkeypatch, capsys):
    monkeypatch.setattr("orvima.planner.planner_for", lambda _mode: _Plan({"done": True, "summary": "Seen."}))
    assert cli.main(["run", "look", "--mode", "demo"]) == 0
    assert rung == []
    assert cli.main(["run", "look", "--mode", "demo", "--call"]) == 0
    assert rung[0].headline == "Task finished"
    assert "phone: your phone rang and you answered" in capsys.readouterr().err


def test_a_browser_that_will_not_open_rings_as_a_failure(rung, monkeypatch):
    monkeypatch.setattr(SessionStore, "create", lambda self, mode: (_ for _ in ()).throw(RuntimeError("no browser")))
    assert cli.main(["run", "look", "--mode", "real", "--call"]) == 1
    assert "No browser. No step was completed." in rung[0].text


# ------------------------------------------------- asked for in plain words --

WISHES = [
    line.split("\t")
    for line in (Path(__file__).parent / "call_wishes.tsv").read_text(encoding="utf-8").splitlines() if line.strip()
]


@pytest.mark.parametrize(("when", "condition", "text"), WISHES, ids=[w[2][:40] for w in WISHES])
def test_it_understands_who_is_to_be_called_and_when(when, condition, text):
    found = call_wish(text)
    assert ((found.when, found.condition) if found else ("none", "")) == (when, condition)


def _ended(goal, result, **options):
    caller = task_call.for_owner(goal, **options)
    if caller is None:
        return None
    caller.finished(result, [])
    caller.wait()
    return caller.outcome


DONE = {"ok": True, "summary": "All tidy."}
FAILED = {"ok": False, "error": "The disk is full."}


def test_the_words_of_the_task_decide_whether_it_rings(rung, monkeypatch):
    assert _ended("Tidy up and call me when it's done", DONE) and rung.pop().headline == "Task finished"
    assert "nothing went wrong" in _ended("Tidy up. Only call me if it fails", DONE)
    assert rung == []
    assert _ended("Tidy up. Only call me if it fails", FAILED) and rung.pop().headline == "Task did not finish"
    monkeypatch.setenv("ORVIMA_CALL_WHEN_DONE", "1")
    assert _ended("Tidy up. Don't call me", DONE, asked=True) is None
    assert "nothing went wrong" in _ended("Tidy up. Only call me if it fails", DONE)
    assert rung == []


def test_a_condition_rings_only_when_it_came_true(rung):
    goal = "Check the shoes. If the price is under 500, ring me"
    assert "was not so: the price is under 500" in _ended(goal, {"ok": True, "summary": "NO: they cost 799."})
    assert rung == []
    _ended(goal, {"ok": True, "summary": "YES: they cost 450."})
    assert "It is finished. They cost 450." in rung.pop().text
    _ended(goal, {"ok": True, "summary": "They cost 450."})
    assert len(rung) == 1, "when it is not known, a call is better than silence"


def test_the_ai_is_not_asked_to_do_the_ringing(rung):
    heard = []
    plan = _Plan({"done": True, "summary": "Sent."})
    plan.decide = lambda goal, _history: heard.append(goal) or {"done": True, "summary": "Sent."}
    goal = "Send it, then call me"
    session = SessionStore().create(mode="demo")
    AgentLoop(session, planner=plan, caller=task_call.for_owner(goal)).run(goal)
    assert "Do not place or arrange that call" in heard[0] and session.goal == goal
    assert task_call.for_owner("Tidy up") is None
