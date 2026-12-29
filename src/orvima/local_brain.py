"""Small steps decided on this computer's own graphics card.

A free service makes every step wait in its queue for a second or more. When the
names of the buttons are enough, a model that already runs here answers in about
half a second, has no limit, and the names never leave the computer. It is
smaller, so its answer is only used when it fits what is on the screen;
otherwise the usual services are asked.

It is used by itself when Ollama has a fitting model and the graphics card has
room for all of it. ORVIMA_LOCAL_BRAIN names a model, or "off" turns this off.
"""

from __future__ import annotations

import os
import re
import threading
import time
from collections.abc import Iterable
from typing import Any

from . import controls
from .controls import Control
from .planner import MAX_THEN, LLMPlanner

SETTING = "ORVIMA_LOCAL_BRAIN"
BASE = "http://127.0.0.1:11434"
#: Big enough to be right, small enough for a laptop's graphics card.
SMALLEST, LARGEST = 4.0, 14.0
#: It is here to be quick. Later than this, a service would have answered.
CALL_SECONDS = 4.0
LOAD_SECONDS = 120.0
KEEP = "10m"
KEEP_SECONDS = 9 * 60
TOOLS = frozenset(
    {"desktop_click", "desktop_type", "desktop_hotkey", "desktop_open", "desktop_snapshot", "desktop_search_web"}
)

#: Words that ask for Enter.
_ENTER = re.compile(r"\b(press|hit|and|then) enter\b|\bsubmit\b", re.IGNORECASE)
_SEARCH_BOX = re.compile(r"search|address", re.IGNORECASE)

_PROMPT = """You work a Windows computer for its user, one small batch of steps at a time.
Reply with one JSON object only.
A step: {"tool": "...", "args": {...}, "then": [{"tool": "...", "args": {...}}, ...]}. "then" holds up to 4 more steps.
All done: {"done": true, "summary": "..."}

Tools:
desktop_click {"name": "..."}  presses the thing with exactly this name from Elements
desktop_type {"text": "..."}  types into the box that was clicked last; add "submit": true only if Enter is needed
desktop_hotkey {"keys": "ctrl+a"}
desktop_open {"target": "..."}  opens an app or a web address
desktop_search_web {"query": "..."}  finds a fact on the web, without a browser
desktop_snapshot {}  asks for a picture, when the names are not enough to know what to do

Rules:
- Before every desktop_type, click the box it goes in. Two boxes need: click, type, click, type.
- Use names from Elements only. After opening a menu you may name the item you expect in it.
- History shows what is already done. Never do it again.
- Leave out saving, sending or closing unless the goal asks for it.

Example. Goal: put Ravi in First name and Pune in Town. Elements: "First name" text box | "Town" text box | "OK" button
{"tool":"desktop_click","args":{"name":"First name"},"then":[{"tool":"desktop_type","args":{"text":"Ravi"}},\
{"tool":"desktop_click","args":{"name":"Town"}},{"tool":"desktop_type","args":{"text":"Pune"}}]}"""


def _get(path: str, body: dict[str, Any] | None = None, timeout: float = 2.0) -> dict[str, Any]:
    import httpx  # noqa: PLC0415

    done = httpx.post(BASE + path, json=body, timeout=timeout) if body else httpx.get(BASE + path, timeout=timeout)
    done.raise_for_status()
    return done.json()


def _size(model: dict[str, Any]) -> float:
    found = re.match(r"([\d.]+)B$", str((model.get("details") or {}).get("parameter_size") or ""))
    return float(found[1]) if found else 0.0


def pick(models: Iterable[dict[str, Any]], wanted: str = "") -> str:
    """The model to use: the one named, else the smallest that is big enough and runs here, not in a cloud."""
    fit = [
        m for m in models
        if m.get("size", 0) > 1e8 and "cloud" not in str(m.get("name"))
        and "completion" in (m.get("capabilities") or ["completion"])
    ]
    if wanted:
        return next((m["name"] for m in fit if m["name"] in (wanted, f"{wanted}:latest")), "")
    fit = [m for m in fit if SMALLEST <= _size(m) <= LARGEST and "qwen" in str((m.get("details") or {}).get("family"))]
    return min(fit, key=_size)["name"] if fit else ""


