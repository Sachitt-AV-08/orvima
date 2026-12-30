from __future__ import annotations

import ast
import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from orvima.engine.contract import Meaning, Part, Step, View
from orvima.engine.core import Engine


@dataclass
class FakeVerdict:
    allowed: bool = True
    risk: str = "low"
    reason: str = ""


class FakeGate:
    def __init__(self, verdicts: list[FakeVerdict] | None = None, *, error: Exception | None = None) -> None:
        self._verdicts = list(verdicts or [])
        self._error = error
        self.calls: list[dict[str, Any]] = []

    def check(
        self,
        tool: str,
        args: dict[str, Any],
        *,
        session_id: str,
        user_requested: bool,
        plan: str,
    ) -> FakeVerdict:
        self.calls.append(
            {
                "tool": tool,
                "args": copy.deepcopy(args),
                "session_id": session_id,
                "user_requested": user_requested,
                "plan": plan,
            }
        )
        if self._error is not None:
            raise self._error
        if self._verdicts:
            return self._verdicts.pop(0)
        return FakeVerdict(allowed=True)


class FakeOwner:
    def __init__(
        self,
        *,
        allows: list[bool] | None = None,
        stopped_fn: Callable[[], bool] | None = None,
        did_error: Exception | None = None,
    ) -> None:
        self._allows = list(allows or [])
        self._stopped_fn = stopped_fn or (lambda: False)
        self._did_error = did_error
        self.allow_calls: list[tuple[Step, dict[str, Any], Any]] = []
        self.did_calls: list[dict[str, Any]] = []
        self.stopped_checks = 0
        self.on_allow: Callable[[], None] | None = None

    def stopped(self) -> bool:
        self.stopped_checks += 1
        return bool(self._stopped_fn())

    def allow(self, step: Step, judged: Mapping[str, Any], verdict: Any) -> bool:
        self.allow_calls.append((step, copy.deepcopy(dict(judged)), verdict))
        if self.on_allow is not None:
            self.on_allow()
        if self._allows:
            return self._allows.pop(0)
        return False

    def did(self, entry: Mapping[str, Any]) -> None:
        self.did_calls.append(copy.deepcopy(dict(entry)))
        if self._did_error is not None:
            raise self._did_error


class FakeRoutes:
    def __init__(
        self,
        route: list[Meaning] | None = None,
        *,
        find_error: Exception | None = None,
        keep_error: Exception | None = None,
        failed_error: Exception | None = None,
    ) -> None:
        self._route = route
        self._find_error = find_error
        self._keep_error = keep_error
        self._failed_error = failed_error
        self.find_calls: list[tuple[str, str]] = []
        self.keep_calls: list[tuple[str, str, list[tuple[Step, Meaning]]]] = []
        self.failed_calls: list[tuple[str, str]] = []

    def find(self, goal: str, place: str) -> list[Meaning] | None:
        self.find_calls.append((goal, place))
        if self._find_error is not None:
            raise self._find_error
        return self._route

    def keep(self, goal: str, place: str, done: list[tuple[Step, Meaning]]) -> bool:
        self.keep_calls.append((goal, place, list(done)))
        if self._keep_error is not None:
            raise self._keep_error
        return True

    def failed(self, goal: str, place: str) -> None:
        self.failed_calls.append((goal, place))
        if self._failed_error is not None:
            raise self._failed_error


class FakeBrain:
    def __init__(
        self,
        decisions: list[dict[str, Any]] | None = None,
        *,
        error: Exception | None = None,
        on_decide: Callable[[], None] | None = None,
    ) -> None:
        self._decisions = list(decisions or [])
        self._error = error
        self._on_decide = on_decide
        self.calls: list[tuple[str, list[dict[str, Any]]]] = []

    def decide(self, goal: str, history: list[dict[str, Any]]) -> dict[str, Any]:
        self.calls.append((goal, copy.deepcopy(history)))
        if self._on_decide is not None:
            self._on_decide()
        if self._error is not None:
            raise self._error
        return self._decisions.pop(0)


