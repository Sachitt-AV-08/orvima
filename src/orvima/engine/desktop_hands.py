"""The hands for this PC: windows, by the names Windows itself gives what is in them.

Everything that keeps the user's own windows safe is the code the PC loop already
uses. It is called here, not written again.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .. import controls, front_window, hand, local_brain, own_cursor, proof
from .. import remote_desktop as pc
from .contract import Meaning, Part, Step, View

_BOXES = ("text box", "number box", "cell")
_TOOLS = ("desktop_open", "desktop_click", "desktop_type", "desktop_hotkey", "desktop_scroll", "desktop_snapshot")
_THEIRS = "Nothing was done: that window is the user's own and this job is not about it. Open what the job needs first."
_MOVED = "Another window came to the front, so nothing was done. Look again."
_GONE = "The window this job was working in is gone, and another one of the user's is in front. Nothing was done in it."

#: Says whether the job is finished, from the goal and what changed: the second key, next to the rules in `proof`.
Sure = Callable[[str, str], bool]


class DesktopHands:
    """Use as `with DesktopHands(goal) as hands`: what one job leaves alone does not count for the next."""

    def __init__(self, goal: str, *, sure: Sure | None = None) -> None:
        self._goal, self._sure = goal, sure
        self._place: Any = None
        self._front: front_window.Window | None = None  # in the last look
        self._snap: dict[str, Any] = {}
        self._box = ""  # what has the keyboard, when a step put it there
        self._pressed: set[str] = set()  # without the mouse
        self._first: dict[int, tuple[str, tuple[Part, ...], list[str] | None]] = {}  # each window as it was found
        self._alone: Any = None

    def __enter__(self) -> DesktopHands:
        self._alone = pc.LEFT_ALONE.set(None)
        return self

    def __exit__(self, *_: object) -> None:
        pc.LEFT_ALONE.reset(self._alone)

    # ------------------------------------------------------------- seeing --

    def look(self) -> View:
        front = front_window.front_window()
        if self._place is None:
            self._place = pc._Place(front)
            if front is not None and not pc._is_about(self._goal, front):
                pc.LEFT_ALONE.set(front)
        elif self._place.strayed(front):
            if not front_window.go_back_to(self._place.home):
                raise RuntimeError(_GONE)
            front = front_window.front_window()
        snap = pc.desktop_snapshot()
        if not snap.get("ok"):
            raise RuntimeError(str(snap.get("error") or "The screen could not be read."))
        if pc._front_changed(front):
            raise RuntimeError(_MOVED)  # the picture and the window would not belong together
        snap["front_title"] = pc._title(front)
        self._front, self._snap = front, snap
        parts = tuple(
            Part(c.name, c.kind, c.state, ref=",".join(map(str, c.middle))) for c in snap.get("controls") or [])
        if front is not None and parts and front.handle not in self._first:
            self._first[front.handle] = (front.title, parts, controls.words(front.handle))
        return View("pc:" + front_window.app_of(front), snap["front_title"], parts, pc._brain_view(snap))

    # ------------------------------------------------------------- acting --

    def judged(self, step: Step) -> dict[str, Any]:
        args = {k: v for k, v in step.args.items() if k not in ("user_requested", "peer_id")}
        if step.tool in front_window.AIMED_TOOLS and pc._front_changed(self._front):
            # Saying yes on this PC puts the page or window it was said in in front.
            if not front_window.go_back_to(self._front):
                raise RuntimeError(front_window.LOST)
        return self._aimed(args)[0] if step.tool == "desktop_click" else args

    def do(self, step: Step) -> dict[str, Any]:
        try:
            return self._do(step)
        except Exception as exc:  # noqa: BLE001 - the engine is told, it does not break
            return {"ok": False, "error": f"{step.tool} failed: {exc}"}

    def _do(self, step: Step) -> dict[str, Any]:
        tool, args = step.tool, {k: v for k, v in step.args.items() if k not in ("user_requested", "peer_id")}
        if tool not in _TOOLS:
            return {"ok": False, "error": f"unknown desktop tool {tool!r}"}
        if tool in front_window.AIMED_TOOLS and (why := self._not_here()):
            return {"ok": False, "error": why}
        label = ""
        if tool == "desktop_click":
            args, why = self._aimed(args)
            label = str(args.get("target_label") or "")
            if not why and self._place.shuts(self._goal, label, args.get("y"), self._front, self._snap):
                why = "That shuts the user's own window, and the goal does not ask for it."
            if why:
                return {"ok": False, "error": why}
        elif tool == "desktop_open":
            args["target"] = args.get("target") or args.get("app") or args.get("url") or args.get("name") or ""
        for key, scale in (("x", "scale_x"), ("y", "scale_y")):
            if tool in ("desktop_click", "desktop_scroll") and args.get(key) is not None:
                args[key] = round(float(args[key]) * float(self._snap.get(scale) or 1.0))
        quietly = bool(label) and own_cursor.wanted() and pc._plain_click(args) and label not in self._pressed
        with hand.using(label if quietly else "") as own:
            result = getattr(pc, tool)(**args)
        if own.pressed:
            self._pressed.add(label)  # when it is asked for again it changed nothing, so then the mouse does it
        self._place.did(tool, args)
        self._remember_box(tool, args, label)
        alone = pc.LEFT_ALONE.get()
        if tool == "desktop_open" and result.get("window_in_front") and alone is not None and pc._in_front(alone):
            pc.LEFT_ALONE.set(None)  # it opened in that same window, as a page in the browser does
        return dict(result)

    def _not_here(self) -> str:
        """Why nothing may be pressed or typed at this moment. Empty when it may."""
        if self._place is None:
            return "Look first."
        alone = pc.LEFT_ALONE.get()
        if alone is not None and pc._in_front(alone):
            return _THEIRS
        if front_window.approval_page_in_front():
            return pc.APPROVAL_PAGE_REFUSED
        now = front_window.front_window()
        # Not known is not the same as unchanged.
        return _MOVED if now is None or self._front is None or now.handle != self._front.handle else ""

    def _aimed(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """The click as a place, with the name Windows gives what is there at this moment."""
        now = {**self._snap, "controls": controls.on_screen(self._front) if self._front else []}
        return pc._aim(args, now)

    def _remember_box(self, tool: str, args: dict[str, Any], label: str) -> None:
        if tool == "desktop_click":
            kinds = [c.kind for c in self._snap.get("controls") or [] if c.name == label]
            self._box = label if len(kinds) == 1 and kinds[0] in _BOXES else ""
        elif tool == "desktop_open" or args.get("submit"):
            self._box = ""

    # ------------------------------------------------------ in plain words --

    def meaning(self, step: Step, view: View) -> Meaning:
        args = step.args
        if step.tool in ("desktop_snapshot", "desktop_scroll"):
            return Meaning("read")
        if step.tool == "desktop_open":
            extra = args.get("browser") or args.get("play")
            name = str(args.get("target") or args.get("app") or args.get("url") or args.get("name") or "")
            return Meaning("other" if extra else "open", name)
        if step.tool == "desktop_hotkey":
            keys = args.get("keys") or ""
            return Meaning("keys", (keys if isinstance(keys, str) else "+".join(map(str, keys))).lower())
        if step.tool == "desktop_type":
            kind = next((p.kind for p in view.parts if p.name == self._box), "")
            return Meaning("other" if args.get("submit") else "write", self._box, str(args.get("text") or ""), kind)
        if step.tool == "desktop_click" and pc._plain_click(dict(args)):
            name = str(pc._aim(dict(args), self._snap)[0].get("target_label") or "")
            same = [p for p in view.parts if p.name == name]
            return Meaning("press", name if len(same) == 1 else "", part=same[0].kind if len(same) == 1 else "")
        return Meaning("other")

    def aim(self, meaning: Meaning, view: View) -> Step | None:
        if meaning.kind == "read":
            return Step("desktop_snapshot")
        if meaning.kind == "open" and meaning.name:
            return Step("desktop_open", {"target": meaning.name})
        if meaning.kind == "keys" and meaning.name:
            return Step("desktop_hotkey", {"keys": meaning.name})
        same = [p for p in view.parts if p.name == meaning.name and meaning.name]
        if len(same) != 1 or same[0].kind != meaning.part:
            return None
        if meaning.kind == "press":
            return Step("desktop_click", {"name": meaning.name})
        # Letters go to whatever has the keyboard, so only right after its box was pressed.
        if meaning.kind == "write" and self._box == meaning.name:
            return Step("desktop_type", {"text": meaning.text})
        return None

    # ------------------------------------------------------------- proving --

    def missing(self, done: list[tuple[Step, Meaning]], view: View) -> str:
        return proof.missing(_told(done), _controls(view.parts))

    def proved(self, done: list[tuple[Step, Meaning]], before: View, after: View) -> bool:
        """Two keys, as in the PC loop: the strict rules, and whoever `sure` asks. One alone is not enough."""
        if self._sure is None or self._front is None or self._front.handle not in self._first:
            return False
        title, parts, words = self._first[self._front.handle]
        now = controls.words(self._front.handle)
        if title != self._front.title or words is None or now is None:
            return False
        steps, was, held = _told(done), _controls(parts), _controls(after.parts)
        fresh = [w for w in now if w not in words]
        return bool(
            proof.nothing_left_out(self._goal, steps, was, title)
            and proof.left_its_marks(steps, was, held, fresh, local_brain.SETTLES)
            and self._sure(self._goal, proof.told(was, held, fresh))
        )


def _controls(parts: tuple[Part, ...]) -> list[controls.Control]:
    return [controls.Control(p.name, p.kind, (0, 0, 0, 0), (), p.state) for p in parts]


def _told(done: list[tuple[Step, Meaning]]) -> list[dict[str, Any]]:
    """The steps as `proof` reads them. All of them worked: the engine keeps no others."""
    return [
        {"tool": step.tool, "result": {"ok": True},
         "args": {**step.args, "target_label": meaning.name} if meaning.kind == "press" else dict(step.args)}
        for step, meaning in done
        if step.tool != "desktop_snapshot"
    ]
