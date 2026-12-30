"""Proved routes: patterns with slots, and what must never be kept."""

from __future__ import annotations

import pytest

from orvima import step_notes, work_record
from orvima.engine import routes as routes_mod
from orvima.engine.contract import Meaning, Step
from orvima.engine.routes import Routes, everything, forget

PLACE = "web:example.com"


@pytest.fixture(autouse=True)
def own_file(monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_WORK_DB", str(tmp_path / "work.sqlite3"))
    monkeypatch.delenv("ORVIMA_WORK_RECORD", raising=False)
    monkeypatch.delenv("ORVIMA_LEARN", raising=False)
    yield


def write(name: str, text: str, *, part: str = "text box", state: str = "") -> tuple[Step, Meaning]:
    return Step("browse_type", {"target_label": name, "text": text, "state": state}), Meaning("write", name, text, part)


def choose(name: str, text: str, *, part: str = "list box") -> tuple[Step, Meaning]:
    return Step("browse_select", {"target_label": name, "text": text}), Meaning("choose", name, text, part)


def press(name: str = "Save", *, part: str = "button") -> tuple[Step, Meaning]:
    return Step("browse_click", {"target_label": name}), Meaning("press", name, "", part)


def read(name: str = "Name") -> tuple[Step, Meaning]:
    return Step("browse_read", {}), Meaning("read", name, "", "text box")


def open_step(name: str = "https://example.com") -> tuple[Step, Meaning]:
    return Step("browse_open", {"url": name}), Meaning("open", name)


def keys(name: str = "Tab") -> tuple[Step, Meaning]:
    return Step("desktop_hotkey", {"keys": name}), Meaning("keys", name)


def raw() -> bytes:
    return work_record._path().read_bytes()


def test_pattern_fills_new_words_and_never_stores_typed_text():
    routes = Routes()
    done = [write("Name", "Asha"), write("City", "Pune"), press()]
    assert routes.keep("write Asha in Name and Pune in City", PLACE, done) is True
    (row,) = everything()
    assert row["place"] == PLACE
    assert row["pattern"] == "write {1} in Name and {2} in City"
    assert row["used"] == 0 and row["at"] > 0
    assert row["steps"] == ["write {1} in Name", "write {2} in City", "press Save"]
    assert routes.find("write Ravi in Name and Delhi in City", PLACE) == [
        Meaning("write", "Name", "Ravi", "text box"),
        Meaning("write", "City", "Delhi", "text box"),
        Meaning("press", "Save", "", "button"),
    ]
    assert routes.find("write Asha in Name and Pune in City", PLACE) == [
        Meaning("write", "Name", "Asha", "text box"),
        Meaning("write", "City", "Pune", "text box"),
        Meaning("press", "Save", "", "button"),
    ]
    assert everything()[0]["used"] == 2
    for word in (b"Asha", b"Pune", b"Ravi", b"Delhi"):
        assert word not in raw()


def test_choose_steps_take_slots_too():
    routes = Routes()
    done = [choose("Country", "India"), press()]
    assert routes.keep("choose India in Country and press Save", PLACE, done) is True
    assert everything()[0]["pattern"] == "choose {1} in Country and press Save"
    assert routes.find("choose Brazil in Country and press Save", PLACE) == [
        Meaning("choose", "Country", "Brazil", "list box"),
        Meaning("press", "Save", "", "button"),
    ]
    assert b"India" not in raw() and b"Brazil" not in raw()


def test_fixed_words_ignore_case_and_space_runs_but_slot_keeps_case():
    routes = Routes()
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), press()]) is True
    assert routes.find("  WRITE   RAVI KUMAR   IN   name   ", PLACE) == [
        Meaning("write", "Name", "RAVI KUMAR", "text box"),
        Meaning("press", "Save", "", "button"),
    ]
    assert b"Asha" not in raw() and b"RAVI KUMAR" not in raw()