class FakeHands:
    def __init__(
        self,
        views: list[View] | None = None,
        results: list[dict[str, Any]] | None = None,
        *,
        judged_fn: Callable[[Step], dict[str, Any]] | None = None,
        meaning_fn: Callable[[Step, View], Meaning] | None = None,
        aim_fn: Callable[[Meaning, View], Step | None] | None = None,
        missing_values: list[str] | None = None,
        proved_value: bool = True,
        look_error: Exception | None = None,
        judged_error: Exception | None = None,
    ) -> None:
        self._views = list(views or [View(place="web:example.com", title="Home", shown={"ok": True, "url": "/"})])
        self._results = list(results or [])
        self._judged_fn = judged_fn or (lambda step: dict(step.args))
        self._meaning_fn = meaning_fn or self._default_meaning
        self._aim_fn = aim_fn or (lambda meaning, view: Step(tool="click", args={"ref": meaning.name}))
        self._missing_values = list(missing_values or [])
        self._proved_value = proved_value
        self._look_error = look_error
        self._judged_error = judged_error
        self.look_count = 0
        self.do_calls: list[Step] = []
        self.meaning_calls: list[tuple[Step, View]] = []
        self.aim_calls: list[tuple[Meaning, View]] = []
        self.missing_calls: list[tuple[list[tuple[Step, Meaning]], View]] = []
        self.proved_calls: list[tuple[list[tuple[Step, Meaning]], View, View]] = []

    @staticmethod
    def _default_meaning(step: Step, view: View) -> Meaning:
        for part in view.parts:
            if part.ref and part.ref == step.args.get("ref"):
                kind = "write" if part.kind == "text box" else "press"
                return Meaning(kind=kind, name=part.name, text=str(step.args.get("text", "")), part=part.kind)
        if step.tool in ("browse_click", "click"):
            return Meaning(kind="press", name=str(step.args.get("ref", "")))
        if step.tool in ("browse_fill", "fill"):
            return Meaning(kind="write", name=str(step.args.get("ref", "")), text=str(step.args.get("text", "")))
        if step.tool in ("browse_select", "select"):
            return Meaning(kind="choose", name=str(step.args.get("ref", "")), text=str(step.args.get("value", "")))
        return Meaning(kind="other", name=step.tool)

    def look(self) -> View:
        self.look_count += 1
        if self._look_error is not None:
            raise self._look_error
        if len(self._views) > 1:
            return self._views.pop(0)
        return self._views[0]

    def do(self, step: Step) -> dict[str, Any]:
        self.do_calls.append(step)
        if self._results:
            return self._results.pop(0)
        return {"ok": True}

    def judged(self, step: Step) -> dict[str, Any]:
        if self._judged_error is not None:
            raise self._judged_error
        return self._judged_fn(step)

    def meaning(self, step: Step, view: View) -> Meaning:
        self.meaning_calls.append((step, view))
        return self._meaning_fn(step, view)

    def aim(self, meaning: Meaning, view: View) -> Step | None:
        self.aim_calls.append((meaning, view))
        return self._aim_fn(meaning, view)

    def missing(self, done: list[tuple[Step, Meaning]], view: View) -> str:
        self.missing_calls.append((list(done), view))
        if self._missing_values:
            return self._missing_values.pop(0)
        return ""

    def proved(self, done: list[tuple[Step, Meaning]], before: View, after: View) -> bool:
        self.proved_calls.append((list(done), before, after))
        return self._proved_value


def test_gate_is_required() -> None:
    with pytest.raises(ValueError):
        Engine(FakeHands(), FakeBrain(), None)


def test_basic_run_history_and_keep() -> None:
    v0 = View(place="web:shop", parts=(Part("Search", "text box", ref="e1"),), shown={"ok": True, "v": 0})
    v1 = View(place="web:shop", parts=(Part("Search", "text box", state="tea", ref="e1"),), shown={"ok": True, "v": 1})
    v2 = View(place="web:shop", parts=(Part("Search", "text box", state="tea", ref="e1"),), shown={"ok": True, "v": 2})
    hands = FakeHands(views=[v0, v1, v2])
    brain = FakeBrain(
        [
            {"tool": "fill", "args": {"ref": "e1", "text": "tea"}},
            {"done": True, "summary": "searched"},
        ]
    )
    gate = FakeGate()
    routes = FakeRoutes()

    res = Engine(hands, brain, gate, routes=routes, session="s1").run("search tea")

    assert res["ok"] is True
    assert res["summary"] == "searched"
    assert res["steps"] == 1
    assert res["asked_ai"] == 2
    assert res["proved"] is True
    assert res["from_memory"] is False
    assert res["history"][0] == {"kind": "tool", "tool": "look", "args": {}, "result": {"ok": True},
                                 "page": {"ok": True, "v": 0}}
    assert res["history"][1]["page"] == {"ok": True, "v": 1}
    assert gate.calls[0]["session_id"] == "s1"
    assert gate.calls[0]["user_requested"] is False
    assert gate.calls[0]["plan"] == "search tea"
    assert len(routes.keep_calls) == 1
    assert routes.keep_calls[0][0] == "search tea"
    assert routes.keep_calls[0][1] == "web:shop"


def test_rule1_single_hands_do_call_site_and_all_steps_gated() -> None:
    core_path = Path(__file__).resolve().parents[1] / "src" / "orvima" / "engine" / "core.py"
    tree = ast.parse(core_path.read_text(encoding="utf-8"))
    do_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "do"
    ]
    assert len(do_calls) == 1

    v = View(
        place="web:app",
        parts=(Part("One", "button", ref="e1"), Part("Two", "button", ref="e2")),
        shown={"ok": True},
    )
    hands = FakeHands(
        views=[v],
        aim_fn=lambda meaning, view: Step(tool="click", args={"ref": "e2" if meaning.name == "Two" else "e1"}),
    )
    brain = FakeBrain(
        [
            {"tool": "click", "args": {"ref": "e1"}, "then": [{"tool": "click", "args": {"ref": "e2"}}]},
            {"done": True, "summary": "done"},
        ]
    )
    gate = FakeGate()
    Engine(hands, brain, gate).run("click both")
    assert len(hands.do_calls) == 2
    assert len(gate.calls) == 2

    route_hands = FakeHands(views=[v], aim_fn=lambda meaning, view: Step(tool="click", args={"ref": "e1"}))
    route_gate = FakeGate()
    routes = FakeRoutes(route=[Meaning(kind="press", name="One")])
    res = Engine(route_hands, FakeBrain([]), route_gate, routes=routes).run("click one")
    assert res["from_memory"] is True
    assert len(route_gate.calls) == 1