def checked(
    decision: dict[str, Any], seen: list[Control], after_click: bool, goal: str = ""
) -> dict[str, Any] | None:
    """The part of an answer that fits the screen, or None when its first step does not."""
    if decision.get("done"):
        return decision  # looked at again with a picture before it counts
    kept: list[dict[str, Any]] = []
    in_box = after_click
    box = ""
    opened = False  # a click may have opened something, so new names are possible
    for row in [decision, *(decision.get("then") or [])][: MAX_THEN + 1]:
        tool, args = row.get("tool"), row.get("args") or {}
        if tool not in TOOLS:
            break
        if tool == "desktop_click":
            there, _why = controls.find(str(args.get("name") or args.get("target_label") or ""), seen)
            if there is None and not opened:
                break
            in_box = there is None or there.kind in ("text box", "number box")
            box = there.name if there else ""
            opened = opened or (there is not None and there.kind in ("menu item", "button", "tab"))
            args = {"name": there.name if there else str(args.get("name") or args.get("target_label"))}
        elif tool == "desktop_type":
            if not in_box or not str(args.get("text") or ""):
                break
            # It adds Enter too readily, and Enter can send. Left out, a missing one is seen and pressed later.
            enter = bool(args.get("submit") and (_ENTER.search(goal) or _SEARCH_BOX.search(box)))
            args = {"text": str(args["text"]), **({"submit": True} if enter else {})}
            in_box = False
        kept.append({"tool": tool, "args": args})
        if tool in ("desktop_open", "desktop_snapshot", "desktop_search_web"):
            break  # what comes next has to be seen first
    if not kept:
        return None
    return {**kept[0], "then": kept[1:]} if kept[1:] else kept[0]


class LocalBrain:
    """Gets a model ready behind the work, and answers once it is."""

    def __init__(self) -> None:
        self.model = ""
        self._ready = threading.Event()
        self._misses = 0
        self._used = float("-inf")

    def warm(self) -> LocalBrain:
        """Load the model without holding anything up."""
        if os.environ.get(SETTING, "").strip().lower() not in ("off", "0", "no", "false"):
            threading.Thread(target=self._load, daemon=True, name="local-brain").start()
        return self

    def _load(self) -> None:
        try:
            wanted = os.environ.get(SETTING, "").strip()
            model = pick(_get("/api/tags").get("models") or [], wanted)
            if not model:
                return
            _get("/api/chat", self._ask(model, "Goal: say you are ready"), LOAD_SECONDS)
            running = next((m for m in _get("/api/ps").get("models") or [] if m.get("name") == model), {})
            # Partly on the processor it is slower than the services it is meant to beat.
            if running and running.get("size_vram", 0) >= 0.98 * running.get("size", 1):
                self.model, self._used = model, time.monotonic()
                self._ready.set()
            else:
                _get("/api/chat", {"model": model, "messages": [], "keep_alive": 0}, 10.0)  # give the memory back
        except Exception:  # noqa: BLE001 - no Ollama, or no room: the services answer as before
            return

    @property
    def ready(self) -> bool:
        return self._ready.is_set() and self._misses < 3

    @staticmethod
    def _ask(model: str, text: str) -> dict[str, Any]:
        return {
            "model": model, "stream": False, "think": False, "format": "json", "keep_alive": KEEP,
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 260},
            "messages": [{"role": "system", "content": _PROMPT}, {"role": "user", "content": text}],
        }

    def decide(self, goal: str, history: list[dict], seen: list[Control]) -> dict[str, Any] | None:
        """The next steps, or None when the services should be asked."""
        if not self.ready:
            return None
        transcript, screen = LLMPlanner._render(history)
        text = f"Goal: {goal}\n\nHistory:\n{transcript or 'nothing yet'}\n\nOn the screen now:\n{screen}"
        try:
            answer = _get("/api/chat", self._ask(self.model, text), CALL_SECONDS).get("message") or {}
            said = LLMPlanner._parse(answer.get("content", ""), allowed_tools=TOOLS)
            decision = checked(said, seen, _clicked_last(history), goal)
        except Exception:  # noqa: BLE001 - late, or not an answer
            decision = None
        self._misses = 0 if decision else self._misses + 1
        self._used = time.monotonic()
        return decision


_shared = LocalBrain()


def shared() -> LocalBrain:
    """The one for this process. Asking for it gets the model ready, or keeps it so."""
    if time.monotonic() - _shared._used > KEEP_SECONDS:  # not loaded yet, or let go again
        _shared._ready.clear()
        _shared.warm()
    _shared._misses = 0
    return _shared


def _clicked_last(history: list[dict]) -> bool:
    steps = [h for h in history if h.get("kind") == "tool" and h.get("tool") != "desktop_snapshot"]
    return bool(steps) and steps[-1].get("tool") == "desktop_click" and bool((steps[-1].get("result") or {}).get("ok"))
