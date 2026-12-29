"""Nila joins online meetings by itself, through a Vexa server.

Vexa (Apache-2.0, https://github.com/Vexa-ai/vexa) is a separate program that you run, on this PC or on a server
of yours. Its bot enters a Google Meet, Teams or Zoom call as a guest and writes down who says what. This module
sends that bot, gives its lines to `meeting.Meeting`, and lets Nila answer in the call.

    nila_calls.save_server("http://127.0.0.1:8056", key)
    nila_calls.plan("https://meet.google.com/abc-defg-hij", "Shop meeting", at=None)   # now

Four rules hold:

- Nila goes only where the owner sent it, or into meetings of a calendar whose switch the owner turned on.
- Everyone is told. Nothing is written down before the notice is in the chat, and if it cannot be posted, Nila leaves.
- Anyone in the call can write "stop" in the chat, and Nila leaves.
- The key and the calendar's address go to that server and nowhere else.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import meeting
from .pool import keys_dir

NAME = "Nila (AI notes)"
NOTICE = (
    "Hello, I'm Nila, an AI from Orvima. I'm writing notes of this meeting for the person who sent me. "
    "Write stop here and I will leave."
)
STOP_WORDS = ["stop", "stop nila", "nila stop", "stop recording", "no notes"]
CHECK_SECONDS = 10.0
FOLLOW_SECONDS = 1.5
CALENDAR_SECONDS = 300.0
#: Nila asks to come in a little before the start, and not at all when it is this late.
EARLY_SECONDS, LATE_SECONDS = 60.0, 600.0
#: A server that is away for longer than this has lost the meeting.
LOST_SECONDS = 300.0
#: What Vexa takes in one piece, with room for the rest of the request.
MAX_SPOKEN = 740_000
MAX_CALLS = 200
GOING = ("joining", "waiting", "in")
_HOSTS = ("meet.google.com", "teams.microsoft.com", "teams.live.com", "zoom.us")
_LINK = re.compile(r"https://[^\s<>\"']+", re.I)
_STATES = {
    "queued": "joining", "requested": "joining", "joining": "joining", "awaiting_admission": "waiting",
    "needs_help": "waiting", "active": "in", "stopping": "in",
}
_WHY = {
    "awaiting_admission_timeout": "Nobody let Nila in.",
    "awaiting_admission_rejected": "The host said no.",
    "platform_join_refused": "The meeting only lets in people who are signed in.",
    "meeting_not_found": "There is no meeting at this link.",
    "chat_notice_not_posted": "Nila could not tell the room it was there, so it left.",
    "evicted": "The host took Nila out.",
}


class ServerTrouble(Exception):
    """The Vexa server did not do it. The text is for the owner; `later` means that trying again can help."""

    def __init__(self, why: str, later: bool = False, status: int = 0) -> None:
        super().__init__(why)
        self.later, self.status = later, status


# ----------------------------------------------------------- the server --


def _server_file() -> Path:
    return keys_dir() / "vexa.json"


def server() -> tuple[str, str]:
    """(address, key), both empty when there is none."""
    address, key = os.environ.get("ORVIMA_VEXA_URL", "").strip(), os.environ.get("ORVIMA_VEXA_KEY", "").strip()
    if address and key:
        return _address(address), key
    try:
        saved = json.loads(_server_file().read_text(encoding="utf-8"))
        return _address(str(saved["url"])), str(saved["key"])
    except (OSError, ValueError, KeyError, TypeError):
        return "", ""


def _address(text: str) -> str:
    """The key travels with every request, so plain http is only for this PC."""
    parts = urlsplit(text.strip().rstrip("/"))
    host = parts.hostname or ""
    try:
        here = ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = host == "localhost"
    if not host or parts.username or parts.query or parts.fragment or parts.scheme not in ("http", "https"):
        raise ValueError("That is not the address of a server.")
    if parts.scheme == "http" and not here:
        raise ValueError("Use an address that starts with https, so nobody on the way can read the key.")
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def save_server(url: str, key: str) -> None:
    """ValueError when it cannot be one, ServerTrouble when it does not answer to this key. Then nothing is kept."""
    address, key = _address(url), key.strip()
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError("The key is missing.")
    _ask("GET", "/bots/status", to=(address, key))
    path = _server_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.write_text(json.dumps({"url": address, "key": key}), encoding="utf-8")


def forget_server() -> None:
    _server_file().unlink(missing_ok=True)


def _client() -> httpx.Client:
    # No redirects: the key must not follow one to another place.
    return httpx.Client(timeout=20, follow_redirects=False)


def _ask(method: str, path: str, body: Any = None, params: Any = None, to: tuple[str, str] | None = None) -> Any:
    address, key = to or server()
    if not address:
        raise ServerTrouble("No Vexa server is set up yet.")
    try:
        with _client() as client:
            got = client.request(method, address + path, json=body, params=params, headers={"X-API-Key": key})
    except httpx.HTTPError:
        raise ServerTrouble("The Vexa server is not answering.", later=True) from None
    if got.status_code < 300:
        try:
            return got.json() if got.content else {}
        except ValueError:
            raise ServerTrouble("That address is not a Vexa server.") from None
    if got.status_code in (401, 403):
        raise ServerTrouble("The Vexa server does not accept this key.", status=got.status_code)
    try:
        detail = got.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    words = detail if isinstance(detail, str) else f"The Vexa server answered {got.status_code}."
    later = got.status_code in (409, 429) or got.status_code >= 500
    raise ServerTrouble(meeting._text(words, 200), later=later, status=got.status_code)


# ------------------------------------------------------------ the calls --

_changed = threading.RLock()
_followers: dict[str, threading.Thread] = {}


def _calls_file() -> Path:
    return meeting.folder().parent / "nila-calls.json"


def _load() -> dict[str, Any]:
    """What is planned. OSError when the file is there but cannot be read: taking that for empty would lose it."""
    try:
        with _changed:  # Windows refuses to read a file that is being replaced
            kept = json.loads(_calls_file().read_text(encoding="utf-8"))
        if isinstance(kept["calls"], list) and isinstance(kept["calendar"], bool):
            return kept
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    return {"calls": [], "calendar": False}


def _save(kept: dict[str, Any]) -> None:
    kept["calls"] = sorted(kept["calls"], key=lambda c: (c["state"] in ("planned", *GOING), c["at"]))[-MAX_CALLS:]
    path = _calls_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".tmp")
    fresh.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
    os.replace(fresh, path)


def _call(call_id: str) -> dict[str, Any]:
    found = next((c for c in _load()["calls"] if c["id"] == call_id), None)
    if found is None:
        raise KeyError(call_id)
    return found


def _set(call_id: str, only_if: tuple[str, ...] = (), **new: Any) -> dict[str, Any] | None:
    """Change one call. None when it is not (any more) in one of the states `only_if`."""
    with _changed:
        kept = _load()
        call = next((c for c in kept["calls"] if c["id"] == call_id), None)
        if call is None or (only_if and call["state"] not in only_if):
            return None
        if any(call.get(k) != v for k, v in new.items()):
            call.update(new)
            _save(kept)
        return call


def link_in(text: str) -> str:
    """The meeting link in a text, which may be a whole invitation. ValueError when there is none."""
    for found in _LINK.findall(text):
        host = (urlsplit(found).hostname or "").lower()
        if any(host == h or host.endswith("." + h) for h in _HOSTS):
            return found.rstrip(".,;)>]")
    raise ValueError("Paste the link of a Google Meet, Teams or Zoom meeting.")


def plan(text: str, title: str = "", at: float | None = None) -> dict[str, Any]:
    """Send Nila to a meeting, now or at a time. Asking twice for the same one gives the same call."""
    link = link_in(text)
    if not server()[0]:
        raise ServerTrouble("No Vexa server is set up yet.")
    now = time.time()
    if at is not None and at < now - LATE_SECONDS:
        raise ValueError("That time has passed.")
    with _changed:
        kept = _load()
        when = max(at or now, now)
        same = next((
            c for c in kept["calls"]
            if c["link"] == link and (c["state"] in GOING or c["state"] == "planned" and abs(c["at"] - when) < 60)
        ), None)
        if same:
            return same
        call = {
            "id": uuid.uuid4().hex, "link": link, "title": meeting._text(title, 120), "at": when, "state": "planned",
            "note": "", "bot": 0, "platform": "", "native": "", "meeting_id": "", "heard_to": 0.0, "calendar": 0,
        }
        kept["calls"].append(call)
        _save(kept)
        return call


def cancel(call_id: str) -> None:
    """Don't go, or leave. KeyError when there is no such call."""
    call = _call(call_id)
    if call["state"] == "planned":
        # A join that is on its way sees this and takes the bot out again.
        _set(call_id, ("planned",), state="cancelled", note="")
    elif call["state"] in GOING:
        _leave(call)


