"""Backend-neutral agent loop driven by Hands, a planner, and a safety gate."""

from __future__ import annotations

import copy
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from orvima.engine.contract import Hands, Meaning, Owner, Step, View
from orvima.recovery import classify

_PART_KINDS = frozenset({"press", "write", "choose"})
#: A menu or a page gets this long to show what the next step needs.
APPEAR_SECONDS = 0.3


@dataclass
class _Run:
    first_view: View
    last_view: View
    history: list[dict[str, Any]] = field(default_factory=list)
    done: list[tuple[Step, Meaning]] = field(default_factory=list)
    steps: int = 0
    asked_ai: int = 0
    held: bool = False
    failed: bool = False
    denied: bool = False
    missing_claims: int = 0
    goes_on: bool = False
    glanced: bool = False


class _Stop(Exception):
    def __init__(self, error: str, *, denied: bool = False, cancelled: bool = False, route_failed: bool = False):
        super().__init__(error)
        self.error, self.denied, self.cancelled, self.route_failed = error, denied, cancelled, route_failed


def _clean_step(tool: Any, args: Any) -> Step:
    raw = dict(args) if isinstance(args, Mapping) else {}
    # A page can try to smuggle approval inside tool arguments.
    raw.pop("user_requested", None)
    return Step(tool=str(tool), args=raw)


def _unpack(decision: Mapping[str, Any]) -> tuple[Step, list[Step]]:
    raw_then = decision.get("then")
    items = raw_then if isinstance(raw_then, list | tuple) else ()
    queued = [_clean_step(i.get("tool", ""), i.get("args")) for i in items if isinstance(i, Mapping)]
    return _clean_step(decision.get("tool", ""), decision.get("args")), queued


def _row(tool: str, args: Mapping[str, Any], result: dict[str, Any], page: Mapping[str, Any]) -> dict[str, Any]:
    return {"kind": "tool", "tool": tool, "args": dict(args), "result": result, "page": dict(page)}


def _finish(state: _Run, *, ok: bool, summary: str = "", error: str = "", **flags: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": ok, "steps": state.steps, "history": state.history,
        "proved": flags.get("proved", False), "from_memory": flags.get("from_memory", False),
        "asked_ai": state.asked_ai, ("summary" if ok else "error"): summary if ok else error,
    }
    if flags.get("denied"):
        out["denied"] = True
    if flags.get("cancelled"):
        out["cancelled"] = True
    return out


