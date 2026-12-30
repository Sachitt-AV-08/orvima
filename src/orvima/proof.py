"""Whether a job left the marks it should have, read from Windows and not from a picture.

Windows can say what a text box holds and whether a switch is on. When every step
can be found again there, nobody has to look at a picture to know that it worked.
This is strict on purpose: anything it cannot prove is left to the picture.
"""

from __future__ import annotations

import re
from typing import Any

from .controls import Control
from .local_brain import ADDS, CHANGES

_BOXES = ("text box", "number box", "cell")
#: They follow whatever is done elsewhere: the cell that is chosen, and the last step that can be undone.
_FOLLOW = ("Name Box", "Formula Bar")
_UNDO = re.compile(r"(undo|redo|repeat|can.?t (undo|repeat))\b", re.IGNORECASE)
_LIST = "list box"
_SWITCHES = ("checkbox", "option", "tab", "list item", "button")
_TROUBLE = re.compile(
    r"error|invalid|fail|required|wrong|incorrect|not (?:valid|allowed|found|saved)|can.?t|cannot|denied|try again|"
    r"must |please|unable|missing|already", re.IGNORECASE)


def _boxes(seen: list[Control]) -> dict[str, str] | None:
    """What each text box holds, by its name. None when two boxes share a name."""
    boxes = [c for c in seen if c.kind in _BOXES and c.name not in _FOLLOW]
    held = {c.name: c.state for c in boxes}
    return held if len(held) == len(boxes) else None


def _switches(seen: list[Control]) -> dict[str, str]:
    return {c.name: c.state for c in seen if c.kind in (*_SWITCHES, _LIST) and c.state and c.name not in _FOLLOW}


def _one(seen: list[Control], name: str) -> Control | None:
    same = [c for c in seen if c.name == name]
    return same[0] if len(same) == 1 else None


def _filled(steps: list[dict[str, Any]], before: list[Control]) -> list[tuple[str, str, bool]]:
    """(box, what was put in it, whether that took the place of what was there), for every box and list."""
    rows: list[tuple[str, str, bool]] = []
    box, over, listed = "", False, ""
    for step in steps:
        tool, args = step.get("tool"), step.get("args") or {}
        if tool == "desktop_click":
            name = _name(step)
            there = _one(before, name)
            if listed and there is None:
                rows.append((listed, name, True))
            listed = name if there is not None and there.kind == _LIST else ""
            box, over = (name if there is not None and there.kind in _BOXES else ""), False
        elif tool == "desktop_hotkey":
            over = over or _keys(args) == "ctrl+a"
        elif tool == "desktop_type" and box:
            cell = _one(before, box)
            rows.append((box, str(args.get("text") or ""), over or (cell is not None and cell.kind == "cell")))
            over = False
    return rows


def _keys(args: dict[str, Any]) -> str:
    keys = args.get("keys") or ""
    return (keys if isinstance(keys, str) else "+".join(map(str, keys))).lower().replace(" ", "")


def missing(steps: list[dict[str, Any]], after: list[Control]) -> str:
    """A box that should hold what was typed in it and plainly does not, by its name. Empty when there is none.

    Whoever looks at a picture can be wrong about it. This only ever says no: what it cannot tell, it leaves.
    """
    def bare(text: str) -> str:
        return re.sub(r"[\W_]+", "", text).casefold()

    put: dict[str, str] = {}
    box = ""
    for step in steps:
        tool, args = step.get("tool"), step.get("args") or {}
        if (step.get("result") or {}).get("ok") is False:
            continue
        if tool == "desktop_click":
            box = _name(step)
            there = _one(after, box)
            if there is None or there.kind not in _BOXES:
                put = {}  # a button may send the form and empty it
        elif tool == "desktop_type" and args.get("submit"):
            put = {}
        elif tool == "desktop_type" and box:
            put[box] = str(args.get("text") or "")
        elif tool not in ("desktop_hotkey", "desktop_snapshot"):
            put = {}
    for name, text in put.items():
        there = _one(after, name)
        if there is None or there.kind not in _BOXES or not bare(text) or there.state == "(hidden)":
            continue
        # A sheet shows a number or a date its own way, so only an empty cell is sure to be wrong.
        if not there.state.strip() or (there.kind != "cell" and bare(text) not in bare(there.state)):
            return name
    return ""


