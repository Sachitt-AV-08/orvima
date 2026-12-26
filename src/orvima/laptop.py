"""Orvima as a laptop app: its own window, its own server, and an icon by the clock.

The window shows Orvima Chat from a server inside this program. That server
listens on this computer only and wants a password made for this run, which only
the window is given. Closing the window leaves Orvima running, so jobs and
standing orders carry on; Quit, by the clock, ends it.

One copy runs at a time. Opening the app again brings the first one forward.
"""

from __future__ import annotations

import hashlib
import logging
import os
import runpy
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import phone_door, sun

#: Not 8301: `orvima serve` may be running there, with somebody else's password or none.
PORTS = range(8311, 8321)
NAME = "Orvima"
#: Helpers that other parts of Orvima start as `python -m ...`. Inside the packed app there is no python to ask.
HELPERS = ("orvima.picture_engine", "yt_dlp")
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

log = logging.getLogger("orvima.laptop")


def folder() -> Path:
    return Path.home() / ".orvima" / "app"


def packed() -> bool:
    return bool(getattr(sys, "frozen", False))


def _write_to_a_file() -> None:
    """A program with a window has no console, and printing to one that is not there fails."""
    folder().mkdir(parents=True, exist_ok=True)
    path = folder() / "orvima.log"
    fresh = not path.exists() or path.stat().st_size > 1_000_000
    out = path.open("w" if fresh else "a", encoding="utf-8", errors="replace", buffering=1)
    if sys.stdout is None:
        sys.stdout = out
    if sys.stderr is None:
        sys.stderr = out
    logging.basicConfig(stream=out, level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    log.setLevel(logging.INFO)


class OnlyCopy:
    """Whether this is the first copy for this Orvima folder, and a way for later ones to knock."""

    def __init__(self, name: str = "") -> None:
        name = name or "OrvimaLaptop-" + hashlib.sha256(os.path.normcase(folder()).encode()).hexdigest()[:12]
        self.first = True
        self._knock = None
        if os.name != "nt":
            return
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        self._k32.CreateEventW.restype = wintypes.HANDLE
        self._k32.SetEvent.argtypes = [wintypes.HANDLE]
        self._k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._knock = self._k32.CreateEventW(None, False, False, f"Local\\{name}")
        self.first = ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS

    def knock(self) -> None:
        if self._knock:
            self._k32.SetEvent(self._knock)

    def on_knock(self, act: Any) -> None:
        def wait() -> None:
            while self._k32.WaitForSingleObject(self._knock, 0xFFFFFFFF) == 0:
                act()

        if self._knock:
            threading.Thread(target=wait, daemon=True, name="orvima-knock").start()


class Server:
    """Orvima's server, on the first free port, in a thread of this program."""

    def __init__(self) -> None:
        import uvicorn  # noqa: PLC0415

        from . import api_access, front_window  # noqa: PLC0415
        from .api import create_app  # noqa: PLC0415
        from .cli import _keep_jobs  # noqa: PLC0415

        self._socket = self._take_a_port()
        self.port = self._socket.getsockname()[1]
        self.token = api_access.lock(self.port)
        front_window.own_windows_approve = True
        os.environ.setdefault("ORVIMA_MODE", "real")
        self.app = create_app("127.0.0.1")
        _keep_jobs(self.app)
        self._uvicorn = uvicorn.Server(uvicorn.Config(self.app, log_level="warning", log_config=None, access_log=False))
        self._thread = threading.Thread(
            target=self._uvicorn.run, kwargs={"sockets": [self._socket]}, daemon=True, name="orvima-server"
        )

    @staticmethod
    def _take_a_port() -> socket.socket:
        for port in PORTS:
            taken = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name == "nt":
                # Without this another program could listen on the same port and be handed our visitors.
                taken.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                taken.bind(("127.0.0.1", port))
                return taken
            except OSError:
                taken.close()
        raise RuntimeError(f"ports {PORTS.start} to {PORTS.stop - 1} are all in use by other programs")

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def page(self) -> str:
        return f"{self.base}/chat/#token={self.token}"

    def start(self, seconds: float = 30) -> Server:
        self._thread.start()
        end = time.monotonic() + seconds
        while not self._uvicorn.started:
            if not self._thread.is_alive() or time.monotonic() > end:
                raise RuntimeError("Orvima's server did not start")
            time.sleep(0.05)
        return self

    def stop(self) -> None:
        from .api import store  # noqa: PLC0415

        phone_door.door.close()
        for session in list(store.list()):
            try:
                store.delete(session.id)
            except Exception:  # noqa: BLE001 - leaving, one stuck browser must not keep the rest open
                log.warning("a session did not close", exc_info=True)
        self._uvicorn.should_exit = True
        self._thread.join(5)

    def waiting(self) -> dict[str, str]:
        """What needs a yes now: its id, and what it is about."""
        import httpx  # noqa: PLC0415

        found = {}
        head = {"X-Orvima-Token": self.token}
        for path, rows, key in (
            ("/api/approvals?gate=1", "approvals", "id"), ("/api/device/approvals", "pending", "approval_id"),
        ):
            answer = httpx.get(self.base + path, headers=head, timeout=5, trust_env=False).json()
            for row in answer.get(rows) or []:
                found[str(row.get(key))] = str(row.get("reason") or "A step needs your yes")
        return found


def starts_with_windows() -> bool:
    import winreg  # noqa: PLC0415

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, NAME)[0])
    except OSError:
        return False


