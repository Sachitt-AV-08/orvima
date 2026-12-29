"""What Orvima learns from its own jobs: which AI gets which kind of step right, in which app.

One short note per step: the app, the kind of step, which AI decided it, how long
that took, and whether it fitted what was on the screen. The notes lie next to the
work record, in the same file on this computer, and go when the job is deleted.

Three rules:

- **Nothing typed is kept**, no window title, and no name that could be a person, a
  file or a page: only the names of an app's own buttons, menus and boxes.
- **A step counts as right only when its job ended well.** One that did not fit
  counts as wrong whatever came of the job.
- **It only changes who is asked first.** What needs the owner's yes, what is sent
  where, and what counts as proof are decided elsewhere and never from here.
"""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from statistics import median
from typing import Any, NamedTuple

from . import lessons, work_record

#: An AI is judged from this many steps on. Before that everything stays as it was.
ENOUGH = 5
#: Services change, so only the newest count.
NEWEST = 60
DAYS = 30
#: Until there is more to go on, an AI is taken to be right this often.
USUAL = 0.8
#: The one on this computer is left out below this, but asked again every few times to see if it still holds.
POOR = 0.4
TRY_AGAIN = 5
REMEMBER_SECONDS = 60.0

#: Names of these are the app's own. A link, a list item or a tab can be a person, a file or a page.
_OWN = frozenset({"button", "menu item", "checkbox", "option", "list box", "text box", "number box", "slider"})
#: Here even a button can be somebody's name or words from a page.
_PAGES = ("msedge", "chrome", "brave", "firefox", "opera", "vivaldi", "whatsapp", "telegram", "discord", "slack",
          "teams", "ms-teams", "outlook", "olk", "signal", "zoom")
_STEPS = {"desktop_click": "click", "desktop_type": "type", "desktop_hotkey": "keys", "desktop_open": "open",
          "desktop_scroll": "scroll", "desktop_search_web": "web", "desktop_read_link": "web"}


class Standing(NamedTuple):
    right: int
    steps: int
    #: Usual time to an answer, 0 when it was never timed.
    seconds: float

    @property
    def share(self) -> float:
        """How often it is right, pulled towards the usual while there is little to go on."""
        return (self.right + 2 * USUAL) / (self.steps + 2)


class _Notes:
    """The notes of one job, written in one go when it ends so that no step waits for the disk."""

    def __init__(self, job: str) -> None:
        self.job = job
        self.rows: list[list[Any]] = []
        self.brain = ""
        self.picture = False
        self.seconds: float | None = None
        self.app = ""
        self.signs = lessons.Signs()
        self.given: set[str] = set()

    def add(self, step: str, name: str, fits: bool) -> None:
        if self.brain:
            self.rows.append(
                [self.job, time.time(), self.app, step, name, int(self.picture), self.brain, self.seconds, int(fits)])
            self.seconds = None  # one answer, one time, however many steps were in it


_TAKING: ContextVar[_Notes | None] = ContextVar("orvima_step_notes", default=None)
_known: dict[tuple[str, bool], tuple[float, dict[str, Standing]]] = {}
_left_out: dict[str, int] = {}


# ---------------------------------------------------------------- the owner --


def learning() -> bool:
    if os.environ.get("ORVIMA_LEARN", "").strip() == "0" or not work_record.keeping():
        return False
    ask = "SELECT value FROM choices WHERE name = 'learn'"
    got = work_record._quietly("look", lambda db: db.execute(ask).fetchone())
    return got is None or got["value"] != "no"


def learn(on: bool) -> None:
    with work_record._open() as db:
        db.execute("INSERT OR REPLACE INTO choices VALUES ('learn', ?)", ("yes" if on else "no",))
    _known.clear()


def forget() -> int:
    """Delete every note and keep the jobs."""
    with work_record._open() as db:
        gone = sum(db.execute(f"DELETE FROM {table}").rowcount for table in work_record.LEARNED)  # noqa: S608
        db.execute("VACUUM")  # deleted means gone from the file too
    _known.clear()
    lessons._known.clear()
    return gone


def learned() -> list[dict[str, Any]]:
    """What the notes say so far, for the owner to read."""
    def look(db: sqlite3.Connection) -> list[dict[str, Any]]:
        places = db.execute("SELECT DISTINCT app, picture FROM notes ORDER BY app, picture").fetchall()
        return [
            {"app": p["app"] or "unknown app", "picture": bool(p["picture"]), "brain": brain, "right": s.right,
             "steps": s.steps, "seconds": s.seconds, "counts": s.steps >= ENOUGH}
            for p in places for brain, s in _standings(db, p["app"], bool(p["picture"])).items()
        ]

    return work_record._quietly("read what was learned", look) or []


# ----------------------------------------------------------- while it works --


