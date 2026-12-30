"""What Orvima knows how to do before it starts, so an AI does not have to work it out from the screen each time.

- Places: the pages of Windows' own settings and the user's own folders, by the name a person gives them. They are
  opened at once, without asking an AI where they are. Opening one changes nothing.
- Know-how: a short card for a kind of job, with keys and addresses that were looked up, not guessed. An AI is told a
  card only when the job is about it.
- The user's own: a file in ~/.orvima/skills for a job they do their way. They can write it, or say
  "learn how to fill in the leave form: open ..., then ...".

A card is only told. It never changes what needs a yes: every step still goes through the same check.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

BUILT_IN = Path(__file__).parent / "know_how"
OWN = Path.home() / ".orvima" / "skills"
#: An AI on this computer has little room, and more than this gets in the way of the goal.
MOST_CARDS, MOST_TEXT = 2, 1500
#: `whole_goal` ends with what earlier jobs were, which this one is not about.
_EARLIER = "Already finished earlier in this conversation"

#: From Microsoft's list of ms-settings addresses. The name is what is said back, the words are what people say.
_PAGES = (
    ("dark mode", "personalization-colors", r"(?:dark|light) (?:mode|theme)|accent colou?r"),
    ("night light", "nightlight", r"night ?light|blue light filter"),
    ("bluetooth", "bluetooth", r"bluetooth"),
    ("wifi", "network-wifi", r"wi-?fi"),
    ("airplane mode", "network-airplanemode", r"(?:air|aero)plane mode|flight mode"),
    ("mobile hotspot", "network-mobilehotspot", r"(?:mobile )?hot ?spot"),
    ("battery saver", "batterysaver", r"(?:battery|energy|power) sav(?:er|ing)(?: mode)?"),
    ("do not disturb", "quiethours", r"do not disturb|focus assist"),
    ("windows update", "windowsupdate", r"windows updates?"),
    ("startup apps", "startupapps", r"start-?up (?:apps?|programs?)"),
    ("default apps", "defaultapps", r"default (?:apps?|programs?|browser)"),
    ("installed apps", "appsfeatures", r"installed (?:apps?|programs?)"),
    ("clipboard history", "clipboard", r"clipboard history"),
    ("touchpad", "devices-touchpad", r"touch ?pad"),
    ("wallpaper", "personalization-background", r"wall ?paper|desktop background"),
    ("lock screen", "lockscreen", r"lock ?screen"),
    ("screen resolution", "display", r"screen resolution|display scal(?:e|ing)"),
    ("colour filters", "easeofaccess-colorfilter", r"colou?r filters?"),
    ("screen magnifier", "easeofaccess-magnifier", r"screen magnifier"),
)
#: Words that apps and pages use too, so these count only as "... settings".
_PLAIN_PAGES = (
    ("display", "display"), ("sound", "sound"), ("volume mixer", "apps-volume"), ("power", "powersleep"),
    ("storage", "storagesense"), ("notification", "notifications"), ("multitasking", "multitasking"),
    ("taskbar", "taskbar"), ("date and time", "dateandtime"), ("time", "dateandtime"),
    ("language", "regionlanguage"), ("region", "regionformatting"), ("typing", "typing"),
    ("mouse", "mousetouchpad"), ("printer", "printers"), ("vpn", "network-vpn"),
    ("caption", "easeofaccess-closedcaptioning"),
    ("microphone", "privacy-microphone"), ("camera", "privacy-webcam"), ("location", "privacy-location"),
    ("sign-in", "signinoptions"), ("account", "yourinfo"), ("remote desktop", "remotedesktop"),
)
_FOLDERS = {
    "downloads": "Downloads", "documents": "Personal", "pictures": "My Pictures", "videos": "My Video",
    "music": "My Music", "desktop folder": "Desktop", "recycle bin": "RecycleBinFolder", "screenshots": "Screenshots",
}
#: Every name that may be opened, and its address.
PLACES: dict[str, str] = {
    **{f"{name} settings": f"ms-settings:{page}" for name, page, _ in _PAGES},
    **{f"{name} settings": f"ms-settings:{page}" for name, page in _PLAIN_PAGES},
    **{name: f"shell:{folder}" for name, folder in _FOLDERS.items()},
}
_ADDRESSES = {a.lower(): a for a in PLACES.values()}

_ASKING = r"^(?:(?:ok|okay|hey|hi|hello|please|now|orvima|(?:can|could|will|would) you)\W+)*"
_LITTLE = r"(?:(?:up|to|the|my|me|on|off|for)\s+)*"
_DO = (
    r"(?:turn|switch|enable|disable|activate|deactivate|change|adjust|set|check|open|show|go\s+to|launch|connect|"
    r"pair|manage|see|start|stop|update|make)"
)
#: "Dark mode in WhatsApp" is not Windows' own, and "on my phone" is not this computer.
_ELSEWHERE = re.compile(
    r"\b(?:in|on|inside|of)\s+(?!(?:my\s+|this\s+|the\s+)?(?:windows|laptop|pc|computer|settings?|screen)\b)[a-z]",
    re.I,
)
_PAGE = [(f"{name} settings", re.compile(rf"{_ASKING}{_DO}\s+{_LITTLE}(?:{says})\b(?P<rest>.*)", re.I | re.S))
         for name, _, says in _PAGES]
_PLAIN = [
    (f"{name} settings",
     re.compile(rf"{_ASKING}{_DO}\s+{_LITTLE}(?:windows\s+)?{name}s?\s+(?:settings?|options)\b(?P<rest>.*)",
                re.I | re.S))
    for name, _ in _PLAIN_PAGES
]
_OPENS = re.compile(rf"{_ASKING}(?:open|show|go\s+to|launch)\b", re.I)
_NOTHING_MORE = re.compile(r"(?:\s*\b(?:settings?|page|options|folder|for me|please))*\W*", re.I)
_FOLDER = re.compile(
    rf"{_ASKING}(?:open|show|go\s+to)\s+(?:(?:up|me|the)\s+)*(?P<my>my\s+)?"
    r"(?P<name>downloads?|documents?|pictures?|videos?|music|desktop|recycle bin|screenshots?)(?P<folder>\s+folder)?"
    r"(?=\W*$|\W+(?:and|then|to)\b)", re.I)


def _begins(goal: str) -> tuple[str, str]:
    """The place a goal begins with, and what it says after that."""
    words = " ".join(goal.split(_EARLIER)[0].split())
    for name, pattern in (*_PAGE, *_PLAIN):
        found = pattern.match(words)
        if found and not _ELSEWHERE.search(found["rest"]):
            return name, found["rest"]
    found = _FOLDER.match(words)
    if not found:
        return "", ""
    name, rest = found["name"].lower(), words[found.end():]
    if name == "desktop":
        return ("desktop folder", rest) if found["folder"] else ("", "")
    if name != "recycle bin" and not name.startswith("download") and not (found["my"] or found["folder"]):
        return "", ""  # "open music" is as likely an app
    return next((n for n in _FOLDERS if n.startswith(name.rstrip("s"))), ""), rest


def place_in(goal: str) -> str:
    """The page or folder a goal begins with, by a name in PLACES. Empty when it is not certain."""
    return _begins(goal)[0]


def only_opens(goal: str) -> bool:
    """Whether opening that place is all that was asked for."""
    name, rest = _begins(goal)
    return bool(name and _OPENS.match(goal.strip()) and _NOTHING_MORE.fullmatch(rest))


def address(target: str) -> str:
    """Where a name from the list leads, or an address that is on it. Empty for anything else."""
    low = " ".join(target.lower().split())
    return PLACES.get(low) or _ADDRESSES.get(low, "")


# ------------------------------------------------------------------ cards --


class Card(NamedTuple):
    name: str
    about: str
    when: tuple[str, ...]
    text: str
    own: bool = False

    def fits(self, words: str) -> int:
        """How many of its words the job has."""
        return sum(bool(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", words, re.IGNORECASE)) for w in self.when)


def read(path: Path, own: bool = False) -> Card | None:
    """A card from a file: a few `key: value` lines between two `---`, then the text. SKILL.md files fit too."""
    try:
        whole = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    head = re.match(r"---\s*\n(.*?)\n---\s*\n(.*)", whole, re.S)
    said, text = ({}, whole) if head is None else (
        {k.strip().lower(): v.strip().strip("\"'") for k, _, v in (row.partition(":") for row in head[1].splitlines())},
        head[2],
    )
    name = said.get("name") or (path.parent.name if path.name.upper() == "SKILL.MD" else path.stem)
    name = name.replace("-", " ").strip()
    text = text.strip()
    if not text or not name:
        return None
    when = tuple(w.strip() for w in said.get("when", "").split(",") if len(w.strip()) > 2) or (name,)
    return Card(name, said.get("description", ""), when, text[:MOST_TEXT], own)


@lru_cache(maxsize=1)
def _built_in() -> tuple[Card, ...]:
    return tuple(c for p in sorted(BUILT_IN.glob("*.md")) if (c := read(p)))


def own() -> list[Card]:
    """Read each time, so a file that was just changed counts at once."""
    try:
        files = sorted([*OWN.glob("*.md"), *OWN.glob("*/SKILL.md")])[:200]
    except OSError:
        return []
    return [c for p in files if (c := read(p, own=True))]


def cards() -> list[Card]:
    return [*own(), *_built_in()]


def for_goal(goal: str, most: int = MOST_CARDS) -> list[Card]:
    """The cards this job is about, the user's own first."""
    words = goal.split(_EARLIER)[0]
    fit = [(c, c.fits(words)) for c in cards()]
    return [c for c, n in sorted((x for x in fit if x[1]), key=lambda x: (not x[0].own, -x[1]))][:most]


