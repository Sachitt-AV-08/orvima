"""A job on this PC that you can talk to while it works.

    run = live.start("fill in the leave form for Friday")
    run.say("make it Monday instead")   # changes course at the next step
    run.say("wait")                     # hands the mouse back until "go on"
    run.say("stop")

Four rules hold whatever the model does:

- New words beat a decision already on its way. What the model chose before it
  heard you is thrown away, not carried out.
- Touching the mouse or keyboard hands the PC back at once. Nothing more is done
  until you say so, and then it looks at the screen again first.
- A step waiting for your OK is dropped the moment you say something else.
- Speech can stop, pause and steer, but never approve: a microphone mishears.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

from . import crew, device_approvals, google_apps, local_brain, own_cursor, step_notes, work_record
from . import remote_desktop as rd

MAX_STEPS = 60
#: Paused this long with nobody coming back, the run ends and frees the screen.
PAUSE_SECONDS = 30 * 60.0
KEEP = 20

_NAME = r"(?:(?:hey|hi|ok|okay)[\s,]+)?orvima\b[\s,.:!]*"
_STOP = {"stop", "stop it", "stop now", "cancel", "cancel it", "abort", "quit"}
_PAUSE = {"wait", "pause", "hold on", "hang on", "one second", "one moment", "let me"}
_GO = {"go on", "go ahead", "continue", "carry on", "resume", "keep going"}
_YES = {"yes", "yes do it", "approve", "allow", "allow it"}
_NO = {"no", "nope", "deny", "don't", "dont", "do not"}


def understand(text: str, *, spoken: bool = False) -> tuple[str, str]:
    """(what is meant, the words): stop, pause, go, yes, no, say or nothing.

    Heard words count as an instruction only when they start with Orvima's name;
    a room is full of talk that is not meant for it. Stop and wait always count.
    """
    words = " ".join((text or "").split())
    called = re.match(_NAME, words, re.I)
    bare = words[called.end():] if called else words
    plain = re.sub(r"[^\w' ]+", "", bare.replace("\u2019", "'")).strip().lower()
    plain = re.sub(r"^please | please$", "", plain)
    if not plain:
        return "nothing", ""
    if plain in _STOP:
        return "stop", bare
    if plain in _PAUSE:
        return "pause", bare
    if spoken and not called:
        return "nothing", ""
    if plain in _GO:
        return "go", bare
    if plain in _NO:
        return "no", bare
    if plain in _YES:
        return ("nothing", "") if spoken else ("yes", bare)
    return "say", bare


def _told(entry: dict[str, Any]) -> str:
    """One finished step in plain words. Never repeats what was typed."""
    tool, args, result = entry["tool"], entry.get("args") or {}, entry.get("result") or {}
    what = {
        "desktop_open": f"Open {args.get('target', '')}",
        "desktop_click": f"Click {args.get('target_label') or 'a spot on the screen'}",
        "desktop_type": f"Type {len(str(args.get('text', '')))} characters",
        "desktop_scroll": "Scroll",
        "screen_point": f"Show you: {args.get('label') or args.get('text') or 'where to press'}",
        "desktop_snapshot": "Look at the screen",
        "desktop_search_web": f"Search the web for {str(args.get('query', ''))[:60]}",
        "desktop_read_link": f"Read {str(args.get('url', ''))[:80]}",
    }.get(tool, "")
    if tool in google_apps.TOOL_NAMES:
        what = google_apps.told(args, tool)
    if tool == "desktop_hotkey":
        keys = args.get("keys") or ""
        what = f"Press {keys if isinstance(keys, str) else '+'.join(map(str, keys))}"
    return (what or tool) + ("" if result.get("ok") else f": did not work. {result.get('error', '')}".rstrip())


class LiveRun:
    def __init__(self, goal: str, *, planner: Any, gate: Any, peer_id: str = "local:desktop", home: Any = None,
                 opened: str = "") -> None:
        if gate is None:
            raise ValueError("a live run needs the approval gate on")
        self.id = uuid.uuid4().hex[:12]
        self.goal = goal
        self.peer_id = peer_id
        #: The window the user is talking from. It is never typed into.
        self.home = home
        self.status = "waiting"  # waiting, working, paused, needs_ok, done, failed, stopped
        self.note = ""
        self.approval_id = ""
        self.created = time.time()
        self.log: list[dict[str, Any]] = []
        self._planner_for, self._gate = planner, gate
        #: A small model on this computer, for steps the names of the buttons are enough for.
        self.quick: Any = None
        self._changed = threading.Condition()
        self._new: list[str] = []  # said, not yet acted on
        self._said: list[str] = []  # said and part of the job now
        #: Opened for this job already, while it was still being said.
        self.opened = opened
        self._before: list[str] = []  # finished jobs in this conversation
        self._stop = False
        self._busy = False
        self._record = ""
        self._add("you", goal)

    # ---------------------------------------------------------- the user --

    def start(self) -> LiveRun:
        with self._changed:
            self._begin()
        return self

    def _begin(self) -> None:
        self._record = work_record.begin(self.goal, "pc")
        self._busy, self._stop, self.status, self.note = True, False, "waiting", ""
        threading.Thread(target=self._work, daemon=True, name=f"live-{self.id}").start()

    def say(self, text: str, *, spoken: bool = False) -> dict[str, Any]:
        meant, words = understand(text, spoken=spoken)
        if meant == "nothing":
            return self.public()
        if meant == "stop":
            self.stop()
        elif meant == "pause":
            self.pause("Paused. Say go on when you are ready.")
        elif self.status == "needs_ok" and meant in ("yes", "no"):
            device_approvals.answer(self.approval_id, meant == "yes")
        elif meant in ("go", "yes"):
            self.resume()
        else:
            self._instruct(words)
        return self.public()

    def _instruct(self, words: str) -> None:
        with self._changed:
            self._add("you", words)
            if self._busy:
                self._new.append(words)
                if self.status == "paused":
                    self.status = "working"
            else:
                # The job is over, so this is the next one in the same conversation.
                self.goal, self._said, self._new, self.opened = words, [], [], ""
                self._begin()
            self._changed.notify_all()

    def pause(self, why: str = "Paused.") -> None:
        with self._changed:
            if self._busy and self.status in ("waiting", "working", "needs_ok"):
                self.status, self.note = "paused", why
                self._add("orvima", why)
            self._changed.notify_all()

    def resume(self) -> None:
        with self._changed:
            if self.status == "paused":
                self.status, self.note = "working", ""
            self._changed.notify_all()

    def stop(self, why: str = "Stopped by you.") -> None:
        with self._changed:
            if self._busy and not self._stop:
                self._stop, self.note = True, why
            self._changed.notify_all()

    def public(self) -> dict[str, Any]:
        with self._changed:
            return {
                "id": self.id, "goal": self.goal, "status": self.status, "note": self.note,
                "approval_id": self.approval_id, "created": self.created, "log": list(self.log),
            }

    # ----------------------------------------------------------- the run --

    @property
    def stopped(self) -> bool:
        return self._stop

    @property
    def said(self) -> list[str]:
        """What the user has added to this job, oldest first."""
        return list(self._said)

    def interrupted(self) -> bool:
        """Whether whatever is going on should be dropped now."""
        return self._stop or bool(self._new) or self.status == "paused"

    def until_clear(self) -> bool:
        """Wait out a pause and take in new words. True if the screen must be looked at again."""
        with self._changed:
            waited = False
            end = time.monotonic() + PAUSE_SECONDS
            while self.status == "paused" and not self._stop:
                waited = True
                if time.monotonic() > end:
                    self._stop, self.note = True, "Paused for half an hour, so it ended. Nothing more was done."
                    break
                self._changed.wait(0.5)
            heard = bool(self._new)
            self._said += self._new
            self._new = []
            return waited or heard

    def whole_goal(self) -> str:
        parts = [self.goal]
        if self._said:
            parts.append(
                "Since then the user has said this, newest last. Where it disagrees with the request, the newest "
                "wins:\n" + "\n".join(f"- {s}" for s in self._said)
            )
        if self.opened:
            parts.append(f"{self.opened.capitalize()} is open already and in front, so do not open it again.")
        if self._before:
            parts.append(
                "Already finished earlier in this conversation. Use it to understand the request; do not do it "
                "again:\n" + "\n".join(f"- {b}" for b in self._before[-5:])
            )
        return "\n\n".join(parts)

    def did(self, entry: dict[str, Any]) -> None:
        self._add("orvima", _told(entry))

    def ask(self, held: dict[str, Any]) -> dict[str, Any]:
        """Wait for a yes or no to one step. New words, a pause or a stop drop it."""
        with self._changed:
            if self.interrupted():
                device_approvals.answer(held["approval_id"], False, by_owner=False)
                return {"ok": False, "cancelled": True}
            asked = device_approvals.will_wait(held["approval_id"])
            self.status, self.approval_id, self.note = "needs_ok", held["approval_id"], held["reason"]
            self._add("orvima", f"Needs your OK: {_told({**held, 'result': {'ok': True}})}. {held['reason']}")
        answer = device_approvals.wait(held["approval_id"], self.interrupted, held=asked)
        with self._changed:
            self.approval_id = ""
            if self.status == "needs_ok":
                self.status, self.note = "working", ""
        return answer

    def _add(self, who: str, text: str) -> None:
        self.log.append({"at": time.time(), "who": who, "text": text})
        del self.log[:-200]

    def _work(self) -> None:
        with work_record.working_on(self._record):
            self._do_it()

    def _do_it(self) -> None:
        rd.TALKING_FROM.set(self.home)  # for this thread, which is this run's own
        over = threading.Event()
        try:
            screen = crew._LANES["screen"]
            while not screen.acquire(timeout=0.2):  # something else has the mouse
                if self._stop:
                    return self._finish({"cancelled": True})
            try:
                with self._changed:
                    if self.status == "waiting":
                        self.status = "working"
                threading.Thread(target=self._watch_escape, args=(over,), daemon=True).start()
                with step_notes.taking(self._record):  # saved before anyone is told that the job is over
                    outcome = rd.run_remote_brain_goal(
                        self.peer_id, self.goal, planner=self._planner_for(self.interrupted), gate=self._gate,
                        max_steps=MAX_STEPS, control=self, quick=self.quick,
                    )
            finally:
                screen.release()
        except Exception as exc:
            outcome = {"ok": False, "error": str(exc) or type(exc).__name__}
        finally:
            over.set()
            own_cursor.leave()
        self._finish(outcome)

    def _finish(self, outcome: dict[str, Any]) -> None:
        with self._changed:
            if self._stop or outcome.get("cancelled"):
                self.status, self.note = "stopped", self.note or "Stopped by you."
            else:
                self.status = "done" if outcome.get("ok") else "failed"
                self.note = str(outcome.get("summary") or outcome.get("error") or "")
            ended = "refused" if outcome.get("denied") and self.status == "failed" else self.status
            work_record.finish(self._record, {"status": ended, "summary": self.note})
            self._add("orvima", self.note)
            self._before.append(f"{self.goal}: {self.status}. {self.note}"[:500])
            self._busy = False
            if self._new and not self._stop:  # said in the last instant
                self.goal, self._said, self._new = " ".join(self._new), [], []
                self._begin()
            self._changed.notify_all()

    def _watch_escape(self, over: threading.Event) -> None:
        """Esc twice stops it even while the model is still thinking."""
        if self.peer_id not in ("local", "local:desktop"):
            return
        keys = rd._UserInterruptMonitor()
        while not over.wait(0.03):
            why = keys.check_interrupted()
            if why:
                return self.stop("Stopped: you pressed Esc twice.")


_RUNS: dict[str, LiveRun] = {}


def start(
    goal: str, *, planner: Callable[[Callable[[], bool]], Any] | None = None, gate: Any, home: Any = None,
    opened: str = "",
) -> LiveRun:
    own_brain = planner is None
    if planner is None:
        from .pool import PoolPlanner, shared_pool  # noqa: PLC0415

        pool = shared_pool()
        if not pool:
            raise ValueError("no AI keys saved. Add one with: orvima keys add gemini")

        def planner(stopped: Callable[[], bool]) -> Any:
            google = google_apps.ready()
            return PoolPlanner(
                pool, stopped=stopped,
                allowed_tools=rd.REMOTE_TOOL_NAMES | (google_apps.TOOL_NAMES if google else frozenset()),
                system_prompt=rd._LIVE_PROMPT,
            )

    run = LiveRun(goal, planner=planner, gate=gate, home=home, opened=opened)
    if own_brain:
        run.quick = local_brain.shared()
    _RUNS[run.id] = run
    for old in [r for r in _RUNS.values() if not r._busy and r is not run][: max(0, len(_RUNS) - KEEP)]:
        _RUNS.pop(old.id, None)
    return run.start()


def find(run_id: str) -> LiveRun | None:
    return _RUNS.get(run_id)


def recent() -> list[LiveRun]:
    return sorted(_RUNS.values(), key=lambda r: r.created, reverse=True)


def listen(run: LiveRun, *, hear: Callable[[], dict[str, Any]] | None = None) -> None:
    """Pass on what the microphone hears until the run is over. Blocks."""
    if hear is None:
        from .voice_call import voice_call_listen  # noqa: PLC0415

        def hear() -> dict[str, Any]:
            return voice_call_listen(duration=3.0)

    while run._busy:
        heard = hear()
        words = str(heard.get("transcript") or "")
        if not heard.get("ok") or words.startswith("[STT error"):
            run._add("orvima", f"The microphone does not work, so type instead. {heard.get('error') or words}")
            return
        run.say(words, spoken=True)
