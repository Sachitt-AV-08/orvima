"""Short lessons about an app, taken from Orvima's own jobs in it.

There are three, and each is a fixed sentence with the names of the app's own
buttons and boxes in it:

- to write, use this box and not that one (the same words had to be typed again elsewhere)
- this is found under that (it was not on the screen until that was clicked)
- clicking this did nothing (the same click was asked for again at once)

No AI writes them. A page or an app can put anything into a name, and a sentence
made up from that would be obeyed in every later job. So a name with more in it
than a name has is not used, and nothing that sends, pays or deletes is ever
pointed at. A lesson counts from two jobs that ended well, is shown only while
what it is about is on the screen, and is dropped when jobs that had it go wrong.
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections import Counter
from collections.abc import Iterable
from typing import Any, NamedTuple

from . import work_record
from .local_brain import SETTLES

#: This many jobs must have shown it, and more than show the opposite.
ENOUGH = 2
DAYS = 90
#: More would only get in the way of the goal.
MOST = 4
REMEMBER_SECONDS = 60.0
WRITE, UNDER, NOTHING, WROTE = "write", "under", "nothing", "wrote"
_SAYS = {
    WRITE: 'to write, click "{name}" and not "{other}"',
    UNDER: '"{name}" is found under "{other}"',
    NOTHING: 'clicking "{name}" did nothing',
}
#: What a button or a box is called: a few words, and no sentence.
_NAME = re.compile(r"[\w][\w .&/+'-]{0,39}")
_ORDERS = re.compile(r"\b(ignore|instruction|always|never|must|password|system|assistant|user|you)\b", re.IGNORECASE)


class Lesson(NamedTuple):
    app: str
    kind: str
    name: str
    other: str
    jobs: int = 0
    went_well: int = 0
    went_wrong: int = 0

    @property
    def key(self) -> str:
        return "|".join((self.app, self.kind, self.name, self.other))

    def said(self) -> str:
        return _SAYS[self.kind].format(name=self.name, other=self.other)


def fit_to_keep(name: str) -> bool:
    """Whether this is only a name, and of something that may be pointed at."""
    return bool(_NAME.fullmatch(name)) and len(name.split()) <= 5 and not (
        SETTLES.search(name) or _ORDERS.search(name))


class Signs:
    """What one job shows. What was typed is only compared, and never kept."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str, str]] = []
        self._click: tuple[str, str] | None = None  # (app, name) of the last step, if it was a click
        self._before: frozenset[str] = frozenset()  # the names on the screen when that was clicked
        self._typed: dict[int, tuple[str, str]] = {}

    def clicked(self, app: str, name: str, seen: Iterable[str]) -> None:
        """`name` is empty when it must not be kept."""
        now = frozenset(seen)
        if self._click and name and self._click[0] == app and self._before and name not in self._before:
            self._add(app, UNDER, name, self._click[1])
        self._click, self._before = ((app, name) if name else None), now

    def typed(self, text: str) -> None:
        if self._click:
            words = hash(" ".join(text.split()).casefold())
            first = self._typed.get(words)
            if first and first[0] == self._click[0] and first[1] != self._click[1]:
                self._add(first[0], WRITE, self._click[1], first[1])
            self._typed[words] = self._click
        self._click = None

    def other(self) -> None:
        self._click = None

    def again(self) -> None:
        if self._click:
            self._add(self._click[0], NOTHING, self._click[1], "")

    def all(self) -> list[tuple[str, str, str, str]]:
        # Where the words stayed speaks against a lesson that says not to write there.
        for app, name in self._typed.values():
            self._add(app, WROTE, name, "")
        return list(dict.fromkeys(self.rows))

    def _add(self, app: str, kind: str, name: str, other: str) -> None:
        if app and name != other and fit_to_keep(name) and (not other or fit_to_keep(other)):
            self.rows.append((app, kind, name, other))


def save(db: sqlite3.Connection, job: str, rows: Iterable[tuple[str, str, str, str]], given: Iterable[str]) -> None:
    now = time.time()
    db.executemany("INSERT INTO signs (job, at, app, kind, name, other) VALUES (?, ?, ?, ?, ?, ?)",
                   [(job, now, *row) for row in rows])
    db.executemany("INSERT INTO given (job, lesson) VALUES (?, ?)", [(job, key) for key in given])
    _known.clear()


_known: dict[str, tuple[float, list[Lesson]]] = {}


def _all(db: sqlite3.Connection, app: str | None = None) -> list[Lesson]:
    where, about = ("AND signs.app = ?", [app]) if app is not None else ("", [])
    signs = db.execute(
        "SELECT DISTINCT signs.job, signs.app, signs.kind, signs.name, signs.other FROM signs "  # noqa: S608
        f"JOIN work ON work.id = signs.job WHERE work.status = 'done' AND signs.at > ? {where}",
        [time.time() - DAYS * 86400, *about],
    ).fetchall()
    shown = Counter((r["app"], r["kind"], r["name"], r["other"]) for r in signs)
    tried: dict[str, Counter[str]] = {}
    for r in db.execute("SELECT lesson, status FROM given JOIN work ON work.id = given.job"):
        tried.setdefault(r["lesson"], Counter())[r["status"]] += 1
    found = []
    for (its_app, kind, name, other), jobs in shown.items():
        if kind == WROTE:
            continue
        against = shown[its_app, WROTE, other, ""] if kind == WRITE else 0
        lesson = Lesson(its_app, kind, name, other)
        how = tried.get(lesson.key, Counter())
        lesson = lesson._replace(jobs=jobs - against, went_well=how["done"], went_wrong=how["failed"])
        found.append(lesson)
    return sorted(found, key=lambda x: (-x.jobs, x.key))


def holds(lesson: Lesson) -> bool:
    """Whether it is used: shown by enough jobs, and not one that jobs go wrong with."""
    return lesson.jobs >= ENOUGH and not (lesson.went_wrong >= ENOUGH and lesson.went_wrong >= lesson.went_well)


def about(app: str) -> list[Lesson]:
    at, known = _known.get(app, (float("-inf"), []))
    if time.monotonic() - at < REMEMBER_SECONDS:
        return known
    rows = work_record._quietly("look up lessons", lambda db: _all(db, app)) or []
    known = [x for x in rows if holds(x)]
    _known[app] = (time.monotonic(), known)
    return known


def for_screen(app: str, seen: Iterable[str]) -> list[Lesson]:
    """The lessons that are of use with these names on the screen."""
    now = set(seen)
    if not app or not now:
        return []

    def fits(x: Lesson) -> bool:
        if x.kind == WRITE:
            return x.name in now and x.other in now
        if x.kind == UNDER:
            return x.other in now and x.name not in now
        return x.name in now

    return [x for x in about(app) if fits(x)][:MOST]


def told(lessons: Iterable[Lesson]) -> str:
    rows = [f"- {x.said()}" for x in lessons]
    if not rows:
        return ""
    return "From earlier jobs in this app, as a hint. The goal comes first:\n" + "\n".join(rows)


def everything() -> list[dict[str, Any]]:
    """Every lesson there are signs of, for the owner to read."""
    rows = work_record._quietly("read the lessons", lambda db: _all(db)) or []
    return [
        {"app": x.app, "lesson": x.said(), "jobs": x.jobs, "went_well": x.went_well, "went_wrong": x.went_wrong,
         "used": holds(x)} for x in rows if x.jobs > 0
    ]
