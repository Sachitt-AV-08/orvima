"""Device actions waiting for a human, and how to carry on once one answers.

A desktop or phone run is a single request, so a held action used to end it:
the caller was told "held" and had no way to say yes. The run now leaves its
continuation here. Approving executes exactly the held action, once, and the
run continues from there.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

TTL_SECONDS = 300.0


@dataclass
class HeldAction:
    tool: str
    args: dict[str, Any]
    risk: str
    reason: str
    resume: Callable[[], dict[str, Any]]
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created: float = field(default_factory=time.time)

    def to_public(self) -> dict[str, Any]:
        return {
            "approval_id": self.id,
            "tool": self.tool,
            "args": self.args,
            "risk": self.risk,
            "reason": self.reason,
            "created": self.created,
            "expires_at": self.created + TTL_SECONDS,
        }


_LOCK = threading.Lock()
_HELD: dict[str, HeldAction] = {}


def _drop_expired_locked() -> None:
    cutoff = time.time() - TTL_SECONDS
    for key in [k for k, h in _HELD.items() if h.created < cutoff]:
        del _HELD[key]


def hold(tool: str, args: dict[str, Any], verdict: Any, resume: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Queue an action; returns the fields a blocked run reports."""
    held = HeldAction(
        tool=tool,
        args=dict(args),
        risk=str(getattr(verdict, "risk", "high")),
        reason=str(getattr(verdict, "reason", "blocked by SentinelGate")),
        resume=resume,
    )
    with _LOCK:
        _drop_expired_locked()
        _HELD[held.id] = held
    return {"ok": False, "blocked_by_sentinel": True, **held.to_public()}


def pending() -> list[dict[str, Any]]:
    with _LOCK:
        _drop_expired_locked()
        return [h.to_public() for h in _HELD.values()]


def answer(approval_id: str, approved: bool) -> dict[str, Any] | None:
    """Answer a held action. None if it is unknown, already answered or expired."""
    with _LOCK:
        _drop_expired_locked()
        held = _HELD.pop(approval_id, None)
    if held is None:
        return None
    if not approved:
        return {"ok": False, "denied": True, "tool": held.tool, "error": "Denied. Nothing was done.", "steps": 0}
    return held.resume()
