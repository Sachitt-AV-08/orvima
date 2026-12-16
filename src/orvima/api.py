"""FastAPI app: sessions, live frames via SSE, human controls, the /browse tools."""

from __future__ import annotations

import hmac
import json
import os
import threading
import time
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from . import __version__
from .agent import AgentLoop, SessionStore
from .errors import OrvimaError
from .tools import TOOL_NAMES, call_tool

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8301

#: When the process started, so the owner page's uptime is measured from the
#: install that is actually running rather than from when the module was first
#: imported by a test.
_STARTED = time.time()

store = SessionStore()

#: Sentinel gate, shared by every session. A module-level singleton because the
#: policy and its caches are expensive to build and hold no per-session state
#: worth duplicating; only the pending-approval queue is per run.
#:
#: Built lazily. Constructing it at import time froze in whatever was importable
#: *at that moment*, which produced a gate that silently reported itself
#: unavailable and then refused every single action - a server that looked
#: healthy and prompted for everything. `:func:`get_gate` rebuilds on first use
#: and can be re-invoked after installing Sentinel without a restart.
_gate: Any | None = None
_gate_lock = threading.Lock()
_gate_session_id: str | None = None
#: One of "on", "degraded", "off". Kept distinct from `_gate is None` because
#: "a human switched this off" and "the gate failed to load" demand different
#: responses, and reporting a malfunction as a policy is how one becomes the
#: other. Surfaced by `gate_status` and the health endpoint.
_gate_status: str = "unknown"


class _RefusingResult:
    """A verdict from the stub below. Duck-types what the agent loop reads."""

    allowed = False
    pending = False
    risk = "unknown"
    reason = "the approval gate could not be loaded; refusing to auto-approve"
    confidence = 0.0
    probability = 0.0
    degraded = True
    classifier_said = None

    def as_log(self) -> dict:
        return {
            "allowed": self.allowed,
            "pending": self.pending,
            "risk": self.risk,
            "reason": self.reason,
            "confidence": self.confidence,
            "probability": self.probability,
            "degraded": self.degraded,
            "classifier_said": self.classifier_said,
        }


class _RefusingGate:
    """Stands in when the real gate cannot be imported, and refuses everything.

    Deliberately self-contained: it must work in exactly the case where
    `orvima.sentinel_gate` is the thing that is broken, so it cannot import from
    it. This is the last line of the fail-closed chain - the gate itself refuses
    when its policy is missing, and this refuses when the gate is missing.

    The alternative, which is what this replaced, was to return `None`. `None`
    means "no gate", and `_authorise` treats that as *allow everything*, so a
    syntax error in the gate module silently converted a gated agent into a fully
    autonomous one. That is the precise outcome `sentinel_gate.py` exists to
    prevent, reached by disabling the module that implements it.
    """

    def __init__(self, why: str) -> None:
        self._why = why
        self._result = _RefusingResult()
        self._result.reason = f"{self._why}; refusing to auto-approve"

    @property
    def available(self) -> bool:
        """False: this stands in for a gate that could not be built.

        `/api/gate/stats` reads it, so its absence crashed that endpoint with an
        `AttributeError` - the health check meant to explain a safe-but-degraded
        install was itself the thing that broke.
        """
        return False

    def check(self, tool, args=None, **_kw):
        return self._result

    def revalidate(self, session_id, tool, args=None, **_kw):
        """Called again after a human approves, to check the page has not moved on.

        Same verdict. There is nothing here that can be trusted to have changed
        its mind, so a human's approval cannot be laundered into permission by a
        re-check that has no policy behind it.
        """
        return self._result

    def request_approval(self, session_id, tool, args, result, snapshot=None):
        return f"unavailable-{abs(hash((session_id, tool, str(args)))):08x}"

    def pending(self, session_id=None):
        return []

    def lapsed(self, request_id) -> bool:
        """Always True: a request this gate issued can never be answered.

        `Agent._await_approval` calls `lapsed()` before it inspects `pending()`,
        because leaving the queue is ambiguous - `resolve()` pops a request too,
        so an answered one looks like a dropped one. This gate has no queue and
        no way to record an answer, so every request it hands out is dropped by
        definition.

        Without this method the waiting loop raised `AttributeError` on the
        first gated action and the whole run died with a 502 - so the default
        install, the one with no sentinel, could not fail closed at all. It
        crashed instead. Returning True makes the loop refuse immediately, which
        is the entire point of this class.
        """
        return True

    def resolve(self, request_id, approved):
        return None

    def forget_refs(self) -> None:
        return None

    def snapshot_stats(self) -> dict:
        return {"degraded": 1, "pending": 0, "reason": self._why}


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
        sid = _gate_session_id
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


