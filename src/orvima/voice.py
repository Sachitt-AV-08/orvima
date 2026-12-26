"""voice_* tools: text-to-speech (Edge TTS + Ultron modulation) and speech-to-text.

Uses Edge TTS (free, no API key) as the base voice, then applies a modulation
pipeline (pitch shift, reverb, metallic EQ) to create Orvima's distinctive
"Ultron" voice — deep, resonant, slightly metallic.

STT uses faster-whisper, which runs on this computer.
"""

from __future__ import annotations

import asyncio
import functools
import os
import tempfile
import threading
from fractions import Fraction

import numpy as np

from . import cache

try:
    import edge_tts
    _EDGE_AVAILABLE = True
except ImportError:
    _EDGE_AVAILABLE = False

try:
    import sounddevice as sd
    import soundfile as sf
    _AUDIO_AVAILABLE = True
except ImportError:
    _AUDIO_AVAILABLE = False

try:
    from scipy import signal
    _SCIPY_AVAILABLE = True
except ImportError:
    _SCIPY_AVAILABLE = False

# Ultron style parameters
# Each of these changes the pitch, speed and tone of the voice (_EMOTION_TWEAKS).
_EMOTIONS = ("neutral", "cheerful", "sad", "excited", "friendly", "angry", "hopeful", "calm", "whispering")

_STYLES = {
    # Vision: human-preferred persona. Deep(-1.5st), warm, sharp, high warmth,
    # reverb, vibrato. Used by default because the user explicitly prefers
    # the male warm voice over the metallic Ultron.
    "vision":  {"pitch_shift": -1.8, "warmth": 0.55, "reverb": 0.40,
                "metallic": True, "vibrato": 0.008, "speed": 0.95,
                "warmth_boost": 2.5, "high_band": (3500, 7000),
                "voice_profile": "vision"},
    "ultron":  {"pitch_shift": -3.5, "warmth": 0.30, "reverb": 0.5,
                "metallic": True, "vibrato": 0.006, "speed": 0.93,
                "warmth_boost": 1.0, "high_band": (2000, 4500),
                "voice_profile": "ultron"},
    "neutral": {"pitch_shift": 0.0, "warmth": 0.15, "reverb": 0.05,
                "metallic": False, "vibrato": 0.0, "speed": 1.0,
                "voice_profile": "neutral"},
    "crisp":   {"pitch_shift": -1.3, "warmth": 0.18, "reverb": 0.30,
                "metallic": True, "vibrato": 0.006, "speed": 1.05,
                "voice_profile": "crisp"},
    "calm":    {"pitch_shift": -1.8, "warmth": 0.1, "reverb": 0.25,
                "metallic": False, "vibrato": 0.002, "speed": 0.88,
                "voice_profile": "calm"},
}

_CURRENT_STYLE = "vision"
_CURRENT_EMOTION = "neutral"

def _cleanup_orphan_wavs(max_age_hours: float = 1.0):
    """Drop orphaned _orvima.wav files older than max_age_hours (W8 fix)."""
    import time as _time
    cutoff = _time.time() - max_age_hours * 3600
    tmp = tempfile.gettempdir()
    for name in os.listdir(tmp):
        if not name.endswith("_orvima.wav"):
            continue
        path = os.path.join(tmp, name)
        try:
            mtime = os.path.getmtime(path)
            if mtime < cutoff:
                os.unlink(path)
        except OSError:
            pass
# Voice persona catalogue — each style maps to a distinct Edge TTS voice so the
# resulting tone varies materially. Bumped to 5 personalities as requested.
_EDGE_VOICES = {
    "ultron":   "en-US-GuyNeural",       # deep male, slightly metallic
    "neutral":  "en-US-RogerNeural",     # male, balanced (newsreader)
    "vision":   "en-US-BrianNeural",      # male, warm persona (was female Ava)
    "crisp":    "en-US-SteffanNeural",   # male, clear/crisp
    "calm":     "en-US-AndrewNeural",    # male, gentle delivery
}

