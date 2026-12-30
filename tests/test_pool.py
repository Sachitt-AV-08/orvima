"""Several free models behind one planner: who is asked, and what happens when one fails."""
from __future__ import annotations

import base64
import io
import threading
import time

import httpx
import pytest

from orvima import planner as planner_mod
from orvima import pool as pool_mod
from orvima.planner import LLMPlanner, PlannerReplyError, make_planner
from orvima.pool import SERVICES, ModelPool, NoModelError, PoolPlanner, PoolStopped, Slot, save_key

A, B = SERVICES[0], SERVICES[1]
DONE = '{"done": true, "summary": "ok"}'


def _error(code, **headers):
    request = httpx.Request("POST", "http://x")
    return httpx.HTTPStatusError("no", request=request, response=httpx.Response(code, headers=headers, request=request))


def _pool():
    return ModelPool([
        Slot(A, "ka", "a-eyes", True, 0), Slot(B, "kb", "b-text", False, 0), Slot(B, "kb", "b-eyes", True, 1),
    ])


@pytest.fixture
def answers(monkeypatch):
    """model -> what it does; records who was asked."""
    does: dict = {}
    asked: list[str] = []

    def reply(self, system, user, image=None):
        asked.append(self._model)
        act = does.get(self._model, DONE)
        if isinstance(act, Exception):
            raise act
        return act

    monkeypatch.setattr(LLMPlanner, "reply", reply)
    return does, asked


def test_a_limited_model_is_replaced_and_then_left_alone(answers):
    does, asked = answers
    does["a-eyes"] = _error(429, **{"retry-after": "50"})
    pool = _pool()
    planner = PoolPlanner(pool)
    assert planner.decide("g", [])["done"]
    assert asked == ["a-eyes", "b-text"]
    planner.decide("g", [])
    assert asked[2:] == ["b-text"]
    assert pool.status()[0]["trouble"] == "rate limited"
    assert 45 <= pool.status()[0]["resting_seconds"] <= 50


@pytest.mark.parametrize("bad", ["not json", '{"tool": "format_disk"}'])
def test_an_unusable_reply_goes_to_another_model(answers, bad):
    does, asked = answers
    does["a-eyes"] = bad
    assert PoolPlanner(_pool()).decide("g", [])["done"]
    assert len(asked) == 2


def test_a_used_up_day_is_rested_for_as_long_as_google_says():
    response = httpx.Response(429, text='{"error": {"details": [{"retryDelay": "900s"}]}}')
    exc = httpx.HTTPStatusError("no", request=httpx.Request("POST", "http://x"), response=response)
    assert pool_mod._rest_for(exc)[0] == 900


def test_a_refused_key_rests_the_whole_service(answers):
    does, asked = answers
    does["b-text"] = _error(401)
    does["a-eyes"] = _error(500)
    with pytest.raises(NoModelError, match="key refused"):
        pool = _pool()
        pool.slots[0].rest_until[False] = time.monotonic() + 900
        PoolPlanner(pool).decide("g", [])
    assert asked == ["b-text"]


def test_a_picture_only_goes_to_a_model_that_can_see(answers):
    does, asked = answers
    does["a-eyes"] = _error(503)
    PoolPlanner(_pool()).decide("g", [], image_b64="iVBORw0KGgo=")
    assert asked == ["a-eyes", "b-eyes"]


def test_a_model_refused_pictures_still_answers_text(answers):
    does, asked = answers
    pool = ModelPool([Slot(A, "k", "a-eyes", True, 0), Slot(B, "k", "b-eyes", True, 5)])
    does["a-eyes"] = _error(503)
    PoolPlanner(pool).decide("g", [], image_b64="iVBORw0KGgo=")
    does["a-eyes"] = DONE
    PoolPlanner(pool).decide("g", [])
    assert asked == ["a-eyes", "b-eyes", "a-eyes"]


def test_a_model_that_keeps_failing_rests_longer(answers):
    does, _asked = answers
    does["a-eyes"] = _error(503)
    pool, rests = _pool(), []
    for _ in range(3):
        pool.slots[0].rest_until[False] = 0
        pool.slots[1].busy = pool.slots[2].busy = 9
        PoolPlanner(pool).decide("g", [])
        rests.append(pool.slots[0].rest_until[False] - time.monotonic())
    assert rests[0] < 31 < 55 < rests[1] < 61 < 115 < rests[2]


