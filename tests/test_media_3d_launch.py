"""media_generate_3d must start Forma on Windows, where npm installs it as a .cmd file."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from orvima import media


def _run(monkeypatch, tmp_path, found):
    seen = {}

    def fake_run(cmd, **_kw):
        seen["cmd"] = cmd
        return SimpleNamespace(returncode=0, stdout='{"parts": {"p": {"watertight": true}}}', stderr="")

    monkeypatch.setattr(media, "media_capabilities", lambda worker_url="": {"host": {}, "worker_url": ""})
    monkeypatch.setattr(media.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(media.shutil, "which", lambda _name: found)
    monkeypatch.setattr(subprocess, "run", fake_run)
    return media.media_generate_3d("a box", forma_code="box(2,1,1)"), seen["cmd"]


def test_the_full_path_of_forma_is_used(monkeypatch, tmp_path):
    result, cmd = _run(monkeypatch, tmp_path, r"C:\npm\forma-3d.CMD")
    assert result["ok"] is True
    assert cmd[0] == r"C:\npm\forma-3d.CMD"


def test_a_missing_forma_keeps_its_plain_name(monkeypatch, tmp_path):
    _result, cmd = _run(monkeypatch, tmp_path, None)
    assert cmd[0] == "forma-3d"
