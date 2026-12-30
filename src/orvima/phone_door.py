"""A second, narrow door into Orvima, for the owner's own linked phones and nobody else.

Orvima's server listens on this computer only. A phone cannot reach it, and should not: that server can do
everything. This one listens on the network, with TLS, in front of the same app, and lets nothing past except what
`Guard.allows` names, for a phone whose key it knows.

A phone gets its key by linking. The computer shows a code, which works once and for five minutes. Both sides prove
they know it, together with the fingerprint of the certificate the phone was shown, so a program in between that has
a certificate of its own can neither pass itself off as this computer nor learn the code.

The door is open only while a phone is linked or being linked.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import ssl
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode

from . import api_access

#: Every address of this computer. Phones are on its network, not on the computer itself.
HOST = "0.0.0.0"
PORTS = range(8331, 8341)
#: Where a phone asks "where is my computer now?" after the address changed.
FIND_PORT = 8330
FIND_BYTES, FIND_A_SECOND = 512, 20

KEY_HEADER = b"x-orvima-phone"
#: No I, L, O, U, 0 or 1, which are misread when a person types them.
LETTERS = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
LINK_SECONDS = 300
WRONG_CODES = 10
#: So many wrong keys from one address in so many seconds, and it is not listened to until they are over.
WRONG_KEYS, WRONG_SECONDS = 20, 600
MB = 1024 * 1024
BODY, SOUND_BODY, LINK_BODY = 2 * MB, 30 * MB, 4096

NOT_INSTALLED = 'Linking a phone needs two parts that are not installed. To add them: pip install "orvima[app]"'

log = logging.getLogger("orvima.phones")


class Refused(RuntimeError):
    """Why linking cannot start, in words for the owner."""


def folder() -> Path:
    return Path.home() / ".orvima" / "phones"


def _write(path: Path, text: str) -> None:
    """Whole or not at all, and readable by the owner only as far as the system allows."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    part = path.with_name(f"{path.name}.{secrets.token_hex(4)}")
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    try:
        for again in range(20):
            try:
                os.replace(part, path)
                return
            except PermissionError:  # Windows, while another Orvima reads it
                if again == 19:
                    raise
                time.sleep(0.02)
    finally:
        part.unlink(missing_ok=True)


def _clean_name(text: Any, otherwise: str) -> str:
    """A name safe to show in a notice: letters, digits and a few marks, on one line."""
    return " ".join(re.sub(r"[^\w .,'\u2019()&+-]", " ", str(text or "")[:200]).split())[:40].strip() or otherwise


def computer_name() -> str:
    return _clean_name(socket.gethostname().removesuffix(".local"), "Computer")


# ------------------------------------------------------------ the certificate --

_making = threading.Lock()


def certificate() -> tuple[Path, str]:
    """This computer's certificate with its private key, made the first time, and its fingerprint."""
    path = folder() / "door.pem"
    with _making:
        if not path.exists():
            _write(path, _new_certificate())
        text = path.read_text(encoding="ascii")
    at = text.index("-----BEGIN CERTIFICATE-----")
    return path, hashlib.sha256(ssl.PEM_cert_to_DER_cert(text[at:])).hexdigest()


def _new_certificate() -> str:
    try:
        from cryptography import x509  # noqa: PLC0415
        from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
        from cryptography.hazmat.primitives.asymmetric import ec  # noqa: PLC0415
        from cryptography.x509.oid import NameOID  # noqa: PLC0415
    except ImportError as exc:
        raise Refused(NOT_INSTALLED) from exc
    import datetime  # noqa: PLC0415

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Orvima")])
    # Phones know it by its fingerprint. The dates are wide, so a phone with a wrong clock still links.
    made = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime(2020, 1, 1)).not_valid_after(datetime.datetime(2049, 12, 31))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("orvima.local")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return (private + made.public_bytes(serialization.Encoding.PEM)).decode("ascii")


# ----------------------------------------------------------------- the phones --