@pytest.mark.parametrize("env", ["ORVIMA_LEARN", "ORVIMA_WORK_RECORD"])
def test_switching_learning_off_stops_keep_and_find(monkeypatch, env):
    routes = Routes()
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), press()]) is True
    monkeypatch.setenv(env, "0")
    assert routes.keep("write Ravi in Name", PLACE, [write("Name", "Ravi"), press()]) is False
    assert routes.find("write Asha in Name", PLACE) is None
    monkeypatch.delenv(env)
    assert routes.find("write Asha in Name", PLACE) == [
        Meaning("write", "Name", "Asha", "text box"), Meaning("press", "Save", "", "button"),
    ]
    step_notes.learn(False)
    assert routes.find("write Asha in Name", PLACE) is None
    assert routes.keep("write Ravi in Name", PLACE, [write("Name", "Ravi"), press()]) is False
    assert b"Ravi" not in raw()


def test_step_counts_only_read_and_other():
    routes = Routes()
    assert routes.keep("write Asha in Name", PLACE, []) is False
    assert routes.keep("write Asha in Name", PLACE, [read()]) is False
    assert routes.keep("write Asha in Name", PLACE,
                       [read(), *[press("Next") for _ in range(20)]]) is False
    assert routes.keep("write Asha in Name", PLACE,
                       [write("Name", "Asha"), (Step("other", {}), Meaning("other", "Name"))]) is False
    assert routes.keep("write Asha in Name", PLACE, [read(), write("Name", "Asha"), press()]) is True
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), *([press("Next")] * 19)]) is True


def test_written_text_must_appear_once_as_a_whole_word():
    routes = Routes()
    assert routes.keep("write  in Name", PLACE, [write("Name", ""), press()]) is False
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Ravi"), press()]) is False
    assert routes.keep("write Asha and Asha in Name", PLACE, [write("Name", "Asha"), press()]) is False
    assert routes.keep("write Ashana in Name", PLACE, [write("Name", "Asha"), press()]) is False
    assert routes.keep("write Asha Rao in Name", PLACE,
                       [write("Name", "Asha"), write("City", "Asha Rao"), press()]) is False
    assert everything() == []
    assert b"Asha" not in raw() and b"Ravi" not in raw()


def test_adjacent_slots_need_words_between_them():
    routes = Routes()
    assert routes.keep("write Asha Rao in Name", PLACE,
                       [write("Name", "Asha"), write("City", "Rao"), press()]) is False
    assert routes.keep("write Asha, Rao in Name", PLACE,
                       [write("Name", "Asha"), write("City", "Rao"), press()]) is False
    assert everything() == []
    assert b"Asha" not in raw() and b"Rao" not in raw()


def test_a_pattern_needs_at_least_two_fixed_words():
    routes = Routes()
    assert routes.keep("Asha write Rao", PLACE,
                       [write("Name", "Asha"), write("City", "Rao"), press()]) is False
    assert routes.keep("write Asha", PLACE, [write("Name", "Asha"), press()]) is False
    assert routes.keep("Write", PLACE, [press("Write")]) is False
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), press()]) is True


def test_pattern_or_part_name_that_clean_would_change_is_refused():
    routes = Routes()
    assert routes.keep("write Asha with card 1234 5678 9012", PLACE,
                       [write("Name", "Asha"), press()]) is False
    assert routes.keep("write Asha with password hunter2", PLACE,
                       [write("Name", "Asha"), press()]) is False
    assert routes.keep("write Asha in Name", PLACE,
                       [write("Name", "Asha", part="text box 1234 5678 9012"), press()]) is False
    assert routes.keep("write Asha in Name", PLACE,
                       [write("text box 1234 5678 9012", "Asha"), press()]) is False
    assert everything() == []
    for word in (b"Asha", b"hunter2", b"1234 5678 9012"):
        assert word not in raw()


def test_typed_text_in_a_password_part_is_refused():
    routes = Routes()
    assert routes.keep("write Asha in Password field", PLACE,
                       [write("Password field", "Asha"), press()]) is False
    assert routes.keep("write Asha in Name", PLACE,
                       [write("Name", "Asha", state="(hidden)"), press()]) is False
    assert routes.keep("write Asha in Name", PLACE,
                       [write("Name", "Asha", state="password"), press()]) is False
    assert everything() == [] and b"Asha" not in raw()


