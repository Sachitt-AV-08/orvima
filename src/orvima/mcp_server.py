"""MCP server: let any MCP client drive Orvima's browser.

    orvima mcp                 # stdio (all packs, Sentinel + Trace active)
    orvima mcp --packs core    # lean browser + gate + router pack (~28 tools)
    orvima mcp --watch         # also serve live viewport + /phone UI on :8301

Client config (Claude Code / Claude Desktop / Cursor ...):
    { "mcpServers": { "orvima": { "command": "orvima", "args": ["mcp"], "type": "stdio" } } }

Every browse_* tool runs against the session's browser (real mode by default;
``--mode demo`` drives the offline simulator) and passes through SentinelGate
and TraceWriter before executing.
"""

from __future__ import annotations

import inspect
import os
import socket
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, get_type_hints

from . import (
    android,
    call_router,
    compute,
    gate,
    mail,
    media,
    prompts,
    remote_desktop,
    router,
    screen_draw,
    task_call,
    tool_annotations,
    tools,
    vision,
    voice,
    voice_call,
    whatsapp,
)
from .agent import LazyBrowser, Session, SessionStore
from .api_access import configured_token, open_approvals, without_token
from .browser import BrowserError
from .mcp_guard import McpGuard
from .sentinel_gate import MICROPHONE_TOOLS

HIDDEN = ("session", "browser", "_args", "_kw")

CORE_PACKS = frozenset({"browse", "gate", "router", "vision_browser"})
ALL_PACKS = frozenset(
    {
        "browse",
        "gate",
        "router",
        "vision_browser",
        "mail",
        "whatsapp",
        "voice",
        "voice_call",
        "voice_phone",
        "media",
        "compute",
        "vision",
        "android",
        "remote",
        "screen",
        "task_call",
    }
)


def parse_packs(packs: str | None) -> frozenset[str]:
    """Resolve a pack selector string (``all``, ``core``, or comma-separated names)."""
    raw = (packs or os.environ.get("ORVIMA_MCP_PACKS", "") or "all").strip().lower()
    if not raw or raw == "all":
        return ALL_PACKS
    if raw == "core":
        return CORE_PACKS
    chosen = {part.strip() for part in raw.split(",") if part.strip()}
    # `browse` is always included when selecting packs unless explicitly omitted.
    return frozenset(chosen & ALL_PACKS) or CORE_PACKS


#: Tools without a browser that still act on the world, so they pass the gate.
_GUARDED_TOOLS = frozenset({"mail_send", "whatsapp_send", "whatsapp_react", "voice_call_phone"}) | MICROPHONE_TOOLS


def _needs_guard(tool_name: str) -> bool:
    return tool_name in _GUARDED_TOOLS or tool_name.startswith(("desktop_", "android_", "screen_"))


def _annotations_for(tool_name: str):
    """Build `ToolAnnotations` for a tool, or None if this SDK lacks them.

    The four hints are mandatory for OpenAI's MCP directory and are what let a
    host warn a user before an action spends money. mcp 1.x had no annotations
    parameter, so the registration below probes once and falls back rather than
    pinning the project to one SDK generation.
    """
    try:
        from mcp.types import ToolAnnotations  # noqa: PLC0415
    except ImportError:
        return None

    b = tool_annotations.for_tool(tool_name)
    fields = getattr(ToolAnnotations, "model_fields", {})
    if "read_only_hint" in fields:
        return ToolAnnotations(
            title=tool_name.replace("_", " "),
            read_only_hint=b.read_only,
            destructive_hint=b.destructive,
            idempotent_hint=b.idempotent,
            open_world_hint=b.open_world,
        )
    return ToolAnnotations(
        title=tool_name.replace("_", " "),
        readOnlyHint=b.read_only,
        destructiveHint=b.destructive,
        idempotentHint=b.idempotent,
        openWorldHint=b.open_world,
    )


