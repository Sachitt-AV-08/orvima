"""Runs a live job on this PC on the one engine, keeping all PC safety guards.

Off unless ORVIMA_ENGINE is "one". Every step still goes through the gate and
the user's own window checks in `DesktopHands` and `remote_desktop`.
"""

from __future__ import annotations

import re
import time
from collections.abc import Mapping
from functools import partial
from typing import Any

from .. import ahead, controls, doing, fill, fresh_eyes, front_window, google_apps, own_cursor, skills
from .. import remote_desktop as pc
from . import desktop_hands, in_session
from .contract import Step
from .core import Engine
from .desktop_hands import DesktopHands
from .routes import Routes

_SHOWING = re.compile(r"\b(?:show|point|circle|highlight|draw|underline|arrow)\b", re.IGNORECASE)


def wanted(goal: str, *, control: Any, gate: Any, this_pc: bool, dry_run: bool = False, state: Any = None) -> bool:
    """Whether this PC job should run on the one engine."""
    try:
        # Check the switch first so nothing else runs when ORVIMA_ENGINE is unset.
        if not in_session.wanted():
            return False
        return bool(
            this_pc
            and control is not None
            and gate is not None
            and not dry_run
            and not state
            and not google_apps.wanted(goal)
            and not _SHOWING.search(goal)
        )
    except Exception:
        return False


def _alone_prompt(alone: Any) -> str:
    title = str(getattr(alone, "title", "") or "")[:60]
    return (
        f"The window in front, \u201c{title}\u201d, is yours and the job does not mention it. "
        "Say go on if I should work there, or tell me where."
    )


def _last_was_theirs(history: list[dict[str, Any]]) -> bool:
    for row in reversed(history):
        if row.get("tool") == "look":
            continue
        return (row.get("result") or {}).get("error") == desktop_hands._THEIRS
    return False


def _out(
    owner: _Owner,
    *,
    ok: bool,
    summary: str = "",
    error: str = "",
    cancelled: bool = False,
    proved: bool = False,
    from_memory: bool = False,
    asked_ai: int = 0,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": ok,
        "peer_id": "local:desktop",
        "steps": len(owner.steps_log),
        "history": list(owner.steps_log),
        ("summary" if ok else "error"): summary if ok else error,
        "proved": proved,
        "from_memory": from_memory,
        "asked_ai": asked_ai,
    }
    if cancelled:
        result["cancelled"] = True
    return result


class _LiveHands(DesktopHands):
    """DesktopHands with the live cursor cue and keystroke interrupt watch."""

    def __init__(self, goal: str, *, control: Any, interrupt: Any, sure: Any = None, quick: Any = None) -> None:
        super().__init__(goal, sure=sure, opened=bool(getattr(control, "opened", "")))
        # Only a model on this computer is quick enough to be asked after each plan.
        self.proves_by_looking = bool(quick is not None and getattr(quick, "ready", False))
        self._control, self._interrupt = control, interrupt
        self.stepped_in = False
        self.left = False

    def do(self, step: Step) -> dict[str, Any]:
        tool, args = step.tool, dict(step.args)
        self.stepped_in = False
        self.left = False
        if pc._types_into_own_window(self._control, self.front, tool):
            return {
                "ok": False,
                "nothing_done": True,
                "error": "That is the window the user talks to you from. Open or click the app first.",
            }
        doing.now(tool, args)
        own = own_cursor.wanted()
        aimed: controls.Control | None = None
        if own:
            # Cursor cues are visual only; malformed coordinates must never abort the step.
            try:
                if tool == "desktop_click":
                    snap = dict(self.snap)
                    shown_args, why = pc._aim(args, snap)
                    if not why:
                        for key, scale in (("x", "scale_x"), ("y", "scale_y")):
                            if shown_args.get(key) is not None:
                                shown_args[key] = round(float(shown_args[key]) * float(snap.get(scale) or 1.0))
                        aimed = pc._under(shown_args, snap)
                        if shown_args.get("x") is not None and shown_args.get("y") is not None:
                            pc._show_step(tool, shown_args, aimed)
                else:
                    pc._show_step(tool, args, None)
            except Exception:
                aimed = None
        token = None
        hands_off: Any = None
        if tool == "desktop_type":
            cursor = self._interrupt._read_cursor_pos()
            hands_off = self._interrupt.clicked if own else partial(self._interrupt.mouse_moved_since, cursor)
            self._interrupt.clicked(fresh=True)
            token = pc.STEPPED_IN.set(lambda hands_off=hands_off: bool(self._control.interrupted() or hands_off()))
        result: dict[str, Any] = {}
        try:
            with fill.allowed(own and tool == "desktop_type"):
                result = super().do(step)
        finally:
            if token is not None:
                pc.STEPPED_IN.reset(token)
            if own and tool == "desktop_click" and result and not result.get("nothing_done"):
                own_cursor.pressed(aimed.box if aimed else None)
        theirs = (
            own
            and tool == "desktop_type"
            and not (result.get("ok") and args.get("submit"))
            and self._place is not None
            and self._place.theirs(front_window.front_window())
        )
        self.left = bool(theirs)
        if (
            hands_off is not None
            and not self.left
            and hands_off()
            and not self._control.interrupted()
            and not self._control.stopped
        ):
            self._control.pause("Paused: you used the mouse. It is yours. Say go on when you want me to carry on.")
            self.stepped_in = True
        return result

    @property
    def judged_label(self) -> str:
        """What Windows calls the thing that was pressed last."""
        return str((self._asked[1] if self._asked else {}).get("target_label") or "")