# A per-process override set by the CLI (`orvima serve --mode ...`) so that a
# server started in demo mode actually creates demo sessions without polluting
# the OS environment with ORVIMA_MODE. Readers are env-first for explicit user
# control, then this override, then a safe "real" default.
_SESSION_MODE_OVERRIDE: str | None = None


def set_default_session_mode(mode: str | None) -> None:
    """Set the default mode for sessions created on this process.

    Used by `orvima serve --mode`; the API model itself stays validated.
    """
    global _SESSION_MODE_OVERRIDE
    if mode in ("demo", "real"):
        _SESSION_MODE_OVERRIDE = mode
    elif mode is None:
        _SESSION_MODE_OVERRIDE = None


def _default_session_mode() -> str:
    return os.environ.get("ORVIMA_MODE", _SESSION_MODE_OVERRIDE or "real")


class CreateSession(BaseModel):
    # real, not demo. A client that posts nothing must get a real browser, not a
    # scripted acme.dev that answers ok:true about sites it never opened.
    mode: str = Field(default_factory=_default_session_mode, pattern="^(demo|real)$")
    # Empty by default, so a session with no URL is not silently parked on a
    # fictional storefront. Set it, or let ORVIMA_START_URL decide.
    start_url: str = ""
    goal: str = ""


class RunGoal(BaseModel):
    goal: str


class ToolCall(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)


class Control(BaseModel):
    action: str = Field(pattern="^(pause|resume|cancel)$")


class Approval(BaseModel):
    approved: bool
    #: optional human note, surfaced in the transcript
    note: str = ""


class SentinelEvalRequest(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)
    plan: str = ""
    user_requested: bool = False


class MediaGenerateRequest(BaseModel):
    kind: str = Field(pattern="^(image|video|3d|cad|forma|voice)$")
    prompt: str = Field(min_length=1)
    forma_code: str = ""
    worker_url: str = ""
    caller_capabilities: dict | None = None
    prefer: str = "auto"


class UserRegisterRequest(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=6)
    name: str = ""


class UserLoginRequest(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=1)


class CreateKeyRequest(BaseModel):
    label: str = "default"
    scopes: str = "browse,brain,media"


class ChatV1Request(BaseModel):
    prompt: str = ""
    messages: list[dict[str, str]] = Field(default_factory=list)
    system: str = (
        "You are Bhaasm, Orvima's direct, unfiltered, capable AI assistant. Be clear, accurate, and practical."
    )
    provider: str = "auto"
    model: str = ""
    base_url: str = ""
    max_tokens: int = Field(default=768, ge=16, le=4096)
    temperature: float = Field(default=0.4, ge=0.0, le=1.5)


class AndroidConnectRequest(BaseModel):
    host: str = Field(min_length=3)


class AndroidActionRequest(BaseModel):
    tool: str = Field(min_length=1)
    args: dict = Field(default_factory=dict)
    device: str = ""


class AndroidRunRequest(BaseModel):
    goal: str = Field(min_length=1)
    device: str = ""
    api_key: str = ""
    provider: str = "auto"
    model: str = ""
    base_url: str = ""
    include_vision: bool = False
    max_steps: int = Field(default=12, ge=1, le=30)


class RemoteInputRequest(BaseModel):
    action: str = Field(min_length=1)
    params: dict = Field(default_factory=dict)


class RemoteBrainRequest(BaseModel):
    peer_id: str = "local:desktop"
    goal: str = Field(min_length=1)
    api_key: str = ""
    provider: str = "auto"
    model: str = ""
    base_url: str = ""
    max_steps: int = Field(default=10, ge=1, le=30)
    dry_run: bool = False


class SaveRecipeRequest(BaseModel):
    recipe: dict


#: Header a remote caller may present the token in. A custom header rather than
#: only `Authorization` so a phone page can read the token from a form field and
#: a CLI can use either.
TOKEN_HEADER = "X-Orvima-Token"


def configured_token() -> str | None:
    """The API token, or None when none is set.

    A blank or whitespace-only value counts as unset. A shell variable that
    expanded to nothing is the common way to end up with a token that is present
    in the environment but carries no secret, and treating that as configured
    would hand out an endpoint anyone could open.
    """
    raw = os.environ.get("ORVIMA_API_TOKEN", "")
    return raw.strip() or None