def start_with_windows(on: bool) -> None:
    import winreg  # noqa: PLC0415

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{sys.executable}" --hidden')
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass


def _picture() -> Any:
    """The Orvima mark: a ring with a gap, and the step that waits in it for your yes.

    Drawn at a size that stays sharp when Windows shrinks it. The same shape as ``web/public/icon.svg``.
    """
    from math import cos, radians, sin  # noqa: PLC0415

    from PIL import Image, ImageDraw  # noqa: PLC0415

    size = 256
    image = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    pen, u = ImageDraw.Draw(image), size * 2 / 128
    pen.rounded_rectangle((0, 0, 128 * u - 1, 128 * u - 1), 30 * u, fill="#06282c")

    def dot(angle: float, radius: float, colour: str) -> None:
        x, y = 64 + 33 * cos(radians(angle)), 64 + 33 * sin(radians(angle))
        pen.ellipse(((x - radius) * u, (y - radius) * u, (x + radius) * u, (y + radius) * u), fill=colour)

    edge = 33 + 6.8  # the arc is drawn inwards from its outer edge
    pen.arc(((64 - edge) * u, (64 - edge) * u, (64 + edge) * u, (64 + edge) * u), -5, 275, "#ffffff", round(13.6 * u))
    dot(-5, 6.8, "#ffffff")
    dot(-85, 6.8, "#ffffff")
    dot(-45, 10.2, "#ff7440")
    return image.resize((size, size), Image.LANCZOS)


