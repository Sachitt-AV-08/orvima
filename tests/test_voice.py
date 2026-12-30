"""Tests for orvima.voice module."""

import pytest

from orvima.voice import voice_list_emotions, voice_list_styles, voice_set_emotion, voice_set_style


def test_voice_list_styles():
    result = voice_list_styles()
    assert isinstance(result, dict)
    assert result.get("ok") is True or "styles" in result or "personas" in result


def test_voice_list_emotions():
    result = voice_list_emotions()
    assert isinstance(result, dict)
    assert result.get("ok") is True or "emotions" in result


@pytest.fixture(autouse=True)
def _usual_voice(monkeypatch):
    """The style and mood are remembered, so put them back for the next test."""
    from orvima import voice
    monkeypatch.setattr(voice, "_CURRENT_STYLE", voice._CURRENT_STYLE)
    monkeypatch.setattr(voice, "_CURRENT_EMOTION", voice._CURRENT_EMOTION)


def test_voice_set_style_valid():
    result = voice_set_style("vision")
    assert isinstance(result, dict)


def test_voice_set_style_invalid():
    result = voice_set_style("nonexistent_style_xyz")
    assert isinstance(result, dict)


def test_voice_set_emotion_valid():
    result = voice_set_emotion("cheerful")
    assert isinstance(result, dict)


def test_voice_set_emotion_invalid():
    result = voice_set_emotion("nonexistent_emotion_xyz")
    assert isinstance(result, dict)


def test_the_mood_is_in_the_settings_and_not_in_the_text():
    """There is no SSML any more: the free service reads the markup aloud."""
    from orvima import voice
    assert not hasattr(voice, "_build_ssml")
    calm, angry = voice._voice_params("vision", "calm"), voice._voice_params("vision", "angry")
    assert calm != angry
    assert voice._speaking_rate(calm) != voice._speaking_rate(angry)


def test_cleanup_orphan_wavs():
    from orvima.voice import _cleanup_orphan_wavs
    # Should not raise
    _cleanup_orphan_wavs()
