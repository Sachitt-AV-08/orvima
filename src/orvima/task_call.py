"""Ring the owner's own phone when a task ends, and say what happened.

There is no phone number and no telephone company in this. The Orvima app on the
phone is already linked to this computer; it is asked to ring like an incoming
call from "Orvima". When the owner answers, it plays a short spoken report.

Three rules hold everywhere below:

* A report is built from the result a run returned, never from what it set out
  to do. A run that did not say it succeeded is not described as if it had.
* Passwords, codes and keys are taken out before a report is spoken, sent or shown.
* Only the owner's phone rings, and only for the owner's tasks. A run rings when
  the code that started it for the owner hands it a `TaskCaller`; nothing rings
  because of a setting alone. The owner asks for one in their own words ("call me
  when it's done", "only if it fails"), and it rings then and not otherwise.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from .android_daemon import HUB
from .call_wish import END, IF, NEVER, PROBLEM, Wish, call_wish, told, verdict

ANSWERED, DECLINED, MISSED, NOT_REACHABLE = "answered", "declined", "missed", "not_reachable"
#: The question was answered at the computer, so the phone stopped ringing.
CANCELLED = "cancelled"

RING_SECONDS = 40
#: Somebody at the computer often answers a question at once. The phone rings only if they do not.
APPROVAL_GRACE = 12.0
#: Raw bytes in one message to the phone.
CHUNK = 64 * 1024
MAX_SOUND = 8 * 1024 * 1024
#: The report must not be late because the voice service is slow; the phone can speak it instead.
SPEECH_SECONDS = 25.0
SENDING_SECONDS = 20.0
MAX_REPORT = 900

_SAID = {
    ANSWERED: "your phone rang and you answered",
    DECLINED: "your phone rang and the call was declined; the report is in its notifications",
    MISSED: "your phone rang and nobody answered; the report is in its notifications",
    NOT_REACHABLE: "your phone was not reachable",
    CANCELLED: "the call was stopped, because you had already answered here",
}


# ------------------------------------------------------------ safe to say --

_HIDDEN = "hidden"
_KEYS = re.compile(
    r"-----BEGIN[\s\S]*?(?:-----END[^-]*-----|$)"
    r"|\beyJ[\w-]+\.[\w-]+(?:\.[\w-]*)?"
    r"|\b(?:sk|pk|rk|ghp|gho|ghu|ghs|github_pat|glpat|orv|orvs|xox[abprs]|hf|nvapi|AIza|AKIA|ASIA|ya29)[-_.]?[\w-]{12,}"
)
_URL = re.compile(r"\b(?:https?|wss?)://([^\s/?#)\]>\"']+)[^\s)\]>\"']*", re.I)
#: Long runs that mix letters and digits are keys. "report-2026-final-version" is not one run.
_LONG = re.compile(r"(?=[A-Za-z+]*\d)(?=[\d+]*[A-Za-z])[A-Za-z\d+]{16,}=*")
_NUMBERS = re.compile(r"(?<![\w.])(?:\d[ -]?){12,18}\d(?!\w)")
#: "password hunter2", "password is hunter2", "password: 'my horse'"
_PASSWORD = re.compile(
    r"\b(pass(?:word|code|phrase|wd)|pwd|pin|cvv|cvc|secret|api[ _-]?key|access[ _-]?key|token)\b"
    r"(\s*(?:(?:is|was|to|as|of)\b|[=:-])?\s*)"
    r"(\"[^\"]*\"|'[^']*'|\S+)",
    re.I,
)
#: Words that follow "password" in an ordinary sentence.
_NOT_A_SECRET = frozenset(
    "a an and are at box but by can change changed could did does expired failed field fields for form from had has "
    "have here i if in incorrect input invalid into is it limit limits link manager must needed new not of on or page "
    "prompt protected required reset right screen so that the then this to too usage was were when which will with "
    "wrong you your hidden".split()
)
_CODE_WORD = re.compile(
    r"(?<!status )(?<!error )(?<!exit )(?<!response )\bcodes?\b"
    r"|\b(?:otp|pin|passcode|cvv|cvc|verification|one[- ]time|2fa|mfa)\b",
    re.I,
)
_CODE = re.compile(r"(?<![\w.,:$€£₹])\d(?:[ -]?\d){2,9}(?![\w%])")


def safe_to_say(text: str) -> str:
    """`text` without passwords, codes and keys. Hides too much rather than too little."""

    def password(m: re.Match[str]) -> str:
        value = m.group(3)
        plain = value.strip(".,;:!?\"'()").lower()
        joined = bool(re.search(r"is|was|=|:", m.group(2), re.I))
        if not joined and (not plain or plain in _NOT_A_SECRET):
            return m.group(0)
        if joined and plain in _NOT_A_SECRET and plain != "to":
            return m.group(0)
        end = value[-1] if value[-1] in ".,;!?" else ""
        return f"{m.group(1)} {_HIDDEN}{end}"

    text = _URL.sub(lambda m: m.group(1).split("@")[-1], str(text or ""))  # the rest of a link can hold a login
    text = _KEYS.sub(_HIDDEN, text)
    text = _PASSWORD.sub(password, text)
    text = _LONG.sub(_HIDDEN, text)
    text = _NUMBERS.sub(_HIDDEN, text)
    parts = re.split(r"(?<=[.!?\n])(\s+)", text)
    return "".join(_CODE.sub(_HIDDEN, p) if _CODE_WORD.search(p) else p for p in parts)


_STEP_ERROR = re.compile(r"^step (\d+) \((\w+)\) failed and will not be retried \[[^\]]*\]: *", re.I)


def _spoken(text: Any, limit: int) -> str:
    """One clean line that sounds right read aloud, with no secrets in it."""
    line = safe_to_say(str(text or ""))
    line = re.sub(r"```[\s\S]*?(?:```|$)", " ", line)
    line = _STEP_ERROR.sub(lambda m: f"step {m.group(1)}, {_action(m.group(2))}, failed: ", line)
    line = re.sub(r"\s*(?:Call log:|Traceback \(most recent)[\s\S]*", "", line)
    line = re.sub(r"[*_`#>|{}\[\]]+", " ", line)
    line = re.sub(r"\s+", " ", line).strip()
    if len(line) > limit:
        cut = line[:limit]
        stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        line = cut[: stop + 1] if stop > limit // 2 else cut.rsplit(" ", 1)[0].rstrip(" ,;:") + ", and more"
    return line


def _sentence(text: Any, limit: int) -> str:
    line = _spoken(text, limit).rstrip(" ,;:")
    return line if not line or line[-1] in ".!?" else line + "."


_WHERE = {"browse": "in the browser", "desktop": "on your computer", "android": "on your phone"}


def _action(tool: str, label: str = "") -> str:
    """`browse_click` as a person would say it."""
    group, _, verb = str(tool or "").partition("_")
    where = _WHERE.get(group, "")
    words = (verb if where else str(tool or "the next step")).replace("_", " ").strip() or "act"
    named = _spoken(label, 60)
    return " ".join(p for p in (words, f'"{named}"' if named else "", where) if p)


# ----------------------------------------------------------------- report --


@dataclass(frozen=True)
class Report:
    #: Shown while it rings, over the lock screen, so it says nothing about the task itself.
    headline: str
    text: str


FINISHED, PARTLY, STOPPED, NEEDS_YOU = "Task finished", "Task partly finished", "Task did not finish", "Needs your OK"
_AGAIN = "Nothing more will happen until you ask again."


def _unconfirmed(rows: Iterable[Any]) -> int:
    """Actions that ran but whose effect could not be seen."""
    results = [r.get("result") for r in rows if isinstance(r, dict)]
    return sum(1 for r in results if isinstance(r, dict) and r.get("ok") is True and r.get("verified") is False)


def _join(*sentences: str) -> str:
    text = " ".join(s for s in sentences if s)
    return text if len(text) <= MAX_REPORT else _sentence(text, MAX_REPORT)


def build_report(goal: str, result: dict[str, Any], rows: Iterable[Any] | None = None) -> Report:
    """What to tell the owner about a run, from what the run returned.

    `rows` are the steps that ran, or None when they are not known.
    """
    steps = None if rows is None else list(rows)
    asked = f"You asked: {_sentence(goal, 160)}"
    if isinstance(result.get("tasks"), list):
        return _crew_report(asked, result)
    if result.get("blocked_by_sentinel"):
        return waiting_report(goal, str(result.get("tool") or ""), reason=str(result.get("reason") or ""))
    summary = _sentence(result.get("summary"), 420)
    if result.get("ok") is True:
        unsure = _unconfirmed(steps or ())
        doubt = ""
        if unsure:
            doubt = f"I could not confirm the effect of {_count(unsure, 'step')}, so please check the result."
        return Report(FINISHED, _join(asked, "It is finished.", summary, doubt or "Nothing is waiting for you."))
    done = sum(
        1 for r in steps or ()
        if isinstance(r, dict) and isinstance(r.get("result"), dict) and r["result"].get("ok") is True
    )
    why = _sentence(result.get("error"), 260) or summary or "It did not say why."
    already = f"{_count(done, 'step')} had already run before it stopped." if done else ""
    if steps == []:
        already = "No step was completed."
    return Report(STOPPED, _join(asked, "It did not finish.", why[:1].upper() + why[1:], already, _AGAIN))


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _crew_report(asked: str, result: dict[str, Any]) -> Report:
    tasks = [t for t in result["tasks"] if isinstance(t, dict)]
    done = [t for t in tasks if t.get("status") == "done"]
    left = [t for t in tasks if t.get("status") != "done"]
    if not tasks:
        why = _sentence(result.get("error"), 260) or "It did not say why."
        return Report(STOPPED, _join(asked, "It did not start.", why, _AGAIN))
    needed = {n for t in tasks for n in t.get("needs") or []}
    answers = [t for t in done if t.get("id") not in needed] or done
    found = " ".join(_sentence(t.get("result"), 420 // len(answers[:3])) for t in answers[:3])
    if not left:
        return Report(FINISHED, _join(asked, "It is finished.", found, "Nothing is waiting for you."))
    lead = f"It is not all done: {len(done)} of {len(tasks)} parts finished." if done else "It did not finish."
    missing = " ".join(
        f"Not done: {_spoken(t.get('goal'), 80).rstrip('.')}, "
        f"because {_sentence(t.get('error') or t.get('status'), 110)}"
        for t in left[:3]
    )
    more = f"{_count(len(left) - 3, 'more part')} did not finish either." if len(left) > 3 else ""
    return Report(PARTLY if done else STOPPED, _join(asked, lead, missing, more, found, _AGAIN))


def waiting_report(goal: str, tool: str, label: str = "", reason: str = "") -> Report:
    """A task that has stopped to ask, and will give up if nobody answers."""
    return Report(NEEDS_YOU, _join(
        f"You asked: {_sentence(goal, 160)}",
        f"I have stopped and need your OK to {_action(tool, label)}.",
        f"The reason I am asking: {_sentence(reason, 200)}" if reason else "",
        "It is not done yet. Open the Orvima approvals page to allow or refuse it. The question expires in a few "
        "minutes.",
    ))


# ---------------------------------------------------------------- ringing --

_line = threading.Lock()  # one phone, one call
#: Calls that were stopped, perhaps before they had begun to ring.
_stopped: deque[str] = deque(maxlen=50)


def _speech(text: str) -> bytes | None:
    """The report as a WAV in Orvima's Vision voice, or None if it cannot be made in time."""
    made: dict[str, bytes] = {}

    def make() -> None:
        try:
            from .voice import voice_say  # noqa: PLC0415 - needs numpy and the voice extra

            said = voice_say(text, style="vision", play=False, emotion="neutral")
            path = said.get("audio_path") if said.get("ok") else None
            if path:
                with open(path, "rb") as sound:
                    made["wav"] = sound.read()
                os.unlink(path)
        except Exception:  # noqa: BLE001 - the phone has a voice of its own
            pass

    worker = threading.Thread(target=make, daemon=True, name="orvima-call-voice")
    worker.start()
    worker.join(SPEECH_SECONDS)
    wav = made.get("wav")
    return wav if wav and len(wav) <= MAX_SOUND else None