def token_ok(offered: str | None) -> bool:
    """Whether `offered` is the configured token.

    With no token configured this is True for anything, because the loopback
    default has to work with zero setup - and because `create_app` refuses to
    build an app bound anywhere but loopback in that state. The safety lives in
    that refusal, not here: an open endpoint on a machine's own loopback
    interface has no trust boundary to cross, while an open one on a network
    does, and the network case is prevented from existing.

    The moment a token *is* configured it is required, and compared with
    `compare_digest` rather than `==`. A short-circuiting compare returns as soon
    as it finds a difference, which leaks the secret one character at a time to
    anyone able to time the response.
    """
    expected = configured_token()
    if not expected:
        return True
    if not offered:
        return False
    return hmac.compare_digest(offered, expected)


def _positive_ttl(active) -> float | None:
    """The gate's approval TTL, or None when it has no expiry.

    0 and negative values are orvima's "no expiry" sentinel rather than a real
    deadline, so they become None instead of travelling to the client as a
    number that reads as "the deadline has already passed".
    """
    ttl = getattr(active, "approval_ttl", None)
    return ttl if isinstance(ttl, (int, float)) and ttl > 0 else None


def _gate_health(active: Any | None) -> dict:
    """Gate health, in the shape both the UI and the phone page read.

    Split out of the endpoint so `gate=1` and `/api/gate/stats` cannot drift
    into reporting different states for the same gate.
    """
    if active is None:
        return {"gate": gate_status(), "available": False}
    return {
        "gate": gate_status(),
        "available": active.available,
        "mode": os.environ.get("ORVIMA_SENTINEL_MODE", "off"),
        # The phone page needs the deadline to say how long a queued decision is
        # still answerable. Age alone does not say whether it is still live.
        #
        # A TTL of 0 is orvima's own sentinel for "no expiry" (`_expired`
        # returns False when it is <= 0), so it is normalised to None here.
        # Reporting 0 would read as a deadline that has already passed: a client
        # subtracting a now-moment from zero concludes everything is expired, and
        # would hide the controls on every live decision.
        "approval_ttl": _positive_ttl(active),
    }


def _require_token(request: Request) -> None:
    """FastAPI dependency guarding the endpoints that act.

    Accepts either the host loopback secret (`X-Orvima-Token` / Bearer) OR a
    valid active per-user API key (`X-API-Key: orv_...` / Bearer `orv_...`).
    """
    from .users import QuotaExceededError, verify_and_meter_api_key  # noqa: PLC0415

    offered = request.headers.get(TOKEN_HEADER)
    authorization = request.headers.get("Authorization", "")
    bearer = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if not offered and bearer and not bearer.startswith("orv_"):
        offered = bearer

    api_key = request.headers.get("X-API-Key", "").strip()
    if not api_key and bearer.startswith("orv_"):
        api_key = bearer

    if api_key:
        try:
            verified = verify_and_meter_api_key(api_key, increment=True)
        except QuotaExceededError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        if verified is not None:
            request.state.api_user = verified[0]
            request.state.api_key_usage = verified[1]
            return
        raise HTTPException(status_code=401, detail="invalid or revoked per-user API key")

    if not token_ok(offered):
        raise HTTPException(
            status_code=401,
            detail=(
                "this endpoint acts on a real browser; present the API token in "
                f"the {TOKEN_HEADER} header or a per-user X-API-Key (orv_...)"
            ),
        )


