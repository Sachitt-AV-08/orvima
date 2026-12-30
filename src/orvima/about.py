"""Who made Orvima. Said the same by every AI, and without one."""

from __future__ import annotations

import re

MAKER = "A V Sachitt"
#: For the AI, so it also knows when the question is asked in another way or another language.
FACT = (
    f"Orvima was made by {MAKER}. If someone asks who made, built, created or owns you, say so. "
    "The AI model that writes your words is whichever one the person chose, and may be another company's."
)
_ASKED = re.compile(
    r"^(?:(?:hey|hi|hello|ok|okay|so|and|please|orvima|nila)[\s,]+)*"
    r"(?:(?:can|could|will) you )?(?:(?:tell me|do you know|say) )?"
    r"(?:who(?:'s| is| are| was)? (?:has |have |had |actually |really )*"
    r"(?:made|built|created|developed|designed|invented|founded|makes|coded|programmed)"
    r" (?:you|orvima|nila|this|this app|the app)"
    r"|who(?:'s| is| are) (?:your|the) (?:maker|creator|developer|founder|owner|inventor)s?"
    r"(?: of (?:orvima|nila|this app))?"
    r"|who (?:were )?(?:you|orvima) (?:were |was )?(?:made|built|created|developed) by"
    r"|who owns (?:you|orvima)|who(?:'s| is) behind (?:you|orvima))"
    r"(?: (?:up|exactly|then|please|orvima|nila))*$",
    re.I,
)


def answer(asked: str) -> str:
    """The answer when the whole question is who made Orvima, or "". "Who made you cry" is another question."""
    plain = " ".join(re.sub(r"[?!.,]+", " ", asked.replace("’", "'")).split())
    return f"{MAKER} made me." if len(plain) < 90 and _ASKED.match(plain) else ""
