"""Things worth keeping for a moment, so that nobody waits twice for the same work.

Kept in this program's own memory, always. With `ORVIMA_REDIS_URL` set, also in Redis, where several Orvima servers
share it and it outlives a restart. Redis is a help and never a need: when it is slow or gone, the work is done again.

Only bytes go in and out, and nothing that comes back is ever run or unpickled. Names are hashed, so a look at the list
of keys tells nobody what was said.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from collections import OrderedDict
from typing import Any

log = logging.getLogger(__name__)

#: The most this program keeps in its own memory.
MOST_BYTES = 32 * 1024 * 1024
#: One thing larger than this is not kept.
MOST_EACH = 4 * 1024 * 1024
#: Redis answers in about a millisecond. One that takes longer than this costs more than it saves.
REDIS_SECONDS = 0.25
#: How long a Redis that failed is left alone.
REDIS_REST = 30.0

_lock = threading.Lock()
_kept: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
_size = 0
_redis: Any = None
_redis_url = ""
_redis_rest_until = 0.0
_counts = {"found": 0, "found_in_redis": 0, "not_found": 0}


def name(kind: str, *parts: object) -> str:
    """The key for this thing. `parts` can be private: only their hash is kept."""
    whole = "\x1f".join(f"{len(str(p))}:{p}" for p in parts)
    return f"orvima:{kind}:{hashlib.sha256(whole.encode('utf-8', 'replace')).hexdigest()}"


def get(key: str) -> bytes | None:
    now = time.monotonic()
    with _lock:
        held = _kept.get(key)
        if held and held[0] > now:
            _kept.move_to_end(key)
            _counts["found"] += 1
            return held[1]
        if held:
            _drop(key)
    client = _client()
    if client is not None:
        try:
            value = client.get(key)
            left = client.pttl(key) if value is not None else 0
        except Exception as exc:  # noqa: BLE001 - any trouble with Redis means: do the work again
            _rest(exc)
        else:
            if isinstance(value, bytes):
                if left > 0:
                    _keep(key, value, left / 1000)
                with _lock:
                    _counts["found_in_redis"] += 1
                return value
    with _lock:
        _counts["not_found"] += 1
    return None


def put(key: str, value: bytes, seconds: float) -> None:
    if len(value) > MOST_EACH or seconds <= 0:
        return
    _keep(key, value, seconds)
    client = _client()
    if client is not None:
        try:
            client.set(key, value, px=max(1, int(seconds * 1000)))
        except Exception as exc:  # noqa: BLE001
            _rest(exc)


def clear() -> None:
    """Forget what this program keeps itself. Redis is shared, so it is left alone."""
    global _size
    with _lock:
        _kept.clear()
        _size = 0


def status() -> dict[str, Any]:
    """For the health page: how it is doing, and never what it holds."""
    client = _client()
    with _lock:
        return {
            "redis": "off" if not _redis_url else "on" if client is not None else "not answering",
            "kept": len(_kept), "kept_bytes": _size, **_counts,
        }


def _keep(key: str, value: bytes, seconds: float) -> None:
    global _size
    if len(value) > MOST_EACH:
        return
    with _lock:
        if key in _kept:
            _drop(key)
        _kept[key] = (time.monotonic() + seconds, value)
        _size += len(value)
        while _size > MOST_BYTES:
            _drop(next(iter(_kept)))


def _drop(key: str) -> None:
    global _size
    _size -= len(_kept.pop(key)[1])


def _client() -> Any:
    """The Redis to use now, or None. Connecting happens on first use, so a wrong address does not stop Orvima."""
    global _redis, _redis_url, _redis_rest_until
    url = os.environ.get("ORVIMA_REDIS_URL", "").strip()
    with _lock:
        if url != _redis_url:
            _redis, _redis_url, _redis_rest_until = None, url, 0.0
        if not url or time.monotonic() < _redis_rest_until:
            return None
        if _redis is None:
            try:
                import redis  # noqa: PLC0415

                _redis = redis.Redis.from_url(
                    url, socket_timeout=REDIS_SECONDS, socket_connect_timeout=REDIS_SECONDS, decode_responses=False,
                    protocol=2,  # some versions of the package stop at a server that does not know the newer greeting
                )
            except ImportError:
                log.warning('ORVIMA_REDIS_URL is set, but Redis support is missing. Run: pip install "orvima[cache]"')
                _redis_rest_until = float("inf")
            except ValueError:  # the address may hold a password, so it is not repeated
                log.warning("ORVIMA_REDIS_URL is not an address Redis can use. It looks like redis://localhost:6379/0")
                _redis_rest_until = float("inf")
        return _redis


def _rest(exc: Exception) -> None:
    global _redis_rest_until
    with _lock:
        _redis_rest_until = time.monotonic() + REDIS_REST
    log.warning("Redis did not answer (%s). Working without it for %d seconds.", type(exc).__name__, REDIS_REST)
