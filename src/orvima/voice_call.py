"""voice_call_* tools: talking with Orvima, group calls, and phone calls.

- voice_call_local: a spoken conversation at this computer. Hearing runs here
  (faster-whisper), the answers come from the AI model you have set up, and the
  voice is Edge TTS. Free.
- voice_call_webrtc: a group call for up to eight people, in the browser, with a
  link to share. Sound goes straight between the people in the call. Free.
- voice_call_phone: an ordinary phone call through your own Twilio account.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import quote

import numpy as np

from . import about

# Optional audio stack. Guarding at import time means the rest of orvima keeps
# working (and `orvima mcp` keeps starting) when these are not installed.
try:
    import sounddevice as sd
    import soundfile as sf
    _AUDIO_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised when extras missing
    sd = None
    sf = None
    _AUDIO_AVAILABLE = False

try:
    from faster_whisper import WhisperModel
    _WHISPER_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised when extras missing
    WhisperModel = None
    _WHISPER_AVAILABLE = False
# Lazy-loaded whisper model
_whisper_model = None
_whisper_lock = threading.Lock()

# Active call state
_active_call = None
_call_lock = threading.Lock()


def _get_whisper_model():
    """Lazy-load the faster-whisper model."""
    if not _WHISPER_AVAILABLE:
        raise RuntimeError("faster-whisper is not installed: pip install faster-whisper")
    global _whisper_model
    # OpenAI's Whisper, run on this computer. "tiny" and "base" are quicker, "medium" hears more.
    size = os.environ.get("ORVIMA_WHISPER_MODEL", "small")
    with _whisper_lock:
        if _whisper_model is None:
            try:
                _whisper_model = WhisperModel(
                    size, device="cpu", compute_type="int8", cpu_threads=min(8, max(4, (os.cpu_count() or 4) // 2)),
                )
            except Exception as exc:
                raise RuntimeError(f"Failed to load whisper model: {exc}") from None
    return _whisper_model


_NO_MICROPHONE = "No microphone could be used. Connect one, or allow it in the privacy settings, then try again"


def _record_audio(duration: float = 5.0, sample_rate: int = 16000) -> np.ndarray:
    """Record audio from the default microphone."""
    if not _AUDIO_AVAILABLE:
        raise RuntimeError("sounddevice/soundfile are not installed: pip install sounddevice soundfile")
    try:
        audio = sd.rec(int(duration * sample_rate), samplerate=sample_rate, channels=1, dtype="float32")
        sd.wait()
        return audio.flatten()
    except Exception as exc:
        raise RuntimeError(f"{_NO_MICROPHONE} ({exc})") from None


def _play_audio(audio_path: str):
    """Play an audio file through the default speaker."""
    if not _AUDIO_AVAILABLE:
        raise RuntimeError("sounddevice/soundfile are not installed: pip install sounddevice soundfile")
    try:
        data, sr = sf.read(audio_path)
        sd.play(data, sr)
        sd.wait()
    except Exception as exc:
        raise RuntimeError(f"The sound could not be played. Check the speakers in the sound settings ({exc})") from None


def _record_turn(
    max_seconds: float = 20.0, patience: float = 8.0, sample_rate: int = 16000, going=lambda: True, each=None
) -> np.ndarray:
    """Record one turn of a conversation: until the speaker has been quiet for a moment."""
    if not _AUDIO_AVAILABLE:
        raise RuntimeError("sounddevice/soundfile are not installed: pip install sounddevice soundfile")
    block = sample_rate // 10
    try:
        with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32", blocksize=block) as mic:
            return _until_quiet(lambda: mic.read(block)[0].flatten(), max_seconds, patience, going=going, each=each)
    except Exception as exc:
        raise RuntimeError(f"{_NO_MICROPHONE} ({exc})") from None


def _until_quiet(
    read, max_seconds: float, patience: float, pause: float = 0.9, block_s: float = 0.1, going=lambda: True,
    each=None,
) -> np.ndarray:
    """Collect tenths of a second until `pause` seconds of quiet follow speech.

    What counts as speech is judged against the room's own noise. Gives up after
    `patience` seconds if nobody says anything, and at once when `going()` is false.
    """
    blocks: list[np.ndarray] = []
    room = None
    spoken = quiet = 0
    for _ in range(int(max_seconds / block_s)):
        if not going():
            break
        part = read()
        blocks.append(part)
        level = float(np.sqrt(np.mean(np.square(part)))) if len(part) else 0.0
        room = level if room is None else min(room * 1.02 + 1e-6, max(level, 1e-5))
        if level > max(0.008, room * 3):
            spoken, quiet = spoken + 1, 0
        else:
            quiet += 1
        if each is not None:
            each(blocks, spoken, quiet)
        if spoken >= 2 and quiet * block_s >= pause:
            break
        if spoken < 2 and len(blocks) * block_s >= patience:
            break
    return np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)


def _transcribe(audio: np.ndarray, sample_rate: int = 16000, language: str = "en") -> str:
    """Transcribe audio using faster-whisper. An empty `language` is recognised from the speech."""
    return _transcribe_with_language(audio, language)[0]


# What the speech model on this computer writes down well.
_SPOKEN = {"en", "hi", "ta", "es", "fr", "de", "it", "pt", "ja", "ko", "zh", "ru"}

# What it recognises but turns into nonsense, and slowly. It is better to say so.
_NOT_YET = {
    "te": "Telugu", "kn": "Kannada", "ml": "Malayalam", "bn": "Bengali", "mr": "Marathi", "gu": "Gujarati",
    "ur": "Urdu", "pa": "Punjabi",
}


class NotHeardYet(ValueError):
    """The language was recognised, but it can't be written down well on this computer."""


