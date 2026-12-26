"""Voice, Media, Users, and Chat FastAPI routes."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from starlette.concurrency import iterate_in_threadpool

from . import cache, doing
from .api_access import is_owner
from .api_schemas import (
    ChatV1Request,
    CreateKeyRequest,
    MediaGenerateRequest,
    UserLoginRequest,
    UserRegisterRequest,
    _refuse_custom_target,
    _require_token,
)
from .errors import ai_trouble

log = logging.getLogger(__name__)

#: Stands for the worker inside this server; nothing listens there.
OWN_WORKER = "http://orvima.internal"

NO_AI = (
    "No AI is set up yet. Add a free key in Settings, run `orvima keys add gemini` on the Orvima computer, "
    "or start Ollama."
)


#: How long to remember that no voice worker runs beside this server. Each look takes a fifth of a second.
WORKER_SECONDS = 10.0
_no_worker_until: dict[int, float] = {}


def _worker_is_up(port: int = 8766) -> bool:
    import socket  # noqa: PLC0415

    if _no_worker_until.get(port, 0.0) > time.monotonic():
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        _no_worker_until[port] = time.monotonic() + WORKER_SECONDS
        return False


#: The questions Orvima Chat offers on an empty page. Everybody who presses one asks the same thing and nothing in it
#: is personal, so its answer is kept and shared. No other question ever is.
STARTERS = (
    "Plan a simple Indian dinner for six people with no nuts. List the dishes and how much of each to make.",
    "Build a 25 minute timer with start, pause and reset, as one self-contained HTML file inside a ```html code block. "
    "Keep it short.",
    "Write a short, kind message asking a client to pay an invoice that is two weeks late. Leave blanks for the names "
    "and the amount.",
)
STARTER_SECONDS = 6 * 3600


def _starter_key(body: ChatV1Request, *which: str) -> str:
    """Where the answer to a question from the empty page is kept. Empty for every other question."""
    alone = not body.messages or [m.get("content", "").strip() for m in body.messages] == [body.prompt.strip()]
    default = ChatV1Request.model_fields["system"].default
    if body.prompt.strip() not in STARTERS or not alone or body.system != default:
        return ""
    return cache.name("starter", body.prompt.strip(), body.max_tokens, body.temperature, *which)


def _maker(body: ChatV1Request) -> str:
    """The answer to "who made you?", when it is Orvima that is asked and not an assistant built on it."""
    from . import about  # noqa: PLC0415

    return about.answer(body.prompt) if body.system == ChatV1Request.model_fields["system"].default else ""


def _whole(reply: str) -> bool:
    """Whether this answer is good enough to give to the next person too."""
    return len(reply) > 250 and reply.count("```") % 2 == 0


def _why(answer: Any) -> str:
    """The reason inside a worker's error, without the JSON around it."""
    try:
        return str(answer.json()["detail"])
    except (ValueError, KeyError, TypeError):
        return str(answer.text)[:300]


def _own_worker_extras(request: Request, worker: str, provider: str, api_key: str) -> dict[str, str]:
    """Which AI may answer. Only for the worker inside this server: a key goes nowhere else."""
    if worker != OWN_WORKER:
        return {}
    return {
        "provider": provider,
        "api_key": api_key or request.headers.get("X-Provider-Key", "").strip(),
        "saved_keys": "yes" if is_owner(request) else "",
    }


def _saved_keys_pool(request: Request, provider: str, provider_key: str) -> Any:
    """The owner's saved free AI keys, for the owner's own chat when nothing else is set up."""
    if provider_key or not is_owner(request) or (provider or "auto").strip().lower() not in ("auto", "bhaasm", "pool"):
        return None
    from .pool import pool_for_talk  # noqa: PLC0415

    return pool_for_talk()


def _talk(pool: Any, proto: str, base: str, key: str, model: str, body: ChatV1Request, msgs: list) -> Iterator[str]:
    """The answer as it is written, from the saved free keys or from the one AI that was named."""
    from . import talk  # noqa: PLC0415

    if pool is not None:
        return talk.without_thoughts(talk.from_pool(pool, msgs))
    return talk.without_thoughts(talk.pieces(
        proto, base, key, model, msgs, max_tokens=body.max_tokens,
        temperature=None if proto == "anthropic" else body.temperature,
    ))


def _ask_pool(pool: Any, msgs: list[dict[str, str]]) -> str:
    system = "\n".join(m["content"] for m in msgs if m["role"] == "system") or "You are Orvima, a helpful assistant."
    talk = [m for m in msgs if m["role"] != "system"]
    if len(talk) == 1:
        return str(pool.ask(system, talk[0]["content"])).strip()
    said = "\n\n".join(f"{'User' if m['role'] == 'user' else 'You'}: {m['content']}" for m in talk)
    return str(pool.ask(system, f"The conversation so far:\n\n{said}\n\nWrite your next reply, and only that.")).strip()


def _with_links(out: dict) -> dict:
    """Add where the page can fetch what was made. A path on this computer is no use to a browser."""
    folder = Path.home() / ".orvima" / "media"
    for link, field in (("url", "file"), ("preview_url", "preview_image"), ("model_url", "model")):
        path = Path(str(out.get(field) or ""))
        if path.parent == folder:
            out.setdefault(link, f"/api/media/files/{path.name}")
    return out