def left_its_marks(
    steps: list[dict[str, Any]], before: list[Control], after: list[Control], new_words: list[str], settles: re.Pattern
) -> bool:
    """Whether every step can be found again in what the window holds now, and nothing else changed."""
    old, new = _boxes(before), _boxes(after)
    if not steps or old is None or new is None or set(old) != set(new) or any(map(_TROUBLE.search, new_words)):
        return False
    if {(c.name, c.kind) for c in after if not _UNDO.match(c.name)} - {(c.name, c.kind) for c in before}:
        return False  # something came up that was not there
    expected = dict(old)  # what the boxes hold if every step did just what it said
    switched: dict[str, int] = {}
    picked: dict[str, str] = {}
    cells = {c.name for c in before if c.kind == "cell"}
    unseen = 0  # clicks whose effect has to show somewhere
    box, over = "", False
    for i, step in enumerate(steps):
        tool, args = step.get("tool"), step.get("args") or {}
        if not (step.get("result") or {}).get("ok"):
            return False
        if tool == "desktop_type":
            text = str(args.get("text") or "")
            if not box or not text or args.get("submit"):
                return False
            expected[box] = text if over or box in cells else expected[box] + text
            over = False
        elif tool == "desktop_hotkey":
            if box in cells and _keys(args) == "tab":
                box = ""
                continue
            if not box or box in cells or _keys(args) not in ("ctrl+a", "ctrl+end"):
                return False
            over = _keys(args) == "ctrl+a"
        elif tool == "desktop_click":
            name = str(args.get("target_label") or args.get("name") or "")
            if not name or settles.search(name):
                return False
            there = _one(before, name)
            if over:
                return False  # all of it was marked and then left so
            came_from = _one(before, _name(steps[i - 1])) if i else None
            box = name if there is not None and there.kind in _BOXES else ""
            if box:
                pass
            elif there is not None and there.kind == _LIST:
                if i + 1 == len(steps) or _one(before, _name(steps[i + 1])) is not None:
                    return False  # it opened a list and nothing was chosen in it
            elif there is None and came_from is not None and came_from.kind == _LIST:
                picked[came_from.name] = name
            elif there is not None and there.kind in _SWITCHES and there.state:
                switched[name] = switched.get(name, 0) + 1
            elif there is not None and there.kind == "menu item":
                follows = steps[i + 1] if i + 1 < len(steps) else {}
                if follows.get("tool") != "desktop_click" or _one(before, _name(follows)) is not None:
                    return False  # it opened a menu and nothing was chosen in it
            else:
                unseen += 1
        else:
            return False
    if over:
        return False
    was, now = _switches(before), _switches(after)
    if any(count != 1 or was.get(name) == now.get(name) for name, count in switched.items()):
        return False
    if any(now.get(name) != choice for name, choice in picked.items()):
        return False
    one_of = ("option", "tab", "list item")  # choosing one of these lets go of another
    let_go = {c.name for c in before if switched and c.kind in one_of and c.state == "on"}
    if any(was[n] != now.get(n) for n in was if n not in switched and n not in picked and n not in let_go):
        return False  # one that nobody touched
    extra = [name for name, text in expected.items() if new[name] != text]
    if unseen == 0:
        return not extra
    # One click may have changed one box, on top of what was typed there.
    return unseen == 1 and len(extra) == 1 and _grew(new[extra[0]], expected[extra[0]])


#: What the goal says to leave alone, up to the end of that thought.
_LEAVE = re.compile(r"\b(?:do not|don.?t|without|never|no need to|leave|except|but not|not)\b[^.;\n]*", re.IGNORECASE)
#: The words a plain request is made of. With any other word left over, somebody has to look.
_PLAIN = frozenset(
    "type write put enter fill set add append note down in into to the a an my your is as and then also please "
    "open click press choose pick change replace update instead list use using menu item button box field form "
    "window editor document page sheet cell text called name front already at end of with for from it its this "
    "that there here now i want you can could would me be has have switch turn on off enable disable option "
    "checkbox tab go".split()
)
#: Words that point at something else instead of being the text itself.
_POINTS = re.compile(r"\b(my|our|your|his|her|their|the|this|that|same|today|now|current)\b", re.IGNORECASE)


