"""McpGuard: route MCP tool calls through SentinelGate, TraceWriter, and live viewport.

Previously, `orvima mcp` bound `tools.TOOLS` directly to `LazyBrowser(sess)`,
meaning external MCP clients (Claude Desktop, Cursor, Copilot) bypassed the
Sentinel safety gate, hash-chained `orvima.trace/1` audit log, and live
dashboard viewport streaming that `AgentLoop` enforced.

This module closes that gap with one shared runtime wrapper.
"""

from __future__ import annotations

import inspect
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import __version__, api_access, front_window, sentinel_gate, trace


def _default_trace_dir() -> Path:
    env = os.environ.get("ORVIMA_TRACE_DIR", "").strip()
    if env:
        return Path(env)
    return Path.home() / ".orvima" / "traces"


def _build_gate(enabled: bool, page_url_fn: Callable[[], str], snapshot_fn: Callable[[], dict | None]):
    if not enabled:
        return sentinel_gate.SentinelGate(enabled=False)
    try:
        return sentinel_gate.make_gate(
            page_url=page_url_fn,
            snapshot=snapshot_fn,
            classifier_mode=os.environ.get("ORVIMA_CLASSIFIER_MODE", "advisory"),
        )
    except Exception as exc:
        # Fail-closed fallback without importing api.py (avoids circular import).
        from .api import _RefusingGate  # noqa: PLC0415

        return _RefusingGate(f"failed to build MCP gate ({type(exc).__name__}: {exc})")


