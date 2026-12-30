"""An AI gets the window it works in, never the rest of the screen."""

from __future__ import annotations

import base64
import io
import os

import pytest

from orvima import front_window, live, remote_desktop, window_only
from orvima.window_only import Layer

Image = pytest.importorskip("PIL.Image")
NOTES, CHAT = front_window.Window(5, 50, "Notes"), front_window.Window(6, 60, "Chat with Sam")
RED, GREEN, BLACK = (255, 0, 0), (0, 255, 0), (0, 0, 0)


@pytest.fixture
def screen(monkeypatch):
    """A green window at 100,100 to 300,200 on a screen that is red everywhere else."""
    import PIL.ImageGrab as grab

    picture = Image.new("RGB", (640, 360), RED)
    picture.paste(GREEN, (100, 100, 300, 200))
    monkeypatch.setattr(grab, "grab", lambda all_screens=False: picture)
    monkeypatch.setattr(front_window, "front_window", lambda: NOTES)
    monkeypatch.setattr(window_only, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(window_only, "layers", lambda _w: [Layer((100, 100, 300, 200), True)])
    monkeypatch.delenv(window_only.WHOLE_SCREEN, raising=False)


def _shown(snap):
    return Image.open(io.BytesIO(base64.b64decode(snap["screenshot_b64"]))).convert("RGB")


def _has_red(picture) -> bool:
    return any(r > 100 and g < 100 for _n, (r, g, _b) in picture.getcolors(maxcolors=10**6))


def test_only_the_window_in_front_is_shown_and_where_it_was(screen):
    for snap in (remote_desktop.desktop_snapshot(), remote_desktop._glance("local:desktop")):
        picture = _shown(snap)
        assert picture.size == (640, 360) and not _has_red(picture)
        assert picture.getpixel((200, 150))[1] > 200 and picture.getpixel((20, 20)) == BLACK


def test_a_message_popping_up_over_it_is_blacked_out():
    picture = Image.new("RGB", (100, 100), RED)
    shown = window_only.only(picture, [Layer((0, 0, 80, 80), True), Layer((50, 50, 100, 100), False)])
    assert shown.getpixel((10, 10)) == RED and shown.getpixel((60, 60)) == BLACK and shown.getpixel((90, 10)) == BLACK


def test_a_window_partly_off_the_screen_does_not_break_it():
    shown = window_only.only(Image.new("RGB", (100, 100), RED), [Layer((-40, -40, 50, 50), True)])
    assert shown.getpixel((10, 10)) == RED and shown.getpixel((60, 60)) == BLACK


@pytest.mark.parametrize("trouble", ["cannot tell", "no window", "keeps moving"])
def test_nothing_is_shown_when_it_is_not_certain(screen, monkeypatch, trouble):
    moves = iter(range(1000))

    def layers(_w):
        if trouble == "cannot tell":
            raise OSError
        return [Layer((next(moves), 0, 640, 360), True)]

    monkeypatch.setattr(window_only, "layers", layers)
    if trouble == "no window":
        monkeypatch.setattr(front_window, "front_window", lambda: None)
    snap = remote_desktop.desktop_snapshot()
    assert _shown(snap).getbbox() is None and snap["screen_text"].startswith("Nothing is shown")


def test_the_window_you_talk_from_is_never_shown_or_named(screen, monkeypatch):
    seen = []

    class Planner:
        def decide(self, _goal, history, image_b64=None):
            seen.append((str(history), image_b64 and _shown({"screenshot_b64": image_b64})))
            return {"done": True, "summary": "ok"}

    monkeypatch.setattr(front_window, "front_window", lambda: CHAT)
    monkeypatch.setattr(remote_desktop._UserInterruptMonitor, "check_interrupted", lambda self: None)
    run = live.LiveRun("do it", planner=lambda _s: Planner(), gate=object(), home=CHAT)
    run._busy = True
    run._work()
    assert run.status == "done" and seen
    assert all((not picture or picture.getbbox() is None) and "Sam" not in told for told, picture in seen)


def test_the_owner_still_sees_the_whole_screen_and_can_let_the_ai(screen, monkeypatch):
    frame = remote_desktop.peer_frame("local:desktop")
    assert _has_red(Image.open(io.BytesIO(frame["bytes"])).convert("RGB"))
    monkeypatch.setenv(window_only.WHOLE_SCREEN, "1")
    assert _has_red(_shown(remote_desktop.desktop_snapshot()))


@pytest.mark.parametrize("new", [True, False])
def test_another_pc_must_black_it_out_itself(monkeypatch, new):
    asked = {}

    def call(_pid, _action, params):
        asked.update(params)
        return {"ok": True, "b64": base64.b64encode(b"x").decode(), **({"for_ai": True} if new else {})}

    monkeypatch.setattr(remote_desktop.REMOTE_HUB, "call", call)
    frame = remote_desktop.peer_frame("peer:office", only_window=True)
    assert asked["only_window"] is True and frame["ok"] is new and ("b64" in frame) is new


@pytest.mark.skipif(os.name != "nt", reason="Windows 11 Notepad")
@pytest.mark.parametrize("starts", [True, False])
def test_notepad_with_an_old_note_starts_an_empty_one(monkeypatch, desktop_events, starts):
    box = {"text": "my private list"}
    pad = front_window.Window(9, 90, "my private list - Notepad")
    monkeypatch.setattr(remote_desktop, "NOTE_SECONDS", 0.2)
    monkeypatch.setattr(front_window, "open_and_wait", lambda *_a: (pad, True))
    monkeypatch.setattr(front_window, "front_window", lambda: pad)
    monkeypatch.setattr(remote_desktop, "_win32_box_text", lambda: box["text"])
    monkeypatch.setattr(remote_desktop, "_win32_hotkey", lambda keys: (
        desktop_events.append(keys), starts and box.update(text="")))
    opened = remote_desktop.desktop_open("notepad")
    assert desktop_events == [["ctrl", "n"]] and opened["ok"] is starts
    assert starts or "do not type" in opened["error"]
