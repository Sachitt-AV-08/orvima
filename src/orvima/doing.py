"""What Orvima is doing right now, in a few plain words, and a way to stop it.

The sun by the edge of the screen shows this while Orvima's window is away. Nothing here acts: it keeps notes of
runs that are going on, and passes a stop on to them. It can never say yes to anything.
"""

from __future__ import annotations

import contextvars
import functools
import logging
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger("orvima.doing")
KEEP = 20
#: How a run can end. "held" ended because a step needs a yes; the run goes on from there under a new note.
ENDS = ("done", "failed", "stopped", "held")


def plain(text: Any, most: int = 60) -> str:
    """One line of ordinary text: no control characters, nothing that turns the writing around, not too long."""
    kept = "".join(
        " " if ch.isspace() else ch for ch in str(text or "")
        # Joiners shape Indian scripts and emoji, so those two stay.
        if ch.isspace() or ch in "\u200c\u200d" or not unicodedata.category(ch).startswith("C")
    )
    line = " ".join(kept.split())
    return line if len(line) <= most else line[: most - 1].rstrip() + "\u2026"


@dataclass
class Job:
    words: str
    #: Asks the run to stop, or None for work that cannot be stopped halfway.
    stop: Callable[[], None] | None = None
    #: A live run, which can also be paused.
    control: Any = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    state: str = "working"
    changed: float = field(default_factory=time.monotonic)
    halted: threading.Event = field(default_factory=threading.Event)
    opened: bool = False  # it has opened an app on this PC

    def row(self) -> dict[str, Any]:
        paused = self.state == "working" and getattr(self.control, "status", "") == "paused"
        return {
            "id": self.id, "words": "Paused. It is yours" if paused else self.words, "state": self.state,
            "changed": self.changed, "can_stop": self.stop is not None and self.state == "working",
        }


_LOCK = threading.Lock()
_JOBS: dict[str, Job] = {}
_MINE: contextvars.ContextVar[Job | None] = contextvars.ContextVar("orvima_doing", default=None)


def _begin(job: Job) -> Job:
    with _LOCK:
        _JOBS[job.id] = job
        ended = [j.id for j in _JOBS.values() if j.state != "working"]
        for old in ended[: max(0, len(_JOBS) - KEEP)]:
            del _JOBS[old]
    return job


def _end(job: Job, state: str) -> None:
    job.state, job.changed = state, time.monotonic()


@contextmanager
def job(words: str) -> Iterator[Job]:
    """Work that takes a while and cannot be stopped, such as making a picture."""
    mine = _begin(Job(plain(words)))
    try:
        yield mine
    except BaseException:
        _end(mine, "failed")
        raise
    if mine.state == "working":
        _end(mine, "done")


def _how_it_ended(result: Any) -> str:
    if not isinstance(result, dict):
        return "done"
    if result.get("blocked_by_sentinel"):
        return "held"
    if result.get("cancelled") or result.get("aborted_by_user"):
        return "stopped"
    return "done" if result.get("ok") else "failed"


