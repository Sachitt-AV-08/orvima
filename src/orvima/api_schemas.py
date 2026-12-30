"""Shared Pydantic request schemas, gate helpers, and auth guards for the Orvima API."""

from __future__ import annotations

import hmac
import os

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

from .about import FACT
from .agent import SessionStore
from .api_access import TOKEN_HEADER, configured_token, cors_origins, is_linked_phone, is_owner

DEFAULT_HOST = "127.0.0.1"
AUTH_PARAM = "token"

store = SessionStore()
_SESSION_MODE_OVERRIDE: str | None = None


def _resolve_media_worker_url() -> str:
    return (os.environ.get("ORVIMA_MEDIA_WORKER_URL") or "http://127.0.0.1:8766").strip().rstrip("/")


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


# A per-process override set by the CLI (`orvima serve --mode ...`) so that a
# server started in demo mode actually creates demo sessions without polluting
# the OS environment with ORVIMA_MODE. Readers are env-first for explicit user
# control, then this override, then a safe "real" default.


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
    provider: str = "auto"  # the AI that writes a 3D model
    model: str = ""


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
        "You are Orvima, a direct and capable assistant. Be clear, accurate and practical. "
        "Say so when you are not sure. " + FACT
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


class PhoneCallRequest(BaseModel):
    """A report to read to the owner over their linked phone."""

    text: str = Field(min_length=1, max_length=4000)
    headline: str = Field(default="Task finished", max_length=80)
    call_id: str = Field(default="", pattern=r"^[A-Za-z0-9_-]{0,64}$")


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
    max_steps: int = Field(default=25, ge=1, le=30)
    dry_run: bool = False


class SaveRecipeRequest(BaseModel):
    recipe: dict


#: Header a remote caller may present the token in. A custom header rather than
#: only `Authorization` so a phone page can read the token from a form field and
#: a CLI can use either.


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


def _require_token(request: Request) -> None:
    """FastAPI dependency guarding the endpoints that act.

    Accepts either the host loopback secret (`X-Orvima-Token` / Bearer) OR a
    valid active per-user API key (`X-API-Key: orv_...` / Bearer `orv_...`).
    A linked phone has shown its own key at the door.
    """
    if is_linked_phone(request):
        return
    from .users import QuotaExceededError, verify_and_meter_api_key  # noqa: PLC0415

    offered = request.headers.get(TOKEN_HEADER)
    authorization = request.headers.get("Authorization", "")
    bearer = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if not offered and bearer and not bearer.startswith("orv_"):
        offered = bearer

    api_key = request.headers.get("X-API-Key", "").strip()
    if not api_key and bearer.startswith("orv_"):
        api_key = bearer

    if api_key and not api_key.startswith("orv_"):
        # One key field in the web app and phone: it may hold the owner token.
        offered, api_key = offered or api_key, ""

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


def _require_owner(request: Request) -> None:
    """Guard for anything that sees or drives the owner's browser, PC or phone.

    A per-user key is not enough: accounts can be self-registered, so accepting
    one here would let anybody who signed up control the owner's machine.
    """
    if is_owner(request):
        return
    raise HTTPException(
        status_code=401,
        detail=(
            "this endpoint acts on the owner's devices; present the owner's API token in "
            f"the {TOKEN_HEADER} header (per-user orv_ keys cannot control devices)"
        ),
    )


def _refuse_custom_target(request: Request, *urls: str) -> None:
    """Only the owner may choose which URL this server connects to."""
    if any(u.strip() for u in urls) and not is_owner(request):
        raise HTTPException(status_code=403, detail="only the owner may set a custom backend URL")


def _cors_origins() -> list[str]:
    return cors_origins()
