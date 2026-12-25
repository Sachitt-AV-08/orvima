"""Tests for orvima.voice_call module.

The microphone, the speakers and the browser are stand-ins: nothing is
recorded, played or opened.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from orvima import voice, voice_call  # noqa: E402
from orvima.voice_call import (  # noqa: E402
    VOICE_CALL_CORE_TOOLS,
    VOICE_CALL_PHONE_TOOLS,
    VOICE_CALL_TOOLS,
    voice_call_answer,
    voice_call_hangup,
    voice_call_list,
    voice_call_listen,
    voice_call_phone,
    voice_call_record,
    voice_call_route,
    voice_call_speak,
    voice_call_status,
    voice_call_transcript,
    voice_call_webrtc,
)


@pytest.fixture(autouse=True)
def room(monkeypatch, tmp_path):
    """A silent room with a speaker that keeps what it was told to say."""
    said: list[str] = []
    silence = np.zeros(8000, np.float32)

    def say(text, *_a, **_k):
        said.append(text)
        return {"ok": True, "played": True}

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(voice_call, "_active_call", None)
    monkeypatch.setattr(voice_call, "_AUDIO_AVAILABLE", True)
    monkeypatch.setattr(voice_call, "_record_audio", lambda duration=5.0: silence)
    monkeypatch.setattr(voice_call, "_record_turn", lambda *_a, **_k: silence)
    monkeypatch.setattr(voice_call, "_is_call_page", lambda _url: True)
    monkeypatch.setattr(voice, "voice_say", say)
    monkeypatch.setattr(voice_call, "voice_say", say, raising=False)
    for name in ("SID", "TOKEN", "FROM"):
        monkeypatch.delenv(f"ORVIMA_TWILIO_{name}", raising=False)
    return said


def test_voice_call_status_idle():
    r = voice_call_status()
    assert r["ok"] is True
    assert r["active"] is False


def test_voice_call_transcript_empty():
    r = voice_call_transcript()
    assert r["ok"] is True


def test_voice_call_hangup_no_active():
    r = voice_call_hangup()
    assert r["ok"] is False


def test_voice_call_webrtc(no_real_devices):
    r = voice_call_webrtc()
    assert r["ok"] is True
    assert r["mode"] == "webrtc"
    assert len(no_real_devices) == 1


def test_voice_call_listen_silent():
    r = voice_call_listen(duration=0.5)
    assert r["ok"] is True
    assert r["silent"] is True and r["transcript"] == ""


def test_voice_call_speak(room):
    r = voice_call_speak("Hello, this is a test.")
    assert r["ok"] is True
    assert r["played"] is True
    assert room == ["Hello, this is a test."]


def test_voice_call_record(monkeypatch, tmp_path):
    writer = SimpleNamespace(write=lambda path, data, _rate: Path(path).write_bytes(b"WAV"))
    monkeypatch.setattr(voice_call, "sf", writer, raising=False)
    r = voice_call_record(duration=0.5, output_path=str(tmp_path / "call.wav"))
    assert r["ok"] is True
    assert Path(r["path"]).read_bytes() == b"WAV"


def test_voice_call_phone_no_creds():
    r = voice_call_phone(to="+1234567890", message="Hello")
    assert r["ok"] is False
    assert "Twilio" in r["error"] or "not configured" in r["error"]


def test_voice_call_list():
    r = voice_call_list()
    assert r["ok"] is True
    assert "calls" in r


def test_voice_call_answer(room):
    r = voice_call_answer(greeting="Hello test")
    assert r["ok"] is True
    assert room[0] == "Hello test" and "can't hear" in room[-1]


def test_voice_call_route():
    r = voice_call_route("hello, I need help")
    assert isinstance(r, dict)


def test_voice_call_tools_tuple():
    assert (*VOICE_CALL_CORE_TOOLS, *VOICE_CALL_PHONE_TOOLS) == VOICE_CALL_TOOLS
    names = [fn.__name__ for fn in VOICE_CALL_TOOLS]
    assert len(names) == len(set(names)) == 13


def test_voice_call_tools_annotated():
    from orvima.tool_annotations import for_tool
    for fn in VOICE_CALL_TOOLS:
        ann = for_tool(fn.__name__)
        assert ann is not None