def shown(run: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    """Keep a note of a run on this PC: `run(peer_id, goal, ..., control=None, dry_run=False)`."""

    @functools.wraps(run)
    def noted(peer_id: str, goal: str, **options: Any) -> dict[str, Any]:
        if options.get("dry_run"):
            return run(peer_id, goal, **options)
        control = options.get("control")
        mine = Job(plain(goal), control=control)
        mine.stop = control.stop if control is not None else mine.halted.set
        _begin(mine)
        before = _MINE.set(mine)
        try:
            result = run(peer_id, goal, **options)
        except BaseException:
            _end(mine, "failed")
            raise
        finally:
            _MINE.reset(before)
        _end(mine, _how_it_ended(result))
        return result

    return noted


#: Called when a run is about to open its first app on this PC, before it does. Orvima's window makes room then.
before_opening: list[Callable[[], None]] = []


def now(tool: str, args: dict[str, Any] | None = None) -> None:
    """The run this is called from is about to do this."""
    mine = _MINE.get()
    if mine is None:
        return
    mine.words = words_for(tool, args)
    here = str((args or {}).get("peer_id") or "local") in ("local", "local:desktop")
    if tool == "desktop_open" and here and not mine.opened:
        mine.opened = True
        for tell in list(before_opening):
            try:
                tell()
            except Exception:  # noqa: BLE001 - the job matters more than the window
                log.warning("Orvima's window did not make room", exc_info=True)


def your_turn(what: str) -> None:
    """The run this is called from is waiting for the person to do this."""
    mine = _MINE.get()
    if mine is not None:
        mine.words = plain(f"Your turn: {what}" if what else "Your turn")


def halted() -> bool:
    """Whether the run this is called from was asked to stop from the sun."""
    mine = _MINE.get()
    return mine is not None and mine.halted.is_set()


def _place(target: str) -> str:
    """"https://www.example.com/a?b" as "example.com"; an app's name as it is."""
    host = urlsplit(target).hostname if "://" in target else ""
    return (host or target).removeprefix("www.").removesuffix(".exe")


def words_for(tool: str, args: dict[str, Any] | None = None) -> str:
    """A step in plain words. Never what is typed, which may be private."""
    a = args or {}
    kind, _, what = tool.partition("_")
    if kind == "android":
        return "Using your phone"
    if what in ("open", "navigate", "open_tab"):
        target = str(a.get("target") or a.get("url") or a.get("app") or a.get("name") or "")
        return plain(f"Opening {_place(target)}", 44) if target else "Opening it"
    label = plain(a.get("target_label"), 30)
    if what in ("click", "press", "hotkey"):
        return f"Clicking {label}" if label and what == "click" else "Clicking" if what == "click" else "Pressing keys"
    if what in ("type", "fill", "select", "set_files"):
        return f"Filling in {label}" if label else "Filling it in"
    if what in ("point", "draw") and kind == "screen":
        return "Showing you on the screen"
    return {
        "scroll": "Scrolling", "snapshot": "Looking at the screen" if kind == "desktop" else "Reading the page",
        "extract": "Reading the page", "screenshot": "Looking at the page", "download": "Saving a file",
    }.get(what, "Working")


# ----------------------------------------------------------- everything going on --

def _sessions(store: Any) -> Iterator[tuple[Any, dict[str, Any]]]:
    ended = {"done": "done", "error": "failed", "denied": "stopped", "cancelled": "stopped"}
    for sess in store.list() if store is not None else ():
        if not sess.goal or sess.status == "idle":
            continue
        last = next((r for r in reversed(sess.transcript[-12:]) if r.get("kind") == "tool_call"), None)
        words = words_for(str(last.get("tool")), last.get("args")) if last else plain(sess.goal)
        yield sess, {
            "id": sess.id, "words": "Paused" if sess.status == "paused" else words,
            "state": ended.get(sess.status, "working"), "changed": 0.0, "can_stop": sess.status not in ended,
        }


def _crews() -> Iterator[tuple[Any, dict[str, Any]]]:
    from . import crew  # noqa: PLC0415

    ended = {"done": "done", "partly_done": "failed", "failed": "failed", "cancelled": "stopped"}
    for made in crew.recent():
        busy = [t.goal for t in made.tasks if t.status in ("running", "needs_ok")]
        yield made, {
            "id": made.id, "words": plain(busy[0] if busy else made.goal), "changed": 0.0,
            "state": ended.get(made.status, "working"), "can_stop": made.status not in ended,
        }


def everything(store: Any = None) -> list[dict[str, Any]]:
    """Every run there is a note of. The step a run on this PC is at comes last, because it says the most."""
    rows = [row for _crew, row in _crews()] + [row for _sess, row in _sessions(store)]
    with _LOCK:
        jobs = sorted(_JOBS.values(), key=lambda j: j.changed)
    return rows + [j.row() for j in jobs]


def waiting(gate: Any = None) -> set[str]:
    """What needs a yes now."""
    from . import device_approvals  # noqa: PLC0415

    held = {str(h["approval_id"]) for h in device_approvals.pending()}
    if gate is not None and hasattr(gate, "pending"):
        if hasattr(gate, "expire_stale"):
            gate.expire_stale()
        held |= {str(r.public().get("id")) for r in gate.pending(None)}
    return held


def stop_everything(store: Any = None) -> int:
    """Stop every run that can be stopped, and turn down the steps they were waiting with. Returns how many."""
    from . import device_approvals, task_call  # noqa: PLC0415

    stopped = 0
    with _LOCK:
        jobs = [j for j in _JOBS.values() if j.state == "working" and j.stop is not None]
    for mine in jobs:
        mine.stop()  # type: ignore[misc]
        stopped += 1
    for made, row in list(_crews()):
        if row["can_stop"]:
            made.cancel()
            stopped += 1
    for sess, row in list(_sessions(store)):
        if row["can_stop"]:
            sess.status = "cancelled"
            sess.bus.emit({"type": "status", "status": sess.status})
            stopped += 1
    for held in device_approvals.pending():
        task_call.answered_held(held["approval_id"], False)
        if device_approvals.answer(held["approval_id"], False) is not None:
            stopped += 1
    return stopped