def _leave(call: dict[str, Any]) -> None:
    if call["platform"] and call["native"]:
        _ask("DELETE", f"/bots/{call['platform']}/{call['native']}")


def shown() -> dict[str, Any]:
    """What the page shows. No key, no calendar address."""
    kept = _load()
    try:
        address = server()[0]
    except ValueError:
        address = ""
    keep = ("id", "title", "link", "at", "state", "note", "meeting_id")
    rows = [c for c in kept["calls"] if c["state"] in ("planned", *GOING) or c["at"] > time.time() - 86400]
    return {
        "server": address, "calendar": kept["calendar"],
        "calls": [{k: c[k] for k in keep} | {"from_calendar": bool(c["calendar"])} for c in rows],
    }


# ---------------------------------------------------------- going there --


def _join(call: dict[str, Any]) -> None:
    body = {
        "meeting_url": call["link"], "bot_name": NAME, "chat_notice": NOTICE, "chat_notice_first": True,
        "chat_stop_words": STOP_WORDS, "recording_enabled": False, "voice_agent_enabled": True,
    }
    try:
        bot = _ask("POST", "/bots", body)
        number, platform, native = int(bot["id"]), str(bot["platform"]), str(bot["native_meeting_id"])
        if not re.fullmatch(r"[a-z_]{1,32}", platform) or not re.fullmatch(r"[\w.:@-]{1,300}", native):
            raise ValueError
    except ServerTrouble as exc:
        again = exc.later and time.time() < call["at"] + LATE_SECONDS
        _set(call["id"], ("planned",), state="planned" if again else "failed", note=str(exc))
        return
    except (KeyError, TypeError, ValueError):
        _set(call["id"], ("planned",), state="failed", note="The Vexa server gave an answer Orvima does not know.")
        return
    new = {"bot": number, "platform": platform, "native": native, "note": ""}
    going = _set(call["id"], ("planned",), state="joining", **new)
    if going is None:  # taken back while the bot was being sent
        try:
            _leave(call | new)
        except ServerTrouble:
            pass
        return
    _follow_soon(going)


