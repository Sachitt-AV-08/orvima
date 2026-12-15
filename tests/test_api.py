"""Tests for orvima.api module."""

from __future__ import annotations

import io
import json
import urllib.error

from fastapi.testclient import TestClient

from orvima import planner
from orvima.api import app, configured_token, create_app, gate_status, token_ok


class _FakeUrlResponse:
    def __init__(self, body: bytes | list[bytes]) -> None:
        if isinstance(body, list):
            self._lines = body
            self._raw = b"".join(body)
        else:
            self._raw = body
            self._lines = body.splitlines(keepends=True)

    def read(self) -> bytes:
        return self._raw

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False


def test_create_app():
    app = create_app()
    assert app is not None


def test_app_instance():
    assert app is not None


def test_configured_token():
    result = configured_token()
    assert result is None or isinstance(result, str)


def test_token_ok():
    result = token_ok("test-token")
    assert isinstance(result, bool)


def test_gate_status():
    result = gate_status()
    assert isinstance(result, str)


def test_chat_api_and_stream_ollama_gemini_anthropic(monkeypatch) -> None:
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    monkeypatch.setattr(planner, "_ollama_models", lambda: ["bhaasm:v2.1"])

    client = TestClient(create_app())
    brain = client.get("/api/brain")
    assert brain.status_code == 200
    assert "bhaasm:v2.1" in brain.json().get("ollama_models", [])

    monkeypatch.setattr(
        planner,
        "resolve_chat_backend",
        lambda **_kw: ("openai", "http://127.0.0.1:11434/v1", "ollama", "bhaasm:v2.1"),
    )
    stream_lines = [
        b'data: {"choices":[{"delta":{"reasoning":"ponder"}}]}\n\n',
        b'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n',
        b'data: {"choices":[{"delta":{"content":"world!"}}]}\n\n',
        b"data: [DONE]\n\n",
    ]
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=180: _FakeUrlResponse(stream_lines),
    )
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "provider": "ollama",
            "model": "bhaasm:v2.1",
        },
    ) as resp:
        assert resp.status_code == 200
        text = "".join(resp.iter_text())
    assert '"delta": "Hello "' in text
    assert '"reply": "Hello world!"' in text

    monkeypatch.setattr(
        planner,
        "resolve_chat_backend",
        lambda **_kw: (
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta",
            "AQ.testKey",
            "gemini-3.5-flash-lite",
        ),
    )
    calls: list[str] = []

    def _fake_gemini_open(req, timeout=120):
        calls.append(req.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(req.full_url, 503, "Busy", {}, io.BytesIO(b"busy"))
        payload = json.dumps(
            {"candidates": [{"content": {"parts": [{"text": "Rick Roll ready!"}]}}]}
        ).encode("utf-8")
        return _FakeUrlResponse(payload)

    monkeypatch.setattr("urllib.request.urlopen", _fake_gemini_open)
    chat_res = client.post(
        "/api/chat",
        headers={"X-Provider-Key": "AQ.testKey"},
        json={"prompt": "who are you?", "provider": "gemini"},
    )
    assert chat_res.status_code == 200
    assert chat_res.json()["reply"] == "Rick Roll ready!"
    assert len(calls) == 2
    assert "key=AQ.testKey" in calls[0]

    monkeypatch.setattr(
        planner,
        "resolve_chat_backend",
        lambda **_kw: (
            "anthropic",
            "https://api.anthropic.com/v1",
            "sk-ant-test",
            "claude-3-5-sonnet-latest",
        ),
    )
    ant_payload = json.dumps({"content": [{"text": "Claude online."}]}).encode("utf-8")
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=120: _FakeUrlResponse(ant_payload),
    )
    ant_res = client.post(
        "/api/chat",
        headers={"X-Provider-Key": "sk-ant-test"},
        json={"prompt": "ping", "provider": "anthropic"},
    )
    assert ant_res.status_code == 200
    assert ant_res.json()["reply"] == "Claude online."


def test_chat_stream_empty_delta_falls_back_to_nonstream(monkeypatch) -> None:
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    monkeypatch.setattr(
        planner,
        "resolve_chat_backend",
        lambda **_kw: ("openai", "http://127.0.0.1:11434/v1", "", "bhaasm:v2.1"),
    )

    def _fake_stream_then_fallback(req, timeout=180):
        raw = req.data or b""
        if b'"stream": true' in raw:
            return _FakeUrlResponse(
                [b'data: {"choices":[{"delta":{"content":""}}]}\n\n', b"data: [DONE]\n\n"]
            )
        return _FakeUrlResponse(
            json.dumps({"choices": [{"message": {"content": "Fallback ok!"}}]}).encode("utf-8")
        )

    monkeypatch.setattr("urllib.request.urlopen", _fake_stream_then_fallback)
    client = TestClient(create_app())
    with client.stream("POST", "/api/chat/stream", json={"prompt": "test fallback"}) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "Fallback ok!" in body