def _send_sound(phone: str, call_id: str, wav: bytes) -> int:
    """Send the sound ahead of the ringing. Returns the number of parts, or 0 if it did not all arrive."""
    parts = [wav[i : i + CHUNK] for i in range(0, len(wav), CHUNK)]
    stop = time.monotonic() + SENDING_SECONDS
    for seq, part in enumerate(parts):
        left = stop - time.monotonic()
        if left <= 0:
            return 0
        sent = HUB.call(phone, "task_call_sound", {
            "call_id": call_id, "seq": seq, "total": len(parts), "data": base64.b64encode(part).decode("ascii"),
        }, timeout=min(left, 10.0))
        if not sent.get("ok"):
            return 0
    return len(parts)


def _result(outcome: str, **more: Any) -> dict[str, Any]:
    said = _SAID[outcome]
    if more.get("note"):  # the phone could not leave the report, so do not say it did
        said = f"{said.split(';')[0]}; {more['note']}"
    return {"ok": outcome != NOT_REACHABLE, "outcome": outcome, "summary": said, **more}


def ring_linked(report: Report, *, call_id: str = "", patience: float = 120.0) -> dict[str, Any]:
    """Ring the owner's phone if it is linked to *this* process. Blocks until it is answered or not."""
    phone = HUB.pick_device(owner_only=True)
    if phone is None:
        return _result(NOT_REACHABLE, error="no phone of yours is linked")
    if not _line.acquire(timeout=patience):
        return _result(NOT_REACHABLE, error="your phone is already on a call from Orvima")
    try:
        call_id = call_id or uuid.uuid4().hex[:12]
        text = safe_to_say(report.text)
        wav = _speech(text)
        parts = _send_sound(phone, call_id, wav) if wav else 0
        if call_id in _stopped:
            return _result(CANCELLED, call_id=call_id)
        said = HUB.call(phone, "task_call", {
            "call_id": call_id, "headline": safe_to_say(report.headline), "text": text, "sound_parts": parts,
            "ring_seconds": RING_SECONDS,
        }, timeout=RING_SECONDS + 25.0)
    finally:
        _line.release()
    outcome = said.get("outcome")
    if outcome in (ANSWERED, DECLINED, MISSED, CANCELLED):
        more = {k: said[k] for k in ("note",) if said.get(k)}
        return _result(outcome, call_id=call_id, voice="orvima" if parts else "phone", **more)
    error = str(said.get("error") or "the phone did not say what happened")
    if "unknown daemon action" in error:
        error = "the Orvima app on your phone is too old to be called; update it"
    elif "timed out" in error:
        error = "the link to your phone dropped, so it is not known whether it rang"
    return _result(NOT_REACHABLE, call_id=call_id, error=error)


