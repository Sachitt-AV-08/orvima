"""Runs a browser session's job on the one engine, with the session's own approvals, pause, stop and log.

Off unless ORVIMA_ENGINE is "one". The old loop stays until this one has proved itself.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from .browser_hands import BrowserHands
from .contract import Step
from .core import Engine
from .routes import Routes


def wanted() -> bool:
    return os.environ.get("ORVIMA_ENGINE", "").strip().lower() == "one"


class _Brain:
    """The loop's planner, told what it was always told: the goal with what the caller adds to it."""

    def __init__(self, planner: Any, asked: str) -> None:
        self._planner, self._asked = planner, asked

    def decide(self, _goal: str, history: list[dict[str, Any]]) -> dict[str, Any]:
        # Planners that do not read a page count the rows to know how far they are, and the first look is no step.
        rows = history if getattr(self._planner, "wants_page", False) else history[1:]
        return self._planner.decide(self._asked, rows)


class _Gate:
    """The loop's gate, with every answer in the log. No gate means unattended, as in the old loop."""

    def __init__(self, loop: Any) -> None:
        self._loop, self.step = loop, 0

    def check(self, tool: str, args: Mapping[str, Any], **options: Any) -> Any:
        self.step += 1
        if self._loop.gate is None:
            return SimpleNamespace(allowed=True, risk="unknown", reason="")
        result = self._loop.gate.check(tool, args, **options)
        said = {"step": self.step, "tool": tool, **result.as_log()}
        self._loop.session.log("gate", **said)
        self._loop.session.bus.emit({"type": "gate", **said})
        return result


class _Owner:
    def __init__(self, loop: Any, gate: _Gate) -> None:
        self._loop, self._gate = loop, gate

    def stopped(self) -> bool:
        session = self._loop.session
        while not session._paused.wait(0.25):
            if session.status == "cancelled":
                break
        return session.status == "cancelled"

    def allow(self, step: Step, judged: Mapping[str, Any], verdict: Any) -> bool:
        return self._loop._ask_person(self._gate.step, step.tool, dict(step.args), dict(judged), verdict)

    def did(self, entry: Mapping[str, Any]) -> None:
        loop = self._loop
        loop.attempts += 1
        told = {"step": self._gate.step, "tool": entry["tool"]}
        loop.session.log("tool_call", attempt=loop.attempts, args=dict(entry["args"]), **told)
        loop.session.log("tool_result", step=self._gate.step, result=entry["result"])
        loop.session.maybe_frame()


def run(loop: Any, goal: str, asked: str, *, remembers: bool) -> dict[str, Any]:
    session, gate = loop.session, _Gate(loop)
    result = Engine(
        BrowserHands(session.browser, goal), _Brain(loop.planner, asked), gate, owner=_Owner(loop, gate),
        routes=Routes() if remembers else None, session=session.id,
        max_steps=loop.max_steps, max_attempts=loop.max_attempts,
    ).run(goal)
    loop.history = result["history"][1:]  # without the first look, which is no step
    out: dict[str, Any] = {
        "ok": result["ok"], "steps": result["steps"], "attempts": loop.attempts, "goal": goal,
        "proved": result["proved"], "from_memory": result["from_memory"], "asked_ai": result["asked_ai"],
    }
    if result["ok"]:
        out["summary"] = result["summary"] or "done"
        session.log("summary", summary=out["summary"], from_memory=result["from_memory"])
    elif result.get("cancelled"):
        return {**loop._cancelled(result["steps"], goal), "attempts": loop.attempts}
    elif result.get("denied"):
        out |= {"denied": True, "summary": f"stopped at step {gate.step}: it was not approved"}
        session.log("denied", step=gate.step, reason="approval refused")
    else:
        out["error"] = result["error"]
        session.log("error", error=result["error"])
    session.status = "done" if result["ok"] else "denied" if result.get("denied") else "error"
    session.bus.emit({"type": "status", "status": session.status})
    session.maybe_frame(force=True)
    return out