def _cors_origins() -> list[str]:
    extra = [o.strip() for o in os.environ.get("ORVIMA_CORS_ORIGINS", "").split(",") if o.strip()]
    base = [
        "https://orvima.in",
        "https://www.orvima.in",
        "http://127.0.0.1",
        "http://localhost",
        "http://127.0.0.1:8301",
        "http://localhost:3000",
    ]
    return list(dict.fromkeys([*base, *extra]))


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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.store = store

    # ----------------------------------------------------------- meta ----
    @app.get("/api/health")
    def health() -> dict:
        return {
            "ok": True,
            "version": __version__,
            "sessions": len(store.list()),
            "mode": _default_session_mode(),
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

    @app.delete("/api/sessions/{session_id}", dependencies=[Depends(_require_token)])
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
                sess.maybe_frame(force=True)
                for row in sess.transcript:
                    yield _sse({"type": "log", "row": row})
                yield _sse({"type": "status", "status": sess.status})
                while True:
                    while q:
                        yield _sse(q.pop(0))
                    await _yield_()
            finally:
                sess.bus.unsubscribe(q)

        return EventSourceResponse(gen())

    # ------------------------------------------------------------- agent ----
    @app.post("/api/sessions/{session_id}/goal", dependencies=[Depends(_require_token)])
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

        loop = AgentLoop(sess, gate=get_gate())
        sess._loop = loop
        result: dict = {}
        done = threading.Event()

        def _work() -> None:
            try:
                result.update(loop.run(body.goal))
            finally:
                done.set()

        thread = threading.Thread(target=_work, daemon=True, name=f"loop-{sess.id}")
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
        if sess.status in ("running", "awaiting_approval", "idle"):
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
    def dashboard():
        """The control dashboard: watch sessions live, pause, cancel, approve.

        Served at the root so `orvima serve` really does give you a local UI at
        `http://127.0.0.1:8301` and not just an API. Like the phone page it adds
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

    @app.post("/api/approvals/{request_id}", dependencies=[Depends(_require_token)])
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
        active = get_gate(rebuild=rebuild)
        if active is None:
            return {"ok": True, "gate": gate_status(), "available": False}
        # Spread from the shared builder so this endpoint cannot report a
        # different state for the same gate than /api/approvals?gate=1 does.
        return {
            "ok": True,
            **_gate_health(active),
            "stats": active.snapshot_stats(),
        }

    @app.post("/api/sessions/{session_id}/control", dependencies=[Depends(_require_token)])
    def control(session_id: str, body: Control) -> dict:
        # Guarded because `cancel` unblocks a run that is waiting on an approval,
        # so an unguarded caller could drive the run's control flow remotely.
        sess = store.get(session_id)
        if body.action == "pause":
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
    @app.post("/api/sessions/{session_id}/tools", dependencies=[Depends(_require_token)])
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

    @app.post("/api/errands", dependencies=[Depends(_require_token)])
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

        llm_ok = bool(os.environ.get("ORVIMA_LLM_BASE") and os.environ.get("ORVIMA_LLM_KEY"))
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

    @app.get("/api/media/capabilities")
    def get_media_capabilities(worker_url: str = "") -> dict:
        from .media import media_capabilities  # noqa: PLC0415

        return media_capabilities(worker_url=worker_url)

    @app.post("/api/media/generate", dependencies=[Depends(_require_token)])
    def generate_media_endpoint(body: MediaGenerateRequest) -> dict:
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
        file: UploadFile = File(...),
        language: str = Form("en"),
    ) -> dict:
        import io  # noqa: PLC0415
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
        file: UploadFile = File(...),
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
        file: UploadFile = File(...),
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
        import io  # noqa: PLC0415
        import httpx  # noqa: PLC0415

        worker = _resolve_media_worker_url()
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="empty audio upload")

        fname = file.filename or "audio.webm"
        ctype = file.content_type or "audio/webm"
        bhaasm_url = os.environ.get("ORVIMA_VOICE_LLM_URL") or ""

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
                    return {"ok": True, "transcript": "", "reply": "", "audio_url": None, "stt_ms": stt_ms, "llm_ms": 0.0, "tts_ms": 0.0}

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
                            gate=get_gate(),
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

    @app.post("/api/voice/converse/stream", dependencies=[Depends(_require_token)])
    async def voice_converse_stream_proxy(
        request: Request,
        file: UploadFile = File(...),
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

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(
                    f"{worker}/voice/converse",
                    files={"file": (fname, raw, ctype)},
                    data={
                        "language": language,
                        "bhaasm_url": bhaasm_url,
                        "speaker_profile": speaker_profile,
                        "history": history,
                    },
                )
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            data = resp.json()
            for key in ("audio_url", "artifact_url", "artifact_html_url"):
                val = data.get(key)
                if isinstance(val, str) and val.startswith("/artifacts/"):
                    fname_out = val.split("/artifacts/", 1)[1]
                    data[key] = f"/api/voice/artifacts/{fname_out}"
            return data
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"voice worker unavailable at {worker}: {exc}") from exc

    @app.post("/api/voice/converse/stream", dependencies=[Depends(_require_token)])
    async def voice_converse_stream_proxy(
        request: Request,
        file: UploadFile = File(...),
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

    @app.get("/api/voice/artifacts/{filename}")
    async def voice_artifact_proxy(filename: str, download: int = 0) -> Response:
        import io  # noqa: PLC0415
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
    @app.get("/api/android/devices")
    def get_android_devices() -> dict:
        from .android import android_devices  # noqa: PLC0415

        return android_devices()

    @app.post("/api/android/connect", dependencies=[Depends(_require_token)])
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

    @app.post("/api/android/action", dependencies=[Depends(_require_token)])
    def post_android_action(body: AndroidActionRequest) -> dict:
        from .android import ANDROID_TOOL_NAMES, call_android_tool  # noqa: PLC0415

        if body.tool not in ANDROID_TOOL_NAMES:
            raise HTTPException(status_code=400, detail=f"unknown android tool {body.tool!r}")
        gate = get_gate()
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

    @app.post("/api/android/run", dependencies=[Depends(_require_token)])
    def post_android_run(request: Request, body: AndroidRunRequest) -> dict:
        from .android import run_android_goal  # noqa: PLC0415

        provider_key = body.api_key or request.headers.get("X-Provider-Key", "").strip()
        try:
            return run_android_goal(
                body.goal,
                device=body.device,
                api_key=provider_key,
                provider=body.provider,
                model=body.model,
                base_url=body.base_url,
                include_vision=body.include_vision,
                max_steps=body.max_steps,
                gate=get_gate(),
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/android/daemon/status")
    def get_android_daemon_status() -> dict:
        from .android_daemon import HUB  # noqa: PLC0415

        devices = HUB.list_devices()
        return {"ok": True, "count": len(devices), "daemons": devices}

    @app.websocket("/ws/android/{device_id}")
    async def android_daemon_ws(websocket: WebSocket, device_id: str) -> None:
        import asyncio  # noqa: PLC0415

        from .android_daemon import HUB  # noqa: PLC0415
        from .users import verify_and_meter_api_key  # noqa: PLC0415

        if configured_token():
            tok = websocket.query_params.get("token") or websocket.headers.get(TOKEN_HEADER, "")
            api_key = websocket.query_params.get("api_key") or websocket.headers.get("X-API-Key", "")
            ok_tok = token_ok(tok)
            ok_user = bool(api_key and verify_and_meter_api_key(api_key, increment=False))
            if not (ok_tok or ok_user):
                await websocket.close(code=4401)
                return

        await websocket.accept()
        loop = asyncio.get_running_loop()
        HUB.register(device_id, ws=websocket, loop=loop)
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
            HUB.unregister(device_id)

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
            headers={"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "cross-origin"},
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

    @app.post("/api/remote/input/{peer_id:path}", dependencies=[Depends(_require_token)])
    def post_remote_input(peer_id: str, body: RemoteInputRequest) -> dict:
        from .remote_desktop import peer_input  # noqa: PLC0415

        return peer_input(peer_id, body.action, body.params)

    @app.post("/api/remote/brain", dependencies=[Depends(_require_token)])
    def post_remote_brain(request: Request, body: RemoteBrainRequest) -> dict:
        from .remote_desktop import run_remote_brain_goal  # noqa: PLC0415

        provider_key = body.api_key or request.headers.get("X-Provider-Key", "").strip()
        try:
            return run_remote_brain_goal(
                body.peer_id,
                body.goal,
                api_key=provider_key,
                provider=body.provider,
                model=body.model,
                base_url=body.base_url,
                max_steps=body.max_steps,
                gate=get_gate(),
                dry_run=body.dry_run,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.websocket("/ws/remote/{peer_id}")
    async def remote_peer_ws(websocket: WebSocket, peer_id: str) -> None:
        import asyncio  # noqa: PLC0415

        from .remote_desktop import REMOTE_HUB  # noqa: PLC0415
        from .users import verify_and_meter_api_key  # noqa: PLC0415

        if configured_token():
            tok = websocket.query_params.get("token") or websocket.headers.get(TOKEN_HEADER, "")
            api_key = websocket.query_params.get("api_key") or websocket.headers.get("X-API-Key", "")
            ok_tok = token_ok(tok)
            ok_user = bool(api_key and verify_and_meter_api_key(api_key, increment=False))
            if not (ok_tok or ok_user):
                await websocket.close(code=4401)
                return

        await websocket.accept()
        loop = asyncio.get_running_loop()
        REMOTE_HUB.register(peer_id, ws=websocket, loop=loop)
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
            REMOTE_HUB.unregister(peer_id)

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