def cancel_linked(call_id: str) -> dict[str, Any]:
    """Stop ringing, because the question was answered somewhere else."""
    _stopped.append(call_id)
    phone = HUB.pick_device(owner_only=True)
    if phone is None:
        return {"ok": False, "error": "no phone of yours is linked"}
    return HUB.call(phone, "task_call_cancel", {"call_id": call_id}, timeout=5.0)


def _server(path: str, body: dict[str, Any] | None, *, method: str, timeout: float) -> dict[str, Any]:
    """Ask the running Orvima server, which is what the phone is linked to."""
    base = os.environ.get("ORVIMA_SERVER_URL", "").strip().rstrip("/") or "http://127.0.0.1:8301"
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("ORVIMA_API_TOKEN", "").strip()
    if token:
        headers["X-Orvima-Token"] = token
    request = urllib.request.Request(
        base + path, data=None if body is None else json.dumps(body).encode(), headers=headers, method=method
    )
    local = (urlsplit(base).hostname or "") in ("127.0.0.1", "localhost", "::1")
    opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if local else []))
    with opener.open(request, timeout=timeout) as reply:
        said = json.loads(reply.read())
    return said if isinstance(said, dict) else {}


def ring(report: Report, *, call_id: str = "", patience: float = 120.0) -> dict[str, Any]:
    """Ring the owner's phone, through this process or the Orvima server on this computer."""
    if HUB.pick_device(owner_only=True) is not None:
        return ring_linked(report, call_id=call_id, patience=patience)
    try:
        said = _server("/api/phone/call", {
            "headline": safe_to_say(report.headline), "text": safe_to_say(report.text), "call_id": call_id,
        }, method="POST", timeout=patience + SPEECH_SECONDS + SENDING_SECONDS + RING_SECONDS + 35.0)
    except urllib.error.HTTPError as exc:
        why = {
            401: "the Orvima server wants ORVIMA_API_TOKEN, and this command does not have the right one",
            404: "the Orvima server that is running is too old to place calls; restart it",
        }.get(exc.code, f"the Orvima server answered {exc.code}")
        return _result(NOT_REACHABLE, error=why)
    except (OSError, ValueError):
        return _result(NOT_REACHABLE, error="no phone is linked, because the Orvima server is not running")
    if said.get("outcome") not in _SAID:
        return _result(NOT_REACHABLE, error=str(said.get("error") or "the Orvima server gave no clear answer"))
    return said