def test_part_names_cannot_hold_the_written_text():
    routes = Routes()
    assert routes.keep("write Asha in Name", PLACE,
                       [write("Name", "Asha"), press("Asha button")]) is False
    assert routes.keep("write Asha in Name", PLACE,
                       [write("Name", "Asha"), open_step("https://asha.example")]) is False
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), keys("Asha")]) is False
    assert routes.keep("write Asha in Asha box", PLACE, [write("Asha box", "Asha"), press()]) is False
    assert everything() == [] and b"Asha" not in raw()


@pytest.mark.parametrize("kind,text", [("press", ""), ("write", "Asha"), ("choose", "Asha")])
def test_press_write_and_choose_need_a_part_name(kind, text):
    done = [(Step("browse_click", {"text": text}), Meaning(kind, "", text, "button")), press()]
    assert Routes().keep("write Asha in Name", PLACE, done) is False
    assert everything() == [] and b"Asha" not in raw()


@pytest.mark.parametrize(
    "word", ["and", "then", "but", "not", "dont", "don't", "without", "before", "after", "instead"]
)
def test_a_written_text_with_a_connector_word_is_refused(word):
    text = f"Asha {word} Rao"
    assert Routes().keep(f"write {text} in Name", PLACE,
                         [write("Name", text), press()]) is False
    assert everything() == [] and text.encode() not in raw()


def test_pattern_matches_the_whole_goal():
    routes = Routes()
    assert routes.keep("press Save", PLACE, [press()]) is True
    assert routes.find("press Save", PLACE) == [Meaning("press", "Save", "", "button")]
    for other in ("do not press Save", "press Save now", "please press Save", "press Save and exit"):
        assert routes.find(other, PLACE) is None


@pytest.mark.parametrize("goal", [
    "write  in Name",
    "write Asha in Name and delete the account",
    "write Asha and Rao in Name",
    "write Asha then Rao in Name",
    "write Asha don't Rao in Name",
    "write " + "A" * 201 + " in Name",
])
def test_find_refuses_slot_values_that_swallow_words_or_are_out_of_bounds(goal):
    routes = Routes()
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), press()]) is True
    assert routes.find(goal, PLACE) is None


def test_find_refuses_a_slot_that_only_describes_something():
    routes = Routes()
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), press()]) is True
    before = everything()[0]
    assert before["used"] == 0
    for goal in ("write my address in Name", "write the date in Name", "write Asha and Rao in Name"):
        assert routes.find(goal, PLACE) is None
    assert everything()[0]["used"] == 0
    assert everything()[0]["at"] == before["at"]


def test_a_goal_with_a_slot_marker_is_refused():
    routes = Routes()
    assert routes.keep("write Asha in Name {1}", PLACE, [write("Name", "Asha"), press()]) is False
    assert routes.keep("write {1} in Name", PLACE, [write("Name", "{1}"), press()]) is False
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), press()]) is True
    assert routes.find("write {1} in Name", PLACE) is None
    assert everything()[0]["used"] == 0


def test_a_goal_with_more_than_one_split_is_not_used():
    routes = Routes()
    assert routes.keep("write Asha to Ravi in City", PLACE,
                       [write("City", "Asha"), write("City", "Ravi"), press()]) is True
    assert everything()[0]["pattern"] == "write {1} to {2} in City"
    assert routes.find("write Asha to Pune in City", PLACE) == [
        Meaning("write", "City", "Asha", "text box"),
        Meaning("write", "City", "Pune", "text box"),
        Meaning("press", "Save", "", "button"),
    ]
    assert routes.find("write Asha to Ravi to Pune in City", PLACE) is None


def test_a_route_belongs_to_one_place_and_one_match_is_required():
    routes = Routes()
    assert routes.keep("write Asha in Name", "web:a.com", [write("Name", "Asha"), press()]) is True
    assert routes.keep("write Asha in Name", "web:b.com", [write("Name", "Asha"), press()]) is True
    assert routes.find("write Ravi in Name", "web:b.com") == [
        Meaning("write", "Name", "Ravi", "text box"), Meaning("press", "Save", "", "button"),
    ]
    assert routes.keep("write Asha Name", "web:a.com", [write("Name", "Asha"), press("OK")]) is True
    assert routes.find("write Ravi in Name", "web:a.com") is None


