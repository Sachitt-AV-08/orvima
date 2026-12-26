"""Who is asking: the person at this machine, its owner elsewhere, or a stranger.

Binding to 127.0.0.1 does not mean every request comes from this machine. A
tunnel (cloudflared, ngrok, ssh -R) connects *from* loopback while carrying a
stranger's request, and a DNS-rebinding page reaches loopback from the user's
own browser. Both look local to a check that only reads the bind address, so
this module looks at the request itself.

Remote requests under ``/api`` and ``/ws`` are refused unless they carry the
owner's token. The exceptions are listed in ``PUBLIC_PREFIXES``; a new route is
therefore private until somebody decides otherwise.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
from typing import Any
from urllib.parse import parse_qs, urlsplit

from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

TOKEN_HEADER = "X-Orvima-Token"

#: Reachable without the owner's token. Each still applies its own checks
#: (account, API key, passphrase); none of them can see or drive a device.
PUBLIC_PREFIXES = (
    "/api/health",
    "/api/tools",
    "/api/brain",
    "/api/users/",
    "/api/v1/",
    "/api/chat",
    "/api/voice/",
    "/api/media/",
    "/api/owner/",
)

_FORWARDING_HEADERS = ("cf-connecting-ip", "x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded")
_LOCAL_ORIGIN = re.compile(r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$")


def configured_token() -> str | None:
    """The owner's API token, or None. Blank counts as unset."""
    return os.environ.get("ORVIMA_API_TOKEN", "").strip() or (_run_token if _locked else None)


#: Made for this run when ORVIMA_API_TOKEN is not set. Not in the environment, which other programs inherit.
_run_token: str | None = None
#: Whether every request that acts needs that token, as in the laptop app.
_locked = False
#: Where this program serves the pages a person says yes on.
_approval_ports: set[int] = set()

APPROVAL_PAGE_REFUSED = "that is Orvima's approval page. Only the user can open it and answer there."


def note_approval_port(port: int) -> None:
    """From now on the AI's own browser keeps away from this address."""
    _approval_ports.add(port)


def open_approvals(port: int) -> str:
    """The link to the approval page on this port. It carries a token made for this run, unless the owner set one."""
    global _run_token
    note_approval_port(port)
    page = f"http://127.0.0.1:{port}/phone"
    if configured_token():
        return page
    _run_token = _run_token or secrets.token_urlsafe(32)
    # After the #, so it is never sent to a server. The page takes it out of the address at once.
    return f"{page}#token={_run_token}"


def lock(port: int) -> str:
    """Make every request that acts on this port need a token, and return it: the owner's, or one for this run."""
    global _run_token, _locked
    note_approval_port(port)
    owners = configured_token()
    if owners:
        return owners
    _run_token, _locked = _run_token or secrets.token_urlsafe(32), True
    return _run_token


def is_approval_address(url: str) -> bool:
    """Whether this leads to the approval pages of this run, however the address is written."""
    text = re.sub(r"[\x00-\x20]+", "", str(url or "")).removeprefix("view-source:")
    try:
        parts = urlsplit(text if re.match(r"[a-z][a-z0-9+.-]*://", text, re.I) else f"http://{text}")
        host, port = (parts.hostname or "").rstrip("."), parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return False
    if port not in _approval_ports:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        # The old spellings that browsers still accept: 127.1, 2130706433.
        address = ipaddress.ip_address(host if ":" in host else socket.inet_aton(host))
    except (ValueError, OSError):
        return False
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_loopback or address.is_unspecified