def cancel(call_id: str) -> None:
    """Stop ringing. Best effort: an unanswered call stops by itself."""
    try:
        if HUB.pick_device(owner_only=True) is not None:
            cancel_linked(call_id)
        else:
            _server(f"/api/phone/call/{call_id}", None, method="DELETE", timeout=6.0)
    except (OSError, ValueError):
        pass


# --------------------------------------------------------- tasks that ring --


class TaskCaller:
    """Rings about one task the owner asked for.

    Whatever starts a task for the owner makes one and hands it to what runs the
    task. That says when it has stopped to ask (`waiting`) and how it ended
    (`finished`). Both return at once: the task never waits for the phone.
    """

    def __init__(
        self, goal: str, *, tell: Callable[[str], None] | None = None, grace: float | None = None,
        wish: Wish | None = None,
    ) -> None:
        self.goal = goal
        self.wish = wish or Wish(END)
        #: How the last call went, in words. Empty until there has been one.
        self.outcome = ""
        self._tell = tell or (lambda _said: None)
        self._grace = APPROVAL_GRACE if grace is None else grace
        self._lock = threading.Lock()
        self._asking: dict[str, threading.Timer] = {}
        self._calls: list[threading.Thread] = []
        self._refused = False

    def told(self, goal: str) -> str:
        """The goal as the AI should read it: the ringing is not its job."""
        return told(goal, call_wish(goal))

    def _say(self, outcome: str) -> None:
        self.outcome = outcome
        try:
            self._tell(outcome)
        except Exception:  # noqa: BLE001
            pass

    def _ring(self, report: Callable[[], Report], call_id: str) -> None:
        try:
            said = ring(report(), call_id=call_id)
        except Exception as exc:  # noqa: BLE001 - a call must never break the task it is about
            said = _result(NOT_REACHABLE, error=type(exc).__name__)
        self._say(said["summary"] + (f": {said['error']}" if said.get("error") else ""))

    def _start(self, report: Callable[[], Report], call_id: str = "") -> None:
        call = threading.Thread(
            target=self._ring, args=(report, call_id or uuid.uuid4().hex[:12]), daemon=True, name="orvima-task-call"
        )
        self._calls.append(call)
        call.start()

    def waiting(self, tool: str, label: str = "", reason: str = "") -> Callable[..., None]:
        """The task has stopped to ask. Rings unless the returned function is called first."""
        call_id = uuid.uuid4().hex[:12]

        def late() -> None:
            with self._lock:
                if self._asking.get(call_id) is not None and self.wish.when != IF:
                    self._start(lambda: waiting_report(self.goal, tool, label, reason), call_id)

        timer = threading.Timer(self._grace, late)
        timer.daemon = True
        with self._lock:
            self._asking[call_id] = timer
        timer.start()

        def answered(approved: bool | None = None) -> None:
            """`approved` is None when the question lapsed instead of being answered."""
            with self._lock:
                timer = self._asking.pop(call_id, None)
                self._refused = self._refused or approved is False
            if timer is None:
                return
            timer.cancel()
            if any(c.is_alive() for c in self._calls):
                threading.Thread(target=cancel, args=(call_id,), daemon=True, name="orvima-call-cancel").start()

        return answered

    def finished(self, result: dict[str, Any], rows: Iterable[Any] | None = None) -> None:
        """The task has ended, or a phone or PC run has stopped to ask. Rings with the outcome."""
        approval = str(result.get("approval_id") or "")
        if result.get("blocked_by_sentinel") and approval:
            _hold(approval, self, self.waiting(str(result.get("tool") or ""), reason=str(result.get("reason") or "")))
            return
        if result.get("cancelled") or result.get("status") == "cancelled":
            return  # they stopped it themselves
        if result.get("denied") and self._refused:
            return  # they have just said no; there is nothing to tell them
        if result.get("ok") is True:
            if self.wish.when == PROBLEM:
                self._say("your phone did not ring, because nothing went wrong")
                return
            if self.wish.when == IF:
                true, facts = verdict(result.get("summary") or "")
                if true is False:
                    self._say(f"your phone did not ring, because this was not so: {self.wish.condition}")
                    return
                result = {**result, "summary": facts}
        steps = result.get("history") if rows is None else rows
        self._start(lambda: build_report(self.goal, result, steps))

    def wait(self, seconds: float = 180.0) -> None:
        """Let a call finish ringing, for a command that is about to exit."""
        stop = time.monotonic() + seconds
        for call in list(self._calls):
            call.join(max(0.0, stop - time.monotonic()))


