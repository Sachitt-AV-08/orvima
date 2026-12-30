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
import queue
import shutil
import subprocess
import sys
import threading
import time
import uuid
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
        #: The approval page's address, without its token, when `orvima proxy --watch` serves one.
        self.approval_page = ""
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
            if self.approval_page:
                self.gate.request_approval(self.session_id, tool_name, args, res)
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
                    "hint": (
                        f"Orvima held this and nothing was done. Ask the user to approve it at {self.approval_page} "
                        "(they need the link Orvima printed when it started), then make the same call again."
                        if self.approval_page
                        else "Orvima held this and nothing was done. Nobody can approve it yet: ask the user to start "
                        "it as `orvima proxy --watch -- ...`, which gives them an approval page."
                    ),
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


def _serve_approvals(bridge: ProxyBridge, port: int) -> None:
    from .agent import Session  # noqa: PLC0415
    from .mcp_server import _start_watch_dashboard  # noqa: PLC0415

    sess = Session(id=uuid.uuid4().hex, mode="real", browser=None)
    bridge.session_id = sess.id
    _start_watch_dashboard(sess, bridge, port=port)  # type: ignore[arg-type]


def run_stdio_proxy(
    command: Sequence[str], *, trace_dir: str | Path | None = None, watch: bool = False, watch_port: int = 8301
) -> int:
    """Spawn `command` as a downstream stdio MCP server and proxy JSON-RPC lines."""
    if not command:
        raise ValueError("proxy requires a downstream command, e.g.: orvima proxy -- npx @playwright/mcp")

    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):  # Windows otherwise reads and writes its own code page
            stream.reconfigure(encoding="utf-8")
    try:
        # npx and its like are .cmd files on Windows, which only start by their full path.
        proc = subprocess.Popen(
            [shutil.which(command[0]) or command[0], *command[1:]],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except FileNotFoundError:
        raise RuntimeError(f"there is no program {command[0]!r} here. Install it, or check the name") from None
    assert proc.stdin is not None and proc.stdout is not None
    bridge = ProxyBridge(trace_dir=trace_dir)
    if watch:
        _serve_approvals(bridge, watch_port)

    asking, telling = threading.Lock(), threading.Lock()
    waiting: dict[Any, queue.Queue] = {}
    ended = threading.Event()

    def _to_host(msg: Any) -> None:
        with telling:
            sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
            sys.stdout.flush()

    def _listen() -> None:
        """Answers go to whoever asked. The rest, such as progress and questions of the server's own, to the host."""
        for line in iter(proc.stdout.readline, ""):
            try:
                msg = json.loads(line)
            except ValueError:
                continue  # some servers print a greeting there
            if not isinstance(msg, (dict, list)):
                continue
            asked = waiting.get(str(msg.get("id"))) if isinstance(msg, dict) and "method" not in msg else None
            if asked is not None:
                asked.put(msg)
            else:
                _to_host(msg)
        ended.set()
        for asked in list(waiting.values()):
            asked.put(None)

    def _forward(msg: dict[str, Any]) -> dict[str, Any] | None:
        wants_answer = msg.get("id") is not None and "method" in msg
        answer: queue.Queue = queue.Queue()
        if wants_answer:
            waiting[str(msg["id"])] = answer
        try:
            with asking:
                proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                proc.stdin.flush()
            if ended.is_set():
                answer.put(None)
        except (OSError, ValueError):
            answer.put(None)
        if not wants_answer:
            return None
        reply = answer.get()
        waiting.pop(str(msg["id"]), None)
        return reply or {
            "jsonrpc": "2.0",
            "id": msg["id"],
            "error": {"code": -32000, "message": "downstream MCP server closed stdout"},
        }

    requests: queue.Queue = queue.Queue()

    def _work() -> None:
        """Requests in turn, beside the reading: a tool may have its server ask the host something and wait for it."""
        while (msg := requests.get()) is not None:
            try:
                reply = bridge.handle_message(msg, _forward)
            except Exception as exc:  # noqa: BLE001 - one odd request must not end the others
                reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": f"not sent: {exc}"}}
            if reply is not None:
                _to_host(reply)

    threading.Thread(target=_listen, daemon=True).start()
    worker = threading.Thread(target=_work, daemon=True)
    worker.start()
    try:
        for raw in sys.stdin:
            if not raw.strip():
                continue
            try:
                told = json.loads(raw)
            except ValueError:
                _to_host({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "that was not JSON"}})
                continue
            for msg in told if isinstance(told, list) else [told]:
                if not isinstance(msg, dict):
                    continue
                if "method" in msg and msg.get("id") is not None:
                    requests.put(msg)
                else:
                    bridge.handle_message(msg, _forward)
    finally:
        requests.put(None)
        worker.join(30)  # what was already asked for
        bridge.close("done")
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    return int(proc.returncode or 0)