def test_same_pattern_and_place_replaces_the_old_route():
    routes = Routes()
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), press()]) is True
    assert routes.keep("write Ravi in Name", PLACE,
                       [write("Name", "Ravi"), press(), press("OK")]) is True
    assert len(everything()) == 1
    assert routes.find("write Asha in Name", PLACE) == [
        Meaning("write", "Name", "Asha", "text box"),
        Meaning("press", "Save", "", "button"),
        Meaning("press", "OK", "", "button"),
    ]
    assert b"Asha" not in raw() and b"Ravi" not in raw()


def test_failed_forgets_only_the_route_that_find_gives():
    routes = Routes()
    assert routes.keep("write Asha in Name", PLACE, [write("Name", "Asha"), press()]) is True
    assert routes.keep("press Save", PLACE, [press()]) is True
    routes.failed("do not press Save", PLACE)
    assert routes.find("press Save", PLACE) == [Meaning("press", "Save", "", "button")]
    routes.failed("write Ravi in Name", PLACE)
    assert routes.find("write Asha in Name", PLACE) is None
    assert [r["pattern"] for r in everything()] == ["press Save"]
    assert b"Asha" not in raw() and b"Ravi" not in raw()


def test_forget_deletes_every_route_and_says_how_many():
    routes = Routes()
    assert routes.keep("press Save", PLACE, [press()]) is True
    assert routes.keep("press OK", "web:other", [press("OK")]) is True
    assert len(everything()) == 2
    assert forget() == 2
    assert everything() == [] and routes.find("press Save", PLACE) is None
    assert forget() == 0


def test_only_500_routes_are_kept_and_the_least_recently_used_go(monkeypatch):
    class Clock:
        now = 0.0

        def time(self) -> float:
            self.now += 1.0
            return self.now

    monkeypatch.setattr(routes_mod, "time", Clock())
    routes = Routes()
    for i in range(1, 502):
        text = f"Asha{i}"
        assert routes.keep(f"write {text} in Field{i}", PLACE,
                           [write(f"Field{i}", text), press()]) is True
    rows = everything()
    patterns = {r["pattern"] for r in rows}
    assert len(rows) == 500
    assert "write {1} in Field1" not in patterns
    assert "write {1} in Field2" in patterns
    assert rows[0]["pattern"] == "write {1} in Field501"
    assert routes.find("write Asha2 in Field2", PLACE) is not None
    assert routes.keep("write Asha502 in Field502", PLACE,
                       [write("Field502", "Asha502"), press()]) is True
    patterns = {r["pattern"] for r in everything()}
    assert len(patterns) == 500
    assert "write {1} in Field2" in patterns, "a route that was just used is kept"
    assert "write {1} in Field3" not in patterns
    assert b"Asha" not in raw()


@pytest.mark.parametrize("target", ["folder", "garbage"])
def test_sqlite_and_os_errors_never_raise(monkeypatch, tmp_path, target):
    path = tmp_path / "work.sqlite3"
    if target == "folder":
        path.mkdir()
    else:
        path.write_bytes(b"not a database at all")
    monkeypatch.setenv("ORVIMA_WORK_DB", str(path))
    routes = Routes()
    assert routes.find("press Save", PLACE) is None
    assert routes.keep("press Save", PLACE, [press()]) is False
    assert everything() == []
    assert forget() == 0
    routes.failed("press Save", PLACE)


def test_words_that_say_what_to_do_are_not_typed_and_card_forms_are_not_kept():
    write = (Step("browse_fill", {}), Meaning("write", "City", "Pune", "text box"))
    assert Routes().keep("write Pune in City", "web:a.com", [write])
    for words in ("nothing", "Nothing at all", "something nice", "the same"):
        assert Routes().find(f"write {words} in City", "web:a.com") is None
    card = (Step("browse_fill", {}), Meaning("write", "Card", "4111 1111 1111 1111", "text box"))
    assert not Routes().keep("write 4111 1111 1111 1111 in Card", "web:a.com", [card])