def _follow_soon(call: dict[str, Any]) -> None:
    with _changed:
        old = _followers.get(call["id"])
        if old is None or not old.is_alive():
            thread = threading.Thread(target=_follow, args=(call["id"],), daemon=True, name=f"nila-{call['id'][:8]}")
            _followers[call["id"]] = thread
            thread.start()


def _open(call: dict[str, Any]) -> meeting.Meeting:
    """The meeting of this call, opened again when Orvima was closed in the middle of it."""
    found = meeting.find(call["meeting_id"]) if call["meeting_id"] else None
    title = call["title"] or time.strftime("Online meeting on %d %B, %H:%M")
    found = found or meeting.start(title, hello=False)
    found.go_on(_Mouth(call))
    _set(call["id"], meeting_id=found.id)
    return found


def _follow(call_id: str) -> None:
    """Bring the lines of one call to its meeting until the call is over."""
    call = _call(call_id)
    room: meeting.Meeting | None = None
    floor = call["heard_to"]  # written down before Orvima was closed
    since, answered, asked_out = "1970-01-01T00:00:00Z", time.monotonic(), False
    while True:
        try:
            got = _ask("GET", f"/transcripts/by-id/{call['bot']}", params={"since": since})
            status = str(got["status"])
            segments = [s for s in got.get("segments") or [] if isinstance(s, dict)]
        except (ServerTrouble, KeyError, TypeError, AttributeError) as exc:
            gone = isinstance(exc, ServerTrouble) and exc.status in (401, 403, 404, 410)
            if gone or time.monotonic() - answered > LOST_SECONDS:
                note = str(exc) if isinstance(exc, ServerTrouble) else "The Vexa server stopped making sense."
                _finish(call_id, room, "failed", note)
                return
            time.sleep(FOLLOW_SECONDS * 2)
            continue
        answered, since = time.monotonic(), str(got.get("next_since") or since)
        over = status in ("completed", "failed")
        if room is None and (segments or _STATES.get(status) == "in" or over and call["meeting_id"]):
            room = _open(call)
        if room:
            call["heard_to"] = max(call["heard_to"], _write_down(room, segments, floor))
            _set(call_id, heard_to=call["heard_to"])
        if over:
            data = got.get("data") if isinstance(got.get("data"), dict) else {}
            reason = str(data.get("reason") or "")
            why = _WHY.get(reason) or _WHY.get(str(got.get("completion_reason") or data.get("completion_reason"))) or ""
            if reason.startswith("chat_stop"):
                why = "Someone in the meeting asked Nila to leave."
            _finish(call_id, room, "done" if room else "failed", why or ("" if room else "Nila could not get in."))
            return
        _set(call_id, GOING, state=_STATES.get(status, "joining"), note="")
        if room and room.status == "ended" and not asked_out:
            try:
                _leave(call)  # the owner pressed End
                asked_out = True
            except ServerTrouble:
                pass
        time.sleep(FOLLOW_SECONDS)


