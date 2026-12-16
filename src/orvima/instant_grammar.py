"""Sub-millisecond instant command grammar (bypasses LLM for deterministic desktop actions)."""

from __future__ import annotations

import re
from typing import Any

_PREFIX_RE = re.compile(
    r"^(?:(?:hey|hi|ok(?:ay)?)\s+orvima[\s,]+)?(?:(?:please|can\s+you|could\s+you|would\s+you)\s+)*",
    re.I,
)


def match_instant_command(text: str, *, peer_id: str = "local:desktop") -> tuple[str, dict[str, Any]] | None:
    """Match deterministic desktop commands without an LLM call.

    Returns `(tool_name, args)` or `None` if the request needs planning.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    raw_no_prefix = _PREFIX_RE.sub("", raw).strip()
    if not raw_no_prefix:
        return None

    # Type literal text (preserve punctuation): "type Hello World!"
    m_type = re.match(r"^type\s+(.+)$", raw_no_prefix, re.I)
    if m_type:
        payload = m_type.group(1).strip()
        if payload:
            return ("desktop_type", {"text": payload, "submit": False, "peer_id": peer_id})

    cleaned = raw_no_prefix.rstrip(".!?").strip()
    if not cleaned:
        return None
    low = cleaned.lower()

    # Single-word or fixed shortcuts
    if low in ("screenshot", "take a screenshot", "take screenshot", "capture screen"):
        return ("desktop_snapshot", {"peer_id": peer_id})
    if low in ("next tab", "switch tab"):
        return ("desktop_hotkey", {"keys": ["ctrl", "tab"], "peer_id": peer_id})
    if low in ("previous tab", "prev tab", "back tab"):
        return ("desktop_hotkey", {"keys": ["ctrl", "shift", "tab"], "peer_id": peer_id})
    if low in ("new tab", "open new tab"):
        return ("desktop_hotkey", {"keys": ["ctrl", "t"], "peer_id": peer_id})
    if low in ("close tab", "close this tab"):
        return ("desktop_hotkey", {"keys": ["ctrl", "w"], "peer_id": peer_id})
    if low in ("zoom in",):
        return ("desktop_hotkey", {"keys": ["ctrl", "plus"], "peer_id": peer_id})
    if low in ("zoom out",):
        return ("desktop_hotkey", {"keys": ["ctrl", "minus"], "peer_id": peer_id})
    if low in ("copy", "copy that"):
        return ("desktop_hotkey", {"keys": ["ctrl", "c"], "peer_id": peer_id})
    if low in ("paste",):
        return ("desktop_hotkey", {"keys": ["ctrl", "v"], "peer_id": peer_id})
    if low in ("undo",):
        return ("desktop_hotkey", {"keys": ["ctrl", "z"], "peer_id": peer_id})

    # Scroll up / down
    m_scroll = re.match(r"^scroll\s+(up|down)(?:\s+(a\s+little|more|a\s+lot))?$", low)
    if m_scroll:
        direction = m_scroll.group(1)
        mod = (m_scroll.group(2) or "").strip()
        mag = 2 if "little" in mod else (8 if "lot" in mod else 5)
        delta = mag if direction == "up" else -mag
        return ("desktop_scroll", {"delta": delta, "peer_id": peer_id})

    # Open app or website: "open notepad", "launch chrome", "go to youtube"
    m_open = re.match(r"^(?:open|launch|start|go\s+to)\s+([^\s,;]+(?:\.[^\s,;]+)?)$", low)
    if m_open:
        target = m_open.group(1).strip()
        if target not in ("this", "it", "that", "the"):
            return ("desktop_open", {"target": target, "peer_id": peer_id})

    # Press key/combo: "press enter", "press ctrl+c", "press alt+tab"
    m_press = re.match(r"^(?:press|hit)\s+([a-z0-9_+ -]{1,32})$", low)
    if m_press:
        combo = m_press.group(1).strip()
        keys = [k.strip() for k in re.split(r"[+\s]+", combo) if k.strip()]
        if keys and len(keys) <= 4:
            return ("desktop_hotkey", {"keys": keys, "peer_id": peer_id})

    return None


def match_instant_android_command(text: str, *, device: str = "") -> tuple[str, dict[str, Any]] | None:
    """Match deterministic Android phone commands without an LLM call."""
    raw = (text or "").strip()
    if not raw:
        return None
    raw_no_prefix = _PREFIX_RE.sub("", raw).strip()
    if not raw_no_prefix:
        return None

    m_type = re.match(r"^type\s+(.+)$", raw_no_prefix, re.I)
    if m_type:
        payload = m_type.group(1).strip()
        if payload:
            args: dict[str, Any] = {"text": payload, "submit": False}
            if device:
                args["device"] = device
            return ("android_type", args)

    cleaned = raw_no_prefix.rstrip(".!?").strip()
    if not cleaned:
        return None
    low = cleaned.lower()

    def _with_dev(d: dict[str, Any]) -> dict[str, Any]:
        if device:
            d["device"] = device
        return d

    if low in ("screenshot", "take a screenshot", "take screenshot", "capture screen"):
        return ("android_screenshot", _with_dev({"return_b64": True}))
    if low in ("back", "go back"):
        return ("android_key", _with_dev({"key": "back"}))
    if low in ("home", "go home"):
        return ("android_key", _with_dev({"key": "home"}))
    if low in ("recents", "recent apps", "app switcher"):
        return ("android_key", _with_dev({"key": "recents"}))
    if low in ("mute", "mute volume"):
        return ("android_volume", _with_dev({"stream": "media", "percent": 0}))
    if low in ("volume up", "turn volume up", "louder"):
        return ("android_volume", _with_dev({"stream": "media", "percent": 75}))
    if low in ("volume down", "turn volume down", "quieter"):
        return ("android_volume", _with_dev({"stream": "media", "percent": 25}))

    m_scroll = re.match(r"^scroll\s+(up|down)$", low)
    if m_scroll:
        return ("android_scroll", _with_dev({"direction": m_scroll.group(1)}))

    m_settings = re.match(r"^open\s+(wifi|bluetooth|display|sound|battery|apps)\s+settings$", low)
    if m_settings:
        return ("android_open_settings", _with_dev({"panel": m_settings.group(1)}))

    m_url = re.match(r"^(?:open|go\s+to)\s+(https?://\S+|[a-z0-9.-]+\.(?:com|org|net|io|in|dev|ai)(?:/\S*)?)$", low)
    if m_url:
        u = m_url.group(1)
        if not u.startswith(("http://", "https://")):
            u = f"https://{u}"
        return ("android_open_url", _with_dev({"url": u}))

    m_app = re.match(r"^(?:open|launch|start)\s+([a-z0-9 ._+-]{2,40})$", low)
    if m_app:
        app_name = m_app.group(1).strip()
        if app_name not in ("this", "it", "that", "the"):
            return ("android_open_app", _with_dev({"package_or_name": app_name}))

    return None
