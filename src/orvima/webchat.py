"""Orvima Chat and the IDE, served by Orvima itself.

The pages are built from ``web/`` and kept in ``chat_page/`` (``python scripts/build_chat.py``), so any install has
them. Nothing here adds authority: every button calls a route that checks who is asking.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import FastAPI
from starlette.responses import FileResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

FOLDER = Path(__file__).with_name("chat_page")

# Windows reads these from the registry, where another program may have changed them.
for _kind, _end in (
    ("text/javascript", ".js"), ("text/css", ".css"), ("font/woff2", ".woff2"), ("image/svg+xml", ".svg"),
):
    mimetypes.add_type(_kind, _end)


class _Pages(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        reply = await super().get_response(path, scope)
        # A yes is given on this page, so no other site may show it inside its own.
        reply.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        reply.headers["X-Frame-Options"] = "DENY"
        reply.headers["Referrer-Policy"] = "no-referrer"
        reply.headers["Cache-Control"] = "no-cache"
        return reply


def mount(app: FastAPI) -> None:
    if not (FOLDER / "chat" / "index.html").is_file():
        return
    for part in ("chat", "ide", "_next", "glass"):
        app.mount(f"/{part}", _Pages(directory=FOLDER / part, html=part in ("chat", "ide")), name=f"chat-{part}")

    @app.get("/icon.svg", include_in_schema=False)
    def icon() -> FileResponse:
        return FileResponse(FOLDER / "icon.svg")


def mounted(app: FastAPI) -> bool:
    return any(getattr(route, "name", "") == "chat-chat" for route in app.routes)