def nothing_left_out(goal: str, steps: list[dict[str, Any]], before: list[Control], title: str = "") -> bool:
    """Whether every word of the goal is accounted for by what was typed and pressed.

    A model is easily talked into "done". So a goal that asks for something to be made
    up, worked out or done to everything never passes here, however good it looks.
    """
    left = _LEAVE.sub(" ", goal)
    texts = [str((s.get("args") or {}).get("text") or "") for s in steps if s.get("tool") == "desktop_type"]
    if any(text.casefold() not in left.casefold() for text in texts):
        return False  # its own words, not the user's
    if any(_describes(text, left) for text in texts):
        return False
    held = _boxes(before) or {}
    for box, _text, over in _filled(steps, before):
        if held.get(box) and not (CHANGES if over else ADDS).search(left):
            return False  # there was something in it already
        if held.get(box) and over:  # "from Delhi to Pune"
            left = re.sub(rf"(?<!\w){re.escape(held[box])}(?!\w)", " ", left, count=1, flags=re.IGNORECASE)
    if not _right_way_round(left, steps, before):
        return False
    touched = [_name(s) for s in steps if s.get("tool") == "desktop_click"]
    # Each typed text accounts for one place in the goal, the longest first. Names may come up more than once.
    for text in sorted(texts, key=len, reverse=True):
        found = re.search(rf"(?<!\w){re.escape(text)}(?!\w)", left, re.IGNORECASE)
        if found is None:
            return False
        left = left[: found.start()] + " " + left[found.end():]
    for name in sorted({*touched, title}, key=len, reverse=True):
        left = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", left, flags=re.IGNORECASE) if name else left
    named = {c.name.casefold() for c in before}
    rest = re.findall(r"\w+", left.casefold())
    return all(word in _PLAIN and word not in named for word in rest)


def _describes(text: str, goal: str) -> bool:
    """Whether the goal names something with these words, as in "type my name", instead of giving them to be typed."""
    if re.search(rf"[\"\u201c]{re.escape(text)}[\"\u201d]", goal):
        return False
    if _POINTS.search(text) or all(word in _PLAIN for word in re.findall(r"\w+", text.casefold())):
        return True
    before = r"(?:the|a|an|my|our|your|his|her|their|this|that|some|any|\w+[\u2019']s)\s+"
    return re.search(rf"\b{before}{re.escape(text)}(?!\w)", goal, re.IGNORECASE) is not None


def _right_way_round(goal: str, steps: list[dict[str, Any]], before: list[Control]) -> bool:
    """Whether texts and boxes come in the same order in the goal, and switches went the way it says."""
    said = goal.casefold()
    typed = [(said.find(box.casefold()), said.find(text.casefold())) for box, text, _ in _filled(steps, before)]
    if len(typed) > 1:
        if any(box < 0 for box, _ in typed) or len({text for _, text in typed}) < len(typed):
            return False
        if [t for _, t in sorted(typed)] != sorted(t for _, t in typed):
            return False
    was = {c.name: c.state for c in before if c.kind in _SWITCHES and c.state}
    went = {"on" if was[_name(s)] == "off" else "off" for s in steps if _name(s) in was}
    asked = {way for way, how in (("on", r"\b(on|enable)\b"), ("off", r"\b(off|disable)\b")) if re.search(how, said)}
    return not went or (len(asked) == 1 and went == asked)


def _name(step: dict[str, Any]) -> str:
    args = step.get("args") or {}
    return str(args.get("target_label") or args.get("name") or "")


def _grew(now: str, expected: str) -> bool:
    return now.startswith(expected) and len(now) > len(expected)


def told(before: list[Control], after: list[Control], new_words: list[str]) -> str:
    """What changed, for the model that decides whether that was the job."""
    old = {(c.name, c.kind): c.state for c in before}
    lines = [
        f'"{c.name}" {c.kind}: was {old[(c.name, c.kind)][-300:] or "empty"!r}, now {c.state[-600:] or "empty"!r}'
        for c in after if (c.name, c.kind) in old and old[(c.name, c.kind)] != c.state
    ]
    if new_words:
        lines.append("New words on the screen: " + "; ".join(new_words)[:400])
    return "\n".join(lines) or "nothing"
