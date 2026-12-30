"""Tests for multi-provider planners (Gemini/Claude/OpenAI) and Android ADB control."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from orvima import android, mcp_server, planner, tool_annotations
from orvima.api import create_app


def test_provider_auto_detection_from_keys() -> None:
    p_gem, base_gem, model_gem = planner._detect_provider("AIzaSyFakeGeminiKey123")
    assert p_gem == "gemini"
    assert "generativelanguage.googleapis.com" in base_gem
    assert "gemini" in model_gem

    p_aq, base_aq, model_aq = planner._detect_provider("AQ.Ab8RN6FakeGeminiKey")
    assert p_aq == "gemini" and "generativelanguage.googleapis.com" in base_aq and model_aq

    p_claude, base_claude, model_claude = planner._detect_provider("sk-ant-api03-FakeClaudeKey")
    assert p_claude == "anthropic"
    assert "api.anthropic.com" in base_claude
    assert "claude" in model_claude

    p_or, base_or, _ = planner._detect_provider("sk-or-v1-FakeRouter")
    assert p_or == "openai" and "openrouter.ai" in base_or

    p_groq, base_groq, _ = planner._detect_provider("gsk_FakeGroq")
    assert p_groq == "openai" and "groq.com" in base_groq


def test_gemini_and_claude_decide_calls(monkeypatch) -> None:
    calls: list[dict] = []

    class _FakeResp:
        def __init__(self, body: dict) -> None:
            self._body = body

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return self._body

    def _fake_post(url: str, **kwargs):
        calls.append({"url": url, "kwargs": kwargs})
        if "generativelanguage.googleapis.com" in url:
            body = json.dumps({"tool": "android_tap", "args": {"target": "a1"}})
            return _FakeResp({"candidates": [{"content": {"parts": [{"text": body}]}}]})
        if "api.anthropic.com" in url:
            return _FakeResp({
                "content": [{"type": "text", "text": json.dumps({"done": True, "summary": "Completed on phone"})}]
            })
        raise AssertionError(f"Unexpected URL {url}")

    monkeypatch.setattr("httpx.post", _fake_post)

    gem = planner.make_planner("real", api_key="AIzaFakeKey", allowed_tools=android.ANDROID_TOOL_NAMES)
    hist = [{"kind": "tool", "tool": "android_snapshot", "result": {"ok": True, "device": "dev1", "items": ["a1"]}}]
    d1 = gem.decide("Tap Settings", hist, image_b64="AAAA")
    assert d1 == {"tool": "android_tap", "args": {"target": "a1"}}
    assert calls[0]["kwargs"]["headers"]["x-goog-api-key"] == "AIzaFakeKey"
    assert "AIzaFakeKey" not in calls[0]["url"] and "params" not in calls[0]["kwargs"]
    assert "inline_data" in calls[0]["kwargs"]["json"]["contents"][0]["parts"][1]

    claude = planner.make_planner("real", api_key="sk-ant-FakeKey", allowed_tools=android.ANDROID_TOOL_NAMES)
    d2 = claude.decide("Tap Settings", [], image_b64="BBBB")
    assert d2 == {"done": True, "summary": "Completed on phone"}
    assert calls[1]["kwargs"]["headers"]["x-api-key"] == "sk-ant-FakeKey"
    assert calls[1]["kwargs"]["json"]["messages"][0]["content"][0]["type"] == "image"


def test_parse_ui_xml_and_android_annotations() -> None:
    sample_xml = """
    <hierarchy rotation="0">
      <node class="android.widget.FrameLayout" bounds="[0,0][1080,2400]" clickable="false">
        <node class="android.widget.Button" text="Battery" content-desc=""
              resource-id="com.android.settings:id/bat" clickable="true"
              focusable="true" enabled="true" bounds="[40,300][1040,420]" />
        <node class="android.widget.EditText" text="" content-desc="Search settings"
              resource-id="search" clickable="true"
              focusable="true" enabled="true" bounds="[40,120][1040,240]" />
      </node>
    </hierarchy>
    """
    items = android.parse_ui_xml(sample_xml, tappable=True)
    assert len(items) == 2
    assert items[0]["ref"] == "a1"
    assert items[0]["label"] == "Battery"
    assert items[0]["center"] == [540, 360]
    assert items[1]["editable"] is True

    for fn in android.ANDROID_TOOLS:
        beh = tool_annotations.for_tool(fn.__name__)
        assert beh.why
    assert "android" in mcp_server.parse_packs("all")


def test_run_android_goal_and_sentinel_block(monkeypatch) -> None:
    monkeypatch.setattr(
        android,
        "android_snapshot",
        lambda device="", tappable=False: {
            "ok": True,
            "device": "emulator-5554",
            "window": "Settings",
            "items": ["a1 [CFE-] Button 'Delete Account' @(500,800)"],
            "elements": [{"ref": "a1", "label": "Delete Account", "center": [500, 800]}],
            "screen_text": "a1 Delete Account",
        },
    )

    class _FakeGate:
        def check(self, tool, args=None, **_kw):
            class _Verdict:
                allowed = False
                risk = "destructive"
                reason = "Blocked risky phone tap"

            return _Verdict()

    class _ScriptedPlanner:
        def decide(self, _goal, _history, image_b64=None):
            return {"tool": "android_tap", "args": {"target": "a1"}}

    out = android.run_android_goal("Delete my account", planner=_ScriptedPlanner(), gate=_FakeGate())
    assert out["ok"] is False
    assert out["blocked_by_sentinel"] is True
    assert out["risk"] == "destructive"


def test_android_api_routes(monkeypatch) -> None:
    monkeypatch.setattr(
        android,
        "android_devices",
        lambda: {"ok": True, "adb": "adb", "devices": [{"serial": "pixel-9", "state": "device", "model": "Pixel_9"}]},
    )
    monkeypatch.setattr(
        android,
        "run_android_goal",
        lambda goal, **kw: {
            "ok": True,
            "goal": goal,
            "api_key_len": len(kw.get("api_key", "")),
            "provider": kw.get("provider"),
        },
    )

    client = TestClient(create_app())
    r_dev = client.get("/api/android/devices")
    assert r_dev.status_code == 200
    assert r_dev.json()["devices"][0]["serial"] == "pixel-9"

    r_run = client.post(
        "/api/android/run",
        headers={"X-Provider-Key": "AIzaHeaderSecret"},
        json={"goal": "Open Clock", "provider": "gemini"},
    )
    assert r_run.status_code == 200
    assert r_run.json()["api_key_len"] == len("AIzaHeaderSecret")
    assert r_run.json()["provider"] == "gemini"


def test_no_dev_mode_daemon_websocket_rpc(monkeypatch) -> None:
    import threading

    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    client = TestClient(create_app())

    def _phone_loop(ws) -> None:
        welcome = ws.receive_json()
        assert welcome["daemon"] == "orvima-aod"
        ws.send_json({"type": "register", "model": "Galaxy S24", "android_version": "15", "sdk": 35})
        ack = ws.receive_json()
        assert ack["type"] == "ack"
        while True:
            try:
                req = ws.receive_json()
            except Exception:
                break
            act = req.get("action")
            if act == "snapshot":
                ws.send_json({
                    "id": req["id"],
                    "result": {
                        "ok": True,
                        "window": "com.android.settings",
                        "elements": [
                            {
                                "ref": "a1",
                                "role": "Button",
                                "label": "Battery",
                                "flags": "CFE-",
                                "bounds": [0, 100, 500, 200],
                                "center": [250, 150],
                            }
                        ],
                    },
                })
            elif act == "tap_xy":
                ws.send_json({
                    "id": req["id"],
                    "result": {"ok": True, "x": req["params"]["x"], "y": req["params"]["y"]},
                })

    with client.websocket_connect("/ws/android/galaxy-s24") as ws:
        t = threading.Thread(target=_phone_loop, args=(ws,), daemon=True)
        t.start()
        import time

        for _ in range(20):
            if client.get("/api/android/daemon/status").json()["count"] == 1:
                break
            time.sleep(0.05)

        devs = android.android_devices()
        assert devs["daemons_online"] == 1
        assert devs["devices"][0]["transport"] == "accessibility_daemon"
        assert devs["devices"][0]["developer_mode_required"] is False

        snap = android.android_snapshot()
        assert snap["ok"] is True
        assert snap["transport"] == "accessibility_daemon"
        assert snap["elements"][0]["label"] == "Battery"

        tap = android.android_tap("a1", settle_s=0.0)
        assert tap["ok"] is True
        assert tap["x"] == 250 and tap["y"] == 150
        ws.close()
        t.join(timeout=2.0)


def test_chat_backend_resolution_and_api_chat(monkeypatch) -> None:
    import json as _json

    from orvima import planner

    monkeypatch.setattr(planner, "_ollama_available", lambda: ("http://127.0.0.1:11434/v1", "bhaasm:v2.1"))
    monkeypatch.setattr(planner, "_bhaasm_available", lambda: ("http://192.168.31.32:8765/v1", "bhaasm-v2"))

    proto, base, _k, model = planner.resolve_chat_backend(provider="auto")
    assert proto == "openai" and "11434" in base and model == "bhaasm:v2.1"

    proto_pi, base_pi, _k2, model_pi = planner.resolve_chat_backend(provider="pi")
    assert proto_pi == "openai" and "8765" in base_pi and model_pi == "bhaasm-v2"

    proto_gem, base_gem, key_gem, model_gem = planner.resolve_chat_backend(api_key="AIzaTestKey")
    assert proto_gem == "gemini" and "generativelanguage" in base_gem and key_gem == "AIzaTestKey"

    import urllib.request

    class _FakeResp:
        def __init__(self, payload: bytes) -> None:
            self._lines = payload.splitlines(keepends=True)

        def read(self) -> bytes:
            return b"".join(self._lines)

        def __iter__(self):
            return iter(self._lines)

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=120: _FakeResp(
            _json.dumps({"choices": [{"message": {"content": "Hello from Bhaasm!"}}]}).encode()
        )
        if b'"stream": true' not in (req.data or b"")
        else _FakeResp(
            b'data: {"choices":[{"delta":{"content":"Hi "}}]}\n'
            b'data: {"choices":[{"delta":{"content":"live!"}}]}\n'
            b'data: [DONE]\n'
        ),
    )
    client = TestClient(create_app())
    r = client.post("/api/chat", json={"prompt": "Say hi"})
    assert r.status_code == 200
    assert r.json()["reply"] == "Hello from Bhaasm!"

    r_stream = client.post("/api/chat/stream", json={"prompt": "Stream hi"})
    assert r_stream.status_code == 200
    assert "Hi " in r_stream.text and "live!" in r_stream.text


def test_full_device_android_tools_and_sentinel(monkeypatch) -> None:
    import threading
    import time

    from orvima.sentinel_gate import make_gate

    gate = make_gate()
    assert gate.check("android_device_status", {}).allowed is True
    assert gate.check("android_notifications", {}).allowed is True
    assert gate.check("android_volume", {"stream": "media", "percent": 40}).allowed is True
    assert gate.check("android_open_settings", {"panel": "wifi"}).allowed is True
    assert gate.check("android_long_press", {"target": "Settings"}).allowed is True
    assert gate.check("android_long_press", {"target": "Delete Account"}).allowed is False

    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    client = TestClient(create_app())

    def _phone_loop(ws) -> None:
        ws.receive_json()
        ws.send_json({"type": "register", "model": "Pixel 9", "android_version": "15", "sdk": 35})
        ws.receive_json()
        while True:
            try:
                req = ws.receive_json()
            except Exception:
                break
            act = req.get("action")
            if act == "device_status":
                ws.send_json({"id": req["id"], "result": {"ok": True, "battery_pct": 88, "wifi": True}})
            elif act == "get_notifications":
                ws.send_json({
                    "id": req["id"],
                    "result": {"ok": True, "count": 1, "notifications": [{"title": "OTP", "text": "1234"}]},
                })
            elif act == "set_volume":
                ws.send_json({"id": req["id"], "result": {"ok": True, "percent": req["params"]["percent"]}})
            elif act == "open_settings":
                ws.send_json({"id": req["id"], "result": {"ok": True, "panel": req["params"]["panel"]}})

    with client.websocket_connect("/ws/android/pixel9-full") as ws:
        t = threading.Thread(target=_phone_loop, args=(ws,), daemon=True)
        t.start()
        for _ in range(20):
            if client.get("/api/android/daemon/status").json()["count"] >= 1:
                break
            time.sleep(0.05)

        st = android.android_device_status(device="daemon:pixel9-full")
        assert st["ok"] is True and st["battery_pct"] == 88

        nt = android.android_notifications(device="daemon:pixel9-full")
        assert nt["ok"] is True and nt["count"] == 1

        vol = android.android_volume("media", 35, device="daemon:pixel9-full")
        assert vol["ok"] is True and vol["percent"] == 35

        op = android.android_open_settings("wifi", device="daemon:pixel9-full")
        assert op["ok"] is True and op["panel"] == "wifi"
        ws.close()
        t.join(timeout=2.0)


def test_resolve_target_prefers_exact_clickable_and_gemini_503_fallback(monkeypatch) -> None:
    monkeypatch.setattr(
        android,
        "android_snapshot",
        lambda serial, tappable=False: {
            "ok": True,
            "device": serial,
            "elements": [
                {"ref": "a1", "label": "Model hint (Gemini)", "clickable": False, "editable": True},
                {"ref": "a2", "label": "Gemini", "resource_id": "btn", "clickable": True, "editable": False},
            ],
        },
    )
    android._LAST_REFS["em-test"] = {
        "a1": {"ref": "a1", "label": "Model hint (Gemini)", "resource_id": "ed", "clickable": False, "editable": True},
        "a2": {"ref": "a2", "label": "Gemini", "resource_id": "btn", "clickable": True, "editable": False},
    }
    hit = android._resolve_target("em-test", "Gemini")
    assert hit["ref"] == "a2"

    seen_urls: list[str] = []

    class _FakeResp:
        def __init__(self, status_code: int, body: dict) -> None:
            self.status_code = status_code
            self._body = body

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self) -> dict:
            return self._body

    def _fake_post(url: str, **_kwargs):
        seen_urls.append(url)
        if len(seen_urls) == 1:
            return _FakeResp(503, {"error": {"code": 503}})
        return _FakeResp(200, {"candidates": [{"content": {"parts": [{"text": '{"done":true,"summary":"ok"}'}]}}]})

    import httpx

    monkeypatch.setattr(httpx, "post", _fake_post)
    lp = planner.make_planner("real", api_key="AQ.TestKey", model="gemini-3-flash-preview")
    out = lp.decide("Check status", [])
    assert out["done"] is True
    assert len(seen_urls) == 2


def test_planner_resolve_chat_backend_variants(monkeypatch) -> None:
    monkeypatch.delenv("ORVIMA_BHAASM_URL", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(planner, "_ollama_models", lambda: ["bhaasm:v2.1"])
    monkeypatch.setattr(planner, "_ollama_available", lambda: ("http://127.0.0.1:11434/v1", "bhaasm:v2.1"))
    monkeypatch.setattr(planner, "_bhaasm_available", lambda: ("", ""))

    proto, base, key, model = planner.resolve_chat_backend(provider="gemini", api_key="AQ.abc")
    assert proto == "gemini"
    assert key == "AQ.abc"
    assert "generativelanguage" in base
    assert model

    proto2, base2, key2, model2 = planner.resolve_chat_backend(provider="ollama")
    assert proto2 == "openai"
    assert "11434" in base2
    assert key2 == ""
    assert model2 == "bhaasm:v2.1"


def test_android_daemon_tools_and_call_dispatch(monkeypatch) -> None:
    monkeypatch.setattr(android, "_resolve_backend", lambda device="": ("daemon", "daemon:pixel"))
    monkeypatch.setattr(
        android,
        "_resolve_target",
        lambda serial, target, first=False: {"ref": "a1", "label": "YouTube", "center": (540, 960)},
    )
    calls: list[tuple[str, str, dict]] = []

    def _fake_daemon_call(did: str, action: str, params: dict | None = None) -> dict:
        calls.append((did, action, params or {}))
        return {"ok": True, "action": action, "device": did, "params": params or {}}

    monkeypatch.setattr(android.DAEMON_HUB, "call", _fake_daemon_call)

    lp_res = android.android_long_press("YouTube", settle_s=0.0)
    assert lp_res["ok"] is True
    assert lp_res["label"] == "YouTube"
    assert android.android_swipe(10, 20, 30, 40)["action"] == "swipe"
    assert android.android_scroll("up")["action"] == "swipe"
    assert android.android_key("back")["action"] == "key"
    assert android.android_list_apps("you")["action"] == "list_apps"
    assert android.android_open_app("YouTube")["action"] == "open_app"
    assert android.android_device_status()["action"] == "device_status"
    assert android.android_notifications()["action"] == "get_notifications"
    assert android.android_volume("media", 30)["action"] == "set_volume"
    assert android.android_clipboard("copied")["action"] == "set_clipboard"
    assert android.android_clipboard("")["action"] == "get_clipboard"
    assert android.android_open_settings("wifi")["action"] == "open_settings"
    assert android.android_open_url("https://youtube.com")["action"] == "open_url"
    assert android.call_android_tool("android_volume", {"percent": 40}, device="daemon:pixel")["ok"] is True
    assert android.call_android_tool("unknown_android_fn", {})["ok"] is False
    assert len(calls) >= 14


def test_planner_ollama_models_and_providers(monkeypatch) -> None:
    import types

    import httpx

    monkeypatch.setattr(
        httpx,
        "get",
        lambda *_a, **_kw: types.SimpleNamespace(
            status_code=200,
            json=lambda: {"models": [{"name": "bhaasm:v2.1"}, {"name": "qwen3:1.7b"}]},
        ),
    )
    monkeypatch.setattr(planner, "nobody_there", lambda _url: False)  # no Ollama needed on this machine
    planner.forget_local()
    models = planner._ollama_models()
    assert models == ["bhaasm:v2.1", "qwen3:1.7b"]

    monkeypatch.setattr(planner, "_ollama_available", lambda: ("", ""))
    monkeypatch.setattr(planner, "_bhaasm_available", lambda: ("", ""))

    p_ant, b_ant, k_ant, m_ant = planner.resolve_chat_backend(
        provider="anthropic", api_key="sk-ant-1"
    )
    assert p_ant == "anthropic"
    assert "anthropic" in b_ant
    assert k_ant == "sk-ant-1"
    assert m_ant

    p_oai, b_oai, k_oai, m_oai = planner.resolve_chat_backend(
        provider="openai", api_key="sk-test-1"
    )
    assert p_oai == "openai"
    assert "openai" in b_oai
    assert k_oai == "sk-test-1"
    assert m_oai



