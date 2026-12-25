"""Real HTTP against a stand-in model server: the path a user with a key takes.

The other planner tests replace `httpx.post`, so they cannot see a request a
provider would reject, a retry, or a key that leaks through an error message.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from orvima import planner
from orvima.agent import AgentLoop, Session
from orvima.demo import DemoBrowser
from orvima.sentinel_gate import make_gate


class ModelServer:
    """Answers with the queued replies in order; each is (status, text)."""

    def __init__(self) -> None:
        self.replies: list[tuple[int, str]] = []
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                status, text = outer.replies.pop(0) if outer.replies else (200, '{"done": true, "summary": "ok"}')
                if status != 200:
                    out = {"error": {"message": text}}
                elif "generateContent" in self.path:
                    out = {"candidates": [{"content": {"parts": [{"text": text}]}}]}
                elif self.path.endswith("/messages"):
                    out = {"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}
                else:
                    out = {"choices": [{"message": {"content": text}}]}
                raw = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(planner, "RETRY_WAITS", (0.0,))
    server = ModelServer()
    yield server
    server.server.shutdown()
    server.server.server_close()


def _planner(model, provider="openai", **kw):
    return planner.make_planner("real", api_key="secret-key-123", provider=provider, base_url=model.url, **kw)


def _say(tool, **args):
    return 200, json.dumps({"tool": tool, "args": args})


def _session():
    return Session(id="s1", mode="demo", browser=DemoBrowser())


def test_a_whole_run_reaches_done(model):
    model.replies = [
        _say("browse_navigate", url="https://acme.dev"),
        _say("browse_snapshot"),
        (200, '{"done": true, "summary": "read the page"}'),
    ]
    out = AgentLoop(_session(), planner=_planner(model)).run("read the page")
    assert out["ok"] and out["summary"] == "read the page"
    # The third question must include what the second step saw.
    assert "Elements:" in model.requests[2]["body"]["messages"][1]["content"]


def test_the_model_is_told_argument_names(model):
    _planner(model).decide("x", [])
    system = model.requests[0]["body"]["messages"][0]["content"]
    assert "browse_navigate(url" in system
    assert "browse_type(text, selector?, ref?)" in system
    assert "browser" not in system.split("browse_type(")[1].split(")")[0]


@pytest.mark.parametrize(
    "bad", ["I will click it now", '{"tool": "browse_teleport"}', '{"tool": "browse_click", "args": [1]}']
)
def test_an_unusable_reply_is_corrected(model, bad):
    model.replies = [(200, bad), _say("browse_snapshot")]
    assert _planner(model).decide("x", []) == {"tool": "browse_snapshot", "args": {}}
    assert "could not be used" in model.requests[1]["body"]["messages"][1]["content"]


def test_a_model_that_never_makes_sense_stops(model):
    model.replies = [(200, "no")] * 10
    with pytest.raises(planner.PlannerReplyError):
        _planner(model).decide("x", [])
    assert len(model.requests) == planner.MAX_DECIDE_TRIES


def test_a_busy_provider_is_retried_and_a_bad_key_is_not(model):
    model.replies = [(429, "slow down"), (503, "busy")]
    assert _planner(model).decide("x", [])["done"]
    assert len(model.requests) == 3
    model.replies = [(401, "bad key")]
    with pytest.raises(Exception, match="refused the key"):
        _planner(model).decide("x", [])
    assert len(model.requests) == 4


def test_an_option_the_model_refuses_is_dropped(model):
    model.replies = [(400, "Unsupported value: 'temperature'")]
    assert _planner(model).decide("x", [])["done"]
    assert "temperature" not in model.requests[1]["body"]
    assert "response_format" in model.requests[1]["body"]


def test_claude_request_is_one_current_models_accept(model):
    assert _planner(model, "anthropic").decide("x", [])["done"]
    body = model.requests[0]["body"]
    assert "temperature" not in body and body["max_tokens"] >= 8000
    assert body["model"] == planner.DEFAULT_CLAUDE_MODEL


def test_a_gemini_failure_does_not_leak_the_key(model):
    model.replies = [(403, "denied")]
    out = AgentLoop(_session(), planner=_planner(model, "gemini")).run("x")
    assert not out["ok"] and "refused the key" in out["error"]
    assert "secret-key-123" not in json.dumps(out)
    assert model.requests[0]["headers"]["x-goog-api-key"] == "secret-key-123"


def test_the_model_chosen_by_the_caller_beats_the_default(monkeypatch):
    monkeypatch.setenv("ORVIMA_LLM_KEY", "k")
    monkeypatch.setenv("ORVIMA_LLM_MODEL", "from-env")
    assert planner.make_planner("real", model="mine")._model == "mine"
    assert planner.make_planner("real")._model == "from-env"


class _Script:
    def __init__(self, *steps, before=None) -> None:
        self.steps, self.before = list(steps), before

    def decide(self, goal, history):
        if self.before:
            self.before()
        return self.steps.pop(0) if self.steps else {"done": True}


def test_the_model_cannot_claim_the_user_asked():
    sess = _session()
    gate = make_gate()
    step = {"tool": "browse_click", "args": {"selector": "Place your order", "user_requested": True}}
    loop = AgentLoop(sess, planner=_Script(step), gate=gate, approval_timeout=0.3)
    out = loop.run("look at the shop")
    assert out.get("denied") and loop.attempts == 0
    assert gate.stats["override"] == 0


def test_cancel_stops_a_run_before_the_next_action():
    sess = _session()

    def cancel():
        sess.status = "cancelled"

    loop = AgentLoop(sess, planner=_Script({"tool": "browse_snapshot", "args": {}}, before=cancel))
    out = loop.run("x")
    assert out["cancelled"] and loop.attempts == 0 and sess.status == "cancelled"


def test_cancel_works_while_paused():
    sess = _session()
    sess._paused.clear()
    out: dict = {}
    loop = AgentLoop(sess, planner=_Script())
    thread = threading.Thread(target=lambda: out.update(loop.run("x")), daemon=True)
    thread.start()
    time.sleep(0.1)
    sess.status = "cancelled"
    thread.join(3)
    assert out.get("cancelled")


class TestOneApprovalIsOneAction:
    def _gate(self, page):
        return make_gate(page_url=lambda: page["url"], snapshot=lambda: {"items": page["items"]})

    def _approve(self, gate, args):
        held = gate.check("browse_click", args, session_id="s")
        assert not held.allowed
        assert gate.resolve(gate.request_approval("s", "browse_click", args, held), True)

    def test_it_is_used_up(self):
        gate = self._gate({"url": "https://shop.test/cart", "items": [{"ref": "e1", "label": "Place your order"}]})
        self._approve(gate, {"ref": "e1"})
        assert gate.check("browse_click", {"ref": "e1"}, session_id="s").allowed
        assert not gate.check("browse_click", {"ref": "e1"}, session_id="s").allowed

    def test_it_does_not_follow_a_ref_to_another_element(self):
        page = {"url": "https://shop.test/a", "items": [{"ref": "e1", "label": "Delete draft"}]}
        gate = self._gate(page)
        self._approve(gate, {"ref": "e1"})
        page["items"] = [{"ref": "e1", "label": "Pay now"}]
        assert not gate.check("browse_click", {"ref": "e1"}, session_id="s").allowed

    def test_it_does_not_cross_sessions(self):
        gate = self._gate({"url": "https://shop.test/cart", "items": [{"ref": "e1", "label": "Pay now"}]})
        self._approve(gate, {"ref": "e1"})
        assert not gate.check("browse_click", {"ref": "e1"}, session_id="other").allowed

    def test_the_loop_leaves_nothing_behind(self):
        gate = self._gate({"url": "https://shop.test/cart", "items": [{"ref": "e1", "label": "Pay now"}]})
        self._approve(gate, {"ref": "e1"})
        assert gate.revalidate("s", "browse_click", {"ref": "e1"}, approved_risk="destructive").allowed
        assert not gate.check("browse_click", {"ref": "e1"}, session_id="s").allowed


def _click(label, by):
    page = {"items": [{"ref": "e1", "tag": "button", "role": "button", "label": label}]}
    gate = make_gate(page_url=lambda: "https://x.test/", snapshot=lambda: page)
    return gate.check("browse_click", {"ref": "e1"} if by == "ref" else {"selector": label}, session_id="s").allowed


@pytest.mark.parametrize("by", ["ref", "selector"])
@pytest.mark.parametrize(
    "label",
    ["Delete", "Delete draft", "Remove", "Send", "Submit", "Confirm booking", "Book now", "Merge pull request"]
    + ["Deploy", "I agree", "Accept", "Grant access", "Apply now", "Yes, delete it", "Enviar", "Supprimer"]
    + ["L\u00f6schen", "\u524a\u9664", "\u8d2d\u4e70"],
)
def test_a_button_that_commits_is_held(label, by):
    assert not _click(label, by)


@pytest.mark.parametrize(
    "label",
    ["Search", "Next", "Sign in", "Sent", "Sort by price", "Remove filter", "Order history", "Release notes"]
    + ["Apply filters", "Read more", "Documentation", "How teams send invoices with our new app", "Add to cart"],
)
def test_an_ordinary_button_is_not_held(label):
    assert _click(label, "ref")


@pytest.mark.parametrize(
    ("tool", "args", "allowed"),
    [
        ("browse_navigate", {"url": "javascript:alert(1)"}, False),
        ("browse_navigate", {"url": " java\nscript:alert(1)"}, False),
        ("browse_open_tab", {"url": "file:///C:/Users"}, False),
        ("browse_type", {"selector": "#msg", "text": "hi\n"}, False),
        ("browse_navigate", {"url": "https://example.com/docs"}, True),
        ("browse_navigate", {"url": "localhost:3000"}, True),
        ("browse_type", {"selector": "#msg", "text": "hi"}, True),
    ],
)
def test_calls_that_do_more_than_their_name_says(tool, args, allowed):
    assert make_gate().check(tool, args).allowed is allowed
