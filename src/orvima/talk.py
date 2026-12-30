"""Answers as they are written, so nobody waits for the last word to see or hear the first."""

from __future__ import annotations

import json
import queue
import re
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

#: A first piece shorter than this sounds chopped off, so it takes the next sentence with it.
FIRST_PIECE = 12
#: Later pieces are longer: there is time, and speech flows better.
NEXT_PIECE = 60
#: With no full stop by here, a comma will do.
LONG_PIECE = 160
#: The most that is said in one turn of a call.
MOST_SAID = 900
_END = re.compile(r"(?<=[.!?।？！。])[\"'”’)]*\s+")
_PAUSE = re.compile(r"(?<=[,;:])\s+")
#: "Dr. Rao" and "at 5 p.m. today" are not two sentences.
_NOT_AN_END = re.compile(r"(?:\b(?:mr|mrs|ms|dr|st|vs|etc|no|prof|sr|jr|e\.g|i\.e|a\.m|p\.m)|\b[a-z]|\b\d+)\.$", re.I)


def pieces(protocol: str, base: str, key: str, model: str, msgs: list[dict[str, str]], *,
           max_tokens: int | None = None, temperature: float | None = None, timeout: float = 120.0,
           quick: bool = False) -> Iterator[str]:
    """What the AI writes, bit by bit. Raises httpx errors before the first bit, as an ordinary request does."""
    import httpx  # noqa: PLC0415

    ask = {"gemini": _gemini, "anthropic": _anthropic}.get(protocol, _openai)
    url, headers, payload, read = ask(base.rstrip("/"), key, model, msgs, max_tokens, temperature, quick)
    limits = httpx.Timeout(timeout, connect=min(timeout, 10.0))
    for _ in range(2):
        with httpx.stream("POST", url, headers=headers, json=payload, timeout=limits) as answer:
            if answer.status_code >= 400:
                answer.read()
                refused = [
                    k for k in ("temperature", "think", "chat_template_kwargs", "options", "keep_alive")
                    if k in payload and k in answer.text
                ]
                if answer.status_code in (400, 404, 415, 422) and refused:
                    for k in refused:  # not every model takes every option
                        del payload[k]
                    continue
                answer.raise_for_status()
            for line in answer.iter_lines():
                if not line.startswith("data:"):
                    continue
                said = line[5:].strip()
                if said == "[DONE]":
                    return
                try:
                    row = json.loads(said)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    if row.get("error"):
                        raise RuntimeError(f"the AI service stopped: {str(row['error'])[:200]}")
                    bit = read(row)
                    if bit:
                        yield bit
            return


def _openai(base, key, model, msgs, max_tokens, temperature, quick):
    payload: dict[str, Any] = {"model": model, "messages": msgs, "stream": True}
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if temperature is not None:
        payload["temperature"] = temperature
    if ":11434" in base:
        payload |= {"think": False, "keep_alive": "30m"}

    def read(row: dict) -> str:
        delta = ((row.get("choices") or [{}])[0] or {}).get("delta") or {}
        return str(delta.get("content") or "")

    return f"{base}/chat/completions", {"Authorization": f"Bearer {key or 'none'}"}, payload, read


def _gemini(base, key, model, msgs, max_tokens, temperature, quick):
    config: dict[str, Any] = {}
    if max_tokens is not None:
        config["maxOutputTokens"] = max_tokens
    if temperature is not None:
        config["temperature"] = temperature
    if quick:
        config["thinkingConfig"] = {"thinkingLevel": "low"}
    payload: dict[str, Any] = {
        "contents": [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
            for m in msgs if m["role"] != "system"
        ],
        "generationConfig": config,
    }
    system = _system(msgs)
    if system:
        payload["system_instruction"] = {"parts": [{"text": system}]}

    def read(row: dict) -> str:
        parts = (((row.get("candidates") or [{}])[0] or {}).get("content") or {}).get("parts") or []
        return "".join(str(p.get("text", "")) for p in parts if not p.get("thought"))

    # The key goes in a header: error texts repeat the address.
    return f"{base}/models/{model}:streamGenerateContent?alt=sse", {"x-goog-api-key": key}, payload, read


def _anthropic(base, key, model, msgs, max_tokens, temperature, quick):
    # Current models think before answering, that counts here, and they refuse `temperature`.
    payload = {
        "model": model, "max_tokens": max(max_tokens or 0, 16000), "stream": True, "system": _system(msgs),
        "messages": [m for m in msgs if m["role"] != "system"],
    }

    def read(row: dict) -> str:
        delta = row.get("delta") or {}
        if delta.get("stop_reason") == "refusal":
            raise RuntimeError("the model declined this request")
        return str(delta.get("text") or "") if delta.get("type") == "text_delta" else ""

    return f"{base}/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, payload, read


