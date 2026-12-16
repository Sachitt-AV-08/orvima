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
