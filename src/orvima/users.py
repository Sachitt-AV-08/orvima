"""Lightweight per-user accounts, salted API keys, and daily quota metering.

Designed for a small hosted userbase (default cap ``ORVIMA_MAX_USERS=50``) with zero
external DB dependencies: pure SQLite stored at ``~/.orvima/users.sqlite3`` (or
``ORVIMA_USERS_DB``). Raw API keys (``orv_...``) and session tokens are returned
once on creation and stored only as SHA-256 hashes.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

_LOCK = threading.Lock()
DEFAULT_MAX_USERS = 50
DEFAULT_REQUESTS_PER_DAY = 200
DEFAULT_MEDIA_PER_DAY = 25
DEFAULT_MAX_SESSIONS = 2


def _db_path() -> Path:
    raw = os.environ.get("ORVIMA_USERS_DB")
    if raw:
        return Path(raw)
    return Path.home() / ".orvima" / "users.sqlite3"


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            plan TEXT NOT NULL DEFAULT 'starter',
            role TEXT NOT NULL DEFAULT 'member',
            password_hash TEXT NOT NULL,
            created_at REAL NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            max_requests_per_day INTEGER NOT NULL DEFAULT 200,
            max_media_per_day INTEGER NOT NULL DEFAULT 25,
            max_sessions INTEGER NOT NULL DEFAULT 2
        );
        CREATE TABLE IF NOT EXISTS api_keys (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            key_prefix TEXT NOT NULL,
            key_hash TEXT UNIQUE NOT NULL,
            label TEXT NOT NULL DEFAULT 'default',
            scopes TEXT NOT NULL DEFAULT 'browse,brain,media',
            requests_today INTEGER NOT NULL DEFAULT 0,
            media_today INTEGER NOT NULL DEFAULT 0,
            usage_day TEXT NOT NULL DEFAULT '',
            last_used_at REAL,
            created_at REAL NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS user_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        );
        """
    )
    return conn


def _hash_secret(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _hash_password(password: str, salt: str | None = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), 120_000).hex()
    return f"{salt_hex}${digest}"


def _verify_password(password: str, stored: str) -> bool:
    if "$" not in stored:
        return False
    salt_hex, expected = stored.split("$", 1)
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), 120_000).hex()
    return hmac.compare_digest(candidate, expected)


def _today_str() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


@dataclass
class UserRecord:
    id: str
    email: str
    name: str
    plan: str
    role: str
    active: bool
    max_requests_per_day: int
    max_media_per_day: int
    max_sessions: int
    created_at: float

    def to_public(self) -> dict:
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "plan": self.plan,
            "role": self.role,
            "active": self.active,
            "max_requests_per_day": self.max_requests_per_day,
            "max_media_per_day": self.max_media_per_day,
            "max_sessions": self.max_sessions,
            "created_at": self.created_at,
        }


class QuotaExceededError(RuntimeError):
    """Raised when a user's daily request or media quota is exhausted."""


class UserLimitError(RuntimeError):
    """Raised when the small-userbase registration cap is reached."""


def _row_to_user(row: sqlite3.Row) -> UserRecord:
    return UserRecord(
        id=str(row["id"]),
        email=str(row["email"]),
        name=str(row["name"]),
        plan=str(row["plan"]),
        role=str(row["role"]),
        active=bool(row["active"]),
        max_requests_per_day=int(row["max_requests_per_day"]),
        max_media_per_day=int(row["max_media_per_day"]),
        max_sessions=int(row["max_sessions"]),
        created_at=float(row["created_at"]),
    )


