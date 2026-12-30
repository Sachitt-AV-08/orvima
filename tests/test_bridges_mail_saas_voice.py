"""Unit tests for errands.orvima_bridge, saas_api, mail, voice, and voice_call."""

from __future__ import annotations

import email.message
import smtplib
import ssl
import threading
import time
from pathlib import Path

import numpy as np
from _shim_tc import TestClient

from orvima import mail, saas_api, voice, voice_call
from orvima.errands.core import ApprovalRequest, Errand, Step
from orvima.errands.orvima_bridge import GateApprover, runner_for
from orvima.sentinel_gate import make_gate


def test_gate_approver_and_runner_for() -> None:
    gate = make_gate(classifier_mode="off")
    events: list[dict] = []
    approver = GateApprover(gate, "s1", timeout=2.0, poll=0.01, on_event=events.append)

    req = ApprovalRequest(
        step_id="pay",
        tool="browse_click",
        args={"selector": "button:has-text('Place order')"},
        risk="destructive",
        reason="destructive",
        detail={"plan": "checkout", "snapshot": {"title": "Checkout", "url": "https://acme.dev", "items": []}},
    )

    def _approve_later() -> None:
        while not gate.pending("s1"):
            time.sleep(0.01)
        rid = gate.pending("s1")[0].id
        approver.resolve(rid, True)

    t = threading.Thread(target=_approve_later, daemon=True)
    t.start()
    assert approver(req) is True
    t.join(timeout=2)
    assert any(e["type"] == "approval_revalidated" for e in events)
    assert approver.resolve("unknown-id", True) is False

    # runner_for wires OrvimaBrowser + SentinelGate + GateApprover
    ctrl = type(
        "C",
        (),
        {"page": type("P", (), {"url": "https://acme.dev"})(), "snapshot": lambda self: {"body": "ok"}},
    )()
    errand = Errand(
        name="noop",
        triggers=("noop",),
        steps=(Step(id="s1", tool="browse_navigate", args={"url": "https://acme.dev"}, gated=False),),
    )
    runner, browser, wired_gate = runner_for(ctrl, [errand], session_id="s2")
    assert browser.url == "https://acme.dev"
    assert wired_gate is not None
    assert runner is not None


def test_saas_api_deploy_lifecycle(monkeypatch) -> None:
    monkeypatch.setattr(saas_api, "_launch_chromium", lambda port, headless=True: (99999, f"ws://127.0.0.1:{port}/dev"))
    client = TestClient(saas_api.app)

    res = client.post("/api/deploy", json={"headless": True, "start_url": "https://acme.dev", "ttl_minutes": 5})
    assert res.status_code == 200
    body = res.json()
    sid = body["session_id"]

    got = client.get(f"/api/sessions/{sid}")
    assert got.status_code == 200 and got.json()["session_id"] == sid

    lst = client.get("/api/sessions")
    assert any(s["id"] == sid for s in lst.json()["sessions"])

    deleted = client.delete(f"/api/sessions/{sid}")
    assert deleted.status_code == 200 and deleted.json()["destroyed"] is True


def test_mail_send_and_read_with_stubs(monkeypatch) -> None:
    class _FakeSMTP:
        def __init__(self, host, port, timeout=30):
            self.sent = []

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname

        def login(self, u, p):
            pass

        def send_message(self, msg):
            self.sent.append(msg)

    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)
    res = mail.mail_send(
        "a@b.com",
        "subj",
        "hello",
        host="smtp.test",
        port=587,
        user="u@test",
        password="pw",
        use_tls=True,
    )
    assert res["ok"] is True

    raw_msg = email.message.EmailMessage()
    raw_msg["Subject"] = "Hello"
    raw_msg["From"] = "x@test"
    raw_msg.set_content("Hi body")
    raw_bytes = raw_msg.as_bytes()

    class _FakeIMAP:
        def __init__(self, host, port, timeout=30, ssl_context=None):
            assert ssl_context.verify_mode == ssl.CERT_REQUIRED and ssl_context.check_hostname

        def login(self, u, p):
            pass

        def select(self, box, readonly=False):
            assert readonly, "reading must not mark mail as read"
            return ("OK", [b"1"])

        def search(self, _cs, _q):
            return ("OK", [b"1"])

        def fetch(self, uid, _fmt):
            return ("OK", [(b"1 (RFC822)", raw_bytes)])

        def logout(self):
            pass

    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", _FakeIMAP)
    read_res = mail.mail_read(count=1, host="imap.test", port=993, user="u@test", password="pw", use_ssl=True)
    assert read_res["ok"] is True and read_res["messages"][0]["subject"] == "Hello"


