"""Strangers must not see or drive the owner's devices, however they arrive."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from orvima import remote_desktop
from orvima.api import create_app

TOKEN = "owner-secret"
PRIVATE_GETS = (
    "/api/remote/frame/local:desktop",
    "/api/remote/peers",
    "/api/android/devices",
    "/api/android/snapshot",
    "/api/android/screen",
    "/api/sessions",
    "/api/traces",
    "/api/approvals",
    "/api/device/approvals",
)
TUNNEL = {"Host": "api.example.com", "CF-Connecting-IP": "203.0.113.9"}


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("ORVIMA_USERS_DB", str(tmp_path / "users.db"))
    frame = {"ok": True, "bytes": b"x", "mime": "image/png"}
    monkeypatch.setattr(remote_desktop, "peer_frame", lambda *_a, **_k: frame)
    monkeypatch.setattr(remote_desktop, "peer_input", lambda *_a, **_k: {"ok": True})


def _user_key(client: TestClient) -> str:
    made = client.post("/api/users/register", json={"email": "stranger@example.com", "password": "long-enough-pw-1"})
    assert made.status_code == 200, made.text
    body = made.json()
    key = body.get("api_key") or body.get("key") or (body.get("user") or {}).get("api_key")
    if isinstance(key, dict):
        key = key.get("key") or key.get("api_key")
    assert key and key.startswith("orv_"), body
    return key


@pytest.mark.parametrize("token", ["", TOKEN])
@pytest.mark.parametrize("path", PRIVATE_GETS)
def test_a_tunnelled_stranger_sees_nothing(monkeypatch, token, path):
    monkeypatch.setenv("ORVIMA_API_TOKEN", token)
    assert TestClient(create_app()).get(path, headers=TUNNEL).status_code == 401


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "evil.example"},  # DNS rebinding
        {"X-Forwarded-For": "203.0.113.9"},
        {"Origin": "https://evil.example"},
    ],
)
def test_loopback_is_not_enough_to_count_as_local(monkeypatch, headers):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    client = TestClient(create_app())
    assert client.get("/api/remote/frame/local:desktop").status_code == 200
    assert client.get("/api/remote/frame/local:desktop", headers=headers).status_code == 401
    typed = client.post("/api/remote/input/local:desktop", json={"action": "type", "params": {}}, headers=headers)
    assert typed.status_code == 401


def test_a_self_registered_user_cannot_control_devices(monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", TOKEN)
    client = TestClient(create_app())
    headers = {"X-API-Key": _user_key(client), **TUNNEL}
    for path in PRIVATE_GETS:
        assert client.get(path, headers=headers).status_code == 401, path
    for path, body in (
        ("/api/remote/input/local:desktop", {"action": "click", "params": {"x": 1, "y": 1}}),
        ("/api/remote/brain", {"goal": "open notepad"}),
        ("/api/android/action", {"tool": "android_key", "args": {"key": "home"}}),
        ("/api/approvals/abc", {"approved": True}),
        ("/api/device/approvals/abc", {"approved": True}),
        ("/api/sessions", {"goal": "x"}),
    ):
        assert client.post(path, json=body, headers=headers).status_code == 401, path
        # Same refusal at this machine: the key itself grants no device access.
        local = client.post(path, json=body, headers={"X-API-Key": headers["X-API-Key"]})
        assert local.status_code == 401 or path == "/api/sessions", path


@pytest.mark.parametrize("header", ["X-Orvima-Token", "X-API-Key"])
def test_the_owner_token_works_from_anywhere(monkeypatch, header):
    monkeypatch.setenv("ORVIMA_API_TOKEN", TOKEN)
    client = TestClient(create_app())
    headers = {header: TOKEN, **TUNNEL}
    assert client.get("/api/remote/frame/local:desktop", headers=headers).status_code == 200
    sent = client.post("/api/remote/input/local:desktop", json={"action": "move", "params": {}}, headers=headers)
    assert sent.status_code == 200


def test_health_and_accounts_stay_public(monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", TOKEN)
    client = TestClient(create_app())
    assert client.get("/api/health", headers=TUNNEL).status_code == 200


def test_browser_can_read_the_refusal(monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", TOKEN)
    res = TestClient(create_app()).get("/api/remote/peers", headers={**TUNNEL, "Origin": "https://orvima.in"})
    assert res.status_code == 401
    assert res.headers["access-control-allow-origin"] == "https://orvima.in"


@pytest.mark.parametrize("path", ["/ws/remote/evil", "/ws/android/evil"])
def test_a_stranger_cannot_register_a_device(monkeypatch, path):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    client = TestClient(create_app())
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(path, headers=TUNNEL) as ws:
        ws.receive_json()


def test_a_user_key_cannot_aim_the_server_at_another_url(monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", TOKEN)
    client = TestClient(create_app())
    headers = {"X-API-Key": _user_key(client), **TUNNEL}
    body = {"prompt": "hi", "base_url": "http://169.254.169.254/v1"}
    assert client.post("/api/chat", json=body, headers=headers).status_code == 403
    assert client.post("/api/chat/stream", json=body, headers=headers).status_code == 403
