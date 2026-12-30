"""Android and Remote Desktop FastAPI routes."""

from __future__ import annotations

import time
from collections.abc import Callable

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse

from . import task_call, work_record
from .api_access import _has_user_key, configured_token, is_owner
from .api_schemas import (
    AndroidActionRequest,
    AndroidConnectRequest,
    AndroidRunRequest,
    Approval,
    PhoneCallRequest,
    RemoteBrainRequest,
    RemoteInputRequest,
    _require_owner,
)


def _then_call(goal: str, run: Callable[[str], dict], kind: str, wanted: bool = True) -> dict:
    """Run a phone or PC goal for the owner, note it, then ring them about it if they asked for that."""
    record = work_record.begin(goal, kind) if wanted else ""
    try:
        with work_record.working_on(record):
            result = _run_and_ring(goal, run, wanted)
    except Exception as exc:
        work_record.finish(record, {"ok": False, "error": str(exc)})
        raise
    work_record.finish(record, result)
    return result


def _run_and_ring(goal: str, run: Callable[[str], dict], wanted: bool) -> dict:
    caller = task_call.for_owner(goal) if wanted else None
    try:
        result = run(goal if caller is None else caller.told(goal))
    except Exception as exc:
        if caller is not None:
            caller.finished({"ok": False, "error": str(exc)})
        raise
    if caller is not None:
        caller.finished(result)
    return result