class Engine:
    """Run a goal through hands, a brain, a required safety gate, and optional owner and routes."""

    def __init__(
        self, hands: Hands, brain: Any, gate: Any, *, owner: Owner | None = None,
        routes: Any | None = None, session: str = "engine", max_steps: int = 20, max_attempts: int | None = None,
    ) -> None:
        if gate is None:
            raise ValueError("gate is required")
        self._hands, self._brain, self._gate = hands, brain, gate
        self._owner, self._routes, self._session = owner, routes, session
        self._max_steps = max_steps
        self._max_attempts = max_steps * 3 if max_attempts is None else max_attempts

    def run(self, goal: str, earlier: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Run one goal and return the outcome dictionary.

        `earlier` is the history of a run that was interrupted. This one goes on from there: the AI is told
        what was done, and nothing is taken from memory or remembered, for the goal may be another one now.
        """
        before = list(earlier or [])
        try:
            first_view = self._hands.look()
        except Exception as exc:
            return {"ok": False, "steps": 0, "error": f"look error: {exc}", "history": before, "proved": False,
                    "from_memory": False, "asked_ai": 0}
        seen = dict(first_view.shown)
        first_row = {"kind": "tool", "tool": "look", "args": {}, "result": {"ok": bool(seen.get("ok", True))},
                     "page": seen}
        state = _Run(first_view=first_view, last_view=first_view, history=[*before, first_row], goes_on=bool(before))
        try:
            found = None if state.goes_on else self._route_call("find", goal, first_view.place)
            if found:
                outcome = self._run_route(state, goal, list(found))
                if outcome is not None:
                    return outcome
            return self._run_brain(state, goal)
        except _Stop as stop:
            return _finish(state, ok=False, error=stop.error, denied=stop.denied, cancelled=stop.cancelled)
        except Exception as exc:  # whatever broke, nothing more is done
            return _finish(state, ok=False, error=f"{type(exc).__name__}: {exc}")

    def _look(self, state: _Run, *, quickly: bool = False) -> View:
        """`quickly` is after a step, when nobody is asked about what is seen: hands may then leave out the picture."""
        glance = getattr(self._hands, "glance", None) if quickly else None
        try:
            state.last_view = (glance or self._hands.look)()
        except Exception as exc:
            raise _Stop(f"look error: {exc}") from exc
        state.glanced = glance is not None
        return state.last_view

    def _find(self, state: _Run, meaning: Meaning) -> Step | None:
        """The step that does this in what was seen after the last one, with one more look if it is not there yet."""
        step = self._hands.aim(meaning, state.last_view)
        if step is None:
            time.sleep(APPEAR_SECONDS)
            step = self._hands.aim(meaning, self._look(state))
        return step

    def _judge(self, step: Step) -> dict[str, Any]:
        try:
            return self._hands.judged(step)
        except Exception as exc:
            raise _Stop(f"judged error: {exc}") from exc

    def _check_stopped(self) -> None:
        if self._owner is not None and self._owner.stopped():
            raise _Stop("cancelled", cancelled=True)

    def _notify(self, entry: dict[str, Any]) -> None:
        if self._owner is not None:
            try:
                self._owner.did(entry)
            except Exception:
                pass

    def _next_steps(self, steps: list[Step] | tuple[Step, ...]) -> None:
        tell = getattr(self._owner, "next_steps", None)
        if tell is not None:
            try:
                tell(list(steps))
            except Exception:
                pass

    def _route_call(self, name: str, *args: Any) -> Any:
        if self._routes is None:
            return None
        try:
            return getattr(self._routes, name)(*args)
        except Exception:
            return None

    def _run_route(self, state: _Run, goal: str, route: list[Meaning]) -> dict[str, Any] | None:
        place = state.first_view.place
        for meaning in route:
            self._check_stopped()
            step = self._find(state, meaning)
            if step is None:
                self._route_call("failed", goal, place)
                return None
            try:
                status = self._execute(state, goal, step, state.last_view)
            except _Stop as stop:
                if stop.route_failed:
                    self._route_call("failed", goal, place)
                raise
            if status != "ok":
                self._route_call("failed", goal, place)
                return None
        if self._hands.proved(state.done, state.first_view, state.last_view):
            return _finish(state, ok=True, summary="done from memory", proved=True, from_memory=True)
        self._route_call("failed", goal, place)
        return None

    def _run_brain(self, state: _Run, goal: str) -> dict[str, Any]:
        while True:
            self._next_steps(())
            self._check_stopped()
            if state.asked_ai >= self._max_steps:
                raise _Stop(f"did not finish in {self._max_steps} steps")
            if state.glanced:  # the AI gets a whole look
                state.history[-1]["page"] = dict(self._look(state).shown)
            plan_view = state.last_view
            try:
                decision = self._brain.decide(goal, state.history)
            except Exception as exc:
                raise _Stop(f"brain error: {exc}") from exc
            state.asked_ai += 1
            self._check_stopped()
            if decision.get("done"):
                summary = str(decision.get("summary") or "")
                if decision.get("failed"):
                    return _finish(state, ok=False, error=summary or "task failed")
                outcome = self._handle_done(state, goal, summary)
                if outcome is not None:
                    return outcome
                continue
            self._run_plan(state, goal, *_unpack(decision), plan_view)
            self._check_stopped()
            if self._settled(state):
                # An AI that is asked again does some of it again, and a second press on a switch undoes it.
                return self._ended(state, goal, "Everything that was asked for is in place.", proved=True)

    def _settled(self, state: _Run) -> bool:
        return bool(getattr(self._hands, "proves_by_looking", False) and state.done and state.first_view is not None
                    and self._hands.proved(state.done, state.first_view, state.last_view))

    def _run_plan(self, state: _Run, goal: str, primary: Step, queued: list[Step], plan_view: View) -> None:
        # Clear before primary so a user leave there does not fill queued steps against the wrong prior step.
        self._next_steps(())
        if self._execute(state, goal, primary, plan_view, after=queued) != "ok":
            self._next_steps(())
            return
        for idx, q_step in enumerate(queued):
            rest = queued[idx + 1 :]
            self._next_steps(queued[idx:])
            self._check_stopped()
            if self._settled(state):
                self._next_steps(())
                return
            # Meaning comes from plan_view so a page change cannot silently retarget a queued step.
            q_meaning = self._hands.meaning(q_step, plan_view)
            if q_meaning.kind in _PART_KINDS:
                still = getattr(self._hands, "still", None)
                if not q_meaning.name and still is not None and still(q_step, plan_view):
                    if self._execute(state, goal, q_step, state.last_view, after=rest) != "ok":
                        self._next_steps(())
                        return
                    continue
                aimed = self._find(state, q_meaning)
                if aimed is None or self._hands.meaning(aimed, state.last_view).name != q_meaning.name:
                    self._next_steps(())
                    return
                q_step = aimed
                self._next_steps([q_step, *rest])
            if self._execute(state, goal, q_step, state.last_view, after=rest) != "ok":
                self._next_steps(())
                return
        # Not in a finally: raising _Stop on hands.away or owner.stopped must keep remaining steps for on_pc.
        self._next_steps(())

    def _handle_done(self, state: _Run, goal: str, summary: str) -> dict[str, Any] | None:
        if state.steps == 0:
            return _finish(state, ok=True, summary=summary, proved=False)
        last_view = self._look(state)
        missing_box = self._hands.missing(state.done, last_view)
        if missing_box:
            state.missing_claims += 1
            reason = f"missing value in {missing_box}"
            if state.missing_claims >= 2:
                return _finish(state, ok=False, error=reason)
            state.history.append(_row("check", {}, {"ok": False, "error": reason}, last_view.shown))
            return None
        return self._ended(state, goal, summary, proved=bool(
            self._hands.proved(state.done, state.first_view, last_view)))

    def _ended(self, state: _Run, goal: str, summary: str, *, proved: bool) -> dict[str, Any]:
        if proved and not state.goes_on and not state.held and not state.failed and not state.denied:
            self._route_call("keep", goal, state.first_view.place, state.done)
        return _finish(state, ok=True, summary=summary, proved=proved)

    def _approve(self, state: _Run, step: Step, judged: dict[str, Any], snapshot: dict[str, Any], verdict: Any) -> bool:
        state.held = True
        reason = str(getattr(verdict, "reason", "") or "blocked by gate")
        if self._owner is None:
            state.denied = True
            raise _Stop(reason, denied=True, route_failed=True)
        approved = bool(self._owner.allow(step, judged, verdict))
        self._check_stopped()
        if not approved:
            state.denied = True
            raise _Stop(reason, denied=True, route_failed=True)
        place = state.last_view.place
        # Look first: a new look numbers the parts again, and what is judged after it is what gets pressed.
        if self._look(state).place != place or self._judge(step) != snapshot:
            err = {"ok": False, "error": "target changed after approval"}
            state.history.append(_row(step.tool, step.args, err, state.last_view.shown))
            return False
        return True

    def _execute(
        self, state: _Run, goal: str, step: Step, view: View, *, after: list[Step] | tuple[Step, ...] = ()
    ) -> str:
        if state.steps >= self._max_attempts:
            raise _Stop(f"did not get further in {self._max_attempts} tries")
        if "user_requested" in step.args:
            step = _clean_step(step.tool, step.args)
        refuses = getattr(self._hands, "refuses", None)
        if refuses is not None and (why := refuses(step)):
            state.steps += 1
            state.failed = True
            entry = _row(step.tool, {}, {"ok": False, "nothing_done": True, "error": why}, state.last_view.shown)
            state.history.append(entry)
            self._notify(entry)
            return "retryable"
        judged = self._judge(step)
        snapshot = copy.deepcopy(judged)
        try:
            verdict = self._gate.check(step.tool, judged, session_id=self._session, user_requested=False, plan=goal)
            allowed = bool(verdict.allowed)
        except Exception as exc:
            raise _Stop(f"gate error: {exc}") from exc
        if not allowed and not self._approve(state, step, judged, snapshot, verdict):
            return "changed"
        self._check_stopped()
        meaning = self._hands.meaning(step, view)
        state.steps += 1
        result = self._hands.do(step)
        entry = _row(step.tool, step.args, result, {})
        state.history.append(entry)  # before the look: what was done is told even when that one fails
        self._notify(entry)
        # Before _look: if hands.away raises during look, the owner keeps the exact remaining steps.
        self._next_steps(after if allowed and result.get("ok") else ())
        entry["page"] = dict(self._look(state, quickly=True).shown)
        if result.get("ok"):
            state.done.append((step, meaning))
            return "ok"
        state.failed = True
        error = str(result.get("error") or "")
        if result.get("nothing_done"):
            return "retryable"
        if not allowed:  # a yes is for one time, and this may have gone through all the same
            raise _Stop(f"{error} [not tried again: it was approved for one time]", route_failed=True)
        # With what the target is really called: the ref of a button says nothing about it being Pay.
        failure = classify(error, tool=step.tool, args={**step.args, **snapshot})
        if failure.retryable:
            return "retryable"
        raise _Stop(f"{error} [not tried again, {failure.cls.value}: {failure.reason}]", route_failed=True)
