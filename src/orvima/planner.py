"""Step planners: decide *the next single action* from goal + what happened.

The loop in :mod:`orvima.agent` calls ``decide`` after every step with a
history of tool calls/results plus the last page snapshot, until the planner
says ``{"done": true, "summary": "..."}`` (or max_steps is hit). This makes
the agent genuinely adaptive: it re-plans from what the page actually shows,
so it can do *anything on the web*, not just pre-scripted flows.
"""

from __future__ import annotations

import base64
import inspect
import io
import json
import os
import re
import time
from collections.abc import Callable
from typing import Any

from . import tools
from .agent import _redact_sensitive
from .browser_helpers import nobody_there
from .context import render_transcript
from .errors import NoAnswerError, ai_trouble

#: Steps a model may name beyond the next one.
MAX_THEN = 7
MAX_SNAPSHOT_ITEMS = 40
MAX_SNAPSHOT_BODY = 1200
DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-6"
#: Model calls one decision may take, counting retries and corrections.
MAX_DECIDE_TRIES = 4
#: Waits before retrying a provider that is busy or unreachable, in seconds.
RETRY_WAITS = (1.0, 3.0, 8.0)
_RETRY_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504, 529})


#: Told to a model that was meant to get a screenshot but cannot take one.
_BLIND_NOTE = (
    "\n\nYou cannot see the screen: this model takes no images. Never guess where something is, "
    "so do not click by x and y. Open apps, type and use keyboard shortcuts instead, and if the goal "
    "needs seeing the screen, reply done with \"failed\": true and say it needs a model that can read images. "
    "Otherwise carry on to the end. You cannot check the result either: in the summary say which "
    "keys and text you sent, not that it worked."
)


def _picture_size(image_b64: str) -> tuple[int, int] | None:
    try:
        from PIL import Image

        return Image.open(io.BytesIO(base64.b64decode(image_b64))).size
    except Exception:
        return None


def _image_mime(image_b64: str) -> str:
    """The real type of an encoded screenshot. Claude refuses a wrong label.

    Desktop frames are JPEG and phone ones PNG; base64 of a JPEG starts "/9j/".
    """
    return "image/jpeg" if image_b64.startswith("/9j/") else "image/png"


class PlannerReplyError(RuntimeError):
    """The model answered, but not with one usable action."""


def _tool_usage(name: str) -> str:
    """`browse_type(text, selector?, ref?)`, read from the function itself.

    With names alone the model has to guess what each argument is called.
    """
    fn = getattr(tools, f"tool_{name}", None)
    if fn is None and name.startswith("android_"):
        from . import android

        fn = getattr(android, name, None)
    elif fn is None and name.startswith("desktop_"):
        from . import remote_desktop

        fn = next((t for t in remote_desktop.REMOTE_TOOLS if t.__name__ == name), None)
    elif fn is None and name.startswith("screen_"):
        from . import screen_draw

        fn = getattr(screen_draw, name, None)
    if fn is None:
        return name
    parts = []
    for p in inspect.signature(fn).parameters.values():
        # Filled in by the loop, or not something a model should reach for.
        if p.name in ("browser", "device", "peer_id") or p.name.startswith("_"):
            continue
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        parts.append(p.name if p.default is p.empty else f"{p.name}?")
    return f"{name}({', '.join(parts)})"


class Planner:
    """Interface: return one action or a done-summary per call."""

    def decide(self, goal: str, history: list[dict]) -> dict:
        raise NotImplementedError

    @staticmethod
    def toolset() -> str:
        return ", ".join(sorted(tools.TOOL_NAMES))


