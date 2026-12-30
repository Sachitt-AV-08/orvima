"""Jobs that were proved, kept as patterns so they can run again without an AI.

What was written or chosen becomes a numbered slot in the goal and in the steps.
Typed text is never written to the database.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Callable
from typing import Any, TypeVar

from .. import proof, step_notes, work_record
from .contract import Meaning, Step

LIMIT = 500
MAX_STEPS = 20
MAX_SLOT = 200
_KINDS = frozenset({"open", "press", "write", "choose", "keys", "read"})
_ACTION = _KINDS - {"read"}
_TYPED = frozenset({"write", "choose"})
_NAMED = frozenset({"press", "write", "choose"})
_CONNECTORS = ("and", "then", "but", "not", "dont", "don't", "without", "before", "after", "instead",
               # These say what to do with the box. They are not what goes in it.
               "nothing", "none", "empty", "blank", "anything", "something", "whatever", "same")
_BAD = re.compile(r"(?i)(?<!\w)(?:" + "|".join(re.escape(w) for w in _CONNECTORS) + r")(?!\w)")
_SECRET = re.compile(r"(?i)\bpassword\b|\(hidden\)")
_SLOT = re.compile(r"\{\d+\}")
_TABLE = (
    "CREATE TABLE IF NOT EXISTS routes (id INTEGER PRIMARY KEY AUTOINCREMENT, place TEXT NOT NULL, "
    "pattern TEXT NOT NULL, steps TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL, "
    "UNIQUE (place, pattern))"
)
T = TypeVar("T")


def _quietly(change: Callable[[sqlite3.Connection], T]) -> T | None:
    try:
        with work_record._open() as db:
            db.execute(_TABLE)
            return change(db)
    except (OSError, sqlite3.Error):
        return None


def _word(ch: str) -> bool:
    return bool(ch) and (ch.isalnum() or ch == "_")


def _whole(text: str) -> re.Pattern[str]:
    body = r"\s+".join(re.escape(w) for w in text.strip().split())
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE)


def _fixed(chunk: str) -> re.Pattern[str]:
    body = "".join(r"\s+" if w.isspace() else re.escape(w) for w in re.split(r"(\s+)", chunk))
    return re.compile(body, re.IGNORECASE | re.DOTALL)


def _password(step: Step, meaning: Meaning) -> bool:
    state = str(step.args.get("state") or "")
    label = str(step.args.get("target_label") or "")
    return any(_SECRET.search(s) for s in (meaning.name, meaning.part, state, label))


def _plan(goal: str, done: list[tuple[Step, Meaning]]) -> tuple[str, list[dict[str, str]]] | None:
    if work_record._clean(goal, 4000) != " ".join(goal.split()):
        return None  # a password or a card number is in it
    if not 1 <= len(done) <= MAX_STEPS or _SLOT.search(goal):
        return None
    if (any(m.kind not in _KINDS for _, m in done) or not any(m.kind in _ACTION for _, m in done)
            or any(m.kind in _NAMED and not m.name.strip() for _, m in done)):
        return None
    if any(work_record._clean(s, 400) != s for _, m in done for s in (m.name, m.part)):
        return None

    texts: list[str] = []
    for step, meaning in done:
        if meaning.kind in _TYPED:
            if _password(step, meaning):
                return None
            text = meaning.text.strip()
            if not text or len(text) > MAX_SLOT or _BAD.search(text):
                return None
            texts.append(text)

    spans: list[tuple[int, int, str]] = []
    for text in texts:
        hits = list(_whole(text).finditer(goal))
        if len(hits) != 1:
            return None
        spans.append((hits[0].start(), hits[0].end(), text))
    spans.sort()
    if any(left[1] > right[0] for left, right in zip(spans, spans[1:], strict=False)):
        return None
    if any(_whole(text).search(m.name) for _, _, text in spans for _, m in done):
        return None

    pattern, pos, slots = "", 0, {}
    for number, (start, end, text) in enumerate(spans, 1):
        pattern += goal[pos:start] + "{" + str(number) + "}"
        slots[text] = number
        pos = end
    pattern += goal[pos:]
    pattern = " ".join(pattern.split())
    chunks = re.split(r"(\{\d+\})", pattern)
    if any(not re.search(r"\w", c) for c in chunks[2:-1:2]):
        return None
    fixed = _SLOT.sub("", pattern)
    if len(re.findall(r"\w+", fixed)) < 2 or work_record._clean(pattern, 400) != pattern:
        return None

    words = [
        {"kind": m.kind, "name": m.name, "part": m.part,
         "text": "{" + str(slots[m.text.strip()]) + "}" if m.kind in _TYPED else ""}
        for _, m in done
    ]
    return pattern, words


def _split(pattern: str, goal: str) -> dict[int, str] | None:
    goal = goal.strip()
    parts: list[tuple[bool, Any]] = [
        (True, int(p[1:-1])) if _SLOT.fullmatch(p) else (False, _fixed(p))
        for p in re.split(r"(\{\d+\})", pattern)
    ]
    found: list[dict[int, str]] = []
    budget = [3000]

    def walk(i: int, pos: int, values: dict[int, str]) -> None:
        budget[0] -= 1
        if budget[0] < 0 or len(found) > 1:
            return
        if i == len(parts):
            if pos == len(goal):
                found.append(dict(values))
            return
        slot, item = parts[i]
        if not slot:
            hit = item.match(goal, pos)
            if hit:
                walk(i + 1, hit.end(), values)
            return
        if pos > 0 and _word(goal[pos - 1]):
            return
        for end in range(pos + 1, len(goal) + 1):
            if end < len(goal) and _word(goal[end]):
                continue
            value = goal[pos:end]
            if (len(value) > MAX_SLOT or value[0].isspace() or value[-1].isspace()
                    or _BAD.search(value) or proof._describes(value, goal)):
                continue
            values[item] = value
            walk(i + 1, end, values)
            if len(found) > 1 or budget[0] < 0:
                return
        values.pop(item, None)

    walk(0, 0, {})
    return found[0] if len(found) == 1 and budget[0] >= 0 else None


def _unique(
    db: sqlite3.Connection, goal: str, place: str
) -> tuple[int, list[dict[str, str]], dict[int, str]] | None:
    hits = []
    for row in db.execute("SELECT id, pattern, steps FROM routes WHERE place = ?", (place,)):
        slots = _split(row["pattern"], goal)
        if slots is not None:
            hits.append((row["id"], json.loads(row["steps"]), slots))
            if len(hits) > 1:
                return None
    return hits[0] if hits else None


def _fill(steps: list[dict[str, str]], slots: dict[int, str]) -> list[Meaning]:
    return [Meaning(s["kind"], s["name"], slots[int(s["text"][1:-1])] if s["text"] else "", s["part"])
            for s in steps]


def _words(step: dict[str, str]) -> str:
    head, name, text = step["kind"], step["name"], step["text"]
    if head in _TYPED:
        return f"{head} {text} in {name}" if name else f"{head} {text}"
    return f"{head} {name}".strip()


class Routes:
    """Proved jobs that can be repeated without asking an AI."""

    def find(self, goal: str, place: str) -> list[Meaning] | None:
        if not step_notes.learning() or not work_record.keeping() or _SLOT.search(goal):
            return None

        def look(db: sqlite3.Connection) -> list[Meaning] | None:
            hit = _unique(db, goal, place)
            if hit is None:
                return None
            rowid, steps, slots = hit
            db.execute("UPDATE routes SET used = used + 1, at = ? WHERE id = ?", (time.time(), rowid))
            return _fill(steps, slots)

        return _quietly(look) or None

    def keep(self, goal: str, place: str, done: list[tuple[Step, Meaning]]) -> bool:
        if not step_notes.learning() or not work_record.keeping():
            return False
        plan = _plan(goal, done)
        if plan is None:
            return False
        pattern, steps = plan

        def save(db: sqlite3.Connection) -> bool:
            db.execute(
                "INSERT OR REPLACE INTO routes (place, pattern, steps, used, at) VALUES (?, ?, ?, 0, ?)",
                (place, pattern, json.dumps(steps, ensure_ascii=False), time.time()),
            )
            db.execute(
                "DELETE FROM routes WHERE id IN "
                "(SELECT id FROM routes ORDER BY at DESC, id DESC LIMIT -1 OFFSET ?)",
                (LIMIT,),
            )
            return True

        return _quietly(save) is True

    def failed(self, goal: str, place: str) -> None:
        if not step_notes.learning() or not work_record.keeping():
            return

        def drop(db: sqlite3.Connection) -> None:
            hit = _unique(db, goal, place)
            if hit is not None:
                db.execute("DELETE FROM routes WHERE id = ?", (hit[0],))

        _quietly(drop)


def everything() -> list[dict[str, Any]]:
    """Every route there is, for the owner to read."""

    def look(db: sqlite3.Connection) -> list[dict[str, Any]]:
        return [
            {"place": r["place"], "pattern": r["pattern"],
             "steps": [_words(s) for s in json.loads(r["steps"])], "used": r["used"], "at": r["at"]}
            for r in db.execute("SELECT * FROM routes ORDER BY at DESC, id DESC")
        ]

    return _quietly(look) or []


def forget() -> int:
    """Delete every route and return how many went."""

    def drop(db: sqlite3.Connection) -> int:
        return db.execute("DELETE FROM routes").rowcount

    return _quietly(drop) or 0
