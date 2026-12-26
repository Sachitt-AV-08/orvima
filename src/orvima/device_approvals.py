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

from . import work_record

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
    #: Set when the run is waiting for the answer and will carry on by itself.
    answered: threading.Event | None = None
    #: The answer, from the moment it is given. The event follows once it is written down, however long that takes.
    approved: bool | None = None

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
    work_record.asked(held.id, tool, held.args)
    return {"ok": False, "blocked_by_sentinel": True, **held.to_public()}


def pending() -> list[dict[str, Any]]:
    with _LOCK:
        _drop_expired_locked()
        return [h.to_public() for h in _HELD.values()]


def answer(approval_id: str, approved: bool, *, by_owner: bool = True) -> dict[str, Any] | None:
    """Answer a held action. None if it is unknown, already answered or expired.

    `by_owner` is False when the run dropped the question itself.
    """
    with _LOCK:
        _drop_expired_locked()
        held = _HELD.pop(approval_id, None)
        if held is not None:
            held.approved = approved
    if held is None:
        return None
    try:
        if by_owner:
            work_record.answered(approval_id, approved)
    finally:
        if held.answered is not None:
            held.answered.set()
    if held.answered is not None:
        return {"ok": True, "approved": approved, "tool": held.tool, "continues": True}
    if not approved:
        return {"ok": False, "denied": True, "tool": held.tool, "error": "Denied. Nothing was done.", "steps": 0}
    return held.resume()


def will_wait(approval_id: str) -> HeldAction | None:
    """Say that this run waits for the answer itself. Called before the question is shown, so a quick yes counts."""
    with _LOCK:
        held = _HELD.get(approval_id)
        if held is not None and held.answered is None:
            held.answered = threading.Event()
        return held


def wait(
    approval_id: str,
    stopped: Callable[[], bool] = lambda: False,
    answered: Callable[[bool | None], None] | None = None,
    held: HeldAction | None = None,
) -> dict[str, Any]:
    """Wait for a human's answer, then carry the run on in the calling thread.

    Whoever answers gets a reply at once instead of waiting for the whole run.
    `answered` is told the answer before the run goes on, or None if there was none.
    `held` is what will_wait() gave, for a question that may have been answered already.
    """
    held, ended = _wait_for_answer(approval_id, stopped, held or will_wait(approval_id))
    if answered is not None:
        answered(None if ended else held.approved)
    if ended:
        return ended
    if not held.approved:
        return {"ok": False, "denied": True, "tool": held.tool, "error": "Denied. Nothing was done."}
    return held.resume()


def _wait_for_answer(
    approval_id: str, stopped: Callable[[], bool], held: HeldAction | None
) -> tuple[Any, dict[str, Any] | None]:
    """(the held action, None) once a human has answered, else (it, what to report instead)."""
    if held is None or held.answered is None:
        return None, {"ok": False, "denied": True, "error": "The approval expired. Nothing was done."}
    while not held.answered.wait(0.1):
        with _LOCK:
            _drop_expired_locked()
            # Answered, and only being written down still, is not gone.
            gone = approval_id not in _HELD and held.approved is None
            if stopped():
                _HELD.pop(approval_id, None)
        if stopped():
            return held, {"ok": False, "cancelled": True, "error": "Cancelled. Nothing was done."}
        if gone:
            return held, {"ok": False, "denied": True, "error": "Nobody answered in time. Nothing was done."}
    return held, None