def register_device_routes(app: FastAPI) -> None:
    """Register Android companion and Remote Desktop routes."""
    @app.get("/api/android/devices")
    def get_android_devices() -> dict:
        from .android import android_devices  # noqa: PLC0415

        return android_devices()

    @app.post("/api/android/connect", dependencies=[Depends(_require_owner)])
    def post_android_connect(body: AndroidConnectRequest) -> dict:
        from .android import android_connect  # noqa: PLC0415

        return android_connect(body.host)

    @app.get("/api/android/snapshot")
    def get_android_snapshot(device: str = "", tappable: bool = False) -> dict:
        from .android import android_snapshot  # noqa: PLC0415

        return android_snapshot(device=device, tappable=tappable)

    @app.get("/api/android/screen")
    def get_android_screen(device: str = "") -> Response:
        from .android import android_screenshot  # noqa: PLC0415

        res = android_screenshot(device=device, return_b64=False)
        if not res.get("ok"):
            raise HTTPException(status_code=503, detail=str(res.get("error", "screencap failed")))
        return Response(content=res["png_bytes"], media_type="image/png")

    @app.post("/api/android/action", dependencies=[Depends(_require_owner)])
    def post_android_action(body: AndroidActionRequest) -> dict:
        from .android import ANDROID_TOOL_NAMES, call_android_tool  # noqa: PLC0415

        if body.tool not in ANDROID_TOOL_NAMES:
            raise HTTPException(status_code=400, detail=f"unknown android tool {body.tool!r}")
        gate = app.state.get_gate()
        if gate is not None:
            verdict = gate.check(body.tool, body.args, user_requested=True)
            if not getattr(verdict, "allowed", True):
                return {
                    "ok": False,
                    "blocked_by_sentinel": True,
                    "risk": str(getattr(verdict, "risk", "high")),
                    "reason": str(getattr(verdict, "reason", "blocked by SentinelGate")),
                }
        return call_android_tool(body.tool, body.args, device=body.device)

    @app.post("/api/android/run", dependencies=[Depends(_require_owner)])
    def post_android_run(request: Request, body: AndroidRunRequest) -> dict:
        from .android import run_android_goal  # noqa: PLC0415

        provider_key = body.api_key or request.headers.get("X-Provider-Key", "").strip()
        try:
            return _then_call(body.goal, lambda goal: run_android_goal(
                goal,
                device=body.device,
                api_key=provider_key,
                provider=body.provider,
                model=body.model,
                base_url=body.base_url,
                include_vision=body.include_vision,
                max_steps=body.max_steps,
                gate=app.state.get_gate(),
            ), "phone")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/android/daemon/status")
    def get_android_daemon_status() -> dict:
        from .android_daemon import HUB  # noqa: PLC0415

        devices = HUB.list_devices()
        return {"ok": True, "count": len(devices), "daemons": devices}

    @app.post("/api/phone/call", dependencies=[Depends(_require_owner)])
    def post_phone_call(body: PhoneCallRequest) -> dict:
        """Ring the owner's linked phone with a report. Replies once it is answered, declined or missed."""
        return task_call.ring_linked(task_call.Report(body.headline, body.text), call_id=body.call_id)

    @app.delete("/api/phone/call/{call_id}", dependencies=[Depends(_require_owner)])
    def delete_phone_call(call_id: str) -> dict:
        """Stop ringing."""
        return task_call.cancel_linked(call_id)

    @app.websocket("/ws/android/{device_id}")
    async def android_daemon_ws(websocket: WebSocket, device_id: str) -> None:
        import asyncio  # noqa: PLC0415

        from .android_daemon import HUB  # noqa: PLC0415

        # Refused before this point unless local, the owner, or a valid user key.
        if configured_token() and not (is_owner(websocket) or _has_user_key(websocket)):
            await websocket.close(code=4401)
            return
        # Somebody with a key of their own must not take the place of the owner's phone.
        if HUB.is_owners(device_id) and not is_owner(websocket):
            await websocket.close(code=4403)
            return

        await websocket.accept()
        loop = asyncio.get_running_loop()
        HUB.register(device_id, ws=websocket, loop=loop, owner=is_owner(websocket))
        try:
            await websocket.send_json({"type": "welcome", "device_id": device_id, "daemon": "orvima-aod"})
            while True:
                msg = await websocket.receive_json()
                if not isinstance(msg, dict):
                    continue
                mtype = str(msg.get("type") or "")
                if mtype in ("hello", "register", "heartbeat"):
                    HUB.update_meta(device_id, msg)
                    if mtype != "heartbeat":
                        await websocket.send_json({"type": "ack", "device_id": device_id})
                elif "id" in msg:
                    HUB.resolve_response(msg)
        except WebSocketDisconnect:
            pass
        finally:
            HUB.unregister(device_id, websocket)

    # ---------------------------------------- Remote Desk (AnyDesk + Brain) --
    @app.get("/api/remote/peers")
    def get_remote_peers() -> dict:
        from .remote_desktop import list_all_peers  # noqa: PLC0415

        peers = list_all_peers()
        return {"ok": True, "count": len(peers), "peers": peers}

    @app.get("/api/remote/frame/{peer_id:path}")
    def get_remote_frame(peer_id: str, quality: int = 70, max_width: int = 1280) -> Response:
        from .remote_desktop import peer_frame  # noqa: PLC0415

        frame = peer_frame(peer_id, quality=quality, max_width=max_width)
        if not frame.get("ok"):
            raise HTTPException(status_code=503, detail=str(frame.get("error", "frame capture failed")))
        return Response(
            content=frame["bytes"],
            media_type=str(frame.get("mime") or "image/jpeg"),
            headers={
                "Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "cross-origin",
                # Clicks are given in the screen's own points, and the picture is often smaller.
                "X-Orvima-Screen": f"{frame.get('width') or 0}x{frame.get('height') or 0}",
            },
        )

    @app.get("/api/remote/stream/{peer_id:path}")
    def get_remote_stream(
        peer_id: str,
        fps: float = 2.0,
        quality: int = 65,
        max_width: int = 1080,
    ) -> StreamingResponse:
        from .remote_desktop import peer_frame  # noqa: PLC0415

        delay = max(0.15, min(2.0, 1.0 / max(0.5, fps)))

        def _gen():
            for _ in range(120):
                frame = peer_frame(peer_id, quality=quality, max_width=max_width)
                if not frame.get("ok"):
                    break
                mime = str(frame.get("mime") or "image/jpeg")
                raw = frame["bytes"]
                yield (
                    b"--frame\r\n"
                    + f"Content-Type: {mime}\r\nContent-Length: {len(raw)}\r\n\r\n".encode("ascii")
                    + raw
                    + b"\r\n"
                )
                time.sleep(delay)

        return StreamingResponse(_gen(), media_type="multipart/x-mixed-replace; boundary=frame")

    @app.post("/api/remote/input/{peer_id:path}", dependencies=[Depends(_require_owner)])
    def post_remote_input(peer_id: str, body: RemoteInputRequest) -> dict:
        from .remote_desktop import peer_input  # noqa: PLC0415

        return peer_input(peer_id, body.action, body.params)

    @app.post("/api/remote/brain", dependencies=[Depends(_require_owner)])
    def post_remote_brain(request: Request, body: RemoteBrainRequest) -> dict:
        from .remote_desktop import run_remote_brain_goal  # noqa: PLC0415

        provider_key = body.api_key or request.headers.get("X-Provider-Key", "").strip()
        try:
            return _then_call(body.goal, lambda goal: run_remote_brain_goal(
                body.peer_id,
                goal,
                api_key=provider_key,
                provider=body.provider,
                model=body.model,
                base_url=body.base_url,
                max_steps=body.max_steps,
                gate=app.state.get_gate(),
                dry_run=body.dry_run,
            ), "pc", wanted=not body.dry_run)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/device/approvals")
    def list_device_approvals() -> dict:
        from . import device_approvals  # noqa: PLC0415

        return {"ok": True, "pending": device_approvals.pending()}

    @app.post("/api/device/approvals/{approval_id}", dependencies=[Depends(_require_owner)])
    def answer_device_approval(approval_id: str, body: Approval) -> dict:
        """Approve or deny a held PC/phone action; approving continues the run."""
        from . import device_approvals  # noqa: PLC0415

        caller = task_call.answered_held(approval_id, body.approved)
        record = work_record.job_of(approval_id)
        with work_record.working_on(record):
            outcome = device_approvals.answer(approval_id, body.approved)
        if outcome is None:
            raise HTTPException(status_code=404, detail="this approval has expired or was already answered")
        if not outcome.get("continues"):  # else the run goes on elsewhere and notes its own end
            work_record.finish(record, outcome)
        if caller is not None:
            caller.finished(outcome)
        return outcome

    @app.websocket("/ws/remote/{peer_id}")
    async def remote_peer_ws(websocket: WebSocket, peer_id: str) -> None:
        import asyncio  # noqa: PLC0415

        from .remote_desktop import REMOTE_HUB  # noqa: PLC0415

        # Refused before this point unless local, the owner, or a valid user key.
        if configured_token() and not (is_owner(websocket) or _has_user_key(websocket)):
            await websocket.close(code=4401)
            return
        if REMOTE_HUB.is_owners(peer_id) and not is_owner(websocket):
            await websocket.close(code=4403)
            return

        await websocket.accept()
        loop = asyncio.get_running_loop()
        REMOTE_HUB.register(peer_id, ws=websocket, loop=loop, owner=is_owner(websocket))
        try:
            await websocket.send_json({"type": "welcome", "peer_id": peer_id})
            while True:
                msg = await websocket.receive_json()
                if not isinstance(msg, dict):
                    continue
                mtype = str(msg.get("type") or "")
                if mtype in ("hello", "register", "heartbeat"):
                    REMOTE_HUB.update_meta(peer_id, msg)
                    if mtype != "heartbeat":
                        await websocket.send_json({"type": "ack", "peer_id": peer_id})
                elif "id" in msg:
                    REMOTE_HUB.resolve_response(msg)
        except WebSocketDisconnect:
            pass
        finally:
            REMOTE_HUB.unregister(peer_id, websocket)