def test_v1_chat_media_api_key_and_remote_stream(monkeypatch) -> None:
    import types

    import orvima.media as media_mod
    import orvima.remote_desktop as rd_mod
    import orvima.users as users_mod

    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    client = TestClient(create_app())

    # 401 when missing/invalid orv_ API key
    monkeypatch.setattr(users_mod, "verify_and_meter_api_key", lambda *_a, **_kw: None)
    assert client.post("/api/v1/chat", json={"prompt": "hi"}).status_code == 401
    assert client.post("/api/v1/media", json={"kind": "image", "prompt": "cat"}).status_code == 401

    # 429 on QuotaExceededError
    def _quota(*_a, **_kw):
        raise users_mod.QuotaExceededError("daily limit reached")

    monkeypatch.setattr(users_mod, "verify_and_meter_api_key", _quota)
    assert client.post("/api/v1/chat", headers={"X-API-Key": "orv_1"}, json={"prompt": "hi"}).status_code == 429
    assert (
        client.post(
            "/api/v1/media", headers={"X-API-Key": "orv_1"}, json={"kind": "image", "prompt": "cat"}
        ).status_code
        == 429
    )

    # 200 metered /api/v1/chat and /api/v1/media
    monkeypatch.setattr(
        users_mod,
        "verify_and_meter_api_key",
        lambda *_a, **_kw: (types.SimpleNamespace(email="dev@orvima.in"), {"calls_today": 1}),
    )
    monkeypatch.setattr(
        planner,
        "resolve_chat_backend",
        lambda **_kw: ("openai", "http://127.0.0.1:11434/v1", "", "bhaasm:v2.1"),
    )
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=120: _FakeUrlResponse(
            json.dumps({"choices": [{"message": {"content": "V1 ok"}}]}).encode("utf-8")
        ),
    )
    chat_v1 = client.post("/api/v1/chat", headers={"X-API-Key": "orv_1"}, json={"prompt": "hi"})
    assert chat_v1.status_code == 200
    assert chat_v1.json()["user"] == "dev@orvima.in"

    monkeypatch.setattr(media_mod, "media_generate", lambda *_a, **_kw: {"ok": True, "kind": "image"})
    med_v1 = client.post(
        "/api/v1/media", headers={"X-API-Key": "orv_1"}, json={"kind": "image", "prompt": "cat"}
    )
    assert med_v1.status_code == 200
    assert med_v1.json()["ok"] is True

    # Remote MJPEG stream 1 frame then stop cleanly
    frames = iter([{"ok": True, "mime": "image/jpeg", "bytes": b"JPEG"}, {"ok": False}])
    monkeypatch.setattr(rd_mod, "peer_frame", lambda *_a, **_kw: next(frames))
    with client.stream("GET", "/api/remote/stream/local:desktop?fps=10") as sresp:
        assert sresp.status_code == 200
        raw_stream = b"".join(sresp.iter_bytes())
    assert b"--frame\r\nContent-Type: image/jpeg" in raw_stream


def test_public_guard_rate_limit_and_token_cap(monkeypatch):
    import types

    import pytest
    from fastapi import HTTPException
    from orvima import api

    api._PUBLIC_RATE_BUCKETS.clear()
    monkeypatch.setenv("ORVIMA_PUBLIC_RATE_LIMIT", "2")
    monkeypatch.setenv("ORVIMA_PUBLIC_RATE_WINDOW_S", "60")

    def _req(headers):
        return types.SimpleNamespace(headers=headers)

    assert api._enforce_public_guard(_req({}), 1024) == 1024
    assert api._enforce_public_guard(_req({"CF-Connecting-IP": "1.2.3.4", "X-Provider-Key": "k"}), 1024) == 1024
    assert api._enforce_public_guard(_req({"CF-Connecting-IP": "1.2.3.4"}), 1024) == 512
    assert api._enforce_public_guard(_req({"CF-Connecting-IP": "1.2.3.4"}), 256) == 256
    with pytest.raises(HTTPException) as exc:
        api._enforce_public_guard(_req({"CF-Connecting-IP": "1.2.3.4"}), 256)
    assert exc.value.status_code == 429
