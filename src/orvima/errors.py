"""Shared errors for orvima."""

from __future__ import annotations

import re


class OrvimaError(Exception):
    """Base error: something orvima controlled went wrong."""


class BrowserError(OrvimaError):
    """The browser could not start, or a page action failed."""


class NotPressedError(BrowserError):
    """A click was refused before anything was pressed, so another try is safe."""

    nothing_done = True


class SessionNotFoundError(OrvimaError):
    """A session id was unknown."""


class ToolNotFoundError(OrvimaError):
    """An agent asked for a tool that does not exist."""


class ApprovalDenied(OrvimaError):
    """A human denied an agent action."""


class NoAnswerError(OrvimaError):
    """An AI service did not answer. The text says why and what to do."""


#: Google answers a wrong key with 400.
WRONG_KEY = re.compile(r"API_KEY_INVALID|API key (not valid|expired)", re.I)
#: Most services answer a text that is too long with 400 too.
TOO_LONG = re.compile(r"context.{0,20}(length|size|window)|number of tokens|too long", re.I)


def ai_trouble(exc: BaseException, base: str = "") -> str:
    """Why an AI service did not answer, and what to do, for a person who never saw an HTTP code."""
    answer = getattr(exc, "response", None)  # httpx
    code = getattr(answer, "status_code", None) or getattr(exc, "code", None)  # urllib
    if isinstance(code, int):
        try:
            said = answer.text if answer is not None else exc.read(4000).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - only the words are missing then
            said = ""
        if code in (401, 403) or (code == 400 and WRONG_KEY.search(said)):
            return "The AI service refused the key. Check the key in Settings, or make a new one."
        if code == 402:
            return "The AI service wants payment for this. Choose another AI in Settings."
        if code == 404:
            return "The AI service does not have that model. Choose another one in Settings."
        if code == 413 or (code == 400 and TOO_LONG.search(said)):
            return "This is too long for that AI. Start a new chat, or choose another AI in Settings."
        if code == 429:
            return "The AI service says its limit is reached. Wait a minute, or add another free key in Settings."
        if code >= 500:
            return "The AI service is having trouble. Try again in a minute."
        return f"The AI service refused the request (code {code}). Try again, or choose another AI in Settings."
    kinds = {type(e).__name__ for e in (exc, getattr(exc, "reason", None)) if e is not None}
    if kinds & {"TimeoutError", "ReadTimeout", "ConnectTimeout", "timeout"}:
        return "The AI took too long to answer. Try again."
    if isinstance(exc, OSError) or kinds & {"ConnectError", "ReadError", "RemoteProtocolError"}:
        if "127.0.0.1" in base or "localhost" in base:
            return "The AI on this computer is not answering. Check that Ollama is running."
        return "The AI service could not be reached. Check this computer's internet connection."
    return f"The AI did not answer: {exc}"
