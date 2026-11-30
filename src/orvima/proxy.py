"""Universal MCP safety firewall proxy (`orvima proxy -- <cmd>`).

Sits between any MCP host (Claude Desktop, Cursor, Copilot, Antigravity) and
any downstream stdio MCP server (e.g. `@playwright/mcp`, `mcp-server-fetch`,
filesystem, or custom servers). Every `tools/call` request is inspected by
Orvima's fail-closed SentinelGate and recorded to a tamper-evident
`orvima.trace/1` JSONL log before it reaches the downstream process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from . import __version__, sentinel_gate, trace


def _default_trace_dir() -> Path:
    env = os.environ.get("ORVIMA_TRACE_DIR", "").strip()
    if env:
        return Path(env)
    return Path.home() / ".orvima" / "traces"


def _tool_error_response(req_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "result": {
            "isError": True,
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        },
    }


class ProxyBridge:
    """Stateless-host JSON-RPC 2.0 firewall around any MCP `tools/call` stream."""

    def __init__(
        self,
        *,
        gate: Any | None = None,
        trace_dir: str | Path | None = None,
        enable_trace: bool = True,
        session_id: str = "proxy",
    ) -> None:
        self.session_id = session_id
        self._lock = threading.Lock()
        self._seq = 0
        if gate is not None:
            self.gate = gate
        else:
            sentinel_env = os.environ.get("ORVIMA_SENTINEL", "on").strip().lower()
            if sentinel_env == "off":
                self.gate = sentinel_gate.SentinelGate(enabled=False)
            else:
                self.gate = sentinel_gate.make_gate(
                    classifier_mode=os.environ.get("ORVIMA_CLASSIFIER_MODE", "advisory"),
                )

        self.trace_writer: trace.TraceWriter | None = None
        if enable_trace:
            tdir = Path(trace_dir) if trace_dir is not None else _default_trace_dir()
            self.trace_writer = trace.TraceWriter(tdir)
            self.trace_writer.emit(
                "run.start",
                {
                    "goal": "mcp_proxy",
                    "mode": "freeform",
                    "versions": {"orvima": __version__},
                    "policy_hash": "proxy-runtime",
                    "client": "proxy",
                },
            )

    @property
    def trace_path(self) -> Path | None:
        return self.trace_writer.path if self.trace_writer is not None else None

    def _emit(self, etype: str, data: dict[str, Any], span: str | None = None) -> None:
        if self.trace_writer is not None:
            self.trace_writer.emit(etype, data, span=span)

    def handle_message(
        self,
        message: dict[str, Any],
        forward: Callable[[dict[str, Any]], dict[str, Any] | None],
    ) -> dict[str, Any] | None:
        """Inspect one JSON-RPC message; forward or refuse based on SentinelGate."""
        method = message.get("method")
        if method != "tools/call":
            return forward(message)

        req_id = message.get("id")
        params = message.get("params") or {}
        tool_name = str(params.get("name") or "")
        args = dict(params.get("arguments") or {})

        with self._lock:
            self._seq += 1
            span = f"p{self._seq:04d}"

        redacted = trace.redact_args(tool_name, args)
        self._emit(
            "step.proposed",
            {"tool": tool_name, "args": redacted, "source": "client"},
            span=span,
        )

        res = self.gate.check(tool_name, args, session_id=self.session_id)
        decision = (
            "allow"
            if res.allowed
            else ("needs_human" if (not res.degraded and res.risk != "destructive") else "refuse")
        )
        self._emit(
            "gate.decision",
            {
                "decision": decision,
                "signals": [
                    {
                        "signal": "sentinel_gate",
                        "kind": "deterministic" if res.degraded else "advisory",
                        "level": decision,
                        "why": res.reason,
                    }
                ],
                "mode": "degraded" if res.degraded else ("off" if not getattr(self.gate, "enabled", True) else "on"),
            },
            span=span,
        )

        if not res.allowed:
            self._emit(
                "approval.requested",
                {
                    "risk": str(res.risk),
                    "reason": str(res.reason),
                    "page_url": "mcp://proxy",
                    "ttl_s": int(getattr(self.gate, "approval_ttl", 300)),
                },
                span=span,
            )
            if req_id is None:
                return None
            return _tool_error_response(
                req_id,
                {
                    "ok": False,
                    "held": True,
                    "tool": tool_name,
                    "risk": res.risk,
                    "reason": res.reason,
                    "degraded": res.degraded,
                    "trace_id": self.trace_writer.trace_id if self.trace_writer else None,
                },
            )

        t0 = time.monotonic()
        response = forward(message)
        duration_ms = int((time.monotonic() - t0) * 1000)

        is_error = bool((response or {}).get("error")) or bool(
            ((response or {}).get("result") or {}).get("isError")
        )
        self._emit(
            "effect.observed",
            trace.classify_effect([], None, None, capture_ok=True),
            span=span,
        )
        self._emit(
            "step.result",
            {"ok": not is_error, "verified": not is_error, "duration_ms": duration_ms},
            span=span,
        )
        return response

    def close(self, outcome: str = "done") -> None:
        if self.trace_writer is not None:
            self._emit("run.end", {"outcome": outcome, "steps": self._seq})


def run_stdio_proxy(command: Sequence[str], *, trace_dir: str | Path | None = None) -> int:
    """Spawn `command` as a downstream stdio MCP server and proxy JSON-RPC lines."""
    if not command:
        raise ValueError("proxy requires a downstream command, e.g.: orvima proxy -- npx @playwright/mcp")

    proc = subprocess.Popen(
        list(command),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=sys.stderr,
        text=True,
        encoding="utf-8",
        bufsize=1,
    )
    assert proc.stdin is not None and proc.stdout is not None
    bridge = ProxyBridge(trace_dir=trace_dir)

    def _forward(msg: dict[str, Any]) -> dict[str, Any] | None:
        proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        if "id" not in msg or msg["id"] is None:
            return None
        while True:
            line = proc.stdout.readline()
            if not line:
                return {
                    "jsonrpc": "2.0",
                    "id": msg["id"],
                    "error": {"code": -32000, "message": "downstream MCP server closed stdout"},
                }
            line = line.strip()
            if not line:
                continue
            return json.loads(line)

    try:
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            msg = json.loads(raw)
            reply = bridge.handle_message(msg, _forward)
            if reply is not None:
                sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    finally:
        bridge.close("done")
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.wait(timeout=5)
    return int(proc.returncode or 0)
