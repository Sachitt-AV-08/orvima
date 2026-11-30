"""Tests for `orvima proxy`, `orvima trace view/audit`, and `orvima learn`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from orvima import cli, trace
from orvima.errands.recipes import load_json
from orvima.flight_recorder import write_flight_recorder
from orvima.learner import compile_trace_to_recipe, save_learned_recipe
from orvima.proxy import ProxyBridge


def test_proxy_bridge_forwards_safe_and_blocks_destructive(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ORVIMA_SENTINEL", "on")
    bridge = ProxyBridge(trace_dir=tmp_path)
    forwarded: list[dict] = []

    def fake_forward(msg: dict) -> dict:
        forwarded.append(msg)
        return {"jsonrpc": "2.0", "id": msg.get("id"), "result": {"content": [{"type": "text", "text": "ok"}]}}

    # Non-tools/call passes straight through.
    listed = bridge.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, fake_forward)
    assert listed is not None and listed["id"] == 1
    assert len(forwarded) == 1

    # Safe tool call passes gate and reaches downstream.
    safe_reply = bridge.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "browse_snapshot", "arguments": {}},
        },
        fake_forward,
    )
    assert safe_reply is not None and not safe_reply["result"].get("isError")
    assert len(forwarded) == 2

    # Destructive tool call is held and NEVER forwarded to downstream.
    held_reply = bridge.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "browse_click",
                "arguments": {"selector": "button:has-text('Delete everything')"},
            },
        },
        fake_forward,
    )
    assert len(forwarded) == 2
    assert held_reply is not None
    assert held_reply["result"]["isError"] is True
    payload = json.loads(held_reply["result"]["content"][0]["text"])
    assert payload["held"] is True

    bridge.close("done")
    assert bridge.trace_path is not None
    events = trace.read_trace(bridge.trace_path)
    assert trace.verify_chain(events) == []


def test_flight_recorder_and_learner_roundtrip(tmp_path: Path) -> None:
    tw = trace.TraceWriter(tmp_path)
    tw.emit(
        "run.start",
        {
            "goal": "open example and extract title",
            "mode": "freeform",
            "versions": {"orvima": "0.3.0"},
            "policy_hash": "p",
        },
    )
    allow_sig = {"signal": "g", "kind": "advisory", "level": "allow", "why": "read"}
    tw.emit(
        "step.proposed",
        {"tool": "browse_navigate", "args": {"url": "https://acme.dev/products"}, "source": "client"},
        span="s1",
    )
    tw.emit("gate.decision", {"decision": "allow", "signals": [allow_sig], "mode": "on"}, span="s1")
    tw.emit(
        "effect.observed",
        trace.classify_effect([], "about:blank", "https://acme.dev/products"),
        span="s1",
    )
    tw.emit("step.result", {"ok": True, "verified": True, "duration_ms": 12}, span="s1")

    tw.emit(
        "step.proposed",
        {"tool": "browse_extract", "args": {"selector": "</script><img onerror=alert(1)>"}, "source": "client"},
        span="s2",
    )
    tw.emit("gate.decision", {"decision": "allow", "signals": [allow_sig], "mode": "on"}, span="s2")
    tw.emit(
        "effect.observed",
        trace.classify_effect([], "https://acme.dev/products", "https://acme.dev/products"),
        span="s2",
    )
    tw.emit("step.result", {"ok": True, "verified": True, "duration_ms": 5}, span="s2")
    tw.emit("run.end", {"outcome": "done", "steps": 2})

    # Flight recorder writes self-contained XSS-safe HTML.
    html_path = write_flight_recorder(tw.path)
    html = html_path.read_text(encoding="utf-8")
    assert "CHAIN & INVARIANTS VERIFIED" in html
    assert "</script><img" not in html  # `</` escaped inside JSON script tag

    # Learner compiles trace into a valid Errand recipe JSON loadable by errands.
    recipe_dict = compile_trace_to_recipe(
        trace.read_trace(tw.path),
        name="Open Acme Products",
        triggers=["acme products"],
    )
    assert recipe_dict["name"] == "open_acme_products"
    assert recipe_dict["steps"][0]["expect"] == ["acme.dev"]

    recipe_path = save_learned_recipe(
        tw.path,
        name="Open Acme Products",
        out_path=tmp_path / "open_acme_products.json",
        triggers=["acme products"],
    )
    loaded = load_json(recipe_path)
    assert loaded.name == "open_acme_products"
    assert len(loaded.steps) == 2

    # CLI commands `trace audit`, `trace view`, and `learn` exit 0 cleanly.
    assert cli.main(["trace", "audit", str(tw.path)]) == 0
    assert cli.main(["trace", "view", str(tw.path), "--out", str(tmp_path / "cli_view.html")]) == 0
    assert (tmp_path / "cli_view.html").exists()
    assert cli.main(["learn", str(tw.path), "--name", "cli_recipe", "--out", str(tmp_path / "cli_recipe.json")]) == 0
    assert (tmp_path / "cli_recipe.json").exists()


def test_stdio_proxy_end_to_end_with_mock_server(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ORVIMA_SENTINEL", "on")
    monkeypatch.setenv("ORVIMA_TRACE_DIR", str(tmp_path))

    mock_server = tmp_path / "mock_mcp.py"
    mock_server.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    resp = {'jsonrpc': '2.0', 'id': msg.get('id'), 'result': {'echo': msg.get('method')}}\n"
        "    sys.stdout.write(json.dumps(resp) + '\\n')\n"
        "    sys.stdout.flush()\n",
        encoding="utf-8",
    )

    stdin_lines = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
            json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "browse_snapshot", "arguments": {}},
            }),
            json.dumps({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "browse_click",
                    "arguments": {"selector": "button:has-text('Delete everything')"},
                },
            }),
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "orvima.cli", "proxy", "--", sys.executable, str(mock_server)],
        input=stdin_lines,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(replies) == 3
    assert replies[0]["result"]["echo"] == "tools/list"
    assert replies[1]["result"]["echo"] == "tools/call"
    assert replies[2]["result"]["isError"] is True
    traces = list(tmp_path.glob("*.jsonl"))
    assert len(traces) == 1
    assert trace.verify_chain(trace.read_trace(traces[0])) == []


def test_learner_rejects_tampered_trace(tmp_path: Path) -> None:
    tw = trace.TraceWriter(tmp_path)
    tw.emit("run.start", {"goal": "g", "mode": "freeform", "versions": {}, "policy_hash": "p"})
    events = trace.read_trace(tw.path)
    events[0]["data"]["goal"] = "tampered"
    with pytest.raises(ValueError, match="tampered"):
        compile_trace_to_recipe(events, name="bad")