def test_rule2_strips_user_requested_from_brain_and_then_args() -> None:
    v = View(place="web:app", parts=(Part("A", "button", ref="e1"),), shown={"ok": True})
    hands = FakeHands(views=[v], aim_fn=lambda m, view: Step(tool="open", args={"url": "https://x"}))
    brain = FakeBrain(
        [
            {
                "tool": "open",
                "args": {"url": "https://a", "user_requested": True},
                "then": [{"tool": "open", "args": {"url": "https://b", "user_requested": True}}],
            },
            {"done": True, "summary": "ok"},
        ]
    )
    gate = FakeGate()

    res = Engine(hands, brain, gate).run("open pages")

    assert res["ok"] is True
    assert len(gate.calls) == 2
    assert all("user_requested" not in call["args"] for call in gate.calls)
    assert all(call["user_requested"] is False for call in gate.calls)
    assert all("user_requested" not in step.args for step in hands.do_calls)


def test_rule3_denied_without_owner() -> None:
    hands = FakeHands()
    brain = FakeBrain([{"tool": "click", "args": {"ref": "e1"}}])
    gate = FakeGate([FakeVerdict(allowed=False, risk="high", reason="payments blocked")])

    res = Engine(hands, brain, gate).run("pay")

    assert res["ok"] is False
    assert res["denied"] is True
    assert res["steps"] == 0
    assert hands.do_calls == []


def test_rule3_denied_when_owner_says_no() -> None:
    hands = FakeHands()
    brain = FakeBrain([{"tool": "click", "args": {"ref": "e1"}}])
    gate = FakeGate([FakeVerdict(allowed=False, risk="high", reason="confirm delete")])
    owner = FakeOwner(allows=[False])

    res = Engine(hands, brain, gate, owner=owner).run("delete")

    assert res["ok"] is False
    assert res["denied"] is True
    assert res["steps"] == 0
    assert len(owner.allow_calls) == 1
    assert hands.do_calls == []


def test_rule3_owner_yes_counts_for_one_step_only() -> None:
    hands = FakeHands()
    brain = FakeBrain(
        [
            {"tool": "open", "args": {"url": "https://a"}, "then": [{"tool": "open", "args": {"url": "https://b"}}]},
        ]
    )
    gate = FakeGate(
        [
            FakeVerdict(allowed=False, risk="high", reason="first"),
            FakeVerdict(allowed=False, risk="high", reason="second"),
        ]
    )
    owner = FakeOwner(allows=[True, False])

    res = Engine(hands, brain, gate, owner=owner).run("open two")

    assert res["ok"] is False
    assert res["denied"] is True
    assert res["steps"] == 1
    assert len(owner.allow_calls) == 2
    assert len(gate.calls) == 2


def test_rule3_target_changed_after_approval_aborts_step_and_queue() -> None:
    calls = 0

    def judged_fn(step: Step) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"target": "Save" if calls == 1 else "Delete account"}

    hands = FakeHands(judged_fn=judged_fn)
    brain = FakeBrain(
        [
            {"tool": "open", "args": {"url": "https://a"}, "then": [{"tool": "open", "args": {"url": "https://b"}}]},
            {"done": True, "summary": "stopped safely"},
        ]
    )
    gate = FakeGate([FakeVerdict(allowed=False, risk="high", reason="check target")])
    owner = FakeOwner(allows=[True])

    res = Engine(hands, brain, gate, owner=owner).run("save")

    assert res["ok"] is True
    assert res["steps"] == 0
    assert hands.do_calls == []
    assert brain.calls[1][1][-1]["result"]["ok"] is False
    assert "changed" in brain.calls[1][1][-1]["result"]["error"].lower()


def test_rule4_stopped_before_thinking() -> None:
    hands = FakeHands()
    brain = FakeBrain([{"tool": "open", "args": {"url": "https://a"}}])
    owner = FakeOwner(stopped_fn=lambda: True)

    res = Engine(hands, brain, FakeGate(), owner=owner).run("go")

    assert res["ok"] is False
    assert res["cancelled"] is True
    assert res["asked_ai"] == 0
    assert brain.calls == []
    assert hands.do_calls == []


def test_rule4_stopped_after_thinking() -> None:
    stopped = False

    def flip() -> None:
        nonlocal stopped
        stopped = True

    hands = FakeHands()
    brain = FakeBrain([{"tool": "open", "args": {"url": "https://a"}}], on_decide=flip)
    owner = FakeOwner(stopped_fn=lambda: stopped)

    res = Engine(hands, brain, FakeGate(), owner=owner).run("go")

    assert res["ok"] is False
    assert res["cancelled"] is True
    assert res["asked_ai"] == 1
    assert hands.do_calls == []


