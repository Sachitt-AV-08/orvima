"""Tests for orvima.media module."""

from __future__ import annotations

import shutil
import subprocess

from orvima import media
from orvima.media import _parse_srt, _parse_vtt


class _FakeMediaResp:
    def __init__(self, body: bytes) -> None:
        self._raw = body

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False


def test_parse_vtt_basic():
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nHello world\n\n00:00:04.000 --> 00:00:06.000\nSecond line"
    result = _parse_vtt(vtt)
    assert isinstance(result, str)
    assert "Hello" in result


def test_parse_vtt_empty():
    result = _parse_vtt("")
    assert isinstance(result, str)


def test_parse_srt_basic():
    srt = "1\n00:00:01,000 --> 00:00:03,000\nHello world\n\n2\n00:00:04,000 --> 00:00:06,000\nSecond line"
    result = _parse_srt(srt)
    assert isinstance(result, str)
    assert "Hello" in result


def test_parse_srt_empty():
    result = _parse_srt("")
    assert isinstance(result, str)


def test_youtube_transcript_invalid_url():
    from orvima.media import youtube_transcript
    result = youtube_transcript("not-a-url")
    assert isinstance(result, dict)
    assert result.get("ok") is False or "error" in result or "transcript" in result


def test_youtube_search_returns_dict():
    from orvima.media import youtube_search
    result = youtube_search("test query")
    assert isinstance(result, dict)


def test_music_search_returns_dict():
    from orvima.media import music_search
    result = music_search("test song")
    assert isinstance(result, dict)


def test_music_play_returns_dict():
    from orvima.media import music_play
    result = music_play("nonexistent song")
    assert isinstance(result, dict)


def test_media_capabilities_and_worker_offload(monkeypatch) -> None:
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None,
    )

    class _Proc:
        returncode = 0
        stdout = "NVIDIA RTX 5070, 8192, 7000\n"

    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: _Proc())
    ok, gpu, total, free = media._probe_nvidia_smi()
    assert ok is True
    assert "5070" in gpu
    assert total == 8192
    assert free == 7000

    def _fake_urlopen(req_or_url, timeout=2.0):
        u = req_or_url if isinstance(req_or_url, str) else req_or_url.full_url
        if u.endswith("/health"):
            return _FakeMediaResp(b'{"ok": true}')
        if u.endswith("/capabilities"):
            return _FakeMediaResp(b'{"tier": "gpu_workstation", "gpu": "RTX 5070"}')
        if u.endswith("/generate"):
            return _FakeMediaResp(b'{"ok": true, "kind": "image", "path": "/tmp/out.png"}')
        raise AssertionError(f"unexpected url {u}")

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    monkeypatch.setattr(media, "nobody_there", lambda url: False)
    assert media._resolve_media_worker("http://127.0.0.1:8766") == "http://127.0.0.1:8766"
    caps = media.media_capabilities("http://127.0.0.1:8766")
    assert caps["ok"] is True
    assert caps["worker_url"] == "http://127.0.0.1:8766"

    gen = media.media_generate(
        "image", "neon skyline", worker_url="http://127.0.0.1:8766", prefer="offload"
    )
    assert gen["ok"] is True
    assert gen["routed_via"] == "http://127.0.0.1:8766"


def test_youtube_transcript_and_music_play_mocked(monkeypatch, tmp_path) -> None:
    import os
    from pathlib import Path

    def _fake_subproc(cmd, capture_output=False, text=False, timeout=60, encoding=None, errors=None):
        class _Res:
            returncode = 0
            stderr = ""
            stdout = ""

        r = _Res()
        if "--dump-json" in cmd and any(c.startswith("ytsearch") for c in cmd):
            r.stdout = '{"title":"Song","webpage_url":"https://yt","duration":120,"channel":"C"}\n'
            return r
        if "--dump-json" in cmd:
            r.stdout = '{"title":"Rick","duration":212,"subtitles":{"en":[{"ext":"vtt"}]}}'
            return r
        if "--write-sub" in cmd:
            out_flag = cmd[cmd.index("-o") + 1]
            sub_dir = Path(out_flag).parent
            (sub_dir / "vid.vtt").write_text(
                "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nNever gonna give you up\n",
                encoding="utf-8",
            )
            return r
        if "-x" in cmd:
            out_mp3 = Path(cmd[cmd.index("-o") + 1])
            out_mp3.write_bytes(b"ID3")
            r.stdout = f"{out_mp3}\n"  # yt-dlp prints where the song ended up
            return r
        return r

    monkeypatch.setattr(subprocess, "run", _fake_subproc)
    monkeypatch.setattr(media.shutil, "which", lambda name: name)  # yt-dlp need not be installed
    tr = media.youtube_transcript("https://youtube.com/watch?v=dQw4w9WgXcQ")
    assert tr["ok"] is True
    assert "Never gonna give you up" in tr["transcript"]

    ys = media.youtube_search("rick astley", limit=1)
    assert ys["ok"] is True
    assert ys["results"][0]["title"] == "Song"

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    if os.name == "nt":
        monkeypatch.setattr(os, "startfile", lambda _p: None, raising=False)
    else:
        monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_kw: None)
    mp = media.music_play("https://youtube.com/watch?v=dQw4w9WgXcQ")
    assert mp["ok"] is True and Path(mp["file"]).read_bytes() == b"ID3"
