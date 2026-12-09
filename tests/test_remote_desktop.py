"""Tests for AnyDesk-style Remote Desktop + Brain streaming, input, relay, and safety."""

from __future__ import annotations

import threading
import time

from fastapi.testclient import TestClient

from orvima import mcp_server, remote_desktop, tool_annotations
from orvima.api import create_app


def test_remote_tools_annotated_and_packed() -> None:
    for fn in remote_desktop.REMOTE_TOOLS:
        beh = tool_annotations.for_tool(fn.__name__)
        assert beh.why
    assert "remote" in mcp_server.parse_packs("all")


def test_local_desktop_capture_and_peer_list() -> None:
    frame = remote_desktop.capture_desktop_frame(quality=60, max_width=640, fmt="jpeg")
    if frame.get("ok"):
        assert frame["mime"] == "image/jpeg"
        assert frame["bytes"].startswith(b"\xff\xd8")
    peers = remote_desktop.list_all_peers()
    assert any(p["id"] == "local:desktop" for p in peers)


def test_run_remote_brain_sentinel_block(monkeypatch) -> None:
    monkeypatch.setattr(
        remote_desktop,
        "desktop_snapshot",
        lambda peer_id="local:desktop": {
            "ok": True,
            "device": peer_id,
            "window": "1920x1080",
            "items": ["screen 1920x1080"],
            "screen_text": "Terminal window",
            "screenshot_b64": "",
        },
    )

    class _FakeGate:
        def check(self, tool, args=None, **_kw):
            class _V:
                allowed = False
                risk = "destructive"
                reason = "Blocked risky desktop click"

            return _V()

    class _ScriptedPlanner:
        def decide(self, _goal, _hist, image_b64=None):
            return {"tool": "desktop_click", "args": {"x": 100, "y": 200}}

    out = remote_desktop.run_remote_brain_goal(
        "local:desktop",
        "Delete system folder",
        planner=_ScriptedPlanner(),
        gate=_FakeGate(),
    )
    assert out["ok"] is False
    assert out["blocked_by_sentinel"] is True
    assert out["risk"] == "destructive"


def test_remote_relay_websocket_and_api(monkeypatch) -> None:
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    client = TestClient(create_app())

    def _peer_loop(ws) -> None:
        welcome = ws.receive_json()
        assert welcome["peer_id"] == "studio-node"
        ws.send_json({"type": "register", "hostname": "studio-pc", "os": "Linux", "width": 1280, "height": 720})
        ack = ws.receive_json()
        assert ack["type"] == "ack"
        while True:
            try:
                req = ws.receive_json()
            except Exception:
                break
            if req.get("action") == "input":
                ws.send_json({"id": req["id"], "result": {"ok": True, "echo": req["params"]}})

    with client.websocket_connect("/ws/remote/studio-node") as ws:
        t = threading.Thread(target=_peer_loop, args=(ws,), daemon=True)
        t.start()
        for _ in range(20):
            if remote_desktop.REMOTE_HUB.has_peer("studio-node"):
                break
            time.sleep(0.05)

        peers_res = client.get("/api/remote/peers")
        assert peers_res.status_code == 200
        ids = [p["id"] for p in peers_res.json()["peers"]]
        assert "peer:studio-node" in ids

        inp_res = client.post(
            "/api/remote/input/peer:studio-node",
            json={"action": "click", "params": {"x": 320, "y": 240}},
        )
        assert inp_res.status_code == 200
        assert inp_res.json()["ok"] is True
        assert inp_res.json()["echo"]["action"] == "click"
        ws.close()
        t.join(timeout=2.0)

    monkeypatch.setattr(
        remote_desktop,
        "run_remote_brain_goal",
        lambda peer_id, goal, **kw: {"ok": True, "peer_id": peer_id, "goal": goal, "provider": kw.get("provider")},
    )
    brain_res = client.post(
        "/api/remote/brain",
        headers={"X-Provider-Key": "AIzaKey"},
        json={"peer_id": "daemon:pixel", "goal": "Open Clock", "provider": "gemini"},
    )
    assert brain_res.status_code == 200
    assert brain_res.json()["peer_id"] == "daemon:pixel"


def test_real_sentinel_gate_on_android_and_desktop_tools() -> None:
    from orvima.sentinel_gate import make_gate

    gate = make_gate()
    assert gate.check("android_devices", {}).allowed is True
    assert gate.check("android_snapshot", {"device_id": "p1"}).allowed is True
    assert gate.check("android_screenshot", {"device_id": "p1"}).allowed is True
    assert gate.check("desktop_peers", {}).allowed is True
    assert gate.check("desktop_snapshot", {"peer_id": "local:desktop"}).allowed is True

    ok_tap = gate.check("android_tap", {"target": "a1", "target_label": "Settings"})
    assert ok_tap.allowed is True
    assert ok_tap.risk == "low"

    ok_click = gate.check("desktop_click", {"x": 100, "y": 200})
    assert ok_click.allowed is True

    pay_tap = gate.check("android_tap", {"target": "a2", "target_label": "Pay Now"})
    assert pay_tap.allowed is False
    assert pay_tap.risk == "outward"

    del_tap = gate.check("android_tap", {"target": "Delete Account"})
    assert del_tap.allowed is False


def test_remote_node_ws_url_and_cli_parsing() -> None:
    assert (
        remote_desktop._normalize_remote_ws_url("https://api.orvima.in/", "studio pc", api_key="orv_1")
        == "wss://api.orvima.in/ws/remote/studio%20pc?api_key=orv_1"
    )
    assert (
        remote_desktop._normalize_remote_ws_url("http://192.168.31.133:8301", "pi4")
        == "ws://192.168.31.133:8301/ws/remote/pi4"
    )

