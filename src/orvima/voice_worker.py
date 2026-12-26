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
    heard = voice_call._heard(audio, language if language != "auto" else "")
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


def make_app() -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.post("/voice/transcribe")
    def transcribe(file: UploadFile = File(...), language: str = Form("en")) -> dict:  # noqa: B008
        text, took = _hear(file.file.read(), language)
        return {"ok": True, "text": text, "latency_ms": round(took, 1)}

    @app.post("/voice/speak")
    def speak(text: str = Form(...)) -> dict:
        url, took = _speak(text)
        return {"ok": True, "audio_url": url, "tts_ms": round(took, 1)}

    @app.post("/voice/converse/stream")
    def converse(
        file: UploadFile = File(...),  # noqa: B008
        language: str = Form("en"),
        history: str = Form("[]"),
        provider: str = Form("auto"),
        api_key: str = Form(""),
        saved_keys: str = Form(""),
    ) -> StreamingResponse:
        raw = file.file.read()

        def events():
            from .voice_call import _answer  # noqa: PLC0415

            def line(**event) -> str:
                return json.dumps(event) + "\n"

            try:
                text, stt_ms = _hear(raw, language)
                if not text:
                    yield line(type="text", transcript="", reply="", stt_ms=round(stt_ms, 1), llm_ms=0.0)
                    yield line(type="done", tts_ms=0.0)
                    return
                started = time.perf_counter()
                reply = _answer(
                    [*_turns(history), {"role": "user", "text": text}],
                    provider=provider, api_key=api_key, saved_keys=bool(saved_keys),
                )
                llm_ms = (time.perf_counter() - started) * 1000
                yield line(
                    type="text", transcript=text, reply=reply, stt_ms=round(stt_ms, 1), llm_ms=round(llm_ms, 1)
                )
                url, tts_ms = _speak(reply)
                yield line(type="audio", index=0, audio_url=url, tts_ms=round(tts_ms, 1))
                yield line(type="done", tts_ms=round(tts_ms, 1))
            except HTTPException as exc:
                yield line(type="error", detail=exc.detail)
            except Exception as exc:  # noqa: BLE001 - the page shows the reason
                yield line(type="error", detail=str(exc)[:300])

        return StreamingResponse(events(), media_type="application/x-ndjson")

    @app.get("/artifacts/{name}")
    def artifact(name: str) -> FileResponse:
        if not re.fullmatch(r"[0-9a-f]{32}\.wav", name) or not (_FOLDER / name).is_file():
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(_FOLDER / name, media_type="audio/wav")

    return app
