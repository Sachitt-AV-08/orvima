"""Tests for Orvima's Wispr-style ambient HUD (`/hud` and `compute_hud_state`)."""

from __future__ import annotations

import json
import urllib.request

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
    assert hold["state"] == "hold" and "browse_click" in hold["label"]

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
    fake_tk.Button = _FakeWidget
    fake_tk.Canvas = _FakeWidget
    fake_tk.Entry = _FakeWidget
    fake_tk.StringVar = lambda value="": types.SimpleNamespace(set=lambda v: None, get=lambda: value)
    monkeypatch.setitem(sys.modules, "tkinter", fake_tk)
    monkeypatch.setattr(
        hud,
        "compute_hud_state",
        lambda _u: {"state": "hold", "label": "hold: click", "approval": {"id": "a1"}},
    )
    assert hud.launch_desktop_hud() == 0
