"""Hearing and speaking for Orvima Chat, inside the Orvima server itself.

Orvima Chat used to need a second program for its Call mode, which was never
part of Orvima. This answers the same requests on this computer: Whisper hears,
the user's AI model answers, and Orvima's own voice speaks. A separate worker,
for example on a PC with a graphics card, is still used when one is running.

The app here is never put on a port. The server calls it directly.
"""

from __future__ import annotations

import io
import json
import os
import re
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

#: Sound older than this has been heard. The chat page keeps no copy of it.
KEEP_SECONDS = 3600
_FOLDER = Path(tempfile.gettempdir()) / "orvima-voice"

MISSING = 'voice is not installed on the Orvima computer. Run: pip install "orvima[voice]"'


def _hear(raw: bytes, language: str) -> tuple[str, float]:
    from . import voice_call  # noqa: PLC0415

    if not voice_call._WHISPER_AVAILABLE:
        raise HTTPException(status_code=503, detail=MISSING)
    from faster_whisper.audio import decode_audio  # noqa: PLC0415

    started = time.perf_counter()
    try:
        audio = decode_audio(io.BytesIO(raw), sampling_rate=16000)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"this is not a sound file Orvima can read: {exc}") from exc
    try:
        heard = voice_call._heard(audio, language if language != "auto" else "")
    except voice_call.NotHeardYet as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return heard["transcript"], (time.perf_counter() - started) * 1000


def _speak(text: str) -> tuple[str, float]:
    from . import voice  # noqa: PLC0415

    started = time.perf_counter()
    said = voice.voice_say(text, play=False)
    if not said.get("ok"):
        raise HTTPException(status_code=503, detail=said.get("error", MISSING))
    _FOLDER.mkdir(exist_ok=True)
    for old in _FOLDER.glob("*.wav"):
        if time.time() - old.stat().st_mtime > KEEP_SECONDS:
            old.unlink(missing_ok=True)
    kept = _FOLDER / f"{os.urandom(16).hex()}.wav"
    Path(said["audio_path"]).replace(kept)
    return f"/artifacts/{kept.name}", (time.perf_counter() - started) * 1000


def _turns(history: str) -> list[dict]:
    try:
        rows = json.loads(history or "[]")
    except ValueError:
        return []
    return [
        {"role": "user" if r.get("role") == "user" else "assistant", "text": str(r.get("content") or r["text"])}
        for r in rows
        if isinstance(r, dict) and (r.get("content") or r.get("text"))
    ]


def turn(raw: bytes, *, language: str = "auto", history: str = "[]", provider: str = "auto", api_key: str = "",
         saved_keys: bool = False, heard: tuple[str, float] | None = None) -> Iterator[str]:
    """One turn of a call, a line of JSON for each thing as it happens.

    Speaking starts with the first sentence, while the AI still writes the next. `heard` is what was said and how long
    that took, when somebody has listened already.
    """
    from . import talk  # noqa: PLC0415
    from .voice_call import _answer_bits  # noqa: PLC0415

    def line(**event) -> str:
        return json.dumps(event) + "\n"

    try:
        text, stt_ms = heard or _hear(raw, language)
        if not text:
            yield line(type="text", transcript="", reply="", stt_ms=round(stt_ms, 1), llm_ms=0.0)
            yield line(type="done", tts_ms=0.0)
            return
        started = time.perf_counter()
        parts = _answer_bits(
            [*_turns(history), {"role": "user", "text": text}],
            provider=provider, api_key=api_key, saved_keys=saved_keys,
        )
        index, tts_ms = 0, 0.0
        for kind, what in talk.spoken(parts, _speak):
            if kind == "text":
                llm_ms = (time.perf_counter() - started) * 1000
                yield line(type="text", transcript=text, reply=what, stt_ms=round(stt_ms, 1), llm_ms=round(llm_ms, 1))
            elif what:
                tts_ms += what[1]
                yield line(type="audio", index=index, audio_url=what[0], tts_ms=round(what[1], 1))
                index += 1
        yield line(type="done", tts_ms=round(tts_ms, 1))
    except HTTPException as exc:
        yield line(type="error", detail=exc.detail)
    except Exception as exc:  # noqa: BLE001 - the page shows the reason
        yield line(type="error", detail=str(exc)[:300])


def warm() -> None:
    """Get ready for a call while the person is still saying hello."""
    from . import planner, voice_call  # noqa: PLC0415

    if voice_call._WHISPER_AVAILABLE:
        voice_call._get_whisper_model()
    planner.resolve_chat_backend()


def make_app() -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.post("/voice/transcribe")
    def transcribe(file: UploadFile = File(...), language: str = Form("auto")) -> dict:  # noqa: B008
        text, took = _hear(file.file.read(), language)
        return {"ok": True, "text": text, "latency_ms": round(took, 1)}

    @app.post("/voice/speak")
    def speak(text: str = Form(...)) -> dict:
        url, took = _speak(text)
        return {"ok": True, "audio_url": url, "tts_ms": round(took, 1)}

    @app.post("/voice/converse/stream")
    def converse(
        file: UploadFile = File(...),  # noqa: B008
        language: str = Form("auto"),
        history: str = Form("[]"),
        provider: str = Form("auto"),
        api_key: str = Form(""),
        saved_keys: str = Form(""),
    ) -> StreamingResponse:
        return StreamingResponse(
            turn(file.file.read(), language=language, history=history, provider=provider, api_key=api_key,
                 saved_keys=bool(saved_keys)),
            media_type="application/x-ndjson",
        )

    @app.get("/artifacts/{name}")
    def artifact(name: str) -> FileResponse:
        if not re.fullmatch(r"[0-9a-f]{32}\.wav", name) or not (_FOLDER / name).is_file():
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(_FOLDER / name, media_type="audio/wav")

    return app
