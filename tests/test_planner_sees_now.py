"""The planner must be shown the page, and the screen, as they are now."""
from __future__ import annotations

import base64
import io

import httpx
import pytest

from orvima import agent, remote_desktop
from orvima.planner import LLMPlanner

JPEG = "/9j/4AAQSkZJRg=="
PNG = "iVBORw0KGgo="


class _Page:
    value = ""

    def snapshot(self):
        return {"ok": True, "url": "u", "title": "t", "items": [{"ref": "e3", "value": self.value}]}


def _loop(monkeypatch, planner, page):
    loop = agent.AgentLoop.__new__(agent.AgentLoop)
    loop.planner, loop.history, loop.attempts, loop.max_attempts = planner, [], 0, 9
    loop.session = type(
        "S", (), {"browser": page, "log": lambda *a, **k: None, "maybe_frame": lambda *a, **k: None}
    )()

    def run_tool(name, args):
        page.value = args.get("text", page.value)
        return page.snapshot() if name == "browse_snapshot" else {"ok": True}

    monkeypatch.setattr(loop, "_run_tool", run_tool)
    return loop


def test_the_page_is_refreshed_after_an_action(monkeypatch):
    planner = LLMPlanner(base="http://x", key="k", model="m")
    loop = _loop(monkeypatch, planner, _Page())
    loop._attempt(1, "browse_snapshot", {})
    assert "Northlight" not in planner._render(loop.history)[1]
    loop._attempt(2, "browse_fill", {"ref": "e3", "text": "Northlight"})
    assert "Northlight" in planner._render(loop.history)[1]


def test_a_page_that_cannot_be_read_does_not_fail_the_action(monkeypatch):
    page = _Page()
    loop = _loop(monkeypatch, LLMPlanner(base="http://x", key="k", model="m"), page)
    monkeypatch.setattr(page, "snapshot", lambda: 1 / 0)
    assert loop._attempt(1, "browse_click", {"ref": "e3"}) == {"ok": True}


@pytest.mark.parametrize(("image", "mime"), [(JPEG, "image/jpeg"), (PNG, "image/png")])
@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
def test_screenshots_carry_their_real_type(monkeypatch, provider, image, mime):
    sent = {}

    def post(url, headers=None, json=None, timeout=None):
        sent.update(json)
        body = {
            "choices": [{"message": {"content": "{}"}}],
            "content": [{"type": "text", "text": "{}"}],
            "candidates": [{"content": {"parts": [{"text": "{}"}]}}],
        }
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    planner = LLMPlanner(base="http://x", key="k", model="m", provider=provider)
    getattr(planner, f"_call_{provider}")("sys", "user", image)
    assert mime in str(sent)
    assert str(sent).count("image/") == 1


def test_a_click_aimed_in_the_screenshot_lands_on_the_screen(monkeypatch):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1280, 720)).save(buf, "JPEG")
    raw = buf.getvalue()
    monkeypatch.setattr(
        remote_desktop,
        "peer_frame",
        lambda *a, **k: {
            "ok": True, "bytes": raw, "b64": base64.b64encode(raw).decode(),
            "width": 1920, "height": 1080, "stream_width": 1280, "stream_height": 720,
        },
    )
    events, seen = [], []
    monkeypatch.setattr(remote_desktop, "execute_local_input", lambda a, p=None: events.append((a, p)) or {"ok": True})
    monkeypatch.setattr(remote_desktop._UserInterruptMonitor, "check_interrupted", lambda self: None)

    class Planner:
        def decide(self, goal, history, image_b64=None):
            seen.append(LLMPlanner._render(history))
            if len(seen) > 1:
                return {"done": True}
            return {"tool": "desktop_click", "args": {"x": 640, "y": 360, "target_label": "Middle"}}

    out = remote_desktop.run_remote_brain_goal("local:desktop", "press the middle", planner=Planner())
    assert out["ok"] is True
    assert (events[0][1]["x"], events[0][1]["y"]) == (960, 540)
    # Sizes are the planner's to give, in the unit its model answers in.
    assert "1920" not in "".join(seen[0]) and "1280" not in "".join(seen[0])
    assert "960" not in "".join(seen[1])  # its own click, as it said it
    assert base64.b64encode(raw).decode()[:40] not in seen[0][0]


@pytest.mark.parametrize("status", [400, 404])
def test_a_text_only_model_is_asked_again_without_the_picture(monkeypatch, status):
    asked = []

    def post(url, headers=None, json=None, timeout=None):
        content = json["messages"][1]["content"]
        asked.append(content)
        request = httpx.Request("POST", url)
        if isinstance(content, list):
            return httpx.Response(status, json={"error": "no endpoint supports image input"}, request=request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]}, request=request)

    monkeypatch.setattr(httpx, "post", post)
    LLMPlanner(base="http://x", key="k", model="m")._call_openai("sys", "user", JPEG)
    assert len(asked) == 2
    assert "cannot see the screen" in asked[1]


def test_a_local_model_is_told_it_cannot_see(monkeypatch):
    asked = []

    def post(url, headers=None, json=None, timeout=None):
        asked.append(json["messages"][1]["content"])
        reply = {"choices": [{"message": {"content": "{}"}}]}
        return httpx.Response(200, json=reply, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    planner = LLMPlanner(base="http://127.0.0.1:11434/v1", key="ollama", model="m")
    planner._call_openai("sys", "user", JPEG)
    planner._call_openai("sys", "user", None)
    assert "cannot see the screen" in asked[0]
    assert asked[1] == "user"


@pytest.mark.parametrize(
    ("goal", "opened", "stops"),
    [
        ("Open Notepad", "notepad notepad.exe", True),
        ("please launch the calculator", "calculator calc.exe", True),
        ("open youtube for me please", "youtube https://www.youtube.com", True),
        ("Make Northlight's invoice from my notes", "notepad notepad.exe", False),
        ("open notepad and type hello", "notepad notepad.exe", False),
        ("start notepad then save", "notepad notepad.exe", False),
        # Both of these used to end at the first thing that opened.
        ("open rick rolling on youtube please", "youtube https://www.youtube.com", False),
        ("open youtube on brave", "brave brave.exe", False),
        ("", "", False),
    ],
)
def test_a_short_goal_is_not_finished_just_because_an_app_opened(goal, opened, stops):
    assert remote_desktop._only_opens(goal, opened) is stops
