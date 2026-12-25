"""Tests for McpGuard (Sentinel + Trace + Live Viewport in MCP) and lean tool packs."""

from __future__ import annotations

import asyncio
from pathlib import Path

from orvima import mcp_server, trace
from orvima.agent import SessionStore
from orvima.mcp_guard import McpGuard


def test_mcp_guard_blocks_destructive_and_allows_safe(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ORVIMA_SENTINEL", "on")
    sess = SessionStore().create(mode="demo")
    try:
        guard = McpGuard(sess, trace_dir=tmp_path)
        server = mcp_server._server_class()("guarded")
        assert mcp_server.register_tools(server, sess, guard=guard) is True

        # Safe navigation + snapshot run and update cached URL/snapshot.
        nav = asyncio.run(server.call_tool("browse_navigate", {"url": "https://acme.dev"}))
        assert nav is not None
        snap = asyncio.run(server.call_tool("browse_snapshot", {}))
        assert snap is not None

        # Destructive click is held before execution and queued for approval.
        from orvima import tools

        res = guard.execute_browser(
            "browse_click",
            tools.tool_browse_click,
            sess.browser,
            selector="button:has-text('Delete everything')",
        )
        assert res["ok"] is False
        assert res["held"] is True
        assert res["approval_id"]
        assert res["trace_id"] == guard.trace_id
        assert len(guard.gate.pending(sess.id)) == 1

        # Verify the emitted trace passes hash-chain verification and records the hold.
        assert guard.trace_path is not None and guard.trace_path.exists()
        events = trace.read_trace(guard.trace_path)
        assert trace.verify_chain(events) == []
        report = trace.audit(events)
        assert report["prompts"] == 1
        assert report["ordering_violations"] == []
        assert report["ungated_effects"] == []
    finally:
        sess.close()


def test_parse_packs_core_reduces_registered_tools() -> None:
    assert mcp_server.parse_packs("core") == mcp_server.CORE_PACKS
    assert mcp_server.parse_packs("all") == mcp_server.ALL_PACKS
    assert mcp_server.parse_packs("browse,gate") == frozenset({"browse", "gate"})
    assert "browse" in mcp_server.CORE_PACKS
    assert "gate" in mcp_server.CORE_PACKS
    assert "router" in mcp_server.CORE_PACKS
    assert "compute" not in mcp_server.CORE_PACKS
    assert "whatsapp" not in mcp_server.CORE_PACKS


def test_mcp_guard_respects_sentinel_off(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ORVIMA_SENTINEL", "off")
    sess = SessionStore().create(mode="demo")
    try:
        guard = McpGuard(sess, trace_dir=tmp_path)
        from orvima import tools

        out = guard.execute_browser("browse_snapshot", tools.tool_browse_snapshot, sess.browser)
        assert out["ok"] is True
        assert guard.trace_path is not None
        events = trace.read_trace(guard.trace_path)
        assert trace.verify_chain(events) == []
    finally:
        sess.close()


def test_mcp_resources_and_prompts_return_valid_data() -> None:
    sess = SessionStore().create(mode="demo")
    try:
        server = mcp_server._server_class()("res-test")
        assert mcp_server.register_prompts(server) is True
        assert mcp_server.register_resources(server, sess) is True

        resources = asyncio.run(server.list_resources())
        uris = {str(r.uri) for r in resources}
        assert "orvima://current/snapshot" in uris
        assert "orvima://tabs/list" in uris

        for uri in (
            "orvima://current/snapshot",
            "orvima://current/screenshot",
            "orvima://tabs/list",
            "orvima://session/transcript",
        ):
            content = asyncio.run(server.read_resource(uri))
            assert content is not None

        prompts = asyncio.run(server.list_prompts())
        assert len(prompts) > 0
        rendered = asyncio.run(server.get_prompt(prompts[0].name, {}))
        assert rendered is not None
    finally:
        sess.close()


def test_mcp_server_serve_registers_all_and_runs_loop(monkeypatch) -> None:
    import contextlib

    server_cls = mcp_server._server_class()
    ran: list[str] = []

    async def fake_run(self, *args, **kwargs):
        ran.append(self.name)

    @contextlib.asynccontextmanager
    async def fake_stdio():
        yield (None, None)

    monkeypatch.setattr(server_cls, "run", fake_run, raising=False)
    monkeypatch.setattr(server_cls, "run_stdio_async", fake_run, raising=False)
    monkeypatch.setattr("mcp.server.stdio.stdio_server", fake_stdio, raising=False)

    assert mcp_server.run(name="test-orvima", demo=True, packs="all", gated=True, watch=False) == 0
    assert "test-orvima" in ran


def test_proxy_run_stdio_proxy_roundtrip(tmp_path: Path, monkeypatch) -> None:
    import io
    import json
    import threading

    from orvima import proxy

    monkeypatch.setenv("ORVIMA_SENTINEL", "off")
    downstream_replies = iter(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": "click"}]}}) + "\n",
            "",  # EOF on second call
        ]
    )

    class FakeStdin:
        def __init__(self):
            self.written: list[str] = []
            self.closed = False
            self.asked = threading.Event()

        def write(self, data: str) -> None:
            self.written.append(data)
            if '"id"' in data:
                self.asked.set()

        def flush(self) -> None:
            pass

        def close(self) -> None:
            self.closed = True

    class FakeStdout:
        def __init__(self, stdin: FakeStdin) -> None:
            self.stdin = stdin

        def readline(self) -> str:
            self.stdin.asked.wait(10)  # nobody answers before being asked
            return next(downstream_replies, "")

    class FakeProc:
        def __init__(self, *args, **kwargs):
            self.stdin = FakeStdin()
            self.stdout = FakeStdout(self.stdin)
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr("subprocess.Popen", FakeProc)
    fake_in = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "browse_snapshot"}})
        + "\n"
    )
    fake_out = io.StringIO()
    monkeypatch.setattr("sys.stdin", fake_in)
    monkeypatch.setattr("sys.stdout", fake_out)

    rc = proxy.run_stdio_proxy(["fake-mcp"], trace_dir=tmp_path)
    assert rc == 0
    lines = [json.loads(line) for line in fake_out.getvalue().splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["id"] == 1
    assert "downstream MCP server closed stdout" in lines[1]["error"]["message"]

