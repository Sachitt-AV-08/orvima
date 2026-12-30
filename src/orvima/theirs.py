"""Whether a job is about the window the user has in front, or only started while it was there.

"Type hello" and "summarise this page" are. "Order a pizza" is not: that window is then left alone, and no AI is
shown it, until the job has opened its own. These are plain rules on purpose. An AI asked for a calculator once
pressed something in the user's own window on the way there.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

#: Programs and sites people name. One that is not in front is somewhere else.
_PLACES = (
    "word|excel|powerpoint|outlook|onenote|teams|gmail|whatsapp|telegram|signal|spotify|youtube|netflix|amazon|"
    "flipkart|swiggy|zomato|google|maps|google maps|google docs|google sheets|google drive|calendar|calculator|"
    "notepad|settings|instagram|linkedin|twitter|facebook|reddit|github|zoom|slack|discord|vs code|visual studio code|"
    "paint|photos|file explorer|explorer|chrome|google chrome|edge|firefox|brave|opera|browser|wikipedia|chatgpt|"
    "terminal|powershell|canva|figma|notion|the web|the internet"
)
_ELSEWHERE = re.compile(
    rf"\b(?:in|on|to|into|from|using|with|via|through|at|open|launch|start|visit|search|check)\s+(?:the\s+|my\s+|up\s+)*"
    rf"({_PLACES})\b|\b[a-z0-9-]+\.(?:com|in|org|net|io|dev|ai|co)\b", re.IGNORECASE)
_HERE = re.compile(
    r"\b(?:this|these|here|current|currently|selected|highlighted)\b|\b(?:on|of) (?:the|my) screen\b"
    r"|\b(?:where (?:is|are|do|can)|how do i|show me (?:how|where))\b", re.IGNORECASE)
_HELLO = r"^(?:(?:ok|okay|hey|hi|hello|please|now|then|and|orvima|(?:can|could|will) you)\W+)*"
_NEW = re.compile(
    _HELLO + r"(?:open|create|start|make)\s+(?:up\s+)?(?:an?\s+)?(?:new|empty|blank)\b", re.IGNORECASE)
#: What is done to whatever is in front, when nothing else is named.
_EDITS = re.compile(
    _HELLO + r"(?:type|write|press|click|tap|tick|untick|uncheck|scroll|select|choose|pick|fill|put|paste|copy|cut|"
    r"delete|remove|undo|redo|save|close|minimi[sz]e|maximi[sz]e|zoom|rename|reply|add|change|replace|correct|fix|"
    r"next|go back|go down|go up|bold|underline|highlight|print|refresh|reload|submit|sort|move)\b", re.IGNORECASE)
#: "Send it", "post it now"
_IT = re.compile(_HELLO + r"[a-z]+\s+(?:it|them)\b", re.IGNORECASE)
#: "Write an email" is not an edit of what is in front.
_POST = re.compile(
    r"\b(?:e-?mails?|mails?|message|invite|invitation|tweet|reel|reminder|meeting|alarm)\b", re.IGNORECASE)
_PRESSES = (
    r"(?:press|click|tap|tick|untick|choose|select|pick|open|fill in|into|in|on|off|set|change|clear)\s+"
    r"(?:on\s+|the\s+)*")
_QUOTED = re.compile("\"[^\"]*\"|\u201c[^\u201d]*\u201d|(?<!\\w)'[^']*'(?!\\w)")
#: What a program is called when its file is called something else.
_CALLED = {
    "winword": "word", "powerpnt": "powerpoint", "msedge": "edge browser", "chrome": "chrome browser",
    "firefox": "firefox browser", "brave": "brave browser", "opera": "opera browser", "code": "vscode",
    "explorer": "explorer folder", "ms-teams": "teams", "olk": "outlook",
}
_COMMON = frozenset(
    "with your from that have home page untitled window google microsoft orvima document file and the for new tab "
    "app inbox welcome".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]+", text.casefold()) if len(w) > 2 and w not in _COMMON}


def _names_it(goal: str, title: str, app: str) -> bool:
    """Whether the goal says the program, or one whole part of the title, such as the site."""
    said = _words(goal)
    if said & _words(_CALLED.get(app, app)):
        return True
    parts = [_words(part) for part in re.split(r"\s[-\u2013\u2014|\u00b7]\s", title)]
    return any(part and part <= said for part in parts)


def about(goal: str, title: str, app: str = "", names: Callable[[], Iterable[str]] = tuple,
          *, later: bool = False) -> bool:
    """Whether the job is to be done in the window with this title. `names`, what can be pressed in it, may be slow.

    `later` is for words added to a job. There "make it a large one" is about the job, not about the window.
    """
    said = _QUOTED.sub(" ", goal).strip()
    if _HERE.search(said):
        return True
    if _NEW.match(said):
        return False
    if _names_it(said, title, app):
        return True
    if _ELSEWHERE.search(said):
        return False
    if later:
        return False
    if _IT.match(said):
        return True
    if _EDITS.match(said) and not _POST.search(said):
        return True
    if not re.search(rf"\b{_PRESSES}\w", said, re.IGNORECASE):
        return False
    return any(
        len(name) > 1 and re.search(rf"\b{_PRESSES}{re.escape(name)}(?!\w)", said, re.IGNORECASE) for name in names())
