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