def _bind_callable(
    fn,
    *,
    browser: Any | None = None,
    guard: McpGuard | None = None,
    tool_name: str | None = None,
):
    """Create an introspectable wrapper around `fn` without fragile stringified types.

    Builds an untyped Python trampoline via `exec` (so the MCP SDK sees a real
    function with `__name__` and parameter defaults) and attaches resolved type
    objects via `__annotations__` and `__signature__`. This avoids `NameError` /
    `InvalidSignature` on `Union`, `Optional`, or `from __future__ import
    annotations` across Python 3.10–3.13.
    """
    name = fn.__name__
    exposed_name = tool_name or name
    sig = inspect.signature(fn)
    params = [
        p
        for p in sig.parameters.values()
        if p.name not in HIDDEN and p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
    ]

    try:
        hints = get_type_hints(fn)
    except Exception:
        hints = {}

    call_parts = []
    new_sig_params = []
    annotations: dict[str, Any] = {}
    for p in params:
        if p.default is not inspect._empty:
            call_parts.append(f"{p.name}=__defaults[{p.name!r}]")
        else:
            call_parts.append(p.name)
        ann = hints.get(p.name, inspect._empty)
        if ann is not inspect._empty:
            annotations[p.name] = ann
        new_sig_params.append(p.replace(annotation=ann))

    ret_ann = hints.get("return", sig.return_annotation)
    if ret_ann is not inspect._empty:
        annotations["return"] = ret_ann

    callsig = ", ".join(call_parts)
    arglist = ", ".join(p.name for p in params)
    if browser is not None:
        if guard is not None:
            body = (
                f"def the_tool({callsig}):\n"
                f"    return __guard.execute_browser(__tool_name, __fn, __browser, {arglist})\n"
                if arglist
                else f"def the_tool({callsig}):\n    return __guard.execute_browser(__tool_name, __fn, __browser)\n"
            )
        else:
            body = (
                f"def the_tool({callsig}):\n    return __fn(__browser, {arglist})\n"
                if arglist
                else f"def the_tool({callsig}):\n    return __fn(__browser)\n"
            )
    elif guard is not None and _needs_guard(exposed_name):
        extra = f", {arglist}" if arglist else ""
        body = f"def the_tool({callsig}):\n    return __guard.execute_tool(__tool_name, __fn{extra})\n"
    else:
        body = (
            f"def the_tool({callsig}):\n    return __clean(__fn({arglist}))\n"
            if arglist
            else f"def the_tool({callsig}):\n    return __clean(__fn())\n"
        )

    ns: dict[str, Any] = {
        "__fn": fn,
        "__browser": browser,
        "__guard": guard,
        "__clean": without_token,
        "__tool_name": exposed_name,
        "__defaults": {p.name: p.default for p in params if p.default is not inspect._empty},
    }
    exec(body, ns)  # trusted, static parameter names from our own tool defs
    tool = ns["the_tool"]
    tool.__name__ = name
    tool.__doc__ = _doc(fn)
    tool.__annotations__ = annotations
    tool.__signature__ = inspect.Signature(parameters=new_sig_params, return_annotation=ret_ann)
    return tool


def _bind(sess, fn, *, guard: McpGuard | None = None, tool_name: str | None = None):
    """Bind `fn` to `sess`'s lazy browser (and optional `McpGuard`)."""
    return _bind_callable(fn, browser=LazyBrowser(sess), guard=guard, tool_name=tool_name)


def _bind_mail(fn):
    """Bind a mail tool with no browser injection."""
    return _bind_callable(fn)


def _bind_simple(fn):
    """Bind a stateless tool with no browser injection."""
    return _bind_callable(fn)


def _register_group(
    server: Any,
    tool_list: tuple,
    *,
    strip_prefix: str = "",
    sess: Any | None = None,
    guard: McpGuard | None = None,
) -> bool:
    supports_annotations = "annotations" in inspect.signature(server.tool).parameters
    browser = LazyBrowser(sess) if sess is not None else None
    for fn in tool_list:
        tool_name = (
            fn.__name__[len(strip_prefix) :]
            if strip_prefix and fn.__name__.startswith(strip_prefix)
            else fn.__name__
        )
        bound = _bind_callable(fn, browser=browser, guard=guard, tool_name=tool_name)
        kwargs: dict[str, Any] = {"name": tool_name, "description": _doc(fn)}
        if supports_annotations:
            annotations = _annotations_for(tool_name)
            if annotations is not None:
                kwargs["annotations"] = annotations
        server.tool(**kwargs)(bound)
    return supports_annotations


def register_tools(server: Any, sess: Any, *, guard: McpGuard | None = None) -> bool:
    """Register every browse_* tool on `server`. Returns whether hints were attached."""
    return _register_group(server, tools.TOOLS, strip_prefix="tool_", sess=sess, guard=guard)


def register_mail_tools(server: Any, *, guard: McpGuard | None = None) -> bool:
    """Register every mail tool on `server`. Returns whether hints were attached."""
    return _register_group(server, mail.MAIL_TOOLS, guard=guard)