class DemoPlanner(Planner):
    """Deterministic offline planner over the acme.dev simulator."""

    def decide(self, goal: str, history: list[dict]) -> dict:
        g = goal.lower()
        if any(k in g for k in ("contact", "message", "support", "email")):
            plan = [
                {"tool": "browse_navigate", "args": {"url": "https://acme.dev/contact"}},
                {"tool": "browse_fill", "args": {"selector": "input[name=name]", "text": "Orvima"}},
                {"tool": "browse_fill", "args": {"selector": "input[name=email]", "text": "hello@orvima.dev"}},
                {"tool": "browse_fill", "args": {"selector": "textarea[name=message]", "text": goal}},
                {"tool": "browse_click", "args": {"selector": "button:has-text('Send')"}},
                {"tool": "browse_wait", "args": {"ms": 400}},
                {"tool": "browse_snapshot", "args": {}},
                {"tool": "browse_list_tabs", "args": {}},
            ]
        elif any(k in g for k in ("product", "bolt", "anchor", "shop", "cutter", "price")):
            plan = [
                {"tool": "browse_navigate", "args": {"url": "https://acme.dev/products"}},
                {"tool": "browse_snapshot", "args": {}},
                {"tool": "browse_extract", "args": {"selector": "body"}},
                {"tool": "browse_open_tab", "args": {"url": "https://acme.dev"}},
                {"tool": "browse_list_tabs", "args": {}},
                {"tool": "browse_switch_tab", "args": {"index": 0}},
            ]
        else:
            plan = [
                {"tool": "browse_navigate", "args": {"url": "https://acme.dev"}},
                {"tool": "browse_snapshot", "args": {}},
            ]
        idx = len([h for h in history if h.get("kind") == "tool"])
        if idx >= len(plan):
            return {"done": True, "summary": "Finished the offline demo run."}
        return {"tool": plan[idx]["tool"], "args": plan[idx]["args"]}


#: How long to remember which AIs run on this computer. Looking takes up to half a second, and each message looked.
LOCAL_SECONDS = 20.0
_local_seen: dict[str, tuple[float, Any]] = {}


def forget_local() -> None:
    """Look again for the AIs on this computer: one of them did not answer."""
    _local_seen.clear()


def _lately(what: str, look: Callable[[], Any]) -> Any:
    seen = _local_seen.get(what)
    if seen and seen[0] > time.monotonic():
        return seen[1]
    found = look()
    _local_seen[what] = (time.monotonic() + LOCAL_SECONDS, found)
    return found


def _ollama_models() -> list[str]:
    """Return list of installed Ollama model tags on localhost:11434."""
    return list(_lately("ollama", _look_for_ollama))


def _look_for_ollama() -> list[str]:
    import httpx

    try:
        if nobody_there("http://127.0.0.1:11434"):
            return []
        r = httpx.get("http://127.0.0.1:11434/api/tags", timeout=2.0)
        if r.status_code == 200:
            tags = r.json().get("models", [])
            return [str(t.get("name", "")) for t in tags if t.get("name")]
    except Exception:
        pass
    return []


def _ollama_available() -> tuple[str, str]:
    """Probe local Ollama. Returns (base_url, preferred_model) if available, else ("", "")."""
    names = _ollama_models()
    if not names:
        return "", ""
    model = next((n for n in names if "bhaasm" in n.lower()), names[0])
    return "http://127.0.0.1:11434/v1", model


def _bhaasm_available() -> tuple[str, str]:
    """Probe configured Bhaasm / local llama-server OpenAI-compatible endpoint.

    Returns (base_url, model) if reachable, else ("", "").
    """
    asked = os.environ.get("ORVIMA_BHAASM_URL", ""), os.environ.get("ORVIMA_BHAASM_MODEL", "")
    return _lately(f"bhaasm {asked}", _look_for_bhaasm)


def _look_for_bhaasm() -> tuple[str, str]:
    import httpx

    raw = os.environ.get("ORVIMA_BHAASM_URL", "").strip()
    candidates = [raw] if raw else ["http://127.0.0.1:8765/v1"]
    model = os.environ.get("ORVIMA_BHAASM_MODEL", "bhaasm-2.2b")
    for base in candidates:
        base_clean = base.rstrip("/")
        if not base_clean.endswith("/v1"):
            v1_url = base_clean + "/v1"
        else:
            v1_url = base_clean
        try:
            if nobody_there(v1_url):
                raise ConnectionError(v1_url)
            r = httpx.get(f"{v1_url}/models", timeout=1.5)
            if r.status_code == 200:
                data = r.json().get("data", [])
                if data and isinstance(data, list):
                    model = data[0].get("id", model)
                return v1_url, model
        except Exception:
            if raw:
                return v1_url, model
    return "", ""


GROQ_MODEL = "openai/gpt-oss-120b"