class Phones:
    """The linked phones, in ~/.orvima/phones/phones.json. Of each phone's key only a sha256 is kept."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._seen: dict[str, float] = {}

    @staticmethod
    def _path() -> Path:
        return folder() / "phones.json"

    def rows(self) -> list[dict[str, Any]]:
        """Read each time: another Orvima on this computer may have removed one."""
        with self._lock:
            for _ in range(5):
                try:
                    kept = json.loads(self._path().read_text(encoding="utf-8"))["phones"]
                    return [r for r in kept if isinstance(r, dict) and r.get("id") and r.get("key")]
                except FileNotFoundError:
                    return []
                except PermissionError:
                    time.sleep(0.02)
                except (OSError, ValueError, KeyError, TypeError):
                    break
            log.warning("the list of linked phones could not be read, so no phone is let in")
            return []

    def _keep(self, rows: list[dict[str, Any]]) -> None:
        _write(self._path(), json.dumps({"phones": rows}, indent=1))

    def add(self, name: Any, wanted: Any) -> tuple[dict[str, Any], str]:
        """A new phone and its key, which is not kept and cannot be shown again."""
        key = secrets.token_urlsafe(32)
        plain = re.sub(r"[^A-Za-z0-9_.-]", "", str(wanted or ""))[:64] or f"phone-{secrets.token_hex(4)}"
        with self._lock:
            rows = self.rows()
            # "link" is an address of its own beside the phones', and dots alone mean another folder in one.
            taken, own = {r["id"] for r in rows} | {"link"}, plain
            while own in taken or not own.strip("."):
                own = f"{plain[:59]}-{secrets.token_hex(2)}"
            now = int(time.time())
            row = {"id": own, "name": _clean_name(name, "Phone"), "linked": now, "seen": now,
                   "key": hashlib.sha256(key.encode()).hexdigest()}
            self._keep([*rows, row])
        return row, key

    def remove(self, phone_id: str) -> bool:
        with self._lock:
            rows = self.rows()
            left = [r for r in rows if r["id"] != phone_id]
            if len(left) == len(rows):
                return False
            self._keep(left)
            self._seen.pop(phone_id, None)
            return True

    def has(self, phone_id: str) -> bool:
        return any(r["id"] == phone_id for r in self.rows())

    def whose(self, key: bytes) -> str | None:
        """The id of the phone with this key. Every phone is compared, so the time taken tells nothing."""
        offered, found = hashlib.sha256(key).hexdigest().encode(), None
        for row in self.rows():
            if hmac.compare_digest(offered, str(row["key"]).encode()):
                found = row["id"]
        return found

    def saw(self, phone_id: str) -> None:
        """Remember it was here. On the disk at most once a minute."""
        now = time.time()
        with self._lock:
            self._seen[phone_id] = now
            rows = self.rows()
            for row in rows:
                if row["id"] == phone_id and now - float(row.get("seen") or 0) >= 60:
                    row["seen"] = int(now)
                    try:
                        self._keep(rows)
                    except OSError:
                        log.info("could not note when a phone was seen", exc_info=True)

    def public(self) -> list[dict[str, Any]]:
        return [
            {"id": r["id"], "name": r["name"], "linked": r["linked"],
             "seen": int(max(self._seen.get(r["id"], 0), r["seen"]))} for r in self.rows()
        ]


# ---------------------------------------------------------- who may ask for what --

#: Beside these, only the phone's own socket. A new route is out until somebody puts it here.
_ROUTES = tuple((methods, re.compile(path)) for methods, path in (
    (("GET",), r"/api/health"),
    (("GET", "POST", "DELETE"), r"/api/live(/[\w.:-]+)*"),
    (("GET",), r"/api/device/approvals"),
    (("POST",), r"/api/device/approvals/[\w.:-]+"),
    (("GET",), r"/api/approvals"),
    (("POST",), r"/api/approvals/[\w.:-]+"),
    (("GET",), r"/api/remote/frame/local:desktop"),
    (("POST",), r"/api/remote/input/local:desktop"),
    (("GET", "POST", "DELETE"), r"/api/meeting(/[\w.:-]+)*"),
    (("POST",), r"/api/voice/(speak|transcribe|warm)"),
))
#: Headers with a password, or that say the request came from somewhere else. The app must not see a phone's.
_NOT_PASSED_ON = re.compile(rb"x-orvima-.*|x-api-key|authorization|cookie|origin|(x-)?forwarded.*|x-real-ip|cf-.*|via")


def plain_path(scope: dict[str, Any]) -> str | None:
    """The path if it is written in the one plain way, else None. There is then no second way to read it."""
    raw = (scope.get("raw_path") or b"").lower()
    if any(odd in raw for odd in (b"%2f", b"%5c", b"%2e", b"%25", b"%00")):
        return None
    path = scope["path"]
    if not re.fullmatch(r"(/[A-Za-z0-9_.:-]+)+", path) or any(set(part) == {"."} for part in path[1:].split("/")):
        return None
    return path


class Link:
    """A phone's open socket. `cut` ends it from any thread."""

    def __init__(self) -> None:
        self._loop, self.over = asyncio.get_running_loop(), asyncio.Event()

    def cut(self) -> None:
        try:
            self._loop.call_soon_threadsafe(self.over.set)
        except RuntimeError:  # the door has closed, and this with it
            pass


