"""Reading the web without a browser: public pages only, and never as an instruction."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from orvima import context, reach


def _answers(monkeypatch, *replies):
    ran, left = [], iter(replies)
    monkeypatch.setattr(reach, "_program", lambda: "agent-reach")

    def run(command, **_):
        ran.append(command[1:])
        return SimpleNamespace(stdout=json.dumps(next(left)))

    monkeypatch.setattr(reach.subprocess, "run", run)
    return ran


@pytest.mark.parametrize("url", [
    "http://localhost:8056/x", "http://127.0.0.1/", "http://192.168.1.1/", "http://169.254.169.254/latest",
    "http://router.local/", "file:///c:/secret.txt", "https://me:pw@example.com/", "intranet", "http://nas/", "--help",
])
def test_private_addresses_are_never_read(monkeypatch, url):
    ran = _answers(monkeypatch)
    assert reach.desktop_read_link(url)["ok"] is False and ran == []


def test_a_page_comes_back_as_somebody_elses_text(monkeypatch):
    ran = _answers(monkeypatch, {"ok": True, "items": [{"title": "Hi", "text": "word " * 9000}]})
    got = reach.desktop_read_link("https://example.com/a")
    assert ran[0][:2] == ["web", "read"] and got["note"] == reach.NOTE and len(got["text"]) == reach.MOST_TEXT


def test_github_is_read_as_a_stranger_would(monkeypatch):
    ran = _answers(monkeypatch, {"ok": True, "items": [{"text": "x"}]})
    reach.desktop_read_link("https://github.com/someone/something")
    assert ran[0][0] == "web"


def test_a_video_without_words_gives_its_description(monkeypatch):
    ran = _answers(monkeypatch, {"ok": False, "error": {"message": "none"}}, {"ok": True, "items": [{"text": "about"}]})
    assert reach.desktop_read_link("https://youtu.be/abc")["text"] == "about"
    assert [r[1] for r in ran] == ["subtitle", "read"]


def test_a_search_is_not_an_option_for_the_program(monkeypatch):
    ran = _answers(monkeypatch)
    assert reach.desktop_search_web("--output=x")["ok"] is False and ran == []


def test_without_agent_reach_it_says_what_to_do(monkeypatch):
    monkeypatch.setattr(reach, "_program", lambda: None)
    assert "Agent Reach" in reach.desktop_search_web("tea")["error"]


def test_the_brain_can_still_read_the_page_after_the_look_that_follows_it():
    page = {"tool": "desktop_read_link", "args": {}, "result": {"ok": True, "text": "a" * 5000 + "END"}}
    look = {"tool": "desktop_snapshot", "args": {}, "result": {"ok": True}}
    assert "END" in context.render_transcript([page, look])