def _detect_provider(api_key: str = "", provider: str = "auto", base_url: str = "") -> tuple[str, str, str]:
    """Resolve (provider_name, default_base_url, default_model) from key or explicit flags."""
    p = (provider or "auto").strip().lower()
    key = (api_key or "").strip()
    base = (base_url or "").strip().rstrip("/")

    if p in ("gemini", "google"):
        return "gemini", base or "https://generativelanguage.googleapis.com/v1beta", "gemini-3-flash-preview"
    if p in ("anthropic", "claude"):
        return "anthropic", base or "https://api.anthropic.com/v1", DEFAULT_CLAUDE_MODEL
    if p in ("openrouter",):
        return "openai", base or "https://openrouter.ai/api/v1", "anthropic/claude-sonnet-4"
    if p in ("groq",):
        return "openai", base or "https://api.groq.com/openai/v1", GROQ_MODEL
    if p in ("openai", "openai_compatible"):
        return "openai", base or "https://api.openai.com/v1", "gpt-4o-mini"
    if p in ("ollama", "local", "gpu"):
        return "openai", base or "http://127.0.0.1:11434/v1", "qwen2.5:3b"
    if p in ("bhaasm", "pi", "pi_bhaasm"):
        return "openai", base or "http://127.0.0.1:8765/v1", "bhaasm"

    if base:
        if "generativelanguage.googleapis.com" in base:
            return "gemini", base, "gemini-3-flash-preview"
        if "api.anthropic.com" in base:
            return "anthropic", base, DEFAULT_CLAUDE_MODEL
        return "openai", base, "gpt-4o-mini"

    if key.startswith(("AIza", "AQ.")):
        return "gemini", "https://generativelanguage.googleapis.com/v1beta", "gemini-3-flash-preview"
    if key.startswith("sk-ant-"):
        return "anthropic", "https://api.anthropic.com/v1", DEFAULT_CLAUDE_MODEL
    if key.startswith("sk-or-v1-"):
        return "openai", "https://openrouter.ai/api/v1", "anthropic/claude-sonnet-4"
    if key.startswith("gsk_"):
        return "openai", "https://api.groq.com/openai/v1", GROQ_MODEL
    return "openai", "https://api.openai.com/v1", "gpt-4o-mini"


def resolve_chat_backend(
    *,
    provider: str = "auto",
    api_key: str = "",
    model: str = "",
    base_url: str = "",
) -> tuple[str, str, str, str]:
    """Resolve `(protocol, base_url, api_key, model)` for interactive chat & streaming.

    Priority in `auto` mode:
    1. Explicit `api_key` (Gemini / Claude / OpenAI / OpenRouter / Groq)
    2. Local GPU Ollama hosting `bhaasm` (fast sub-second local inference)
    3. Configured `ORVIMA_BHAASM_URL` (e.g. Raspberry Pi Bhaasm on LAN)
    4. Any other local Ollama model or `ORVIMA_LLM_KEY`
    """
    p = (provider or "auto").strip().lower()
    key = (api_key or "").strip()
    m = (model or "").strip()

    if key:
        proto, d_base, d_model = _detect_provider(key, provider=p, base_url=base_url)
        return proto, (base_url.strip().rstrip("/") or d_base), key, (m or d_model)

    if p in ("pi", "pi_bhaasm"):
        b_url, b_model = _bhaasm_available()
        if b_url:
            return "openai", b_url, "", (m or b_model or "bhaasm-v2")

    if p in ("ollama", "gpu", "local"):
        o_url, o_model = _ollama_available()
        if o_url:
            return "openai", o_url, "", (m or o_model or "bhaasm:v2.1")

    if p in ("auto", "bhaasm"):
        o_url, o_model = _ollama_available()
        if o_url and (m or "bhaasm" in o_model.lower()):
            return "openai", o_url, "", (m or o_model)
        b_url, b_model = _bhaasm_available()
        if b_url:
            return "openai", b_url, "", (m or b_model or "bhaasm-v2")
        if o_url:
            return "openai", o_url, "", (m or o_model)

    if m:
        o_url, _o_model = _ollama_available()
        if o_url and m in _ollama_models():
            return "openai", o_url, "", m

    env_base = os.environ.get("ORVIMA_LLM_BASE", "").strip()
    env_key = os.environ.get("ORVIMA_LLM_KEY", "").strip() or ("none" if env_base else "")
    if env_key:
        env_model = os.environ.get("ORVIMA_LLM_MODEL", "").strip()
        env_prov = os.environ.get("ORVIMA_LLM_PROVIDER", "auto").strip()
        proto, d_base, d_model = _detect_provider(env_key, provider=env_prov, base_url=env_base)
        return proto, (env_base or d_base), env_key, (m or env_model or d_model)

    return "", "", "", ""


