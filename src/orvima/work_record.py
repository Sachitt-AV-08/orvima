"""What Orvima did for its owner: every job, what it stopped to ask, and the answer.

Kept in one file on this computer and sent nowhere. The owner can read it, take
it away as a spreadsheet, delete any of it, or turn it off.

Two rules:

- **Nothing here is guessed.** Time given back is the owner's own word for how
  long a job takes them by hand, minus how long Orvima took. A job they gave no
  number for adds nothing.
- **Keeping the record never gets in the way.** If the file cannot be written,
  the job goes on and the problem is printed.

What was typed is not kept, only that something was typed.
"""

from __future__ import annotations

import csv
import io
import os
import re
import sqlite3
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

#: Where a job came from, and what the owner is shown for it.
KINDS = {
    "pc": "On this computer",
    "phone": "On the phone",
    "browser": "In the browser",
    "parts": "Several things at once",
    "regular": "Regular job",
}
KEEP_JOBS = 5000
#: What was learned from a job goes when the job does.
LEARNED = ("notes", "signs", "given")
#: Nobody spends longer than a working week on one of these by hand.
LONGEST_MINUTES = 40 * 60

#: The job the current thread is working on.
JOB: ContextVar[str] = ContextVar("orvima_job", default="")

_SECRET = re.compile(
    r"(?i)\b(pass(?:word|code|phrase)?|pin|otp|secret|token|api[ _-]?key|cvv)\b(\s*(?:is|=|:)?\s*)(\S+)"
)
_LONG_KEY = re.compile(r"\b(?:sk|pk|ghp|gho|nvapi|AIza|xox[abp])[-_A-Za-z0-9]{12,}")
_NUMBERS = re.compile(r"\b(?:\d[ -]?){12,19}\b")


def _clean(text: Any, longest: int) -> str:
    said = " ".join(str(text or "").split())
    said = _SECRET.sub(r"\1\2(hidden)", _LONG_KEY.sub("(hidden)", _NUMBERS.sub("(hidden)", said)))
    return said[: longest - 1] + "…" if len(said) > longest else said


def _path() -> Path:
    return Path(os.environ.get("ORVIMA_WORK_DB") or Path.home() / ".orvima" / "work.sqlite3")


