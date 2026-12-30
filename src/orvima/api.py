"""FastAPI app: sessions, live frames via SSE, human controls, the /browse tools."""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from sse_starlette.sse import EventSourceResponse

from . import __version__, cache, webchat, work_record
from .agent import AgentLoop, SessionStore  # noqa: F401
from .api_access import RemoteAccessMiddleware
from .api_crew import register_crew_routes
from .api_device import register_device_routes
from .api_live import register_live_routes
from .api_meeting import register_meeting_routes
from .api_phones import register_phone_routes
from .api_schemas import (  # noqa: F401
    AUTH_PARAM,
    DEFAULT_HOST,
    TOKEN_HEADER,
    Approval,
    Control,
    CreateSession,
    RunGoal,
    SaveRecipeRequest,
    SentinelEvalRequest,
    ToolCall,
    _cors_origins,
    _default_session_mode,
    _RefusingGate,
    _RefusingResult,
    _require_owner,
    _require_token,
    configured_token,
    set_default_session_mode,
    store,
    token_ok,
)
from .api_sun import register_sun_routes
from .api_voice_chat import register_voice_and_chat_routes
from .api_work import register_work_routes
from .errors import OrvimaError
from .task_call import for_owner
from .tools import TOOL_NAMES, call_tool

_gate_lock = threading.Lock()
_gate: Any | None = None
_gate_status = "unknown"
_gate_session_id: str | None = None
#: The session this thread is running, when it is running one.
_gate_here = threading.local()


def judge_session(session_id: str) -> None:
    """Make the gate look at this session's page for actions run by this thread.

    Two runs at once shared one "current" session, so a click in the first was
    judged against the second's page: Send could pass as whatever had the same
    ref over there.
    """
    _gate_here.session_id = session_id


def gate_status() -> str:
    """Whether gating is on, degraded, or deliberately off.

    Reported so that a session running with no gate in force is visible rather
    than indistinguishable from one that is being judged.
    """
    return _gate_status


def _gate_browser():
    """Best-effort browser for the gate's page context (API mode).

    The gate is a process-wide singleton, so it cannot bind to one session;
    resolve the most recently created (or last-used) session's browser instead.
    Returns None when no session/browser is available.
    """
    global _gate_session_id
    try:
        sid = getattr(_gate_here, "session_id", None) or _gate_session_id
        sessions = store.list()
        if sid is None and sessions:
            sid = sessions[-1].id
        if sid is None:
            return None
        sess = store.get(sid)
        return getattr(sess, "browser", None)
    except Exception:
        return None


def _gate_page_url() -> str:
    browser = _gate_browser()
    if browser is None:
        return ""
    try:
        page = getattr(browser, "page", None)
        if page is not None:
            return str(getattr(page, "url", "") or "")
    except Exception:
        pass
    try:
        return str(getattr(browser, "url", "") or "")
    except Exception:
        return ""


def _gate_snapshot():
    browser = _gate_browser()
    if browser is None:
        return None
    try:
        return browser.snapshot()
    except Exception:
        return None


def get_gate(rebuild: bool = False):
    """The shared gate, built on first use.

    `ORVIMA_SENTINEL=off` disables gating entirely, which makes the agent
    **fully unattended** - every action runs without being judged. That is a
    legitimate operator choice and it is honoured, but it is not the same thing
    as pausing, and it is reported through :func:`gate_status` rather than
    happening silently.

    Any *failure* to build the gate is a different matter. It yields a gate that
    refuses every action, never `None`. A malfunction must not have the same
    effect as a decision to turn safety off.
    """
    global _gate, _gate_status
    if os.environ.get("ORVIMA_SENTINEL", "on").lower() in ("off", "0", "false", "no"):
        _gate_status = "off"
        return None
    with _gate_lock:
        if _gate is None or rebuild:
            try:
                from .sentinel_gate import make_gate

                _gate = make_gate(
                    classifier_mode=os.environ.get("ORVIMA_SENTINEL_MODE", "off"),
                    page_url=_gate_page_url,
                    snapshot=_gate_snapshot,
                )
                _gate_status = "degraded" if not getattr(_gate, "available", True) else "on"
            except Exception as exc:
                _gate = _RefusingGate(f"gate unavailable ({type(exc).__name__}: {exc})")
                _gate_status = "degraded"
        return _gate