class App:
    def __init__(self, server: Server, *, hidden: bool) -> None:
        import webview  # noqa: PLC0415

        self.server, self.shown, self.leaving, self._told = server, not hidden, False, False
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
        self.window = webview.create_window(
            NAME, server.page, width=1280, height=820, min_size=(380, 560), hidden=hidden,
            background_color="#CDEBEA", text_select=True, zoomable=True,
        )
        self.window.events.closing += self._closing
        self.window.events.minimized += self._away
        self.window.events.restored += self._back
        self.window.events.maximized += self._back
        #: The part that shows the sun and the drawings, or None where it cannot run.
        self.stage: Any = None
        #: Another program already uses the key that calls Orvima.
        self.key_taken = False
        self.tray = self._tray()
        # The owner made this link, or finds out here that somebody else did.
        phone_door.door.on_linked.append(lambda name: self.tell(f"{name} is linked to this computer"))

    def _tray(self) -> Any:
        import pystray  # noqa: PLC0415

        item = pystray.MenuItem
        rows = [item("Open Orvima", lambda: self.show(), default=True)]
        if packed() and os.name == "nt":
            rows.append(item(
                "Start with Windows", lambda: start_with_windows(not starts_with_windows()),
                checked=lambda _i: starts_with_windows(),
            ))
        if os.name == "nt":
            rows += [
                pystray.Menu.SEPARATOR,
                item("Show the sun", lambda: self.sun_on(not sun.settings()["sun"]),
                     checked=lambda _i: sun.settings()["sun"]),
                item("Draw on the screen", lambda: self.chose("draw")),
                item("Whiteboard", lambda: self.chose("board")),
                item("Clear the drawing", lambda: self.chose("clear")),
            ]
        rows += [pystray.Menu.SEPARATOR, item("Quit Orvima", lambda: self.quit())]
        return pystray.Icon(NAME, _picture(), NAME, pystray.Menu(*rows))

    def tell(self, words: str) -> None:
        try:
            self.tray.notify(words, NAME)
        except Exception:  # noqa: BLE001 - a missing notice is no reason to stop
            log.warning("could not show a notice", exc_info=True)

    def show(self) -> None:
        self.shown = True
        self._back()
        self.window.show()
        self._unfold()

    def _unfold(self) -> None:
        """Out of the taskbar, as large as it was: pywebview's own restore() makes a full window small."""
        handle = self._handle()
        if not handle:
            self.window.restore()
            return
        import ctypes  # noqa: PLC0415

        u32 = ctypes.WinDLL("user32")
        for name in ("IsIconic", "SetForegroundWindow"):
            getattr(u32, name).argtypes = [ctypes.c_void_p]
        u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        if u32.IsIconic(handle):
            u32.ShowWindow(handle, 9)  # SW_RESTORE
        u32.SetForegroundWindow(handle)

    # The sun, while the window is away.

    def _raise_stage(self) -> None:
        """Start the part that draws on the screen. Orvima works without it."""
        if os.name != "nt":
            return
        try:
            from . import api_sun, doing, hole, overlay  # noqa: PLC0415

            self.stage = overlay.stage()
            chosen = sun.settings()
            self.stage.settings(chosen)
            self.stage.do(lambda: setattr(self.stage, "sun", overlay.Sun(
                self.stage, place=chosen["place"], opened=self.show, chose=self.chose,
                placed=lambda place: sun.change(place=place),
            )))
            sun.follow(self._settings_changed)
            api_sun.host = self
            self._listen(chosen["key"])
            doing.before_opening.append(self.make_room)
        except Exception:  # noqa: BLE001
            log.warning("the sun could not start", exc_info=True)
            self.stage = None
            return
        threading.Thread(target=self._follow, daemon=True, name="orvima-sun").start()
        scales = {m.scale for m in self.stage.screens}
        threading.Thread(target=lambda: [hole.warm_up(s) for s in scales], daemon=True, name="orvima-warm-up").start()
        if not self.shown:
            self._away()

    def _on_stage(self, act: Any) -> None:
        if self.stage is None:
            return
        try:
            self.stage.do(act)
        except Exception:  # noqa: BLE001 - the window matters more than the sun
            log.warning("the sun did not answer", exc_info=True)

    def _away(self, *_: Any) -> None:
        """The window went to the taskbar or was closed: the sun comes up."""
        if self.stage is not None and not self.leaving and sun.settings()["sun"]:
            self._on_stage(lambda: self.stage.sun.rise())

    def make_room(self) -> None:
        """A job is about to open an app: the window falls into a small black hole and the sun is left."""
        chosen = sun.settings()
        if self.stage is None or self.leaving or not (chosen["sun"] and chosen["hole"]) or not self._window_in_sight():
            return
        from . import overlay  # noqa: PLC0415

        handle = self._handle()
        shot = overlay.picture_of(handle) if handle and chosen["motion"] else None
        if shot is None:
            self.window.minimize()  # and the sun comes up as it always does
            return
        self._on_stage(lambda: (self.stage.sun.swallow(shot), self.stage._set_pace()))
        overlay.no_shrinking(handle, True)
        try:
            self.window.minimize()
        finally:
            overlay.no_shrinking(handle, False)

    def _handle(self) -> int:
        try:
            return int(self.window.native.Handle.ToInt64())
        except AttributeError:
            return 0

    def _back(self, *_: Any) -> None:
        """The window is coming back. Nothing may lie over it, because it is where the person says yes."""
        if self.stage is not None:
            self._on_stage(lambda: (self.stage.sun.set(), self.stage.stop_drawing(), self.stage._drop_marks()))

    def _settings_changed(self, chosen: dict[str, Any]) -> None:
        self._on_stage(lambda: self.stage.settings(chosen))
        self._listen(chosen["key"])
        if not chosen["sun"]:
            self._on_stage(lambda: self.stage.sun.set())

    def _listen(self, on: bool) -> None:
        """Windows + Alt + O calls Orvima from any program."""
        def listen() -> None:
            self.key_taken = not self.stage.take_calls(pressed if on else None)

        def pressed() -> None:  # not on the stage's own thread, which the window waits for
            threading.Thread(target=self.called, daemon=True, name="orvima-called").start()

        self._on_stage(listen)

    def called(self) -> None:
        """The key was pressed: Orvima comes up ready to type in, or goes away if it was in front."""
        from .front_window import front_window  # noqa: PLC0415

        front = front_window()
        if front and front.owner == os.getpid() and self._window_in_sight():
            self.window.minimize()
            return
        self.show()
        try:
            self.window.evaluate_js("window.dispatchEvent(new Event('orvima-called'))")
        except Exception:  # noqa: BLE001 - the page may still be loading
            log.info("could not put the cursor in the message box", exc_info=True)

    def sun_on(self, on: bool) -> None:
        sun.change(sun=on)
        if on and not self._window_in_sight():
            self._away()

    def _window_in_sight(self) -> bool:
        try:
            from System.Windows.Forms import FormWindowState  # type: ignore[import-not-found]  # noqa: PLC0415

            return self.shown and self.window.native.WindowState != FormWindowState.Minimized
        except Exception:  # noqa: BLE001 - not Windows Forms
            return self.shown

    def chose(self, what: str) -> None:
        """Something picked in the sun's menu or by the clock. None of it can say yes to a step."""
        from . import api, doing, overlay  # noqa: PLC0415

        if what == "open":
            self.show()
        elif what == "away":
            self.sun_on(False)
            self.tell("The sun is away. To bring it back, right-click Orvima's icon by the clock.")
        elif what == "stop":
            doing.stop_everything(api.store)
        elif what == "clear":
            overlay.clear_everywhere()
        elif what in ("draw", "board") and self.stage is not None:
            try:
                self.stage.draw(board=what == "board")
            except overlay.Refused as exc:
                self.tell(str(exc))

    def draw(self, act: str) -> None:
        """From the owner's Settings page. The window steps back first, so there is a screen to draw on."""
        if act != "clear":
            self.window.minimize()
        self.chose({"pen": "draw"}.get(act, act))

    def _follow(self) -> None:
        """Keep what the sun says in step with what Orvima is doing."""
        from . import api, doing  # noqa: PLC0415

        follow = sun.Follow()
        while not self.leaving:
            time.sleep(.6)
            try:
                rows = doing.everything(api.store)
                voice = sys.modules.get("orvima.voice")
                look = follow.look(
                    rows, len(doing.waiting(api.get_gate())), time.monotonic(),
                    speaking=bool(getattr(voice, "_playing", False)),
                )
                can_stop = any(r["can_stop"] for r in rows)
                self._on_stage(lambda look=look, can_stop=can_stop: self.stage.sun.show(tuple(look), can_stop))
            except Exception:  # noqa: BLE001 - tried again in a moment
                log.info("could not tell what is going on", exc_info=True)

    def _closing(self) -> bool:
        if self.leaving:
            return True
        self.shown = False
        # Hiding the window from inside its own closing event can hang it.
        threading.Thread(target=lambda: (self.window.hide(), self._away()), daemon=True).start()
        if not self._told:
            self._told = True
            self.tell("Orvima is still running. To end it, right-click its icon by the clock and choose Quit.")
        return False

    def quit(self) -> None:
        self.leaving = True
        self.window.destroy()

    def _watch(self) -> None:
        """Say so when something needs a yes and nobody is looking at the window."""
        from .front_window import front_window  # noqa: PLC0415

        known: set[str] = set()
        while not self.leaving:
            time.sleep(2)
            try:
                now = self.server.waiting()
                front = front_window()
                if set(now) - known and not (front and front.owner == os.getpid()):
                    self.tell(f"Orvima is waiting for your yes. {next(now[i] for i in now if i not in known)}"[:240])
                known = set(now)
            except Exception:  # noqa: BLE001 - tried again in two seconds
                log.info("could not ask what is waiting", exc_info=True)

    def run(self) -> None:
        import webview  # noqa: PLC0415

        self.tray.run_detached()
        threading.Thread(target=self._watch, daemon=True, name="orvima-watch").start()
        self._raise_stage()
        try:
            webview.start(private_mode=False, storage_path=str(folder() / "window"))
        finally:
            self.leaving = True
            if self.stage is not None:
                self.stage.close()
            self.tray.stop()


