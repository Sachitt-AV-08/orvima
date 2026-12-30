"""One WhatsApp message to one phone number, without asking any AI.

"Send "I am on my way" on WhatsApp to +91 98765 43210" names everything there is
to know, so no model has to look at anybody's chats for it. WhatsApp's own link
opens the chat with the words filled in. The owner is asked once, with the
number and the words in the question. Send is pressed only when the box in front
holds exactly those words and belongs to that number.
"""

from __future__ import annotations

import os
import re
import time
from types import SimpleNamespace
from typing import Any, NamedTuple
from urllib.parse import quote

from . import controls, device_approvals, front_window

APP = "whatsapp"
READY_SECONDS = 25.0
SENT_SECONDS = 6.0
LONGEST = 1000
_NUMBER = re.compile(r"(?<![\w+])\+\s?\d(?:[\s()-]{0,2}\d){7,14}(?!\w)")
_QUOTED = re.compile(r"[\"\u201c](.+?)[\"\u201d]", re.DOTALL)
_SAYING = re.compile(r"\b(?:saying|that says)\s*:?\s+(.+)$", re.IGNORECASE | re.DOTALL)
_SENDS = re.compile(r"\b(send|text|message|whatsapp|write)\b", re.IGNORECASE)
_MORE = re.compile(r"\b(then|after that|every|tomorrow|tonight|later|when|if|at \d|don.?t|do not|not)\b", re.IGNORECASE)


class Message(NamedTuple):
    number: str  # digits only, with the country's
    text: str

    @property
    def to(self) -> str:
        return f"+{self.number}"


def wanted(goal: str) -> Message | None:
    """The message, when the goal is that and nothing else."""
    numbers = _NUMBER.findall(goal)
    if len(numbers) != 1:
        return None
    rest = goal.replace(numbers[0], " ")
    quoted = _QUOTED.findall(rest)
    said = quoted[0] if len(quoted) == 1 else None
    if not quoted and (found := _SAYING.search(rest)):
        said = found[1]
    if said is None:
        return None
    around = rest.replace(said, " ", 1)
    text = said.strip()
    if not re.search(r"\bwhatsapp\b", around, re.IGNORECASE) or not _SENDS.search(around) or _MORE.search(around):
        return None
    return Message(re.sub(r"\D", "", numbers[0]), text) if 0 < len(text) <= LONGEST else None


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _filled_in(want: Message, seen: list[controls.Control]) -> tuple[controls.Control, controls.Control] | None:
    """The box with these words for this number, and its Send button."""
    boxes = [c for c in seen if c.kind == "text box" and c.state.strip() == want.text]
    send = [c for c in seen if c.kind == "button" and c.name.casefold() == "send"]
    if len(boxes) != 1 or len(send) != 1:
        return None
    # A saved contact is called by name there. A number has to be the right one.
    number = _digits(boxes[0].name)
    return (boxes[0], send[0]) if not number or number == want.number else None


def _draft(want: Message, seen: list[controls.Control]) -> bool:
    """Whether something was in that chat's box before: WhatsApp puts the new words after it."""
    return any(c.kind == "text box" and _digits(c.name) == want.number and want.text in c.state
               and c.state.strip() != want.text for c in seen)


def _in_front() -> tuple[front_window.Window | None, list[controls.Control]]:
    front = front_window.front_window()
    if front is None or not front_window.app_of(front).startswith(APP):
        return None, []
    return front, controls.on_screen(front)


def run(want: Message, *, gate: Any, control: Any, click: Any) -> dict[str, Any]:
    """Ask, fill in, check, send, and see that it went."""
    def ended(ok: bool, words: str, **more: Any) -> dict[str, Any]:
        said = {"summary": words} if ok else {"error": words}
        return {"ok": ok, "peer_id": "local:desktop", "steps": 3 if ok else 0, "history": [], **said, **more}

    args = {"text": want.text, "submit": True, "target_label": f"WhatsApp message to {want.to}"}
    verdict = gate.check("desktop_type", args, plan=control.whole_goal(), user_requested=False)
    if not getattr(verdict, "allowed", True):
        why = SimpleNamespace(
            risk=getattr(verdict, "risk", "high"),
            reason=f"Send this WhatsApp message to {want.to}: \u201c{want.text}\u201d",
        )
        answer = control.ask(device_approvals.hold("desktop_type", args, why, lambda: {"ok": True}))
        if not answer.get("ok"):
            return ended(False, "Not sent.", cancelled=bool(answer.get("cancelled")), denied=True)
    if control.interrupted():
        return ended(False, "Not sent.", cancelled=True)

    link = f"whatsapp://send?phone={want.number}&text={quote(want.text)}"
    try:
        front_window.open_and_wait(lambda: os.startfile(link), "WhatsApp")  # noqa: S606
    except OSError:
        return ended(False, "Not sent: WhatsApp is not installed on this computer.")
    control.did({"tool": "desktop_open", "args": {"target": "WhatsApp"}, "result": {"ok": True}})

    until, ready = time.monotonic() + READY_SECONDS, None
    while ready is None and time.monotonic() < until:
        if control.interrupted():
            return ended(False, "Not sent.", cancelled=True)
        window, seen = _in_front()
        ready = _filled_in(want, seen) if window else None
        if ready is None and _draft(want, seen):
            return ended(False, f"Not sent: the chat with {want.to} had an unsent draft in it, and the new words are "
                                "after it now. Clear or send that yourself, then ask me again.")
        if ready is None:
            time.sleep(0.2)
    if ready is None:
        return ended(False, f"Not sent: I could not see the message ready in the chat with {want.to}.")

    done = click(x=ready[1].middle[0], y=ready[1].middle[1], target_label="Send")
    control.did({"tool": "desktop_click", "args": {"target_label": "Send"}, "result": done})
    if not done.get("ok"):
        return ended(False, f"Not sent: {done.get('error') or 'Send could not be pressed.'}")
    until = time.monotonic() + SENT_SECONDS
    while time.monotonic() < until:
        time.sleep(0.2)
        window, seen = _in_front()
        same = [c for c in seen if c.kind == "text box" and c.name == ready[0].name]
        if window and same and not any(want.text in c.state for c in same):
            return ended(True, f"Sent \u201c{want.text}\u201d to {want.to} on WhatsApp.")
    return ended(False, "I pressed Send, but could not see that it went. Look in WhatsApp before you send it again.")