def _positive_ttl(active) -> float | None:
    """Return a positive approval TTL in seconds, or None if unbounded/absent."""
    ttl = getattr(active, "approval_ttl", None)
    return ttl if isinstance(ttl, (int, float)) and ttl > 0 else None


def _gate_health(active: Any | None) -> dict:
    """Gate health, in the shape both the UI and the phone page read."""
    if active is None:
        return {"gate": gate_status(), "available": False}
    return {
        "gate": gate_status(),
        "available": active.available,
        "mode": os.environ.get("ORVIMA_SENTINEL_MODE", "off"),
        "approval_ttl": _positive_ttl(active),
    }


_STARTED = time.time()


def create_app(host: str = DEFAULT_HOST) -> FastAPI:
    """Build the app, refusing a configuration that would expose it.

    `host` is the interface the server will be reachable on. With no API token
    configured the acting endpoints are open, which is right for loopback and
    wrong for anything else - so building an app that will listen on a network
    interface without a token is refused here rather than served.

    The check is in `create_app` and not only in the CLI, because `create_app`
    is what any other caller - a test, an embedder, a future entry point - gets.
    A guard that lives in one launcher is a guard the next launcher forgets.
    """
    from .cli import is_loopback  # noqa: PLC0415 - cli imports api; avoid a cycle at module load

    if not configured_token() and not is_loopback(host):
        raise OrvimaError(
            f"refusing to serve on {host or '(every interface)'} with no API "
            "token: the approval endpoint would let anything on that network "
            "approve actions in a real logged-in browser.\n"
            "  set ORVIMA_API_TOKEN to a secret, or bind loopback "
            "(host='127.0.0.1')."
        )

    app = FastAPI(title="Orvima", version=__version__, docs_url="/docs")
    # Added before CORS so that CORS wraps it and refusals stay readable in a browser.
    app.add_middleware(RemoteAccessMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.store = store
    webchat.mount(app)
    app.state.get_gate = get_gate

    # ----------------------------------------------------------- meta ----
    @app.get("/api/health")
    def health() -> dict:
        return {
            "ok": True,
            "version": __version__,
            "sessions": len(store.list()),
            "mode": _default_session_mode(),
            "redis": cache.status()["redis"],
        }

    @app.get("/api/tools")
    def tools_list() -> dict:
        return {"tools": sorted(TOOL_NAMES), "ok": True}

    # -------------------------------------------------------- sessions ----
    @app.post("/api/sessions", status_code=201)
    def create_session(body: CreateSession) -> dict:
        try:
            sess = store.create(mode=body.mode, start_url=body.start_url, goal=body.goal)
        except OrvimaError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        global _gate_session_id
        _gate_session_id = sess.id
        return {"ok": True, "session": _public(sess)}

    @app.get("/api/sessions")
    def list_sessions() -> dict:
        return {"ok": True, "sessions": [_public(s) for s in store.list()]}

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> dict:
        return {"ok": True, "session": _public(store.get(session_id))}

    @app.get("/api/sessions/{session_id}/frame")
    def get_frame(session_id: str) -> dict:
        sess = store.get(session_id)
        try:
            shot = sess.browser.screenshot()
        except OrvimaError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, **shot}

    @app.delete("/api/sessions/{session_id}", dependencies=[Depends(_require_owner)])
    def delete_session(session_id: str) -> dict:
        store.delete(session_id)
        return {"ok": True}

    # ------------------------------------------------------------ stream ----
    @app.get("/api/sessions/{session_id}/events")
    async def events(session_id: str):
        sess = store.get(session_id)
        q = sess.bus.subscribe()

        async def gen():
            try:
                # On another thread: a page that is still loading would hold up every other request.
                await run_in_threadpool(sess.maybe_frame, force=True)
                for row in list(sess.transcript):
                    yield _sse({"type": "log", "row": row})
                yield _sse({"type": "status", "status": sess.status})
                while True:
                    while q:
                        yield _sse(q.pop(0))
                    if sess not in store.list():  # deleted: nothing more will come
                        return
                    await _yield_()
            finally:
                sess.bus.unsubscribe(q)

        return EventSourceResponse(gen())

    # ------------------------------------------------------------- agent ----
    starting = threading.Lock()

    @app.post("/api/sessions/{session_id}/goal", dependencies=[Depends(_require_owner)])
    def run_goal(
        session_id: str,
        body: RunGoal,
        wait: bool = Query(default=False, description="Block until the run finishes."),
        timeout: float = Query(default=120.0, gt=0, le=3600),
    ) -> dict:
        global _gate_session_id
        _gate_session_id = session_id
        sess = store.get(session_id)
        if not body.goal:
            raise HTTPException(status_code=422, detail="goal is required")

        # Only the owner gets this far, so a call about it is a call about their own task.
        caller = for_owner(body.goal, tell=lambda said: sess.log("phone_call", outcome=said))
        loop = AgentLoop(sess, gate=get_gate(), caller=caller)
        result: dict = {}
        done = threading.Event()

        def _work() -> None:
            judge_session(sess.id)
            record = work_record.begin(body.goal, "browser")
            try:
                with work_record.working_on(record):
                    result.update(loop.run(body.goal))
            finally:
                work_record.finish(record, result or {"ok": False, "error": "It broke off."})
                done.set()

        thread = threading.Thread(target=_work, daemon=True, name=f"loop-{sess.id}")
        with starting:
            last = getattr(sess, "_runner", None)
            if last is not None and sess.status == "cancelled":
                last.join(10)  # else the new run's "running" would bring the cancelled one back
            if last is not None and last.is_alive():
                raise HTTPException(
                    status_code=409, detail="Orvima is still working on the last request. Wait for it, or cancel it."
                )
            sess._loop, sess._runner, sess.status = loop, thread, "running"  # type: ignore[attr-defined]
            thread.start()

        if not wait:
            # Default: return as soon as the run is under way. A gated run blocks
            # waiting for a human, so the request must not hold the connection -
            # watch the event stream for `approval_required`, or poll `/result`.
            return {"ok": True, "dispatched": True, "session": sess.id}

        # Opt-in synchronous mode, for callers that want the outcome in one call
        # (the original behaviour). Bounded, because a run waiting on a human
        # would otherwise hold the request open indefinitely.
        if not done.wait(timeout):
            return {"ok": True, "dispatched": True, "timed_out": True, "session": sess.id}
        if not result.get("ok"):
            raise HTTPException(status_code=502, detail=result)
        return result

    @app.get("/api/sessions/{session_id}/result")
    def run_result(session_id: str) -> dict:
        """Outcome of the last run, once it has finished."""
        sess = store.get(session_id)
        if sess.status in ("running", "awaiting_approval", "idle", "paused"):
            return {"ok": True, "status": sess.status, "done": False}
        rows = [t for t in sess.transcript if t["kind"] in ("summary", "error", "denied")]
        return {"ok": True, "status": sess.status, "done": True, "outcome": rows[-1] if rows else None}

    # ------------------------------------------------------------ phone ----
    @app.get("/phone", include_in_schema=False)
    def phone():
        """The approval queue, for a phone.

        Read-only in the sense that it grants nothing: every button it shows
        calls an endpoint that was already token-guarded. Serving it from orvima
        keeps a purchase decision from depending on a third-party script.
        """
        from .phone import phone_page  # noqa: PLC0415 - keeps the page optional to import

        return phone_page()

    # -------------------------------------------------------- dashboard ----
    @app.get("/", include_in_schema=False)
    def front():
        """Orvima Chat. An install without its pages gets the control page instead."""
        if not webchat.mounted(app):
            return dashboard()
        # An empty token tells the chat it is on its owner's own Orvima. With a password set, it has to ask for it.
        return RedirectResponse("/chat/" if configured_token() else "/chat/#token=")

    @app.get("/control", include_in_schema=False)
    def dashboard():
        """The control page: watch sessions live, pause, cancel, approve.

        For people who want the details behind the chat. Like the phone page it adds
        no authority over the endpoints it calls; unlike the phone page it can
        drive the agent loop (pause/resume/cancel are token-guarded).
        """
        from .dashboard import dashboard_page  # noqa: PLC0415 - keeps the page optional to import

        return dashboard_page()

    @app.get("/hud", include_in_schema=False)
    def hud():
        """Wispr-style ambient floating HUD served locally."""
        from .hud import hud_page  # noqa: PLC0415

        return hud_page()

    # ------------------------------------------------------------ owner ----
    @app.get("/owner", include_in_schema=False)
    def owner():
        """The operator's analytics page, gated by a passphrase.

        Served from orvima so unlocking the owner's numbers does not depend on a
        third-party script. The analytics themselves are behind
        `/api/owner/analytics`, which requires the passphrase in a header.
        """
        from .owner import owner_page  # noqa: PLC0415 - keeps the page optional to import

        return owner_page()

    @app.get("/api/owner/analytics", include_in_schema=False)
    def owner_analytics(request: Request) -> dict:
        """Measured facts about this install, for the operator alone.

        Passphrase-gated: presented in the `X-Orvima-Owner` header (a URL would
        land in logs and history), compared constant-time against the stored
        verifier or the `ORVIMA_OWNER_PASSPHRASE` override.
        """
        from .owner import OWNER_HEADER, collect_analytics, verify_passphrase  # noqa: PLC0415

        offered = request.headers.get(OWNER_HEADER)
        if not verify_passphrase(offered):
            raise HTTPException(status_code=403, detail="wrong or missing owner passphrase")
        return {
            "ok": True,
            **collect_analytics(store, get_gate(), _STARTED, __version__),
        }

    # ------------------------------------------------------- approvals ----
    @app.get("/api/approvals")
    def list_approvals(
        session_id: str | None = None,
        gate: bool = Query(default=False),
    ) -> dict:
        """The pending approval queue.

        `gate=1` includes gate health. Optional because the existing UI polls
        this without it, and a parameter that changes the response shape should
        be asked for rather than imposed.

        Expiry is applied here, at the boundary that hands the queue to a human.
        A request past its TTL can no longer be answered - `resolve()` drops it
        and returns None - so listing one would put a live-looking decision in
        front of a human whose tap silently does nothing. Sweeping here keeps
        `pending()` a pure read, so the agent's own wait loop and this endpoint
        cannot race each other over who removes the request.
        """
        active = get_gate()
        if active is None:
            return {"ok": True, "approvals": [], "gate": "disabled"}
        active.expire_stale()
        body = {"ok": True, "approvals": [r.public() for r in active.pending(session_id)]}
        if gate:
            body.update(_gate_health(active))
        return body

    @app.post("/api/approvals/{request_id}", dependencies=[Depends(_require_owner)])
    def answer_approval(request_id: str, body: Approval) -> dict:
        """Resolve a pending approval.

        Token-guarded because this is the endpoint that spends money. On
        loopback with no token configured it stays open, which is the point of
        the loopback default; `cli.check_bind` refuses to be reachable from
        anywhere else unless a token is set.
        """
        active = get_gate()
        if active is None:
            raise HTTPException(status_code=503, detail="sentinel gate disabled")
        request = active.resolve(request_id, body.approved)
        if request is None:
            raise HTTPException(status_code=404, detail=f"unknown request {request_id!r}")
        sess = store.get(request.session_id)
        if sess._loop is not None:
            sess._loop.resolve_approval(request_id, body.approved)
        if body.note:
            sess.log("approval_note", request_id=request_id, note=body.note)
        return {"ok": True, "approved": body.approved, "tool": request.tool}

    @app.get("/api/gate/stats")
    def gate_stats(rebuild: bool = Query(default=False)) -> dict:
        """Gate health. `available: false` means Sentinel is not importable.

        That state is safe but not useful - every action will be gated - so it is
        reported plainly here rather than showing up as unexplained prompts.
        """
        # A new gate does not know the questions the old one is waiting on, so nobody could answer them.
        waiting = _gate is not None and bool(_gate.pending())
        active = get_gate(rebuild=rebuild and not waiting)
        if active is None:
            return {"ok": True, "gate": gate_status(), "available": False}
        # Spread from the shared builder so this endpoint cannot report a
        # different state for the same gate than /api/approvals?gate=1 does.
        return {
            "ok": True,
            **_gate_health(active),
            "stats": active.snapshot_stats(),
        }

    @app.post("/api/sessions/{session_id}/control", dependencies=[Depends(_require_owner)])
    def control(session_id: str, body: Control) -> dict:
        # Guarded because `cancel` unblocks a run that is waiting on an approval,
        # so an unguarded caller could drive the run's control flow remotely.
        sess = store.get(session_id)
        if body.action != "cancel" and sess.status in ("cancelled", "done", "denied", "error"):
            pass  # over: "resume" would bring a cancelled run back
        elif body.action == "pause":
            sess.pause()
        elif body.action == "cancel":
            # Unblocks a run that is waiting on an approval, so "cancel" is not
            # a polite request the agent loop can ignore forever.
            sess.status = "cancelled"
            sess.bus.emit({"type": "status", "status": sess.status})
        else:
            sess.resume()
        return {"ok": True, "status": sess.status}

    # -------------------------------------------------------- direct tools ----
    @app.post("/api/sessions/{session_id}/tools", dependencies=[Depends(_require_owner)])
    def run_tool(session_id: str, body: ToolCall) -> dict:
        """Run one browse tool directly.

        Guarded for the same reason as the approval endpoint: this drives a real
        logged-in browser, so an open version of it is an open version of the
        account.
        """
        sess = store.get(session_id)
        try:
            result = call_tool(sess.browser, body.tool, body.args)
        except OrvimaError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sess.log("manual_tool", tool=body.tool, args=body.args, result=result)
        sess.maybe_frame(force=True)
        return result

    # ---------------------------------------------- IDE workbench endpoints ----
    @app.get("/api/errands")
    def list_errands() -> dict:
        from pathlib import Path  # noqa: PLC0415

        from .errands.recipes import load_dir  # noqa: PLC0415

        recipe_dir = Path(os.environ.get("ORVIMA_RECIPES_DIR", Path.home() / ".orvima" / "recipes"))
        if not recipe_dir.exists():
            return {"ok": True, "recipes": [], "directory": str(recipe_dir)}
        recipes_out = []
        for errand in load_dir(recipe_dir):
            recipes_out.append(
                {
                    "name": errand.name,
                    "description": errand.description,
                    "triggers": list(errand.triggers),
                    "tags": list(errand.tags),
                    "match_threshold": errand.match_threshold,
                    "preconditions": [p.id for p in errand.preconditions],
                    "steps": [
                        {
                            "id": s.id,
                            "tool": s.tool,
                            "args": dict(s.args),
                            "intent": s.intent,
                            "expect": list(s.expect),
                            "gated": s.gated,
                        }
                        for s in errand.steps
                    ],
                }
            )
        return {"ok": True, "recipes": recipes_out, "directory": str(recipe_dir)}

    @app.post("/api/errands", dependencies=[Depends(_require_owner)])
    def save_errand(body: SaveRecipeRequest) -> dict:
        from pathlib import Path  # noqa: PLC0415

        from .errands.recipes import errand_from_dict  # noqa: PLC0415
        from .learner import _slug  # noqa: PLC0415

        try:
            errand = errand_from_dict(body.recipe)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        recipe_dir = Path(os.environ.get("ORVIMA_RECIPES_DIR", Path.home() / ".orvima" / "recipes"))
        recipe_dir.mkdir(parents=True, exist_ok=True)
        dst = recipe_dir / f"{_slug(errand.name)}.json"
        dst.write_text(json.dumps(body.recipe, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return {"ok": True, "name": errand.name, "path": str(dst)}

    @app.post("/api/sentinel/evaluate")
    def evaluate_sentinel(body: SentinelEvalRequest) -> dict:
        gate = get_gate()
        if gate is None:
            return {
                "ok": True,
                "gate_status": gate_status(),
                "allowed": True,
                "risk": "low",
                "reason": "Sentinel gate disabled.",
                "confidence": 0.0,
                "probability": 0.0,
                "degraded": False,
            }
        res = gate.check(
            body.tool,
            body.args,
            revalidate=True,
            plan=body.plan,
            user_requested=body.user_requested,
        )
        return {
            "ok": True,
            "gate_status": gate_status(),
            "allowed": bool(res.allowed),
            "risk": str(res.risk),
            "reason": str(res.reason),
            "confidence": float(getattr(res, "confidence", 0.0)),
            "probability": float(getattr(res, "probability", 0.0)),
            "degraded": bool(getattr(res, "degraded", False)),
        }

    @app.get("/api/traces")
    def list_traces() -> dict:
        from pathlib import Path  # noqa: PLC0415

        trace_dir = Path(os.environ.get("ORVIMA_TRACE_DIR", Path.home() / ".orvima" / "traces"))
        if not trace_dir.exists():
            return {"ok": True, "traces": [], "directory": str(trace_dir)}
        files = sorted(trace_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:30]
        return {
            "ok": True,
            "directory": str(trace_dir),
            "traces": [
                {"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime}
                for p in files
            ],
        }

    @app.get("/api/traces/{trace_name}")
    def inspect_trace(trace_name: str) -> dict:
        from pathlib import Path  # noqa: PLC0415

        from . import trace as _trace  # noqa: PLC0415
        from .flight_recorder import build_timeline  # noqa: PLC0415

        if "/" in trace_name or "\\" in trace_name or ".." in trace_name or not trace_name.endswith(".jsonl"):
            raise HTTPException(status_code=400, detail="invalid trace filename")
        trace_dir = Path(os.environ.get("ORVIMA_TRACE_DIR", Path.home() / ".orvima" / "traces"))
        target = trace_dir / trace_name
        if not target.exists():
            raise HTTPException(status_code=404, detail="trace not found")
        events = _trace.read_trace(target)
        return {
            "ok": True,
            "name": trace_name,
            "chain_problems": _trace.verify_chain(events),
            "audit": _trace.audit(events),
            "timeline": build_timeline(events),
        }

    @app.get("/api/brain")
    def brain_status() -> dict:
        from .media import media_capabilities  # noqa: PLC0415
        from .planner import _bhaasm_available, _ollama_available, _ollama_models  # noqa: PLC0415

        llm_ok = bool(os.environ.get("ORVIMA_LLM_BASE") or os.environ.get("ORVIMA_LLM_KEY"))
        ollama_url, ollama_model = _ollama_available()
        ollama_models = _ollama_models()
        bhaasm_url, bhaasm_model = _bhaasm_available()
        bhaasm_ckpt = os.environ.get("ORVIMA_BHAASM_CHECKPOINT", "")
        caps = media_capabilities()
        return {
            "ok": True,
            "mode": _default_session_mode(),
            "tools_count": len(TOOL_NAMES),
            "llm": {"configured": llm_ok, "model": os.environ.get("ORVIMA_LLM_MODEL", "gpt-4o-mini")},
            "ollama": {"url": ollama_url, "model": ollama_model, "models": ollama_models} if ollama_url else None,
            "ollama_models": ollama_models,
            "bhaasm": {
                "configured": bool(bhaasm_url or bhaasm_ckpt),
                "url": bhaasm_url or None,
                "model": bhaasm_model or None,
                "checkpoint": bool(bhaasm_ckpt),
            },
            "capabilities": caps.get("host"),
            "media_worker": caps.get("worker_url"),
        }

    register_voice_and_chat_routes(app)
    register_device_routes(app)
    register_crew_routes(app, store, judge_session)
    register_live_routes(app)
    register_meeting_routes(app)
    register_work_routes(app)
    register_sun_routes(app)
    register_phone_routes(app)

    @app.exception_handler(OrvimaError)
    async def orvima_error_handler(_req, exc: OrvimaError):
        return Response(json.dumps({"ok": False, "error": str(exc)}), status_code=400)

    return app


def _public(sess) -> dict:
    return {
        "id": sess.id,
        "mode": sess.mode,
        "status": sess.status,
        "goal": sess.goal,
        "start_url": sess.start_url,
        "created": sess.created,
        "steps": len([t for t in sess.transcript if t["kind"] == "tool_result"]),
    }


def _sse(data: dict) -> dict:
    return {"data": json.dumps(data)}


async def _yield_() -> None:  # pragma: no cover - union of await points
    import asyncio

    await asyncio.sleep(0.1)


app = create_app()