# The same speaker as Vision, in other languages. Heard and written down again on 26 December 2026, it was
# understood as well as a native voice in these; Gujarati and Marathi were not, so they have a voice of their own.
_VISION_ABROAD = "en-US-BrianMultilingualNeural"
_NATIVE = {
    "hi": "hi-IN-MadhurNeural", "te": "te-IN-MohanNeural", "ta": "ta-IN-ValluvarNeural", "kn": "kn-IN-GaganNeural",
    "ml": "ml-IN-MidhunNeural", "bn": "bn-IN-BashkarNeural", "mr": "mr-IN-ManoharNeural", "gu": "gu-IN-NiranjanNeural",
    "ur": "ur-IN-SalmanNeural",
}
_OWN_VOICE_FIRST = {"hi", "te", "ta", "kn", "ml", "bn"}
_SCRIPTS = (
    ("te", 0x0C00, 0x0C7F), ("ta", 0x0B80, 0x0BFF), ("kn", 0x0C80, 0x0CFF), ("ml", 0x0D00, 0x0D7F),
    ("bn", 0x0980, 0x09FF), ("gu", 0x0A80, 0x0AFF), ("ur", 0x0600, 0x06FF), ("hi", 0x0900, 0x097F),
)
# Marathi is written with the letters of Hindi. These short words are only in Marathi.
_MARATHI = {"आहे", "आहेत", "आणि", "नाही", "मी", "तुम्ही", "काय", "आहेस", "झाले", "केले"}


def language_of(text: str) -> str:
    """The language to read `text` in, told by its letters: "te", "hi" and so on, or "en"."""
    count = {code: sum(low <= ord(c) <= high for c in text) for code, low, high in _SCRIPTS}
    code = max(count, key=lambda c: count[c])
    if not count[code]:
        return "en"
    if code == "hi" and sum(w.strip("।.,?! ") in _MARATHI for w in text.split()) >= 1 and "है" not in text:
        return "mr"
    return code


def _voices_for(text: str, style: str) -> list[str]:
    """The voices to try for `text`, the best first."""
    code = language_of(text)
    if code == "en":
        return [_EDGE_VOICES.get(style, _EDGE_VOICES["vision"])]
    return [_VISION_ABROAD, _NATIVE[code]] if code in _OWN_VOICE_FIRST else [_NATIVE[code]]


# Default when a style name is not supplied.
_EDGE_VOICE = _EDGE_VOICES["vision"]


_EMOTION_TWEAKS = {
    "cheerful":  {"pitch": 1.5, "warmth": 0.35, "reverb": 0.15, "vibrato": 0.010, "speed": 1.08, "sharpness": 1.4},
    "sad":       {"pitch": -2.0, "warmth": 0.1, "reverb": 0.5, "vibrato": 0.003, "speed": 0.92, "sharpness": 0.6},
    "excited":   {"pitch": 2.0, "warmth": 0.3, "reverb": 0.25, "vibrato": 0.02, "speed": 1.15, "sharpness": 1.6},
    "friendly":  {"pitch": 0.5, "warmth": 0.4, "reverb": 0.18, "vibrato": 0.005, "speed": 1.0, "sharpness": 1.0},
    "angry":     {"pitch": -0.5, "warmth": -0.1, "reverb": 0.1, "vibrato": 0.025, "speed": 1.15, "sharpness": 1.6},
    "hopeful":   {"pitch": 1.0, "warmth": 0.4, "reverb": 0.3, "vibrato": 0.007, "speed": 1.0, "sharpness": 1.1},
    "calm":      {"pitch": -1.5, "warmth": 0.3, "reverb": 0.45, "vibrato": 0.002, "speed": 0.90, "sharpness": 0.8},
    "whispering":{"pitch": -2.0, "warmth": 0.3, "reverb": 0.55, "vibrato": 0.003, "speed": 0.85, "sharpness": 0.6},
}


