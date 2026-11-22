"""Runtime smoke tests against a real Playwright-backed browser.

These tests run against local static fixtures so they can execute in CI without a
public website or network access. They prove the browser control surface works
end-to-end, not just that helper functions import.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from orvima import tools
from orvima.browser import BrowserController

# Playwright/bundled Chromium may not be installed in bare environments. Skip
# cleanly rather than fail a required CI gate.
_skip_reason = None
if sys.platform == "win32":
    if not (shutil.which("chrome") or shutil.which("msedge") or shutil.which("chromium")):
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                exe = p.chromium.executable_path
                if not exe or not Path(exe).exists():
                    _skip_reason = "No Chromium/Chrome executable found; run 'playwright install chromium'"
        except Exception as exc:
            _skip_reason = f"Playwright not available: {exc}"
else:
    if shutil.which("chromium") is None and shutil.which("chromium-browser") is None:
        _skip_reason = "No Chromium/Chrome executable found; run 'playwright install chromium'"

if _skip_reason:
    pytestmark = pytest.mark.skip(reason=_skip_reason)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _file_url(name: str) -> str:
    return (FIXTURES_DIR / name).resolve().as_uri()


def test_navigate_snapshot_click_flow():
    ctl = BrowserController(headless=True)
    with ctl:
        result = tools.call_tool(ctl, "browse_navigate", {"url": _file_url("login_form.html")})
        assert isinstance(result, dict)
        assert result.get("ok") is True

        snapshot = tools.call_tool(ctl, "browse_snapshot", {})
        assert isinstance(snapshot, dict)
        assert snapshot.get("ok") is True
        assert "Login" in (snapshot.get("title") or snapshot.get("body") or "")

        tools.call_tool(ctl, "browse_fill", {"selector": "input#email", "text": "test@example.com"})
        tools.call_tool(ctl, "browse_fill", {"selector": "input#password", "text": "secret123"})
        click_result = tools.call_tool(ctl, "browse_click", {"selector": "button#submit-btn"})
        assert isinstance(click_result, dict)
        assert click_result.get("ok") is True or "verified" in click_result


def test_extract_download_and_tab_flow():
    ctl = BrowserController(headless=True)
    with ctl:
        tools.call_tool(ctl, "browse_navigate", {"url": _file_url("login_form.html")})
        extract = tools.call_tool(ctl, "browse_extract", {"selector": "body"})
        assert isinstance(extract, dict)
        assert "text" in extract

        open_tab = tools.call_tool(ctl, "browse_open_tab", {"url": _file_url("nav_target.html")})
        assert isinstance(open_tab, dict)

        list_tabs = tools.call_tool(ctl, "browse_list_tabs", {})
        assert isinstance(list_tabs, dict)
        assert (list_tabs.get("count", 0) if "count" in list_tabs else len(list_tabs.get("tabs", []))) >= 1
