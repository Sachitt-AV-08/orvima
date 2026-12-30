"""Tests for orvima.saas_api module."""

from orvima.saas_api import (
    BASE_PORT,
    MAX_SESSIONS,
    SESSION_TTL_MINUTES,
    DeployedSession,
    DeployRequest,
    health,
    list_sessions,
)


def test_deploy_request_model():
    req = DeployRequest(start_url="https://example.com")
    assert req.start_url == "https://example.com"


def test_deployed_session_defaults():
    sess = DeployedSession(
        id="test",
        port=8302,
        pid=1234,
        created=0.0,
        expires=100.0,
        cdp_url="http://x",
        ws_url="ws://x",
        status="running",
    )
    assert sess.id == "test"
    assert sess.port == 8302


def test_health():
    result = health()
    assert isinstance(result, dict)


def test_list_sessions():
    result = list_sessions()
    assert isinstance(result, (list, dict))


def test_constants():
    assert isinstance(BASE_PORT, int)
    assert isinstance(MAX_SESSIONS, int)
    assert isinstance(SESSION_TTL_MINUTES, int)
    assert MAX_SESSIONS > 0


def test_another_website_or_computer_cannot_start_browsers(monkeypatch):
    from fastapi.testclient import TestClient

    from orvima import saas_api

    started = []
    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)
    monkeypatch.setattr(saas_api, "_sessions", {})
    monkeypatch.setattr(saas_api, "_launch_chromium", lambda port, headless: started.append(port) or (None, "ws://x"))
    here = TestClient(saas_api.app)
    assert here.post("/api/deploy", json={}, headers={"Origin": "https://evil.example"}).status_code == 401
    away = TestClient(saas_api.app, client=("192.168.1.20", 5000))
    assert away.post("/api/deploy", json={}).status_code == 401
    assert not started
    monkeypatch.setenv("ORVIMA_API_TOKEN", "made-up-token")
    assert away.post("/api/deploy", json={}, headers={"X-Orvima-Token": "made-up-token"}).status_code == 200
    assert here.post("/api/deploy", json={}).status_code == 200


def test_a_browser_that_is_already_there_is_not_given_out(monkeypatch):
    import socket

    from orvima import saas_api

    with socket.socket() as own:
        own.bind(("127.0.0.1", 0))
        own.listen(1)
        taken = own.getsockname()[1]
        monkeypatch.setattr(saas_api, "_port_counter", taken)
        assert saas_api._next_port() != taken