def _transcribe_with_language(audio: np.ndarray, language: str = "", hotwords: str = "Orvima") -> tuple[str, str]:
    def hear(which: str) -> tuple:
        return _get_whisper_model().transcribe(
            audio, language=which or None, beam_size=1, vad_filter=True, hotwords=hotwords
        )

    segments, info = hear(language)
    code, sure = getattr(info, "language", ""), getattr(info, "language_probability", 1.0)
    if code in _NOT_YET and (language or sure >= 0.8):
        name = _NOT_YET[code]
        raise NotHeardYet(
            f"I can't understand spoken {name} well on the laptop yet. "
            f"Say it in Hindi, Tamil or English, or type it in {name}."
        )
    # A few English words with an accent can pass for anything. Unless it is sure, or it is a language that Orvima
    # answers in, it is taken as English.
    if not language and code != "en" and (code not in _SPOKEN or sure < 0.6):
        segments, info = hear("en")
    return " ".join(seg.text.strip() for seg in segments).strip(), str(getattr(info, "language", language) or "")


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------


def voice_call_speak(text: str, voice: str = "vision", emotion: str = "neutral") -> dict:
    """Speak text through the default speaker (TTS)."""
    try:
        from .voice import voice_say
        result = voice_say(text, style=voice, emotion=emotion, play=True)
        if isinstance(result, dict) and result.get("ok"):
            return {"ok": True, "text": text, "voice": voice, "played": True}
        return {"ok": False, "error": result.get("error", "TTS failed") if isinstance(result, dict) else "TTS failed"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def voice_call_listen(duration: float = 5.0, language: str = "en") -> dict:
    """Listen to the microphone for `duration` seconds and transcribe. Empty `language`: recognise it."""
    try:
        return _heard(_record_audio(duration=duration), language)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _heard(audio: np.ndarray, language: str) -> dict:
    out = {"ok": True, "transcript": "", "duration": round(len(audio) / 16000, 1), "silent": True}
    if not len(audio) or np.max(np.abs(audio)) < 0.01:
        return out
    if language:
        text = _transcribe(audio, language=language)
    else:
        text, language = _transcribe_with_language(audio)
    return {**out, "transcript": text, "silent": not text, "language": language}


def voice_call_local(
    max_turns: int = 10,
    greeting: str = "Hello! I'm Orvima. How can I help you?",
    language: str = "en",
    wait: bool = True,
) -> dict:
    """Talk with Orvima out loud at this computer, using the microphone and speakers.

    Each turn ends when you pause. What you say is turned into text on this
    computer; the text goes to the AI model you have set up, which answers.
    Say "goodbye" to finish. `wait=False` returns at once and keeps the
    conversation going, so voice_call_status, voice_call_transcript and
    voice_call_hangup can be used meanwhile.
    """
    global _active_call
    call = {"type": "local", "started": time.time(), "turns": [], "status": "active"}
    with _call_lock:
        if _active_call and _active_call.get("status") == "active":
            return {"ok": False, "error": "a conversation is already going; end it with voice_call_hangup"}
        _active_call = call
    if wait:
        return _converse(call, max_turns, greeting, language)
    threading.Thread(target=_converse, args=(call, max_turns, greeting, language), daemon=True).start()
    return {"ok": True, "mode": "local", "status": "active", "note": "talking; use voice_call_transcript to follow it"}


def _converse(call: dict, max_turns: int, greeting: str, language: str) -> dict:
    transcript = call["turns"]

    def going() -> bool:
        return call["status"] == "active"

    def say(text: str) -> None:
        if not going():
            return
        transcript.append({"role": "assistant", "text": text})
        spoken = voice_call_speak(text, voice="vision")
        if not spoken.get("ok"):
            raise RuntimeError(spoken.get("error", "could not speak"))

    try:
        say(greeting)
        silent = 0
        for _turn in range(max_turns):
            sound = _record_turn(going=going) if going() else None
            heard = _heard(sound, language) if going() else None
            if heard is None or not going():  # hung up
                break
            user_text = heard["transcript"]
            if not user_text:
                silent += 1
                if silent >= 3:
                    say("I can't hear anyone, so I'll stop here.")
                    break
                continue
            silent = 0
            transcript.append({"role": "user", "text": user_text})
            if _is_goodbye(user_text):
                say("Goodbye! Have a great day.")
                break
            say(_answer(transcript))
        if going():
            call["status"] = "completed"
            _save_transcript("local", transcript)
        return {"ok": True, "mode": "local", "turns": len(transcript), "transcript": transcript}
    except Exception as exc:
        call["status"] = "error"
        return {"ok": False, "error": str(exc), "transcript": transcript}


_ENDINGS = frozenset("bye goodbye stop exit quit".split())
#: Words that may stand around an ending without changing what it means.
_AROUND_ENDINGS = frozenset(
    "all alright and call can conversation for go good have hey i is let m much must need nice now ok okay orvima "
    "please right s see so thank thanks that the then this to us very want well you".split()
)
_ABOUT_WORDS = frozenset("a for mean means my or say saying said spell the to word".split())


def _is_goodbye(text: str) -> bool:
    """`stop` ends the call; `stop the music`, `don't stop` and `how do you say goodbye` do not."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    if _ENDINGS & set(words) and set(words) <= _ENDINGS | _AROUND_ENDINGS:
        return True
    # A longer farewell: "it was lovely, goodbye".
    before = words[:-1] if words[-1:] == ["goodbye"] else words[:-2] if words[-2:] == ["bye", "bye"] else []
    return bool(before) and before[-1] not in _ABOUT_WORDS and before[0] not in ("how", "what", "why", "who")


_CALL_MANNERS = (
    "You are Orvima, talking with someone out loud. Answer in one to three short spoken sentences, in the language "
    "they use. No lists, symbols, links or markdown. You can only talk here. Only when they ask you to do something on "
    "their computer, say that Orvima Chat or their AI app can do it. Never claim to have done it. "
    "If you do not know, say so. " + about.FACT + " It is now {now}."
)


def _maker(turns: list[dict]) -> str:
    return about.answer(turns[-1]["text"]) if turns and turns[-1]["role"] == "user" else ""


def _answer_bits(turns: list[dict], *, provider: str = "auto", api_key: str = "", saved_keys: bool = True):
    """What the user's own AI model says next, sentence by sentence, each as soon as it is written."""
    from . import talk  # noqa: PLC0415
    from .planner import resolve_chat_backend  # noqa: PLC0415
    from .pool import pool_for_talk  # noqa: PLC0415

    maker = _maker(turns)
    if maker:
        yield maker
        return
    msgs = [{"role": "system", "content": _CALL_MANNERS.format(now=time.strftime("%A %d %B %Y, %H:%M"))}]
    for t in turns[-12:]:
        role = "user" if t["role"] == "user" else "assistant"
        if msgs[-1]["role"] == role:  # some services want the two to take turns
            msgs[-1] = {"role": role, "content": f"{msgs[-1]['content']}\n{t['text']}"}
        elif role == "user" or len(msgs) > 1:
            msgs.append({"role": role, "content": t["text"]})
    said = False
    try:
        pool = pool_for_talk() if saved_keys and not api_key else None
        if pool:
            bits = talk.from_pool(pool, msgs)
        else:
            protocol, base, key, model = resolve_chat_backend(provider=provider, api_key=api_key)
            if not base:
                yield "I heard you, but no AI model is set up, so I can't answer. You can add a free one in a minute."
                return
            bits = talk.pieces(protocol, base, key, model, msgs)
        for part in talk.sentences(talk.without_thoughts(bits)):
            said = True
            yield part
    except Exception:  # noqa: BLE001 - a busy model should not end the conversation
        yield "Sorry, I lost my train of thought there." if said else (
            "Sorry, the AI model did not answer. Could you say that again?")
        return
    if not said:
        yield "Sorry, could you say that again?"


def _answer(turns: list[dict], *, provider: str = "auto", api_key: str = "", saved_keys: bool = True) -> str:
    """What the user's own AI model says next. `saved_keys`: may this caller use the owner's free AI keys?"""
    maker = _maker(turns)
    if maker:
        return maker
    system = _CALL_MANNERS.format(now=time.strftime("%A %d %B %Y, %H:%M"))
    said = "\n".join(f"{'Them' if t['role'] == 'user' else 'You'}: {t['text']}" for t in turns[-12:])
    ask = f"The conversation so far:\n{said}\n\nSay your next turn, and only that."
    from .planner import LLMPlanner, resolve_chat_backend  # noqa: PLC0415
    from .pool import pool_for_talk  # noqa: PLC0415

    try:
        pool = pool_for_talk() if saved_keys and not api_key else None
        if pool:
            reply = pool.ask(system, ask)
        else:
            protocol, base, key, model = resolve_chat_backend(provider=provider, api_key=api_key)
            if not base:
                return "I heard you, but no AI model is set up, so I can't answer. You can add a free one in a minute."
            planner = LLMPlanner(base=base, key=key or "none", model=model, provider=protocol, structured_json=False)
            reply = planner.reply(system, ask)
    except Exception:  # noqa: BLE001 - a busy model should not end the conversation
        return "Sorry, the AI model did not answer. Could you say that again?"
    reply = re.sub(r"(?s)<think>.*?</think>", "", str(reply))
    reply = " ".join(re.sub(r"[*_`#]+", "", reply).split())
    return re.sub(r"^(You|Orvima):\s*", "", reply)[:900] or "Sorry, could you say that again?"


def voice_call_hangup() -> dict:
    """End the active call."""
    global _active_call
    with _call_lock:
        if _active_call is None:
            return {"ok": False, "error": "no active call"}
        _active_call["status"] = "ended"
        _active_call["ended"] = time.time()
        _save_transcript(_active_call.get("type", "unknown"), _active_call.get("turns", []))
        _active_call = None
    from .voice import hush  # noqa: PLC0415 - it imports this module too

    hush()
    return {"ok": True, "message": "call ended"}


def voice_call_transcript() -> dict:
    """Get the current or last call transcript."""
    global _active_call
    with _call_lock:
        if _active_call:
            return {"ok": True, "status": _active_call.get("status"), "turns": _active_call.get("turns", [])}
    # Try to load last transcript
    calls_dir = Path.home() / ".orvima" / "calls"
    if calls_dir.is_dir():
        files = sorted(calls_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        if files:
            data = json.loads(files[0].read_text(encoding="utf-8"))
            return {"ok": True, "status": "completed", "turns": data.get("turns", []), "file": str(files[0])}
    return {"ok": True, "status": "none", "turns": []}


def voice_call_status() -> dict:
    """Get the status of the active call."""
    global _active_call
    with _call_lock:
        if _active_call is None:
            return {"ok": True, "status": "idle", "active": False}
        elapsed = time.time() - _active_call.get("started", time.time())
        return {
            "ok": True,
            "status": _active_call.get("status", "unknown"),
            "active": _active_call.get("status") == "active",
            "type": _active_call.get("type"),
            "turns": len(_active_call.get("turns", [])),
            "elapsed_seconds": round(elapsed, 1),
        }


def voice_call_phone(
    to: str,
    message: str = "",
    audio_url: str = "",
    provider: str = "twilio",
) -> dict:
    """Dial a real phone number through a configured telephony provider.

    This is telephony, not local audio: it requires an account on Twilio
    (or a compatible provider) and the corresponding credentials in
    environment variables. Orvima's local-first behavior is preserved when
    no provider is configured — the call simply explains what to set.

    Twilio:
      ORVIMA_TWILIO_SID      Account SID
      ORVIMA_TWILIO_TOKEN   Auth token
      ORVIMA_TWILIO_FROM    Caller ID (purchased number, e.g. +15551234567)

    ``message`` is spoken with TwiML <Say>; ``audio_url`` takes precedence
    and plays a remotely hosted audio file with <Play>.
    """
    provider = (provider or "twilio").lower()
    if provider != "twilio":
        return {"ok": False, "error": "only 'twilio' provider is implemented so far"}

    sid = os.environ.get("ORVIMA_TWILIO_SID")
    token = os.environ.get("ORVIMA_TWILIO_TOKEN")
    caller = os.environ.get("ORVIMA_TWILIO_FROM")
    if not (sid and token and caller):
        return {
            "ok": False,
            "error": (
                "Twilio is not configured. Set ORVIMA_TWILIO_SID, ORVIMA_TWILIO_TOKEN, "
                "and ORVIMA_TWILIO_FROM, then retry."
            ),
        }
    if not to:
        return {"ok": False, "error": "destination 'to' is required"}

    if audio_url:
        twiml = f'<Response><Play>{_escape_twiml(audio_url)}</Play></Response>'
    else:
        say_text = message or "Hello from Orvima. Your requested task is done."
        twiml = f'<Response><Say voice="alice">{_escape_twiml(say_text)}</Say></Response>'

    try:
        import httpx

        status_callback = os.environ.get("ORVIMA_TWILIO_STATUS_CALLBACK_URL")
        data = {"To": to, "From": caller, "Twiml": twiml}
        if status_callback:
            data["StatusCallback"] = status_callback
        resp = httpx.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json",
            auth=(sid, token),
            data=data,
            timeout=30,
        )
        if resp.status_code >= 400:
            return {"ok": False, "error": f"twilio returned {resp.status_code}: {resp.text}"}
        body = resp.json()
        return {
            "ok": True,
            "provider": "twilio",
            "sid": body.get("sid"),
            "status": body.get("status"),
            "to": to,
            "from": caller,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


#: Where the call page is served. A link to a page on this computer would not open for anyone else.
_CALL_PAGE = "https://orvima.in/call.html"


def voice_call_webrtc(room: str = "", name: str = "", signal_url: str = "", open_page: bool = True) -> dict:
    """Start a free group call in the browser, for up to eight people, and get the link to share.

    Voice, camera and screen sharing go straight between the people in the call.
    Everyone with the link can join, so send it only to them. `room` joins an
    existing call. `signal_url` is your own PeerServer, instead of the public one
    that introduces the callers to each other.
    """
    try:
        import webbrowser

        room = re.sub(r"[^A-Za-z0-9-]", "", room) or secrets.token_urlsafe(12).replace("_", "").replace("-", "")
        signal_url = signal_url or os.environ.get("ORVIMA_WEBRTC_SIGNAL_URL", "")
        # After the #, so the room never reaches a web server's log.
        inside = f"#room={room}" + (f"&server={quote(signal_url, safe='')}" if signal_url else "")
        base = os.environ.get("ORVIMA_CALL_PAGE", _CALL_PAGE)
        shared = _is_call_page(base)
        page = Path(__file__).with_name("call_room.html")
        mine = (base if shared else page.as_uri()) + inside + (f"&name={quote(name, safe='')}" if name else "")
        if open_page:
            webbrowser.open(mine)
        out = {"ok": True, "mode": "webrtc", "room": room, "link": base + inside, "page": str(page),
               "opened": open_page, "max_people": 8}
        if not shared:
            out["ok_to_share"] = False
            out["note"] = f"{base} is not serving the call page yet, so the call is open on this computer only"
        return out
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _is_call_page(url: str) -> bool:
    try:
        import httpx

        return "orvima-call-room" in httpx.get(url, timeout=6, follow_redirects=True).text
    except Exception:
        return False


def voice_call_phone_status(sid: str, provider: str = "twilio") -> dict:
    """Get the status of a phone call placed by ``voice_call_phone``."""
    provider = (provider or "twilio").lower()
    if provider != "twilio":
        return {"ok": False, "error": "only 'twilio' provider is implemented so far"}
    account_sid = os.environ.get("ORVIMA_TWILIO_SID")
    token = os.environ.get("ORVIMA_TWILIO_TOKEN")
    if not (account_sid and token):
        return {"ok": False, "error": "Twilio is not configured."}
    if not sid:
        return {"ok": False, "error": "sid is required"}
    try:
        import httpx

        resp = httpx.get(
            f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Calls/{sid}.json",
            auth=(account_sid, token),
            timeout=30,
        )
        if resp.status_code >= 400:
            return {"ok": False, "error": f"twilio returned {resp.status_code}: {resp.text}"}
        body = resp.json()
        return {
            "ok": True,
            "provider": "twilio",
            "sid": body.get("sid"),
            "status": body.get("status"),
            "duration": body.get("duration"),
            "direction": body.get("direction"),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _escape_twiml(value: str) -> str:
    return (
        (value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _save_transcript(call_type: str, turns: list):
    """Save call transcript to ~/.orvima/calls/."""
    try:
        calls_dir = Path.home() / ".orvima" / "calls"
        calls_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        path = calls_dir / f"{call_type}_{ts}.json"
        path.write_text(json.dumps({"type": call_type, "turns": turns, "timestamp": ts}, indent=2), encoding="utf-8")
    except Exception:
        pass


# Tool tuple for MCP registration
def voice_call_answer(call_sid: str = "", greeting: str = "Hello! Thank you for calling Orvima.") -> dict:
    """Greet someone at this computer and talk with them (the same as voice_call_local).

    It does not pick up phone calls: that needs a phone number and a web address of your own.
    """
    return voice_call_local(greeting=greeting, max_turns=10)


def voice_call_route(text: str) -> dict:
    """Route caller speech to a call recipe via call_router.

    Returns the matched recipe name, steps, and confidence.
    """
    try:
        from .call_router import route_call_intent
        return route_call_intent(text)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def voice_call_list() -> dict:
    """List recent calls and their transcripts."""
    calls_dir = Path.home() / ".orvima" / "calls"
    if not calls_dir.is_dir():
        return {"ok": True, "calls": [], "count": 0}
    files = sorted(calls_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    calls = []
    for f in files[:20]:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            calls.append({
                "file": f.name,
                "type": data.get("type", "unknown"),
                "timestamp": data.get("timestamp", ""),
                "turns": len(data.get("turns", [])),
            })
        except Exception:
            pass
    return {"ok": True, "calls": calls, "count": len(calls)}


def voice_call_record(duration: float = 5.0, output_path: str = "") -> dict:
    """Record audio from the microphone for `duration` seconds.

    Saves to `output_path` or a temp file in ~/.orvima/calls/.
    Returns the file path and duration.
    """
    from .voice import new_sound_file  # noqa: PLC0415

    if output_path and (refused := new_sound_file(output_path)):
        return {"ok": False, "error": refused}
    try:
        audio = _record_audio(duration=duration)
        if output_path:
            path = output_path
        else:
            calls_dir = Path.home() / ".orvima" / "calls"
            calls_dir.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            path = str(calls_dir / f"recording_{ts}.wav")
        sf.write(path, audio, 16000)
        return {"ok": True, "path": path, "duration": duration, "samples": len(audio)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


VOICE_CALL_CORE_TOOLS = (
    voice_call_speak,
    voice_call_listen,
    voice_call_local,
    voice_call_hangup,
    voice_call_transcript,
    voice_call_status,
    voice_call_webrtc,
    voice_call_record,
    voice_call_answer,
    voice_call_list,
    voice_call_route,
)

# Phone dialing is independent of desktop audio; it only needs httpx (core).
VOICE_CALL_PHONE_TOOLS = (voice_call_phone, voice_call_phone_status)

VOICE_CALL_TOOLS = (*VOICE_CALL_CORE_TOOLS, *VOICE_CALL_PHONE_TOOLS)
