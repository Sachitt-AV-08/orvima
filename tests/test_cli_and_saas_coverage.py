"""Unit tests for cli, saas_api, mail, router, and call_router."""

from __future__ import annotations

import json
from pathlib import Path

from _shim_tc import TestClient

from orvima import call_router, cli, mail, router, saas_api


def test_cli_helpers_and_commands(monkeypatch, tmp_path: Path, capsys) -> None:
    assert cli.is_loopback("127.0.0.1") is True
    assert cli.is_loopback("localhost") is True
    assert cli.is_loopback("0.0.0.0") is False
    assert cli.is_loopback("") is False
    assert cli.check_bind("127.0.0.1") is None
    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)
    assert cli.check_bind("0.0.0.0") is not None

    assert cli.main(["demo"]) == 0
    assert "offline tour" in capsys.readouterr().out

    out_bench = tmp_path / "bench.json"
    assert cli.main(["bench", "--json", "--out", str(out_bench)]) == 0
    assert out_bench.exists()
    capsys.readouterr()

    monkeypatch.setenv("ORVIMA_SENTINEL", "off")
    assert cli.main(["run", "send a message to Acme support", "--mode", "demo"]) == 0
    capsys.readouterr()

    assert cli.main(["doctor"]) in (0, 1)


def test_saas_api_endpoints_and_validation() -> None:
    client = TestClient(saas_api.app)
    h = client.get("/health")
    assert h.status_code == 200 and h.json()["ok"] is True

    lst = client.get("/api/sessions")
    assert lst.status_code == 200 and "sessions" in lst.json()

    missing = client.get("/api/sessions/doesnotexist")
    assert missing.status_code == 404

    deleted = client.delete("/api/sessions/doesnotexist")
    assert deleted.status_code == 404


def test_mail_and_routers_missing_config(tmp_path: Path, monkeypatch) -> None:
    for var in ("ORVIMA_SMTP_USER", "ORVIMA_SMTP_PASS", "ORVIMA_IMAP_USER", "ORVIMA_IMAP_PASS"):
        monkeypatch.delenv(var, raising=False)

    send_res = mail.mail_send("a@b.com", "hi", "body")
    assert send_res["ok"] is False
    read_res = mail.mail_read()
    assert read_res["ok"] is False

    # Router & Call router with a temporary recipe directory
    rec = {
        "name": "ping_recipe",
        "triggers": ["ping server"],
        "description": "Ping test",
        "steps": [{"id": "s1", "tool": "browse_navigate", "args": {"url": "https://acme.dev"}, "gated": False}],
    }
    (tmp_path / "ping.json").write_text(json.dumps(rec), encoding="utf-8")

    listed = router.goal_list_recipes(str(tmp_path))
    assert listed["count"] == 1
    routed = router.goal_route("please ping server now", str(tmp_path))
    assert routed["ok"] is True and routed["recipe"] == "ping_recipe"
    refused = router.goal_route("unrelated request", str(tmp_path))
    assert refused["ok"] is False and refused["refused"] is True

    clisted = call_router.list_call_recipes(str(tmp_path))
    assert clisted["count"] == 1
    crouted = call_router.route_call_intent("please ping server", str(tmp_path))
    assert crouted["ok"] is True
    crefused = call_router.route_call_intent("book hotel", str(tmp_path))
    assert crefused["ok"] is False and crefused["refused"] is True
