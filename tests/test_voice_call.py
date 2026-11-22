"""Tests for orvima.voice_call module."""

import pytest

pytest.importorskip("sounddevice")
pytest.importorskip("soundfile")
pytest.importorskip("edge_tts")

from orvima.voice_call import (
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


def test_voice_call_webrtc():
    r = voice_call_webrtc()
    assert r["ok"] is True
    assert r["mode"] == "webrtc"


def test_voice_call_listen_silent():
    r = voice_call_listen(duration=0.5)
    assert r["ok"] is True


def test_voice_call_speak():
    r = voice_call_speak("Hello, this is a test.")
    assert r["ok"] is True
    assert r["played"] is True


def test_voice_call_record():
    r = voice_call_record(duration=0.5)
    assert r["ok"] is True
    assert "path" in r


def test_voice_call_phone_no_creds():
    r = voice_call_phone(to="+1234567890", message="Hello")
    assert r["ok"] is False
    assert "Twilio" in r["error"] or "not configured" in r["error"]


def test_voice_call_list():
    r = voice_call_list()
    assert r["ok"] is True
    assert "calls" in r


def test_voice_call_answer():
    # Will start a local conversation; just check it returns
    r = voice_call_answer(greeting="Hello test")
    assert isinstance(r, dict)


def test_voice_call_route():
    r = voice_call_route("hello, I need help")
    assert isinstance(r, dict)


def test_voice_call_tools_tuple():
    assert len(VOICE_CALL_TOOLS) == 12


def test_voice_call_tools_annotated():
    from orvima.tool_annotations import for_tool
    for fn in VOICE_CALL_TOOLS:
        ann = for_tool(fn.__name__)
        assert ann is not None
