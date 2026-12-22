"""Unit tests for orvima.instant_grammar."""

from __future__ import annotations

from orvima.instant_grammar import match_instant_android_command, match_instant_command


def test_match_instant_command_apps_and_shortcuts() -> None:
    assert match_instant_command("") is None
    assert match_instant_command("hey orvima please") is None
    assert match_instant_command("!!!") is None
    assert match_instant_command("open chrome") == ("desktop_open", {"target": "chrome", "peer_id": "local:desktop"})
    assert match_instant_command("launch notepad") == (
        "desktop_open",
        {"target": "notepad", "peer_id": "local:desktop"},
    )
    assert match_instant_command("screenshot") == ("desktop_snapshot", {"peer_id": "local:desktop"})
    assert match_instant_command("next tab") == (
        "desktop_hotkey",
        {"keys": ["ctrl", "tab"], "peer_id": "local:desktop"},
    )
    assert match_instant_command("prev tab") == (
        "desktop_hotkey",
        {"keys": ["ctrl", "shift", "tab"], "peer_id": "local:desktop"},
    )
    assert match_instant_command("new tab") == ("desktop_hotkey", {"keys": ["ctrl", "t"], "peer_id": "local:desktop"})
    assert match_instant_command("close tab") == ("desktop_hotkey", {"keys": ["ctrl", "w"], "peer_id": "local:desktop"})
    assert match_instant_command("zoom in") == (
        "desktop_hotkey",
        {"keys": ["ctrl", "plus"], "peer_id": "local:desktop"},
    )
    assert match_instant_command("zoom out") == (
        "desktop_hotkey",
        {"keys": ["ctrl", "minus"], "peer_id": "local:desktop"},
    )
    assert match_instant_command("copy") == ("desktop_hotkey", {"keys": ["ctrl", "c"], "peer_id": "local:desktop"})
    assert match_instant_command("paste") == ("desktop_hotkey", {"keys": ["ctrl", "v"], "peer_id": "local:desktop"})
    assert match_instant_command("undo") == ("desktop_hotkey", {"keys": ["ctrl", "z"], "peer_id": "local:desktop"})


def test_match_instant_command_keys_type_and_scroll() -> None:
    assert match_instant_command("press enter") == ("desktop_hotkey", {"keys": ["enter"], "peer_id": "local:desktop"})
    assert match_instant_command("press ctrl+c") == (
        "desktop_hotkey",
        {"keys": ["ctrl", "c"], "peer_id": "local:desktop"},
    )
    assert match_instant_command("type Hello World!") == (
        "desktop_type",
        {"text": "Hello World!", "submit": False, "peer_id": "local:desktop"},
    )
    assert match_instant_command("scroll down") == ("desktop_scroll", {"delta": -5, "peer_id": "local:desktop"})
    assert match_instant_command("scroll up a little") == ("desktop_scroll", {"delta": 2, "peer_id": "local:desktop"})
    assert match_instant_command("scroll down a lot") == ("desktop_scroll", {"delta": -8, "peer_id": "local:desktop"})
    assert match_instant_command("summarize my quarterly report") is None


def test_match_instant_android_command() -> None:
    assert match_instant_android_command("") is None
    assert match_instant_android_command("hi orvima") is None
    assert match_instant_android_command("...") is None
    assert match_instant_android_command("go home", device="p1") == ("android_key", {"key": "home", "device": "p1"})
    assert match_instant_android_command("go back") == ("android_key", {"key": "back"})
    assert match_instant_android_command("recents") == ("android_key", {"key": "recents"})
    assert match_instant_android_command("open bluetooth settings") == ("android_open_settings", {"panel": "bluetooth"})
    assert match_instant_android_command("open spotify") == ("android_open_app", {"package_or_name": "spotify"})
    assert match_instant_android_command("open example.com") == ("android_open_url", {"url": "https://example.com"})
    assert match_instant_android_command("volume up") == ("android_volume", {"stream": "media", "percent": 75})
    assert match_instant_android_command("volume down") == ("android_volume", {"stream": "media", "percent": 25})
    assert match_instant_android_command("mute volume") == ("android_volume", {"stream": "media", "percent": 0})
    assert match_instant_android_command("type good morning") == (
        "android_type",
        {"text": "good morning", "submit": False},
    )
    assert match_instant_android_command("scroll down") == ("android_scroll", {"direction": "down"})
    assert match_instant_android_command("take a screenshot") == ("android_screenshot", {"return_b64": True})
    assert match_instant_android_command("explain quantum computing") is None