def _system(msgs: list[dict[str, str]]) -> str:
    return "\n".join(m["content"] for m in msgs if m["role"] == "system")


def from_pool(pool: Any, msgs: list[dict[str, str]]) -> Iterator[str]:
    """The same from the saved free keys. A model counts as answering once its first bit is here; until then
    another one can take over, so a busy model is never noticed."""
    from .planner import PlannerReplyError  # noqa: PLC0415

    def begin(slot: Any) -> tuple[str, Iterator[str]]:
        p = slot.planner(plain=True)
        where = slot.service.provider, slot.service.base, slot.key, slot.model
        rest = pieces(*where, msgs, timeout=p.timeout, quick=True)
        first = next(rest, None)
        if first is None:
            raise PlannerReplyError("the model sent back nothing")
        return first, rest

    (first, rest), _slot = pool.call(begin, timed=False)
    yield first
    yield from rest


def without_thoughts(bits: Iterator[str]) -> Iterator[str]:
    """The same bits without what a model writes between <think> and </think>."""
    held, inside = "", False
    for bit in bits:
        held += bit
        while True:
            tag = "</think>" if inside else "<think>"
            at = held.find(tag)
            if at >= 0:
                if not inside and at:
                    yield held[:at]
                held, inside = held[at + len(tag):], not inside
                continue
            keep = next((n for n in range(len(tag) - 1, 0, -1) if held.endswith(tag[:n])), 0)
            ready, held = held[:len(held) - keep], held[len(held) - keep:]
            if ready and not inside:
                yield ready
            break
    if held and not inside:
        yield held


def as_spoken(text: str) -> str:
    """Written words as they are said: no signs, no name in front."""
    text = " ".join(re.sub(r"[*_`#]+", "", text).split())
    return re.sub(r"^(You|Orvima):\s*", "", text)[:MOST_SAID]


def sentences(bits: Iterator[str]) -> Iterator[str]:
    """Pieces to say one after another, each as soon as it is whole."""
    raw, done, least = "", 0, FIRST_PIECE
    for bit in bits:
        raw += bit
        while True:
            left = as_spoken(raw + "|")[:-1][done:]  # the bar keeps a last space, which ends a sentence
            cut = _cut(left, least)
            if not cut:
                break
            if left[:cut].strip():
                yield left[:cut].strip()
            done, least = done + cut, NEXT_PIECE
    left = as_spoken(raw)[done:].strip()
    if left:
        yield left


def _cut(text: str, least: int) -> int:
    for end in _END.finditer(text):
        if end.end() >= least and not _NOT_AN_END.search(text[: end.start()]):
            return end.end()
    if len(text) > LONG_PIECE:
        return next((p.end() for p in _PAUSE.finditer(text) if p.end() >= least), 0)
    return 0


def spoken(parts: Iterator[str], speak: Callable[[str], Any]) -> Iterator[tuple[str, Any]]:
    """Say each part while the next is still being written.

    Gives ("audio", what `speak` returned) in the order of the parts, and ("text", all the words) once they are all
    known. Whatever goes wrong is raised here, after the parts that went well.
    """
    news: queue.SimpleQueue[tuple[str, int, Any]] = queue.SimpleQueue()
    stop = threading.Event()

    def make(i: int, part: str) -> None:
        try:
            news.put(("audio", i, None if stop.is_set() else speak(part)))
        except Exception as exc:  # noqa: BLE001 - raised again below
            news.put(("trouble", i, exc))

    def write() -> None:
        said: list[str] = []
        try:
            for part in parts:
                if stop.is_set():
                    return
                hands.submit(make, len(said), part)
                said.append(part)
            news.put(("text", len(said), " ".join(said)))
        except Exception as exc:  # noqa: BLE001
            news.put(("broke", len(said), exc))

    with ThreadPoolExecutor(max_workers=2) as hands:
        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        ready: dict[int, tuple[str, Any]] = {}
        turn, total, broke = 0, None, None
        try:
            while total is None or turn < total:
                kind, i, what = news.get()
                if kind == "text":
                    total = i
                    yield "text", what
                elif kind == "broke":
                    total, broke = i, what
                else:
                    ready[i] = (kind, what)
                while turn in ready:
                    kind, what = ready.pop(turn)
                    if kind == "trouble":
                        raise what
                    yield "audio", what
                    turn += 1
            if broke is not None:
                raise broke
        finally:
            stop.set()
