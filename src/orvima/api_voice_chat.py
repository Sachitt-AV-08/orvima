"""Voice, Media, Users, and Chat FastAPI routes."""

from __future__ import annotations

import json
import os
import time
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse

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
        from .media import media_generate  # noqa: PLC0415

        return media_generate(
            body.kind,
            body.prompt,
            forma_code=body.forma_code,
            worker_url=body.worker_url,
            caller_capabilities=body.caller_capabilities,
            prefer=body.prefer,
        )

    def _resolve_media_worker_url() -> str:
        return (os.environ.get("ORVIMA_MEDIA_WORKER_URL") or "http://127.0.0.1:8766").strip().rstrip("/")

    @app.post("/api/voice/transcribe", dependencies=[Depends(_require_token)])
    async def voice_transcribe_proxy(
        file: UploadFile = File(...),  # noqa: B008
        language: str = Form("en"),
    ) -> dict:
        import httpx  # noqa: PLC0415

        worker = _resolve_media_worker_url()
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="empty audio upload")
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(
                    f"{worker}/voice/transcribe",
                    files={"file": (file.filename or "audio.webm", raw, file.content_type or "audio/webm")},
                    data={"language": language},
                )
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            return resp.json()
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"voice worker unavailable at {worker}: {exc}") from exc

    @app.post("/api/voice/converse/stream", dependencies=[Depends(_require_token)])
    async def voice_converse_stream_proxy(
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
        language: str = Form("en"),
        speaker_profile: str = Form("orvima_core"),
        history: str = Form("[]"),
        mode: str = Form("chat"),
        peer_id: str = Form("local:desktop"),
        provider: str = Form("auto"),
        api_key: str = Form(""),
    ) -> StreamingResponse:
        import io  # noqa: PLC0415

        import httpx  # noqa: PLC0415

        worker = _resolve_media_worker_url()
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

            async with httpx.AsyncClient(timeout=120.0) as client:
                # If Chat mode has a spoken device command or PDF request, delegate cleanly
                stt_probe = await client.post(
                    f"{worker}/voice/transcribe",
                    files={"file": (fname, raw, ctype)},
                    data={"language": language},
                )
                if stt_probe.status_code < 400:
                    probe_txt = (stt_probe.json().get("text") or "").strip()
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

                async with client.stream(
                    "POST",
                    f"{worker}/voice/converse/stream",
                    files={"file": (fname, raw, ctype)},
                    data={
                        "language": language,
                        "bhaasm_url": bhaasm_url,
                        "speaker_profile": speaker_profile,
                        "history": history,
                    },
                ) as resp:
                    if resp.status_code >= 400:
                        err = await resp.aread()
                        yield json.dumps({"type": "error", "detail": err.decode("utf-8", errors="ignore")}) + "\n"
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

        return StreamingResponse(_stream_ndjson(), media_type="application/x-ndjson")

    @app.post("/api/voice/converse", dependencies=[Depends(_require_token)])
    async def voice_converse_proxy(
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
        language: str = Form("en"),
        speaker_profile: str = Form("orvima_core"),
        history: str = Form("[]"),
        mode: str = Form("chat"),
        peer_id: str = Form("local:desktop"),
        provider: str = Form("auto"),
        api_key: str = Form(""),
    ) -> dict:
        import asyncio  # noqa: PLC0415
        import re  # noqa: PLC0415

        import httpx  # noqa: PLC0415

        worker = _resolve_media_worker_url()
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="empty audio upload")

        fname = file.filename or "audio.webm"
        ctype = file.content_type or "audio/webm"

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                stt_resp = await client.post(
                    f"{worker}/voice/transcribe",
                    files={"file": (fname, raw, ctype)},
                    data={"language": language},
                )
                if stt_resp.status_code >= 400:
                    raise HTTPException(status_code=stt_resp.status_code, detail=stt_resp.text)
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
                    eff_provider = provider if provider != "auto" else ("ollama" if not provider_key else "auto")
                    try:
                        dev_res = await asyncio.to_thread(
                            run_remote_brain_goal,
                            peer_id or "local:desktop",
                            transcript,
                            api_key=provider_key,
                            provider=eff_provider,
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
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"voice worker unavailable at {worker}: {exc}") from exc

    @app.get("/api/voice/artifacts/{filename}")
    async def voice_artifact_proxy(filename: str, download: int = 0) -> Response:
        import httpx  # noqa: PLC0415

        if "/" in filename or "\\" in filename or ".." in filename:
            raise HTTPException(status_code=400, detail="invalid filename")
        worker = _resolve_media_worker_url()
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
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
            "name": "Orvima Workbench IDE",
            "short_name": "Orvima IDE",
            "description": "Installable browser automation, Bhaasm AI, and capability-aware media IDE.",
            "start_url": "/",
            "display": "standalone",
            "background_color": "#090a0f",
            "theme_color": "#090a0f",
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
        import re  # noqa: PLC0415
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
            raise HTTPException(status_code=503, detail="No Bhaasm, Ollama, or provider key configured.")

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
                    url = f"{base}/models/{gm}:generateContent?key={key}"
                    req = urllib.request.Request(
                        url,
                        data=json.dumps(payload_dict).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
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
                        "max_tokens": body.max_tokens,
                        "temperature": body.temperature,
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
                reply = str(data["content"][0]["text"]).strip()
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
            raise HTTPException(status_code=502, detail=f"backend chat failed: {exc}") from exc

        return {
            "ok": True,
            "model": model_name,
            "backend": base,
            "latency_ms": round((time.monotonic() - t0) * 1000),
            "reply": reply,
        }

    def _stream_chat(request: Request, body: ChatV1Request) -> StreamingResponse:
        _refuse_custom_target(request, body.base_url)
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
            raise HTTPException(status_code=503, detail="No Bhaasm, Ollama, or provider key configured.")
        msgs = _build_chat_messages(body)

        def _sse():
            t0 = time.monotonic()
            if proto != "openai":
                res = _execute_chat(request, body)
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
                done_payload = {
                    "done": True,
                    "model": model_name,
                    "backend": base,
                    "latency_ms": round((time.monotonic() - t0) * 1000),
                    "reply": reply_text,
                }
                yield f"data: {json.dumps(done_payload)}\n\n"
            except Exception as exc:
                yield f"data: {json.dumps({'error': str(exc), 'done': True})}\n\n"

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