def _issue_key_locked(
    conn: sqlite3.Connection,
    user_id: str,
    *,
    label: str = "default",
    scopes: str = "browse,brain,media",
) -> tuple[dict, str]:
    key_id = "key_" + secrets.token_hex(6)
    raw_key = "orv_" + secrets.token_urlsafe(24)
    now = time.time()
    today = _today_str()
    conn.execute(
        """
        INSERT INTO api_keys (id, user_id, key_prefix, key_hash, label, scopes, usage_day, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (key_id, user_id, raw_key[:12], _hash_secret(raw_key), label, scopes, today, now),
    )
    return {
        "id": key_id,
        "key_prefix": raw_key[:12],
        "label": label,
        "scopes": scopes,
        "requests_today": 0,
        "media_today": 0,
        "usage_day": today,
        "created_at": now,
        "revoked": False,
    }, raw_key


def _issue_session_locked(conn: sqlite3.Connection, user_id: str, ttl_seconds: float = 86400.0 * 7) -> str:
    raw_token = "orvs_" + secrets.token_urlsafe(24)
    now = time.time()
    conn.execute(
        "INSERT INTO user_sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (_hash_secret(raw_token), user_id, now, now + ttl_seconds),
    )
    return raw_token


def register_user(
    email: str,
    password: str,
    *,
    name: str = "",
    plan: str = "starter",
    role: str = "member",
    max_requests_per_day: int | None = None,
    max_media_per_day: int | None = None,
    max_sessions: int | None = None,
) -> dict:
    """Create a user (up to ORVIMA_MAX_USERS) and mint their first API key + session."""
    norm_email = email.strip().lower()
    if not norm_email or "@" not in norm_email:
        raise ValueError("Valid email address is required.")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")

    cap = int(os.environ.get("ORVIMA_MAX_USERS", str(DEFAULT_MAX_USERS)))
    with _LOCK, _connect() as conn:
        count = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        if count >= cap:
            raise UserLimitError(f"User limit ({cap}) reached for this hosted node.")
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (norm_email,)).fetchone()
        if existing:
            raise ValueError("An account with this email already exists.")

        user_id = "usr_" + secrets.token_hex(6)
        now = time.time()
        req_limit = max_requests_per_day or int(
            os.environ.get("ORVIMA_DEFAULT_REQ_QUOTA", str(DEFAULT_REQUESTS_PER_DAY))
        )
        med_limit = max_media_per_day or int(os.environ.get("ORVIMA_DEFAULT_MEDIA_QUOTA", str(DEFAULT_MEDIA_PER_DAY)))
        sess_limit = max_sessions or int(os.environ.get("ORVIMA_DEFAULT_SESSIONS", str(DEFAULT_MAX_SESSIONS)))

        conn.execute(
            """
            INSERT INTO users (
                id, email, name, plan, role, password_hash, created_at,
                active, max_requests_per_day, max_media_per_day, max_sessions
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                user_id,
                norm_email,
                name.strip() or norm_email.split("@")[0],
                plan,
                role,
                _hash_password(password),
                now,
                req_limit,
                med_limit,
                sess_limit,
            ),
        )
        key_meta, raw_key = _issue_key_locked(conn, user_id)
        session_token = _issue_session_locked(conn, user_id)
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        conn.commit()
        return {
            "user": _row_to_user(row).to_public(),
            "api_key": raw_key,
            "key": key_meta,
            "session_token": session_token,
        }


def login_user(email: str, password: str) -> dict | None:
    norm_email = email.strip().lower()
    with _LOCK, _connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (norm_email,)).fetchone()
        if not row or not bool(row["active"]):
            return None
        if not _verify_password(password, str(row["password_hash"])):
            return None
        token = _issue_session_locked(conn, str(row["id"]))
        keys = _list_keys_locked(conn, str(row["id"]))
        conn.commit()
        return {"user": _row_to_user(row).to_public(), "session_token": token, "keys": keys}