def without_token(value: Any) -> Any:
    """`value` with this run's token taken out, for anything that goes to the AI."""
    if _run_token is None:
        return value
    if isinstance(value, str):
        return value.replace(_run_token, "***")
    if isinstance(value, dict):
        return {k: without_token(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(without_token(v) for v in value)
    return value


def cors_origins() -> list[str]:
    extra = [o.strip() for o in os.environ.get("ORVIMA_CORS_ORIGINS", "").split(",") if o.strip()]
    base = [
        "https://orvima.in",
        "https://www.orvima.in",
        "http://127.0.0.1",
        "http://localhost",
        "http://127.0.0.1:8301",
        "http://localhost:3000",
    ]
    return list(dict.fromkeys([*base, *extra]))


_PHONE_MARK = "orvima.linked_phone"
#: Compared by identity. A scope is made by the server, so nothing a client sends can put this object in one.
_PHONE_LET_IN = object()


def as_linked_phone(scope: dict[str, Any]) -> dict[str, Any]:
    """This request with the mark that `phone_door` has checked it. Only that door may call this."""
    return {**scope, _PHONE_MARK: _PHONE_LET_IN}


def is_linked_phone(conn: HTTPConnection) -> bool:
    """Whether the door for linked phones let this in: one of the owner's phones, on a route meant for it."""
    return conn.scope.get(_PHONE_MARK) is _PHONE_LET_IN


def _is_loopback_name(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_local(conn: HTTPConnection) -> bool:
    """True only for a direct request from this machine, to this machine."""
    if is_linked_phone(conn) or any(h in conn.headers for h in _FORWARDING_HEADERS):
        return False
    client = conn.client.host if conn.client else ""
    # "testclient" is Starlette's in-process client; no socket can report it.
    if client != "testclient" and not _is_loopback_name(client):
        return False
    try:
        host = urlsplit(f"//{conn.headers.get('host', '')}").hostname or ""
    except ValueError:
        return False
    if not _is_loopback_name(host) and not (client == "testclient" and host == "testserver"):
        return False
    # Another website open in the user's browser is not the user.
    origin = conn.headers.get("origin")
    return origin is None or bool(_LOCAL_ORIGIN.match(origin)) or origin in cors_origins()


def offered_token(conn: HTTPConnection) -> str:
    """The owner token this request presents, from any header a client uses.

    ``X-API-Key`` is accepted because the web app and the phone have a single
    key field; anything starting with ``orv_`` is a per-user key, not this.
    """
    auth = conn.headers.get("Authorization", "")
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    candidates = [conn.headers.get(TOKEN_HEADER, "").strip(), conn.headers.get("X-API-Key", "").strip(), bearer]
    if conn.scope["type"] == "websocket":
        query = parse_qs(conn.scope.get("query_string", b"").decode("latin-1"))
        candidates += [query.get(name, [""])[0] for name in ("token", "api_key")]
    return next((c for c in candidates if c and not c.startswith(("orv_", "orvs_"))), "")


def is_owner(conn: HTTPConnection) -> bool:
    """Whether this caller may see and control the owner's devices.

    With no token configured only someone at this machine qualifies, so putting
    an unconfigured server behind a tunnel exposes nothing. `orvima mcp --watch`
    always has a token: the AI it serves is at this machine too. A linked phone is the owner's, wherever it is.
    """
    if is_linked_phone(conn):
        return True
    expected = configured_token() or _run_token
    if expected is None:
        return is_local(conn)
    return hmac.compare_digest(offered_token(conn).encode(), expected.encode())


def _has_user_key(conn: HTTPConnection) -> bool:
    from .users import verify_and_meter_api_key  # noqa: PLC0415

    query = parse_qs(conn.scope.get("query_string", b"").decode("latin-1"))
    key = conn.headers.get("X-API-Key", "") or query.get("api_key", [""])[0]
    return bool(key.startswith("orv_") and verify_and_meter_api_key(key, increment=False))


class RemoteAccessMiddleware:
    """Refuse remote access to private routes before any handler runs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        private = path.startswith("/ws/") or (path.startswith("/api/") and not path.startswith(PUBLIC_PREFIXES))
        conn = HTTPConnection(scope)
        if not private or is_local(conn) or is_owner(conn):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            # A phone or PC may *join* with a per-user key; it cannot see others.
            if _has_user_key(conn):
                await self.app(scope, receive, send)
                return
            await receive()
            await send({"type": "websocket.close", "code": 4401})
            return
        detail = (
            "remote access needs the owner's token: set ORVIMA_API_TOKEN on the server "
            f"and send it as {TOKEN_HEADER}"
        )
        body = json.dumps({"detail": detail}).encode()
        await send({
            "type": "http.response.start",
            "status": 401,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})
