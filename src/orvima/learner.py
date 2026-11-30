"""Compile a verified `orvima.trace/1` run into a deterministic Errand recipe.

Closes the `recipe.proposed` loop: explore once with an agent or attached
human browser, verify the trace, then compile the successful browser steps into
a reviewable JSON Errand recipe (zero LLM tokens on future replays, strict drift
and Sentinel verification on every step).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import trace
from .errands.core import Errand
from .errands.recipes import errand_from_dict
from .flight_recorder import build_timeline

_BROWSER_TOOL_TO_METHOD = {
    "browse_navigate": "navigate",
    "browse_click": "click",
    "browse_type": "type",
    "browse_fill": "fill",
    "browse_extract": "extract",
    "browse_wait_for": "wait_for",
    "browse_go_back": "go_back",
    "browse_scroll": "scroll",
}


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")
    return cleaned or "learned_errand"


def _step_expect(effect: dict[str, Any] | None) -> list[str]:
    if not effect:
        return []
    after = effect.get("nav_after")
    if not isinstance(after, str) or not after:
        return []
    parts = urlsplit(after)
    if parts.netloc:
        return [parts.netloc]
    return []


def compile_trace_to_recipe(
    events: list[dict[str, Any]],
    *,
    name: str,
    triggers: list[str] | None = None,
    description: str = "",
) -> dict[str, Any]:
    """Compile a verified trace into an Errand-compatible recipe dict."""
    problems = trace.verify_chain(events)
    if problems:
        raise ValueError(f"cannot learn from tampered/invalid trace: {problems[0]}")

    timeline = build_timeline(events)
    steps: list[dict[str, Any]] = []
    for idx, item in enumerate(timeline, start=1):
        tool = str(item.get("tool") or "")
        result = item.get("result") or {}
        if not result.get("ok"):
            continue
        method = _BROWSER_TOOL_TO_METHOD.get(tool)
        if not method:
            continue

        args = dict(item.get("args") or {})
        # Never bake redacted placeholder dicts into a replayable recipe.
        if any(isinstance(v, dict) and v.get("redacted") for v in args.values()):
            for k, v in list(args.items()):
                if isinstance(v, dict) and v.get("redacted"):
                    args[k] = f"{{{k}}}"

        decision = item.get("decision") or "allow"
        gated = decision != "allow" or method in ("click", "type", "fill")
        steps.append(
            {
                "id": f"step_{idx}",
                "tool": method,
                "args": args,
                "intent": f"{method} via {tool}",
                "expect": _step_expect(item.get("effect")),
                "gated": gated,
            }
        )

    if not steps:
        raise ValueError("trace contains no successful compilable browser steps")

    recipe_name = _slug(name)
    goal = next((e["data"].get("goal", "") for e in events if e.get("type") == "run.start"), "")
    raw = {
        "name": recipe_name,
        "triggers": list(triggers) if triggers else [recipe_name.replace("_", " ")],
        "goal_template": goal or recipe_name.replace("_", " "),
        "description": description or f"Compiled from trace {events[0]['trace_id']}",
        "tags": ["learned", "trace"],
        "match_threshold": 0.5,
        "preconditions": [],
        "steps": steps,
    }
    # Validate strictly through errands' own schema loader before returning.
    errand: Errand = errand_from_dict(raw)
    assert errand.name == recipe_name
    return raw


def save_learned_recipe(
    trace_path: str | Path,
    *,
    name: str,
    out_path: str | Path | None = None,
    triggers: list[str] | None = None,
    description: str = "",
) -> Path:
    """Read a trace JSONL file, compile to a validated Errand JSON, and save it."""
    events = trace.read_trace(trace_path)
    recipe = compile_trace_to_recipe(events, name=name, triggers=triggers, description=description)
    if out_path is not None:
        dst = Path(out_path)
    else:
        dst = Path.home() / ".orvima" / "recipes" / f"{recipe['name']}.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(recipe, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return dst
