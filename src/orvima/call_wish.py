"""Whether the owner's own words ask to be rung about a task, and when.

"Book the table and call me when it's done." "Only ring me if it fails."
"If the price is under 500, give me a call." "Don't call me."

It must not mistake words meant for somebody else, as in: text Ravi "call me
when you're free". The Android app reads the same sentences with the same rules
(CallWish.kt), and both are held to tests/call_wishes.tsv.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Ring when it ends; only if it fails or gets stuck; only if something turned out true; not at all.
END, PROBLEM, IF, NEVER = "end", "problem", "if", "never"


@dataclass(frozen=True)
class Wish:
    when: str
    #: For IF, what has to be true, in the owner's words.
    condition: str = ""


_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|‘[^’]*’|(?<!\w)'[^']*'(?!\w)")
_BY_CALL = r"(?:by|with|over|on|through|via)\s+(?:an?\s+|the\s+|my\s+)?(?:phone\s*call|phone|call)\b"
_CALL = re.compile(
    r"\b(?:(?:call|ring|phone|buzz)\s+me\b(?:\s+(?:back|up)\b)?"
    r"|give\s+me\s+an?\s+(?:quick\s+)?(?:phone\s*)?(?:call|ring|buzz)\b(?:\s+back\b)?"
    r"|(?:(?:inform|tell|notify|update|alert)\s+me|let\s+me\s+know)\s+(?:only\s+)?" + _BY_CALL + ")"
    r"(?:\s+on\s+(?:my|the)\s+(?:phone|mobile|cell)\b)?",
    re.I,
)
#: "tell me when it is done with a call"
_LATE_CALL = re.compile(
    r"\b(?:(?:inform|tell|notify|update|alert)\s+me|let\s+me\s+know)\s+(.{3,100}?),?\s+(?:by|with|over|through|via)\s+"
    r"(?:an?\s+)?(?:phone\s*)?call\b",
    re.I,
)
_WHEN = r"when|whenever|once|after|as soon as|the moment|until|before"
_SOFT = r"(?:only|just|please|also|then|right away|immediately|but)"
_TAIL = re.compile(
    rf"^(?:$|[,)(–—-]|(?:{_SOFT}\s+)*(?:{_WHEN}|if|in case|unless|then|only|later|afterwards|at the end|and|or|with"
    r"|please|about|so|either way|to (?:tell|say|let|report|confirm))\b)",
    re.I,
)
_CONDITION = re.compile(rf"^(?:{_SOFT}\s+|,\s*)*({_WHEN}|if|in case|unless)\s+([^,]+)", re.I)
_CONDITION_FIRST = re.compile(
    rf"(?:^|\W)({_WHEN}|if|in case)\s+([^,]{{2,160}}?)(?:,\s*|\s+)(?:{_SOFT}\s+)*$", re.I
)
#: What may stand right before "call me" when it is said to Orvima.
_TO_ORVIMA = re.compile(rf"(?:^|[,)–—-]|\b(?:and|{_SOFT}|so|or|plus|you|that|it|done|finished|ready))\s*$", re.I)
#: "ask him if he wants to call me"
_NOT_A_CONDITION = re.compile(
    r"\b(?:to|can|could|will|would|should|must|might|may|please have (?:him|her|them))\s*$", re.I
)
_SAYING = re.compile(
    r"\b(?:text|message|msg|tell|ask|reply|write|say|saying|says|type|post|comment|whatsapp|dm|email|mail|remind)\b",
    re.I,
)
_NOT = re.compile(r"\b(?:don'?t|do\s+not|never|no\s+need\s+to|need\s+not|needn'?t|not\s+to)\s+(?:\w+\s+)?$", re.I)
_NOT_AT_ALL = re.compile(r"\bwithout\s+(?:calling|ringing|phoning)\s+me\b", re.I)
#: Said to a person, not to a program.
_TO_A_PERSON = re.compile(
    r"^\W*(?:when|whenever|once|if|as soon as)\s+"
    r"(?:you'?re|you\s+are|you'?ve|you\s+have|you\s+get|you\s+can|you\s+reach)\s+"
    r"(?:\w+\s+)?(?:free|available|back|home|up|around|awake|able|time|a\s+(?:minute|moment|second|chance)|there|here)\b"
    r"|^\W*(?:when|whenever|if|as soon as)\s+you\s+can\b",
    re.I,
)
_PROBLEM = re.compile(
    r"\b(?:fail\w*|go(?:es)?\s+wrong|went\s+wrong|errors?|problems?|trouble|stuck|issues?|(?:doesn|didn|can|couldn|won)'?t"
    r"|cannot|not\s+(?:work|finish|able)\w*"
    r"|need\w*\s+(?:me|my|help|anything|permission|approval|an?\s+(?:ok\w*|answer|decision))|have\s+a\s+question)\b",
    re.I,
)
_FINISH = re.compile(r"\b(?:done|finish\w*|complet\w*|over|ready|through|ends?|ended)\b", re.I)


def _wish(word: str, condition: str) -> Wish:
    word, condition = word.lower(), re.sub(r"\s+(?:please|then|only)$", "", condition.strip(" ,"), flags=re.I)
    if word == "before" or _PROBLEM.search(condition):
        return Wish(PROBLEM)
    if word in ("if", "in case", "unless") and not _FINISH.search(condition):
        return Wish(IF, condition)
    return Wish(END)


def _in_sentence(sentence: str) -> Wish | None:
    never = bool(_NOT_AT_ALL.search(sentence))
    for call in _CALL.finditer(sentence):
        before, after = sentence[: call.start()], sentence[call.end():].strip()
        # The last clause: "Email Ravi the file and call me" says nothing to Ravi about calling.
        clause = re.split(r",|\b(?:and|then|also)\b", before)[-1]
        if not _TAIL.match(after) or _TO_A_PERSON.match(after) or _SAYING.search(clause):
            continue
        asked = _CONDITION.match(after)
        if _NOT.search(before):
            if asked and asked.group(1).lower() in ("unless", "until"):
                return _wish(asked.group(1), asked.group(2))
            never = True
            continue
        first = _CONDITION_FIRST.search(before)
        if first and (_NOT_A_CONDITION.search(before) or _SAYING.search(before[: first.start()].split(",")[-1])):
            first = None
        if not first and not _TO_ORVIMA.search(before):
            continue
        if asked and asked.group(1).lower() != "unless":
            return _wish(asked.group(1), asked.group(2))
        return _wish(first.group(1), first.group(2)) if first else Wish(END)
    late = _LATE_CALL.search(sentence)
    if late:
        asked = _CONDITION.match(late.group(1))
        return _wish(asked.group(1), asked.group(2)) if asked else Wish(END)
    return Wish(NEVER) if never else None


def call_wish(text: str) -> Wish | None:
    """What the owner asked about being rung, or None if they said nothing of it."""
    text = _QUOTED.sub(" … ", str(text or "").replace("’", "'"))
    never = None
    for sentence in re.split(r"(?<=[.!?])\s+|[\n;]+", text):
        head, colon, _ = sentence.partition(":")
        if colon and _SAYING.search(head):
            sentence = head
        found = _in_sentence(sentence.strip().rstrip(".!?").strip())
        if found and found.when != NEVER:
            return found
        never = never or found
    return never


_RUNG = (
    "\n\n(Orvima itself rings the person about this when it ends, if they asked for that. Do not place or arrange "
    "that call. Words meant for somebody else stay as they are.)"
)


def told(goal: str, wish: Wish | None) -> str:
    """The goal as the AI should read it, so that it does not try to do the ringing."""
    if wish is None or wish.when == NEVER:
        return goal
    if wish.when != IF:
        return goal + _RUNG
    return (
        f"{goal}{_RUNG}\n(When you finish, begin the summary with YES: if this turned out to be true, or NO: if it did "
        f"not, and then give the facts. This: {wish.condition})"
    )


def verdict(summary: str) -> tuple[bool | None, str]:
    """The YES or NO that `told` asked for, and the summary without it."""
    said = re.match(r"\s*(yes|no)\b\s*[:.,–—-]*\s*", str(summary or ""), re.I)
    if not said:
        return None, str(summary or "")
    rest = summary[said.end():]
    return said.group(1).lower() == "yes", rest[:1].upper() + rest[1:]
