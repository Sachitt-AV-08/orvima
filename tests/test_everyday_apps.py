"""Sheets, word processors, and the user's other windows. Each case here went wrong once in a real app."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from orvima import controls, front_window, local_brain, proof
from orvima import remote_desktop as rd
from orvima.controls import Control

A, B = (Control(n, "cell", (i * 50, 0, i * 50 + 50, 20)) for i, n in enumerate(("A1", "B1")))
SEARCH = Control("Search", "text box", (0, 0, 200, 20))
PAGE = Control("Page 1 content", "text box", (0, 100, 900, 900))


def click(name, ok=True):
    return {"tool": "desktop_click", "args": {"target_label": name}, "result": {"ok": ok}}


def write(text, **more):
    return {"tool": "desktop_type", "args": {"text": text, **more}, "result": {"ok": True}}


RENT = [click("A1"), write("Rent"), click("B1"), write("12000")]


def test_a_sheet_with_both_words_in_one_cell_is_not_done():
    assert proof.missing(RENT, [A._replace(state="Rent12000"), B]) == "B1"


@pytest.mark.parametrize(("steps", "after"), [
    (RENT, [A._replace(state="Rent"), B._replace(state="12,000")]),
    (RENT, []),  # it cannot be read, so the picture decides
    ([click("Name"), write("Asha"), click("Save")], [Control("Name", "text box", (0, 0, 9, 9))]),
    ([click("Name"), write("Asha", submit=True)], [Control("Name", "text box", (0, 0, 9, 9))]),
    ([click("Name", ok=False), write("Asha")], [Control("Name", "text box", (0, 0, 9, 9))]),
    ([click("Phone"), write("5550100")], [Control("Phone", "text box", (0, 0, 9, 9), state="555-0100")]),
])
def test_only_what_is_plainly_missing_speaks_against_done(steps, after):
    assert proof.missing(steps, after) == ""


def test_a_sheet_is_told_in_one_line_and_its_empty_cells_are_not_listed():
    cells = [Control(f"A{i}", "cell", (0, i, 9, i + 1)) for i in range(1, 900)]
    (line,) = controls.told(cells)
    assert "A1" in line and "A899" in line and len(line) < 100
    assert len(local_brain._seen(cells)) < 200
    assert "'Rent'" in local_brain._seen([A._replace(state="Rent"), *cells[1:]])


def test_the_page_comes_first_and_the_apps_own_search_only_when_searching():
    told = local_brain._seen([SEARCH, PAGE], "write hello")
    assert told.index("Page 1") and "Search" not in told
    assert "Search" in local_brain._seen([SEARCH, PAGE], "search for hello")


def test_a_cell_is_left_after_typing_so_that_it_keeps_it():
    said = {"tool": "desktop_click", "args": {"name": "A1"},
            "then": [{"tool": "desktop_type", "args": {"text": "Rent"}}]}
    kept = local_brain.checked(said, [A, B], False, "put Rent in A1")
    assert [s["tool"] for s in [kept, *kept["then"]]] == ["desktop_click", "desktop_type", "desktop_hotkey"]


def test_a_browser_that_names_only_its_frame_is_asked_again(monkeypatch):
    frame = [Control("Close", "button", (0, 0, 9, 9))]
    answers = [frame, frame, [*frame, PAGE]]
    monkeypatch.setattr(controls, "listed", lambda *_a, **_k: answers.pop(0) if len(answers) > 1 else answers[0])
    monkeypatch.setattr(controls, "_woken", set())
    assert PAGE in controls.read(7)
    answers[:] = [frame, [*frame, PAGE]]
    assert controls.read(7) == frame, "once for each window"


@pytest.fixture
def place(monkeypatch):
    home, other = front_window.Window(1, 1, "Job"), front_window.Window(2, 2, "Theirs")
    monkeypatch.setattr(front_window, "_windows", lambda: {1: home, 2: other})
    return SimpleNamespace(at=rd._Place(home), home=home, other=other)


def test_another_window_that_comes_up_by_itself_is_not_worked_in(place):
    place.at.did("desktop_type", {"text": "x"})
    assert place.at.strayed(place.other) and not place.at.strayed(place.home)


def test_a_window_its_own_step_brought_up_is_part_of_the_job(place):
    place.at.did("desktop_click", {"target_label": "Open"})
    assert not place.at.strayed(place.other)
    place.at.did("desktop_type", {"text": "x"})
    assert not place.at.strayed(place.other)
    assert not place.at.strayed(front_window.Window(3, 1, "A new dialog"))


@pytest.mark.parametrize(("goal", "y", "shuts"), [
    ("write hello", 5, True), ("close this", 5, False), ("write", 500, False),
])
def test_the_users_own_window_is_only_shut_when_asked(place, goal, y, shuts):
    snap = {"controls": [Control("Minimize", "button", (0, 0, 20, 10))], "scale_y": 1}
    assert place.at.shuts(goal, "Close", y, place.home, snap) is shuts


def test_a_window_the_user_opened_meanwhile_is_theirs_and_one_it_opened_is_not(place):
    fresh = front_window.Window(9, 9, "Just opened")
    place.at.did("desktop_click", {"target_label": "Save"})
    assert place.at.theirs(fresh) and place.at.theirs(place.other)
    assert not place.at.theirs(front_window.Window(8, 1, "Its own dialog"))
    place.at.did("desktop_open", {"target": "calc"})
    assert not place.at.theirs(fresh)


@pytest.fixture
def shows(monkeypatch):
    """What a pretend window shows, and what is told of it."""
    texts = {"Results": "Display is 0", "Sum": "Expression is", "Head": "Standard mode"}
    monkeypatch.setattr(controls, "labelled", lambda _handle: dict(texts))
    return texts, controls.Displays()


def test_a_display_is_told_once_the_work_changes_it(shows):
    texts, displays = shows
    assert displays.now(1) == ""
    texts.update(Results="Display is 47", Sum="Expression is 47 ×")
    assert displays.now(1) == "Display is 47; Expression is 47 ×"
    texts["Results"] = "Display is 0"
    assert "Display is 0" in displays.now(1), "cleared is worth knowing too"


def test_a_message_that_arrives_and_long_text_are_not_a_display(shows):
    texts, displays = shows
    displays.now(1)
    texts["Message 7"] = "Ravi: my code is 1234"
    texts["Head"] = "x" * 81
    assert displays.now(1) == ""


def test_many_changes_at_once_are_a_page_and_not_a_display(shows):
    texts, displays = shows
    texts.update({f"Row {i}": "a" for i in range(9)})
    displays.now(1)
    texts.update({f"Row {i}": "b" for i in range(9)})
    assert displays.now(1) == ""


def test_both_kinds_of_ai_are_told_the_display_as_information():
    from orvima.planner import LLMPlanner

    snap = {"controls": [Control("One", "button", (0, 0, 9, 9))], "display": "Display is 47"}
    history = [{"kind": "tool", "tool": "desktop_snapshot", "args": {}, "result": rd._brain_view(snap)}]
    _, screen = LLMPlanner._render(rd._told_no_picture(history))
    assert "Display (information only): Display is 47" in screen and "No picture this time" in screen
    assert "Display" not in LLMPlanner._snapshot_text(rd._brain_view({**snap, "display": ""}))


def test_a_plan_may_have_eight_steps():
    from orvima.planner import LLMPlanner

    rows = [{"tool": "desktop_click", "args": {"name": str(i)}} for i in range(20)]
    assert len(LLMPlanner._then(rows, {"desktop_click"})) == 7
