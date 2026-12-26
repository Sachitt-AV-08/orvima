"""Show me how: Orvima points at each thing to press, says it, and waits for the person to do it.

It never clicks and never types. It may open an app or a settings page, draw round a place, and talk. What the person
does is noticed from a mouse press or a key press together with the window changing, never from which key it was.
"""

from __future__ import annotations

import ctypes
import io
import os
import re
import time
from collections.abc import Callable
from typing import Any

from . import doing, front_window, overlay, screen_draw, sun
from .doing import plain

#: How long one step waits for the person, and a whole guide when nobody can say "go on" to it.
STEP_SECONDS = 150.0
WHOLE_SECONDS = 280.0
#: The most times the brain is asked, and the most it may point at one thing.
MOST_LOOKS, MOST_SAME = 40, 3
#: Drawings fade within a minute, so a waiting one is drawn again.
REDRAW_SECONDS = 50.0

_ASKS = re.compile(
    r"^\W*(?:(?:hey|hi|ok|okay|please|orvima|can|could|will|would|you|i want you to)\W+)*"
    r"(?:show\s+me\s+(?:how\b|where\b|the\s+(?:steps|way)\b)|teach\s+me\b|(?:guide|walk|take)\s+me\s+through\b"
    r"|guide\s+me\b|help\s+me\s+learn\b)",
    re.I,
)

_TEACH = (
    "The user wants to do this themselves and be shown how: {goal}\n"
    "Do not do it for them. Show one thing to press at a time, and they press it.\n"
    "Return screen_point with: text, the exact words on the button, switch or field; x, y, width and height, the "
    "place of the control itself; label, at most six words, such as 'Turn this on'; say, one short friendly sentence "
    "telling them what to do. Then they do it and you get a new picture.\n"
    "If the right window is not in front, return desktop_open first. For Windows settings open the page itself, for "
    "example ms-settings:batterysaver, ms-settings:bluetooth, ms-settings:display or ms-settings:network-wifi.\n"
    "Point only at what you can see now. If it is out of sight, point at where to scroll and say so. If they pressed "
    "something else, say kindly how to get back. If a step deletes, sends, pays or cannot be undone, say that in "
    "`say` before they press. Never ask them to say or show a password; say that they type it themselves.\n"
    "When the picture shows that it is done, or that it was already so, return "
    '{{"done": true, "summary": "one short sentence for the user"}}. If it cannot be done on this computer, add '
    '"failed": true and say why.'
)


def wanted(goal: str) -> bool:
    """Whether these words ask to be shown, rather than to have it done."""
    return bool(_ASKS.search(goal or ""))


def _glimpse() -> Any:
    """The window in front as a small grey picture, only to notice that it changed."""
    from PIL import Image  # noqa: PLC0415

    from . import remote_desktop  # noqa: PLC0415

    frame = remote_desktop.capture_desktop_frame(max_width=960, quality=80, only_window=True)
    return Image.open(io.BytesIO(frame["bytes"])).convert("L") if frame.get("ok") else None


def _changed(before: Any, after: Any) -> bool:
    """Whether more than a blinking cursor is different."""
    if before is None or after is None or before.size != after.size:
        return before is not after
    from PIL import ImageChops  # noqa: PLC0415

    counts = ImageChops.difference(before, after).histogram()
    return sum(counts[24:]) > 60


def _pressed() -> bool:
    """Whether the mouse was pressed since the last call. A touch counts as one."""
    if os.name != "nt":
        return False
    return any(ctypes.windll.user32.GetAsyncKeyState(button) & 0x8001 for button in (1, 2))