class Guard:
    """In front of the app: refuses everything but what a linked phone needs."""

    def __init__(self, app: Any, door: Door) -> None:
        self.app, self.door = app, door
        self._wrong: dict[str, deque[float]] = {}

    @staticmethod
    def allows(kind: str, method: str, path: str, phone_id: str) -> bool:
        if kind == "websocket":
            return path == f"/ws/android/{phone_id}"
        return any(method in methods and shape.fullmatch(path) for methods, shape in _ROUTES)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            return
        path, method = plain_path(scope), scope.get("method", "")
        address = (scope.get("client") or ("",))[0]
        if kind == "http" and path in ("/link/hello", "/link/finish"):
            if method != "POST" or not self.door.linking():
                await _refuse(scope, receive, send, 404, "Nothing is being linked now.")
            else:
                await self._link(path, address, receive, send)
            return
        keys = [value for name, value in scope["headers"] if name.lower() == KEY_HEADER]
        if self._locked(address):
            await _refuse(scope, receive, send, 429, "Too many wrong keys. Try again in a few minutes.")
            return
        phone_id = self.door.phones.whose(keys[0].strip()) if len(keys) == 1 else None
        if phone_id is None:
            if keys:
                self._wrong.setdefault(address, deque(maxlen=WRONG_KEYS)).append(time.monotonic())
            await _refuse(scope, receive, send, 401, "This phone is not linked to this computer.")
            return
        if path is None or not self.allows(kind, method, path, phone_id):
            await _refuse(scope, receive, send, 404, "There is nothing here for a phone.")
            return
        self.door.phones.saw(phone_id)
        passed = self._as_owner(scope, path)
        if kind == "websocket":
            await self._socket(passed, receive, send, phone_id)
        else:
            await self._request(passed, receive, send, phone_id)

    def _locked(self, address: str) -> bool:
        now = time.monotonic()
        for known, times in list(self._wrong.items()):
            while times and now - times[0] > WRONG_SECONDS:
                times.popleft()
            if not times:
                del self._wrong[known]
        return len(self._wrong.get(address, ())) >= WRONG_KEYS

    @staticmethod
    def _as_owner(scope: dict[str, Any], path: str) -> dict[str, Any]:
        """The request as the app sees it: the owner's, without any password or address the phone put in it."""
        query = parse_qsl(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
        query = [(name, value) for name, value in query if name not in ("token", "api_key")]
        return api_access.as_linked_phone({
            **scope, "path": path, "raw_path": quote(path, safe="/:").encode(),
            "query_string": urlencode(query).encode(),
            "headers": [(n, v) for n, v in scope["headers"] if not _NOT_PASSED_ON.fullmatch(n.lower())],
        })

    async def _request(self, scope: dict[str, Any], receive: Any, send: Any, phone_id: str) -> None:
        path, taken = scope["path"], 0
        cap = SOUND_BODY if path.startswith("/api/meeting") or path == "/api/voice/transcribe" else BODY
        stopped: tuple[int, str] | None = None
        answered = False
        too_big = (413, "That is too much to send at once.")
        length = next((v for n, v in scope["headers"] if n.lower() == b"content-length"), b"0")
        if not length.isdigit() or int(length) > cap:
            await _reply(send, too_big[0], {"detail": too_big[1]})
            return

        async def hear() -> dict[str, Any]:
            nonlocal taken, stopped
            message = await receive()
            if message["type"] == "http.request":
                taken += len(message.get("body", b""))
                if taken > cap:
                    stopped = too_big
                    return {"type": "http.disconnect"}
            return message

        async def say(message: dict[str, Any]) -> None:
            nonlocal answered, stopped
            if message["type"] == "http.response.start":
                if stopped is None and not self.door.phones.has(phone_id):  # removed while this was being done
                    stopped = (401, "This phone is not linked to this computer.")
                answered = answered or stopped is None
            if stopped is None or answered:
                await send(message)

        try:
            await self.app(scope, hear, say)
        except Exception:
            if stopped is None:
                raise
        if stopped is not None and not answered:
            await _reply(send, stopped[0], {"detail": stopped[1]})

    async def _socket(self, scope: dict[str, Any], receive: Any, send: Any, phone_id: str) -> None:
        link = Link()
        ended = False

        async def hear() -> dict[str, Any]:
            nonlocal ended
            if not link.over.is_set():
                got, over = asyncio.ensure_future(receive()), asyncio.ensure_future(link.over.wait())
                try:
                    await asyncio.wait({got, over}, return_when=asyncio.FIRST_COMPLETED)
                    if not link.over.is_set():
                        message = got.result()
                        # Another Orvima on this computer may have removed it, and cannot reach this link.
                        if message["type"] != "websocket.receive" or self.door.phones.has(phone_id):
                            return message
                        link.over.set()
                finally:
                    got.cancel()
                    over.cancel()
            if not ended:
                ended = True
                await send({"type": "websocket.close", "code": 4401, "reason": "not linked"})
            return {"type": "websocket.disconnect", "code": 4401, "reason": "not linked"}

        async def say(message: dict[str, Any]) -> None:
            if not link.over.is_set():
                await send(message)

        with self.door.online(phone_id, link):
            if not self.door.phones.has(phone_id):
                link.over.set()
            await self.app(scope, hear, say)
            self.door.phones.saw(phone_id)

    async def _link(self, path: str, address: str, receive: Any, send: Any) -> None:
        body = b""
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return
            body += message.get("body", b"")
            if len(body) > LINK_BODY:
                await _reply(send, 413, {"detail": "That is too much to send at once."})
                return
            if not message.get("more_body"):
                break
        try:
            told = json.loads(body)
        except ValueError:
            told = None
        told = told if isinstance(told, dict) else {}
        status, answer = (self.door.hello if path == "/link/hello" else self.door.finish)(told)
        if "key" in answer:
            self._wrong.pop(address, None)  # its old key, from before it was removed, may have been tried many times
        await _reply(send, status, answer)


async def _reply(send: Any, status: int, answer: dict[str, Any], kind: str = "http.response") -> None:
    body = json.dumps(answer).encode()
    head = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
            (b"cache-control", b"no-store")]
    await send({"type": f"{kind}.start", "status": status, "headers": head})
    await send({"type": f"{kind}.body", "body": body})


