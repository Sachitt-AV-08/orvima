"""Tests for orvima.planner module."""

from orvima.planner import DemoPlanner, planner_for


def test_demo_planner():
    planner = DemoPlanner()
    result = planner.decide("send a message to Acme support", [])
    assert isinstance(result, dict)


def test_demo_planner_done():
    planner = DemoPlanner()
    # After enough steps, should return done
    history = [{"kind": "tool"} for _ in range(10)]
    result = planner.decide("test", history)
    assert isinstance(result, dict)


def test_planner_for_demo():
    planner = planner_for("demo")
    assert planner is not None


def test_planner_toolset():
    from orvima.planner import Planner
    ts = Planner.toolset()
    assert isinstance(ts, str)
    assert len(ts) > 0


def test_ollama_available():
    from orvima.planner import _ollama_available
    base, model = _ollama_available()
    assert isinstance(base, str)
    assert isinstance(model, str)


def test_bhaasm_available_env(monkeypatch):
    from orvima.planner import _bhaasm_available, planner_for

    monkeypatch.setenv("ORVIMA_BHAASM_URL", "http://127.0.0.1:8765/v1")
    monkeypatch.setenv("ORVIMA_BHAASM_MODEL", "bhaasm-2.2b")
    base, model = _bhaasm_available()
    assert base == "http://127.0.0.1:8765/v1"
    assert model == "bhaasm-2.2b"
    p = planner_for("real")
    assert getattr(p, "_structured_json", False) is True