def _call_args_dict(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    """Extract exposed arguments as a dict, omitting injected browser/session."""
    sig = inspect.signature(fn)
    params = [p for p in sig.parameters.values() if p.name not in ("browser", "session", "_args", "_kw")]
    bound: dict[str, Any] = {}
    for idx, p in enumerate(params):
        if idx < len(args):
            bound[p.name] = args[idx]
        elif p.name in kwargs:
            bound[p.name] = kwargs[p.name]
    return bound


class McpGuard:
    """Per-session Sentinel gate + hash-chained trace + live viewport emitter."""

    def __init__(
        self,
        session: Any,
        *,
        gate: Any | None = None,
        trace_dir: str | Path | None = None,
        enable_trace: bool | None = None,
    ) -> None:
        self.session = session
        self._lock = threading.Lock()
        self._step_seq = 0
        self._last_url = session.start_url or ""
        self._last_snapshot: dict | None = None
        #: The approval page's address, without its token, when `orvima mcp --watch` serves one.
        self.approval_page = ""
        #: Held desktop action -> (when it was first asked about, the window it was meant for).
        self._windows: dict[str, tuple[float, Any]] = {}

        if gate is not None:
            self.gate = gate
        else:
            sentinel_env = os.environ.get("ORVIMA_SENTINEL", "on").strip().lower()
            self.gate = _build_gate(
                enabled=(sentinel_env != "off"),
                page_url_fn=self._current_url,
                snapshot_fn=self._current_snapshot,
            )

        if enable_trace is None:
            enable_trace = os.environ.get("ORVIMA_MCP_TRACE", "on").strip().lower() != "off"

        self.trace_writer: trace.TraceWriter | None = None
        if enable_trace:
            tdir = Path(trace_dir) if trace_dir is not None else _default_trace_dir()
            try:
                self.trace_writer = trace.TraceWriter(tdir)
                self.trace_writer.emit(
                    "run.start",
                    {
                        "goal": "mcp_session",
                        "mode": "freeform",
                        "versions": {"orvima": __version__},
                        "policy_hash": "mcp-runtime",
                        "client": "mcp",
                    },
                )
            except Exception:
                self.trace_writer = None

    @property
    def trace_id(self) -> str | None:
        return self.trace_writer.trace_id if self.trace_writer is not None else None

    @property
    def trace_path(self) -> Path | None:
        return self.trace_writer.path if self.trace_writer is not None else None

    def _current_url(self) -> str:
        return self._last_url

    def _current_snapshot(self) -> dict | None:
        return self._last_snapshot

    def _emit_trace(self, etype: str, data: dict[str, Any], span: str | None = None) -> None:
        if self.trace_writer is None:
            return
        self.trace_writer.emit(etype, data, span=span)

    def execute_tool(self, tool_name: str, fn: Callable[..., dict[str, Any]], *args: Any) -> dict[str, Any]:
        """Run a tool that has no browser (PC, phone, mail, chat) through the same gate."""

        def _without_browser(_browser: Any, *a: Any) -> dict[str, Any]:
            return fn(*a)

        _without_browser.__signature__ = inspect.signature(fn)  # type: ignore[attr-defined]
        return self.execute_browser(tool_name, _without_browser, None, *args)

    def execute_browser(
        self,
        tool_name: str,
        fn: Callable[..., dict[str, Any]],
        browser: Any,
        *args: Any,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Run a browser tool through SentinelGate, TraceWriter, and Session viewport."""
        call_args = _call_args_dict(fn, args, kwargs)
        with self._lock:
            self._step_seq += 1
            span = f"s{self._step_seq:04d}"

        redacted = trace.redact_args(tool_name, call_args)
        self._emit_trace(
            "step.proposed",
            {"tool": tool_name, "args": redacted, "source": "client"},
            span=span,
        )

        # Evaluate gate before any browser interaction.
        if getattr(self.gate, "enabled", True):
            call_args = sentinel_gate.with_label(browser, tool_name, call_args)
        res = self.gate.check(tool_name, call_args, session_id=self.session.id)
        decision_level = (
            "allow"
            if res.allowed
            else ("needs_human" if (not res.degraded and res.risk != "destructive") else "refuse")
        )
        signal_kind = "deterministic" if res.degraded else "advisory"
        self._emit_trace(
            "gate.decision",
            {
                "decision": decision_level,
                "signals": [
                    {
                        "signal": "sentinel_gate",
                        "kind": signal_kind,
                        "level": decision_level,
                        "why": res.reason,
                    }
                ],
                "mode": "degraded" if res.degraded else ("off" if not getattr(self.gate, "enabled", True) else "on"),
            },
            span=span,
        )

        aimed = ""
        this_pc = call_args.get("peer_id", "local") in ("", "local", "local:desktop")
        if this_pc and tool_name in front_window.AIMED_TOOLS:
            aimed = f"{tool_name} {sorted(call_args.items(), key=str)}"
        if aimed and res.allowed and (aimed in self._windows or res.risk == "remembered"):
            # "remembered" is a human's yes. Without a window on record it has nowhere safe to go.
            _since, window = self._windows.pop(aimed, (0.0, None))
            if not front_window.go_back_to(window):
                return {"ok": False, "error": front_window.LOST, "trace_id": self.trace_id}

        if not res.allowed:
            approval_id = None
            if aimed:
                # Asked again while waiting, the approval page may already be in front.
                noted, now = self._windows.get(aimed), time.monotonic()
                if noted is None or now - noted[0] > float(getattr(self.gate, "approval_ttl", 300) or 300):
                    self._windows[aimed] = (now, front_window.front_window())
            if hasattr(self.gate, "request_approval"):
                approval_id = self.gate.request_approval(
                    self.session.id, tool_name, call_args, res, self._last_snapshot
                )
            self._emit_trace(
                "approval.requested",
                {
                    "risk": str(res.risk),
                    "reason": str(res.reason),
                    "page_url": trace.sanitize_url(self._last_url or "about:blank"),
                    "ttl_s": int(getattr(self.gate, "approval_ttl", 300)),
                },
                span=span,
            )
            self.session.log(
                "gate_hold",
                tool=tool_name,
                risk=res.risk,
                reason=res.reason,
                approval_id=approval_id,
                degraded=res.degraded,
            )
            self.session.bus.emit(
                {
                    "type": "approval_required",
                    "request_id": approval_id,
                    "tool": tool_name,
                    "args": redacted,
                    "risk": res.risk,
                    "reason": res.reason,
                }
            )
            return {
                "ok": False,
                "held": True,
                "approval_id": approval_id,
                "risk": res.risk,
                "reason": res.reason,
                "degraded": res.degraded,
                "trace_id": self.trace_id,
                "hint": (
                    f"Action held by SentinelGate. Ask the user to approve it on Orvima's approval page at "
                    f"{self.approval_page} (they need the link Orvima printed when it started, or their own API "
                    f"token), then call the same tool again."
                    if self.approval_page
                    else "Action held by SentinelGate. Nobody can approve it yet: ask the user to start this server as "
                    "`orvima mcp --watch`, which gives them an approval page, then call the same tool again."
                ),
            }

        if aimed and front_window.approval_page_in_front():
            return {"ok": False, "error": api_access.APPROVAL_PAGE_REFUSED, "trace_id": self.trace_id}

        nav_before = self._last_url or None
        t0 = time.monotonic()
        result = api_access.without_token(fn(browser, *args, **kwargs))
        duration_ms = int((time.monotonic() - t0) * 1000)

        if isinstance(result, dict):
            if isinstance(result.get("url"), str) and result["url"]:
                self._last_url = result["url"]
            if "items" in result:
                self._last_snapshot = result

        nav_after = self._last_url or None
        effect = trace.classify_effect(
            requests=[],
            nav_before=nav_before,
            nav_after=nav_after,
            capture_ok=True,
        )
        self._emit_trace("effect.observed", effect, span=span)

        ok = bool(result.get("ok", True)) if isinstance(result, dict) else True
        verified = bool(result.get("verified", ok)) if isinstance(result, dict) else ok
        self._emit_trace(
            "step.result",
            {"ok": ok, "verified": verified, "duration_ms": duration_ms},
            span=span,
        )
        self.session.log("tool", tool=tool_name, ok=ok, verified=verified, duration_ms=duration_ms)
        self.session.maybe_frame(force=False)
        return result
