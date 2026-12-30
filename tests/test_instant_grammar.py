"""Unit tests for orvima.instant_grammar."""

from __future__ import annotations

import pytest

from orvima import media, remote_desktop
from orvima.instant_grammar import match_instant_android_command, match_instant_command
from orvima.sentinel_gate import _device_risk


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


YT = "https://www.youtube.com/results?search_query="


@pytest.mark.parametrize(
    ("said", "opens"),
    [
        ("open rick rolling on youtube please", {"target": YT + "rick+rolling"}),
        ("search youtube for tom and jerry", {"target": YT + "tom+and+jerry"}),
        ("open youtube and search for lofi beats", {"target": YT + "lofi+beats"}),
        ("play Never Gonna Give You Up on YouTube", {"target": YT + "Never+Gonna+Give+You+Up",
                                                    "play": "Never Gonna Give You Up"}),
        ("open youtube on brave", {"target": "youtube", "browser": "brave"}),
        ("Hey Orvima, open rick rolling on youtube in brave", {"target": YT + "rick+rolling", "browser": "brave"}),
        ("search for a & b on google", {"target": "https://www.google.com/search?q=a+%26+b"}),
    ],
)
def test_a_search_or_a_named_browser_is_carried_through(said, opens):
    tool, args = match_instant_command(said)
    assert tool == "desktop_open"
    assert {k: v for k, v in args.items() if k != "peer_id"} == opens
    assert _device_risk(tool, args) is None


@pytest.mark.parametrize(
    "said",
    [
        "open rick rolling on youtube and send it to Meera", "open my history on youtube", "open notepad on my laptop",
        "open youtube and search for cats and click the first one",
    ],
)
def test_more_than_one_search_is_left_to_the_planner(said):
    assert match_instant_command(said) is None


def test_the_phone_searches_too_and_does_not_look_for_an_app_with_that_name():
    assert match_instant_android_command("open rick rolling on youtube") == (
        "android_open_url", {"url": YT + "rick+rolling"},
    )
    assert match_instant_android_command("open the photo in whatsapp") is None
    assert match_instant_android_command("open google maps") == ("android_open_app", {"package_or_name": "google maps"})


@pytest.fixture
def started(monkeypatch):
    """What desktop_open would have started, without starting it."""
    calls = []
    monkeypatch.setattr(remote_desktop.os, "startfile", lambda *a: calls.append(a), raising=False)
    monkeypatch.setattr(remote_desktop.subprocess, "Popen", lambda cmd, **k: calls.append(tuple(cmd)))
    monkeypatch.setattr(remote_desktop.front_window, "open_and_wait", lambda start, name="": (start(), (None, True))[1])
    return calls


def test_playing_opens_the_first_video(started, monkeypatch):
    found = [{"title": "Never Gonna Give You Up", "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}]
    monkeypatch.setattr(media, "youtube_search", lambda q, limit: {"ok": True, "results": found})
    done = remote_desktop.desktop_open("youtube", play="rick roll")
    assert done["opened"] == found[0]["url"] and "Never Gonna Give You Up" in done["said"]
    assert found[0]["url"] in started[0]


@pytest.mark.parametrize("answer", [{"ok": False}, {"results": [{"url": "file:///C:/x.exe"}]}])
def test_playing_falls_back_to_the_search_page(started, monkeypatch, answer):
    monkeypatch.setattr(media, "youtube_search", lambda q, limit: answer)
    done = remote_desktop.desktop_open("youtube", play="rick roll")
    assert done["opened"] == YT + "rick+roll"
    assert done["said"] == "Searched YouTube for \u201crick roll\u201d."


def test_a_named_browser_gets_the_address_and_nothing_else(started):
    done = remote_desktop.desktop_open("youtube", browser="brave")
    assert done["said"] == "Opened https://www.youtube.com in Brave."
    assert started[0][0].startswith("brave") and started[0][-1] == "https://www.youtube.com"
    assert not remote_desktop.desktop_open("--load-extension=x", browser="brave")["ok"]
    assert not remote_desktop.desktop_open("youtube", browser="cmd")["ok"]
    assert len(started) == 1
