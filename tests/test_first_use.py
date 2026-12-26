"""What a new person meets first: no key, a wrong key, no internet, a port in use. Each has to say what to do."""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from orvima import api, api_access, cli, planner, pool
from orvima.errors import NoAnswerError

GOOGLE_SAYS_NO = {"error": {"code": 400, "message": "API key not valid.", "details": [{"reason": "API_KEY_INVALID"}]}}


@pytest.fixture
def service():
    """A stand-in AI service that answers every question with one status."""
    says = SimpleNamespace(code=401, body={}, asked=[])

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            says.asked.append(self.path)
            body = json.dumps(says.body).encode()
            self.send_response(says.code)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    says.url = f"http://127.0.0.1:{server.server_port}"
    yield says
    server.shutdown()
    server.server_close()


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(planner, "_ollama_models", lambda: [])
    monkeypatch.setattr(planner, "_bhaasm_available", lambda: ("", ""))
    return TestClient(api.create_app())


@pytest.mark.parametrize("provider", ["gemini", "anthropic", "openai"])
@pytest.mark.parametrize("code, body, words", [
    (401, {}, "refused the key"), (400, GOOGLE_SAYS_NO, "refused the key"),
    (429, {}, "limit is reached"), (404, {}, "does not have that model"),
])
def test_the_chat_says_why_the_ai_did_not_answer(web, service, provider, code, body, words, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    service.code, service.body = code, body
    ask = {"prompt": "hi", "provider": provider, "base_url": service.url}
    key = {"X-Provider-Key": "made-up-key"}
    plain = web.post("/api/chat", json=ask, headers=key)
    assert plain.status_code == 502 and words in plain.json()["detail"]
    # The page uses this one. For Gemini, Claude and saved keys it was cut off without a word.
    told = json.loads(web.post("/api/chat/stream", json=ask, headers=key).text.removeprefix("data: "))
    assert words in told["error"] and told["done"]
    assert "HTTP" not in told["error"]
    assert not any("made-up-key" in path for path in service.asked)


def test_a_saved_wrong_key_is_named_as_that(web, service, monkeypatch, tmp_path):
    import dataclasses

    monkeypatch.setenv("ORVIMA_KEYS_DIR", str(tmp_path))
    for name in ("GEMINI_API_KEY", "ORVIMA_GEMINI_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(pool, "SERVICES", tuple(dataclasses.replace(s, base=service.url) for s in pool.SERVICES[:1]))
    monkeypatch.setattr(pool, "_shared", None)
    service.code, service.body = 400, GOOGLE_SAYS_NO
    saved = web.post(f"/api/keys/{pool.SERVICES[0].name}", json={"key": "made-up-key"}).json()
    assert (saved["works"], saved["why"]) == (False, "key refused")
    told = web.post("/api/chat/stream", json={"prompt": "hi"}).text
    assert told.count("key refused") == 1


def test_no_internet_is_said_soon_and_as_that(monkeypatch):
    monkeypatch.setattr(pool, "OFFLINE_SECONDS", 0.2)
    slots = [pool.Slot(s, "k", s.models[0][0], False, 0) for s in pool.SERVICES[:2]]

    def offline(_slot):
        raise httpx.ConnectError("no route")

    started = time.monotonic()
    with pytest.raises(pool.NoModelError, match="internet"):
        pool.ModelPool(slots).call(offline)
    assert time.monotonic() - started < 5


def test_a_task_says_why_the_ai_did_not_answer(service):
    asks = planner.LLMPlanner(base=service.url, key="made-up", model="m", provider="openai")
    with pytest.raises(NoAnswerError, match="refused the key"):
        asks.decide("g", [])


def test_a_port_in_use_is_said_before_a_link_is_given(capsys, monkeypatch):
    monkeypatch.setattr("uvicorn.run", lambda *_a, **_kw: pytest.fail("it started anyway"))
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen(1)
        port = other.getsockname()[1]
        monkeypatch.setattr(cli, "_orvima_answers", lambda p: False)
        assert cli.cmd_serve("127.0.0.1", port, "demo") == 1
        said = capsys.readouterr()
        assert "another program is using port" in said.err and "Open Orvima" not in said.out
        monkeypatch.setattr(cli, "_orvima_answers", lambda p: True)
        assert cli.cmd_serve("127.0.0.1", port, "demo") == 1
        assert f"already running. Open http://127.0.0.1:{port}" in capsys.readouterr().err
    assert cli.cmd_serve("127.0.0.1", 99999, "demo") == 1
    assert "not a port" in capsys.readouterr().err


def test_the_ais_own_browser_keeps_off_the_pages_of_serve(monkeypatch):
    monkeypatch.setattr("uvicorn.run", lambda *_a, **_kw: None)
    monkeypatch.setattr(cli, "_keep_jobs", lambda app: None)
    monkeypatch.setattr(api_access, "_approval_ports", set())
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert cli.cmd_serve("127.0.0.1", port, "demo") == 0
    assert api_access.is_approval_address(f"http://127.0.0.1:{port}/phone")


def test_the_health_check_promises_nothing_that_does_not_happen(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_KEYS_DIR", str(tmp_path))
    for service in pool.SERVICES:
        for name in service.env:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("ORVIMA_LLM_KEY", raising=False)
    monkeypatch.setattr("orvima.browser._auto_detach_url", lambda: "http://127.0.0.1:9222")
    monkeypatch.setattr(cli, "detect_channel", lambda: "chrome")
    cli.cmd_doctor("real")
    said = capsys.readouterr().out
    assert "orvima keys add gemini" in said
    assert "starter config" not in said  # nothing writes one
    assert "will attach" not in said and "--attach http://127.0.0.1:9222" in said  # only when asked to
    pool.save_key(pool.SERVICES[0].name, "made-up-key")
    cli.cmd_doctor("real")
    said = capsys.readouterr().out
    assert pool.SERVICES[0].title in said and "additionally needs" not in said and "made-up-key" not in said


def test_a_spoken_command_uses_the_saved_key(monkeypatch):
    # It asked for Ollama whenever no key came with the request, so a saved key was never used.
    from orvima import remote_desktop, voice_worker

    asked = {}
    monkeypatch.delenv("ORVIMA_VOICE_WORKER_URL", raising=False)
    monkeypatch.setattr(voice_worker, "_hear", lambda raw, language: ("open the calculator", 1.0))
    monkeypatch.setattr(voice_worker, "_speak", lambda text: ("/artifacts/x.wav", 1.0))
    monkeypatch.setattr(
        remote_desktop, "run_remote_brain_goal", lambda *_a, **kw: asked.update(kw) or {"ok": True, "summary": "done"}
    )
    client = TestClient(api.create_app())
    got = client.post("/api/voice/converse", files={"file": ("a.webm", b"x", "audio/webm")}, data={"mode": "agent"})
    assert got.json()["reply"] == "done" and asked["provider"] == "auto"


def test_a_model_on_this_computer_needs_no_key_and_keeps_the_talk_here(web, service, monkeypatch, tmp_path):
    # As in the README. Without a key it was passed over, and the talk went to an online service instead.
    monkeypatch.setenv("ORVIMA_KEYS_DIR", str(tmp_path))
    monkeypatch.setattr(pool, "_shared", None)
    pool.save_key(pool.SERVICES[0].name, "made-up-key")
    monkeypatch.setattr(pool.ModelPool, "ask", lambda *_a, **_kw: pytest.fail("asked an online service"))
    monkeypatch.delenv("ORVIMA_LLM_KEY", raising=False)
    monkeypatch.setenv("ORVIMA_LLM_BASE", service.url)
    monkeypatch.setenv("ORVIMA_LLM_MODEL", "llama3.1")
    service.code, service.body = 200, {"choices": [{"message": {"content": "from here"}}]}
    asks = planner.make_planner("real")
    assert (asks._base, asks._model) == (service.url, "llama3.1")
    assert web.post("/api/chat", json={"prompt": "hi"}).json()["reply"] == "from here"
    from orvima import meeting, voice_call

    assert voice_call._answer([{"role": "user", "text": "hi"}]) == "from here"
    assert meeting._ask("s", "u", str, lambda: False) == "from here"


def test_no_browser_and_a_second_copy_are_said_in_words():
    # What Playwright and Chromium really said on Windows, shortened.
    from orvima.browser import _why_not_started

    none = "BrowserType.launch_persistent_context: Executable doesn't exist at C:\\x\\chrome.exe\n╔══╗\n║ Looks like"
    assert "Install Chrome" in _why_not_started(none) and "╔" not in _why_not_started(none)
    logs = "\nBrowser logs:\n\n<launching> chrome.exe --disable-sync\n  - <process did exit: exitCode={}, signal=null>"
    closed = "BrowserType.launch_persistent_context: Target page, context or browser has been closed" + logs
    assert "another Orvima has it open" in _why_not_started(closed.format(21))
    other = _why_not_started(closed.format(127))
    assert other.endswith("has been closed") and "--disable" not in other


def test_no_microphone_is_said_in_words(monkeypatch):
    from orvima import voice_call

    def none(*_a, **_kw):
        raise OSError("Error querying device -1")

    monkeypatch.setattr(voice_call, "_AUDIO_AVAILABLE", True)
    monkeypatch.setattr(voice_call, "sd", SimpleNamespace(rec=none, InputStream=none, play=none), raising=False)
    assert "No microphone could be used" in voice_call.voice_call_record(0.1)["error"]


def test_nobody_waits_for_a_program_that_is_not_running(monkeypatch):
    # Windows takes two seconds to say that nothing listens. That was four seconds on every chat message.
    from orvima import browser_helpers

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        closed = free.getsockname()[1]
    monkeypatch.setenv("ORVIMA_BHAASM_URL", f"http://127.0.0.1:{closed}")
    monkeypatch.setattr(browser_helpers, "_DEFAULT_DEBUG_PORTS", (closed,) * 5)
    started = time.monotonic()
    assert planner._bhaasm_available()[0] == f"http://127.0.0.1:{closed}/v1"  # chosen by hand, so it is kept
    assert browser_helpers._auto_detach_url() is None
    assert time.monotonic() - started < 2.5
    with socket.socket() as open_one:
        open_one.bind(("127.0.0.1", 0))
        open_one.listen(1)
        assert not browser_helpers.nobody_there(f"http://127.0.0.1:{open_one.getsockname()[1]}/x")
    assert not browser_helpers.nobody_there("http://192.0.2.1:8765")  # another computer: not judged here


@pytest.mark.parametrize("said", [
    "This model's maximum context length is 8192 tokens.", "the request exceeds the available context size",
    "The input token count (2000000) exceeds the maximum number of tokens allowed (1048576).",
])
def test_a_text_that_is_too_long_is_not_met_with_try_again(said):
    import httpx

    from orvima.errors import ai_trouble

    request = httpx.Request("POST", "https://a.example/v1")
    answer = httpx.Response(400, request=request, text=said)
    assert "too long" in ai_trouble(httpx.HTTPStatusError("x", request=request, response=answer))
