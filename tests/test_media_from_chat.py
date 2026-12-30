"""3D models, pictures and clips asked for in the chat, where no other AI is there to write the model."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from orvima import api_voice_chat, media, picture_engine
from orvima.api import create_app

SOLID = {name: {"watertight": True, "size": [1, 1, 1], "volume": 1} for name in ("seat", "leg")}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(media, "fetch_forma", lambda: None)
    return tmp_path


@pytest.fixture
def forma(home, monkeypatch):
    """A stand-in for Forma: code with "bad" in it is refused; parts touch unless it says "loose"."""
    seen: list[tuple] = []

    def run(*args):
        seen.append(args)
        if args[0] == "spec":
            return subprocess.CompletedProcess(args, 0, "box(x,y,z)", "")
        code = Path(args[-1]).read_text(encoding="utf-8")
        if "bad" in code:
            return subprocess.CompletedProcess(args, 1, '{"ok":false,"error":"line 9: no such shape"}', "")
        if "--critique" in args:
            contacts = [] if "loose" in code else [{"a": "seat", "b": "leg"}]
            return subprocess.CompletedProcess(args, 0, json.dumps({"lint": {"contacts": contacts}}), "")
        if "--render" in args:
            Image.new("RGB", (64, 64), "white").save(args[args.index("--render") + 1])
        Path(args[args.index("--out") + 1]).write_bytes(b"glTF")
        return subprocess.CompletedProcess(args, 0, json.dumps({"parts": SOLID}), "")

    monkeypatch.setattr(media, "_run_forma", run)
    return seen


def _ai(*replies):
    said, asked = iter(replies), []

    def ask(system, question, picture):
        asked.append((question, picture))
        answer = next(said)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return ask, asked


def test_the_ai_writes_it_sees_it_and_is_happy(forma, home):
    ask, asked = _ai("```forma\nseat = box(1,1,1)\n```", "GOOD")
    made = media.model_from_words("3d", "a stool", ask)
    assert made["ok"] is True and made["kind"] == "3d" and made["forma_code"] == "seat = box(1,1,1)"
    assert made["file"].endswith(".glb") and made["preview_image"].endswith(".png")
    assert "a stool" in asked[0][0] and asked[0][1] == ""
    assert base64.b64decode(asked[1][1]).startswith(b"\x89PNG"), "the second question shows the result"
    kept = {p.stem for p in (home / ".orvima" / "media").iterdir()}
    assert kept == {Path(made["file"]).stem}, "tries are not left lying about"


def test_a_mistake_goes_back_with_formas_words(forma):
    ask, asked = _ai("seat = bad(1)", "seat = box(1,1,1)", "GOOD")
    assert media.model_from_words("3d", "a stool", ask)["ok"] is True
    assert "no such shape" in asked[1][0] and "seat = bad(1)" in asked[1][0]


def test_loose_parts_are_named(forma):
    ask, asked = _ai("seat = loose(1)", "seat = box(1,1,1)", "GOOD")
    made = media.model_from_words("3d", "a stool", ask)
    assert "touch nothing" in asked[1][0] and "leg" in asked[1][0]
    assert made["forma_code"] == "seat = box(1,1,1)"


def test_a_worse_second_try_keeps_the_good_first_one(forma):
    ask, _ = _ai("seat = box(1,1,1)", *["seat = bad(1)"] * 5)
    assert media.model_from_words("3d", "a stool", ask)["forma_code"] == "seat = box(1,1,1)"


def test_nobody_free_to_look_is_no_reason_to_throw_it_away(forma):
    ask, _ = _ai("seat = box(1,1,1)", RuntimeError("all resting"))
    assert media.model_from_words("3d", "a stool", ask)["ok"] is True
    ask, _ = _ai(RuntimeError("all resting"))
    with pytest.raises(RuntimeError):
        media.model_from_words("3d", "a stool", ask)


def test_it_gives_up_in_plain_words(forma):
    ask, _ = _ai(*["seat = bad(1)"] * 6)
    made = media.model_from_words("3d", "a stool", ask)
    assert made["ok"] is False and "simpler description" in made["error"] and "no such shape" in made["details"]


@pytest.fixture
def chat(home, monkeypatch):
    monkeypatch.setattr(api_voice_chat, "is_owner", lambda _r: True)
    monkeypatch.setenv("ORVIMA_API_TOKEN", "t")
    return TestClient(create_app(), headers={"X-Orvima-Token": "t"})


def test_the_chat_gets_a_model_it_can_show(chat, forma, monkeypatch):
    replies = iter(["seat = box(1,1,1)", "GOOD"])

    class Slot:
        sees = True

        def planner(self, **_kw):
            return self

        def reply(self, *_a):
            return next(replies)

    class Pool:
        slots = [Slot()]

        def call(self, fn, picture=False):
            return fn(self.slots[0]), self.slots[0]

    monkeypatch.setattr(api_voice_chat, "_saved_keys_pool", lambda *_a: Pool())
    made = chat.post("/api/media/generate", json={"kind": "3d", "prompt": "a stool"}).json()
    assert made["ok"] is True, made
    picture = chat.get(made["preview_url"])
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/png"
    assert chat.get(made["url"]).content == b"glTF"


def test_without_a_graphics_card_a_picture_is_built_in_3d_and_says_so(chat, forma, monkeypatch):
    monkeypatch.setattr(media, "media_generate", lambda *_a, **_k: {
        "ok": False, "reason": "no_capable_backend", "error": "making pictures needs an NVIDIA graphics card"})
    monkeypatch.setattr(api_voice_chat, "_saved_keys_pool", lambda *_a: None)
    monkeypatch.setattr(media, "model_from_words", lambda *_a, **_k: {"ok": True, "file": "x.png"})
    made = chat.post("/api/media/generate", json={"kind": "image", "prompt": "a stool"}).json()
    assert made["ok"] is True and "NVIDIA" in made["note"]


@pytest.mark.parametrize("name", ["..%2Fkeys%2Fgemini", "0123456789.forma", "0123456789.txt", "ffffffffff.png"])
def test_only_what_was_made_can_be_fetched(chat, home, name):
    folder = home / ".orvima" / "media"
    folder.mkdir(parents=True)
    (folder / "0123456789.forma").write_text("x")
    (folder / "0123456789.txt").write_text("x")
    assert chat.get(f"/api/media/files/{name}").status_code == 404


def test_only_the_owner_can_fetch_it(home, monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "t")
    folder = home / ".orvima" / "media"
    folder.mkdir(parents=True)
    (folder / "0123456789.png").write_bytes(b"x")
    stranger = TestClient(create_app())
    assert stranger.get("/api/media/files/0123456789.png").status_code in (401, 403)


def test_a_tampered_3d_tool_is_not_used(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(media.shutil, "which", lambda name: "node" if name == "node" else None)
    monkeypatch.setattr("urllib.request.urlopen", lambda *_a, **_k: io.BytesIO(b"something else"))
    with pytest.raises(RuntimeError, match="not arrive as expected"):
        media.fetch_forma()
    assert not (tmp_path / ".orvima" / "tools").exists()


def test_ollama_is_asked_to_make_room_only_when_the_card_is_full(monkeypatch):
    held, asked = ["small:1b"], []

    def urlopen(url, data=None, timeout=0):
        asked.append(url)
        if data:
            assert json.loads(data) == {"model": "small:1b", "keep_alive": 0}
            held.clear()
        return io.BytesIO(json.dumps({"models": [{"name": n, "size_vram": 5} for n in held]}).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    media._make_room_on_the_card(6000)
    assert asked == []
    media._make_room_on_the_card(600)
    assert held == [] and len(asked) == 3
    monkeypatch.setattr("urllib.request.urlopen", lambda *_a, **_k: (_ for _ in ()).throw(OSError("no Ollama")))
    media._make_room_on_the_card(600)


def test_the_picture_engine_can_live_in_another_python(monkeypatch):
    monkeypatch.setattr(picture_engine, "python", lambda: "C:/other/python.exe")
    command = picture_engine._command()
    assert command[0] == "C:/other/python.exe" and command[-1].endswith("picture_engine.py")
    assert Path(command[-1]).is_file()


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_a_borrowed_python_does_not_get_the_packed_apps_libraries(monkeypatch, tmp_path):
    """A packed app sends the programs it starts to its own DLLs, which are the wrong ones for another Python."""
    import ctypes

    def given() -> str:
        room = ctypes.create_unicode_buffer(500)
        ctypes.windll.kernel32.GetDllDirectoryW(500, room)
        return room.value

    before = given()
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    ctypes.windll.kernel32.SetDllDirectoryW(str(tmp_path))
    try:
        with picture_engine._own_libraries():
            assert given() == ""
        assert given() == str(tmp_path)
    finally:
        ctypes.windll.kernel32.SetDllDirectoryW(before or None)
