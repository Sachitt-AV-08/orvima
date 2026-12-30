"""Sub-millisecond instant command grammar (bypasses LLM for deterministic desktop actions)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote_plus

_PREFIX_RE = re.compile(
    r"^(?:(?:hey|hi|ok(?:ay)?)\s+orvima[\s,]+)?(?:(?:please|can\s+you|could\s+you|would\s+you)\s+)*",
    re.I,
)

#: Sites that can be searched by address, so nothing has to be found on the page and clicked.
SEARCH = {
    "youtube": "https://www.youtube.com/results?search_query=",
    "google": "https://www.google.com/search?q=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "github": "https://github.com/search?q=",
}
#: Browsers that can be asked for by name, and the program each one is.
BROWSERS = {
    "brave": "brave.exe", "chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe",
    "opera": "opera.exe", "vivaldi": "vivaldi.exe",
}
_SITE = "|".join(SEARCH)
_IN_BROWSER = re.compile(rf"\s+(?:on|in|with|using)\s+(?:the\s+)?({'|'.join(BROWSERS)})(?:\s+browser)?$", re.I)
_FIND = (
    re.compile(
        r"^(?P<do>open|play|watch|find|show(?:\s+me)?|search(?:\s+for)?|look\s+up)\s+"
        rf"(?P<what>.+?)\s+(?:on|in)\s+(?P<site>{_SITE})$", re.I,
    ),
    re.compile(
        rf"^(?:open|go\s+to)\s+(?P<site>{_SITE})\s+(?:and|then|and\s+then)\s+"
        r"(?P<do>play|watch|find|search(?:\s+for)?|look\s+up)\s+(?P<what>.+)$", re.I,
    ),
    re.compile(rf"^(?P<do>search)\s+(?P<site>{_SITE})\s+for\s+(?P<what>.+)$", re.I),
)
#: More was asked for than one search, so it needs planning.
_AND_MORE = re.compile(
    r"\b(?:and|then)\s+(?:then\s+)?(?:open|click|play|watch|send|type|press|copy|save|e?mail|download|tell|show|like|"
    r"subscribe|pause|write|make|get|find|search|read|summar\w+)\b", re.I,
)
#: Parts of the site itself, not something to search it for.
_OWN_PAGE = re.compile(r"^(?:my|the|a|an|new|settings?|history|subscriptions?|account|inbox|this|that|it)\b", re.I)


def match_search(text: str) -> dict[str, str] | None:
    """`{"target": address}` for "open rick rolling on youtube", with "play" when a video was asked for by name."""
    said = _PREFIX_RE.sub("", (text or "").strip()).rstrip(".!? ")
    said = re.sub(r"[\s,]+(?:please|for\s+me|now)$", "", said, flags=re.I).strip()
    out: dict[str, str] = {}
    named = _IN_BROWSER.search(said)
    if named:
        out["browser"], said = named.group(1).lower(), said[:named.start()]
        home = re.match(rf"^(?:open|launch|start|go\s+to)\s+({_SITE})$", said, re.I)
        if home:
            return {"target": home.group(1).lower(), **out}
    for pattern in _FIND:
        m = pattern.match(said)
        if not m:
            continue
        what, do, site = m["what"].strip(" '\"\u201c\u201d"), m["do"].lower(), m["site"].lower()
        if not what or _AND_MORE.search(what) or (do == "open" and _OWN_PAGE.match(what)):
            return None
        out["target"] = SEARCH[site] + quote_plus(what)
        if site == "youtube" and do in ("play", "watch"):
            out["play"] = what
        return out
    return None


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

    # A search on a site, or a site in a browser asked for by name
    found = match_search(raw)
    if found:
        return ("desktop_open", {**found, "peer_id": peer_id})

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

    found = match_search(raw)
    if found and "://" in found["target"]:
        return ("android_open_url", _with_dev({"url": found["target"]}))

    m_app = re.match(r"^(?:open|launch|start)\s+([a-z0-9 ._+-]{2,40})$", low)
    if m_app and not re.search(r"\s(?:on|in|and|then|to|with)\s", m_app.group(1)):
        app_name = m_app.group(1).strip()
        if app_name not in ("this", "it", "that", "the"):
            return ("android_open_app", _with_dev({"package_or_name": app_name}))

    return None
