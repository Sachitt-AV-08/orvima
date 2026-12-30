"""The hands for this PC: windows, by the names Windows itself gives what is in them.

Everything that keeps the user's own windows safe is the code the PC loop already
uses. It is called here, not written again.
"""

from __future__ import annotations

import inspect
import re
import time
from collections.abc import Callable, Mapping
from typing import Any

from .. import controls, front_window, hand, local_brain, own_cursor, proof
from .. import remote_desktop as pc
from .contract import Meaning, Part, Step, View
from .said import said

_BOXES = ("text box", "number box", "cell")
_TOOLS = ("desktop_open", "desktop_click", "desktop_type", "desktop_hotkey", "desktop_scroll", "desktop_snapshot",
          "desktop_search_web", "desktop_read_link")
_THEIRS = "Nothing was done: that window is the user's own and this job is not about it. Open what the job needs first."
_ELSE = "What is there changed while this was being checked, so nothing was pressed. Look again."
_AWAY = "Another window came to the front, so I stopped. Nothing was done in it."
_KEEPS_BOX = re.compile(
    r"(ctrl|shift|ctrl\+shift)\+(a|c|v|x|z|y|home|end|left|right)|home|end|left|right|backspace|delete")
_MOVED = "Another window came to the front, so nothing was done. Look again."

#: How often a look is tried while windows are still coming up.
TRIES = 3

#: Says whether the job is finished, from the goal and what changed: the second key, next to the rules in `proof`.
Sure = Callable[[str, str], bool]


class _Moved(RuntimeError):
    """Another window came up during the look."""