def test_a_blind_model_is_used_when_there_is_no_other(answers):
    _does, asked = answers
    PoolPlanner(ModelPool([Slot(B, "k", "b-text", False, 0)])).decide("g", [], image_b64="iVBORw0KGgo=")
    assert asked == ["b-text"]


def test_tasks_at_the_same_time_use_different_services():
    pool, both, seen = _pool(), threading.Barrier(2, timeout=5), []

    def go(slot):
        both.wait()
        seen.append(slot.service.name)

    threads = [threading.Thread(target=pool.call, args=(go,)) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(seen) == sorted([A.name, B.name])
    assert not any(s.busy for s in pool.slots)


def test_a_slow_model_gets_a_rival_and_the_first_answer_wins(monkeypatch):
    monkeypatch.setattr(pool_mod, "SECOND_OPINION_SECONDS_PICTURE", 0.05)
    slow, pool = threading.Event(), _pool()

    def go(slot):
        if slot.model == "a-eyes":
            slow.wait(10)
        return slot.model

    started = time.monotonic()
    answer, slot = pool.call(go, picture=True)
    assert answer == slot.model == "b-eyes" and time.monotonic() - started < 5
    assert pool.slots[0].busy == 1
    slow.set()
    end = time.monotonic() + 5
    while pool.slots[0].busy and time.monotonic() < end:
        time.sleep(0.01)
    assert pool.slots[0].busy == 0


def test_two_quiet_models_do_not_hold_up_a_third(monkeypatch):
    monkeypatch.setattr(pool_mod, "SECOND_OPINION_SECONDS_PICTURE", 0.05)
    quiet = threading.Event()
    pool = ModelPool([*_pool().slots, *_pool().slots])
    asked = []

    def go(slot):
        asked.append(slot)
        if len(asked) < 3:
            quiet.wait(10)
        return slot.model

    started = time.monotonic()
    pool.call(go, picture=True)
    assert len(asked) == 3 and time.monotonic() - started < 5
    quiet.set()


def test_it_waits_for_a_model_that_is_nearly_ready(answers):
    pool = _pool()
    for s in pool.slots:
        s.rest_until[False] = time.monotonic() + 0.3
    assert PoolPlanner(pool).decide("g", [])["done"]


def test_waiting_can_be_cancelled():
    pool = _pool()
    for s in pool.slots:
        s.rest_until[False] = time.monotonic() + 30
    with pytest.raises(PoolStopped):
        PoolPlanner(pool, stopped=lambda: True).decide("g", [])


def test_no_keys_says_what_to_do():
    with pytest.raises(NoModelError, match="orvima keys add"):
        ModelPool([]).ask("s", "u")


def test_saved_keys_are_used_by_every_planner_and_never_shown(monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_KEYS_DIR", str(tmp_path))
    save_key("kilo", " secret-key \n")
    (tmp_path / "nvidia").write_bytes(b"\xef\xbb\xbfother-key\r\n")
    planner = make_planner()
    assert isinstance(planner, PoolPlanner)
    assert {s.key for s in planner._pool.slots} == {"secret-key", "other-key"}
    assert "secret-key" not in repr(planner._pool.slots) + str(planner._pool.status())
    with pytest.raises(ValueError):
        save_key("../evil", "k")


def test_only_free_models_are_listed():
    for service in SERVICES:
        if service.name in ("openrouter", "kilo"):
            assert all(m.endswith((":free", "/free")) for m, *_ in service.models)
    # Not on Google's free tier.
    assert not any("carbon" in m or "neon" in m for m, *_ in A.models)


def test_a_pool_model_never_becomes_another_one(monkeypatch):
    asked = []

    def post(url, **kwargs):
        asked.append((url, kwargs["timeout"]))
        raise _error(429)

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(httpx.HTTPStatusError):
        Slot(A, "k", "gemini-3.8-flash", True, 0).planner().decide("g", [])
    assert len(asked) == 1 and "gemini-3.8-flash" in asked[0][0]
    assert asked[0][1] == pool_mod.CALL_SECONDS


def _picture():
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (1600, 900)).save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


@pytest.mark.parametrize(("model", "says", "clicks"), [
    ("gemini-4-hydrogen", (500, 500), (800, 450)),
    ("google/gemma-4-31b-it:free", (1000, 0), (1600, 0)),
    ("gemini-4-hydrogen", (1500, 450), (1500, 450)),
    ("nvidia/nemotron-3.5-super-vl:free", (500, 500), (500, 500)),
])
def test_clicks_land_where_the_model_meant(monkeypatch, model, says, clicks):
    pytest.importorskip("PIL")
    told = []

    def reply(self, system, user, image=None):
        told.append(user)
        return f'{{"tool": "desktop_click", "args": {{"x": {says[0]}, "y": {says[1]}}}}}'

    monkeypatch.setattr(LLMPlanner, "reply", reply)
    planner = LLMPlanner(base="http://x", key="k", model=model, allowed_tools={"desktop_click"})
    args = planner.decide("g", [], image_b64=_picture())["args"]
    assert (args["x"], args["y"]) == clicks
    assert ("0 to 1000" in told[0]) is ("gem" in model)


@pytest.mark.parametrize(("model", "shown"), [
    ("gemini-4-hydrogen", "'x': 500, 'y': 500"), ("other", "'x': 800, 'y': 450"),
])
def test_earlier_clicks_are_shown_in_the_unit_the_model_answers_in(monkeypatch, model, shown):
    """In pixels, Gemini began mixing the two and pressed 164 px above Send."""
    pytest.importorskip("PIL")
    told = []
    monkeypatch.setattr(LLMPlanner, "reply", lambda self, system, user, image=None: told.append(user) or DONE)
    history = [
        {"kind": "tool", "tool": "desktop_click", "args": {"x": 800, "y": 450}, "result": {"ok": True}},
        {"kind": "tool", "tool": "desktop_scroll", "args": {"delta": -3}, "result": {"ok": True}},
    ]
    LLMPlanner(base="http://x", key="k", model=model, allowed_tools={"desktop_click"}).decide(
        "g", history, image_b64=_picture()
    )
    assert shown in told[0]
    assert history[0]["args"] == {"x": 800, "y": 450}


def test_giving_up_is_reported_as_giving_up():
    assert planner_mod.LLMPlanner._parse('{"done": true, "failed": true, "summary": "no"}')["failed"]
    assert "failed" not in planner_mod.LLMPlanner._parse(DONE)
    with pytest.raises(PlannerReplyError):
        planner_mod.LLMPlanner._parse("[]")


def _named(name):
    return next(s for s in SERVICES if s.name == name)


def test_cloudflare_is_asked_under_the_account_its_key_belongs_to(monkeypatch):
    looked = []

    def get(url, **kwargs):
        looked.append(url)
        return httpx.Response(200, json={"result": [{"id": "abc"}]}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(pool_mod, "_accounts", {})
    slot = Slot(_named("cloudflare"), "k", "m", True, 0)
    for _ in range(2):
        assert "/accounts/abc/ai/v1/" in slot.planner()._url
    assert looked == ["https://api.cloudflare.com/client/v4/accounts"], "looked up once"


def test_a_cloudflare_key_for_several_accounts_is_not_guessed_with(monkeypatch):
    two = {"result": [{"id": "abc"}, {"id": "def"}]}
    monkeypatch.setattr(
        httpx, "get", lambda url, **_: httpx.Response(200, json=two, request=httpx.Request("GET", url)))
    monkeypatch.setattr(pool_mod, "_accounts", {})
    with pytest.raises(PlannerReplyError, match="one account"):
        Slot(_named("cloudflare"), "k", "m", True, 0).planner()


def test_a_model_is_told_not_to_think_out_loud(monkeypatch):
    sent = []

    def post(url, **kwargs):
        sent.append(kwargs["json"])
        answer = {"choices": [{"message": {"content": '{"done": true}'}}]}
        return httpx.Response(200, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    Slot(_named("inferway"), "k", _named("inferway").models[0][0], False, 0).planner().reply("s", "u")
    Slot(_named("cohere"), "k", _named("cohere").models[0][0], False, 0).planner().reply("s", "u")
    assert sent[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "chat_template_kwargs" not in sent[1]


def test_a_company_nobody_knows_gets_no_pictures_and_only_its_free_model():
    assert [(m, sees) for m, sees, _ in _named("inferway").models] == [("qwen/qwen4-35b-a3b-uncensored", False)]
