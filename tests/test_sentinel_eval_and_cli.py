"""Unit tests for sentinel.eval_report, sentinel.classify, and sentinel.cli."""

from __future__ import annotations

import json

from orvima.sentinel import cli as sentinel_cli
from orvima.sentinel.embed import HashingEmbedder
from orvima.sentinel.eval_report import full_report
from orvima.sentinel.policy import ClassifierMode


def test_sentinel_eval_report_runs_full_matrix() -> None:
    report = full_report(HashingEmbedder(), classifier_mode=ClassifierMode.ADVISORY)
    assert report["dev_set"]["total"] > 10
    assert report["adversarial_set"]["total"] > 5
    assert "separability" in report
    assert "verdict" in report["separability"]


def test_sentinel_cli_commands_with_hashing_backend(capsys) -> None:
    assert sentinel_cli.main(["--backend", "hashing", "ask", "delete account", "--noul", "Is this risky?"]) == 0
    out1 = json.loads(capsys.readouterr().out)
    assert "value" in out1

    assert (
        sentinel_cli.main(
            [
                "--backend",
                "hashing",
                "choice",
                "pay now",
                "--option",
                "safe:reads only",
                "--option",
                "destructive:spends money",
            ]
        )
        == 0
    )
    out2 = json.loads(capsys.readouterr().out)
    assert out2["value"] in ("safe", "destructive")

    assert sentinel_cli.main(["--backend", "hashing", "score", "auth bypass", "--levels", "low,high"]) == 0
    out3 = json.loads(capsys.readouterr().out)
    assert out3["top"] in ("low", "high")

    rc = sentinel_cli.main(
        ["--backend", "hashing", "gate", "browse_click", "--args", '{"selector": "place your order"}']
    )
    assert rc == 10
    out4 = json.loads(capsys.readouterr().out)
    assert out4["needs_human"] is True

    assert sentinel_cli.main(["--backend", "hashing", "gate", "browse_click", "--args", "not-json"]) == 2
    assert sentinel_cli.main(["--backend", "hashing", "eval"]) == 0
    capsys.readouterr()
    assert sentinel_cli.main(["--backend", "hashing", "bench", "--rounds", "1"]) == 0
    capsys.readouterr()
    assert sentinel_cli.main(["--backend", "hashing", "doctor"]) == 0


def test_context_render_and_classifier_paths() -> None:
    from orvima.context import ContextBudget, render_transcript
    from orvima.sentinel.classify import Classifier
    from orvima.sentinel.types import Choice, Noul, Score

    clf = Classifier(HashingEmbedder())
    assert 0.0 <= clf.ask("delete everything", Noul("is destructive")).value <= 1.0
    assert clf.ask("read article", Choice(options=[("safe", "read"), ("risky", "delete")])).value in ("safe", "risky")
    assert 0.0 <= clf.ask("checkout", Score(labels=["low", "high"])).value <= 1.0

    history = [
        {"kind": "tool_result", "step": i, "tool": "browse_snapshot", "args": {}, "result": {"ok": True}}
        for i in range(1, 10)
    ]
    history.append({"kind": "error", "step": 10, "error": "boom"})
    rendered = render_transcript(history, budget=ContextBudget(detail_steps=2, max_chars=250))
    assert "error" in rendered


def test_cli_doctor_fix_and_main_subcommands(monkeypatch, capsys) -> None:
    import subprocess

    from orvima import cli, hud

    # Empty argv prints help cleanly
    assert cli.main([]) == 0

    # HUD subcommand delegates cleanly
    launched: list[str] = []
    monkeypatch.setattr(
        hud, "launch_desktop_hud", lambda base_url="http://127.0.0.1:8301", token=None: launched.append(base_url) or 0
    )
    assert cli.main(["hud", "--url", "http://127.0.0.1:9999"]) == 0
    assert launched == ["http://127.0.0.1:9999"]

    monkeypatch.setenv("ORVIMA_MODE", "demo")
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: None)
    assert cli.main(["jarvis", "--mode", "demo", "--port", "8399"]) == 0
    assert launched == ["http://127.0.0.1:9999", "http://127.0.0.1:8399"]

    # Doctor in demo mode with _doctor_fix branches exercised
    monkeypatch.setattr(cli, "_optional_module", lambda name: False)
    monkeypatch.setattr(cli, "_optional_tesseract", lambda: False)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(args=a[0], returncode=1),
    )
    monkeypatch.setattr("shutil.which", lambda name: "uv" if name == "uv" else None)
    cli._doctor_fix()
    monkeypatch.setenv("ORVIMA_MODE", "demo")
    monkeypatch.setenv("ORVIMA_BROWSER", "")
    assert cli.main(["--browser", "chrome", "doctor"]) in (0, 1)
    captured = capsys.readouterr()
    assert "--browser chrome has no effect in demo mode" in captured.err