def told(goal: str, most: int = MOST_CARDS) -> str:
    """The know-how for a job, as it is told to an AI."""
    parts = []
    for c in for_goal(goal, most):
        whose = "The user's own way of doing this" if c.own else "What works on this computer"
        parts.append(f"{whose} ({c.name}). The goal comes first:\n{c.text}")
    return "\n\n".join(parts)


# --------------------------------------------------------- taught by the user --

_TEACH = re.compile(
    rf"{_ASKING}(?:learn|remember)\s+how\s+to\s+(?P<name>[^:\n]{{3,80}}?)"
    # Nobody says a colon aloud.
    r"\s*(?::|\.\s|,\s*(?=(?:first|open|go|click|press|start|type|use)\b)|\s+by\s+)\s*(?P<how>.{8,})", re.I | re.S)
_SECRET = re.compile(r"\b(password|passcode|pin|otp|cvv|card number|secret key|api key)\b\s*(?:is\b|:|=|\d)", re.I)


def taught(goal: str) -> tuple[str, str] | None:
    """(name, how) when the user is teaching Orvima something, else None."""
    found = _TEACH.match(goal.split(_EARLIER)[0].strip())
    return (" ".join(found["name"].split()), found["how"].strip()) if found else None


def keep(name: str, how: str, when: str = "") -> dict[str, object]:
    """Save one of the user's own. The same name again takes the place of what was there."""
    name = " ".join(name.split())
    if not re.search(r"\w", name) or not how.strip():
        return {"ok": False, "error": "Say what it is called and how it is done."}
    if _SECRET.search(how):
        return {"ok": False, "error": "That has a password or a code in it, and this is told to an AI. Leave it out."}
    if len(how) > MOST_TEXT:
        return {"ok": False, "error": f"That is too long. Say it in {MOST_TEXT} letters or fewer."}
    path = OWN / (re.sub(r"[^\w]+", "-", name.lower()).strip("-")[:60] + ".md")
    new = not path.exists()
    OWN.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\nwhen: {when.strip() or name}\n---\n{how.strip()}\n", encoding="utf-8")
    word = "learned" if new else "changed"
    return {"ok": True, "path": str(path), "summary": f"I {word} how to {name}. Ask for it in those words."}


def forget(name: str) -> bool:
    """Delete one of the user's own."""
    want = " ".join(name.lower().replace("-", " ").split())
    for path in [*OWN.glob("*.md"), *OWN.glob("*/SKILL.md")]:
        card = read(path, own=True)
        if card and card.name.lower() == want:
            path.unlink()
            return True
    return False