def ready() -> bool:
    """Whether the window parts are installed: pip install "orvima[app]"."""
    from importlib.util import find_spec  # noqa: PLC0415

    return all(find_spec(name) for name in ("webview", "pystray"))


def run(*, hidden: bool = False) -> int:
    only = OnlyCopy()
    if not only.first:
        only.knock()
        return 0
    app = None
    try:
        server = Server().start()
        app = App(server, hidden=hidden)
        only.on_knock(app.show)
        app.run()
        server.stop()
    except Exception as exc:
        log.exception("Orvima could not run")
        if os.name == "nt" and packed():
            import ctypes  # noqa: PLC0415

            ctypes.windll.user32.MessageBoxW(
                None, f"Orvima could not start: {exc}\n\nDetails are in {folder() / 'orvima.log'}", NAME, 0x10
            )
        raise
    return 0


def _no_black_windows() -> None:
    """Helpers such as ffmpeg are console programs. Without this, each one would flash a window of its own."""
    if os.name != "nt":
        return
    import subprocess  # noqa: PLC0415

    start = subprocess.Popen.__init__
    chosen = subprocess.CREATE_NEW_CONSOLE | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW

    def quiet(self: Any, *args: Any, **kw: Any) -> None:
        if not kw.get("creationflags", 0) & chosen:
            kw["creationflags"] = kw.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        start(self, *args, **kw)

    subprocess.Popen.__init__ = quiet  # type: ignore[method-assign]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) >= 2 and argv[0] == "-m":
        if argv[1] not in HELPERS:
            return 2
        sys.argv = argv[1:]
        runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
        return 0
    _write_to_a_file()
    _no_black_windows()
    run(hidden="--hidden" in argv)
    # Threads of a browser or a voice that is still ending must not keep a closed app alive.
    logging.shutdown()
    os._exit(0)


if __name__ == "__main__":
    main()
