"""A long page must be readable: the text that was asked for has to reach the model."""
from __future__ import annotations

from orvima.context import render_transcript
from orvima.tools import call_tool

LONG = "x " * 3000 + "Population: 592,713 people. " + "y " * 9000 + "population of the metro area"


class _Browser:
    def __init__(self, **parts):
        self.parts = parts

    def extract(self, selector):
        return {"text": self.parts.get(selector, ""), "selector": selector}


def _row(step, text):
    return {"kind": "tool", "step": step, "tool": "browse_extract", "args": {}, "result": {"ok": True, "text": text}}


def test_a_page_can_be_read_without_naming_an_element():
    assert call_tool(_Browser(main="story", body="menu story"), "browse_extract", {})["text"] == "story"
    assert call_tool(_Browser(body="all of it"), "browse_extract", {})["text"] == "all of it"


def test_find_returns_only_the_passages_around_a_phrase():
    got = call_tool(_Browser(body=LONG), "browse_extract", {"find": "population"})
    assert got["matches"] == 2 and "592,713" in got["text"] and "metro" in got["text"]
    assert len(got["text"]) < 1500
    missing = call_tool(_Browser(body=LONG), "browse_extract", {"find": "a.*b"})
    assert missing["matches"] == 0 and "not in this text" in missing["text"]


def test_the_newest_reading_reaches_the_model_in_full_and_older_ones_do_not():
    answer = "z" * 7000 + "ANSWER"
    assert "ANSWER" in render_transcript([_row(1, answer)])
    assert "ANSWER" not in render_transcript([_row(1, answer), _row(2, "short")])
