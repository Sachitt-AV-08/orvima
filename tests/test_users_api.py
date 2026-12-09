"""Tests for small-userbase accounts, scoped API keys, quotas, and /api/v1 endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from orvima import media
from orvima.api import create_app


def test_user_registration_cap_keys_and_quotas(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ORVIMA_USERS_DB", str(tmp_path / "users.sqlite3"))
    monkeypatch.setenv("ORVIMA_MAX_USERS", "2")
    monkeypatch.setenv("ORVIMA_DEFAULT_REQ_QUOTA", "2")
    monkeypatch.setenv("ORVIMA_DEFAULT_MEDIA_QUOTA", "1")
    monkeypatch.setenv("ORVIMA_BHAASM_URL", "")
    monkeypatch.setenv("ORVIMA_API_TOKEN", "host-secret")

    client = TestClient(create_app())

    r1 = client.post(
        "/api/users/register",
        json={"email": "alice@orvima.in", "password": "password123", "name": "Alice"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["ok"] is True
    assert d1["api_key"].startswith("orv_")
    alice_key = d1["api_key"]
    alice_tok = d1["session_token"]

    r2 = client.post("/api/users/register", json={"email": "bob@orvima.in", "password": "password123"})
    assert r2.status_code == 200

    # Small userbase cap enforced
    r3 = client.post("/api/users/register", json={"email": "carol@orvima.in", "password": "password123"})
    assert r3.status_code == 403

    # Stats & /me work
    stats = client.get("/api/users/stats").json()
    assert stats["users"] == 2 and stats["max_users"] == 2
    me = client.get("/api/users/me", headers={"Authorization": f"Bearer {alice_tok}"})
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "alice@orvima.in"

    # Per-user X-API-Key grants /api/v1/media and charges media quota (1/day)
    monkeypatch.setattr(
        media,
        "media_generate",
        lambda kind, prompt, **kw: {"ok": True, "kind": kind, "prompt": prompt},
    )
    m1 = client.post("/api/v1/media", headers={"X-API-Key": alice_key}, json={"kind": "3d", "prompt": "flange"})
    assert m1.status_code == 200
    assert m1.json()["user"] == "alice@orvima.in"
    assert m1.json()["usage"]["media_today"] == 1

    # 2nd media call hits daily media limit (1)
    m2 = client.post("/api/v1/media", headers={"X-API-Key": alice_key}, json={"kind": "3d", "prompt": "flange"})
    assert m2.status_code == 429

    # Key minting & revocation
    k2 = client.post("/api/users/keys", headers={"Authorization": f"Bearer {alice_tok}"}, json={"label": "ci"}).json()
    assert k2["api_key"].startswith("orv_")
    rev = client.delete(f"/api/users/keys/{d1['key']['id']}", headers={"Authorization": f"Bearer {alice_tok}"})
    assert rev.status_code == 200
    denied = client.post("/api/v1/media", headers={"X-API-Key": alice_key}, json={"kind": "3d", "prompt": "flange"})
    assert denied.status_code == 401

    # Manifest endpoint works cleanly
    man = client.get("/manifest.webmanifest")
    assert man.status_code == 200
    assert man.json()["display"] == "standalone"