class CallerForPart:
    """What a part of a bigger task gets: it may ask, but only the whole task reports."""

    def __init__(self, whole: TaskCaller) -> None:
        self._whole = whole

    def waiting(self, *args: Any, **kwargs: Any) -> Callable[..., None]:
        return self._whole.waiting(*args, **kwargs)

    def finished(self, result: dict[str, Any], rows: Iterable[Any] | None = None) -> None:
        return None

    def told(self, goal: str) -> str:
        return goal


#: Held phone and PC actions -> (who to tell how the run ends, how to stop asking).
_held: dict[str, tuple[TaskCaller, Callable[..., None]]] = {}


def _hold(approval_id: str, caller: TaskCaller, answered: Callable[..., None]) -> None:
    for old in list(_held)[:-50]:  # questions nobody ever answered
        _held.pop(old, None)
    _held[approval_id] = (caller, answered)


def answered_held(approval_id: str, approved: bool) -> TaskCaller | None:
    """A held phone or PC action was answered. Returns who to tell how the run then ends."""
    caller, answered = _held.pop(approval_id, (None, None))
    if caller is None or answered is None:
        return None
    answered(approved)
    return caller if approved else None


def wanted() -> bool:
    """Whether the owner has asked for a call after every task."""
    return os.environ.get("ORVIMA_CALL_WHEN_DONE", "").strip().lower() in ("1", "on", "true", "yes")


