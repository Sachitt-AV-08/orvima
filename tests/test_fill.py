"""An empty box is filled through Windows, and everything else is left to the keyboard."""

from types import SimpleNamespace

import pytest

from orvima import controls, fill, hand, remote_desktop


class Box:
    """A pretend box, with what Windows would say about it. `parts` appear once there is something in it."""

    def __init__(self, made_with="Win32", kind=50004, held="", parts=False, **more):
        self.CurrentFrameworkId, self.CurrentControlType, self.CurrentName = made_with, kind, more.get("name", "City")
        self.CurrentIsEnabled, self.CurrentIsPassword = more.get("on", True), more.get("secret", False)
        self.CurrentAriaProperties = "multiline=true" if more.get("lines") else "multiline=false"
        self.CurrentClassName, self.CurrentNativeWindowHandle = ("Edit", 7) if made_with != "Chrome" else ("", 0)
        self.CurrentIsReadOnly, self.CurrentHasKeyboardFocus = more.get("locked", False), False
        self.CurrentValue, self.parts, self.put, self.shows = held, parts, [], more.get("shows", lambda text: text)
        self.DocumentRange = SimpleNamespace(MoveEndpointByRange=lambda *_: None, Select=lambda: None)
        self.late = more.get("late", False)

    def SetValue(self, text):  # noqa: N802 - Windows' own name
        self.put.append(text)
        self.CurrentValue = self.shows(text)
        if self.late:
            raise OSError("no answer in time")

    def SetFocus(self):  # noqa: N802
        self.CurrentHasKeyboardFocus = True


@pytest.fixture
def windows(monkeypatch):
    """`auto.focus` has the keyboard, and `auto.listed` is what is in the window."""
    auto = SimpleNamespace(focus=None, listed=[], limit=100)
    auto.RawViewWalker = SimpleNamespace(GetFirstChildElement=lambda box: box.parts and bool(box.CurrentValue))
    auto.ControlViewWalker = SimpleNamespace(GetParentElement=lambda _box: None)
    auto.GetFocusedElement = lambda: auto.focus
    auto.CompareElements = lambda a, b: a is b
    auto.CreatePropertyCondition = auto.CreateOrConditionFromArray = lambda *_a: None
    found = SimpleNamespace(GetElement=lambda i: auto.listed[i])
    auto.ElementFromHandle = lambda _h: SimpleNamespace(
        FindAll=lambda *_a: SimpleNamespace(Length=len(auto.listed), GetElement=found.GetElement))
    monkeypatch.setattr(fill, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(controls, "_automation", lambda: auto)
    monkeypatch.setattr(fill, "_pattern", lambda box, _which: box)
    monkeypatch.setattr(fill, "_tell", lambda _box, _what, *_a: auto.limit)
    monkeypatch.setattr(fill, "_many_lines", lambda _box: False)
    monkeypatch.setattr(fill, "SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(fill, "PARTS_SECONDS", 0.02)
    return auto


def _fill(auto, box, text="Pune"):
    auto.focus = box
    with fill.allowed(True):
        return fill.fill(text)


@pytest.mark.parametrize("made_with", ["Win32", "WinForm", "WPF", "XAML", "Chrome"])
def test_an_empty_box_is_filled_without_the_window_coming_forward(windows, made_with):
    box = Box(made_with)
    assert _fill(windows, box) is True and box.put == ["Pune"]
    assert windows.AutoSetFocus is False


@pytest.mark.parametrize("box", [
    Box(held="Delhi"), Box(secret=True), Box(locked=True), Box(on=False), Box("Qt"), Box(kind=50000), Box(kind=50016),
])
def test_other_boxes_are_left_to_the_keyboard(windows, box):
    assert _fill(windows, box) is None and box.put == []


def test_nothing_happens_unless_the_job_allows_it(windows):
    windows.focus = box = Box()
    assert fill.fill("Pune") is None and box.put == []


def test_a_chat_box_is_emptied_again_and_gets_keys(windows):
    """The page is not told about text that is put in one, so its Send button would send nothing."""
    box = Box("Chrome", parts=True)
    assert _fill(windows, box) is None and box.put == ["Pune", ""] and box.CurrentValue == ""


def test_a_length_limit_is_kept(windows):
    windows.limit = 4
    assert _fill(windows, Box(), "Pune") is True
    assert _fill(windows, Box(), "123456") is None


def test_more_lines_only_go_where_they_fit(windows):
    assert _fill(windows, Box(), "one\ntwo") is None
    assert _fill(windows, Box("Chrome"), "one\ntwo") is None
    page, web = Box(kind=50030), Box("Chrome", lines=True)
    assert _fill(windows, page, "one\ntwo") is True and page.put == ["one\r\ntwo"]
    assert _fill(windows, web, "one\ntwo") is True and web.put == ["one\ntwo"]


def test_what_the_box_shows_decides_and_nothing_is_typed_twice(windows):
    assert _fill(windows, Box(late=True)) is True, "it answered late, and the text is there"
    assert _fill(windows, Box(shows=lambda _t: "")) is None, "it took nothing, so keys may try"
    assert _fill(windows, Box(shows=lambda _t: "12-34")) is False, "it holds something else: look first"


def test_enter_is_not_pressed_once_the_box_was_left(windows, monkeypatch):
    keys, other = [], Box()
    monkeypatch.setattr(remote_desktop.os, "name", "nt")
    monkeypatch.setattr(remote_desktop, "_win32_hotkey", keys.append)
    for leaves in (False, True):
        windows.focus = Box()
        if leaves:
            windows.focus.shows = lambda text: setattr(windows, "focus", other) or text
        with fill.allowed(True):
            res = remote_desktop.execute_local_input("type", {"text": "Pune", "submit": True})
        assert res["ok"] is not leaves and keys == [["enter"]]
    assert "Enter was not pressed" in res["error"]


def _named(name):
    return controls.Control(name, "text box", (0, 0, 9, 9))


def test_a_window_behind_is_filled_only_where_it_is_certain(windows):
    windows.listed = [Box("Chrome", name="City"), Box("Chrome", name="Pin")]
    assert fill.behind(5, _named("City"), "Pune") is True and windows.listed[1].put == []
    windows.listed = [Box("Chrome"), Box("Chrome")]
    assert fill.behind(5, _named("City"), "Pune") is None, "two with one name"
    windows.listed = [Box("WinForm")]
    assert fill.behind(5, _named("City"), "Pune") is None, "it takes note of a text only when the box is left"


@pytest.mark.parametrize(("box", "goes"), [(Box(), True), (Box(held="Delhi"), False)])
def test_going_to_an_empty_box_needs_no_mouse(windows, monkeypatch, box, goes):
    pytest.importorskip("comtypes")
    pytest.importorskip("ctypes.wintypes")
    monkeypatch.setattr(hand.os, "name", "nt")
    windows.ElementFromPoint = lambda _p: box
    with hand.using("City"):
        assert hand.click(4, 4) is goes and box.CurrentHasKeyboardFocus is goes
