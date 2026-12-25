"""media_*, youtube_* and music_*: the right file, the right language and errors that say what to do.

Every program (yt-dlp, Forma, ffmpeg, the picture engine) is a stand-in. The
graphics card is never used and nothing is downloaded.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from orvima import media, picture_engine


def _done(stdout: str = "", stderr: str = "", returncode: int = 0) -> SimpleNamespace:
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    def unexpected(command, **_kw):
        raise AssertionError(f"a test started a real program: {command}")

    monkeypatch.setattr(subprocess, "run", unexpected)
    monkeypatch.setattr(subprocess, "Popen", unexpected)
    return tmp_path


# --------------------------------------------------------------- YouTube ----


@pytest.fixture
def youtube(monkeypatch):
    """A video with the given subtitles. Returns the calls made to yt-dlp."""

    def video(written=(), automatic=(), text="Hello there", download=None):
        calls: list[tuple] = []

        def yt_dlp(*args, timeout=60):
            calls.append(args)
            if "--dump-json" in args:
                return _done(json.dumps({
                    "title": "T", "duration": 9, "subtitles": {k: [{}] for k in written},
                    "automatic_captions": {k: [{}] for k in automatic},
                }))
            if download is not None:
                return download
            folder = Path(args[args.index("-o") + 1]).parent
            (folder / f"id.{args[args.index('--sub-lang') + 1]}.vtt").write_text(
                f"WEBVTT\n\n00:01.000 --> 00:02.000\n<c>{text}</c>\n", encoding="utf-8")
            return _done()

        monkeypatch.setattr(media, "_yt_dlp", yt_dlp)
        return calls

    return video


@pytest.mark.parametrize(
    ("written", "automatic", "asked", "chosen", "is_automatic"),
    [
        (["en", "hi"], ["en"], "hi", "hi", False),
        (["en"], ["en", "hi"], "hi", "hi", True),
        (["en-US"], [], "en", "en-US", False),
        (["pt-BR", "en"], [], "pt", "pt-BR", False),
        (["en"], [], "en-GB", "en", False),
        (["en-GB"], ["en"], "en", "en-GB", False),
        ([], ["en-orig", "en"], "en", "en", True),
        (["enm"], ["en"], "en", "en", True),
    ],
)
def test_the_language_asked_for_is_the_one_fetched(youtube, written, automatic, asked, chosen, is_automatic):
    calls = youtube(written, automatic, text="नमस्ते")
    got = media.youtube_transcript("https://y.test/1", language=asked)
    assert got["ok"] is True
    assert (got["language"], got["automatic"], got["transcript"]) == (chosen, is_automatic, "नमस्ते")
    fetch = calls[1]
    assert fetch[fetch.index("--sub-lang") + 1] == chosen
    assert ("--write-auto-sub" in fetch, "--write-sub" in fetch) == (is_automatic, not is_automatic)


def test_no_subtitles_in_that_language_lists_the_others(youtube):
    calls = youtube(["de"], ["fr", "hi"])
    got = media.youtube_transcript("https://y.test/1", language="ta")
    assert got["ok"] is True and got["transcript"] == "" and got["automatic"] is False
    assert "'ta'" in got["note"] and got["languages"] == ["de", "fr", "hi"]
    assert len(calls) == 1, "there was nothing to fetch"


def test_a_long_transcript_says_it_was_cut(youtube):
    youtube(["en"], text="word " * 5000)
    got = media.youtube_transcript("https://y.test/1")
    assert len(got["transcript"]) == 20000 and got["truncated"] is True


def test_subtitles_that_could_not_be_fetched_are_not_called_missing(youtube):
    """YouTube often refuses the download (429). The video does have subtitles, so say what went wrong."""
    youtube(["en"], download=_done(stderr="ERROR: HTTP Error 429: Too Many Requests", returncode=1))
    got = media.youtube_transcript("https://y.test/1")
    assert "no subtitles" not in got.get("note", ""), got
    assert "429" in json.dumps(got)


def test_the_header_of_a_subtitle_file_is_not_part_of_what_was_said():
    """YouTube starts every file with these two lines."""
    page = "WEBVTT\nKind: captions\nLanguage: en\n\n00:00:01.000 --> 00:00:02.000 align:start\nHello there\n"
    assert media._parse_vtt(page) == "Hello there"


def test_a_search_survives_one_bad_result(monkeypatch):
    good = [json.dumps({"title": t, "url": f"https://y.test/{t}", "duration": 3, "channel": "C"}) for t in "ab"]
    monkeypatch.setattr(media, "_yt_dlp", lambda *_a, **_k: _done("\n".join([good[0], "{half a line", "", good[1]])))
    found = media.youtube_search("cats", limit=3)
    assert found["ok"] is True
    assert [r["title"] for r in found["results"]] == ["a", "b"]
    assert found["results"][0]["url"] == "https://y.test/a"


def test_a_search_reads_the_list_and_not_every_video(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setattr(media, "_yt_dlp", lambda *a, **_k: seen.append(a) or _done())
    assert media.youtube_search("cats", limit=999) == {"ok": True, "query": "cats", "results": []}
    media.youtube_search("cats", limit=0)
    assert media.music_search("lofi", limit=2)["query"] == "lofi music"
    assert [a[0] for a in seen] == ["ytsearch50:cats", "ytsearch1:cats", "ytsearch2:lofi music"]
    assert all("--flat-playlist" in a for a in seen)


def test_a_missing_or_failing_yt_dlp_is_an_answer(monkeypatch):
    monkeypatch.setattr(media, "_yt_dlp", lambda *_a, **_k: _done(stderr="ERROR: no network", returncode=1))
    for result in (media.youtube_search("x"), media.youtube_transcript("x"), media.music_play("x")):
        assert result == {"ok": False, "error": "ERROR: no network"}
    monkeypatch.undo()
    monkeypatch.setattr(media.shutil, "which", lambda _name: None)
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda _name: None)
    for result in (media.youtube_search("x"), media.youtube_transcript("x"), media.music_play("x")):
        assert result["ok"] is False and "pip install yt-dlp" in result["error"]


def test_yt_dlp_is_used_from_this_python_when_it_is_not_on_the_path(monkeypatch):
    commands: list = []
    monkeypatch.setattr(media.shutil, "which", lambda _name: None)
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda _name: object())
    monkeypatch.setattr(subprocess, "run", lambda command, **kw: commands.append((command, kw)) or _done("ok"))
    media._yt_dlp("--version")
    command, how = commands[0]
    assert command == [sys.executable, "-m", "yt_dlp", "--encoding", "utf-8", "--version"]
    assert how["encoding"] == "utf-8"


# ----------------------------------------------------------------- songs ----


@pytest.fixture
def player(monkeypatch, desktop_events):
    """The songs opened in the player, on any system."""
    if media.sys.platform != "win32":
        monkeypatch.setattr(subprocess, "Popen", lambda command: desktop_events.append(("open", command[-1])))
    return desktop_events


def test_the_song_just_fetched_is_the_one_played(home, monkeypatch, player):
    folder = home / ".orvima" / "media"
    folder.mkdir(parents=True)
    for old in ("audio.mp3", "aaa.mp3", "zzz.mp3"):
        (folder / old).write_bytes(b"an older song")

    def yt_dlp(*args, timeout=60):
        assert "%(id)s" in args[args.index("-o") + 1], "each song needs a file of its own"
        song = folder / f"{args[-1][-2:]}.mp3"
        song.write_bytes(b"ID3")
        return _done(f"[info] a line of its own\n{song}\n")

    monkeypatch.setattr(media, "_yt_dlp", yt_dlp)
    first, second = media.music_play("https://y.test/v1"), media.music_play("https://y.test/v2")
    assert (Path(first["file"]).name, Path(second["file"]).name) == ("v1.mp3", "v2.mp3")
    assert player == [("open", first["file"]), ("open", second["file"])]


@pytest.mark.parametrize("printed", ["", "\n", "NA\n"])
def test_nothing_is_played_when_nothing_was_fetched(home, monkeypatch, player, printed):
    monkeypatch.setattr(media, "_yt_dlp", lambda *_a, **_k: _done(printed))
    assert media.music_play("https://y.test/v1") == {"ok": False, "error": "no audio file downloaded"}
    assert player == []


@pytest.mark.skipif(shutil.which("yt-dlp") is None, reason="yt-dlp is not installed")
def test_a_song_is_found_in_a_folder_with_other_letters(monkeypatch, tmp_path):
    """The real yt-dlp, given a file on this computer. On Windows it drops letters it cannot print."""
    monkeypatch.undo()
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    monkeypatch.delenv("PYTHONUTF8", raising=False)
    folder = tmp_path / "सचिन"
    folder.mkdir()
    (tmp_path / "song.mp4").write_bytes(b"not really a song")
    done = media._yt_dlp(
        "--enable-file-urls", "--no-simulate", "--print", "after_move:filepath", "-o", str(folder / "%(id)s.%(ext)s"),
        (tmp_path / "song.mp4").as_uri(),
    )
    assert done.returncode == 0, done.stderr
    assert [p.name for p in folder.iterdir()] == ["song.mp4"]
    assert Path(done.stdout.strip().splitlines()[-1]) == folder / "song.mp4", ascii(done.stdout)


# ------------------------------------------------------------- 3D models ----


@pytest.fixture
def forma(monkeypatch):
    """Forma answers with `report`; every call is kept."""
    calls: list[tuple] = []
    monkeypatch.setattr(media, "media_capabilities", lambda worker_url="": {"ok": True, "host": {}, "worker_url": None})

    def answer(report=None, *, stderr="", returncode=0, error=None):
        def run(*args):
            calls.append(args)
            if error:
                raise error
            text = report if isinstance(report, str) else json.dumps(report)
            return _done(text, stderr, returncode)

        monkeypatch.setattr(media, "_run_forma", run)
        return calls

    return answer


def test_without_code_the_ai_gets_the_guide(forma):
    calls = forma("# Forma\nbox(w,d,h)\n")
    answer = media.media_generate_3d("a small table")
    assert calls == [("spec",)]
    assert answer["ok"] is False and answer["reason"] == "needs_forma_code"
    assert answer["guide"] == "# Forma\nbox(w,d,h)"
    assert "a small table" in answer["next"] and "forma_code" in answer["next"]
    assert answer["example"].count("=") == 2


@pytest.mark.parametrize("code", ["", "box(1,1,1)"])
def test_a_missing_forma_says_how_to_get_it(forma, code):
    forma(error=FileNotFoundError("forma-3d"))
    answer = media.media_generate_3d("a table", forma_code=code)
    assert answer["ok"] is False and "npm install -g forma-3d" in answer["error"]


TABLE = {"parts": {"top": {"watertight": True, "size": [2, 1, 0.1], "volume": 0.2, "extra": 1},
                   "leg": {"watertight": True, "size": [0.1, 0.1, 1], "volume": 0.01}}}


def test_a_model_of_several_parts_keeps_every_part(forma, home):
    calls = forma("reading...\n" + json.dumps(TABLE))
    code = "\ufefftop = box(2,1,0.1)\nleg = box(0.1,0.1,1)   \n\n"
    model = media.media_generate_3d("a table", forma_code=code)
    assert model["ok"] is True, model
    assert set(model["parts"]) == {"top", "leg"}
    assert model["parts"]["leg"] == {"size": [0.1, 0.1, 1], "volume": 0.01}
    assert model["file"].endswith(".glb") and model["preview_image"].endswith(".png")
    (call,) = calls
    assert call[0] == "eval" and "--scene" in call and "--strict" in call
    assert Path(call[-1]).read_text(encoding="utf-8") == "top = box(2,1,0.1)\nleg = box(0.1,0.1,1)\n"
    json.dumps(model)


def test_one_part_with_a_hole_fails_the_whole_model(forma):
    forma({"parts": {"top": {"watertight": True}, "leg": {"watertight": False}}, "error": "leg is not solid"})
    model = media.media_generate_3d("a table", forma_code="x")
    assert model["ok"] is False and model["file"] is None and model["error"] == "leg is not solid"


@pytest.mark.parametrize(
    ("report", "stderr", "code", "says"),
    [
        ("", "line 2: unknown shape 'bxo'", 1, "unknown shape"),
        ("not json", "", 0, "not json"),
        ({"parts": {}}, "", 0, "parts"),
        ({"text": "2 errors"}, "", 2, "2 errors"),
    ],
)
def test_a_model_forma_refuses_passes_on_its_words(forma, report, stderr, code, says):
    forma(report, stderr=stderr, returncode=code)
    model = media.media_generate_3d("a table", forma_code="x")
    assert model["ok"] is False and says in model["error"]


def test_a_picture_and_a_clip_of_a_model(forma, monkeypatch):
    forma(TABLE)
    turned: list = []

    def turntable(code, parts, script, frames=48):
        turned.append(parts)
        return script.with_suffix(".mp4")

    monkeypatch.setattr(media, "_turntable", turntable)
    picture = media.media_generate_image("a table", forma_code="x")
    assert picture["ok"] is True and picture["file"].endswith(".png") and picture["model"].endswith(".glb")
    clip = media.media_generate_video("a table", forma_code="x")
    assert clip["ok"] is True and clip["file"].endswith(".mp4") and turned == [["top", "leg"]]

    monkeypatch.setattr(media, "_turntable", lambda *_a: (_ for _ in ()).throw(RuntimeError("ffmpeg failed")))
    broken = media.media_generate_video("a table", forma_code="x")
    assert broken["ok"] is False and "ffmpeg failed" in broken["error"]
    assert broken["file"] is None and broken["model"].endswith(".glb"), "the model itself is fine"


def test_a_clip_turns_every_part(forma, monkeypatch, tmp_path):
    from PIL import Image

    scripts: list[str] = []
    joined: list = []

    def run(*args):
        scripts.append(Path(args[-1]).read_text(encoding="utf-8"))
        Image.new("RGB", (8, 8)).save(args[args.index("--out") + 1])
        return _done()

    monkeypatch.setattr(media, "_run_forma", run)
    monkeypatch.setattr(picture_engine, "frames_to_video", lambda images, out, fps: joined.append((len(images), fps)))
    media._turntable("top = box(1,1,1)\nleg = box(1,1,1)\n", ["top", "leg"], tmp_path / "m.forma", frames=4)
    assert joined == [(4, 16)] and len(scripts) == 4
    for angle in ("0.000", "90.000", "180.000", "270.000"):
        turn = f"top = top | rot(0,0,{angle})\nleg = leg | rot(0,0,{angle})\n"
        assert sum(turn in s for s in scripts) == 1


# ------------------------------------------------- the graphics card path ----


@pytest.fixture
def computer(monkeypatch):
    """A computer with everything, minus what the test takes away."""
    asked: list[dict] = []

    def build(models=True, **host):
        full = {"cuda_available": True, "vram_total_mb": 8192, "has_diffusers": True, "has_ffmpeg": True, **host}
        monkeypatch.setattr(media, "media_capabilities", lambda worker_url="": {"host": full, "worker_url": None})
        monkeypatch.setattr(picture_engine, "ready", lambda: models)
        monkeypatch.setattr(media, "_make_room_on_the_card", lambda _free: None)
        monkeypatch.setattr(
            picture_engine, "run", lambda request: asked.append(request) or {"ok": True, "file": request["out"]})
        return asked

    return build


@pytest.mark.parametrize(
    ("kind", "missing", "says"),
    [
        ("image", {"cuda_available": False, "vram_total_mb": 0}, "NVIDIA graphics card"),
        ("image", {"vram_total_mb": 4096}, "6 GB"),
        ("image", {"vram_total_mb": None}, "6 GB"),
        ("image", {"has_diffusers": False}, "pip install orvima[image]"),
        ("image", {"models": False}, "orvima media setup"),
        ("video", {"models": False}, "orvima media setup"),
        ("video", {"has_ffmpeg": False}, "ffmpeg"),
    ],
)
def test_what_is_missing_is_named_with_how_to_fix_it(computer, kind, missing, says):
    asked = computer(**missing)
    answer = (media.media_generate_image if kind == "image" else media.media_generate_video)("a red fox")
    assert answer["ok"] is False and answer["kind"] == kind
    assert says in answer["error"]
    assert "ORVIMA_MEDIA_WORKER_URL" in answer["hint"]
    assert asked == []


def test_a_picture_does_not_need_ffmpeg_and_an_empty_prompt_is_refused(computer):
    asked = computer(has_ffmpeg=False)
    assert media.media_generate_image("a red fox")["ok"] is True
    assert media.media_generate_image("   ")["error"] == "prompt is empty"
    assert len(asked) == 1


def test_the_size_is_kept_to_what_fits(computer):
    asked = computer()
    media.media_generate_image("fox", width=4000, height=1, seed=7)
    media.media_generate_video("fox", width=4000, height=512)
    assert [(a["width"], a["height"], a["seed"]) for a in asked] == [(1024, 256, 7), (640, 512, 0)]
    assert [Path(a["out"]).suffix for a in asked] == [".png", ".mp4"]
    assert asked[0]["out"] != asked[1]["out"]


def test_a_picture_that_takes_too_long_is_an_answer(computer, monkeypatch):
    """Every tool answers with ok and error. This one lets the timeout escape instead."""
    real_run = picture_engine.run
    computer()
    monkeypatch.setattr(picture_engine, "run", real_run)

    def slow(command, **kw):
        raise subprocess.TimeoutExpired(command, kw["timeout"])

    monkeypatch.setattr(subprocess, "run", slow)
    answer = media.media_generate_image("a red fox")
    assert answer["ok"] is False and answer["error"]


# --------------------------------------------------------- picture engine ----


def test_the_engine_runs_in_a_process_of_its_own(monkeypatch):
    seen: dict = {}

    def run(command, **kw):
        seen.update(command=command, **kw)
        return _done('loading...\n{"ok": true, "file": "fox.png"}\n')

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(picture_engine, "python", lambda: sys.executable)
    assert picture_engine.run({"kind": "image", "prompt": "लोमड़ी"}) == {"ok": True, "file": "fox.png"}
    assert seen["command"] == [sys.executable, "-m", "orvima.picture_engine"]
    assert json.loads(seen["input"])["prompt"] == "लोमड़ी" and seen["encoding"] == "utf-8"


@pytest.mark.parametrize(
    ("stdout", "stderr", "says"),
    [("", "Traceback...\nImportError: no torch", "ImportError: no torch"), ("", "", "stopped"),
     ("half {", "it died", "it died")],
)
def test_an_engine_that_dies_gives_its_last_words(monkeypatch, stdout, stderr, says):
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: _done(stdout, stderr, 1))
    answer = picture_engine.run({})
    assert answer["ok"] is False and says in answer["error"]


def test_the_models_are_ready_only_when_every_file_is_there(monkeypatch, tmp_path):
    looked: list[bool] = []

    def folder(model, *, download=False):
        looked.append(download)
        return tmp_path / model[0].replace("/", "-")

    monkeypatch.setattr(picture_engine, "_folder", folder)
    assert picture_engine.ready() is False
    for model, name in ((picture_engine._PICTURES, picture_engine._PICTURES[2][0]),
                        (picture_engine._MOVEMENT, picture_engine._MOVEMENT[2][1])):
        assert picture_engine.ready() is False
        (tmp_path / model[0].replace("/", "-")).mkdir()
        (tmp_path / model[0].replace("/", "-") / name).write_bytes(b"x")
    assert picture_engine.ready() is True
    assert not any(looked), "asking whether they are there must not fetch them"


def test_ready_is_no_when_the_library_is_missing(monkeypatch):
    def missing(*_a, **_k):
        raise ImportError("huggingface_hub")

    monkeypatch.setattr(picture_engine, "_folder", missing)
    assert picture_engine.ready() is False


def test_joining_pictures_without_ffmpeg_or_with_a_failing_one(monkeypatch, tmp_path):
    from PIL import Image

    pictures = [Image.new("RGB", (8, 8))] * 3
    monkeypatch.setattr(picture_engine.shutil, "which", lambda _name: None)
    with pytest.raises(RuntimeError, match="ffmpeg is not installed"):
        picture_engine.frames_to_video(pictures, tmp_path / "a.mp4", 8)

    def run(command, **_kw):
        folder = Path(command[command.index("-i") + 1]).parent
        assert sorted(p.name for p in folder.iterdir()) == ["0000.png", "0001.png", "0002.png"]
        return _done(stderr="Unknown encoder", returncode=1)

    monkeypatch.setattr(picture_engine.shutil, "which", lambda _name: "ffmpeg")
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="Unknown encoder"):
        picture_engine.frames_to_video(pictures, tmp_path / "a.mp4", 8)


def test_media_setup_says_what_is_missing_before_it_fetches(monkeypatch, capsys):
    from orvima import cli

    host = {"has_diffusers": False, "cuda_available": True, "gpu_name": "RTX"}
    fetched: list = []
    monkeypatch.setattr(media, "media_capabilities", lambda: {"host": host})
    monkeypatch.setattr(picture_engine, "ready", lambda: bool(fetched))
    monkeypatch.setattr(picture_engine, "download", lambda: fetched.append(1))
    assert cli.cmd_media("setup") == 1 and "pip install orvima[image]" in capsys.readouterr().out
    host["has_diffusers"] = True
    assert cli.cmd_media("status") == 1 and fetched == []
    assert cli.cmd_media("setup") == 0 and fetched == [1]
    assert cli.cmd_media("setup") == 0 and fetched == [1], "once is enough"
    assert "on this computer" in capsys.readouterr().out
