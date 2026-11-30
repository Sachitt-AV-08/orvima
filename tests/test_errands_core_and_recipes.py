"""Unit tests for errands.core and errands.recipes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from orvima.errands.core import (
    Errand,
    ErrandError,
    ErrandRunner,
    ErrandState,
    Precondition,
    RefusalReason,
    Step,
    match,
    score_match,
)
from orvima.errands.recipes import errand_from_dict, load_dir, load_json, registry


class _MemBrowser:
    def __init__(self, text: str = "welcome cart checkout") -> None:
        self.text = text
        self.calls: list[str] = []

    def snapshot(self) -> dict:
        return {"url": "https://acme.dev", "body": self.text}

    def navigate(self, url: str) -> dict:
        self.calls.append(f"navigate:{url}")
        return {"ok": True}

    def click(self, selector: str) -> dict:
        self.calls.append(f"click:{selector}")
        self.text = "order confirmed thank you"
        return {"ok": True}

    def type(self, selector: str, text: str) -> dict:
        self.calls.append(f"type:{selector}")
        return {"ok": True}

    def fill(self, selector: str, text: str) -> dict:
        self.calls.append(f"fill:{selector}")
        return {"ok": True}

    def extract(self, selector: str) -> dict:
        return {"ok": True, "text": self.text}

    def wait_for(self, selector: str, timeout_ms: int = 10000) -> dict:
        return {"ok": True}

    def go_back(self) -> dict:
        return {"ok": True}

    def scroll(self, direction: str = "down") -> dict:
        return {"ok": True}


def test_errand_matching_and_runner_flow() -> None:
    errand = Errand(
        name="checkout_cart",
        triggers=("checkout", "pay order"),
        goal_template="complete checkout",
        preconditions=(
            Precondition(id="session", reject=("session expired",), is_drift=True),
            Precondition(id="has_cart", expect=("cart",)),
        ),
        steps=(
            Step(id="nav", tool="browse_navigate", args={"url": "https://acme.dev/cart"}, gated=False),
            Step(
                id="pay",
                tool="browse_click",
                args={"selector": "#pay"},
                intent="place order",
                expect=("order confirmed",),
                reject=("payment declined",),
                gated=True,
            ),
        ),
        match_threshold=0.2,
    )

    assert score_match("checkout my cart", errand) > 0
    matched = match("checkout my cart", [errand])
    assert matched is not None and matched.errand.name == "checkout_cart"

    # Drift precondition wins over plain miss.
    drift_runner = ErrandRunner(_MemBrowser("Session expired please sign in"))
    drift_res = drift_runner.run(errand)
    assert drift_res.state == ErrandState.REFUSED
    assert drift_res.refused == RefusalReason.DRIFT

    # Missing normal precondition refuses cleanly.
    miss_res = ErrandRunner(_MemBrowser("empty homepage")).run(errand)
    assert miss_res.state == ErrandState.REFUSED
    assert miss_res.refused == RefusalReason.PRECONDITION_FAILED

    # Risky step with no approver refuses; with approver approved=True succeeds.
    decision = type("D", (), {"needs_human": True, "risk": "outward", "reason": "checkout"})()
    refused = ErrandRunner(_MemBrowser(), classify=lambda *_: decision, approver=None).run(errand)
    assert refused.state == ErrandState.REFUSED

    declined = ErrandRunner(_MemBrowser(), classify=lambda *_: decision, approver=lambda _r: False).run(errand)
    assert declined.state == ErrandState.ABANDONED

    done = ErrandRunner(_MemBrowser(), classify=lambda *_: decision, approver=lambda _r: True).run_goal(
        "checkout", [errand]
    )
    assert done.state == ErrandState.DONE
    assert len(done.steps) == 2

    no_match = ErrandRunner(_MemBrowser()).run_goal("book a flight to mars", [errand])
    assert no_match.state == ErrandState.REFUSED
    assert no_match.refused == RefusalReason.NO_MATCH


def test_recipes_loader_and_validation(tmp_path: Path) -> None:
    good = {
        "name": "read_docs",
        "triggers": ["read docs"],
        "description": "Open docs",
        "tags": ["docs"],
        "preconditions": [{"id": "online", "expect": ["docs"], "is_drift": False}],
        "steps": [
            {"id": "s1", "tool": "browse_navigate", "args": {"url": "https://acme.dev"}, "gated": False}
        ],
    }
    p = tmp_path / "read_docs.json"
    p.write_text(json.dumps(good), encoding="utf-8")

    loaded = load_json(p)
    assert loaded.name == "read_docs"
    assert len(load_dir(tmp_path)) == 1
    assert len(registry(tmp_path)) == 1

    with pytest.raises(ErrandError):
        registry(p, p)

    with pytest.raises(ValueError, match="unknown keys"):
        errand_from_dict({**good, "steps": [{"id": "s1", "tool": "browse_click", "expectd": ["x"]}]})

    with pytest.raises(ValueError, match="no steps"):
        errand_from_dict({**good, "steps": []})

    with pytest.raises(ErrandError):
        load_dir(tmp_path / "missing_dir")
