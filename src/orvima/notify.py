"""A short message in the corner of the screen. `ORVIMA_NOTIFY=0` turns it off."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

# The words travel in the environment, never inside the script, so nothing in
# them can run.
_WINDOWS = """
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(1)
$t = $x.GetElementsByTagName('text')
$null = $t.Item(0).AppendChild($x.CreateTextNode($env:ORVIMA_TITLE))
$null = $t.Item(1).AppendChild($x.CreateTextNode($env:ORVIMA_BODY))
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""
_MAC = 'display notification (system attribute "ORVIMA_BODY") with title (system attribute "ORVIMA_TITLE")'


def _plain(text: str, longest: int) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return text if len(text) <= longest else text[: longest - 1] + "\u2026"


def notify(title: str, body: str = "") -> bool:
    """Show it. False when this computer has no way to."""
    if os.environ.get("ORVIMA_NOTIFY") == "0":
        return False
    title, body = _plain(title, 80) or "Orvima", _plain(body, 200)
    if os.name == "nt":
        root = os.environ.get("SystemRoot", r"C:\Windows")
        shell = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        command = [shell, "-NoProfile", "-NonInteractive", "-Command", _WINDOWS]
    elif sys.platform == "darwin":
        command = ["osascript", "-e", _MAC]
    elif shutil.which("notify-send"):
        command = ["notify-send", "--app-name=Orvima", "--", title, body]
    else:
        return False
    done = subprocess.run(
        command, env={**os.environ, "ORVIMA_TITLE": title, "ORVIMA_BODY": body}, capture_output=True, timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    return done.returncode == 0
