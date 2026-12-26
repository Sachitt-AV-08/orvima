"""What a new user copies has to work. The site once told developers to install a package that did not exist."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

import orvima

ROOT = Path(__file__).resolve().parent.parent
SHOWN = [
    "README.md", "install.ps1", "install.sh", "docs/index.html", "docs/quickstart.md", "src/orvima/__init__.py",
    ".github/workflows/release.yml", "web/public/index.html", "web/src/app/(glass)/docs/page.tsx",
]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("name", SHOWN)
def test_nobody_is_sent_to_pypi(name):
    """orvima is not on PyPI, so whoever took the name would be installed. Drop this once it is published."""
    bare = re.findall(r"install\s+(?:-\S+\s+)*[\"']?orvima(?:\[\w+\])?[\"']?(?!\s*@|\S)(?!\s*@).*", read(name))
    assert not bare


def test_every_place_gives_the_same_version():
    declared = re.search(r'^version = "([^"]+)"', read("pyproject.toml"), re.M).group(1)
    assert declared == orvima.__version__
    assert f"## [{declared}]" in read("CHANGELOG.md")


def test_the_windows_installer_never_closes_the_users_terminal():
    assert not re.search(r"^\s*exit\b", read("install.ps1"), re.M)


def test_the_installers_are_readable_in_any_console():
    assert read("install.ps1").isascii() and read("install.sh").isascii()


@pytest.mark.skipif(not shutil.which("sh"), reason="needs sh")
def test_the_unix_installer_is_plain_sh(tmp_path):
    script = read("install.sh")
    assert not re.search(r"\[\[|pipefail|\w+\+?=\(", script)
    # From a file: fed through a pipe, sh once never answered on a Windows runner.
    (tmp_path / "install.sh").write_bytes(script.encode("ascii"))
    checked = subprocess.run(
        ["sh", "-n", "install.sh"], cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, timeout=120
    )
    assert checked.returncode == 0, checked.stderr