def _open() -> closing[sqlite3.Connection]:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS work (
            id TEXT PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, goal TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'working', result TEXT NOT NULL DEFAULT '',
            seconds REAL NOT NULL DEFAULT 0, by_hand REAL
        );
        CREATE TABLE IF NOT EXISTS asks (
            id TEXT PRIMARY KEY, job TEXT NOT NULL, at REAL NOT NULL, what TEXT NOT NULL,
            answer TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS asks_job ON asks (job);
        CREATE TABLE IF NOT EXISTS notes (
            job TEXT NOT NULL, at REAL NOT NULL, app TEXT NOT NULL, step TEXT NOT NULL, name TEXT NOT NULL,
            picture INTEGER NOT NULL, brain TEXT NOT NULL, seconds REAL, fits INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS notes_job ON notes (job);
        CREATE TABLE IF NOT EXISTS signs (
            job TEXT NOT NULL, at REAL NOT NULL, app TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
            other TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS given (job TEXT NOT NULL, lesson TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS choices (name TEXT PRIMARY KEY, value TEXT NOT NULL);
        """
    )
    return closing(db)


def _quietly(what: str, change: Any) -> Any:
    try:
        with _open() as db:
            return change(db)
    except (OSError, sqlite3.Error) as exc:
        print(f"[orvima] could not {what} in the work record: {exc}", flush=True)
        return None


# ---------------------------------------------------------------- the owner --


def keeping() -> bool:
    if os.environ.get("ORVIMA_WORK_RECORD", "").strip() == "0":
        return False
    got = _quietly("look", lambda db: db.execute("SELECT value FROM choices WHERE name = 'keep'").fetchone())
    return got is None or got["value"] != "no"


def keep(on: bool) -> None:
    with _open() as db:
        db.execute("INSERT OR REPLACE INTO choices VALUES ('keep', ?)", ("yes" if on else "no",))


def by_hand(job_id: str, minutes: float | None) -> bool:
    """How long the owner says this takes them without Orvima. None takes the number back."""
    if minutes is not None and not 0 <= minutes <= LONGEST_MINUTES:
        raise ValueError("say it in minutes, from 0 to 2400")
    with _open() as db:
        return db.execute("UPDATE work SET by_hand = ? WHERE id = ?", (minutes, job_id)).rowcount > 0


def forget(job_id: str | None = None) -> int:
    """Delete one job, or everything."""
    with _open() as db:
        if job_id is None:
            db.execute("DELETE FROM asks")
            for table in LEARNED:
                db.execute(f"DELETE FROM {table}")  # noqa: S608
            gone = db.execute("DELETE FROM work").rowcount
        else:
            db.execute("DELETE FROM asks WHERE job = ?", (job_id,))
            for table in LEARNED:
                db.execute(f"DELETE FROM {table} WHERE job = ?", (job_id,))  # noqa: S608
            gone = db.execute("DELETE FROM work WHERE id = ?", (job_id,)).rowcount
        db.execute("VACUUM")  # deleted means gone from the file too
        return gone


# ------------------------------------------------------------------ the jobs --


def begin(goal: str, kind: str) -> str:
    """Note that a job has started. Returns its id, or "" when no record is kept."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind of work {kind!r}")
    if not keeping():
        return ""
    job_id = uuid.uuid4().hex[:12]

    def add(db: sqlite3.Connection) -> str:
        db.execute("INSERT INTO work (id, at, kind, goal) VALUES (?, ?, ?, ?)",
                   (job_id, time.time(), kind, _clean(goal, 500)))
        old = "SELECT id FROM work ORDER BY at DESC LIMIT -1 OFFSET ?"
        db.execute(f"DELETE FROM asks WHERE job IN ({old})", (KEEP_JOBS,))  # noqa: S608
        for table in LEARNED:
            db.execute(f"DELETE FROM {table} WHERE job IN ({old})", (KEEP_JOBS,))  # noqa: S608
        db.execute(f"DELETE FROM work WHERE id IN ({old})", (KEEP_JOBS,))  # noqa: S608
        return job_id

    return _quietly("write a job", add) or ""


def _status(outcome: Mapping[str, Any]) -> str:
    if outcome.get("ok"):
        return "done"
    if outcome.get("cancelled"):
        return "stopped"
    return "refused" if outcome.get("denied") else "failed"


def finish(job_id: str, outcome: Mapping[str, Any], kind: str | None = None) -> None:
    """Note how it ended. A run that is waiting for a yes has not ended."""
    if not job_id or outcome.get("blocked_by_sentinel"):
        return
    status = str(outcome.get("status") or "")
    if status not in ("done", "partly_done", "stopped", "refused", "failed"):
        status = _status(outcome)
    said = _clean(outcome.get("summary") or outcome.get("error"), 1000)
    _quietly("write how a job ended", lambda db: db.execute(
        "UPDATE work SET status = ?, result = ?, seconds = MAX(0, ? - at), kind = COALESCE(?, kind) WHERE id = ?",
        (status, said, time.time(), kind, job_id),
    ))


@contextmanager
def working_on(job_id: str) -> Iterator[None]:
    """Everything this thread asks the owner meanwhile belongs to this job."""
    before = JOB.set(job_id)
    try:
        yield
    finally:
        JOB.reset(before)


# ------------------------------------------------------------- the questions --


def _asked_for(tool: str, args: Mapping[str, Any]) -> str:
    did = re.sub(r"^(browse|desktop|android)_", "", tool).replace("_", " ")
    if did in ("type", "fill") or "text" in args:
        return f"{did} something" if did in ("type", "fill") else did
    for name in ("target_label", "to", "target", "url", "keys", "key", "selector"):
        if args.get(name):
            return f"{did} “{_clean(args[name], 120)}”"
    return did


def asked(approval_id: str, tool: str, args: Mapping[str, Any]) -> None:
    job_id = JOB.get()
    if job_id:
        _quietly("write a question", lambda db: db.execute(
            "INSERT OR IGNORE INTO asks (id, job, at, what) VALUES (?, ?, ?, ?)",
            (approval_id, job_id, time.time(), _asked_for(tool, args)),
        ))


def answered(approval_id: str, yes: bool) -> None:
    if keeping():
        _quietly("write an answer", lambda db: db.execute(
            "UPDATE asks SET answer = ? WHERE id = ? AND answer = ''", ("yes" if yes else "no", approval_id),
        ))


def job_of(approval_id: str) -> str:
    """The job a question belongs to, or ""."""
    if not keeping():
        return ""
    row = _quietly("look", lambda db: db.execute("SELECT job FROM asks WHERE id = ?", (approval_id,)).fetchone())
    return row["job"] if row else ""


# --------------------------------------------------------------- reading back --


def _public(row: sqlite3.Row, asks: list[dict[str, Any]], now: float) -> dict[str, Any]:
    status = row["status"]
    if status == "working":
        unanswered = asks and not asks[-1]["answer"]
        if unanswered and now - asks[-1]["at"] > 300:
            status = "no_answer"
        elif now - row["at"] > 6 * 3600:
            status = "cut_off"  # the program that ran it is gone
    finished = status in ("done", "partly_done")
    saved = round(row["by_hand"] * 60 - row["seconds"]) if finished and row["by_hand"] is not None else None
    return {
        "id": row["id"], "at": row["at"], "kind": row["kind"], "where": KINDS.get(row["kind"], row["kind"]),
        "goal": row["goal"], "status": status, "result": row["result"], "seconds": round(row["seconds"], 1),
        "by_hand": row["by_hand"], "saved_seconds": saved, "asks": asks,
    }


def jobs(since: float = 0.0, limit: int = 200) -> list[dict[str, Any]]:
    now = time.time()
    with _open() as db:
        rows = db.execute("SELECT * FROM work WHERE at >= ? ORDER BY at DESC LIMIT ?", (since, limit)).fetchall()
        asks: dict[str, list[dict[str, Any]]] = {}
        for a in db.execute("SELECT * FROM asks WHERE at >= ? ORDER BY at", (since,)):
            asks.setdefault(a["job"], []).append({"what": a["what"], "answer": a["answer"], "at": a["at"]})
    return [_public(r, asks.get(r["id"], []), now) for r in rows]


def totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    told = [r["saved_seconds"] for r in rows if r["saved_seconds"] is not None]
    answers = [a["answer"] for r in rows for a in r["asks"]]
    return {
        "jobs": len(rows), "done": sum(r["status"] == "done" for r in rows),
        "asked": len(answers), "yes": answers.count("yes"), "no": answers.count("no"),
        "saved_seconds": sum(told), "with_a_number": len(told),
    }


def _cell(value: Any) -> Any:
    """A spreadsheet runs a cell that starts like a formula, and a goal is anybody's words."""
    return f"'{value}" if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def spreadsheet(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    sheet = csv.writer(out)
    sheet.writerow([
        "Started", "Job", "Where", "How it ended", "What came of it", "Minutes Orvima took",
        "Minutes by hand (your number)", "Minutes given back", "You were asked", "Your answers",
    ])
    for r in rows:
        started = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["at"]))
        sheet.writerow([_cell(v) for v in (
            started, r["goal"], r["where"], r["status"].replace("_", " "), r["result"], round(r["seconds"] / 60, 1),
            "" if r["by_hand"] is None else r["by_hand"],
            "" if r["saved_seconds"] is None else round(r["saved_seconds"] / 60, 1),
            "; ".join(a["what"] for a in r["asks"]), "; ".join(a["answer"] or "no answer" for a in r["asks"]),
        )])
    return "\ufeff" + out.getvalue()  # Excel needs the mark to read ₹ and other scripts
