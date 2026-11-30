"""Unit tests for errands bridges (orvima_bridge + sentinel_bridge)."""

from __future__ import annotations

import pytest

from orvima.errands.core import ApprovalRequest, PlanContext
from orvima.errands.orvima_bridge import OrvimaBrowser, ToolError
from orvima.errands.sentinel_bridge import describe_step, make_classifier
from orvima.sentinel.classify import Classifier
from orvima.sentinel.embed import HashingEmbedder
from orvima.sentinel.policy import ClassifierMode, Policy


class _FakeController:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.page = type("P", (), {"url": "https://acme.dev/cart"})()

    def snapshot(self) -> dict:
        return {"url": "https://acme.dev/cart", "items": [{"ref": "e1", "text": "Pay"}]}

    def navigate(self, url: str) -> dict:
        self.calls.append(("navigate", {"url": url}))
        return {"ok": True, "url": url}

    def click(self, selector: str) -> dict:
        self.calls.append(("click", {"selector": selector}))
        return {"ok": True}

    def type(self, selector: str, text: str) -> dict:
        self.calls.append(("type", {"selector": selector, "text": text}))
        return {"ok": True}

    def fill(self, selector: str, text: str) -> dict:
        self.calls.append(("fill", {"selector": selector, "text": text}))
        return {"ok": True}

    def extract(self, selector: str) -> dict:
        self.calls.append(("extract", {"selector": selector}))
        return {"ok": True, "text": "Total"}

    def wait_for(self, selector: str, timeout_ms: int = 10000) -> dict:
        self.calls.append(("wait_for", {"selector": selector, "timeout_ms": timeout_ms}))
        return {"ok": True}

    def go_back(self) -> dict:
        self.calls.append(("go_back", {}))
        return {"ok": True}

    def scroll(self, direction: str = "down") -> dict:
        self.calls.append(("scroll", {"direction": direction}))
        return {"ok": True}


def test_orvima_browser_adapter_and_errors() -> None:
    ctrl = _FakeController()
    adapter = OrvimaBrowser(ctrl)
    assert adapter.url == "https://acme.dev/cart"
    assert adapter.snapshot()["url"] == "https://acme.dev/cart"
    assert adapter.snapshot_safe()["url"] == "https://acme.dev/cart"

    adapter.navigate("https://acme.dev")
    adapter.click("#pay")
    adapter.type("#q", "hi")
    adapter.fill("#name", "orvima")
    adapter.extract("#total")
    adapter.wait_for("#done", 500)
    adapter.go_back()
    adapter.scroll("up")
    assert len(ctrl.calls) == 8

    class _Broken:
        page = None

        def snapshot(self) -> dict:
            raise RuntimeError("boom")

        def click(self, selector: str) -> dict:
            raise RuntimeError("not clickable")

    broken = OrvimaBrowser(_Broken())
    assert broken.url == ""
    assert broken.snapshot_safe() == {}
    with pytest.raises(ToolError, match="click failed"):
        broken.click("#x")


def test_sentinel_bridge_classify_and_describe() -> None:
    policy = Policy(Classifier(HashingEmbedder()), classifier_mode=ClassifierMode.ADVISORY)
    classify = make_classifier(policy, page_url=lambda: "https://acme.dev/checkout")
    ctx = PlanContext(
        errand="checkout",
        step_id="confirm",
        step_index=1,
        step_count=2,
        goal="complete order",
        intent="click pay",
    )
    decision = classify("browse_click", {"selector": "button:has-text('Pay now')"}, ctx)
    assert decision.needs_human is True

    req = ApprovalRequest(
        step_id="confirm",
        tool="browse_click",
        args={"selector": "#pay"},
        risk=decision.risk.value,
        reason=decision.reason,
        detail={"plan": ctx.summary()},
    )
    desc = describe_step(req)
    assert "risk=" in desc and "plan:" in desc