def _write_down(room: meeting.Meeting, segments: list[dict[str, Any]], floor: float) -> float:
    """Only finished lines, each one once, in the order they were said. Returns how far the notes have come."""
    done: list[tuple[float, str, str]] = []
    for s in segments:
        try:
            start = float(s["start"])
        except (KeyError, TypeError, ValueError):
            continue
        words, who = " ".join(str(s.get("text") or "").split())[:2000], meeting._text(s.get("speaker"), 60)
        if s.get("completed") is True and words and who != NAME:
            key = str(s.get("segment_id") or f"{start}:{who}:{words}")
            if key not in room.taken and start > floor:
                room.taken.add(key)
                done.append((start, who, words))
    for start, who, words in sorted(done):
        if room.status == "listening" and not room._own_voice(words):
            room.take(words, "call", start - room.started, name=who)
    return max([floor, *(d[0] for d in done)])


def _finish(call_id: str, room: meeting.Meeting | None, state: str, note: str) -> None:
    if room:
        room.end()
    _set(call_id, state=state, note=note)


class _Mouth:
    """How Nila answers in a call: aloud, and in the chat when the server has no voice for it."""

    def __init__(self, call: dict[str, Any]) -> None:
        self._base = f"/bots/{call['platform']}/{call['native']}"

    def say(self, text: str, audio: str, slides: dict[str, Any] | None) -> None:
        if slides:  # the bot cannot share a screen, so the ideas go into the chat
            for item in slides["items"]:
                text += f"\n\n{item['title']}\n" + "\n".join(f"- {p}" for p in item["points"])
        elif self._aloud(audio):
            return
        _ask("POST", f"{self._base}/chat", {"text": text[:2000]})

    def _aloud(self, audio: str) -> bool:
        from .voice_worker import _FOLDER  # noqa: PLC0415

        try:
            sound = (_FOLDER / Path(audio).name).read_bytes() if audio else b""
            if not sound or len(sound) > MAX_SPOKEN:
                return False
            _ask("POST", f"{self._base}/speak", {"audio_base64": base64.b64encode(sound).decode()})
        except (OSError, ServerTrouble):
            return False
        return True

    def hush(self) -> None:
        _ask("DELETE", f"{self._base}/speak")


# ------------------------------------------------------- the calendar --


def add_calendar(address: str) -> None:
    """Hand a calendar's private address to the Vexa server. Orvima itself does not keep it."""
    parts = urlsplit(address.strip())
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("Paste the private calendar address. It starts with https and often ends in .ics.")
    # auto_join is off there: Orvima sends the bot itself, so that everyone gets the notice.
    made = _ask("POST", "/user/calendars", {
        "name": "Orvima", "ics_url": address.strip(), "auto_join": False, "bot_name": NAME,
    })
    synced = _ask("POST", f"/user/calendars/{uuid.UUID(str(made['id']))}/sync")
    if synced.get("last_error"):
        raise ServerTrouble("The Vexa server could not read that calendar.")


