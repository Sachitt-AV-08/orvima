"""What the parts of the engine agree on. Nothing here does any work.

The engine (`core`) knows no browser and no Windows. A pair of `Hands` knows one
place. `routes` remembers jobs that were proved, so they can run without an AI.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Part:
    """One thing on the screen that can be used."""

    name: str
    kind: str  # "button", "link", "text box", "checkbox", "list box", ... as in orvima.controls
    state: str = ""  # what a box holds, "on" or "off", "(hidden)" for a password. Never stored, never sent
    ref: str = ""  # how the hands find it again. Good for this view only


@dataclass(frozen=True)
class View:
    """What is there now."""

    place: str  # the app or the site, such as "web:example.com" or "pc:calculator"
    title: str = ""
    parts: tuple[Part, ...] = ()
    shown: Mapping[str, Any] = field(default_factory=dict)  # what the AI is given, as a tool result with "ok"


@dataclass(frozen=True)
class Step:
    tool: str
    args: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Meaning:
    """A step in words that still hold when the same page is opened again."""

    kind: str  # "open", "press", "write", "choose", "keys", "read" or "other"
    name: str = ""  # the part's name, the address, or the keys
    text: str = ""  # what is written or chosen
    part: str = ""  # the part's kind


class Hands(Protocol):
    """All that is different between one place and another."""

    def look(self) -> View: ...

    def do(self, step: Step) -> dict[str, Any]:
        """Run it once. Always a dict with "ok", and "error" when it is false. Never raises.

        "nothing_done": True says for certain that it was not even tried, so another try is safe.
        """

    def judged(self, step: Step) -> dict[str, Any]:
        """The arguments as the safety gate must see them, with what the target is really called right now."""

    def meaning(self, step: Step, view: View) -> Meaning: ...

    def aim(self, meaning: Meaning, view: View) -> Step | None:
        """The step that does this here. None unless exactly one part has that name and kind."""

    def missing(self, done: list[tuple[Step, Meaning]], view: View) -> str:
        """The name of a box that plainly does not hold what was written in it. Empty when none."""

    def proved(self, done: list[tuple[Step, Meaning]], before: View, after: View) -> bool:
        """Whether every step can be found again in what is there now. False when unsure.

        Hands with `proves_by_looking = True` ask no AI for this, so it is asked after each plan, to stop in time.
        """


class Owner(Protocol):
    """The person the work is for."""

    def stopped(self) -> bool: ...

    def allow(self, step: Step, judged: Mapping[str, Any], verdict: Any) -> bool:
        """Ask, and wait for the answer. False for no, for no answer and for stopped."""

    def did(self, entry: Mapping[str, Any]) -> None:
        """Told after every step."""