class Hands:
    """Notices that the person did something. It learns when, and never which key."""

    def __init__(self) -> None:
        from .remote_desktop import _UserInterruptMonitor  # noqa: PLC0415

        self._watch = _UserInterruptMonitor()
        _pressed()
        self.front = self._front()
        self.input, self.at = self._watch._last_input(), self._watch._read_cursor_pos()

    @staticmethod
    def _front() -> int:
        front = front_window.front_window()
        return front.handle if front else 0

    def gave_up(self) -> bool:
        return self._watch.check_interrupted() is not None  # Esc twice

    def did(self) -> bool:
        latest, at = self._watch._last_input(), self._watch._read_cursor_pos()
        # Input while the mouse stays put is a key, a press or the wheel. Moving the mouse alone is not a step.
        key = latest != self.input and at == self.at
        self.input, self.at = latest, at
        front, before = self._front(), self.front
        self.front = front
        return _pressed() or key or bool(front and front != before)


def wait_for_person(
    dropped: Callable[[], bool], seconds: float, again: Callable[[], None], hands: Any = None,
    look: Callable[[], Any] = _glimpse, nap: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """Wait until they have done something and the window has settled: did, dropped, gave_up or nothing."""
    hands = hands or Hands()
    before, end, drawn, quiet_since = look(), clock() + seconds, clock(), None
    tries = 0
    while clock() < end:
        if dropped():
            return "dropped"
        if hands.gave_up():
            return "gave_up"
        if hands.did():
            quiet_since = clock()
        elif quiet_since is not None and clock() - quiet_since > 0.9:  # not between two letters
            quiet_since = None
            now, tries = look(), tries + 1
            if _changed(before, now) or tries > 1:  # a second try that shows nothing is worth a look too
                for _ in range(6):  # a page may still be opening
                    nap(0.35)
                    now, last = look(), now
                    if not _changed(last, now):
                        break
                return "did"
        elif quiet_since is None and clock() - drawn > REDRAW_SECONDS:
            again()
            drawn = clock()
        nap(0.04)
    return "nothing"


def _as_pointing(decision: dict[str, Any]) -> dict[str, Any]:
    """What to draw. A brain that would rather click is taken to mean: this is the thing to click."""
    args = dict(decision.get("args") or {})
    tool = decision.get("tool")
    if tool == "desktop_click":
        name = plain(args.get("target_label"), 60)
        return {"text": name, "x": args.get("x"), "y": args.get("y"), "label": "Press this",
                "say": f"Press {name}." if name else "Press this."}
    if tool in ("desktop_type", "desktop_hotkey", "desktop_scroll"):
        # Nothing here has a place to point at, so it is not taken over from the person either.
        return {}
    return args if tool == "screen_point" else {}


def _point(args: dict[str, Any], *, say: bool = True) -> dict[str, Any]:
    """Draw round it by its name, which is exact, and by its place where the app does not tell its names."""
    given = {k: args[k] for k in ("x", "y", "width", "height") if isinstance(args.get(k), (int, float))}
    shape = args.get("shape") if args.get("shape") in ("circle", "underline", "arrow") else "circle"
    common = {
        "shape": shape, "label": plain(args.get("label"), 60), "seconds": 60, "say": args.get("say") if say else "",
    }
    done: dict[str, Any] = {"ok": False, "error": "say what to point at: text, or x and y"}
    if plain(args.get("text")):
        near = {k: given[k] for k in ("x", "y") if "x" in given and "y" in given}
        done = screen_draw.screen_point(text=str(args["text"]), **near, **common)
    if not done.get("ok") and "x" in given and "y" in given:
        done = screen_draw.screen_point(**given, **common)
    return done


def run(
    goal: str, planner: Any, *, gate: Any = None, control: Any = None, wait: Callable[..., str] = wait_for_person,
) -> dict[str, Any]:
    """Guide the person through `goal` on this computer."""
    from . import remote_desktop as rd  # noqa: PLC0415

    steps: list[dict[str, Any]] = []

    def over(ok: bool, words: str, **more: Any) -> dict[str, Any]:
        screen_draw.screen_clear()
        if ok and words:
            screen_draw._speak(words, sun.settings())
        return {"ok": ok, "guided": True, "peer_id": "local:desktop", "steps": len(steps), "history": steps,
                "summary" if ok else "error": words, **more}

    if os.name != "nt":
        return over(False, overlay.ONLY_WINDOWS)
    if not sun.settings()["drawing"]:
        return over(False, "To show you, Orvima needs to draw on the screen. Turn that on in Settings.")

    history: list[dict[str, Any]] = []
    began, same, last = time.monotonic(), 0, ""

    def dropped() -> bool:
        return doing.halted() or bool(control is not None and control.interrupted())

    def told(tool: str, args: dict[str, Any], result: dict[str, Any]) -> None:
        history.append({"kind": "tool", "tool": tool, "args": args, "result": result})

    for _ in range(MOST_LOOKS):
        if control is not None:
            control.until_clear()
        if doing.halted() or (control is not None and control.stopped):
            return over(False, "Stopped by you.", cancelled=True)
        words = control.whole_goal() if control is not None else goal
        snap, looked_at = rd._look("local:desktop", history)
        if not snap.get("ok"):
            return over(False, f"Orvima can't see the screen just now: {snap.get('error', 'no picture')}")
        try:
            decision = planner.decide(_TEACH.format(goal=words), history, image_b64=snap.get("screenshot_b64") or None)
        except Exception as exc:  # noqa: BLE001 - whatever the AI service raised
            if dropped():
                continue
            return over(False, f"The AI did not answer: {exc}")
        if dropped():
            continue
        if decision.get("done"):
            return over(not decision.get("failed"), plain(decision.get("summary") or "That's it.", 240))

        if decision.get("tool") == "desktop_open":
            args = {k: v for k, v in (decision.get("args") or {}).items() if k in ("target", "browser")}
            allowed = gate is None or getattr(gate.check("desktop_open", args, plan=goal), "allowed", False)
            if not allowed:
                told("desktop_open", args, {"ok": False, "error": "Not opened. Show the user how to open it."})
                continue
            doing.now("desktop_open", args)
            result = rd.desktop_open(**args) if args.get("target") else {"ok": False, "error": "target is required"}
            told("desktop_open", args, result)
            steps.append({"step": len(steps) + 1, "tool": "desktop_open", "args": args, "result": result})
            if control is not None:
                control.did(steps[-1])
            time.sleep(0.8)  # a window that has just opened is still being drawn
            continue

        said = _as_pointing(decision)
        if not said:
            told(str(decision.get("tool")), {}, {
                "ok": False, "error": "You only show. Use screen_point on what the user should press or fill in."})
            continue
        if rd._front_changed(looked_at):
            told("screen_point", said, {"ok": False, "error": "Another window came to the front. Look again."})
            continue
        place = screen_draw.in_other_units(said, float(snap.get("scale_x") or 1), float(snap.get("scale_y") or 1))
        target = plain(said.get("text") or said.get("label"), 60).casefold()
        same = same + 1 if target == last else 1
        last = target
        if same > MOST_SAME:
            return over(False, f"I keep coming back to \u201c{plain(said.get('text') or said.get('label'), 60)}\u201d, "
                               "so I stopped. Tell me what you see and I'll try another way.")
        doing.now("screen_point")
        shown = _point(place)
        if not shown.get("ok"):
            told("screen_point", said, shown)
            continue
        doing.your_turn(plain(said.get("label") or said.get("say"), 44))
        steps.append({"step": len(steps) + 1, "tool": "screen_point", "args": said, "result": shown})
        if control is not None:
            control.did(steps[-1])
        left = STEP_SECONDS if control is not None else min(STEP_SECONDS, began + WHOLE_SECONDS - time.monotonic())
        came = wait(dropped, left, lambda place=place: _point(place, say=False))
        screen_draw.screen_clear()
        if came == "gave_up":
            return over(False, "Stopped by you.", cancelled=True)
        if came == "nothing":
            return over(False, "I stopped waiting. Ask me again when you want to carry on.")
        told("screen_point", said, {
            "ok": True, "then": "The user did something and the window changed. See in the new picture whether it was "
            "the right thing." if came == "did" else "The user spoke."})
    return over(False, "This took more steps than I can keep track of, so I stopped.")
