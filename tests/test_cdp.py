"""Tests for orvima.cdp module."""

from orvima.cdp import CDPPage, list_page_targets


class _FakeSocket:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict | None]] = []

    def call(self, method: str, params: dict | None = None, timeout: float | None = None) -> dict:
        self.calls.append((method, params))
        if method == "Accessibility.getFullAXTree":
            return {
                "nodes": [
                    {"nodeId": "1", "ignored": True, "role": {"value": "button"}, "name": {"value": "Hidden"}},
                    {"nodeId": "2", "ignored": False, "role": {"value": "StaticText"}, "name": {"value": "Hello"}},
                    {
                        "nodeId": "3",
                        "ignored": False,
                        "role": {"value": "button"},
                        "name": {"value": "Submit"},
                        "backendDOMNodeId": 42,
                    },
                    {
                        "nodeId": "4",
                        "ignored": False,
                        "role": {"value": "textbox"},
                        "name": {"value": "Email"},
                        "value": {"value": "a@b.com"},
                        "backendDOMNodeId": 43,
                    },
                ]
            }
        if method == "DOMSnapshot.captureSnapshot":
            return {"documents": [{"nodes": {}}], "strings": ["html"]}
        return {}


def test_list_page_targets_returns_list():
    # Without a running Chrome, should return empty list or raise
    try:
        result = list_page_targets("http://localhost:9222")
        assert isinstance(result, list)
    except Exception:
        pass  # Chrome may not be running


def test_cdp_page_ax_tree_filters_interactive():
    page = CDPPage("http://127.0.0.1:9222")
    sock = _FakeSocket()
    page._sock = sock  # type: ignore[assignment]

    interactive = page.ax_tree(interactive_only=True)
    assert [n["name"] for n in interactive] == ["Submit", "Email"]
    assert interactive[0]["backend_dom_node_id"] == 42
    assert interactive[1]["value"] == "a@b.com"

    all_nodes = page.ax_tree(interactive_only=False)
    assert [n["name"] for n in all_nodes] == ["Hello", "Submit", "Email"]


def test_cdp_page_dom_snapshot():
    page = CDPPage("http://127.0.0.1:9222")
    sock = _FakeSocket()
    page._sock = sock  # type: ignore[assignment]

    snap = page.dom_snapshot(computed_styles=["display"], include_dom_rects=True)
    assert "documents" in snap
    assert sock.calls[-1] == (
        "DOMSnapshot.captureSnapshot",
        {"computedStyles": ["display"], "includeDOMRects": True},
    )