@contextmanager
def taking(job: str) -> Iterator[None]:
    """Note the steps this thread takes for this job."""
    notes = _Notes(job) if job and learning() else None
    before = _TAKING.set(notes)
    try:
        yield
    finally:
        _TAKING.reset(before)
        if notes and notes.rows:
            def write(db: sqlite3.Connection) -> None:
                db.executemany(
                    "INSERT INTO notes (job, at, app, step, name, picture, brain, seconds, fits) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", notes.rows)
                lessons.save(db, job, notes.signs.all(), notes.given)

            work_record._quietly("write what was learned", write)
            _known.clear()


def decided(brain: str, app: str, picture: bool, seconds: float) -> None:
    """The steps that follow were this AI's idea."""
    if notes := _TAKING.get():
        notes.brain, notes.app, notes.picture, notes.seconds = brain, app, picture, round(seconds, 2)


def no_answer(brain: str, app: str, seconds: float) -> None:
    """It was asked and had nothing that could be used."""
    if notes := _TAKING.get():
        decided(brain, app, False, seconds)
        notes.add("none", "", False)
        notes.brain = ""


def did(tool: str, args: Mapping[str, Any], fits: bool, kind: str = "", seen: Iterable[str] = ()) -> None:
    if notes := _TAKING.get():
        own = tool == "desktop_click" and kind in _OWN and not notes.app.startswith(_PAGES)
        name = work_record._clean(args.get("target_label") or "", 40) if own else ""
        notes.add(_STEPS.get(tool, "other"), name, fits)
        if not fits:
            return
        if tool == "desktop_click":
            notes.signs.clicked(notes.app, name, seen)
        elif tool == "desktop_type":
            notes.signs.typed(str(args.get("text") or ""))
        elif tool != "desktop_snapshot":
            notes.signs.other()


def hints(app: str, seen: Iterable[str]) -> str:
    """What earlier jobs in this app have to say about this screen."""
    notes = _TAKING.get()
    if notes is None or app.startswith(_PAGES):
        return ""
    found = lessons.for_screen(app, seen)
    notes.given.update(x.key for x in found)
    return lessons.told(found)


def wrong_again() -> None:
    """It gave the step it had just given, so the first one did not do what it thought."""
    if notes := _TAKING.get():
        notes.add("again", "", False)
        notes.signs.again()


def nobody() -> None:
    """The next step is nobody's idea but the owner's."""
    if notes := _TAKING.get():
        notes.brain = ""


# ------------------------------------------------------------ who to ask --


def _standings(db: sqlite3.Connection, app: str | None, picture: bool) -> dict[str, Standing]:
    where, about = ("AND notes.app = ?", [app]) if app is not None else ("", [])
    rows = db.execute(
        "SELECT notes.brain, notes.fits, notes.seconds FROM notes JOIN work ON work.id = notes.job "  # noqa: S608
        f"WHERE notes.picture = ? AND notes.at > ? AND (notes.fits = 0 OR work.status = 'done') {where} "
        "ORDER BY notes.at DESC LIMIT 4000", [int(picture), time.time() - DAYS * 86400, *about],
    ).fetchall()
    by: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        if len(mine := by.setdefault(row["brain"], [])) < NEWEST:
            mine.append(row)
    return {
        brain: Standing(
            sum(r["fits"] for r in mine), len(mine),
            round(median([r["seconds"] for r in mine if r["seconds"] is not None] or [0.0]), 2),
        )
        for brain, mine in by.items()
    }


def standing(app: str, picture: bool) -> dict[str, Standing]:
    """How each AI has done in this app, else in all of them. Only those there is enough to say about."""
    at, known = _known.get((app, picture), (float("-inf"), {}))
    if time.monotonic() - at < REMEMBER_SECONDS:
        return known

    def look(db: sqlite3.Connection) -> dict[str, Standing]:
        everywhere, here = _standings(db, None, picture), _standings(db, app, picture) if app else {}
        return {b: s for both in (everywhere, here) for b, s in both.items() if s.steps >= ENOUGH}

    known = (work_record._quietly("look at what was learned", look) or {}) if learning() else {}
    _known[(app, picture)] = (time.monotonic(), known)
    return known


def worth_asking(brain: str, app: str) -> bool:
    """Whether the AI on this computer is any help in this app. It is fast, but a useless answer still costs time."""
    known = standing(app, False).get(brain)
    if known is None or known.share >= POOR:
        return True
    _left_out[app] = _left_out.get(app, 0) + 1
    return _left_out[app] % TRY_AGAIN == 0


def worse_by(known: Standing | None) -> float:
    """How far an AI falls behind the usual, from about -0.2 for one that is always right to 0.8."""
    return 0.0 if known is None else USUAL - known.share