def for_owner(goal: str, asked: bool = False, tell: Callable[[str], None] | None = None) -> TaskCaller | None:
    """A caller for a task the owner has just started, or None if they did not ask to be called.

    They ask in the words of the task, with `asked` (a switch or a flag), or for
    every task with `wanted`. Their words come first. Use this only where the
    request is known to be the owner's.
    """
    wish = call_wish(goal)
    if wish is not None and wish.when == NEVER:
        return None
    return TaskCaller(goal, tell=tell, wish=wish) if wish or asked or wanted() else None


# ------------------------------------------------------------------- tool --

#: The tool needs no approval, so something that keeps calling it must run out.
_MOST_CALLS, _IN_SECONDS = 6, 600.0
_recent: deque[float] = deque()


def call_owner(report: str, headline: str = "Task finished") -> dict:
    """Ring the owner's own phone, like a call from Orvima, and speak `report` when they answer.

    Use it only when the owner asked to be called ("call me when it's done"),
    and only at the moment they named. Otherwise answer where they asked. No
    phone number: their Orvima app rings over its link to this computer.

    report: a few plain sentences: what was asked, what was done, what was not
        done, and what needs them. Say only what the results show. Leave out
        passwords, codes and keys (they are also removed).
    headline: a few words shown while it rings, also on the lock screen, so
        nothing private. For example "Task finished" or "Needs your OK".
    Returns `outcome`: answered, declined, missed or not_reachable. After a
    declined or missed call the report waits in the phone's notifications.
    """
    if not isinstance(report, str) or not report.strip():
        return {"ok": False, "error": "report must be a non-empty string"}
    now = time.monotonic()
    while _recent and now - _recent[0] > _IN_SECONDS:
        _recent.popleft()
    if len(_recent) >= _MOST_CALLS:
        return _result(NOT_REACHABLE, error="too many calls in ten minutes; tell the owner another way")
    _recent.append(now)
    return ring(Report(_spoken(headline, 40) or FINISHED, _spoken(report, MAX_REPORT)), patience=5.0)


TASK_CALL_TOOLS = (call_owner,)
