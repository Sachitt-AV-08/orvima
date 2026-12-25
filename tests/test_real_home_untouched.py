"""The suite must not leave anything in the ~/.orvima of whoever runs it."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from orvima import browser_helpers, mcp_guard


def test_home_is_a_folder_of_this_run():
    home = Path.home()
    assert home.name.startswith("orvima-test-home-") and home.is_relative_to(Path(tempfile.gettempdir()))
    assert mcp_guard._default_trace_dir().is_relative_to(home)
    assert Path(browser_helpers.DEFAULT_PROFILE).is_relative_to(home)
    started = subprocess.run(
        [sys.executable, "-c", "import pathlib; print(pathlib.Path.home())"],
        capture_output=True, text=True, check=True,
    )
    assert Path(started.stdout.strip()) == home