async def _refuse(scope: dict[str, Any], receive: Any, send: Any, status: int, why: str) -> None:
    if scope["type"] == "http":
        await _reply(send, status, {"detail": why})
        return
    await receive()
    if "websocket.http.response" in (scope.get("extensions") or {}):
        await _reply(send, status, {"detail": why}, "websocket.http.response")
    else:
        await send({"type": "websocket.close", "code": 4401 if status == 401 else 4404})


# ------------------------------------------------------------------- the door --


class _Window:
    """The few minutes in which one phone can link."""

    def __init__(self) -> None:
        self.code = "".join(secrets.choice(LETTERS) for _ in range(12))
        self.until = time.monotonic() + LINK_SECONDS
        self.nonces: dict[str, None] = {}
        self.wrong = 0


def proof(code: str, who: str, nonce: str, fingerprint: str) -> str:
    return hmac.new(code.encode(), f"{who}|{nonce}|{fingerprint}".encode(), hashlib.sha256).hexdigest()


def being_linked() -> bool:
    """Whether any Orvima on this computer is showing a code now. No AI gets a picture of the screen meanwhile."""
    try:
        left = float((folder() / "linking").read_text(encoding="ascii")) - time.time()
    except (OSError, ValueError):
        return False
    return 0 < left <= LINK_SECONDS