class _Brain:
    """Wraps the PC planner so names-only asks fall back to the picture once."""

    def __init__(self, planner: Any, hands: _LiveHands, control: Any, quick: Any) -> None:
        self._planner, self._hands, self._control, self._quick = planner, hands, control, quick
        self.history: list[dict[str, Any]] = []
        self._show = False
        self._last_said: Any = None
        self._sent_back = False  # by the second look, which it may do once
        self._early: pc._EarlyCheck | None = None
        self._early_armed = False
        self._early_armed_goal = ""
        self.planned = 0
        self._plan_done = 0

    def drop_early(self) -> None:
        """Forget any pending early picture check."""
        self._early = None
        self._early_armed = False
        self._early_armed_goal = ""

    def step_done(self, ok: bool, goal: str) -> None:
        """Arm the early picture check only when the last step of a multi-step plan worked."""
        self.drop_early()
        self._plan_done += 1
        if (
            ok
            and self.planned > 1
            and self._plan_done == self.planned
            and self._quick is not None
            and getattr(self._quick, "ready", False)
            and not self._control.interrupted()
            and not doing.halted()
            and not self._hands.left
        ):
            self._early_armed = True
            self._early_armed_goal = goal

    def _finish(self, asked: str, rows: list[dict[str, Any]], picture: str | None, app: str, snap: dict[str, Any],
                said: dict[str, Any] | None) -> dict[str, Any]:
        """The last look, with the picture, and at the same time one by somebody who was not there.

        `said` is the answer when the picture was looked at already.
        """
        ask, steps = getattr(self._planner, "ask_plain", None), [r for r in rows if r["tool"] != "desktop_snapshot"]
        eyes = pc._fresh_look(ask, asked, steps, rows) if ask and fresh_eyes.worth_it(steps) else None
        decision = said or self._ask_with_picture(asked, rows, picture, app, snap)
        if eyes is None or not decision.get("done") or decision.get("failed"):
            return decision
        gone = fresh_eyes.missing(eyes.rows(lambda: self._control.interrupted() or doing.halted()))
        if gone and not self._sent_back:
            self._sent_back = True
            why = (f"Somebody who only sees the screen did not find this: {gone[:500]}. "
                   "Look yourself. Finish it if it is missing, or say done if it is there.")
            row = {"kind": "tool", "tool": "second_look", "args": {}, "result": {"ok": False, "error": why}}
            decision = self._ask_with_picture(asked, [*rows, row], picture, app, snap)
            if decision.get("done") and not decision.get("failed"):
                again = pc._fresh_look(ask, asked, steps, rows)
                gone = fresh_eyes.missing(again.rows(lambda: self._control.interrupted() or doing.halted()))
        if gone and decision.get("done"):
            told = str(decision.get("summary") or "Done").rstrip(". ")
            decision = {**decision, "summary": f"{told}. Please check this yourself: {gone[:300]}."}
        return decision

    def reset(self) -> None:
        """Forget per-turn picture and repeat state when resuming after a pause."""
        self._show = False
        self._last_said = None
        self.drop_early()
        self.planned = 0
        self._plan_done = 0

    def _ask_with_picture(
        self,
        asked: str,
        rows: list[dict[str, Any]],
        picture: str | None,
        app: str,
        snap: dict[str, Any],
        fallback_rows: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        try:
            return pc._their_answer(self._planner, asked, rows, picture, app, snap)
        except TypeError:
            # Older planners accept only (goal, history) without image_b64.
            return self._planner.decide(asked, rows if fallback_rows is None else fallback_rows)

    def decide(self, goal: str, history: list[dict[str, Any]]) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for row in history:
            if row.get("tool") != "look":
                rows.append({
                    "kind": row.get("kind", "tool"),
                    "tool": row.get("tool"),
                    "args": dict(row.get("args") or {}),
                    "result": dict(row.get("result") or {}),
                })
            page = row.get("page")
            if page:
                rows.append({"kind": "tool", "tool": "desktop_snapshot", "args": {}, "result": dict(page)})
        self.history = rows
        self.planned = 0
        self._plan_done = 0
        armed, armed_goal = self._early_armed, self._early_armed_goal
        self._early_armed = False
        self._early_armed_goal = ""
        asked = self._control.whole_goal()
        if history:
            last = history[-1]
            res = last.get("result") or {}
            if last.get("tool") == "desktop_open" and res.get("ok"):
                args = last.get("args") or {}
                target = args.get("target") or args.get("app") or args.get("url") or args.get("name") or ""
                opened = res.get("opened") or ""
                came_up = f"{target} {opened} {args.get('browser', '')}"
                if pc._only_opens(goal, came_up) or skills.only_opens(goal):
                    self.drop_early()
                    return {"done": True, "summary": res.get("said") or f"Opened {opened or target or 'target'}."}
        snap = dict(self._hands.snap)
        if len(history) == 1 and not getattr(self._control, "opened", ""):
            # The goal says it itself. Asked, an AI may press something in the user's own window on the way there.
            first = ahead.place_in(goal)
            if first and first not in str(snap.get("front_title") or "").casefold():
                self.drop_early()
                return {"tool": "desktop_open", "args": {"target": ahead.PLACES[first]}}
            if page := skills.place_in(goal):  # a page of Windows' settings, or a folder
                self.drop_early()
                return {"tool": "desktop_open", "args": {"target": page}}
        not_shown = str(snap.get("screen_text") or "").startswith(pc._NOT_SHOWN)
        app = "" if not_shown else front_window.app_of(self._hands.front)
        picture = snap.get("screenshot_b64") or None
        controls_now = snap.get("controls")
        by_name = bool(picture) and not self._show and (not_shown or len(controls_now or []) >= pc.ENOUGH_NAMES)
        can_ask_quick = self._quick is not None and controls_now is not None and not google_apps.wanted(asked)
        early: pc._EarlyCheck | None = None
        try:
            if by_name:
                if (
                    armed
                    and can_ask_quick
                    and asked == armed_goal
                    and self._early is None
                    and not self._control.interrupted()
                    and not doing.halted()
                ):
                    # Start only here: snap is the post-step picture that already passed DesktopHands._not_ours.
                    self._early = pc._EarlyCheck(self._planner, asked, list(rows), snap)
                decision = pc._own_answer(self._quick, asked, rows, snap, app) if can_ask_quick else None
                if not decision and self._early is not None:
                    decision = {"done": True}
                elif not decision:
                    decision = self._ask_with_picture(
                        asked, pc._told_no_picture(rows), None, app, snap, fallback_rows=rows
                    )
            else:
                decision = self._ask_with_picture(asked, rows, picture, app, snap)
        finally:
            early, self._early = self._early, None
        if by_name and decision.get("done") and early is not None:
            if self._control.interrupted() or doing.halted():
                return {"tool": "desktop_snapshot", "args": {}}
            # Look again so _same_picture checks against the current screen, not the start snapshot itself.
            sure: dict[str, Any] | None = None
            try:
                fresh_look = self._hands.look()
            except Exception:
                if self._hands.away:
                    raise
            else:
                snap = dict(self._hands.snap)
                not_shown = str(snap.get("screen_text") or "").startswith(pc._NOT_SHOWN)
                app = "" if not_shown else front_window.app_of(self._hands.front)
                picture = snap.get("screenshot_b64") or None
                rows.append({"kind": "tool", "tool": "desktop_snapshot", "args": {}, "result": dict(fresh_look.shown)})
                now_goal = self._control.whole_goal()
                sure = early.done(now_goal, snap, lambda: doing.halted() or self._control.interrupted())
            if self._control.interrupted() or doing.halted():
                return {"tool": "desktop_snapshot", "args": {}}
            if sure is not None:
                decision, by_name = sure, False
        if decision.get("done"):
            decision = self._finish(asked, rows, picture, app, snap, None if by_name else decision)
        else:
            said = (decision.get("tool"), decision.get("args"))
            if by_name and decision.get("tool") != "desktop_snapshot" and said == self._last_said:
                if self._control.interrupted() or doing.halted():
                    return {"tool": "desktop_snapshot", "args": {}}
                pc.step_notes.wrong_again()
                decision = self._ask_with_picture(asked, rows, picture, app, snap)
        # Force a picture next time if Engine._handle_done rejects this "done" for a missing box.
        self._show = decision.get("tool") == "desktop_snapshot" or bool(decision.get("done"))
        if not decision.get("done"):
            self._last_said = (decision.get("tool"), decision.get("args"))
            raw_then = decision.get("then")
            items = raw_then if isinstance(raw_then, list | tuple) else ()
            self.planned = 0 if decision.get("tool") == "desktop_snapshot" else 1 + sum(
                isinstance(i, Mapping) for i in items
            )
        return decision


class _Owner:
    """Connects engine callbacks to live control, input interruption, and notes."""

    def __init__(
        self, control: Any, hands: _LiveHands, interrupt: Any, *, gate: Any = None, brain: _Brain | None = None
    ) -> None:
        self._control, self._hands, self._interrupt = control, hands, interrupt
        self._gate, self._brain = gate, brain
        self.steps_log: list[dict[str, Any]] = []
        self.refused: dict[str, Any] | None = None
        self.ask_cancelled = False
        self.asked_alone = False
        self._alone_refusals = 0
        self._pending: list[dict[str, Any]] = []
        self.filled: list[dict[str, Any]] = []

    def _drop_early(self) -> None:
        if self._brain is not None:
            self._brain.drop_early()

    def next_steps(self, steps: list[Step]) -> None:
        """Record the remaining queued steps so fill-behind can run if the user leaves."""
        self._pending = [{"tool": s.tool, "args": dict(s.args)} for s in steps]

    def fill_and_pause(self) -> list[dict[str, Any]]:
        """Fill any queued plain text boxes behind the user's window, then pause."""
        pending, self._pending = self._pending, []
        self._hands.left = False
        self._drop_early()
        home = self._hands._place.home if self._hands._place is not None else None
        filled = (
            pc._fill_behind(
                pending,
                self.steps_log,
                dict(self._hands.snap),
                home,
                self._gate,
                self._control.whole_goal(),
                self._control,
            )
            if pending
            else []
        )
        for raw in filled:
            entry = {"step": len(self.steps_log) + 1, **raw}
            self.steps_log.append(entry)
            self._control.did(entry)
            self.filled.append(entry)
        typed = sum(entry["tool"] == "desktop_type" for entry in filled)
        also = f"filled in {typed} more there and " if typed else ""
        self._control.pause(f"You went to another window, so I {also}stopped. Say go on when I may carry on in mine.")
        return filled

    def reset_alone_refusals(self) -> None:
        self._alone_refusals = 0

    def stopped(self) -> bool:
        if self._control.interrupted() or doing.halted():
            self._drop_early()
            return True
        reason = self._interrupt.check_interrupted()
        if reason and reason.startswith("Aborted"):  # Esc twice
            self._drop_early()
            self._control.stop("Stopped: you pressed Esc twice.")
            return True
        if reason:
            self._drop_early()
            self._control.pause(f"{reason} It is yours. Say go on when you want me to carry on.")
            return True
        if self._hands.left or (self._hands._place is not None and pc._they_left(self._hands._place, self._interrupt)):
            self.fill_and_pause()
            return True
        return False

    def allow(self, step: Step, judged: Mapping[str, Any], verdict: Any) -> bool:
        self._pending = []
        self._drop_early()
        self.refused = None
        self.ask_cancelled = False
        try:
            held = pc._hold(step.tool, dict(judged), verdict, lambda: {"ok": True}, this_pc=True)
            answer = self._control.ask(held)
            if isinstance(answer, Mapping) and answer.get("ok") is True:
                self._interrupt.forget()
                if self._hands.front is not None and pc._front_changed(self._hands.front):
                    front_window.go_back_to(self._hands.front)  # the yes was said in another window of this PC
                return True
            if isinstance(answer, Mapping) and answer.get("cancelled") is True:
                self.ask_cancelled = True
                return False
        except Exception:
            pass
        self.refused = {
            "kind": "tool",
            "tool": step.tool,
            "args": dict(judged),
            "result": {"ok": False, "error": "Not done: the user did not allow this step."},
        }
        return False

    def did(self, entry: Mapping[str, Any]) -> None:
        time.sleep(pc.BETWEEN_STEPS_SECONDS)
        self._interrupt.record_ai_input()
        if self._hands.quiet:
            self._interrupt.last_ai_pos = None
        tool = str(entry.get("tool") or "")
        args = dict(entry.get("args") or {})
        result = dict(entry.get("result") or {})
        if tool == "desktop_click" and self._hands.judged_label:
            args["target_label"] = self._hands.judged_label
        step_entry = {"step": len(self.steps_log) + 1, "tool": tool, "args": args, "result": result}
        self.steps_log.append(step_entry)
        self._control.did(step_entry)
        snap = self._hands.snap
        pressed: controls.Control | None = None
        if tool == "desktop_click":
            label = args.get("target_label") or args.get("name") or ""
            try:
                if label:
                    pressed = controls.find(str(label), snap.get("controls") or [])[0]
                elif args.get("x") is not None and args.get("y") is not None:
                    scaled = {
                        **args,
                        "x": round(float(args["x"]) * float(snap.get("scale_x") or 1.0)),
                        "y": round(float(args["y"]) * float(snap.get("scale_y") or 1.0)),
                    }
                    pressed = pc._under(scaled, snap)
            except Exception:
                pressed = None
        noted_args = (
            {**args, "target_label": pressed.name}
            if tool == "desktop_click" and pressed is not None and not args.get("target_label")
            else args
        )
        pc.step_notes.did(tool, noted_args, bool(result.get("ok")), pressed.kind if pressed else "", pc._names(snap))
        if self._brain is not None:
            self._brain.step_done(bool(result.get("ok")), self._control.whole_goal())
        if not result.get("ok") and result.get("error") == desktop_hands._THEIRS:
            self._alone_refusals += 1
            if (
                self._alone_refusals >= 3
                and not self._control.stopped
                and not self._control.interrupted()
                and not doing.halted()
                and (alone := pc.LEFT_ALONE.get()) is not None
            ):
                self._drop_early()
                self.asked_alone = True
                self._control.pause(_alone_prompt(alone))


def run(goal: str, planner: Any, *, gate: Any, control: Any, quick: Any = None, max_steps: int = 25) -> dict[str, Any]:
    """Run one live PC job through the engine, resuming across pauses and denials."""
    interrupt = pc._UserInterruptMonitor(watch_keys=True)
    brain: _Brain | None = None

    def sure(g: str, changed: str) -> bool:
        if not getattr(quick, "ready", False) or not hasattr(quick, "finished"):
            return False
        # The steps that ran, not what the brain was told: from memory it is never asked.
        ran = [{"kind": "tool", **row} for row in owner.steps_log]
        return bool(quick.finished(g, ran, changed))

    with _LiveHands(goal, control=control, interrupt=interrupt, sure=sure, quick=quick) as hands:
        brain = _Brain(planner, hands, control, quick)
        owner = _Owner(control, hands, interrupt, gate=gate, brain=brain)
        told = len(control.said)
        current_goal = goal
        earlier: list[dict[str, Any]] | None = None
        proved = False
        from_memory = False
        asked_ai = 0

        while True:
            remaining = max(1, max_steps - asked_ai)
            routes = Routes() if control.whole_goal() == current_goal else None
            engine = Engine(hands, brain, gate, owner=owner, routes=routes, session=control.id, max_steps=remaining)
            result = engine.run(current_goal) if earlier is None else engine.run(current_goal, earlier=earlier)
            proved = proved or bool(result.get("proved"))
            from_memory = from_memory or bool(result.get("from_memory"))
            asked_ai += int(result.get("asked_ai") or 0)

            if result.get("ok"):
                return _out(
                    owner,
                    ok=True,
                    summary=str(result.get("summary") or "done"),
                    proved=proved,
                    from_memory=from_memory,
                    asked_ai=asked_ai,
                )

            history = list(result.get("history") or [])
            if owner.filled:
                history.extend({"kind": "tool", **entry} for entry in owner.filled)
                owner.filled.clear()
            err = str(result.get("error") or "")
            engine_err = err.startswith((
                "did not finish in ",
                "did not get further in ",
                "brain error: ",
                "look error: ",
                "gate error: ",
                "judged error: ",
            ))
            if result.get("cancelled") or (control.interrupted() and not result.get("denied")):
                # A step that broke off for the user is no failure of the job.
                if control.stopped or doing.halted():
                    return _out(
                        owner, ok=False, error="Stopped by you.", cancelled=True,
                        proved=proved, from_memory=from_memory, asked_ai=asked_ai,
                    )
            elif result.get("denied"):
                if control.stopped or doing.halted():
                    return _out(
                        owner, ok=False, error="Stopped by you.", cancelled=True,
                        proved=proved, from_memory=from_memory, asked_ai=asked_ai,
                    )
                owner.asked_alone = False
                brain.drop_early()
                if owner.ask_cancelled:
                    owner.ask_cancelled = False
                else:
                    if owner.refused is not None:
                        history.append(owner.refused)
                        owner.refused = None
                    control.pause("Not done: you did not allow this step. Tell me what to do instead, or say stop.")
            elif hands.away or hands.left:
                if control.stopped or doing.halted():
                    return _out(
                        owner, ok=False, error="Stopped by you.", cancelled=True,
                        proved=proved, from_memory=from_memory, asked_ai=asked_ai,
                    )
                owner.asked_alone = False
                owner.fill_and_pause()
                if owner.filled:
                    history.extend({"kind": "tool", **entry} for entry in owner.filled)
                    owner.filled.clear()
            elif hands.stepped_in or (err.startswith("you stepped in, ") and control.interrupted()):
                if control.stopped or doing.halted():
                    return _out(
                        owner, ok=False, error="Stopped by you.", cancelled=True,
                        proved=proved, from_memory=from_memory, asked_ai=asked_ai,
                    )
                owner.asked_alone = False
                hands.stepped_in = False
                brain.drop_early()
                if not control.interrupted():
                    control.pause(
                        "Paused: you used the mouse. It is yours. Say go on when you want me to carry on."
                    )
            elif (
                not engine_err
                and asked_ai < max_steps
                and (alone := pc.LEFT_ALONE.get()) is not None
                and _last_was_theirs(history)
            ):
                if control.stopped or doing.halted():
                    return _out(
                        owner, ok=False, error="Stopped by you.", cancelled=True,
                        proved=proved, from_memory=from_memory, asked_ai=asked_ai,
                    )
                if not control.interrupted():
                    owner.asked_alone = True
                    control.pause(_alone_prompt(alone))
            elif control.stopped or doing.halted():
                return _out(
                    owner, ok=False, error="Stopped by you.", cancelled=True,
                    proved=proved, from_memory=from_memory, asked_ai=asked_ai,
                )
            else:
                return _out(
                    owner,
                    ok=False,
                    error=err or "failed",
                    proved=proved,
                    from_memory=from_memory,
                    asked_ai=asked_ai,
                )

            # Never pull a window back to the front before the user says to carry on.
            control.until_clear()
            if control.stopped or doing.halted():
                return _out(
                    owner, ok=False, error="Stopped by you.", cancelled=True,
                    proved=proved, from_memory=from_memory, asked_ai=asked_ai,
                )
            alone = pc.LEFT_ALONE.get()
            newest = control.said[told:]
            told = len(control.said)
            if alone is not None and (
                any(pc._is_about(words, alone, later=True) for words in newest) or (owner.asked_alone and not newest)
            ):
                pc.LEFT_ALONE.set(None)
            owner.asked_alone = False
            owner.refused = None
            owner.ask_cancelled = False
            owner.reset_alone_refusals()
            owner._pending = []
            owner.filled.clear()
            hands.left = False
            hands.stepped_in = False
            brain.reset()
            hands.go_home()
            interrupt.forget()
            if control.said:
                hands.goal = control.whole_goal()
            current_goal = hands.goal
            earlier = history
