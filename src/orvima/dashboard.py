"""Orvima Studio IDE & local control workbench: served at `127.0.0.1:8301`."""

from __future__ import annotations

from pathlib import Path

from fastapi.responses import HTMLResponse

from .phone import PAGE_HEADERS, QUESTION_JS

_TEMPLATE_PATH = Path(__file__).with_name("templates") / "dashboard.html"
DASHBOARD_PAGE = _TEMPLATE_PATH.read_text(encoding="utf-8").replace("  /* QUESTIONS */\n", QUESTION_JS)
PAGE = DASHBOARD_PAGE


def dashboard_page() -> HTMLResponse:
    """The control dashboard, served by orvima itself."""
    return HTMLResponse(DASHBOARD_PAGE, headers=PAGE_HEADERS)