class Door:
    def __init__(self) -> None:
        self.phones = Phones()
        self.port = 0
        self.fingerprint = ""
        #: Called with the phone's name when one links, so that a link the owner did not make is noticed.
        self.on_linked: list[Callable[[str], None]] = []
        self._window: _Window | None = None
        self._links: dict[str, set[Link]] = {}
        self._life, self._state = threading.RLock(), threading.Lock()  # opening and closing; the window and links
        self._uvicorn: Any = None
        self._thread: threading.Thread | None = None
        self._finder: _Finder | None = None
        self._timer: threading.Timer | None = None

    # --- open and closed

    def begin(self, app: Any) -> None:
        """Orvima has started. Phones linked earlier can come in. It never keeps Orvima from starting."""
        def go() -> None:
            try:
                if self.phones.rows():
                    self.open(app)
            except Exception:  # noqa: BLE001
                log.warning("linked phones cannot reach this computer now", exc_info=True)

        threading.Thread(target=go, daemon=True, name="orvima-phones-begin").start()

    def open(self, app: Any) -> int:
        with self._life:
            if self._thread is not None and self._thread.is_alive():
                return self.port
            import uvicorn  # noqa: PLC0415

            pem, self.fingerprint = certificate()
            taken = self._take_a_port()
            port = taken.getsockname()[1]
            api_access.note_approval_port(port)  # the AI's own browser has no business here either
            self._uvicorn = uvicorn.Server(uvicorn.Config(
                Guard(app, self), lifespan="off", log_level="warning", log_config=None, access_log=False,
                ssl_certfile=str(pem), ssl_ciphers="ECDHE+AESGCM:ECDHE+CHACHA20", server_header=False,
                # Else a phone could name another address for itself and never be locked out.
                proxy_headers=False, limit_concurrency=64, timeout_graceful_shutdown=1,
            ))
            self._thread = threading.Thread(
                target=self._uvicorn.run, kwargs={"sockets": [taken]}, daemon=True, name="orvima-phones"
            )
            self._thread.start()
            end = time.monotonic() + 15
            while not self._uvicorn.started:
                if not self._thread.is_alive() or time.monotonic() > end:
                    self._uvicorn.should_exit = True
                    taken.close()
                    raise Refused("The part that phones connect to did not start.")
                time.sleep(0.02)
            self.port = port
            self._finder = _Finder.start_if_free(self)
            return port

    @staticmethod
    def _take_a_port() -> socket.socket:
        for port in PORTS:
            taken = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name == "nt":
                # Without this another program could listen on the same port and be handed our phones.
                taken.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                taken.bind((HOST, port))
                return taken
            except OSError:
                taken.close()
        raise Refused(f"Ports {PORTS.start} to {PORTS.stop - 1} are all in use by other programs.")

    def close(self) -> None:
        with self._life:
            self.stop_linking(tidy=False)
            if self._finder is not None:
                self._finder.stop()
                self._finder = None
            if self._thread is not None:
                self._uvicorn.should_exit = True
                if threading.current_thread() is not self._thread:
                    self._thread.join(5)
                self._thread, self._uvicorn, self.port = None, None, 0

    def _tidy(self) -> None:
        """Close when nobody is linked and nobody is being linked."""
        with self._life:
            if self._thread is not None and not self.linking() and not self.phones.rows():
                self.close()

    def _tidy_soon(self) -> None:  # not on the door's own thread, which closing waits for
        threading.Thread(target=self._tidy, daemon=True, name="orvima-phones-tidy").start()

    # --- the phones

    @contextmanager
    def online(self, phone_id: str, link: Link) -> Iterator[None]:
        with self._state:
            self._links.setdefault(phone_id, set()).add(link)
        try:
            yield
        finally:
            with self._state:
                left = self._links.get(phone_id, set())
                left.discard(link)
                if not left:
                    self._links.pop(phone_id, None)

    def list_phones(self) -> list[dict[str, Any]]:
        with self._state:
            here = set(self._links)
        return [{**row, "online": row["id"] in here} for row in self.phones.public()]

    def remove(self, phone_id: str) -> bool:
        gone = self.phones.remove(phone_id)
        with self._state:
            links = list(self._links.get(phone_id, ()))
        for link in links:
            link.cut()
        end = time.monotonic() + 1
        while links and phone_id in self._links and time.monotonic() < end:
            time.sleep(0.01)
        self._tidy()
        return gone

    # --- linking

    def linking(self) -> bool:
        with self._state:
            return self._open_window() is not None

    def _open_window(self) -> _Window | None:
        """With `_state` held."""
        if self._window is not None and time.monotonic() >= self._window.until:
            self._shut_window()
        return self._window

    def _shut_window(self) -> None:
        if self._window is not None:
            self._window = None
            try:
                (folder() / "linking").unlink(missing_ok=True)
            except OSError:
                log.info("could not take the linking mark away", exc_info=True)

    def link(self, app: Any) -> dict[str, Any]:
        """Show a code: open the door if it is closed, and a window for one phone. An earlier code stops working."""
        try:
            import segno  # noqa: PLC0415
        except ImportError as exc:
            raise Refused(NOT_INSTALLED) from exc
        addresses = own_addresses()
        if not addresses:
            raise Refused("This computer is not on a network. Connect it to the same Wi-Fi as your phone.")
        with self._life:
            window = _Window()
            _write(folder() / "linking", str(time.time() + LINK_SECONDS))
            with self._state:
                self._window = window
            try:
                port = self.open(app)
            except BaseException:
                self.stop_linking(tidy=False)
                raise
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(LINK_SECONDS + 0.5, self._tidy)
            self._timer.daemon = True
            self._timer.start()
        told = f"orvima://link?c={window.code}&h={','.join(addresses)}&p={port}&n={quote(computer_name(), safe='')}"
        picture = io.BytesIO()
        segno.make(told, error="m", micro=False).save(
            picture, kind="svg", xmldecl=False, omitsize=True, border=4, dark="#000", light="#fff"
        )
        return {
            "code": "-".join(window.code[i:i + 4] for i in (0, 4, 8)), "addresses": addresses, "port": port,
            "qr": picture.getvalue().decode("utf-8").strip(), "seconds": LINK_SECONDS,
        }

    def stop_linking(self, *, tidy: bool = True) -> None:
        with self._state:
            self._shut_window()
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if tidy:
            self._tidy()

    def hello(self, told: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """The phone says a number; this computer shows it knows the code, without saying it."""
        nonce = told.get("nonce")
        if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-fA-F]{32}", nonce):
            return 400, {"detail": "That is not how linking starts."}
        with self._state:
            window = self._open_window()
            if window is None:
                return 404, {"detail": "Nothing is being linked now."}
            mine = secrets.token_hex(16)
            window.nonces[mine] = None
            if len(window.nonces) > 200:
                del window.nonces[next(iter(window.nonces))]
            shown = proof(window.code, "laptop", nonce, self.fingerprint)
        return 200, {"nonce": mine, "name": computer_name(), "proof": shown}

    def finish(self, told: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """The phone shows it knows the code too, and saw the right certificate. It gets a key of its own."""
        nonce, shown = told.get("nonce"), told.get("proof")
        with self._state:
            window = self._open_window()
            if window is None:
                return 404, {"detail": "Nothing is being linked now."}
            known = isinstance(nonce, str) and nonce in window.nonces
            if known:
                del window.nonces[nonce]
            right = proof(window.code, "phone", nonce if known else "", self.fingerprint).encode()
            offered = shown.lower().encode(errors="replace") if isinstance(shown, str) else b""
            if not hmac.compare_digest(right, offered) or not known:
                window.wrong += 1
                if window.wrong >= WRONG_CODES:
                    self._shut_window()
                    self._tidy_soon()
                return 403, {"detail": "The code does not match."}
            try:
                row, key = self.phones.add(told.get("phone"), told.get("id"))
            except OSError:
                log.warning("a phone could not be kept", exc_info=True)
                return 500, {"detail": "This computer could not save the link."}
            self._shut_window()
        threading.Thread(target=self._tell, args=(row["name"],), daemon=True, name="orvima-phones-tell").start()
        return 200, {"key": key, "id": row["id"], "name": computer_name()}

    def _tell(self, name: str) -> None:
        for told in list(self.on_linked):
            try:
                told(name)
            except Exception:  # noqa: BLE001 - the phone is linked all the same
                log.warning("could not say that a phone was linked", exc_info=True)

    def find(self, asked: bytes) -> bytes | None:
        """The answer to a phone that looks for its computer, or None when it is not looking for this one."""
        if len(asked) > FIND_BYTES or not self.port:
            return None
        try:
            told = json.loads(asked)
        except (ValueError, RecursionError):
            return None
        if not isinstance(told, dict) or told.get("orvima") != "find":
            return None
        wanted = told.get("id")
        if wanted != self.fingerprint[:16] and not (wanted == "pair" and self.linking()):
            return None
        return json.dumps({"orvima": "here", "id": wanted, "port": self.port, "name": computer_name()}).encode()


class _Finder(threading.Thread):
    """Answers phones that look for this computer after its address changed."""

    def __init__(self, door: Door, taken: socket.socket) -> None:
        super().__init__(daemon=True, name="orvima-phones-find")
        self._door, self._socket, self._over = door, taken, threading.Event()

    @classmethod
    def start_if_free(cls, door: Door) -> _Finder | None:
        taken = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if os.name == "nt":
                taken.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            taken.bind((HOST, FIND_PORT))
        except OSError:
            taken.close()
            log.info("port %s is in use, so a phone cannot look for this computer", FIND_PORT)
            return None
        taken.settimeout(0.25)
        finder = cls(door, taken)
        finder.start()
        return finder

    def run(self) -> None:
        lately: deque[float] = deque(maxlen=FIND_A_SECOND)
        with self._socket:
            while not self._over.is_set():
                try:
                    asked, sender = self._socket.recvfrom(2048)
                    now = time.monotonic()
                    if len(lately) == FIND_A_SECOND and now - lately[0] < 1:
                        continue
                    answer = self._door.find(asked)
                    if answer:
                        lately.append(now)
                        self._socket.sendto(answer, sender)
                except OSError:  # nothing came, one that was too long, or a phone that left before the answer
                    continue

    def stop(self) -> None:
        self._over.set()
        self.join(2)


def own_addresses() -> list[str]:
    """This computer's private IPv4 addresses, the one its network traffic leaves from first."""
    found: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # nothing is sent: it only asks which address would be used
            found.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        found += sorted(
            (info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)),
            key=lambda a: (not a.startswith("192.168."), not a.startswith("10."), a),
        )
    except OSError:
        pass
    usable = [a for a in dict.fromkeys(found) if _in_a_home(ipaddress.IPv4Address(a))]
    return usable[:6]


def _in_a_home(address: ipaddress.IPv4Address) -> bool:
    return any(address in ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12"))


#: The one door of this program.
door = Door()