def _voice_params(style: str, emotion: str | None) -> dict:
    """The style's settings with the emotion laid over them."""
    params = dict(_STYLES.get(style, _STYLES["vision"]))
    # emotion overlays scale the base params
    tweak = _EMOTION_TWEAKS.get(emotion or "", {})
    if tweak:
        params["pitch_shift"] = params.get("pitch_shift", 0.0) + tweak.get("pitch", 0.0)
        params["warmth"] = max(0.0, params.get("warmth", 0.0) + tweak.get("warmth", 0.0))
        params["reverb"] = min(0.7, params.get("reverb", 0.0) + tweak.get("reverb", 0.0))
        params["vibrato"] = params.get("vibrato", 0.0) + tweak.get("vibrato", 0.0)
        params["speed"] = params.get("speed", 1.0) * tweak.get("speed", 1.0)
        # sharpness affects metallic boost
        original_metallic = params.get("metallic", False)
        metallic_boost = tweak.get("sharpness", 1.0)
        params["metallic"] = metallic_boost > 1.1 or original_metallic
        params["_metallic_gain"] = metallic_boost
    return params


def _pitch_factor(params: dict) -> float:
    return 2 ** (params["pitch_shift"] / 12.0) if _SCIPY_AVAILABLE else 1.0


def _speaking_rate(params: dict) -> str:
    """The rate to ask the speech service for.

    Lowering the pitch also stretches the words. Asking for them that much
    faster brings the result back to the wanted speed, with nothing cut off.
    """
    return f"{round((params['speed'] / _pitch_factor(params) - 1) * 100):+d}%"


def _modulate(audio: np.ndarray, sr: int, style: str, emotion: str | None = None) -> np.ndarray:
    """Apply Orvima-style modulation (deeper + sharper + humane) to raw audio."""
    params = _voice_params(style, emotion)

    if audio is None or (hasattr(audio, "size") and audio.size == 0):
        return np.asarray(audio, dtype=np.float32).reshape(-1) if audio is not None else np.zeros(0, dtype=np.float32)
    out = audio.copy()

    # Pitch shift via resampling. The length changes with it: see _speaking_rate.
    if params["pitch_shift"] != 0 and _SCIPY_AVAILABLE:
        ratio = Fraction(1 / _pitch_factor(params)).limit_denominator(100)
        out = signal.resample_poly(out, ratio.numerator, ratio.denominator)

    # Warmth: boost 250-500 Hz low-mids ("more humane", away from the
    # metallic high-band). Applied with a gentle bandpass approach.
    warmth = params.get("warmth", 0.0)
    if warmth > 0 and _SCIPY_AVAILABLE:
        nyq = sr / 2.0
        w_low = 220 / nyq
        w_high = 500 / nyq
        if w_high < 1.0 and w_low > 0:
            b, a = signal.butter(2, [w_low, w_high], btype="band")
            filtered_w = signal.filtfilt(b, a, out)
            out = out + warmth * (1.0 - warmth * 0.5) * filtered_w

    # Metallic EQ: boost 2-4kHz (moderate, doesn't turn metallic in a tinny way)
    if params["metallic"] and _SCIPY_AVAILABLE:
        nyq = sr / 2.0
        low = 2000 / nyq
        high = 4000 / nyq
        if high < 1.0:
            b, a = signal.butter(2, [low, high], btype="band")
            filtered = signal.filtfilt(b, a, out)
            gain = params.get("_metallic_gain", 1.0)
            out = out + 0.22 * gain * filtered

    # Vibrato (subtle pitch wobble, humanises the tone).
    vibrato = params.get("vibrato", 0.0)
    if vibrato > 0 and _SCIPY_AVAILABLE:
        t = np.arange(len(out)) / sr
        hz = 5.0
        # light amplitude tremolo
        out = out * (1.0 + 0.02 * vibrato * np.sin(2 * np.pi * hz * t))

    # Reverb (simple delay-based, slightly longer than before).
    if params["reverb"] > 0:
        delay_samples = int(sr * 0.05)
        if delay_samples < len(out):
            reverb = np.zeros_like(out)
            reverb[delay_samples:] = out[:-delay_samples] * params["reverb"]
            # feedback tail, one delay's worth at a time
            for i in range(delay_samples, len(out), delay_samples):
                part = reverb[i:i + delay_samples]
                part += reverb[i - delay_samples:i][:len(part)] * 0.4
            out = out + reverb * 0.35

    # Normalize
    if out.size == 0:
        return out.astype(np.float32)
    peak = float(np.max(np.abs(out)))
    if peak > 0:
        out = out / peak * 0.9

    return out.astype(np.float32)