def test_voice_and_voice_call_tools_with_stubs(monkeypatch, tmp_path: Path, no_real_devices) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(voice_call, "_active_call", None)
    monkeypatch.setattr(voice, "_EDGE_AVAILABLE", True)
    monkeypatch.setattr(voice, "_AUDIO_AVAILABLE", True)
    monkeypatch.setattr(voice, "_generate_audio_bytes", lambda text, v, r, emotion=None: b"RIFF0000")
    fake_sf = type(
        "SF",
        (),
        {
            "read": staticmethod(lambda _p: (np.zeros(400, dtype=np.float32), 16000)),
            "write": staticmethod(lambda p, data, sr: Path(p).write_bytes(b"WAV")),
        },
    )()
    fake_sd = type(
        "SD",
        (),
        {"play": staticmethod(lambda *a, **kw: None), "wait": staticmethod(lambda: None)},
    )()
    monkeypatch.setattr(voice, "sf", fake_sf, raising=False)
    monkeypatch.setattr(voice, "sd", fake_sd, raising=False)
    monkeypatch.setattr(voice, "_cleanup_orphan_wavs", lambda: None)

    said = voice.voice_say("Hello", style="vision", play=True, emotion="cheerful")
    assert said["ok"] is True

    sample_out = tmp_path / "sample.mp3"
    sampled = voice.voice_sample("Hello", str(sample_out), style="vision", play=False)
    assert sampled["ok"] is True and sample_out.exists()

    # voice_call tools
    monkeypatch.setattr(voice_call, "_AUDIO_AVAILABLE", True)
    loud = np.ones(1600, dtype=np.float32) * 0.2
    monkeypatch.setattr(voice_call, "_record_audio", lambda duration=5.0: loud)
    monkeypatch.setattr(voice_call, "_record_turn", lambda *_a, **_k: loud)
    monkeypatch.setattr(voice_call, "_heard", lambda _audio, _language: {"ok": True, "transcript": "goodbye"})

    assert voice_call.voice_call_speak("Hi")["ok"] is True
    listened = voice_call.voice_call_listen(duration=0.1)
    assert listened["ok"] is True and listened["transcript"] == "goodbye"

    local = voice_call.voice_call_local(max_turns=1, greeting="Hi")
    assert local["ok"] is True
    assert [t["text"] for t in local["transcript"]][:2] == ["Hi", "goodbye"]
    assert voice_call.voice_call_status()["ok"] is True
    assert voice_call.voice_call_transcript()["ok"] is True
    assert voice_call.voice_call_hangup()["ok"] is True
    assert voice_call.voice_call_list()["ok"] is True

    # Phone dialing validation + stubbed Twilio post
    assert voice_call.voice_call_phone("+15551234567", provider="other")["ok"] is False
    monkeypatch.setenv("ORVIMA_TWILIO_SID", "AC123")
    monkeypatch.setenv("ORVIMA_TWILIO_TOKEN", "tok")
    monkeypatch.setenv("ORVIMA_TWILIO_FROM", "+15550000000")
    import httpx

    fake_resp = type("R", (), {"status_code": 201, "json": lambda self: {"sid": "CA1", "status": "queued"}})()
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: fake_resp)
    dialed = voice_call.voice_call_phone("+15551234567", message="Done")
    assert dialed["ok"] is True and dialed["sid"] == "CA1"

    fake_status_payload = {"sid": "CA1", "status": "completed", "duration": "12", "direction": "outbound"}
    fake_status_resp = type("R", (), {"status_code": 200, "json": lambda self: fake_status_payload})()
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: fake_status_resp)
    pstatus = voice_call.voice_call_phone_status("CA1")
    assert pstatus["ok"] is True and pstatus["status"] == "completed"

    # Exercise idle + helper voice_call endpoints
    assert voice_call.voice_call_status()["active"] is False
    assert voice_call.voice_call_hangup()["ok"] is False
    assert voice_call.voice_call_route("hello")["ok"] is False
    assert voice_call.voice_call_answer(greeting="Hi")["ok"] is True

    fake_vc_sf = type("SF", (), {"write": staticmethod(lambda p, data, sr: Path(p).write_bytes(b"WAV"))})()
    monkeypatch.setattr(voice_call, "sf", fake_vc_sf, raising=False)
    rec = voice_call.voice_call_record(duration=0.1, output_path=str(tmp_path / "rec.wav"))
    assert rec["ok"] is True and Path(rec["path"]).exists()

    monkeypatch.setattr(voice_call, "_is_call_page", lambda _url: True)
    rtc = voice_call.voice_call_webrtc(signal_url="https://signal.example")
    assert rtc["ok"] is True and "signal.example" in rtc["link"]
    assert len(no_real_devices) == 1, "one page is opened"


def test_media_and_whatsapp_fallbacks(monkeypatch, tmp_path: Path) -> None:
    import json
    import subprocess

    from orvima import media, whatsapp

    def _fake_run(cmd, **_kw):
        if "-x" in cmd:
            song = Path(cmd[cmd.index("-o") + 1]).parent / "1.mp3"
            song.write_bytes(b"MP3")
            return type("P", (), {"returncode": 0, "stdout": f"{song}\n", "stderr": ""})()
        line = json.dumps({"title": "Song", "url": "https://yt/1", "id": "1", "duration": 60, "channel": "C"})
        return type("P", (), {"returncode": 0, "stdout": line + "\n", "stderr": ""})()

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.setattr(media.shutil, "which", lambda name: name)  # yt-dlp need not be installed
    monkeypatch.setattr("os.startfile", lambda _p: None, raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_kw: None)

    srch = media.music_search("lofi")
    assert srch["ok"] is True and srch["results"][0]["title"] == "Song"
    played = media.music_play("https://youtube.com/watch?v=1")
    assert played["ok"] is True

    # WhatsApp when parley is absent returns clean structured dicts
    monkeypatch.setattr(whatsapp, "_PARLEY_AVAILABLE", False)
    assert whatsapp.whatsapp_status()["ok"] is False
    assert whatsapp.whatsapp_list_chats()["ok"] is False
    assert whatsapp.whatsapp_read("Alice")["ok"] is False
    assert whatsapp.whatsapp_send("Alice", "hi")["ok"] is False
    assert whatsapp.whatsapp_react("Alice", "👍")["ok"] is False