def use_calendar(on: bool) -> None:
    """The owner's switch: whether Nila goes to the meetings in the calendar by itself."""
    with _changed:
        kept = _load()
        kept["calendar"] = on
        if not on:
            kept["calls"] = [c for c in kept["calls"] if not (c["calendar"] and c["state"] == "planned")]
        _save(kept)
    if on:
        read_calendar()


def read_calendar() -> None:
    """Take over what is planned. A meeting that moved moves here, one that is gone goes, a cancelled one stays so."""
    rows, now = [], time.time()
    for offset in range(0, 1000, 100):
        got = _ask("GET", "/meetings", params={"status": "scheduled", "limit": 100, "offset": offset})
        page = got.get("meetings") if isinstance(got, dict) else got
        rows += [r for r in page or [] if isinstance(r, dict)]
        if len(page or []) < 100:
            break
    found: dict[int, tuple[str, str, float]] = {}
    for row in rows:
        data = row.get("data") if isinstance(row.get("data"), dict) else {}
        if not (row.get("calendar_uid") or data.get("calendar_uid")):
            continue  # planned by hand on the server, not from a calendar
        link = row.get("constructed_meeting_url") or row.get("meeting_url") or data.get("meeting_url") or ""
        if not link and row.get("platform") == "google_meet":
            link = f"https://meet.google.com/{row.get('native_meeting_id')}"
        try:
            at = _seconds(row.get("scheduled_at") or data.get("scheduled_at"))
            found[int(row["id"])] = (link_in(str(link)), meeting._text(row.get("title") or data.get("title"), 120), at)
        except (KeyError, TypeError, ValueError):
            continue
    with _changed:
        kept = _load()
        if not kept["calendar"]:
            return
        have = {c["calendar"]: c for c in kept["calls"] if c["calendar"]}
        kept["calls"] = [
            c for c in kept["calls"] if not c["calendar"] or c["state"] != "planned" or c["calendar"] in found
        ]
        for number, (link, title, at) in found.items():
            old = have.get(number)
            if old is None:
                if at > now - LATE_SECONDS:
                    kept["calls"].append({
                        "id": uuid.uuid4().hex, "link": link, "title": title, "at": at, "state": "planned", "note": "",
                        "bot": 0, "platform": "", "native": "", "meeting_id": "", "heard_to": 0.0, "calendar": number,
                    })
            elif old["state"] == "planned":
                old.update(link=link, title=title, at=at)
        _save(kept)


def _seconds(when: Any) -> float:
    moment = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("a time without its zone")
    return moment.timestamp()


# ----------------------------------------------------------- the clock --


class Goer:
    """Sends Nila when it is time. Runs while the Orvima server runs."""

    def __init__(self) -> None:
        self._over, self._read_at = threading.Event(), 0.0

    def start(self) -> Goer:
        threading.Thread(target=self._loop, daemon=True, name="orvima-nila-calls").start()
        return self

    def stop(self) -> None:
        self._over.set()

    def _loop(self) -> None:
        while not self._over.is_set():
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad look must not end every later meeting
                print(f"[orvima] Nila's meetings: {type(exc).__name__}", flush=True)
            self._over.wait(CHECK_SECONDS)

    def tick(self) -> None:
        if _load()["calendar"] and server()[0] and time.monotonic() >= self._read_at:
            self._read_at = time.monotonic() + CALENDAR_SECONDS
            try:
                read_calendar()
            except ServerTrouble:
                pass  # what is planned already stays
        go()


_going = threading.Lock()


def go() -> None:
    """Join what is due, and follow again what was going on when Orvima was closed."""
    with _going:
        now = time.time()
        for call in _load()["calls"]:
            if call["state"] in GOING:
                _follow_soon(call)
            elif call["state"] == "planned" and now > call["at"] + LATE_SECONDS:
                _set(call["id"], ("planned",), state="missed", note=call["note"] or "Orvima was closed at that time.")
            elif call["state"] == "planned" and now >= call["at"] - EARLY_SECONDS:
                _join(call)


def start() -> Goer:
    return Goer().start()
