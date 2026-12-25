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


def test_instant_grammar_and_safety_interrupts(monkeypatch) -> None:
    from orvima.instant_grammar import match_instant_command

    assert match_instant_command("Hey Orvima, please open notepad.") == (
        "desktop_open",
        {"target": "notepad", "peer_id": "local:desktop"},
    )
    assert match_instant_command("scroll down a little") == (
        "desktop_scroll",
        {"delta": -2, "peer_id": "local:desktop"},
    )
    assert match_instant_command("next tab") == (
        "desktop_hotkey",
        {"keys": ["ctrl", "tab"], "peer_id": "local:desktop"},
    )
    assert match_instant_command("press ctrl+c") == (
        "desktop_hotkey",
        {"keys": ["ctrl", "c"], "peer_id": "local:desktop"},
    )
    assert match_instant_command("type Hello World!") == (
        "desktop_type",
        {"text": "Hello World!", "submit": False, "peer_id": "local:desktop"},
    )
    assert match_instant_command("summarize the PDF on my screen and email it") is None

    # Verify instant path executes without invoking planner
    # The brain looks tools up in REMOTE_TOOLS, so replacing the module attribute
    # alone would leave the real one running.
    called = []

    def desktop_open(target="", peer_id="local:desktop"):
        called.append(target)
        return {"ok": True, "opened": target}

    monkeypatch.setattr(remote_desktop, "REMOTE_TOOLS", (desktop_open,))
    out = remote_desktop.run_remote_brain_goal("local:desktop", "open notepad")
    assert out["ok"] is True
    assert out["instant"] is True
    assert out["steps"] == 1
    assert called == ["notepad"]

    # Verify double-Esc kill-switch triggers on second press within 0.8s
    mon = remote_desktop._UserInterruptMonitor()
    states = iter([True, False, True])
    monkeypatch.setattr(mon, "_is_esc_down", lambda: next(states))
    monkeypatch.setattr(mon, "_read_cursor_pos", lambda: None)
    assert mon.check_interrupted(now=1.0) is None
    assert mon.check_interrupted(now=1.1) is None
    assert "Esc pressed twice" in (mon.check_interrupted(now=1.2) or "")

    # Verify dry_run does not invoke desktop_open
    called.clear()
    dry = remote_desktop.run_remote_brain_goal("local:desktop", "open notepad", dry_run=True)
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert dry["would_run"]["tool"] == "desktop_open"
    assert called == []

    # Verify Android instant command grammar
    from orvima.instant_grammar import match_instant_android_command

    assert match_instant_android_command("go back", device="emu-1") == (
        "android_key",
        {"key": "back", "device": "emu-1"},
    )
    assert match_instant_android_command("open wifi settings") == ("android_open_settings", {"panel": "wifi"})
    assert match_instant_android_command("open WhatsApp") == ("android_open_app", {"package_or_name": "whatsapp"})
    assert match_instant_android_command("volume up") == ("android_volume", {"stream": "media", "percent": 75})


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

    # A bare coordinate says nothing about what is under it, so a human decides.
    assert gate.check("desktop_click", {"x": 100, "y": 200}).allowed is False
    assert gate.check("desktop_click", {"x": 100, "y": 200, "target_label": "Settings"}).allowed is True
    assert gate.check("desktop_click", {"x": 100, "y": 200, "target_label": "Pay now"}).allowed is False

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