class DesktopHands:
    """Use as `with DesktopHands(goal) as hands`: what one job leaves alone does not count for the next."""

    def __init__(self, goal: str, *, sure: Sure | None = None, opened: bool = False) -> None:
        self._opened = opened  # what is in front was opened for this job while its words were still being said
        self.goal, self._sure = goal, sure  # the goal may be said anew while it works
        self._place: Any = None
        self._front: front_window.Window | None = None  # in the last look
        self._snap: dict[str, Any] = {}
        self._asked_at: dict[str, Any] = {}  # the look that was judged
        self._pictures: list[tuple[View, dict[str, Any]]] = []  # the last looks, to see what moved since a plan
        self._box = ""  # what has the keyboard, when a step put it there
        self._pressed: dict[str, dict[str, Any]] = {}  # without the mouse, and what the screen was then
        self._first: dict[int, tuple[str, tuple[Part, ...], list[str] | None]] = {}  # each window as it was found
        self._alone: Any = None
        self._asked: tuple[Step, dict[str, Any]] | None = None  # the last step the gate was asked about, and as what
        self.away = False  # a window of the user's is in front, so nothing was looked at
        self.quiet = False  # the last step did not use the mouse

    def __enter__(self) -> DesktopHands:
        self._alone, self._displays = pc.LEFT_ALONE.set(None), pc._DISPLAYS.set(controls.Displays())
        return self

    def __exit__(self, *_: object) -> None:
        pc.LEFT_ALONE.reset(self._alone)
        pc._DISPLAYS.reset(self._displays)

    @property
    def front(self) -> front_window.Window | None:
        """The window of the last look."""
        return self._front

    @property
    def snap(self) -> Mapping[str, Any]:
        """The last look as `desktop_snapshot` gave it, with the picture and the names."""
        return self._snap

    def go_home(self) -> bool:
        """Bring the job's own window to the front again. Only after the user said to go on."""
        home = self._place.home if self._place is not None else None
        self.away = False
        return home is None or bool(front_window.go_back_to(home))

    # ------------------------------------------------------------- seeing --

    def look(self) -> View:
        for _ in range(TRIES - 1):
            try:
                return self._look()
            except _Moved:  # a window that was just coming up
                time.sleep(0.2)
        return self._look()

    def glance(self) -> View:
        """Only the names, between two steps in one window that has them. Anything else is a whole look."""
        old, front = self._snap, self._front
        if front is None or self._few_names(old.get("controls") or []) or pc._front_changed(front):
            return self.look()
        listed = controls.on_screen(front)
        now = front_window.front_window()
        if self._few_names(listed) or now is None or (now.handle, now.title) != (front.handle, front.title):
            return self.look()
        self._place._opened = self._place._meant = False
        self._snap = {**{k: v for k, v in old.items() if k not in ("screenshot_b64", "screen_text")},
                      "controls": listed}
        parts = tuple(Part(c.name, c.kind, c.state, ref=",".join(map(str, c.middle))) for c in listed)
        return View("pc:" + front_window.app_of(front), old["front_title"], parts, {})

    def _look(self) -> View:
        front = front_window.front_window()
        if self._place is None:
            self._place = pc._Place(front)
            if front is not None and not self._opened and not pc._is_about(self.goal, front):
                pc.LEFT_ALONE.set(front)
        elif self._not_ours(front):
            self.away = True
            raise RuntimeError(_AWAY)  # the user may be working there: it is not pulled away from them
        else:
            self._place.take(front)
        self._place._opened = self._place._meant = False  # what came up because of the last step is known now
        snap = pc.desktop_snapshot()
        if not snap.get("ok"):
            raise RuntimeError(str(snap.get("error") or "The screen could not be read."))
        if pc._front_changed(front):
            raise _Moved(_MOVED)  # the picture and the window would not belong together
        snap["front_title"], snap["display"] = pc._title(front), pc._display(snap, front)
        self._front, self._snap = front, snap
        parts = tuple(
            Part(c.name, c.kind, c.state, ref=",".join(map(str, c.middle))) for c in snap.get("controls") or [])
        if front is not None and parts and front.handle not in self._first:
            self._first[front.handle] = (front.title, parts, controls.words(front.handle))
        view = View("pc:" + front_window.app_of(front), snap["front_title"], parts, pc._brain_view(snap))
        self._pictures = [*self._pictures[-11:], (view, snap)]
        return view

    def still(self, step: Step, since: View) -> bool:
        """Whether a step without a name would still go where it was planned to go."""
        old = next((snap for view, snap in self._pictures if view is since), None)
        args = dict(step.args)
        if step.tool == "desktop_type":  # into what the step before clicked, in that same window: `do` looks at that
            return not self._box and old is not None and self._few_names(old.get("controls") or [])
        return (step.tool == "desktop_click" and old is not None and self._few_names(old.get("controls") or [])
                and args.get("x") is not None and args.get("y") is not None
                and not pc._screen_moved(old, self._snap, args))

    @staticmethod
    def _few_names(listed: Any) -> bool:
        """An app that draws its own buttons: Windows knows next to nothing of them."""
        return len(listed) < pc.ENOUGH_NAMES

    # ------------------------------------------------------------- acting --

    def refuses(self, step: Step) -> str:
        """Why this step is out of the question here, so that nobody is even asked for a yes."""
        alone = pc.LEFT_ALONE.get()
        return _THEIRS if step.tool in front_window.AIMED_TOOLS and alone is not None and pc._in_front(alone) else ""

    def judged(self, step: Step) -> dict[str, Any]:
        args = {k: v for k, v in step.args.items() if k not in ("user_requested", "peer_id")}
        again = self._asked is not None and self._asked[0] is step
        if again and step.tool in front_window.AIMED_TOOLS and pc._front_changed(self._front):
            # Asked a second time: there was a yes, and saying it on this PC puts the page it was said on in front.
            if not front_window.go_back_to(self._front):
                raise RuntimeError(front_window.LOST)
        if step.tool == "desktop_click":
            args = self._aimed(args)[0]
            if again and pc._screen_moved(self._asked_at, self._snap, args):
                args["changed"] = True  # so it is not what was agreed to
        if not again:
            self._asked_at = self._snap
        self._asked = (step, args)
        return dict(args)

    def do(self, step: Step) -> dict[str, Any]:
        try:
            return self._do(step)
        except Exception as exc:  # noqa: BLE001 - the engine is told, it does not break
            return {"ok": False, "error": f"{step.tool} failed: {exc}"}

    def _do(self, step: Step) -> dict[str, Any]:
        tool, args = step.tool, {k: v for k, v in step.args.items() if k not in ("user_requested", "peer_id")}
        run = next((fn for fn in pc.REMOTE_TOOLS if fn.__name__ == tool), None)  # the one list of what may touch the PC
        if tool not in _TOOLS or run is None:
            return _not_done(f"unknown desktop tool {tool!r}")
        if tool in front_window.AIMED_TOOLS and (why := self._not_here()):
            return _not_done(why)
        label = ""
        if tool == "desktop_click":
            args, why = self._aimed(args)
            label = str(args.get("target_label") or "")
            if not why and self._place.shuts(self.goal, label, args.get("y"), self._front, self._snap):
                why = "That shuts the user's own window, and the goal does not ask for it."
            if not why and self._asked is not None and self._asked[0] is step and args != self._asked[1]:
                why = _ELSE  # only what was judged may be pressed
            if why:
                return _not_done(why)
        elif tool == "desktop_open":
            args["target"] = args.get("target") or args.get("app") or args.get("url") or args.get("name") or ""
        for key, scale in (("x", "scale_x"), ("y", "scale_y")):
            if tool in ("desktop_click", "desktop_scroll") and args.get(key) is not None:
                args[key] = round(float(args[key]) * float(self._snap.get(scale) or 1.0))
        known = any(c.name == label for c in self._snap.get("controls") or [])
        quietly = known and own_cursor.wanted() and pc._plain_click(args) and not (
            label in self._pressed and pc._same_picture(self._pressed[label], self._snap))
        with hand.using(label if quietly else "") as own:
            takes = inspect.signature(run).parameters
            result = run(**{k: v for k, v in args.items() if k in takes})
        self.quiet = bool(own.pressed) or own_cursor.wanted() and tool in ("desktop_type", "desktop_hotkey")
        if own.pressed:
            self._pressed[label] = self._snap  # asked for again with nothing changed: then the mouse does it
        if result.get("ok"):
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
        # The title too: another tab of one browser is the same window.
        return "" if self._front is not None and front_window._same(now, self._front) else _MOVED

    def _not_ours(self, front: front_window.Window | None) -> bool:
        """Whether a window the last step did not bring up is in front."""
        place = self._place
        if place.home is None or front is None or front.handle in place._here or place._opened:
            return False
        return place.theirs(front)

    def _aimed(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """The click as a place, with the name Windows gives what is there at this moment."""
        listed = controls.on_screen(self._front) if self._front else []
        aimed, why = pc._aim(args, {**self._snap, "controls": listed})
        if not any(c.name == aimed.get("target_label") for c in listed) and not self._few_names(listed):
            aimed.pop("target_label", None)  # the AI's own word for it. Without a name the gate asks a person
        return aimed, why

    def _remember_box(self, tool: str, args: dict[str, Any], label: str) -> None:
        if tool == "desktop_click":
            kinds = [c.kind for c in self._snap.get("controls") or [] if c.name == label]
            self._box = label if len(kinds) == 1 and kinds[0] in _BOXES else ""
        elif tool == "desktop_open" or args.get("submit"):
            self._box = ""
        elif tool == "desktop_hotkey" and not _KEEPS_BOX.fullmatch(_keys(args)):
            self._box = ""  # Tab goes to another box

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
            return Meaning("keys", _keys(args))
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
        if title != self._front.title or proof._LEAVE.search(self.goal) or not said(self.goal, done, parts, title):
            return False  # asked first, for it costs nothing: this is looked at after each step
        now = controls.words(self._front.handle)
        if words is None or now is None:
            return False
        steps, was, held = _told(done), _controls(parts), _controls(after.parts)
        fresh = [w for w in now if w not in words]
        return bool(
            proof.nothing_left_out(self.goal, steps, was, title)
            and proof.left_its_marks(steps, was, held, fresh, local_brain.SETTLES)
            and self._sure(self.goal, proof.told(was, held, fresh))
        )


def _not_done(why: str) -> dict[str, Any]:
    return {"ok": False, "nothing_done": True, "error": why}


def _keys(args: Mapping[str, Any]) -> str:
    keys = args.get("keys") or ""
    return (keys if isinstance(keys, str) else "+".join(map(str, keys))).lower().replace(" ", "")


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