def register_module_tools(
    server: Any, tool_list: tuple, prefix: str = "", *, guard: McpGuard | None = None
) -> bool:
    """Register a module's tools on the server. Returns whether hints were attached."""
    return _register_group(server, tool_list, guard=guard)


def register_prompts(server: Any) -> bool:
    """Register all prompts on `server`. Returns whether the server accepted prompts."""
    if not hasattr(server, "prompt"):
        return False

    for p in prompts.list_prompts():
        def make_handler(prompt: dict[str, Any]):
            async def handler(arguments: dict[str, Any] | None = None) -> list[dict[str, str]]:
                return [
                    {
                        "role": "user",
                        "content": (
                            f"PROMPT: {prompt['name']}\n"
                            f"TITLE: {prompt['title']}\n"
                            f"DESCRIPTION: {prompt['description']}\n"
                            f"ARGUMENTS: {arguments or {}}"
                        ),
                    }
                ]

            return handler

        server.prompt(
            name=p["name"],
            title=p["title"],
            description=p["description"],
        )(make_handler(p))

    return True


def _listen(port: int) -> socket.socket | None:
    """A socket listening on this port of this computer, or None if another program has it."""
    listener = socket.socket()
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows otherwise lets two programs share a port
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(64)
        return listener
    except OSError:
        listener.close()
        return None


def _start_watch_dashboard(sess: Any, guard: McpGuard, port: int = 8301) -> None:
    """Start the local dashboard + /phone approval UI in a daemon thread."""
    import uvicorn  # noqa: PLC0415

    from . import api  # noqa: PLC0415

    with api.store._lock:
        api.store._sessions[sess.id] = sess
    with api._gate_lock:
        api._gate = guard.gate
        api._gate_session_id = sess.id
        api._gate_status = "off" if not getattr(guard.gate, "enabled", True) else (
            "on" if getattr(guard.gate, "available", False) else "degraded"
        )

    app = api.create_app("127.0.0.1")
    # Take the port before giving out a link to it. A second AI app gets the next free one.
    listener = _listen(port) or _listen(0)
    taken, port = port, listener.getsockname()[1]
    link = open_approvals(port)
    guard.approval_page = f"http://127.0.0.1:{port}/phone"
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True, name="orvima-mcp-watch"
    ).start()
    if port != taken:
        print(f"orvima: port {taken} is in use, so this run has its own approval page.", file=sys.stderr)
    # Only here, never on stdout or in a tool result: whoever has the link can say yes, and the AI must not.
    print(f"orvima: approve what Orvima asks about at {link}", file=sys.stderr)
    if configured_token():
        print("orvima: the page asks once for your ORVIMA_API_TOKEN.", file=sys.stderr)


