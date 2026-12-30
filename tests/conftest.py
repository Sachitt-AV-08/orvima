"""Test configuration for orvima.

Adds a sibling `sentinel` checkout to `sys.path` when one is present, so the
gate tests in `test_sentinel_gate.py` exercise the real policy rather than a
stub. orvima does not depend on sentinel at runtime, so this is test-only and
the tests skip cleanly when it is absent.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.pop("ORVIMA_REDIS_URL", None)  # tests keep nothing outside this program

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _find_sentinel_src() -> Path | None:
    candidates: list[Path] = []
    env = os.environ.get("SENTINEL_SRC")
    if env:
        candidates.append(Path(env))
    candidates.append(ROOT.parent / "sentinel" / "src")
    candidates.append(Path.home() / "agent-stack" / "sentinel" / "src")
    for candidate in candidates:
        if (candidate / "sentinel" / "policy.py").is_file():
            return candidate
    return None


_sentinel = _find_sentinel_src()
if _sentinel is not None and str(_sentinel) not in sys.path:
    sys.path.insert(0, str(_sentinel))


# --- browser isolation for the real-mode tests -------------------------------
#
# Two separate collisions made these tests fail for reasons that had nothing to
# do with the code under test:
#
# 1. Every run used the real profile at ~/.orvima/profile, which the user's own
#    Edge session also opens. Chromium then exits with code 21 - "profile in
#    use" - and the failure surfaces as a misleading "Target page, context or
#    browser has been closed".
# 2. detect_channel() auto-selects msedge when Edge is installed, so the tests
#    launched the user's browser rather than the bundled one the suite expects.
#
# Both are fixed by pointing the tests at a throwaway profile and the bundled
# Chromium. Set before any test module imports orvima.browser, because the
# profile directory is read in BrowserController.__init__.
_TEST_PROFILE = Path(os.environ.get("TEMP", ".")) / "orvima-test-profile"
os.environ.setdefault("ORVIMA_PROFILE", str(_TEST_PROFILE))
os.environ.setdefault("ORVIMA_BROWSER", "chromium")
# Nor anything else in the developer's ~/.orvima: runs, downloads, songs and pictures were left there.
# A new home folder for the whole run, before orvima is imported, and for the programs that tests start.
_HOME = Path.home()
for _name, _folder in (
    ("PLAYWRIGHT_BROWSERS_PATH", ".cache/ms-playwright"),
    ("PLAYWRIGHT_BROWSERS_PATH", "Library/Caches/ms-playwright"),
    ("HF_HOME", ".cache/huggingface"),
):
    if (_HOME / _folder).is_dir():
        os.environ.setdefault(_name, str(_HOME / _folder))
_TEST_HOME = tempfile.mkdtemp(prefix="orvima-test-home-")
atexit.register(shutil.rmtree, _TEST_HOME, ignore_errors=True)
os.environ["HOME"] = os.environ["USERPROFILE"] = _TEST_HOME
# Never the developer's own saved keys: a test must not spend them.
os.environ["ORVIMA_KEYS_DIR"] = str(_TEST_PROFILE / "no-keys")


# --- hands off the real mouse and keyboard -----------------------------------
#
# The desktop loop dispatches through REMOTE_TOOLS, so patching
# `remote_desktop.desktop_click` in a test does not stop the click: the suite
# used to click the developer's actual screen. Block it at the last function
# before Windows instead. Tests can read what would have been sent.
@pytest.fixture(autouse=True)
def desktop_events(monkeypatch):
    from orvima import front_window, remote_desktop, window_only

    # Nor pull windows to the front while the developer is working.
    monkeypatch.setattr(front_window, "front_window", lambda: front_window.Window(1, 1, "App"))
    monkeypatch.setattr(front_window, "_raise_window", lambda handle: None)
    monkeypatch.setattr(front_window, "_windows", dict)
    monkeypatch.setattr(front_window, "OPEN_SECONDS", 0)
    monkeypatch.setattr(remote_desktop, "NOTE_SECONDS", 0)
    monkeypatch.setattr(window_only, "layers", lambda _w: [window_only.Layer((0, 0, 9999, 9999), True)])
    events: list[tuple] = []
    for name in ("_win32_move_cursor", "_win32_click", "_win32_scroll", "_win32_type_text", "_win32_hotkey"):
        monkeypatch.setattr(remote_desktop, name, lambda *a, _n=name[7:], **k: events.append((_n, *a)))
    monkeypatch.setattr(remote_desktop, "_win32_box_text", lambda: None)
    monkeypatch.setattr("os.startfile", lambda target: events.append(("open", target)), raising=False)
    return events


# --- nor the microphone, the speakers, a browser window or a phone -------------
#
# The voice tests used to record the room, talk out loud and open a page on the
# developer's screen, and `adb` finds whatever phone is plugged in. Each of these
# is now a stand-in that fails, so a test has to bring its own.
@pytest.fixture(autouse=True)
def no_real_devices(monkeypatch):
    import webbrowser

    from orvima import android, voice, voice_call

    class _Refuses:
        def __getattr__(self, name):
            raise AssertionError(f"a test reached the real sound hardware ({name})")

    def _no_phone():
        raise android.AdbError("adb is blocked in tests")

    opened: list[str] = []
    for module in (voice, voice_call):
        monkeypatch.setattr(module, "sd", _Refuses(), raising=False)
    monkeypatch.setattr(webbrowser, "open", lambda url, *_a, **_k: opened.append(url) or True)
    monkeypatch.setattr(android, "find_adb", _no_phone)
    return opened


@pytest.fixture(autouse=True)
def _nothing_kept_from_the_last_test():
    from orvima import api_voice_chat, cache, planner

    cache.clear()
    planner.forget_local()
    api_voice_chat._no_worker_until.clear()


@pytest.fixture(autouse=True)
def _no_cursor_on_the_real_screen(monkeypatch):
    """Orvima's own cursor would fly over the screen of whoever runs the tests. A test of it turns it on."""
    from orvima import own_cursor

    monkeypatch.setattr(own_cursor, "wanted", lambda: False)
