"""Whether a goal is what these steps did, and nothing else.

Clause by clause, never word by word. A list of small words that do no harm let "and press Enter"
pass once. What is not understood here is not proved. That costs one more question to the AI,
while a guess would end the job with something still to do.
"""

from __future__ import annotations

import re

from .contract import Meaning, Part, Step

BOXES = frozenset({"text box", "number box", "cell"})
SWITCHES = frozenset({"checkbox", "option"})
_BUTTONS = frozenset({"button", "link", "tab", "menu item"})
_HOLDS = BOXES | SWITCHES | {"list box"}
_READY = frozenset({"ctrl+a", "ctrl+end"})  # only gets a box ready to be written in

_LINK = re.compile(r"\s*(?:(?:[,;.&]|\band\b|\bthen\b|\balso\b|\bplease\b)\s*)*", re.IGNORECASE)
_IN = r"(?:in|into|to|as|for|from|on|at)\s+"
_KIND = r"(?:\s+(?:text\s+)?(?:box|field|list|menu|option|checkbox|switch|button|tab))?"
_MOST = 12


def said(goal: str, done: list[tuple[Step, Meaning]], before: tuple[Part, ...], title: str = "") -> bool:
    """`before` is what was there when the job began. `title` is the window, which a goal may say it is in."""
    steps = _asked(done)
    if not steps or len(steps) > _MOST or any(not m.name.strip() for m in steps):
        return False
    names = "|".join(_words(p.name) for p in before if p.name.strip())
    for m in steps:
        if m.kind == "press":
            continue
        if not m.text.strip() or (names and re.search(rf"\s{_IN}(?:{names})(?!\w)", m.text, re.IGNORECASE)):
            return False  # "Asha in Name and Pune" is two things, not one text
        others = "|".join(_words(p.name) for p in before if p.name.strip() and p.name != m.name and p.kind in _HOLDS)
        if others and re.search(rf"(?<!\w)(?:{others})(?!\w)", m.text, re.IGNORECASE):
            return False  # and so may be "Asha city Pune"
    ways = [[re.compile(rf"{way}(?!\w)", re.IGNORECASE) for way in _clauses(m, before)] for m in steps]
    place = rf"(?:the\s+|my\s+)?{_words(title)}(?:\s+(?:window|page|app|form))?(?!\w)"
    where = re.compile(rf"(?:in|on|into|at)\s+{place}|fill(?:\s+in|\s+out)?\s+{place}(?:\s*:|\s+with(?!\w))?",
                       re.IGNORECASE) if title.strip() else None
    goal = goal.strip()

    def rest(at: int, left: frozenset[int], placed: bool) -> bool:
        link = _LINK.match(goal, at)
        at = link.end() if link else at
        if not left and at == len(goal):
            return True
        if where and not placed and (hit := where.match(goal, at)) and rest(hit.end(), left, True):
            return True
        return any(rest(hit.end(), left - {i}, placed)
                   for i in left for way in ways[i] if (hit := way.match(goal, at)))

    return rest(0, frozenset(range(len(ways))), False)


def _asked(done: list[tuple[Step, Meaning]]) -> list[Meaning]:
    """What a person would have asked for. Empty when one of the steps is nothing a person says like that."""
    did = [m for _, m in done if m.kind != "read"]
    out: dict[tuple[str, str], Meaning] = {}
    for i, m in enumerate(did):
        after = did[i + 1] if i + 1 < len(did) else None
        if m.kind in ("write", "choose"):
            out[(m.kind, m.name)] = m  # the last one counts
        elif m.kind == "keys" and m.name in _READY and after is not None and after.kind == "write":
            continue
        elif m.kind != "press":
            return []
        elif m.part in BOXES:
            # Only puts the keyboard there. It has to be written in next.
            if not any(n.kind == "write" and n.name == m.name for n in did[i + 1:i + 3]):
                return []
        elif m.part == "list box" and after is not None and after.kind == "press" and after.part == "list item":
            out[("choose", m.name)] = Meaning("choose", m.name, after.name, m.part)
        elif m.part == "list item" and i and did[i - 1].kind == "press" and did[i - 1].part == "list box":
            continue
        elif ("press", m.name) in out or m.part not in SWITCHES | _BUTTONS:
            return []  # twice is not what was asked for once
        else:
            out[("press", m.name)] = m
    return list(out.values())


def _clauses(m: Meaning, before: tuple[Part, ...]) -> list[str]:
    """The ways a person asks for this one step."""
    name, text = rf"(?:the\s+|my\s+)?{_words(m.name)}{_KIND}", rf"[\"\u201c']?{_words(m.text)}[\"\u201d']?"
    if m.kind == "press" and m.part in _BUTTONS:
        return [rf"(?:press|click|tap|hit|push)\s+(?:on\s+)?{name}"]
    if m.kind == "press":
        was = [p.state for p in before if (p.name, p.kind) == (m.name, m.part)]
        if was not in (["on"], ["off"]):
            return []
        on = was == ["off"]
        verbs = "turn on|switch on|check|tick|enable|select" if on else "turn off|switch off|uncheck|untick|disable"
        return [rf"(?:{verbs})\s+{name}", rf"(?:turn|switch)\s+{name}\s+{'on' if on else 'off'}"]
    verbs = ("choose|pick|select|set|change" if m.kind == "choose"
             else r"write|type|put|enter|fill(?:\s+in|\s+out)?|set|change|update|add|insert")
    return [rf"(?:(?:{verbs})\s+)?{text}\s+{_IN}{name}", rf"(?:(?:{verbs})\s+)?{name}\s+(?:to|with|as)\s+{text}",
            rf"{name}\s*[:=]\s*{text}", rf"{name}\s+(?:is\s+)?{text}"]


def _words(text: str) -> str:
    return r"\s+".join(re.escape(word) for word in text.split())