def test_rule4_stopped_after_allow() -> None:
    stopped = False

    def flip() -> None:
        nonlocal stopped
        stopped = True

    hands = FakeHands()
    brain = FakeBrain([{"tool": "open", "args": {"url": "https://a"}}])
    gate = FakeGate([FakeVerdict(allowed=False, risk="high", reason="ask")])
    owner = FakeOwner(allows=[True], stopped_fn=lambda: stopped)
    owner.on_allow = flip

    res = Engine(hands, brain, gate, owner=owner).run("go")

    assert res["ok"] is False
    assert res["cancelled"] is True
    assert len(owner.allow_calls) == 1
    assert hands.do_calls == []


def test_rule4_stopped_right_before_do() -> None:
    stopped = False

    def judged_fn(step: Step) -> dict[str, Any]:
        nonlocal stopped
        stopped = True
        return dict(step.args)

    hands = FakeHands(judged_fn=judged_fn)
    brain = FakeBrain([{"tool": "open", "args": {"url": "https://a"}}])
    owner = FakeOwner(stopped_fn=lambda: stopped)

    res = Engine(hands, brain, FakeGate(), owner=owner).run("go")

    assert res["ok"] is False
    assert res["cancelled"] is True
    assert hands.do_calls == []


def test_rule5_non_retryable_failure_ends_run() -> None:
    hands = FakeHands(results=[{"ok": False, "error": "timeout"}])
    brain = FakeBrain(
        [
            {
                "tool": "browse_click",
                "args": {"selector": "#submit"},
                "then": [{"tool": "open", "args": {"url": "x"}}],
            },
            {"done": True, "summary": "should not run"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("submit order")

    assert res["ok"] is False
    assert res["steps"] == 1
    assert res["asked_ai"] == 1
    assert len(hands.do_calls) == 1


def test_rule5_retryable_failure_drops_queue_and_asks_brain() -> None:
    v0 = View(place="web:app", shown={"ok": True, "n": 0})
    v1 = View(place="web:app", shown={"ok": True, "n": 1})
    hands = FakeHands(views=[v0, v1], results=[{"ok": False, "error": "timed out waiting for panel"}])
    brain = FakeBrain(
        [
            {"tool": "browse_click", "args": {"selector": "#tab"}, "then": [{"tool": "open", "args": {"url": "x"}}]},
            {"done": True, "summary": "gave up"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("open tab")

    assert res["ok"] is True
    assert res["steps"] == 1
    assert res["asked_ai"] == 2
    assert len(hands.do_calls) == 1
    assert brain.calls[1][1][-1]["result"] == {"ok": False, "error": "timed out waiting for panel"}
    assert brain.calls[1][1][-1]["page"] == {"ok": True, "n": 1}


def test_rule5_max_attempts_and_max_steps() -> None:
    hands = FakeHands()
    brain = FakeBrain(
        [
            {
                "tool": "open",
                "args": {"url": "1"},
                "then": [{"tool": "open", "args": {"url": "2"}}, {"tool": "open", "args": {"url": "3"}}],
            }
        ]
    )
    res_attempts = Engine(hands, brain, FakeGate(), max_steps=5, max_attempts=2).run("many")
    assert res_attempts["ok"] is False
    assert res_attempts["steps"] == 2
    assert len(hands.do_calls) == 2

    default_brain = FakeBrain(
        [
            {
                "tool": "open",
                "args": {"url": "0"},
                "then": [{"tool": "open", "args": {"url": str(i)}} for i in range(1, 7)],
            }
        ]
    )
    default_hands = FakeHands()
    res_default = Engine(default_hands, default_brain, FakeGate(), max_steps=2).run("default cap")
    assert res_default["ok"] is False
    assert res_default["steps"] == 6
    assert len(default_hands.do_calls) == 6

    loop_brain = FakeBrain(
        [
            {"tool": "open", "args": {"url": "1"}},
            {"tool": "open", "args": {"url": "2"}},
        ]
    )
    res_steps = Engine(FakeHands(), loop_brain, FakeGate(), max_steps=1).run("loop")
    assert res_steps["ok"] is False
    assert res_steps["asked_ai"] == 1


def test_rule6_queued_steps_run_without_asking_brain() -> None:
    hands = FakeHands()
    brain = FakeBrain(
        [
            {
                "tool": "open",
                "args": {"url": "1"},
                "then": [{"tool": "open", "args": {"url": "2"}}, {"tool": "open", "args": {"url": "3"}}],
            },
            {"done": True, "summary": "all opened"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("open three")

    assert res["ok"] is True
    assert res["steps"] == 3
    assert res["asked_ai"] == 2


def test_rule6_queued_part_step_reaims_with_fresh_look() -> None:
    v0 = View(place="web:form", parts=(Part("Email", "text box", ref="e1"),), shown={"ok": True, "v": 0})
    v2 = View(place="web:form", parts=(Part("Email", "text box", ref="e9"),), shown={"ok": True, "v": 2})
    v3 = View(place="web:form", parts=(Part("Email", "text box", state="a@b.c", ref="e9"),), shown={"ok": True, "v": 3})
    hands = FakeHands(
        views=[v0, v2, v3],
        aim_fn=lambda m, view: Step(tool="fill", args={"ref": view.parts[0].ref, "text": m.text}),
    )
    brain = FakeBrain(
        [
            {
                "tool": "open",
                "args": {"url": "https://form"},
                "then": [{"tool": "fill", "args": {"ref": "e1", "text": "a@b.c"}}],
            },
            {"done": True, "summary": "filled"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("fill email")

    assert res["ok"] is True
    assert hands.do_calls[1] == Step(tool="fill", args={"ref": "e9", "text": "a@b.c"})


def test_rule6_queued_part_step_aim_none_drops_queue() -> None:
    v0 = View(place="web:form", parts=(Part("Submit", "button", ref="e1"),), shown={"ok": True})
    hands = FakeHands(views=[v0], aim_fn=lambda m, view: None)
    brain = FakeBrain(
        [
            {"tool": "open", "args": {"url": "https://form"}, "then": [{"tool": "click", "args": {"ref": "e1"}}]},
            {"done": True, "summary": "re-planned"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("submit")

    assert res["ok"] is True
    assert res["steps"] == 1
    assert res["asked_ai"] == 2


def test_rule6_queued_part_step_other_name_drops_queue() -> None:
    v0 = View(place="web:form", parts=(Part("Country", "list box", ref="e1"),), shown={"ok": True})
    v1 = View(place="web:form", parts=(Part("Country", "list box", ref="e1"),), shown={"ok": True})
    v2 = View(place="web:form", parts=(Part("Delete", "button", ref="e2"),), shown={"ok": True})

    def meaning_fn(step: Step, view: View) -> Meaning:
        for p in view.parts:
            if p.ref == step.args.get("ref"):
                return Meaning(kind="choose", name=p.name, text="US", part=p.kind)
        return Meaning(kind="other")

    hands = FakeHands(
        views=[v0, v1, v2],
        meaning_fn=meaning_fn,
        aim_fn=lambda m, view: Step(tool="select", args={"ref": "e2", "value": "US"}),
    )
    brain = FakeBrain(
        [
            {
                "tool": "open",
                "args": {"url": "https://form"},
                "then": [{"tool": "select", "args": {"ref": "e1", "value": "US"}}],
            },
            {"done": True, "summary": "aborted queue"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("choose country")

    assert res["ok"] is True
    assert res["steps"] == 1
    assert res["asked_ai"] == 2


def test_rule7_missing_box_rejected_once_then_accepted() -> None:
    hands = FakeHands(missing_values=["Email", ""])
    brain = FakeBrain(
        [
            {"tool": "open", "args": {"url": "https://form"}},
            {"done": True, "summary": "done early"},
            {"tool": "open", "args": {"url": "https://form/fixed"}},
            {"done": True, "summary": "really done"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("fill email")

    assert res["ok"] is True
    assert res["summary"] == "really done"
    assert "Email" in brain.calls[2][1][-1]["result"]["error"]


def test_rule7_missing_box_twice_fails() -> None:
    hands = FakeHands(missing_values=["Email", "Email"])
    brain = FakeBrain(
        [
            {"tool": "open", "args": {"url": "https://form"}},
            {"done": True, "summary": "first claim"},
            {"done": True, "summary": "second claim"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("fill email")

    assert res["ok"] is False
    assert "Email" in res["error"]


def test_rule7_done_when_nothing_ran_returns_ok_unproved() -> None:
    routes = FakeRoutes()
    brain = FakeBrain([{"done": True, "summary": "already visible"}])

    res = Engine(FakeHands(), brain, FakeGate(), routes=routes).run("read title")

    assert res["ok"] is True
    assert res["proved"] is False
    assert res["steps"] == 0
    assert routes.keep_calls == []


def test_rule7_brain_failed_done_skips_missing() -> None:
    hands = FakeHands(missing_values=["Email"])
    brain = FakeBrain(
        [
            {"tool": "open", "args": {"url": "https://form"}},
            {"done": True, "failed": True, "summary": "cannot proceed"},
        ]
    )

    res = Engine(hands, brain, FakeGate()).run("fill email")

    assert res["ok"] is False
    assert res["error"] == "cannot proceed"
    assert hands.missing_calls == []


@pytest.mark.parametrize("case", ["held", "failed", "unproved"])
def test_rule8_routes_keep_skipped_when_not_clean(case: str) -> None:
    if case == "held":
        gate = FakeGate([FakeVerdict(allowed=False, risk="high", reason="ask")])
        owner = FakeOwner(allows=[True])
        results = [{"ok": True}]
        decisions = [{"tool": "open", "args": {"url": "a"}}, {"done": True, "summary": "ok"}]
        proved = True
    elif case == "failed":
        gate = FakeGate()
        owner = None
        results = [{"ok": False, "error": "timed out"}, {"ok": True}]
        decisions = [
            {"tool": "open", "args": {"url": "a"}},
            {"tool": "open", "args": {"url": "b"}},
            {"done": True, "summary": "ok"},
        ]
        proved = True
    else:
        gate = FakeGate()
        owner = None
        results = [{"ok": True}]
        decisions = [{"tool": "open", "args": {"url": "a"}}, {"done": True, "summary": "ok"}]
        proved = False

    routes = FakeRoutes()
    res = Engine(
        FakeHands(results=results, proved_value=proved),
        FakeBrain(decisions),
        gate,
        owner=owner,
        routes=routes,
    ).run("goal")

    assert res["ok"] is True
    assert routes.keep_calls == []


def test_rule9_route_success_from_memory() -> None:
    hands = FakeHands(proved_value=True, aim_fn=lambda m, view: Step(tool="open", args={"url": m.name}))
    routes = FakeRoutes(route=[Meaning(kind="open", name="https://a")])
    brain = FakeBrain([])

    res = Engine(hands, brain, FakeGate(), routes=routes).run("go a")

    assert res["ok"] is True
    assert res["proved"] is True
    assert res["from_memory"] is True
    assert res["asked_ai"] == 0
    assert brain.calls == []
    assert routes.failed_calls == []


def test_rule9_route_aim_none_falls_back_with_history() -> None:
    aims = [Step(tool="open", args={"url": "https://a"}), None]
    hands = FakeHands(aim_fn=lambda m, view: aims.pop(0) if aims else None)
    routes = FakeRoutes(route=[Meaning(kind="open", name="a"), Meaning(kind="open", name="b")])
    brain = FakeBrain([{"done": True, "summary": "recovered"}])

    res = Engine(hands, brain, FakeGate(), routes=routes).run("go ab")

    assert res["ok"] is True
    assert res["from_memory"] is False
    assert res["asked_ai"] == 1
    assert routes.failed_calls == [("go ab", "web:example.com")]
    assert len(brain.calls[0][1]) == 2


def test_rule9_route_retryable_failure_falls_back_to_brain() -> None:
    hands = FakeHands(
        results=[{"ok": False, "error": "timed out"}],
        aim_fn=lambda m, view: Step(tool="open", args={"url": "https://a"}),
    )
    routes = FakeRoutes(route=[Meaning(kind="open", name="a")])
    brain = FakeBrain([{"done": True, "summary": "handled"}])

    res = Engine(hands, brain, FakeGate(), routes=routes).run("go a")

    assert res["ok"] is True
    assert res["from_memory"] is False
    assert res["asked_ai"] == 1
    assert routes.failed_calls == [("go a", "web:example.com")]


def test_rule9_route_unproved_falls_back_to_brain() -> None:
    hands = FakeHands(proved_value=False, aim_fn=lambda m, view: Step(tool="open", args={"url": "https://a"}))
    routes = FakeRoutes(route=[Meaning(kind="open", name="a")])
    brain = FakeBrain([{"done": True, "summary": "checked"}])

    res = Engine(hands, brain, FakeGate(), routes=routes).run("go a")

    assert res["ok"] is True
    assert res["from_memory"] is False
    assert res["asked_ai"] == 1
    assert routes.failed_calls == [("go a", "web:example.com")]


def test_rule9_route_fatal_failure_ends_run() -> None:
    hands = FakeHands(
        results=[{"ok": False, "error": "unknown tool"}],
        aim_fn=lambda m, view: Step(tool="open", args={"url": "https://a"}),
    )
    routes = FakeRoutes(route=[Meaning(kind="open", name="a")])
    brain = FakeBrain([{"done": True, "summary": "should not run"}])

    res = Engine(hands, brain, FakeGate(), routes=routes).run("go a")

    assert res["ok"] is False
    assert res["asked_ai"] == 0
    assert routes.failed_calls == [("go a", "web:example.com")]


def test_rule9_route_denied_ends_run() -> None:
    hands = FakeHands(aim_fn=lambda m, view: Step(tool="open", args={"url": "https://a"}))
    routes = FakeRoutes(route=[Meaning(kind="open", name="a")])
    gate = FakeGate([FakeVerdict(allowed=False, risk="high", reason="no")])
    owner = FakeOwner(allows=[False])
    brain = FakeBrain([{"done": True, "summary": "should not run"}])

    res = Engine(hands, brain, gate, owner=owner, routes=routes).run("go a")

    assert res["ok"] is False
    assert res["denied"] is True
    assert res["asked_ai"] == 0
    assert routes.failed_calls == [("go a", "web:example.com")]


def test_rule10_fatal_exceptions_contained_and_gate_error_blocks_do() -> None:
    res_look = Engine(FakeHands(look_error=RuntimeError("boom")), FakeBrain([]), FakeGate()).run("g")
    assert res_look["ok"] is False and "look" in res_look["error"].lower()

    res_judged = Engine(
        FakeHands(judged_error=RuntimeError("bad target")),
        FakeBrain([{"tool": "open", "args": {"url": "a"}}]),
        FakeGate(),
    ).run("g")
    assert res_judged["ok"] is False and "bad target" in res_judged["error"]

    res_brain = Engine(FakeHands(), FakeBrain(error=RuntimeError("llm down")), FakeGate()).run("g")
    assert res_brain["ok"] is False and "llm down" in res_brain["error"]

    hands_gate = FakeHands()
    res_gate = Engine(
        hands_gate,
        FakeBrain([{"tool": "open", "args": {"url": "a"}}]),
        FakeGate(error=RuntimeError("gate crashed")),
    ).run("g")
    assert res_gate["ok"] is False and "gate crashed" in res_gate["error"]
    assert hands_gate.do_calls == []


def test_rule10_owner_did_and_routes_exceptions_ignored() -> None:
    owner = FakeOwner(did_error=RuntimeError("notify failed"))
    routes_keep = FakeRoutes(keep_error=RuntimeError("keep failed"))
    brain = FakeBrain([{"tool": "open", "args": {"url": "a"}}, {"done": True, "summary": "ok"}])
    res_keep = Engine(FakeHands(), brain, FakeGate(), owner=owner, routes=routes_keep).run("g")
    assert res_keep["ok"] is True

    routes_find = FakeRoutes(find_error=RuntimeError("find failed"))
    brain2 = FakeBrain([{"tool": "open", "args": {"url": "a"}}, {"done": True, "summary": "ok"}])
    res_find = Engine(FakeHands(), brain2, FakeGate(), routes=routes_find).run("g")
    assert res_find["ok"] is True

    hands_fail = FakeHands(proved_value=False, aim_fn=lambda m, view: Step(tool="open", args={"url": "a"}))
    routes_failed = FakeRoutes(
        route=[Meaning(kind="open", name="a")],
        failed_error=RuntimeError("failed error"),
    )
    brain3 = FakeBrain([{"done": True, "summary": "ok"}])
    res_failed = Engine(hands_fail, brain3, FakeGate(), routes=routes_failed).run("g")
    assert res_failed["ok"] is True


def test_rule11_done_meaning_computed_from_pre_step_view() -> None:
    v0 = View(place="web:app", parts=(Part("OldName", "button", ref="e1"),), shown={"ok": True, "v": 0})
    v1 = View(place="web:app", parts=(Part("NewName", "button", ref="e1"),), shown={"ok": True, "v": 1})
    hands = FakeHands(views=[v0, v1])
    brain = FakeBrain([{"tool": "click", "args": {"ref": "e1"}}, {"done": True, "summary": "clicked"}])

    res = Engine(hands, brain, FakeGate()).run("click")

    assert res["ok"] is True
    done = hands.proved_calls[0][0]
    assert len(done) == 1
    assert done[0][1].name == "OldName"
    assert hands.meaning_calls[0][1] is v0


def test_what_was_done_is_told_even_when_the_next_look_fails() -> None:
    hands = FakeHands()
    hands.do = lambda step: (setattr(hands, "_look_error", RuntimeError("gone")), {"ok": True})[1]
    res = Engine(hands, FakeBrain([{"tool": "click", "args": {"ref": "e1"}}]), FakeGate()).run("press it")
    assert res["ok"] is False
    assert [row["tool"] for row in res["history"]] == ["look", "click"]


def test_no_broken_part_gets_out_of_a_run() -> None:
    def broken(*_: Any) -> Any:
        raise KeyError("oops")

    for part in ("meaning", "missing", "proved", "do"):
        hands = FakeHands()
        setattr(hands, part, broken)
        brain = FakeBrain([{"tool": "click", "args": {"ref": "e1"}}, {"done": True, "summary": "x"}])
        assert Engine(hands, brain, FakeGate()).run("press it")["ok"] is False


def test_a_step_that_shows_up_late_gets_one_more_look() -> None:
    late: list[Step | None] = [None, Step(tool="click", args={"ref": "e2"})]
    hands = FakeHands(aim_fn=lambda m, view: late.pop(0))
    routes = FakeRoutes(route=[Meaning(kind="press", name="Later")])
    res = Engine(hands, FakeBrain([]), FakeGate(), routes=routes).run("press later")
    assert res["from_memory"] is True
    assert hands.do_calls == [Step(tool="click", args={"ref": "e2"})]


def test_a_press_that_may_have_gone_through_is_never_tried_again() -> None:
    slow = {"ok": False, "error": "Timeout 10000ms exceeded"}
    click = {"tool": "browse_click", "args": {"ref": "e1"}}
    for label, runs in (("Pay now", 1), ("Next page", 2)):  # a ref alone does not say which it is
        hands = FakeHands(results=[slow, {"ok": True}], judged_fn=lambda s, n=label: {**s.args, "target_label": n})
        res = Engine(hands, FakeBrain([click, click, {"done": True, "summary": "x"}]), FakeGate()).run("go on")
        assert len(hands.do_calls) == runs
        assert res["ok"] is (runs == 2)


def test_an_approved_step_that_failed_is_never_tried_again() -> None:
    hands = FakeHands(results=[{"ok": False, "error": "Timeout 10000ms exceeded"}, {"ok": True}])
    click = {"tool": "browse_click", "args": {"ref": "e1"}}

    class Yes(FakeOwner):
        def allow(self, *_: Any) -> bool:
            return True

    class Holds(FakeGate):
        def check(self, *_: Any, **__: Any) -> FakeVerdict:
            return FakeVerdict(allowed=False)

    res = Engine(hands, FakeBrain([click, click]), Holds(), owner=Yes()).run("go on")
    assert res["ok"] is False
    assert len(hands.do_calls) == 1


def test_what_was_certainly_not_tried_may_be_tried_again() -> None:
    hands = FakeHands(results=[{"ok": False, "nothing_done": True, "error": "odd"}, {"ok": True}])
    click = {"tool": "browse_click", "args": {"ref": "e1"}}
    res = Engine(hands, FakeBrain([click, click, {"done": True, "summary": "x"}]), FakeGate()).run("go on")
    assert res["ok"] is True
    assert len(hands.do_calls) == 2


def test_a_yes_for_one_page_does_not_count_on_another() -> None:
    here, there = View(place="web:shop.com", shown={"ok": True}), View(place="web:other.com", shown={"ok": True})
    hands = FakeHands(views=[here, there])

    class Holds(FakeGate):
        def check(self, *_: Any, **__: Any) -> FakeVerdict:
            return FakeVerdict(allowed=False)

    class Yes(FakeOwner):
        def allow(self, *_: Any) -> bool:
            return True

    brain = FakeBrain([{"tool": "fill", "args": {"text": "a"}}, {"done": True, "failed": True, "summary": "moved"}])
    Engine(hands, brain, Holds(), owner=Yes()).run("fill it")
    assert hands.do_calls == []


@pytest.mark.parametrize("cheap, asked, done", [(True, 2, 2), (False, 4, 3)])
def test_it_stops_when_all_is_in_place_and_does_not_undo_it(cheap: bool, asked: int, done: int) -> None:
    class Hands(FakeHands):
        proves_by_looking = cheap

        def proved(self, steps: Any, before: Any, after: Any) -> bool:
            return len(steps) == 2

    hands = Hands(results=[{"ok": True}] * 5)
    fill, flip = {"tool": "fill", "args": {"text": "a"}}, {"tool": "flip", "args": {"ref": "e2"}}
    brain = FakeBrain([fill, flip, flip, {"done": True, "summary": "x"}])  # a second flip undoes the first
    res = Engine(hands, brain, FakeGate()).run("fill it and turn it on")
    assert res["ok"] is True and res["proved"] is cheap
    assert res["asked_ai"] == asked
    assert len(hands.do_calls) == done


def test_after_a_yes_what_is_judged_last_is_what_is_pressed() -> None:
    """A look numbers the parts again, so none may come between the last check and the press."""
    order: list[str] = []

    class Hands(FakeHands):
        def look(self) -> View:
            order.append("look")
            return super().look()

        def judged(self, step: Step) -> dict[str, Any]:
            order.append("judge")
            return super().judged(step)

        def do(self, step: Step) -> dict[str, Any]:
            order.append("do")
            return super().do(step)

    class Holds(FakeGate):
        def check(self, *_: Any, **__: Any) -> FakeVerdict:
            return FakeVerdict(allowed=False)

    class Yes(FakeOwner):
        def allow(self, *_: Any) -> bool:
            return True

    brain = FakeBrain([{"tool": "browse_click", "args": {"ref": "e1"}}, {"done": True, "summary": "x"}])
    Engine(Hands(), brain, Holds(), owner=Yes()).run("press it")
    at = order.index("do")
    assert order[at - 2 : at] == ["look", "judge"]


def test_a_run_that_goes_on_tells_the_ai_what_was_done_and_uses_no_memory() -> None:
    class Routes:
        def find(self, *_: Any) -> None:
            raise AssertionError("asked for a route")

        keep = failed = find

    told: list[list[str]] = []

    class Brain:
        def decide(self, _goal: str, history: list[dict[str, Any]]) -> dict[str, Any]:
            told.append([row["tool"] for row in history])
            return {"tool": "fill", "args": {}} if len(told) == 1 else {"done": True, "summary": "x"}

    before = [{"kind": "tool", "tool": "earlier", "args": {}, "result": {"ok": True}, "page": {}}]
    res = Engine(FakeHands(), Brain(), FakeGate(), routes=Routes()).run("other words", before)
    assert res["ok"] is True
    assert told[0] == ["earlier", "look"]
    assert [row["tool"] for row in res["history"]] == ["earlier", "look", "fill"]
    assert len(before) == 1


def test_what_is_out_of_the_question_is_not_even_asked_about() -> None:
    asked: list[Any] = []

    class Hands(FakeHands):
        def refuses(self, _step: Step) -> str:
            return "that window is theirs"

        def do(self, step: Step) -> dict[str, Any]:
            raise AssertionError(step)

    class Gate:
        def check(self, *a: Any, **_: Any) -> None:
            asked.append(a)

    class Brain:
        said = iter([{"tool": "fill", "args": {}}, {"done": True, "summary": "x"}])

        def decide(self, *_: Any) -> dict[str, Any]:
            return next(self.said)

    res = Engine(Hands(), Brain(), Gate()).run("words")
    assert not asked
    assert [row["result"].get("error") for row in res["history"] if row["tool"] == "fill"] == ["that window is theirs"]


def test_the_ai_never_decides_on_a_glance() -> None:
    """Between two steps the names are enough. Whoever is asked next gets a whole look."""
    told: list[Any] = []

    class Hands(FakeHands):
        def glance(self) -> View:
            seen = self.look()
            return View(seen.place, seen.title, seen.parts, {})

    class Brain:
        def decide(self, _goal: str, history: list[dict[str, Any]]) -> dict[str, Any]:
            told.append(history[-1]["page"])
            return {"tool": "fill", "args": {}} if len(told) == 1 else {"done": True, "summary": "x"}

    hands = Hands()
    assert Engine(hands, Brain(), FakeGate()).run("words")["ok"] is True
    assert told[1] == dict(hands.look().shown) != {}