def test_remote_desktop_capture_input_hub_node_and_brain_loop(monkeypatch) -> None:
    import json
    import os
    import subprocess
    import sys
    import types

    import PIL.ImageGrab as image_grab
    from PIL import Image

    sample_img = Image.new("RGBA", (1600, 900), color=(20, 30, 40, 255))
    monkeypatch.setattr(image_grab, "grab", lambda all_screens=False: sample_img)
    jpg = remote_desktop.capture_desktop_frame(quality=80, max_width=800, fmt="jpeg")
    assert jpg["ok"] is True
    assert jpg["mime"] == "image/jpeg"
    assert jpg["stream_width"] == 800
    assert jpg["stream_height"] == 450

    png = remote_desktop.capture_desktop_frame(max_width=0, fmt="png")
    assert png["ok"] is True
    assert png["mime"] == "image/png"

    snap = remote_desktop.desktop_snapshot("local:desktop")
    assert snap["ok"] is True
    assert snap["window"] == "1600x900"

    if os.name == "nt":
        recorded: list[tuple[str, object]] = []
        monkeypatch.setattr(
            remote_desktop,
            "_win32_move_cursor",
            lambda x, y: recorded.append(("move", (x, y))),
        )
        monkeypatch.setattr(
            remote_desktop,
            "_win32_click",
            lambda x, y, button="left", double=False: recorded.append(("click", (x, y, button, double))),
        )
        monkeypatch.setattr(
            remote_desktop,
            "_win32_scroll",
            lambda d, x=None, y=None: recorded.append(("scroll", d)),
        )
        monkeypatch.setattr(
            remote_desktop,
            "_win32_type_text",
            lambda t, *_: recorded.append(("type", t)),
        )
        monkeypatch.setattr(
            remote_desktop,
            "_win32_hotkey",
            lambda keys: recorded.append(("hotkey", keys)),
        )
        assert remote_desktop.desktop_click(10, 20, double=True)["ok"] is True
        assert remote_desktop.desktop_click(15, 25, button="right")["ok"] is True
        assert remote_desktop.desktop_type("abc", submit=True)["ok"] is True
        assert remote_desktop.desktop_hotkey("ctrl+c")["ok"] is True
        assert remote_desktop.desktop_scroll(-4, x=5, y=6)["ok"] is True
        assert remote_desktop.execute_local_input("move", {"x": 1, "y": 2})["ok"] is True
        assert remote_desktop.execute_local_input("bogus", {})["ok"] is False
        assert any(k == "hotkey" for k, _ in recorded)
    else:
        monkeypatch.setattr(remote_desktop.shutil, "which", lambda _name: "/usr/bin/xdotool")
        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: None)
        assert remote_desktop.desktop_click(10, 20)["ok"] is True
        assert remote_desktop.desktop_type("abc", submit=True)["ok"] is True
        assert remote_desktop.desktop_hotkey(["ctrl", "c"])["ok"] is True
        assert remote_desktop.desktop_scroll(2)["ok"] is True

    hub = remote_desktop.RemotePeerHub()

    class _FakeWS:
        async def send_json(self, payload: dict) -> None:
            return None

    class _DoneFut:
        def result(self, timeout=3.0):
            return None

    monkeypatch.setattr(
        remote_desktop.asyncio,
        "run_coroutine_threadsafe",
        lambda coro, loop: (coro.close(), _DoneFut())[1],
    )
    hub.register("pi4", ws=_FakeWS(), loop=object(), meta={"hostname": "pi4", "width": 800, "height": 600})
    hub.update_meta(
        "pi4",
        {"hostname": "pi4-lab", "os": "Linux", "arch": "aarch64", "width": 1280, "height": 720},
    )
    peers = hub.list_peers()
    assert peers[0]["hostname"] == "pi4-lab"
    assert peers[0]["screen"] == "1280x720"
    assert hub.resolve_response({"result": {"ok": True}}) is False
    timeout_call = hub.call("pi4", "frame", timeout=0.01)
    assert timeout_call["ok"] is False
    assert "timed out" in timeout_call["error"]
    hub.unregister("pi4")
    assert hub.has_peer("pi4") is False

    import orvima.android as android_mod

    monkeypatch.setattr(
        android_mod,
        "android_devices",
        lambda: {"ok": True, "devices": [{"serial": "emu-1", "model": "Pixel"}]},
    )
    monkeypatch.setattr(
        android_mod,
        "android_screenshot",
        lambda device="", return_b64=False: {"ok": True, "png_bytes": b"\x89PNG\r\n"},
    )
    monkeypatch.setattr(android_mod, "android_tap_xy", lambda x, y, device="": {"ok": True})
    monkeypatch.setattr(android_mod, "android_type", lambda text, submit=False, device="": {"ok": True})
    monkeypatch.setattr(android_mod, "android_key", lambda k, device="": {"ok": True})
    monkeypatch.setattr(android_mod, "android_scroll", lambda d, device="": {"ok": True, "dir": d})
    monkeypatch.setattr(android_mod, "android_swipe", lambda x1, y1, x2, y2, device="": {"ok": True})

    assert any(p["id"] == "emu-1" for p in remote_desktop.list_all_peers())
    assert remote_desktop.peer_frame("emu-1")["mime"] == "image/png"
    assert remote_desktop.peer_input("emu-1", "click", {"x": 5, "y": 6})["ok"] is True
    assert remote_desktop.peer_input("emu-1", "type", {"text": "yo", "submit": True})["ok"] is True
    assert remote_desktop.peer_input("emu-1", "key", {"key": "home"})["ok"] is True
    assert remote_desktop.peer_input("emu-1", "scroll", {"delta": -2})["dir"] == "down"
    assert remote_desktop.peer_input("emu-1", "swipe", {"x1": 0, "y1": 0, "x2": 10, "y2": 10})["ok"] is True
    assert remote_desktop.peer_input("emu-1", "weird", {})["ok"] is False

    monkeypatch.setattr(remote_desktop, "execute_local_input", lambda act, _p: {"ok": True, "action": act})
    # The real mouse belongs to whoever is running the tests.
    monkeypatch.setattr(remote_desktop._UserInterruptMonitor, "_read_cursor_pos", staticmethod(lambda: (0, 0)))

    class _TwoStepPlanner:
        def __init__(self) -> None:
            self.n = 0

        def decide(self, _goal, _hist, image_b64=None):
            self.n += 1
            if self.n == 1:
                return {"tool": "desktop_click", "args": {"x": 40, "y": 50}}
            return {"done": True, "summary": "Clicked target"}

    res = remote_desktop.run_remote_brain_goal("local:desktop", "click target", planner=_TwoStepPlanner())
    assert res["ok"] is True
    assert res["steps"] == 1

    class _BadToolPlanner:
        def decide(self, _goal, _hist):
            return {"tool": "nonexistent_tool", "args": {}}

    bad = remote_desktop.run_remote_brain_goal("local:desktop", "fail", planner=_BadToolPlanner())
    assert bad["ok"] is False
    assert "unknown desktop tool" in bad["error"]

    class _InfinitePlanner:
        def decide(self, _goal, _hist):
            return {"tool": "desktop_click", "args": {"x": 1, "y": 1}}

    maxed = remote_desktop.run_remote_brain_goal("local:desktop", "loop", max_steps=2, planner=_InfinitePlanner())
    assert maxed["ok"] is False
    assert maxed["steps"] == 2

    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    frame_res = TestClient(create_app()).get("/api/remote/frame/local:desktop")
    assert frame_res.status_code == 200
    assert frame_res.headers.get("cross-origin-resource-policy") == "cross-origin"

    class _FakeSyncWS:
        def __init__(self) -> None:
            self.sent: list[dict] = []
            self._incoming = [
                json.dumps({"id": "r1", "action": "frame", "params": {"quality": 60, "max_width": 640}}),
                json.dumps({"id": "r2", "action": "input", "params": {"action": "move", "params": {"x": 1, "y": 2}}}),
                json.dumps({"id": "r3", "action": "unknown", "params": {}}),
            ]

        def send(self, payload: str) -> None:
            self.sent.append(json.loads(payload))

        def __iter__(self):
            return iter(self._incoming)

        def __enter__(self):
            return self

        def __exit__(self, *_exc) -> bool:
            raise KeyboardInterrupt()

    ws_instance = _FakeSyncWS()
    monkeypatch.setattr(
        remote_desktop,
        "capture_desktop_frame",
        lambda **_kw: {"ok": True, "mime": "image/jpeg", "bytes": b"raw", "b64": "cmF3"},
    )
    monkeypatch.setattr(remote_desktop, "execute_local_input", lambda act, _p: {"ok": True, "action": act})
    monkeypatch.setitem(
        sys.modules,
        "websockets.sync.client",
        types.SimpleNamespace(connect=lambda *_a, **_kw: ws_instance),
    )
    rc = remote_desktop.run_remote_node("ws://127.0.0.1:8301", "pi4", max_reconnects=1, reconnect_delay=0.0)
    assert rc == 0
    assert ws_instance.sent[0]["type"] == "register"
    assert "bytes" not in ws_instance.sent[1]["result"]
    assert ws_instance.sent[2]["result"]["action"] == "move"
    assert ws_instance.sent[3]["result"]["ok"] is False

