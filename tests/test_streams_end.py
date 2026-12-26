"""What the page listens to has to end with a reason, and never hold up the rest of the server."""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from orvima import api
from orvima.agent import EventBus


def _events(app, session_id):
    """The stream itself: the test client would wait for its end."""
    route = next(r for r in app.routes if getattr(r, "path", "") == "/api/sessions/{session_id}/events")
    return asyncio.run(route.endpoint(session_id)).body_iterator


def test_watching_a_busy_page_holds_up_nobody():
    app = api.create_app()
    sess = api.store.create(mode="demo")
    shot = sess.browser.screenshot
    sess.browser.screenshot = lambda: (time.sleep(1.0), shot())[1]
    stream = _events(app, sess.id)

    async def run():
        longest, last, first = 0.0, time.monotonic(), asyncio.ensure_future(stream.__anext__())
        while not first.done():
            await asyncio.sleep(0.02)
            longest, last = max(longest, time.monotonic() - last), time.monotonic()
        await stream.aclose()
        return longest

    try:
        assert asyncio.run(run()) < 0.7
    finally:
        api.store.delete(sess.id)


def test_the_stream_of_a_deleted_session_ends():
    app = api.create_app()
    sess = api.store.create(mode="demo")
    stream = _events(app, sess.id)

    async def run():
        await stream.__anext__()
        api.store.delete(sess.id)
        async for _ in stream:
            pass

    asyncio.run(asyncio.wait_for(run(), 5))
    assert not sess.bus._queues


def test_a_slow_watcher_keeps_only_the_newest_picture():
    bus = EventBus()
    waiting = bus.subscribe()
    for n in range(50):
        bus.emit({"type": "frame", "png_b64": str(n)})
        bus.emit({"type": "log", "row": n})
    assert [e["png_b64"] for e in waiting if e["type"] == "frame"] == ["49"]
    assert len([e for e in waiting if e["type"] == "log"]) == 50


@pytest.mark.parametrize("mode", ["chat", "agent"])
def test_a_spoken_question_that_fails_says_why(mode, monkeypatch):
    pytest.importorskip("faster_whisper")
    monkeypatch.delenv("ORVIMA_VOICE_WORKER_URL", raising=False)
    client = TestClient(api.create_app())
    answer = client.post(
        "/api/voice/converse/stream", files={"file": ("a.webm", b"not a sound", "audio/webm")}, data={"mode": mode}
    )
    last = json.loads(answer.text.splitlines()[-1])
    assert last["type"] == "error" and "sound file" in last["detail"]
