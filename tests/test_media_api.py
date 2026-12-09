"""Tests for capability-aware media endpoints and annotations."""

from __future__ import annotations

from fastapi.testclient import TestClient

from orvima import media, tool_annotations
from orvima.api import create_app


def test_media_tools_all_annotated() -> None:
    for fn in media.MEDIA_TOOLS:
        beh = tool_annotations.for_tool(fn.__name__)
        assert beh.why


def test_api_media_capabilities_and_brain() -> None:
    client = TestClient(create_app())
    r_caps = client.get("/api/media/capabilities")
    assert r_caps.status_code == 200
    data = r_caps.json()
    assert data["ok"] is True
    assert "host" in data
    assert "modalities" in data["host"]

    r_brain = client.get("/api/brain")
    assert r_brain.status_code == 200
    brain = r_brain.json()
    assert "capabilities" in brain
    assert "modalities" in brain["capabilities"]


def test_api_media_generate_routes_to_worker(monkeypatch) -> None:
    monkeypatch.setattr(
        media,
        "media_generate",
        lambda kind, prompt, **kw: {
            "ok": True,
            "kind": kind,
            "prompt": prompt,
            "routed_via": kw.get("worker_url") or "local",
        },
    )
    client = TestClient(create_app())
    r = client.post(
        "/api/media/generate",
        json={"kind": "image", "prompt": "a clean wireframe torus", "worker_url": "http://127.0.0.1:8766"},
    )
    assert r.status_code == 200
    out = r.json()
    assert out["ok"] is True
    assert out["kind"] == "image"
    assert out["routed_via"] == "http://127.0.0.1:8766"
