"""Tests for Orvima's Wispr-style ambient HUD (`/hud` and `compute_hud_state`)."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from _shim_tc import TestClient

from orvima import api, hud


def test_hud_route_serves_xss_safe_single_file_page() -> None:
    client = TestClient(api.create_app())
    res = client.get("/hud")
    assert res.status_code == 200
    assert "orvima" in res.text
    assert "innerHTML" not in hud.HUD_PAGE
    assert "textContent" in hud.HUD_PAGE
    assert "URLSearchParams" not in hud.HUD_PAGE
    health = client.get("/api/health").json()
    assert health["mode"] in ("demo", "real")


def test_compute_hud_state_transitions(monkeypatch) -> None:
    def _mock_responses(sessions, approvals):
        def _fake_urlopen(url, timeout=1.5):
            body = {"sessions": sessions} if "/api/sessions" in str(url) else {"approvals": approvals}
            return type(
                "R",
                (),
                {
                    "__enter__": lambda self: self,
                    "__exit__": lambda self, *a: False,
                    "read": lambda self: json.dumps(body).encode(),
                },
            )()

        monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    _mock_responses([], [])
    assert hud.compute_hud_state()["state"] == "idle"

    _mock_responses([{"id": "s1", "status": "running", "goal": "check prices"}], [])
    active = hud.compute_hud_state()
    assert active["state"] == "active" and "check prices" in active["label"]

    _mock_responses([], [{"id": "a1", "tool": "browse_click", "risk": "destructive"}])
    hold = hud.compute_hud_state()
    assert hold["state"] == "hold" and "browse click" in hold["label"]

    def _fail(*_a, **_kw):
        raise OSError("down")

    monkeypatch.setattr(urllib.request, "urlopen", _fail)
    assert hud.compute_hud_state()["state"] == "offline"


def test_hud_post_json_and_missing_tk(monkeypatch) -> None:
    import builtins
    import sys

    captured = {}

    def _fake_urlopen(req, timeout=3.0):
        captured["url"] = req.full_url
        captured["token"] = req.headers.get("X-orvima-token") or req.headers.get("X-Orvima-Token")
        return type(
            "R",
            (),
            {
                "__enter__": lambda self: self,
                "__exit__": lambda self, *a: False,
                "read": lambda self: b'{"ok": true}',
            },
        )()

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    out = hud._post_json("http://127.0.0.1:8301/api/approvals/a1", {"approved": True}, token="tok")
    assert out["ok"] is True and captured["token"] == "tok"

    real_import = builtins.__import__

    def _block_tk(name, *args, **kwargs):
        if name == "tkinter":
            raise ImportError("no display")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "tkinter", raising=False)
    monkeypatch.setattr(builtins, "__import__", _block_tk)
    assert hud.launch_desktop_hud() == 1


def test_hud_desktop_widget_with_fake_tk(monkeypatch) -> None:
    import sys
    import types

    class _FakeWidget:
        def __init__(self, *a, **kw):
            self._mapped = False

        def pack(self, *a, **kw):
            self._mapped = True

        def pack_forget(self):
            self._mapped = False

        def winfo_ismapped(self):
            return self._mapped

        def configure(self, *a, **kw):
            pass

        def bind(self, *a, **kw):
            pass

        def create_window(self, *_a, **_kw):
            return 1

        def delete(self, *_a):
            pass

        def create_polygon(self, *_a, **_kw):
            return 2

        def coords(self, *_a):
            pass

        def tag_raise(self, *_a):
            pass

        def focus_set(self):
            pass

    class _FakeRoot(_FakeWidget):
        def overrideredirect(self, _v):
            pass

        def attributes(self, *a):
            pass

        def winfo_screenwidth(self):
            return 1920

        def winfo_screenheight(self):
            return 1080

        def winfo_x(self):
            return 100

        def winfo_y(self):
            return 100

        def geometry(self, _g):
            pass

        def after(self, _ms, fn):
            if not getattr(self, "_ran", False):
                self._ran = True
                fn()

        def mainloop(self):
            pass

        def destroy(self):
            pass

    fake_tk = types.ModuleType("tkinter")
    fake_tk.Tk = _FakeRoot
    fake_tk.TclError = RuntimeError
    fake_tk.Frame = _FakeWidget
    fake_tk.Label = _FakeWidget
    buttons = {}

    class _FakeButton(_FakeWidget):
        def __init__(self, *_a, **kw):
            super().__init__()
            buttons[kw["text"]] = kw["command"]

    fake_tk.Button = _FakeButton
    fake_tk.Canvas = _FakeWidget
    fake_tk.Entry = _FakeWidget
    fake_tk.StringVar = lambda value="": types.SimpleNamespace(set=lambda v: None, get=lambda: value)
    monkeypatch.setitem(sys.modules, "tkinter", fake_tk)
    monkeypatch.setattr(
        hud,
        "compute_hud_state",
        lambda _u: {"state": "hold", "label": "hold: click", "approval": {"id": "a1"}},
    )
    opened, sent = [], []
    monkeypatch.setattr(hud.webbrowser, "open", opened.append)
    monkeypatch.setattr(hud, "_post_json", lambda url, body, token="": sent.append((url, body)))
    assert hud.launch_desktop_hud(token="tok") == 0
    # Only a name fits in the pill, so a yes is given on the page that shows the whole step.
    assert "Approve" not in buttons
    buttons["See the question"]()
    assert opened == ["http://127.0.0.1:8301/phone#token=tok"] and sent == []
    buttons["Deny"]()
    assert sent == [("http://127.0.0.1:8301/api/approvals/a1", {"approved": False})]


def test_ide_endpoints_and_app_cli(tmp_path: Path, monkeypatch) -> None:
    from orvima import cli, trace

    monkeypatch.setenv("ORVIMA_RECIPES_DIR", str(tmp_path / "recipes"))
    monkeypatch.setenv("ORVIMA_TRACE_DIR", str(tmp_path / "traces"))
    monkeypatch.setenv("ORVIMA_API_TOKEN", "")
    monkeypatch.setenv("ORVIMA_SENTINEL", "on")
    api.get_gate(rebuild=True)
    client = TestClient(api.create_app())

    assert client.get("/api/errands").json()["recipes"] == []
    recipe = {
        "name": "check_portal",
        "triggers": ["check portal"],
        "steps": [{"id": "s1", "tool": "navigate", "args": {"url": "https://acme.dev"}}],
    }
    saved = client.post("/api/errands", json={"recipe": recipe})
    assert saved.status_code == 201 or saved.status_code == 200
    assert saved.json()["name"] == "check_portal"
    assert len(client.get("/api/errands").json()["recipes"]) == 1

    ev = client.post(
        "/api/sentinel/evaluate",
        json={"tool": "browse_click", "args": {"selector": "button:has-text('Delete everything')"}},
    ).json()
    assert ev["ok"] is True and ev["allowed"] is False

    tr_dir = tmp_path / "traces"
    tr_dir.mkdir(parents=True, exist_ok=True)
    w = trace.TraceWriter(tr_dir, trace_id="sample")
    w.emit("run.start", {"goal": "demo", "mode": "freeform", "versions": {"orvima": "0.3.0"}, "policy_hash": "h"})
    w.emit("run.end", {"outcome": "done", "steps": 0})
    assert len(client.get("/api/traces").json()["traces"]) == 1
    assert client.get("/api/traces/sample.jsonl").json()["chain_problems"] == []
    assert client.get("/api/traces/../bad.jsonl").status_code in (400, 404)

    brain = client.get("/api/brain").json()
    assert brain["ok"] is True and brain["tools_count"] > 0

    monkeypatch.setenv("ORVIMA_MODE", "demo")
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: None)
    monkeypatch.setattr(cli, "_open_app_window", lambda _u: None)
    assert cli.main(["app", "--mode", "demo", "--port", "8398"]) == 0
    api.set_default_session_mode(None)