async def _edge_tts_generate(text: str, voice: str, rate: str = "+0%",
                             pitch: str = "+0Hz", emotion: str | None = None) -> bytes:
    """Generate speech using Edge TTS, from plain text.

    The free service takes no emotion of its own; _modulate adds it.
    """
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    audio_data = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_data += chunk["data"]
    return audio_data


def _threaded_if_running_loop(func):
    """Run a (blocking) function in a worker thread when an event loop is active.

    The MCP runtime drives synchronous tools inside its async event loop.
    Heavy or blocking work such as TTS, audio playback, recording, or STT
    must not stall that loop, so offload the whole call to a fresh thread.
    Outside an event loop the function runs in place, preserving the normal,
    testable call path.
    """

    # wraps() keeps the parameters: without it the MCP tool had none to fill in.
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return func(*args, **kwargs)

        box: dict = {}

        def _worker() -> None:
            try:
                box["result"] = func(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - re-raised below
                box["error"] = exc

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        thread.join()
        if "error" in box:
            raise box["error"]
        return box["result"]

    return wrapper


def _generate_audio_bytes(text: str, voice: str, rate: str, emotion: str | None = None) -> bytes:
    """Run Edge TTS to completion, even when called inside a running event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_edge_tts_generate(text, voice, rate, emotion=emotion))

    result: dict = {}

    def _worker() -> None:
        try:
            result["value"] = asyncio.run(_edge_tts_generate(text, voice, rate, emotion=emotion))
        except Exception as exc:  # noqa: BLE001
            result["error"] = exc

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join()
    if "error" in result:
        raise result["error"]
    return result["value"]


#: How long the sound of a sentence is kept, to say it again at once.
KEEP_SAID_SECONDS = 3600
#: Counts the calls to `hush`. Words prepared before the last one are not spoken.
_hushed = 0
_playing = False
_speaker = threading.Lock()


def _play(sound, rate: int, hushed: int) -> None:
    global _playing
    with _speaker:
        if hushed != _hushed:
            return
        sd.play(sound, rate)
        _playing = True
    try:
        sd.wait()
    finally:
        _playing = False


def hush() -> None:
    """Stop speaking now, and do not speak what is still being prepared."""
    global _hushed
    with _speaker:
        _hushed += 1
        if _playing:
            sd.stop()


def voice_say(text: str, style: str | None = None, play: bool = True,
              emotion: str | None = None) -> dict:
    """Speak text using Orvima's voice.

    style: one of vision (the default) / ultron / crisp / calm / neutral
    play: if True, plays audio through speakers
    emotion: cheerful, sad, excited, friendly, angry, hopeful, calm,
             whispering, or neutral. Default: the one set by voice_set_emotion.
    Returns {"ok": True, "audio_path": ...} or error.
    """
    if not _EDGE_AVAILABLE:
        return {"ok": False, "error": "edge-tts not installed: pip install edge-tts"}
    if not _AUDIO_AVAILABLE:
        return {"ok": False, "error": "soundfile/sounddevice not installed"}
    if not isinstance(text, str) or not text.strip():
        return {"ok": False, "error": "text must be a non-empty string"}

    if style is None:
        style = _CURRENT_STYLE
    if style not in _STYLES:
        return {"ok": False, "error": f"unknown style {style!r}; choose from {list(_STYLES)}"}
    if emotion is None:
        emotion = _CURRENT_EMOTION
    if emotion not in _EMOTIONS:
        return {"ok": False, "error": f"unknown emotion {emotion!r}; choose from {_EMOTIONS}"}
    rate = _speaking_rate(_voice_params(style, emotion))

    _cleanup_orphan_wavs()
    hushed = _hushed

    try:
        audio_bytes = b""
        trouble: Exception | None = None
        for voice_engine in _voices_for(text, style):
            # The same words sound the same, so what was said lately is not asked for again.
            kept = cache.name("said", text, voice_engine, rate)
            audio_bytes = cache.get(kept)
            if audio_bytes:
                break
            try:
                audio_bytes = _generate_audio_bytes(text, voice_engine, rate, emotion=emotion)
            except Exception as exc:  # noqa: BLE001 - the next voice may know the language
                trouble = exc
                continue
            if audio_bytes:
                cache.put(kept, audio_bytes, KEEP_SAID_SECONDS)
                break
        if not audio_bytes:
            raise trouble or RuntimeError("the voice service sent no sound")
        # Save to temp file and read back as numpy
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            f.write(audio_bytes)
            tmp_path = f.name

        # Read audio
        data, sr = sf.read(tmp_path)
        if data.ndim > 1:
            data = data.mean(axis=1)

        # Modulate
        modulated = _modulate(data, sr, style, emotion=emotion)

        # Save modulated audio
        out_path = tmp_path.replace(".mp3", "_orvima.wav")
        sf.write(out_path, modulated, sr)

        # Play
        if play:
            _play(modulated, sr, hushed)

        # Cleanup the intermediate MP3 regardless of whether we played.
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

        return {"ok": True, "audio_path": out_path, "style": style, "emotion": emotion, "text": text}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def voice_listen(duration: float = 5.0, language: str = "") -> dict:
    """Listen to the microphone for `duration` seconds and write down what was said.

    Runs on this computer (faster-whisper). `language` is a code such as "en" or
    "hi"; leave it empty to have it recognised.
    """
    if not isinstance(duration, (int, float)) or not 0 < duration <= 300:
        return {"ok": False, "error": "duration must be between 0 and 300 seconds"}
    from .voice_call import voice_call_listen  # noqa: PLC0415 - it imports this module too

    heard = voice_call_listen(duration=duration, language=language)
    if not heard.get("ok"):
        return heard
    return {"ok": True, "text": heard["transcript"], "language": heard.get("language", ""), "silent": heard["silent"]}


def voice_set_style(style: str) -> dict:
    """Set the voice style for later voice_say calls: vision, ultron, neutral, crisp or calm."""
    global _CURRENT_STYLE
    if style not in _STYLES:
        return {"ok": False, "error": f"unknown style {style!r}; choose from {list(_STYLES)}"}
    _CURRENT_STYLE = style
    return {"ok": True, "style": style}


def voice_list_styles() -> dict:
    """List available voice styles."""
    return {"ok": True, "styles": list(_STYLES.keys()), "current": _CURRENT_STYLE}


def voice_set_emotion(emotion: str) -> dict:
    """Set the current emotion used by subsequent voice_say calls."""
    global _CURRENT_EMOTION
    if emotion not in _EMOTIONS:
        return {"ok": False, "error": f"unknown emotion {emotion!r}; choose from {_EMOTIONS}"}
    _CURRENT_EMOTION = emotion
    return {"ok": True, "emotion": emotion}


def voice_list_emotions() -> dict:
    """List the emotions voice_say can take on."""
    return {"ok": True, "emotions": list(_EMOTIONS), "current": _CURRENT_EMOTION}


def new_sound_file(path: str) -> str:
    """Why sound may not be saved there, or "". An AI picks the name, and nobody was asked about replacing a file."""
    where = os.path.abspath(path)
    return f"{where} is already there, so nothing was saved. Choose another name." if os.path.exists(where) else ""


def voice_sample(text: str, out_path: str, style: str = "vision",
                emotion: str | None = None, play: bool = False) -> dict:
    """Save `text` spoken in a style and emotion as a WAV file at `out_path`."""
    if refused := new_sound_file(out_path):
        return {"ok": False, "error": refused}
    result = voice_say(text, style=style, play=play, emotion=emotion)
    if not result.get("ok"):
        return result
    out_path = os.path.abspath(out_path)
    try:
        import shutil as _shutil
        _shutil.copy2(result["audio_path"], out_path)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"could not write {out_path}: {exc}"}
    return {"ok": True, "audio_path": out_path, "style": style,
            "emotion": emotion, "text": text}


voice_say = _threaded_if_running_loop(voice_say)
voice_listen = _threaded_if_running_loop(voice_listen)

VOICE_TOOLS = (
    voice_say,
    voice_listen,
    voice_set_style,
    voice_list_styles,
    voice_set_emotion,
    voice_list_emotions,
    voice_sample,
)