def run(
    demo: bool = False,
    name: str = "orvima",
    *,
    packs: str | None = None,
    gated: bool = True,
    watch: bool = False,
    watch_port: int = 8301,
) -> int:
    """Build a session + guarded MCP server and serve on stdio. Blocks until stdin closes."""
    try:
        sess = SessionStore().create(mode="demo" if demo else "real")
    except BrowserError as exc:
        # Maths, mail, pictures, phone and PC tools need no browser. LazyBrowser
        # tries again the first time a browse_ tool is called.
        print(f"orvima: starting without a browser. {exc}", file=sys.stderr)
        sess = Session(id=str(uuid.uuid4()), mode="real", browser=None)
    guard: McpGuard | None = McpGuard(sess) if gated else None
    selected = parse_packs(packs)
    server = _server_class()(name)

    if watch and guard is not None:
        _start_watch_dashboard(sess, guard, port=watch_port)

    if "browse" in selected and not register_tools(server, sess, guard=guard):
        print(
            "orvima: this mcp SDK predates tool annotations, so readOnlyHint "
            "and destructiveHint are absent. Install mcp>=2 to get them.",
            file=sys.stderr,
        )

    if "mail" in selected and not register_mail_tools(server, guard=guard):
        print(
            "orvima: this mcp SDK predates tool annotations for mail tools.",
            file=sys.stderr,
        )

    _module_groups = [
        ("whatsapp", whatsapp.WHATSAPP_TOOLS, True),
        ("voice", voice.VOICE_TOOLS, getattr(voice, "_EDGE_AVAILABLE", True)),
        ("voice_call", voice_call.VOICE_CALL_CORE_TOOLS, getattr(voice, "_EDGE_AVAILABLE", True)),
        ("voice_phone", voice_call.VOICE_CALL_PHONE_TOOLS, True),
        ("media", media.MEDIA_TOOLS, True),
        ("compute", compute.COMPUTE_TOOLS, True),
        ("gate", gate.GATE_TOOLS, True),
        ("router", router.ROUTER_TOOLS, True),
        ("call_router", call_router.CALL_ROUTER_TOOLS, True),
        ("vision", vision.VISION_TOOLS_SIMPLE, True),
        ("android", android.ANDROID_TOOLS, True),
        ("remote", remote_desktop.REMOTE_TOOLS, True),
        ("screen", screen_draw.SCREEN_TOOLS, True),
        # Not guarded: it rings the owner's own phone and nobody else's.
        ("task_call", task_call.TASK_CALL_TOOLS, True),
    ]
    for mod_name, mod_tools, available in _module_groups:
        if mod_name not in selected:
            continue
        if not available:
            if mod_name in ("voice", "voice_call"):
                print(f"orvima: {mod_name} tools disabled. Install optional voice extras to enable.", file=sys.stderr)
            else:
                print(f"orvima: {mod_name} tools disabled. Install orvima[mcp] to enable.", file=sys.stderr)
            continue
        if not register_module_tools(server, mod_tools, guard=guard):
            print(
                f"orvima: this mcp SDK predates tool annotations for {mod_name} tools.",
                file=sys.stderr,
            )

    if "vision_browser" in selected:
        _register_group(server, vision.VISION_TOOLS_BROWSER, sess=sess, guard=guard)

    if not register_prompts(server):
        print(
            "orvima: this mcp SDK predates prompt support. Install mcp>=2 to get prompts.",
            file=sys.stderr,
        )

    if not register_resources(server, sess):
        print(
            "orvima: this mcp SDK predates resource support or resource registration failed. "
            "Tools still work; only read-only resource endpoints are missing.",
            file=sys.stderr,
        )

    import asyncio  # noqa: PLC0415

    async def _serve() -> None:
        if hasattr(server, "create_initialization_options"):
            from mcp.server.stdio import stdio_server  # noqa: PLC0415

            async with stdio_server() as (read, write):
                await server.run(read, write, server.create_initialization_options())
        else:
            await server.run_stdio_async()

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(_serve())
        return 0
    # The caller is inside an event loop of its own (a notebook, an async program): serve beside it.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="orvima-mcp") as beside:
        beside.submit(asyncio.run, _serve()).result()
    return 0


def register_resources(server: Any, sess: Any) -> bool:
    """Register read-only MCP resources backed by the live browser/session."""
    if not hasattr(server, "resource"):
        return False

    try:
        import json as _json

        def _snapshot_resource() -> str:
            try:
                snapshot = sess.browser.snapshot()
                return _json.dumps(snapshot, default=str)
            except Exception as exc:  # noqa: BLE001
                return _json.dumps({"ok": False, "error": str(exc)})

        def _screenshot_resource() -> str:
            try:
                shot = sess.browser.screenshot()
                return shot.get("png_b64", "")
            except Exception:  # noqa: BLE001
                return ""

        def _tabs_resource() -> str:
            try:
                return _json.dumps(sess.browser.list_tabs(), default=str)
            except Exception as exc:  # noqa: BLE001
                return _json.dumps({"ok": False, "error": str(exc)})

        def _transcript_resource() -> str:
            try:
                return _json.dumps(sess.transcript[-100:], default=str)
            except Exception as exc:  # noqa: BLE001
                return _json.dumps({"ok": False, "error": str(exc)})

        for name, handler, description in (
            ("orvima://current/snapshot", _snapshot_resource, "Current page snapshot"),
            ("orvima://current/screenshot", _screenshot_resource, "Base64 PNG screenshot of the current page"),
            ("orvima://tabs/list", _tabs_resource, "Open browser tabs"),
            ("orvima://session/transcript", _transcript_resource, "Recent agent action transcript for the session"),
        ):
            server.resource(name, description=description)(handler)

        return True
    except Exception as exc:  # noqa: BLE001
        print(f"orvima: MCP resource registration failed: {exc}", file=sys.stderr)
        return False


def _doc(fn) -> str:
    return inspect.getdoc(fn) or "Orvima browse tool."


def _server_class():
    try:
        from mcp.server.fastmcp import FastMCP as ServerClass  # noqa: PLC0415

        return ServerClass
    except ImportError:
        from mcp.server.mcpserver import MCPServer as ServerClass  # noqa: PLC0415

        return ServerClass