def register_voice_and_chat_routes(app: FastAPI) -> None:
    """Register voice, media, users, and chat routes."""
    @app.get("/api/media/capabilities")
    def get_media_capabilities(request: Request, worker_url: str = "") -> dict:
        _refuse_custom_target(request, worker_url)
        from .media import media_capabilities  # noqa: PLC0415

        return media_capabilities(worker_url=worker_url)

    @app.post("/api/media/generate", dependencies=[Depends(_require_token)])
    def generate_media_endpoint(request: Request, body: MediaGenerateRequest) -> dict:
        _refuse_custom_target(request, body.worker_url, str((body.caller_capabilities or {}).get("worker_url") or ""))
        from .media import media_generate, model_from_words  # noqa: PLC0415

        kind = "3d" if body.kind in ("cad", "forma") else body.kind
        making = {"image": "Making your picture", "video": "Making your clip", "3d": "Making your 3D model"}
        with doing.job(making.get(kind, "Making it")):
            out = media_generate(
                kind,
                body.prompt,
                forma_code=body.forma_code,
                worker_url=body.worker_url,
                caller_capabilities=body.caller_capabilities,
                prefer=body.prefer,
                owner_here=is_owner(request),
            )
            # Whoever calls this over the web is not an AI that could write the model, so Orvima's own does.
            cannot = out.get("reason") in ("needs_forma_code", "no_capable_backend")
            if cannot and kind in ("3d", "image", "video") and not body.forma_code:
                instead = "" if kind == "3d" else str(out.get("error") or "this computer has no picture engine")
                pool = _saved_keys_pool(request, body.provider, request.headers.get("X-Provider-Key", "").strip())
                out = model_from_words(
                    kind, body.prompt, lambda *asked: _ask_for_code(request, body, pool, *asked),
                    sees=pool is not None and any(slot.sees for slot in pool.slots),
                )
                if instead and out.get("ok"):
                    out["note"] = instead
        return _with_links(out)

    @app.get("/api/media/files/{name}")
    def media_file(request: Request, name: str) -> Response:
        """Something Orvima made, for the owner's chat to show."""
        if not is_owner(request):
            raise HTTPException(status_code=403, detail="Only the owner can open what Orvima made.")
        path = Path.home() / ".orvima" / "media" / name
        if not re.fullmatch(r"[0-9a-f]{10}\.(png|mp4|glb)", name) or not path.is_file():
            raise HTTPException(status_code=404, detail="That file is no longer on this computer.")
        kinds = {".png": "image/png", ".mp4": "video/mp4", ".glb": "model/gltf-binary"}
        return FileResponse(path, media_type=kinds[path.suffix], headers={"Cache-Control": "private, max-age=3600"})

    def _ask_for_code(
        request: Request, body: MediaGenerateRequest, pool: Any, system: str, user: str, picture: str
    ) -> str:
        """The saved free keys first: writing a 3D model is too hard for most models small enough to run here."""
        if pool is not None:
            from .pool import NoModelError  # noqa: PLC0415

            try:
                return str(pool.call(
                    lambda slot: slot.planner(plain=True).reply(system, user, picture or None), picture=bool(picture)
                )[0])
            except NoModelError:
                if picture:
                    raise
        chat = ChatV1Request(
            prompt=user, system=system, provider=body.provider, model=body.model, max_tokens=4000, temperature=0.3,
        )
        return str(_execute_chat(request, chat)["reply"])

    def _voice_client(request: Request, timeout: float, *, listening: bool = True) -> tuple[Any, str]:
        """An HTTP client for the voice worker, and its address.

        A worker that is configured or already running is used. Otherwise the
        one inside this server answers, without going over the network. That one
        works this computer hard, so it hears nobody but the owner.
        """
        import httpx  # noqa: PLC0415

        configured = os.environ.get("ORVIMA_MEDIA_WORKER_URL", "").strip().rstrip("/")
        if configured or _worker_is_up():
            return httpx.AsyncClient(timeout=timeout), configured or "http://127.0.0.1:8766"
        if listening and not is_owner(request):
            raise HTTPException(status_code=403, detail="Voice on this computer needs the owner's token.")
        if not hasattr(app.state, "voice_worker"):
            from .voice_worker import make_app  # noqa: PLC0415

            app.state.voice_worker = make_app()
        return httpx.AsyncClient(timeout=timeout, transport=httpx.ASGITransport(app=app.state.voice_worker)), OWN_WORKER

    @app.post("/api/voice/warm", dependencies=[Depends(_require_token)])
    def voice_warm(request: Request) -> dict:
        """A call is starting: load what hears, so the first answer is as quick as the second."""
        if not is_owner(request) or os.environ.get("ORVIMA_MEDIA_WORKER_URL", "").strip() or _worker_is_up():
            return {"ok": True, "warm": False}
        import threading  # noqa: PLC0415

        from .voice_worker import warm  # noqa: PLC0415

        def go() -> None:
            try:
                warm()
            except Exception:  # noqa: BLE001 - the call itself says what is wrong
                log.info("could not get ready for a call", exc_info=True)

        threading.Thread(target=go, daemon=True).start()
        return {"ok": True, "warm": True}

    @app.post("/api/voice/transcribe", dependencies=[Depends(_require_token)])
    async def voice_transcribe_proxy(
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
        language: str = Form("auto"),
    ) -> dict:

        http, worker = _voice_client(request, 120.0)
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="empty audio upload")
        try:
            async with http as client:
                resp = await client.post(
                    f"{worker}/voice/transcribe",
                    files={"file": (file.filename or "audio.webm", raw, file.content_type or "audio/webm")},
                    data={"language": language},
                )
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=_why(resp))
            return resp.json()
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"voice worker unavailable at {worker}: {exc}") from exc

    @app.post("/api/voice/speak", dependencies=[Depends(_require_token)])
    async def voice_speak(request: Request, text: str = Form(...)) -> Response:
        """These words in Orvima's voice, as one sound. The linked phone speaks with it."""
        words = text.strip()
        if not words or len(words) > 600:
            raise HTTPException(status_code=422, detail="send between 1 and 600 letters at a time")
        http, worker = _voice_client(request, 30.0)
        try:
            async with http as client:
                made = await client.post(f"{worker}/voice/speak", data={"text": words})
                if made.status_code >= 400:
                    raise HTTPException(status_code=made.status_code, detail=_why(made))
                sound = await client.get(f"{worker}{made.json()['audio_url']}")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"voice worker unavailable at {worker}: {exc}") from exc
        if sound.status_code >= 400:
            raise HTTPException(status_code=502, detail="the sound could not be read")
        return Response(content=sound.content, media_type="audio/wav")

    @app.post("/api/voice/converse/stream", dependencies=[Depends(_require_token)])
    async def voice_converse_stream_proxy(
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
        language: str = Form("auto"),
        speaker_profile: str = Form("orvima_core"),
        history: str = Form("[]"),
        mode: str = Form("chat"),
        peer_id: str = Form("local:desktop"),
        provider: str = Form("auto"),
        api_key: str = Form(""),
        transcript: str = Form(""),
    ) -> StreamingResponse:
        import io  # noqa: PLC0415


        http, worker = _voice_client(request, 120.0)
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="empty audio upload")

        fname = file.filename or "audio.webm"
        ctype = file.content_type or "audio/webm"
        bhaasm_url = os.environ.get("ORVIMA_VOICE_LLM_URL") or ""

        async def _stream_ndjson():
            # Route Device mode (or spoken device commands) through voice_converse_proxy and emit NDJSON events
            if mode == "agent":
                res_dict = await voice_converse_proxy(
                    request=request,
                    file=UploadFile(filename=fname, file=io.BytesIO(raw)),
                    language=language,
                    speaker_profile=speaker_profile,
                    history=history,
                    mode=mode,
                    peer_id=peer_id,
                    provider=provider,
                    api_key=api_key,
                )
                yield json.dumps(
                    {
                        "type": "text",
                        "transcript": res_dict.get("transcript", ""),
                        "reply": res_dict.get("reply", ""),
                        "device_action": res_dict.get("device_action", False),
                        "stt_ms": res_dict.get("stt_ms", 0.0),
                        "llm_ms": res_dict.get("llm_ms", 0.0),
                    }
                ) + "\n"
                if res_dict.get("audio_url"):
                    yield json.dumps(
                        {
                            "type": "audio",
                            "index": 0,
                            "audio_url": res_dict["audio_url"],
                            "tts_ms": res_dict.get("tts_ms", 0.0),
                        }
                    ) + "\n"
                yield json.dumps({"type": "done", "tts_ms": res_dict.get("tts_ms", 0.0)}) + "\n"
                return

            async with http as client:
                # If Chat mode has a spoken device command or PDF request, delegate cleanly
                # The page may have had it read already, while the person was still pausing.
                stt_probe = None if transcript.strip() else await client.post(
                    f"{worker}/voice/transcribe",
                    files={"file": (fname, raw, ctype)},
                    data={"language": language},
                )
                if stt_probe is None or stt_probe.status_code < 400:
                    heard = stt_probe.json() if stt_probe else {"text": transcript[:4000], "latency_ms": 0.0}
                    probe_txt = (heard.get("text") or "").strip()
                    request.state.heard = heard
                    import re  # noqa: PLC0415

                    from .instant_grammar import match_instant_command  # noqa: PLC0415

                    if match_instant_command(probe_txt, peer_id=peer_id) is not None or re.search(
                        r"\b(pdf|flow\s*diagram|flowchart|study\s*guide|study\s*material)\b",
                        probe_txt,
                        re.I,
                    ):
                        res_dict = await voice_converse_proxy(
                            request=request,
                            file=UploadFile(filename=fname, file=io.BytesIO(raw)),
                            language=language,
                            speaker_profile=speaker_profile,
                            history=history,
                            mode=mode,
                            peer_id=peer_id,
                            provider=provider,
                            api_key=api_key,
                        )
                        yield json.dumps(
                            {
                                "type": "text",
                                "transcript": res_dict.get("transcript", ""),
                                "reply": res_dict.get("reply", ""),
                                "artifact_url": res_dict.get("artifact_url"),
                                "artifact_html_url": res_dict.get("artifact_html_url"),
                                "artifact_html": res_dict.get("artifact_html"),
                                "artifact_title": res_dict.get("artifact_title"),
                                "device_action": res_dict.get("device_action", False),
                                "stt_ms": res_dict.get("stt_ms", 0.0),
                                "llm_ms": res_dict.get("llm_ms", 0.0),
                            }
                        ) + "\n"
                        if res_dict.get("audio_url"):
                            yield json.dumps(
                                {
                                    "type": "audio",
                                    "index": 0,
                                    "audio_url": res_dict["audio_url"],
                                    "tts_ms": res_dict.get("tts_ms", 0.0),
                                }
                            ) + "\n"
                        yield json.dumps({"type": "done", "tts_ms": res_dict.get("tts_ms", 0.0)}) + "\n"
                        return

                if worker == OWN_WORKER:
                    # Asked directly: through the client, nothing would arrive before everything was ready.
                    from .voice_worker import turn  # noqa: PLC0415

                    if stt_probe is not None and stt_probe.status_code >= 400:
                        yield json.dumps({"type": "error", "detail": _why(stt_probe)}) + "\n"
                        return
                    own = _own_worker_extras(request, worker, provider, api_key)
                    async for line in iterate_in_threadpool(turn(
                        b"", history=history, provider=own["provider"], api_key=own["api_key"],
                        saved_keys=bool(own["saved_keys"]), heard=(probe_txt, float(heard.get("latency_ms") or 0.0)),
                    )):
                        yield line.replace('"/artifacts/', '"/api/voice/artifacts/')
                    return

                async with client.stream(
                    "POST",
                    f"{worker}/voice/converse/stream",
                    files={"file": (fname, raw, ctype)},
                    data={
                        "language": language,
                        "bhaasm_url": bhaasm_url,
                        "speaker_profile": speaker_profile,
                        "history": history,
                        **_own_worker_extras(request, worker, provider, api_key),
                    },
                ) as resp:
                    if resp.status_code >= 400:
                        await resp.aread()
                        yield json.dumps({"type": "error", "detail": _why(resp)}) + "\n"
                        return
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            obj = json.loads(line)
                            for key in ("audio_url", "artifact_url", "artifact_html_url"):
                                val = obj.get(key)
                                if isinstance(val, str) and val.startswith("/artifacts/"):
                                    obj[key] = f"/api/voice/artifacts/{val.split('/artifacts/', 1)[1]}"
                            yield json.dumps(obj) + "\n"
                        except Exception:
                            yield line + "\n"

        async def _told():
            """The answer has already begun, so a failure has to be said inside it."""
            try:
                async for row in _stream_ndjson():
                    yield row
            except HTTPException as exc:
                yield json.dumps({"type": "error", "detail": str(exc.detail)}) + "\n"
            except Exception as exc:  # noqa: BLE001 - the page shows the reason
                yield json.dumps({"type": "error", "detail": f"voice worker unavailable at {worker}: {exc}"}) + "\n"

        return StreamingResponse(_told(), media_type="application/x-ndjson")

    @app.post("/api/voice/converse", dependencies=[Depends(_require_token)])
    async def voice_converse_proxy(
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
        language: str = Form("auto"),
        speaker_profile: str = Form("orvima_core"),
        history: str = Form("[]"),
        mode: str = Form("chat"),
        peer_id: str = Form("local:desktop"),
        provider: str = Form("auto"),
        api_key: str = Form(""),
    ) -> dict:
        import asyncio  # noqa: PLC0415
        import re  # noqa: PLC0415


        http, worker = _voice_client(request, 120.0)
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="empty audio upload")

        fname = file.filename or "audio.webm"
        ctype = file.content_type or "audio/webm"

        try:
            async with http as client:
                stt_data = getattr(request.state, "heard", None)  # the streaming route has listened already
                if stt_data is None:
                    stt_resp = await client.post(
                        f"{worker}/voice/transcribe",
                        files={"file": (fname, raw, ctype)},
                        data={"language": language},
                    )
                    if stt_resp.status_code >= 400:
                        raise HTTPException(status_code=stt_resp.status_code, detail=_why(stt_resp))
                    stt_data = stt_resp.json()
                transcript = (stt_data.get("text") or "").strip()
                stt_ms = float(stt_data.get("latency_ms") or 0.0)
                if not transcript:
                    return {
                        "ok": True,
                        "transcript": "",
                        "reply": "",
                        "audio_url": None,
                        "stt_ms": stt_ms,
                        "llm_ms": 0.0,
                        "tts_ms": 0.0,
                    }

                if mode == "agent":
                    is_device_cmd = True
                else:
                    is_device_cmd = bool(
                        re.search(
                            r"\b(open\s+(?:youtube|chrome|edge|notepad|calculator|terminal|settings|spotify|discord)|"
                            r"take\s+a?\s*screenshot|capture\s+screen|click\s+on|tap\s+on|scroll\s+(?:up|down)|"
                            r"minimize|maximize|close\s+(?:window|tab|app)|volume\s+(?:up|down)|mute)\b",
                            transcript,
                            re.I,
                        )
                    )

                if is_device_cmd and not is_owner(request):
                    refusal = "Controlling this device needs the owner's token. Nothing was done."
                    return {
                        "ok": True,
                        "transcript": transcript,
                        "reply": refusal,
                        "audio_url": None,
                        "device_action": True,
                        "device_result": {"ok": False, "error": refusal},
                        "stt_ms": round(stt_ms, 1),
                        "llm_ms": 0.0,
                        "tts_ms": 0.0,
                    }

                if is_device_cmd:
                    from .remote_desktop import run_remote_brain_goal  # noqa: PLC0415

                    t_dev = time.perf_counter()
                    provider_key = api_key or request.headers.get("X-Provider-Key", "").strip()
                    try:
                        dev_res = await asyncio.to_thread(
                            run_remote_brain_goal,
                            peer_id or "local:desktop",
                            transcript,
                            api_key=provider_key,
                            provider=provider,
                            max_steps=6,
                            gate=app.state.get_gate(),
                        )
                    except Exception as exc:
                        dev_res = {"ok": False, "error": str(exc)}
                    llm_ms = (time.perf_counter() - t_dev) * 1000.0
                    if dev_res.get("blocked_by_sentinel"):
                        reply_text = f"Held by Sentinel Gate: {dev_res.get('reason', 'approval required')}."
                    elif dev_res.get("ok"):
                        reply_text = str(dev_res.get("summary") or "Done on your device.").strip()
                    else:
                        reply_text = f"Couldn't complete that on your device: {dev_res.get('error', 'unknown error')}."

                    tts_data: dict[str, Any] = {}
                    try:
                        tts_resp = await client.post(
                            f"{worker}/voice/speak",
                            data={"text": reply_text[:280], "speaker_profile": speaker_profile},
                        )
                        if tts_resp.status_code < 400:
                            tts_data = tts_resp.json()
                    except Exception:
                        tts_data = {}
                    audio_url = tts_data.get("audio_url")
                    if isinstance(audio_url, str) and audio_url.startswith("/artifacts/"):
                        audio_url = f"/api/voice/artifacts/{audio_url.split('/artifacts/', 1)[1]}"
                    return {
                        "ok": True,
                        "transcript": transcript,
                        "reply": reply_text,
                        "audio_url": audio_url,
                        "device_action": True,
                        "device_result": dev_res,
                        "stt_ms": round(stt_ms, 1),
                        "llm_ms": round(llm_ms, 1),
                        "tts_ms": round(float(tts_data.get("tts_ms") or 0.0), 1),
                    }

                # An ordinary question. The page asks here when it cannot read a stream.
                said = await client.post(
                    f"{worker}/voice/converse/stream",
                    files={"file": (fname, raw, ctype)},
                    data={
                        "language": language,
                        "bhaasm_url": os.environ.get("ORVIMA_VOICE_LLM_URL") or "",
                        "speaker_profile": speaker_profile,
                        "history": history,
                        **_own_worker_extras(request, worker, provider, api_key),
                    },
                )
                if said.status_code >= 400:
                    raise HTTPException(status_code=said.status_code, detail=said.text[:300])
                out: dict[str, Any] = {"ok": True, "transcript": transcript, "reply": "", "audio_url": None}
                for row in said.text.splitlines():
                    event = json.loads(row) if row.strip() else {}
                    if event.get("type") == "error":
                        raise HTTPException(status_code=502, detail=str(event.get("detail")))
                    out.update({k: v for k, v in event.items() if k not in ("type", "index", "audio_url")})
                    out["audio_url"] = out["audio_url"] or event.get("audio_url")
                for key in ("audio_url", "artifact_url", "artifact_html_url"):
                    if str(out.get(key) or "").startswith("/artifacts/"):
                        out[key] = f"/api/voice/artifacts/{out[key].split('/artifacts/', 1)[1]}"
                return out
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"voice worker unavailable at {worker}: {exc}") from exc

    @app.get("/api/voice/artifacts/{filename}")
    async def voice_artifact_proxy(request: Request, filename: str, download: int = 0) -> Response:

        if "/" in filename or "\\" in filename or ".." in filename:
            raise HTTPException(status_code=400, detail="invalid filename")
        http, worker = _voice_client(request, 30.0, listening=False)
        try:
            async with http as client:
                resp = await client.get(f"{worker}/artifacts/{filename}")
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail="artifact not found")
            disp = "attachment" if download else "inline"
            return Response(
                content=resp.content,
                media_type=resp.headers.get("content-type", "audio/mpeg"),
                headers={"Content-Disposition": f'{disp}; filename="{filename}"'},
            )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"voice artifact fetch failed: {exc}") from exc

    @app.get("/manifest.webmanifest")
    def web_manifest() -> Response:
        manifest = {
            "name": "Orvima",
            "short_name": "Orvima",
            "description": "Tell Orvima what you need. It does the work on this computer and asks before risky steps.",
            "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}],
            "start_url": "/",
            "display": "standalone",
            "background_color": "#dff2f0",
            "theme_color": "#a9dedd",
        }
        return Response(json.dumps(manifest), media_type="application/manifest+json")

    def _current_user(request: Request):
        from .users import QuotaExceededError, verify_and_meter_api_key, verify_session_token  # noqa: PLC0415

        auth = request.headers.get("Authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if bearer and not bearer.startswith("orv_"):
            user = verify_session_token(bearer)
            if user is not None:
                return user, None
        raw_key = request.headers.get("X-API-Key", "").strip() or (bearer if bearer.startswith("orv_") else "")
        if raw_key:
            try:
                res = verify_and_meter_api_key(raw_key, increment=False)
            except QuotaExceededError as exc:
                raise HTTPException(status_code=429, detail=str(exc)) from exc
            if res is not None:
                return res[0], res[1]
        raise HTTPException(status_code=401, detail="valid session bearer token or X-API-Key required")

    @app.get("/api/users/stats")
    def get_userbase_stats() -> dict:
        from .users import userbase_stats  # noqa: PLC0415

        return {"ok": True, **userbase_stats()}

    @app.post("/api/users/register")
    def register_user_endpoint(body: UserRegisterRequest) -> dict:
        from .users import UserLimitError, register_user  # noqa: PLC0415

        try:
            created = register_user(body.email, body.password, name=body.name)
        except UserLimitError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, **created}

    @app.post("/api/users/login")
    def login_user_endpoint(body: UserLoginRequest) -> dict:
        from .users import login_user  # noqa: PLC0415

        out = login_user(body.email, body.password)
        if out is None:
            raise HTTPException(status_code=401, detail="invalid email or password")
        return {"ok": True, **out}

    @app.get("/api/users/me")
    def get_me_endpoint(request: Request) -> dict:
        from .users import list_user_keys, usage_for_user  # noqa: PLC0415

        user, _key = _current_user(request)
        return {
            "ok": True,
            "user": user.to_public(),
            "usage": usage_for_user(user.id),
            "keys": list_user_keys(user.id),
        }

    @app.post("/api/users/keys")
    def create_key_endpoint(request: Request, body: CreateKeyRequest) -> dict:
        from .users import create_user_key  # noqa: PLC0415

        user, _key = _current_user(request)
        issued = create_user_key(user.id, label=body.label, scopes=body.scopes)
        return {"ok": True, **issued}

    @app.delete("/api/users/keys/{key_id}")
    def revoke_key_endpoint(request: Request, key_id: str) -> dict:
        from .users import revoke_user_key  # noqa: PLC0415

        user, _key = _current_user(request)
        if not revoke_user_key(user.id, key_id):
            raise HTTPException(status_code=404, detail="API key not found")
        return {"ok": True, "revoked": key_id}

    @app.post("/api/chat", dependencies=[Depends(_require_token)])
    def chat_local_endpoint(request: Request, body: ChatV1Request) -> dict:
        return _execute_chat(request, body)

    @app.post("/api/chat/stream", dependencies=[Depends(_require_token)])
    def chat_stream_endpoint(request: Request, body: ChatV1Request) -> StreamingResponse:
        return _stream_chat(request, body)

    def _build_chat_messages(body: ChatV1Request) -> list[dict[str, str]]:
        msgs: list[dict[str, str]] = []
        if body.system:
            msgs.append({"role": "system", "content": body.system})
        for m in body.messages:
            role = str(m.get("role") or "").strip()
            content = str(m.get("content") or "").strip()
            if (
                role in ("user", "assistant")
                and content
                and not content.startswith("(No tokens returned")
                and not content.startswith("Request failed:")
            ):
                msgs.append({"role": role, "content": content})
        clean_prompt = body.prompt.strip()
        if clean_prompt and (not msgs or msgs[-1]["role"] != "user" or msgs[-1]["content"] != clean_prompt):
            msgs.append({"role": "user", "content": clean_prompt})
        if not any(m["role"] == "user" for m in msgs):
            raise HTTPException(status_code=422, detail="prompt or messages required")
        return msgs

    def _execute_chat(request: Request, body: ChatV1Request) -> dict:
        _refuse_custom_target(request, body.base_url)
        maker = _maker(body)
        if maker:
            return {"ok": True, "provider": "orvima", "model": "", "backend": "", "latency_ms": 0, "reply": maker}
        import urllib.request  # noqa: PLC0415

        from .planner import resolve_chat_backend  # noqa: PLC0415

        provider_key = request.headers.get("X-Provider-Key", "").strip()
        proto, base, key, model_name = resolve_chat_backend(
            provider=body.provider,
            api_key=provider_key,
            model=body.model,
            base_url=body.base_url,
        )
        if not base:
            pool = _saved_keys_pool(request, body.provider, provider_key)
            if pool is None:
                raise HTTPException(status_code=503, detail=NO_AI)
            t0 = time.monotonic()
            try:
                reply = _ask_pool(pool, _build_chat_messages(body))
            except HTTPException:
                raise
            except Exception as exc:
                said = str(exc)
                raise HTTPException(status_code=502, detail=f"{said[:1].upper()}{said[1:]}.") from exc
            return {
                "ok": True, "provider": "pool", "model": "your free keys", "backend": "saved keys",
                "latency_ms": round((time.monotonic() - t0) * 1000), "reply": reply,
            }

        msgs = _build_chat_messages(body)
        t0 = time.monotonic()
        try:
            if proto == "gemini":
                import urllib.error  # noqa: PLC0415

                contents = [
                    {
                        "role": "model" if m["role"] == "assistant" else "user",
                        "parts": [{"text": m["content"]}],
                    }
                    for m in msgs
                    if m["role"] != "system"
                ]
                sys_txt = "\n".join(m["content"] for m in msgs if m["role"] == "system")
                payload_dict: dict[str, Any] = {
                    "contents": contents,
                    "generationConfig": {"temperature": body.temperature, "maxOutputTokens": body.max_tokens},
                }
                if sys_txt:
                    payload_dict["systemInstruction"] = {"parts": [{"text": sys_txt}]}
                gem_cands = list(dict.fromkeys([
                    model_name,
                    "gemini-3.5-flash-lite",
                    "gemini-3-flash-preview",
                    "gemini-flash-lite-latest",
                ]))
                reply = ""
                for gm in gem_cands:
                    url = f"{base}/models/{gm}:generateContent"
                    req = urllib.request.Request(
                        url,
                        data=json.dumps(payload_dict).encode("utf-8"),
                        # Not in the address, which error texts repeat.
                        headers={"Content-Type": "application/json", "x-goog-api-key": key},
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310
                            data = json.loads(r.read().decode())
                        reply = str(data["candidates"][0]["content"]["parts"][0]["text"]).strip()
                        model_name = gm
                        break
                    except urllib.error.HTTPError as he:
                        if he.code in (404, 429, 500, 502, 503, 504) and gm != gem_cands[-1]:
                            time.sleep(0.25)
                            continue
                        raise
            elif proto == "anthropic":
                sys_txt = "\n".join(m["content"] for m in msgs if m["role"] == "system")
                non_sys = [m for m in msgs if m["role"] != "system"]
                req = urllib.request.Request(
                    f"{base}/messages",
                    data=json.dumps({
                        "model": model_name,
                        # Current models think before answering, that counts here, and they refuse `temperature`.
                        "max_tokens": max(body.max_tokens, 16000),
                        "system": sys_txt,
                        "messages": non_sys,
                    }).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "x-api-key": key,
                        "anthropic-version": "2023-06-01",
                    },
                )
                with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310
                    data = json.loads(r.read().decode())
                if data.get("stop_reason") == "refusal":
                    raise RuntimeError("the model declined this request")
                blocks = [b for b in data["content"] if b.get("type", "text") == "text"]
                reply = "".join(str(b.get("text", "")) for b in blocks).strip()
            else:
                headers = {"Content-Type": "application/json"}
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                payload = json.dumps({
                    "model": model_name,
                    "messages": msgs,
                    "max_tokens": body.max_tokens,
                    "temperature": body.temperature,
                    "think": False,
                    "chat_template_kwargs": {"enable_thinking": False},
                }).encode("utf-8")
                req = urllib.request.Request(f"{base.rstrip('/')}/chat/completions", data=payload, headers=headers)
                with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310
                    data = json.loads(r.read().decode())
                choices = data.get("choices") or []
                if not choices:
                    raise RuntimeError(f"empty choices from {base}")
                msg_obj = choices[0]["message"]
                raw_reply = msg_obj.get("content") or msg_obj.get("reasoning") or msg_obj.get("reasoning_content") or ""
                reply = re.sub(r"<think>[\s\S]*?</think>", "", str(raw_reply)).strip() or str(raw_reply).strip()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=ai_trouble(exc, base)) from exc

        return {
            "ok": True,
            "model": model_name,
            "backend": base,
            "latency_ms": round((time.monotonic() - t0) * 1000),
            "reply": reply,
        }

    def _stream_chat(request: Request, body: ChatV1Request) -> StreamingResponse:
        _refuse_custom_target(request, body.base_url)
        maker = _maker(body)
        if maker:
            rows = ({"delta": maker}, {"done": True, "latency_ms": 0, "reply": maker})
            return StreamingResponse(iter([f"data: {json.dumps(r)}\n\n" for r in rows]), media_type="text/event-stream")
        import urllib.request  # noqa: PLC0415

        from .planner import forget_local, resolve_chat_backend  # noqa: PLC0415

        provider_key = request.headers.get("X-Provider-Key", "").strip()
        proto, base, key, model_name = resolve_chat_backend(
            provider=body.provider,
            api_key=provider_key,
            model=body.model,
            base_url=body.base_url,
        )
        pool = None
        if not base:
            pool = _saved_keys_pool(request, body.provider, provider_key)
            if pool is None:
                raise HTTPException(status_code=503, detail=NO_AI)
            model_name, base = "your free keys", "saved keys"
        msgs = _build_chat_messages(body)
        starter = _starter_key(body, proto, base, model_name)

        def _sse():
            t0 = time.monotonic()

            def row(**what: Any) -> str:
                return f"data: {json.dumps({**what, 'model': model_name, 'backend': base})}\n\n"

            def ended(reply: str, *, keep: bool = True) -> str:
                if starter and keep and _whole(reply):
                    cache.put(starter, reply.encode(), STARTER_SECONDS)
                return row(done=True, latency_ms=round((time.monotonic() - t0) * 1000), reply=reply)

            known = cache.get(starter) if starter else None
            if known:
                reply = known.decode()
                yield row(delta=reply)
                yield ended(reply, keep=False)
                return
            if proto != "openai":
                parts: list[str] = []
                try:
                    for bit in _talk(pool, proto, base, key, model_name, body, msgs):
                        parts.append(bit)
                        yield row(delta=bit)
                except Exception as exc:  # noqa: BLE001
                    if "".join(parts).strip():  # it stopped half way; what is there stays, with the reason
                        yield f"data: {json.dumps({'error': ai_trouble(exc, base), 'done': True})}\n\n"
                        return
                if "".join(parts).strip():
                    yield ended("".join(parts).strip())
                    return
                try:  # nothing came that way: ask for the whole answer, which also tries other models
                    res = _execute_chat(request, body)
                except HTTPException as exc:
                    # The answer has already begun, so a refusal has to be said inside it.
                    yield f"data: {json.dumps({'error': str(exc.detail), 'done': True})}\n\n"
                    return
                done_payload = {
                    "done": True,
                    "model": model_name,
                    "backend": base,
                    "latency_ms": res["latency_ms"],
                    "reply": res["reply"],
                }
                yield f"data: {json.dumps({'delta': res['reply'], 'model': model_name, 'backend': base})}\n\n"
                yield f"data: {json.dumps(done_payload)}\n\n"
                return

            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = f"Bearer {key}"
            payload = json.dumps({
                "model": model_name,
                "messages": msgs,
                "max_tokens": body.max_tokens,
                "temperature": body.temperature,
                "stream": True,
                "think": False,
                "chat_template_kwargs": {"enable_thinking": False},
            }).encode("utf-8")
            req = urllib.request.Request(f"{base.rstrip('/')}/chat/completions", data=payload, headers=headers)
            full_parts: list[str] = []
            reasoning_parts: list[str] = []
            try:
                with urllib.request.urlopen(req, timeout=180) as r:  # noqa: S310
                    for raw_line in r:
                        line = raw_line.decode("utf-8", errors="ignore").strip()
                        if not line.startswith("data:"):
                            continue
                        chunk = line[5:].strip()
                        if chunk == "[DONE]":
                            break
                        try:
                            obj = json.loads(chunk)
                            delta_obj = obj.get("choices", [{}])[0].get("delta", {}) or {}
                            delta = str(delta_obj.get("content") or "")
                            r_delta = str(delta_obj.get("reasoning") or delta_obj.get("reasoning_content") or "")
                        except Exception:
                            delta = ""
                            r_delta = ""
                        if r_delta:
                            reasoning_parts.append(r_delta)
                        if delta:
                            full_parts.append(delta)
                            yield f"data: {json.dumps({'delta': delta, 'model': model_name, 'backend': base})}\n\n"
                reply_text = "".join(full_parts)
                if not reply_text.strip() and reasoning_parts:
                    reply_text = "".join(reasoning_parts).strip()
                    yield f"data: {json.dumps({'delta': reply_text, 'model': model_name, 'backend': base})}\n\n"
                if not reply_text.strip():
                    fb = _execute_chat(request, body)
                    reply_text = str(fb.get("reply") or "")
                    if reply_text.strip():
                        yield f"data: {json.dumps({'delta': reply_text, 'model': model_name, 'backend': base})}\n\n"
                yield ended(reply_text)
            except Exception as exc:
                forget_local()  # an AI on this computer may just have been closed
                said = str(exc.detail) if isinstance(exc, HTTPException) else ai_trouble(exc, base)
                yield f"data: {json.dumps({'error': said, 'done': True})}\n\n"

        return StreamingResponse(
            _sse(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/v1/chat")
    def chat_v1_endpoint(request: Request, body: ChatV1Request) -> dict:
        from .users import QuotaExceededError, verify_and_meter_api_key  # noqa: PLC0415

        auth = request.headers.get("Authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        raw_key = request.headers.get("X-API-Key", "").strip() or (bearer if bearer.startswith("orv_") else "")
        try:
            verified = verify_and_meter_api_key(raw_key, increment=True)
        except QuotaExceededError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        if verified is None:
            raise HTTPException(status_code=401, detail="valid per-user X-API-Key (orv_...) required")
        user, key_usage = verified

        out = _execute_chat(request, body)
        out["user"] = user.email
        out["usage"] = key_usage
        return out

    @app.post("/api/v1/media")
    def media_v1_endpoint(request: Request, body: MediaGenerateRequest) -> dict:
        from .media import media_generate  # noqa: PLC0415
        from .users import QuotaExceededError, verify_and_meter_api_key  # noqa: PLC0415

        auth = request.headers.get("Authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        raw_key = request.headers.get("X-API-Key", "").strip() or (bearer if bearer.startswith("orv_") else "")
        try:
            verified = verify_and_meter_api_key(raw_key, increment=True, count_media=True)
        except QuotaExceededError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        if verified is None:
            raise HTTPException(status_code=401, detail="valid per-user X-API-Key (orv_...) required")
        user, key_usage = verified
        _refuse_custom_target(request, body.worker_url, str((body.caller_capabilities or {}).get("worker_url") or ""))

        res = media_generate(
            body.kind,
            body.prompt,
            forma_code=body.forma_code,
            worker_url=body.worker_url,
            caller_capabilities=body.caller_capabilities,
            prefer=body.prefer,
        )
        if isinstance(res, dict):
            res["user"] = user.email
            res["usage"] = key_usage
        return res

    # -------------------------------------------------------- Android ADB --