def make_planner(
    mode: str = "real",
    *,
    api_key: str = "",
    provider: str = "auto",
    model: str = "",
    base_url: str = "",
    allowed_tools: set[str] | frozenset[str] | None = None,
    system_prompt: str | None = None,
) -> Planner:
    """Build a Planner from explicit credentials, env vars (Gemini/Claude/OpenAI/etc.), Bhaasm, or Ollama."""
    if mode == "demo":
        return DemoPlanner()

    explicit_key = (api_key or "").strip()
    if explicit_key:
        prov, d_base, d_model = _detect_provider(explicit_key, provider=provider, base_url=base_url)
        return LLMPlanner(
            base=d_base,
            key=explicit_key,
            model=model.strip() or d_model,
            provider=prov,
            structured_json=(prov in ("openai", "gemini")),
            allowed_tools=allowed_tools,
            system_prompt=system_prompt,
        )

    req_prov = (provider or "auto").strip().lower()
    req_base = (base_url or "").strip().rstrip("/")
    req_model = (model or "").strip()
    if req_prov in ("ollama", "local", "gpu") or (req_base and "11434" in req_base):
        ollama_base, ollama_model = _ollama_available()
        eff_base = req_base or ollama_base or "http://127.0.0.1:11434/v1"
        eff_model = req_model or ollama_model or "qwen2.5:3b"
        return LLMPlanner(
            base=eff_base,
            key="ollama",
            model=eff_model,
            provider="openai",
            structured_json=True,
            allowed_tools=allowed_tools,
            system_prompt=system_prompt,
        )
    if req_prov in ("bhaasm", "pi", "pi_bhaasm"):
        b_base, b_model = _bhaasm_available()
        eff_base = req_base or b_base
        if eff_base:
            return LLMPlanner(
                base=eff_base,
                key="bhaasm-local",
                model=req_model or b_model or "bhaasm",
                provider="openai",
                structured_json=True,
                allowed_tools=allowed_tools,
                system_prompt=system_prompt,
            )

    env_base = os.environ.get("ORVIMA_LLM_BASE", "").strip()
    # A model on this computer needs no key, and what was meant for it must not go to an online one instead.
    env_key = os.environ.get("ORVIMA_LLM_KEY", "").strip() or ("none" if env_base else "")
    env_model = os.environ.get("ORVIMA_LLM_MODEL", "").strip()
    env_prov = os.environ.get("ORVIMA_LLM_PROVIDER", "auto").strip()
    if env_key:
        prov, d_base, d_model = _detect_provider(env_key, provider=env_prov, base_url=env_base)
        return LLMPlanner(
            base=env_base or d_base,
            key=env_key,
            model=req_model or env_model or d_model,
            provider=prov,
            structured_json=(prov in ("openai", "gemini")),
            allowed_tools=allowed_tools,
            system_prompt=system_prompt,
        )

    from . import pool  # noqa: PLC0415 - pool builds on this module

    if not req_model and any(pool.saved_key(s) for s in pool.SERVICES):
        options = {"allowed_tools": allowed_tools, "system_prompt": system_prompt}
        return pool.PoolPlanner(pool.shared_pool(), **options)

    gemini_key = (
        os.environ.get("ORVIMA_GEMINI_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or ""
    ).strip()
    if gemini_key:
        return LLMPlanner(
            base="https://generativelanguage.googleapis.com/v1beta",
            key=gemini_key,
            model=req_model or env_model or os.environ.get("ORVIMA_GEMINI_MODEL", "gemini-3.5-flash-lite"),
            provider="gemini",
            structured_json=True,
            allowed_tools=allowed_tools,
            system_prompt=system_prompt,
        )

    claude_key = (
        os.environ.get("ORVIMA_CLAUDE_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("CLAUDE_API_KEY")
        or ""
    ).strip()
    if claude_key:
        return LLMPlanner(
            base="https://api.anthropic.com/v1",
            key=claude_key,
            model=req_model or env_model or os.environ.get("ORVIMA_CLAUDE_MODEL", DEFAULT_CLAUDE_MODEL),
            provider="anthropic",
            structured_json=False,
            allowed_tools=allowed_tools,
            system_prompt=system_prompt,
        )

    for env_name in ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY"):
        cand = os.environ.get(env_name, "").strip()
        if cand:
            prov, d_base, d_model = _detect_provider(cand)
            return LLMPlanner(
                base=d_base,
                key=cand,
                model=req_model or env_model or d_model,
                provider=prov,
                structured_json=True,
                allowed_tools=allowed_tools,
                system_prompt=system_prompt,
            )

    bhaasm_base, bhaasm_model = _bhaasm_available()
    if bhaasm_base:
        return LLMPlanner(
            base=bhaasm_base,
            key="bhaasm-local",
            model=bhaasm_model,
            provider="openai",
            structured_json=True,
            allowed_tools=allowed_tools,
            system_prompt=system_prompt,
        )

    ollama_base, ollama_model = _ollama_available()
    if ollama_base:
        return LLMPlanner(
            base=ollama_base,
            key="ollama",
            model=req_model or ollama_model,
            provider="openai",
            structured_json=True,
            allowed_tools=allowed_tools,
            system_prompt=system_prompt,
        )

    raise RuntimeError(
        "No AI is set up yet. Add a free key in Settings, run `orvima keys add gemini` on the "
        "Orvima computer, or start Ollama. For another service set ORVIMA_LLM_BASE and ORVIMA_LLM_KEY."
    )


def planner_for(mode: str) -> Planner:
    return make_planner(mode)


class LLMPlanner(Planner):
    """What actually makes Orvima 'do anything': an LLM reads the latest snapshot
    and history and names the next single tool call or says it is done."""

    #: Ask the agent loop to attach the page as each action left it.
    wants_page = True

    def __init__(
        self,
        *,
        base: str,
        key: str,
        model: str,
        provider: str = "openai",
        structured_json: bool = False,
        allowed_tools: set[str] | frozenset[str] | None = None,
        system_prompt: str | None = None,
    ):
        self._base = base.rstrip("/")
        self._url = self._base + "/chat/completions"
        self._key = key
        self._model = model
        self._provider = provider
        self._structured_json = structured_json
        self._allowed_tools = frozenset(allowed_tools) if allowed_tools is not None else frozenset(tools.TOOL_NAMES)
        self._system = system_prompt or self._SYSTEM
        #: The model pool narrows these: it moves on instead of waiting.
        self.tries = MAX_DECIDE_TRIES
        self.timeout = 120.0
        self.same_model_only = False
        self.quick = False
        #: Whether to send pictures at all. Local models are never sent any.
        self.sees = True
        #: More options for this one model, such as not to think out loud.
        self.extra: dict[str, Any] = {}

    _SYSTEM = (
        "You are the step-planner for Orvima, a self-hosted browser agent. "
        "Given the goal, the running history, and a snapshot of the current page, "
        "return ONLY one JSON object with either "
        '{"tool": "<name>", "args": {...}} (one action to execute now) or '
        '{"done": true, "summary": "short result"} once the goal is met or safely '
        'impossible; add "failed": true to it if the goal was not reached. Rules:'
        " prefer snapshot over dump_html; after mutating a page "
        "(click/submit) wait before verifying; one action per step; never invent "
        "selectors that are not in the snapshot or history — snapshot first if "
        "unsure; keep working until done."
    )

    def _call_openai(self, sys_text: str, user_text: str, image_b64: str | None) -> str:
        import httpx

        is_local = (
            self._key in ("bhaasm-local", "ollama")
            or "127.0.0.1:11434" in self._url
            or "localhost:11434" in self._url
        )
        user_content: str | list[dict]
        if image_b64 and self.sees and not is_local:
            user_content = [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url": {"url": f"data:{_image_mime(image_b64)};base64,{image_b64}"}},
            ]
        else:
            user_content = user_text + (_BLIND_NOTE if image_b64 else "")
        payload: dict = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": sys_text},
                {"role": "user", "content": user_content},
            ],
        }
        if self._key == "ollama" or ":11434/" in self._url:
            payload["think"] = False
            payload["keep_alive"] = "30m"
            payload["options"] = {"num_ctx": 8192}
        if self._structured_json:
            payload["response_format"] = {"type": "json_object"}
        payload.update(self.extra)
        headers = {"Authorization": f"Bearer {self._key}"}
        resp = httpx.post(self._url, headers=headers, json=payload, timeout=self.timeout)
        if getattr(resp, "status_code", 200) in (400, 404, 415, 422):
            # Not every model behind this protocol takes every option. Drop the
            # ones the server names and ask once more.
            said = str(getattr(resp, "text", ""))
            options = ("temperature", "response_format", "think", "options", "keep_alive", *self.extra)
            rejected = [k for k in options if k in said]
            changed = [payload.pop(k, None) for k in rejected]
            if isinstance(user_content, list) and "image" in said.lower():
                payload["messages"][1]["content"] = user_text + _BLIND_NOTE
                changed.append(True)
            if any(c is not None for c in changed):
                resp = httpx.post(self._url, headers=headers, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if not choices or not isinstance(choices, list):
            raise RuntimeError(f"planner returned no choices: {str(data)[:200]}")
        msg = choices[0].get("message") or {}
        raw = msg.get("content") or msg.get("reasoning") or msg.get("reasoning_content") or ""
        return re.sub(r"<think>[\s\S]*?</think>", "", str(raw)).strip()

    def _call_gemini(self, sys_text: str, user_text: str, image_b64: str | None) -> str:
        import httpx

        parts: list[dict] = [{"text": user_text}]
        if image_b64:
            parts.append({"inline_data": {"mime_type": _image_mime(image_b64), "data": image_b64}})
        payload: dict = {
            "system_instruction": {"parts": [{"text": sys_text}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        }
        if self.quick:
            # Picking one step needs little thought: 3 s instead of 15, same answers.
            payload["generationConfig"]["thinkingConfig"] = {"thinkingLevel": "low"}
            if not self._structured_json:
                del payload["generationConfig"]["responseMimeType"]
        candidates = list(dict.fromkeys([
            self._model,
            "gemini-3.5-flash-lite",
            "gemini-3-flash-preview",
            "gemini-flash-lite-latest",
            "gemini-flash-latest",
        ]))
        if self.same_model_only:
            candidates = [self._model]
        last_exc: Exception | None = None
        for m in candidates:
            url = f"{self._base}/models/{m}:generateContent"
            # In a header, not the URL: httpx puts the URL in its error text,
            # which is logged and sent to the page.
            resp = httpx.post(url, headers={"x-goog-api-key": self._key}, json=payload, timeout=self.timeout)
            status = getattr(resp, "status_code", 200)
            if status in (404, 429, 500, 502, 503, 504):
                try:
                    resp.raise_for_status()
                except Exception as exc:
                    last_exc = exc
                time.sleep(0.25)
                continue
            resp.raise_for_status()
            reply_cands = resp.json().get("candidates") or []
            content_parts = ((reply_cands[0] if reply_cands else {}).get("content") or {}).get("parts") or []
            return "".join(str(p.get("text", "")) for p in content_parts)
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Gemini request failed across all fallback models")

    def _call_anthropic(self, sys_text: str, user_text: str, image_b64: str | None) -> str:
        import httpx

        content_blocks: list[dict] = []
        if image_b64:
            content_blocks.append({
                "type": "image",
                "source": {"type": "base64", "media_type": _image_mime(image_b64), "data": image_b64},
            })
        content_blocks.append({"type": "text", "text": user_text})
        url = f"{self._base}/messages"
        payload = {
            "model": self._model,
            # Current models think before answering and that counts here. They
            # also refuse `temperature`, so it is not sent.
            "max_tokens": 16000,
            "system": sys_text,
            "messages": [{"role": "user", "content": content_blocks}],
        }
        resp = httpx.post(
            url,
            headers={
                "x-api-key": self._key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("stop_reason") == "refusal":
            raise RuntimeError("the model declined this request")
        blocks = data.get("content") or []
        return "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")

    def decide(self, goal: str, history: list[dict], *, image_b64: str | None = None) -> dict:
        usage = "\n".join(f"- {_tool_usage(n)}" for n in sorted(self._allowed_tools))
        sys_text = f"{self._system}\nTools (arguments marked ? are optional):\n{usage}"
        size = _picture_size(image_b64) if image_b64 and "desktop_click" in self._allowed_tools else None
        transcript, last_snapshot = self._render(self._as_it_points(history, size) if size else history)
        user_chunks = [f"Goal: {goal}"]
        if transcript:
            user_chunks.append("History:\n" + transcript)
        if last_snapshot:
            user_chunks.append("Current screen/page snapshot:\n" + last_snapshot)
        if size and self.sees:
            user_chunks.append(self._how_to_point(size))
        user_text = "\n\n".join(user_chunks)

        import httpx

        prompt = user_text
        for attempt in range(self.tries):
            last = attempt == self.tries - 1
            try:
                decision = self._parse(self.reply(sys_text, prompt, image_b64), allowed_tools=self._allowed_tools)
                return self._in_pixels(decision, size) if size else decision
            except PlannerReplyError as exc:
                # Nothing has run yet, so asking again is safe.
                if last:
                    raise
                prompt = f"{user_text}\n\nYour last reply could not be used: {exc}. Reply with one JSON object only."
            except httpx.HTTPStatusError as exc:
                if last or exc.response.status_code not in _RETRY_STATUS:
                    if self.same_model_only:  # the pool reads the code itself
                        raise
                    raise NoAnswerError(ai_trouble(exc, self._base)) from exc
                time.sleep(self._retry_wait(exc.response, attempt))
            except httpx.TransportError as exc:
                if last:
                    if self.same_model_only:
                        raise
                    raise NoAnswerError(ai_trouble(exc, self._base)) from exc
                time.sleep(RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)])
        raise RuntimeError("the planner gave no answer")  # pragma: no cover - the loop returns or raises

    def reply(self, sys_text: str, user_text: str, image_b64: str | None = None) -> str:
        """One question to the provider, answered as plain text."""
        call = {"gemini": self._call_gemini, "anthropic": self._call_anthropic}.get(self._provider, self._call_openai)
        return call(sys_text, user_text, image_b64)

    @property
    def _points_on_grid(self) -> bool:
        """Google's models place things on a 0-1000 grid, whatever the picture's size."""
        return "gemini" in self._model.lower() or "gemma" in self._model.lower()

    def _how_to_point(self, size: tuple[int, int]) -> str:
        if self._points_on_grid:
            return (
                "Give x and y on a grid from 0 to 1000: x 0 is the left edge and 1000 the right, "
                "y 0 is the top and 1000 the bottom."
            )
        return f"The screenshot is {size[0]}x{size[1]}. Give x and y in its pixels, from the top left."

    def _as_it_points(self, history: list[dict], size: tuple[int, int]) -> list[dict]:
        """Earlier clicks in the unit this model answers in.

        Shown in another one, it starts to mix the two and clicks land beside the target.
        """
        if not self._points_on_grid:
            return history
        rows = []
        for row in history or []:
            args = row.get("args") or {}
            if row.get("tool") in ("desktop_click", "desktop_scroll"):
                try:
                    x, y = float(args["x"]) * 1000 / size[0], float(args["y"]) * 1000 / size[1]
                    row = {**row, "args": {**args, "x": round(x), "y": round(y)}}
                except (KeyError, TypeError, ValueError):
                    pass  # a scroll need not say where
            elif str(row.get("tool", "")).startswith("screen_"):
                from .screen_draw import in_other_units

                row = {**row, "args": in_other_units(args, 1000 / size[0], 1000 / size[1])}
            rows.append(row)
        return rows

    def _in_pixels(self, decision: dict, size: tuple[int, int]) -> dict:
        if decision.get("then"):
            decision = {**decision, "then": [self._in_pixels(row, size) for row in decision["then"]]}
        args = decision.get("args") or {}
        if self._points_on_grid and str(decision.get("tool", "")).startswith("screen_"):
            from .screen_draw import in_other_units

            return {**decision, "args": in_other_units(args, size[0] / 1000, size[1] / 1000)}
        if not self._points_on_grid or args.get("x") is None or args.get("y") is None:
            return decision
        try:
            x, y = float(args["x"]), float(args["y"])
        except (TypeError, ValueError):
            return decision
        if max(x, y) > 1000:  # already pixels
            return decision
        return {**decision, "args": {**args, "x": round(x * size[0] / 1000), "y": round(y * size[1] / 1000)}}

    @staticmethod
    def _retry_wait(response, attempt: int) -> float:
        """What the provider asked for, up to 30 s, else a growing pause."""
        try:
            return min(30.0, max(0.0, float(response.headers.get("retry-after", ""))))
        except ValueError:
            return RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)]

    @classmethod
    def _parse(cls, content: str, allowed_tools: frozenset[str] | set[str] | None = None) -> dict:
        valid = allowed_tools if allowed_tools is not None else tools.TOOL_NAMES
        text = (content or "").strip()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
            idx = text.find("{")
            while idx != -1:
                try:
                    cand, _ = json.JSONDecoder().raw_decode(text, idx)
                    if isinstance(cand, dict):
                        parsed = cand
                        break
                except json.JSONDecodeError:
                    pass
                idx = text.find("{", idx + 1)
            if parsed is None:
                raise PlannerReplyError(f"planner returned no JSON: {text[:200]!r}") from None
        if not isinstance(parsed, dict):
            raise PlannerReplyError("planner did not return a JSON object")
        if parsed.get("done"):
            finished = {"done": True, "summary": str(parsed.get("summary", "done"))}
            # Only when said outright: a run that gave up must not count as done.
            return {**finished, "failed": True} if parsed.get("failed") is True else finished
        tool = parsed.get("tool")
        if not tool or tool not in valid:
            raise PlannerReplyError(f"planner named unknown tool {tool!r}")
        raw_args = parsed.get("args") or {}
        if not isinstance(raw_args, dict):
            raise PlannerReplyError("planner args must be a JSON object")
        decision = {"tool": tool, "args": raw_args}
        then = cls._then(parsed.get("then"), valid)
        return {**decision, "then": then} if then else decision

    @staticmethod
    def _then(rows: Any, valid: Any) -> list[dict]:
        """Further steps the model was sure of, up to the first one that makes no sense."""
        steps: list[dict] = []
        for row in rows[:MAX_THEN] if isinstance(rows, list) else []:
            args = (row.get("args") or {}) if isinstance(row, dict) else None
            if not isinstance(args, dict) or row.get("tool") not in valid:
                break
            steps.append({"tool": row["tool"], "args": args})
        return steps

    @staticmethod
    def _render(history: list[dict]) -> tuple[str, str]:
        """Render history into a bounded transcript, plus the current page or phone screen."""
        last_snapshot = ""
        for row in reversed(history or []):
            if row.get("kind") != "tool":
                continue
            if row.get("page"):
                last_snapshot = LLMPlanner._snapshot_text(_redact_sensitive(row["page"]))
                break
            result = row.get("result") or {}
            if (
                result.get("ok")
                and row.get("tool") in {"snapshot", "browse_snapshot", "android_snapshot", "desktop_snapshot"}
                and result.get("items") is not None
            ):
                # Redacted before rendering, like every other page content that
                # leaves the process.
                last_snapshot = LLMPlanner._snapshot_text(_redact_sensitive(result))
                break
        return render_transcript(history, redact=_redact_sensitive), last_snapshot

    @staticmethod
    def _snapshot_text(result: dict) -> str:
        """The current page or phone screen, in the shape a planner can act on."""
        items = result.get("items") or []
        body = result.get("body") or result.get("screen_text") or ""
        parts = []
        if result.get("device"):
            parts.append(f"  Device: {result.get('device', '')} {result.get('window', '')}")
        else:
            parts.append(f"  URL: {result.get('url', '')}")
            parts.append(f"  Title: {result.get('title', '')}")
        if items:
            parts.append("  Elements: " + " | ".join(str(i) for i in items[:MAX_SNAPSHOT_ITEMS]))
        if result.get("display"):
            parts.append("  Display (information only): " + str(result["display"])[:400])
        if body:
            parts.append("  Text: " + str(body)[:MAX_SNAPSHOT_BODY])
        return "\n".join(parts)


def response_ok(data: dict) -> bool:
    """Convenience guard used by tests (kept importable without cycling)."""
    return data.get("ok") is True