def _list_keys_locked(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    today = _today_str()
    rows = conn.execute(
        "SELECT * FROM api_keys WHERE user_id = ? ORDER BY created_at DESC",
        (user_id,),
    ).fetchall()
    out: list[dict] = []
    for r in rows:
        same_day = str(r["usage_day"]) == today
        out.append({
            "id": str(r["id"]),
            "key_prefix": str(r["key_prefix"]),
            "label": str(r["label"]),
            "scopes": str(r["scopes"]),
            "requests_today": int(r["requests_today"]) if same_day else 0,
            "media_today": int(r["media_today"]) if same_day else 0,
            "usage_day": today,
            "last_used_at": r["last_used_at"],
            "created_at": float(r["created_at"]),
            "revoked": bool(r["revoked"]),
        })
    return out


def verify_session_token(token: str) -> UserRecord | None:
    if not token:
        return None
    now = time.time()
    with _LOCK, _connect() as conn:
        row = conn.execute(
            """
            SELECT u.* FROM user_sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1
            """,
            (_hash_secret(token), now),
        ).fetchone()
        return _row_to_user(row) if row else None


def list_user_keys(user_id: str) -> list[dict]:
    with _LOCK, _connect() as conn:
        return _list_keys_locked(conn, user_id)


def create_user_key(user_id: str, label: str = "key", scopes: str = "browse,brain,media") -> dict:
    with _LOCK, _connect() as conn:
        meta, raw = _issue_key_locked(conn, user_id, label=label.strip() or "key", scopes=scopes)
        conn.commit()
        return {"key": meta, "api_key": raw}


def revoke_user_key(user_id: str, key_id: str) -> bool:
    with _LOCK, _connect() as conn:
        cur = conn.execute(
            "UPDATE api_keys SET revoked = 1 WHERE id = ? AND user_id = ?",
            (key_id, user_id),
        )
        conn.commit()
        return cur.rowcount > 0


def usage_for_user(user_id: str) -> dict:
    today = _today_str()
    with _LOCK, _connect() as conn:
        urow = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not urow:
            return {}
        user = _row_to_user(urow)
        agg = conn.execute(
            """
            SELECT COALESCE(SUM(requests_today), 0) AS reqs,
                   COALESCE(SUM(media_today), 0) AS meds
            FROM api_keys WHERE user_id = ? AND usage_day = ?
            """,
            (user_id, today),
        ).fetchone()
        return {
            "day": today,
            "requests_today": int(agg["reqs"]),
            "media_today": int(agg["meds"]),
            "max_requests_per_day": user.max_requests_per_day,
            "max_media_per_day": user.max_media_per_day,
        }


def verify_and_meter_api_key(
    raw_key: str,
    *,
    increment: bool = True,
    count_media: bool = False,
) -> tuple[UserRecord, dict] | None:
    """Validate an ``orv_...`` API key and atomically charge its daily quota."""
    if not raw_key or not raw_key.startswith("orv_"):
        return None
    today = _today_str()
    now = time.time()
    key_hash = _hash_secret(raw_key)

    with _LOCK, _connect() as conn:
        krow = conn.execute("SELECT * FROM api_keys WHERE key_hash = ?", (key_hash,)).fetchone()
        if not krow or bool(krow["revoked"]):
            return None
        urow = conn.execute("SELECT * FROM users WHERE id = ?", (krow["user_id"],)).fetchone()
        if not urow or not bool(urow["active"]):
            return None
        user = _row_to_user(urow)

        agg = conn.execute(
            """
            SELECT COALESCE(SUM(requests_today), 0) AS reqs,
                   COALESCE(SUM(media_today), 0) AS meds
            FROM api_keys WHERE user_id = ? AND usage_day = ?
            """,
            (user.id, today),
        ).fetchone()
        used_reqs = int(agg["reqs"])
        used_meds = int(agg["meds"])

        if increment:
            if used_reqs >= user.max_requests_per_day:
                raise QuotaExceededError(
                    f"Daily request quota ({user.max_requests_per_day}/day) reached for {user.email}."
                )
            if count_media and used_meds >= user.max_media_per_day:
                raise QuotaExceededError(
                    f"Daily media quota ({user.max_media_per_day}/day) reached for {user.email}."
                )

            same_day = str(krow["usage_day"]) == today
            new_reqs = (int(krow["requests_today"]) if same_day else 0) + 1
            new_meds = (int(krow["media_today"]) if same_day else 0) + (1 if count_media else 0)
            conn.execute(
                """
                UPDATE api_keys
                SET requests_today = ?, media_today = ?, usage_day = ?, last_used_at = ?
                WHERE id = ?
                """,
                (new_reqs, new_meds, today, now, str(krow["id"])),
            )
            conn.commit()
            used_reqs += 1
            if count_media:
                used_meds += 1

        return user, {
            "key_id": str(krow["id"]),
            "key_prefix": str(krow["key_prefix"]),
            "scopes": str(krow["scopes"]),
            "requests_today": used_reqs,
            "media_today": used_meds,
            "max_requests_per_day": user.max_requests_per_day,
            "max_media_per_day": user.max_media_per_day,
        }


def userbase_stats() -> dict:
    cap = int(os.environ.get("ORVIMA_MAX_USERS", str(DEFAULT_MAX_USERS)))
    with _LOCK, _connect() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        active_keys = int(conn.execute("SELECT COUNT(*) FROM api_keys WHERE revoked = 0").fetchone()[0])
    return {"users": total, "max_users": cap, "active_keys": active_keys}
