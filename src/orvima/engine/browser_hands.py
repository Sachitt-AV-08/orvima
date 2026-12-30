"""Hands for a browser controlled through orvima.tools."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from .. import proof, tools
from ..browser_helpers import _REF_SELECTOR_RE
from ..controls import Control
from ..sentinel_gate import with_label
from .contract import Meaning, Part, Step, View

_MAIN_REF_RE = re.compile(r"^e\d+$")
_WRONG_WORDS = re.compile(r"\b(error|invalid|required|failed|incorrect|try\s+again)\b", re.IGNORECASE)
_ROLE_KINDS = {
    "button": "button", "link": "link", "a": "link", "textbox": "text box", "searchbox": "text box",
    "password": "text box", "combobox": "list box", "listbox": "list box", "select": "list box",
    "checkbox": "checkbox", "switch": "checkbox", "radio": "option", "option": "list item",
    "menuitem": "menu item", "slider": "slider", "spinbutton": "number box", "tab": "tab", "treeitem": "tree item",
}
_INPUT_KINDS = {
    "checkbox": "checkbox", "radio": "option", "submit": "button", "button": "button",
    "reset": "button", "image": "button", "range": "slider", "number": "number box", "password": "text box",
}
_TAG_KINDS = {"a": "link", "button": "button", "textarea": "text box", "select": "list box", "option": "list item"}
_BOX_KINDS, _LIST_KINDS = frozenset({"text box", "number box"}), frozenset({"list box"})
_SWITCH_KINDS = frozenset({"checkbox", "option"})
_STATE_KINDS = _BOX_KINDS | _LIST_KINDS | _SWITCH_KINDS
_OPEN_TOOLS, _WRITE_TOOLS = frozenset({"browse_navigate", "browse_open_tab"}), frozenset({"browse_type", "browse_fill"})
_READ_TOOLS = frozenset({
    "browse_snapshot", "browse_extract", "browse_wait", "browse_wait_for", "browse_scroll",
    "browse_screenshot", "browse_list_tabs", "browse_hover",
})
_FILL_TOOLS = _WRITE_TOOLS | {"browse_select"}
_AIM_TOOLS = {"press": ("browse_click", None), "write": ("browse_fill", "text"), "choose": ("browse_select", "value")}


def _place(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return "web:"
    return f"web:{host[4:] if host.startswith('www.') else host}"


def _is_password(item: Mapping[str, Any]) -> bool:
    tag, itype, role = (str(item.get(k) or "").lower() for k in ("tag", "type", "role"))
    return itype == "password" or role == "password" or (
        tag in ("input", "textarea", "select") and str(item.get("value") or "") == "***")


def _kind(item: Mapping[str, Any]) -> str:
    tag, itype, role = (str(item.get(k) or "").lower() for k in ("tag", "type", "role"))
    if tag == "input" and itype in _INPUT_KINDS:
        return _INPUT_KINDS[itype]
    found = _ROLE_KINDS.get(role) or _TAG_KINDS.get(tag)
    return found or ("text box" if tag == "input" and itype not in ("hidden", "file") else (role or tag))


def _state_js(refs: list[str]) -> str:
    # Avoid words matched by recovery._IRREVERSIBLE_WORDS so BrowserController.eval runs this read.
    return (
        "(() => { const out = {}; const find = (root, sel) => { let hit = root.querySelector(sel); if (hit) return hit;"
        " for (const node of root.querySelectorAll('*')) {"
        " if (node.shadowRoot && (hit = find(node.shadowRoot, sel))) return hit; } return null; };"
        f' for (const ref of {json.dumps(refs)}) {{ const el = find(document, \'[data-orvima-ref="\' + ref + \'"]\');'
        " if (!el) continue; const t = (el.getAttribute('type') || el.type || '').toLowerCase();"
        " const r = (el.getAttribute('role') || '').toLowerCase();"
        " if (t === 'password' || r === 'password') { out[ref] = '(hidden)'; continue; }"
        " if (t === 'checkbox' || t === 'radio') { out[ref] = el.checked ? 'on' : 'off'; continue; }"
        " if (r === 'checkbox' || r === 'radio' || r === 'switch') {"
        " out[ref] = el.getAttribute('aria-checked') === 'true' ? 'on' : 'off'; continue; }"
        " out[ref] = typeof el.value === 'string' ? el.value : (el.isContentEditable ? el.innerText || '' : ''); }"
        " return out; })()"
    )


def _read_states(browser: Any, refs: list[str]) -> dict[str, str]:
    eval_fn = getattr(browser, "eval", None)
    if not refs or not callable(eval_fn):
        return {}
    try:
        raw = eval_fn(_state_js(refs))
    except Exception:
        return {}
    data = raw.get("result") if isinstance(raw, Mapping) else None
    return (
        {str(k): ("on" if v else "off") if isinstance(v, bool) else str(v)
         for k, v in data.items() if isinstance(v, (str, bool, int, float))}
        if isinstance(data, Mapping) else {}
    )


def _norm(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _holds(wanted: str, actual: str) -> bool:
    return _norm(wanted) in _norm(actual)


def _wrong_words(view: View) -> set[str]:
    text = " ".join(str(view.shown.get(k) or "") for k in ("body", "text")).casefold()
    return {re.sub(r"\s+", " ", m.group(0).casefold()) for m in _WRONG_WORDS.finditer(text)}


def _unique(parts: tuple[Part, ...], name: str, kinds: frozenset[str]) -> Part | None:
    hits = [p for p in parts if p.name == name and p.kind in kinds]
    return hits[0] if len(hits) == 1 else None


_LINK = re.compile(r"\s*(?:(?:[,;.&]|\band\b|\bthen\b|\balso\b|\bplease\b)\s*)*", re.IGNORECASE)
_IN = r"(?:in|into|to|as|for|from|on|at)\s+"
_KIND = r"(?:\s+(?:text\s+)?(?:box|field|list|menu|option|checkbox|switch))?"


def _clauses(m: Meaning, before: View) -> list[str]:
    """The ways a person asks for this one step."""
    name, text = rf"(?:the\s+|my\s+)?{_words(m.name)}{_KIND}", rf"[\"\u201c']?{_words(m.text)}[\"\u201d']?"
    if m.kind == "press":
        was = _unique(before.parts, m.name, frozenset({m.part}))
        on = was is not None and was.state == "off"
        verbs = "turn on|switch on|check|tick|enable|select" if on else "turn off|switch off|uncheck|untick|disable"
        return [rf"(?:{verbs})\s+{name}", rf"(?:turn|switch)\s+{name}\s+{'on' if on else 'off'}"]
    verbs = ("choose|pick|select|set|change" if m.kind == "choose"
             else r"write|type|put|enter|fill(?:\s+in|\s+out)?|set|change|update|add|insert")
    return [rf"(?:(?:{verbs})\s+)?{text}\s+{_IN}{name}", rf"(?:(?:{verbs})\s+)?{name}\s+(?:to|with|as)\s+{text}",
            rf"{name}\s*[:=]\s*{text}"]


def _words(text: str) -> str:
    return r"\s+".join(re.escape(word) for word in text.split())


def _said(goal: str, done: list[tuple[Step, Meaning]], before: View) -> bool:
    """Whether the goal is these steps and nothing else, clause by clause.

    What is not understood is not proved. That costs one more question to the AI, while a guess here
    would end the job with "and press Search" still to do.
    """
    steps = {(m.kind, m.name): m for _, m in done if m.kind in ("write", "choose", "press")}  # the last one counts
    if not steps or len(steps) > 12 or any(not m.name.strip() for m in steps.values()):
        return False
    boxes = "|".join(_words(p.name) for p in before.parts if p.name.strip())
    if any(m.kind != "press" and (not m.text.strip() or re.search(rf"\s{_IN}(?:{boxes})(?!\w)", m.text, re.IGNORECASE))
           for m in steps.values()):
        return False  # "Asha in Name and Pune" is two things, not one text
    ways = [[re.compile(rf"{way}(?!\w)", re.IGNORECASE) for way in _clauses(m, before)] for m in steps.values()]

    def rest(at: int, left: frozenset[int]) -> bool:
        link = _LINK.match(goal, at)
        at = link.end() if link else at
        if not left:
            return at == len(goal)
        return any(rest(hit.end(), left - {i}) for i in left for way in ways[i] if (hit := way.match(goal, at)))

    goal = goal.strip()
    return rest(0, frozenset(range(len(ways))))


def _asked_for(goal: str, done: list[tuple[Step, Meaning]], before: View) -> bool:
    """Whether every word of the goal is accounted for by these steps, by the same strict rule as on the PC.

    Boxes can hold just what was written while "and send it" was forgotten.
    """
    if not _said(goal, done, before):
        return False
    rows: list[dict[str, Any]] = []
    for _, m in done:
        if m.kind in ("press", "write", "choose"):
            rows.append({"tool": "desktop_click", "args": {"target_label": m.name}})
        if m.kind == "write":  # it takes the place of what was there
            rows.append({"tool": "desktop_hotkey", "args": {"keys": "ctrl+a"}})
            rows.append({"tool": "desktop_type", "args": {"text": m.text}})
        elif m.kind == "choose":
            rows.append({"tool": "desktop_click", "args": {"target_label": m.text}})
    seen = [Control(p.name, p.kind, (0, 0, 0, 0), (), p.state) for p in before.parts]
    return proof.nothing_left_out(goal, rows, seen, before.title)


class BrowserHands:
    """Implements engine.contract.Hands over a browser compatible with orvima.tools.

    Without the `goal` nothing is ever called proved.
    """

    proves_by_looking = True

    def __init__(self, browser: Any, goal: str = "") -> None:
        self._browser, self._goal = browser, goal
        self._unreadable: dict[tuple[str, tuple[Part, ...]], frozenset[str]] = {}

    def _remember(self, view: View, refs: set[str]) -> None:
        key = (view.place, view.parts)
        self._unreadable.pop(key, None)
        if refs:
            self._unreadable[key] = frozenset(refs)
            if len(self._unreadable) > 8:
                self._unreadable.pop(next(iter(self._unreadable)))

    def look(self) -> View:
        raw = tools.call_tool(self._browser, "browse_snapshot", {})
        if not raw.get("ok"):
            return View("web:", "", (), raw)
        items = [it for it in (raw.get("items") or []) if isinstance(it, Mapping)]
        parsed = [(it, _kind(it), str(it.get("ref") or ""), _is_password(it)) for it in items]
        refs = [r for _, k, r, s in parsed if not s and k in _STATE_KINDS and _MAIN_REF_RE.match(r)]
        states = _read_states(self._browser, refs)
        parts = tuple(
            Part(str(it.get("label") or it.get("text") or "").strip(), k,
                 "(hidden)" if s else (states.get(r, "") if k in _STATE_KINDS else ""), r)
            for it, k, r, s in parsed)
        unreadable = {r for _, k, r, s in parsed if not s and k in _STATE_KINDS and r and r not in states}
        shown = dict(raw)
        if isinstance(raw.get("items"), list):
            shown["items"] = [{k: v for k, v in it.items() if k != "value"} if isinstance(it, Mapping) else it
                              for it in raw["items"]]
        view = View(_place(str(raw.get("url") or "")), str(raw.get("title") or ""), parts, shown)
        self._remember(view, unreadable)
        return view

    def do(self, step: Step) -> dict[str, Any]:
        try:
            res = tools.call_tool(self._browser, step.tool, dict(step.args))
        except Exception as exc:
            res = {"ok": False, "error": str(exc), "nothing_done": getattr(exc, "nothing_done", False) is True}
        if not isinstance(res, dict):
            return {"ok": False, "error": "tool returned no result"}
        # A click has a "verified" too, which only says whether the page visibly changed.
        if step.tool in _FILL_TOOLS and res.get("ok") and res.get("verified") is False:
            res = {**res, "ok": False, "error": res.get("error") or "the text did not arrive"}
        return {k: v for k, v in res.items() if k not in ("typed", "value")}  # it is in the step already

    def judged(self, step: Step) -> dict[str, Any]:
        out = with_label(self._browser, step.tool, step.args)
        out.pop("user_requested", None)
        return out

    def meaning(self, step: Step, view: View) -> Meaning:
        tool, args = step.tool, step.args
        if tool in _OPEN_TOOLS:
            return Meaning("open", "" if args.get("url") is None else str(args.get("url")))
        if tool == "browse_press":
            return Meaning("keys", "" if args.get("key") is None else str(args.get("key")))
        ref, sel = args.get("ref"), args.get("selector")
        match = _REF_SELECTOR_RE.match(sel) if isinstance(sel, str) else None
        wanted = ref if isinstance(ref, str) and ref else (match.group(1) if match else "")
        part = next((p for p in view.parts if p.ref == wanted), None) if wanted else None
        name, kind = (part.name, part.kind) if part is not None else ("", "")
        if tool == "browse_click":
            return Meaning("press", name, "", kind)
        if tool in _WRITE_TOOLS:
            return Meaning("write", name, "" if args.get("text") is None else str(args.get("text")), kind)
        if tool == "browse_select":
            return Meaning("choose", name, "" if args.get("value") is None else str(args.get("value")), kind)
        return Meaning("read", name, "", kind) if tool in _READ_TOOLS else Meaning("other")

    def aim(self, meaning: Meaning, view: View) -> Step | None:
        if meaning.kind == "read":
            return Step("browse_snapshot")
        if meaning.kind == "open":
            try:
                p = urlsplit(meaning.name.strip())
            except ValueError:
                return None
            ok = p.scheme.lower() in ("http", "https") and bool(p.hostname)
            return Step("browse_navigate", {"url": meaning.name}) if ok else None
        if meaning.kind == "keys":
            return Step("browse_press", {"key": meaning.name}) if meaning.name else None
        spec = _AIM_TOOLS.get(meaning.kind)
        if not spec or not meaning.name:
            return None
        hits = [p for p in view.parts if p.name == meaning.name and p.kind == meaning.part]
        if len(hits) != 1 or not hits[0].ref:
            return None
        return Step(spec[0], {"ref": hits[0].ref, **({spec[1]: meaning.text} if spec[1] else {})})

    def missing(self, done: list[tuple[Step, Meaning]], view: View) -> str:
        written: dict[str, str] = {}
        for _, m in done:
            if m.kind in ("press", "open", "keys"):
                written.clear()
            elif m.kind == "write" and m.name:
                written[m.name] = m.text
        unreadable = self._unreadable.get((view.place, view.parts), frozenset())
        for name, wanted in written.items():
            p = _unique(view.parts, name, _BOX_KINDS)
            if p is not None and p.state != "(hidden)" and p.ref not in unreadable and not _holds(wanted, p.state):
                return name
        return ""

    def proved(self, done: list[tuple[Step, Meaning]], before: View, after: View) -> bool:
        # "Not the phone, and press Send": where the part to leave out ends is anybody's guess.
        if not self._goal or proof._LEAVE.search(self._goal) or not _asked_for(self._goal, done, before):
            return False
        writes, choices = {}, {}
        presses: Counter[tuple[str, str]] = Counter()
        last_open, seen = None, False
        for _, m in done:
            if m.kind == "read":
                continue
            if m.kind in ("open", "keys") and not seen:
                last_open = m.name if m.kind == "open" else last_open
            elif m.kind in ("write", "choose") and m.name:
                seen = True
                (writes if m.kind == "write" else choices)[m.name] = m.text
            elif m.kind == "press" and m.part in _SWITCH_KINDS and m.name:
                seen = True
                presses[(m.name, m.part)] += 1
            else:
                return False
        expected = _place(last_open) if last_open is not None else before.place
        if not seen or not expected or expected == "web:" or after.place != expected:
            return False
        un_b, un_a = self._unreadable.get((before.place, before.parts), frozenset()), (
            self._unreadable.get((after.place, after.parts), frozenset()))
        for entries, kinds in ((writes, _BOX_KINDS), (choices, _LIST_KINDS)):
            for name, wanted in entries.items():
                p = _unique(after.parts, name, kinds)
                bad = p is None or p.state == "(hidden)" or p.ref in un_a
                if bad or _norm(wanted) != _norm(p.state):
                    return False
        for (name, kind), count in presses.items():
            b, a = _unique(before.parts, name, frozenset({kind})), _unique(after.parts, name, frozenset({kind}))
            if b is None or a is None or not b.state or not a.state or "(hidden)" in (b.state, a.state):
                return False
            if b.ref in un_b or a.ref in un_a or count != 1 or a.state == b.state:
                return False
        return not (_wrong_words(after) - _wrong_words(before))
