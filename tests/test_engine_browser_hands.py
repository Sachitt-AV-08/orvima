"""Tests for BrowserHands."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any

import pytest

from orvima.bench_site import BenchSite
from orvima.engine.browser_hands import BrowserHands, _asked_for
from orvima.engine.contract import Meaning, Part, Step, View
from orvima.errors import BrowserError, NotPressedError
from orvima.recovery import looks_irreversible

_REFS_RE = re.compile(r"for \(const ref of (\[[^\]]*\])\)")


class FakeBrowser:
    """Minimal browser double with snapshot items, values, eval, and labels."""

    def __init__(
        self,
        *,
        url: str = "https://www.Example.com:8443/form",
        title: str = "Form",
        items: list[dict[str, Any]] | None = None,
        values: dict[str, str] | None = None,
        body: str = "Fill out the form",
        labels: dict[str, list[str]] | None = None,
        verified: bool = True,
        eval_error: Exception | None = None,
        eval_result: Any = None,
        fail_tool: Exception | None = None,
    ) -> None:
        self.url = url
        self.title = title
        self.items = list(items or [])
        self.values = dict(values or {})
        self.body = body
        self.labels = dict(labels or {})
        self.verified = verified
        self.eval_error = eval_error
        self.eval_result = eval_result
        self.fail_tool = fail_tool
        self.eval_calls: list[str] = []

    def snapshot(self) -> dict[str, Any]:
        return {"url": self.url, "title": self.title, "items": [dict(i) for i in self.items], "body": self.body}

    def eval(self, expression: str, reason: str | None = None) -> dict[str, Any]:
        del reason
        self.eval_calls.append(expression)
        if self.eval_error is not None:
            raise self.eval_error
        if self.eval_result is not None:
            return self.eval_result
        match = _REFS_RE.search(expression)
        refs = json.loads(match.group(1)) if match else []
        out = {ref: self.values[ref] for ref in refs if ref in self.values}
        return {"result": out, "mutating": False, "url": self.url, "title": self.title}

    def navigate(self, url: str) -> dict[str, Any]:
        if self.fail_tool:
            raise self.fail_tool
        self.url = url
        return {"url": self.url, "title": self.title, "verified": self.verified}

    def click(self, selector: str) -> dict[str, Any]:
        if self.fail_tool:
            raise self.fail_tool
        return {"url": self.url, "title": self.title, "selector": selector, "verified": self.verified}

    def fill(self, selector: str, text: str) -> dict[str, Any]:
        if self.fail_tool:
            raise self.fail_tool
        return {"url": self.url, "title": self.title, "value": text, "verified": self.verified}

    def type(self, selector: str, text: str) -> dict[str, Any]:
        if self.fail_tool:
            raise self.fail_tool
        return {"url": self.url, "title": self.title, "typed": text, "value": text, "verified": self.verified}

    def select(self, selector: str, value: str) -> dict[str, Any]:
        if self.fail_tool:
            raise self.fail_tool
        return {"url": self.url, "title": self.title, "selected": [value], "verified": self.verified}

    def press(self, key: str) -> dict[str, Any]:
        if self.fail_tool:
            raise self.fail_tool
        return {"url": self.url, "title": self.title, "key": key}

    def words_on_target(self, selector: str = "") -> list[str]:
        return list(self.labels.get(selector, []))


class NoEvalBrowser(FakeBrowser):
    eval = None  # type: ignore[assignment]


def _form_browser(values: dict[str, str] | None = None, **kwargs: Any) -> FakeBrowser:
    items = [
        {"ref": "e1", "tag": "input", "type": "text", "role": "textbox", "label": "Email", "value": "leak-email"},
        {"ref": "e2", "tag": "input", "type": "password", "role": "password", "label": "Password", "value": "***"},
        {"ref": "e3", "tag": "select", "type": "", "role": "combobox", "label": "Country", "value": "leak-country"},
        {"ref": "e4", "tag": "input", "type": "checkbox", "role": "checkbox", "label": "Agree", "value": "on"},
        {"ref": "e5", "tag": "button", "type": "submit", "role": "button", "label": "Send", "text": "Send"},
        {"ref": "e6", "tag": "a", "type": "", "role": "link", "label": "Help", "text": "Help"},
        {"ref": "e7", "tag": "input", "type": "radio", "role": "radio", "label": "Express"},
        {"ref": "e8", "tag": "input", "type": "number", "role": "textbox", "label": "Count"},
        {"ref": "f1:e1", "tag": "input", "type": "text", "role": "textbox", "label": "FrameBox"},
    ]
    default_values = {
        "e1": "ada@example.com",
        "e2": "s3cr3t-password-value",
        "e3": "US",
        "e4": "off",
        "e5": "Send",
        "e7": "off",
        "e8": "3",
        "f1:e1": "inside-frame",
    }
    if values is not None:
        default_values.update(values)
    return FakeBrowser(items=items, values=default_values, **kwargs)


def test_look_maps_kinds_reads_once_and_hides_password_and_values() -> None:
    browser = _form_browser()
    hands = BrowserHands(browser)

    view = hands.look()

    assert view.place == "web:example.com"
    assert view.title == "Form"
    assert view.shown["ok"] is True
    assert len(browser.eval_calls) == 1
    irreversible, reason = looks_irreversible("browse_eval", {"expression": browser.eval_calls[0]})
    assert not irreversible, reason

    match = _REFS_RE.search(browser.eval_calls[0])
    assert match is not None
    asked = json.loads(match.group(1))
    assert asked == ["e1", "e3", "e4", "e7", "e8"]
    assert "e2" not in asked
    assert "e5" not in asked
    assert "e6" not in asked
    assert "f1:e1" not in asked

    by_ref = {p.ref: p for p in view.parts}
    assert by_ref["e1"] == Part("Email", "text box", "ada@example.com", "e1")
    assert by_ref["e2"] == Part("Password", "text box", "(hidden)", "e2")
    assert by_ref["e3"] == Part("Country", "list box", "US", "e3")
    assert by_ref["e4"] == Part("Agree", "checkbox", "off", "e4")
    assert by_ref["e5"] == Part("Send", "button", "", "e5")
    assert by_ref["e6"] == Part("Help", "link", "", "e6")
    assert by_ref["e7"] == Part("Express", "option", "off", "e7")
    assert by_ref["e8"] == Part("Count", "number box", "3", "e8")
    assert by_ref["f1:e1"] == Part("FrameBox", "text box", "", "f1:e1")

    assert "s3cr3t-password-value" not in repr(view)
    shown_text = repr(view.shown)
    for leaked in ("s3cr3t-password-value", "ada@example.com", "leak-email", "leak-country", "US"):
        assert leaked not in shown_text
    assert all("value" not in item for item in view.shown["items"])


def test_look_place_edge_cases_and_bench_site() -> None:
    hands_no_host = BrowserHands(FakeBrowser(url="about:blank"))
    assert hands_no_host.look().place == "web:"

    hands_http = BrowserHands(FakeBrowser(url="http://localhost:8080/a"))
    assert hands_http.look().place == "web:localhost"

    site_hands = BrowserHands(BenchSite())
    view = site_hands.look()
    assert view.place == "web:bench.test"
    assert view.title == "login"
    assert view.parts == ()
    assert view.shown["ok"] is True


def test_look_handles_unreadable_eval() -> None:
    for browser in (
        _form_browser(eval_error=RuntimeError("boom")),
        _form_browser(eval_result={"result": "not-a-dict"}),
        NoEvalBrowser(items=[{"ref": "e1", "tag": "input", "type": "text", "label": "Email"}], values={"e1": "x"}),
    ):
        view = BrowserHands(browser).look()
        assert view.parts[0].state == ""


def test_do_handles_errors_and_unverified() -> None:
    hands = BrowserHands(_form_browser())
    assert hands.do(Step("browse_does_not_exist", {}))["ok"] is False
    assert hands.do(Step("browse_click", {"bad_arg": 1}))["ok"] is False
    assert hands.do(Step("browse_navigate", {"url": "https://example.com"}))["ok"] is True

    failing = BrowserHands(_form_browser(fail_tool=RuntimeError("network down")))
    err = failing.do(Step("browse_fill", {"ref": "e1", "text": "hi"}))
    assert err["ok"] is False and "network down" in err["error"]

    unverified = BrowserHands(_form_browser(verified=False))
    res = unverified.do(Step("browse_fill", {"ref": "e1", "text": "hi"}))
    assert res["ok"] is False
    assert "did not arrive" in res["error"].lower()
    # A click that changed nothing to see is not a failed one.
    clicked = {"ok": True, "verified": False}
    unverified._browser.click = lambda *_, **__: dict(clicked)
    assert unverified.do(Step("browse_click", {"ref": "e4"}))["ok"] is True


def test_judged_adds_label_and_drops_user_requested() -> None:
    browser = _form_browser(labels={'[data-orvima-ref="e5"]': ["Delete account"]})
    hands = BrowserHands(browser)
    args = {"ref": "e5", "user_requested": True}
    out = hands.judged(Step("browse_click", args))
    assert out["target_label"] == "Delete account"
    assert "user_requested" not in out
    assert args["user_requested"] is True


def test_meaning_and_ref_selector_rules() -> None:
    hands = BrowserHands(_form_browser())
    view = hands.look()

    assert hands.meaning(Step("browse_navigate", {"url": "https://a.test"}), view) == Meaning("open", "https://a.test")
    assert hands.meaning(Step("browse_open_tab", {"url": "https://b.test"}), view) == Meaning("open", "https://b.test")
    assert hands.meaning(Step("browse_click", {"ref": "e5"}), view) == Meaning("press", "Send", "", "button")
    assert hands.meaning(Step("browse_click", {"selector": '[data-orvima-ref="e5"]'}), view) == Meaning(
        "press", "Send", "", "button"
    )
    assert hands.meaning(Step("browse_click", {"selector": "#send"}), view) == Meaning("press", "", "", "")
    assert hands.meaning(Step("browse_click", {"selector": '[data-orvima-ref="e5"] span'}), view) == Meaning(
        "press", "", "", ""
    )
    assert hands.meaning(Step("browse_type", {"ref": "e1", "text": "hi"}), view) == Meaning(
        "write", "Email", "hi", "text box"
    )
    assert hands.meaning(Step("browse_fill", {"ref": "e1", "text": "yo"}), view) == Meaning(
        "write", "Email", "yo", "text box"
    )
    assert hands.meaning(Step("browse_select", {"ref": "e3", "value": "CA"}), view) == Meaning(
        "choose", "Country", "CA", "list box"
    )
    assert hands.meaning(Step("browse_press", {"key": "Enter"}), view) == Meaning("keys", "Enter")

    for tool in (
        "browse_snapshot",
        "browse_extract",
        "browse_wait",
        "browse_wait_for",
        "browse_scroll",
        "browse_screenshot",
        "browse_list_tabs",
        "browse_hover",
    ):
        assert hands.meaning(Step(tool, {}), view).kind == "read"

    for tool in ("browse_eval", "browse_go_back", "browse_download", "browse_close_tab", "unknown_tool"):
        assert hands.meaning(Step(tool, {}), view).kind == "other"


def test_aim_rules() -> None:
    hands = BrowserHands(_form_browser())
    view = View(
        place="web:example.com",
        parts=(
            Part("Email", "text box", "", "e1"),
            Part("Go", "button", "", "e2"),
            Part("Go", "link", "", "e3"),
            Part("Dup", "button", "", "e4"),
            Part("Dup", "button", "", "e5"),
            Part("", "text box", "", "e6"),
            Part("Country", "list box", "", "e7"),
        ),
    )

    assert hands.aim(Meaning("write", "Email", "a@b.com", "text box"), view) == Step(
        "browse_fill", {"ref": "e1", "text": "a@b.com"}
    )
    assert hands.aim(Meaning("press", "Go", "", "button"), view) == Step("browse_click", {"ref": "e2"})
    assert hands.aim(Meaning("press", "Go", "", "link"), view) == Step("browse_click", {"ref": "e3"})
    assert hands.aim(Meaning("choose", "Country", "US", "list box"), view) == Step(
        "browse_select", {"ref": "e7", "value": "US"}
    )
    assert hands.aim(Meaning("press", "Dup", "", "button"), view) is None
    assert hands.aim(Meaning("write", "", "x", "text box"), view) is None
    assert hands.aim(Meaning("read"), view) == Step("browse_snapshot")
    assert hands.aim(Meaning("other"), view) is None
    assert hands.aim(Meaning("open", "https://example.com"), view) == Step(
        "browse_navigate", {"url": "https://example.com"}
    )
    assert hands.aim(Meaning("open", "http://example.com/a"), view) == Step(
        "browse_navigate", {"url": "http://example.com/a"}
    )
    assert hands.aim(Meaning("open", "javascript:alert(1)"), view) is None
    assert hands.aim(Meaning("open", "file:///c:/x"), view) is None
    assert hands.aim(Meaning("open", "data:text/html,hi"), view) is None


def test_missing_normalises_and_respects_resets_and_unreadable() -> None:
    hands = BrowserHands(_form_browser())
    view = View(
        place="web:example.com",
        parts=(
            Part("Name", "text box", "Ada, Lovelace!", "e1"),
            Part("Password", "text box", "wrong", "e2"),
            Part("Hidden", "text box", "(hidden)", "e3"),
            Part("Dup", "text box", "other", "e4"),
            Part("Dup", "text box", "other", "e5"),
        ),
    )

    same = [
        (
            Step("browse_fill", {"ref": "e1", "text": "ada lovelace"}),
            Meaning("write", "Name", "ada lovelace", "text box"),
        )
    ]
    assert hands.missing(same, view) == ""

    wrong = [
        (Step("browse_fill", {"ref": "e1", "text": "first"}), Meaning("write", "Name", "first", "text box")),
        (
            Step("browse_fill", {"ref": "e1", "text": "Grace Hopper"}),
            Meaning("write", "Name", "Grace Hopper", "text box"),
        ),
    ]
    assert hands.missing(wrong, view) == "Name"

    # A read or choose does not clear earlier writes, but press/open/keys does.
    with_read = wrong + [(Step("browse_snapshot"), Meaning("read"))]
    assert hands.missing(with_read, view) == "Name"
    for reset in (
        Meaning("press", "Save", "", "button"),
        Meaning("open", "https://example.com/next"),
        Meaning("keys", "Enter"),
    ):
        assert hands.missing(wrong + [(Step("x"), reset)], view) == ""

    hidden_and_dup = [
        (Step("x"), Meaning("write", "Hidden", "abc", "text box")),
        (Step("x"), Meaning("write", "Dup", "abc", "text box")),
        (Step("x"), Meaning("write", "Gone", "abc", "text box")),
    ]
    assert hands.missing(hidden_and_dup, view) == ""

    # Readable empty box reports missing; unreadable box does not.
    empty_browser = _form_browser(values={"e1": ""})
    empty_hands = BrowserHands(empty_browser)
    empty_view = empty_hands.look()
    empty_write = [(Step("x"), Meaning("write", "Email", "ada@example.com", "text box"))]
    assert empty_hands.missing(empty_write, empty_view) == "Email"

    no_eval = NoEvalBrowser(items=[{"ref": "e1", "tag": "input", "type": "text", "label": "Email"}])
    unreadable_hands = BrowserHands(no_eval)
    unreadable_view = unreadable_hands.look()
    assert unreadable_hands.missing(empty_write, unreadable_view) == ""


def test_proved_accepts_only_verified_safe_jobs() -> None:
    goal = "write ada@example.com in Email and choose US in Country and turn on Agree"
    hands = BrowserHands(_form_browser(), goal)
    before = View(
        place="web:example.com",
        parts=(
            Part("Email", "text box", "", "e1"),
            Part("Password", "text box", "(hidden)", "e2"),
            Part("Country", "list box", "CA", "e3"),
            Part("Agree", "checkbox", "off", "e4"),
            Part("Send", "button", "", "e5"),
        ),
        shown={"ok": True, "body": "Previous error notice"},
    )
    after = View(
        place="web:example.com",
        parts=(
            Part("Email", "text box", "ada@example.com", "e1"),
            Part("Password", "text box", "(hidden)", "e2"),
            Part("Country", "list box", "US", "e3"),
            Part("Agree", "checkbox", "on", "e4"),
            Part("Send", "button", "", "e5"),
        ),
        shown={"ok": True, "body": "Previous error notice"},
    )

    good = [
        (
            Step("browse_navigate", {"url": "https://www.example.com/form"}),
            Meaning("open", "https://www.example.com/form"),
        ),
        (Step("browse_press", {"key": "Tab"}), Meaning("keys", "Tab")),
        (
            Step("browse_fill", {"ref": "e1", "text": "ada@example.com"}),
            Meaning("write", "Email", "ada@example.com", "text box"),
        ),
        (Step("browse_select", {"ref": "e3", "value": "US"}), Meaning("choose", "Country", "US", "list box")),
        (Step("browse_click", {"ref": "e4"}), Meaning("press", "Agree", "", "checkbox")),
    ]
    assert hands.proved(good, before, after) is True

    # A word of the goal that no step accounts for, or no goal at all -> False.
    assert BrowserHands(_form_browser(), goal + " and send it").proved(good, before, after) is False
    assert BrowserHands(_form_browser(), goal + " and press Send").proved(good, before, after) is False
    assert BrowserHands(_form_browser()).proved(good, before, after) is False
    assert hands.proved(good[:-1], before, after) is False
    assert BrowserHands(_form_browser(), goal + ", not the phone, and press Send").proved(good, before, after) is False
    longer = replace(after, parts=(replace(after.parts[0], state="ada@example.com.au"), *after.parts[1:]))
    assert hands.proved(good, before, longer) is False

    # Only read -> False.
    assert hands.proved([(Step("browse_snapshot"), Meaning("read"))], before, after) is False

    # Button press -> False (sending a form is never proved).
    btn_step = (Step("browse_click", {"ref": "e5"}), Meaning("press", "Send", "", "button"))
    assert hands.proved(good + [btn_step], before, after) is False

    # Keys or open after first write -> False.
    enter_step = (Step("browse_press", {"key": "Enter"}), Meaning("keys", "Enter"))
    nav_step = (Step("browse_navigate", {"url": "https://example.com"}), Meaning("open", "https://example.com"))
    assert hands.proved(good + [enter_step], before, after) is False
    assert hands.proved(good + [nav_step], before, after) is False

    # Place mismatch -> False.
    moved = View(place="web:other.com", parts=after.parts, shown=after.shown)
    assert hands.proved(good, before, moved) is False

    # Hidden password write cannot be proved.
    hands = BrowserHands(_form_browser(), "write hunter2 in Password")
    secret = [(Step("x"), Meaning("write", "Password", "hunter2", "text box"))]
    assert hands.proved(secret, before, after) is False

    # Checkbox pressed odd times without state change -> False. Pressed twice it is back where it was -> False.
    hands = BrowserHands(_form_browser(), "turn on Agree")
    toggle = [(Step("x"), Meaning("press", "Agree", "", "checkbox"))]
    assert hands.proved(toggle, before, after) is True
    assert hands.proved(toggle, before, before) is False
    assert hands.proved(toggle + toggle, before, before) is False
    assert hands.proved(toggle + toggle, before, after) is False

    # New wrong word in after -> False.
    hands = BrowserHands(_form_browser(), goal)
    for word in ("error", "Invalid", "REQUIRED", "failed", "incorrect", "try again"):
        bad_after = View(place=after.place, parts=after.parts, shown={"ok": True, "body": f"Notice: {word}"})
        if word.casefold() == "error":
            # "error" was already in before, so test it against a clean before view.
            clean_before = View(place=before.place, parts=before.parts, shown={"ok": True, "body": "Welcome"})
            assert hands.proved(good, clean_before, bad_after) is False
        else:
            assert hands.proved(good, before, bad_after) is False


def test_only_the_browsers_own_no_says_that_nothing_was_pressed():
    class Refuses:
        def __init__(self, error):
            self.error = error

        def click(self, selector):
            raise self.error

    text = "click '#e9' refused: nothing on the page matched it"
    for error, nothing in (
        (NotPressedError(text), True),
        (BrowserError(text), False),
        (BrowserError("Timeout"), False),
    ):
        res = BrowserHands(Refuses(error)).do(Step("browse_click", {"selector": "#e9"}))
        assert res["ok"] is False
        assert res.get("nothing_done", False) is nothing


_ASK = "write Asha in Name and Pune in City"


@pytest.mark.parametrize(
    "goal, whole",
    [
        (_ASK, True),
        ("Write Asha in the name field, then type Pune into City.", True),
        ("fill Name with Asha and City with Pune", True),
        ("Name: Asha, City: Pune", True),
        ('put "Pune" in City and "Asha" in Name please', True),
        ("set City to Pune and Name to Asha", True),
        *(
            (_ASK + more, False)
            for more in (
                " and send it",
                ", then submit",
                " and press enter",
                " and enter",
                " and click the button",
                " and update it",
                " and press Name",
                " and press City",
                " and open Form",
                " and Form",
                " twice",
                " and turn on Name",
                ". Send.",
                " on both pages",
                " aur bhej do",
                " और भेजो",
                " and tell me the total",
                ", not Mumbai",
                " and Goa in City",
                " and clear Name",
                " and save as a note",
            )
        ),
        ("do not write Asha in Name and Pune in City", False),
        ("write Pune in Name and Asha in City", False),
        ("check that Name has Asha and City has Pune", False),
        ("write Asha in Name", False),
    ],
)
def test_only_a_goal_that_is_these_steps_and_nothing_else_is_done(goal, whole):
    before = View(
        "web:a.com", "Form", (Part("Name", "text box"), Part("City", "text box"), Part("Update note", "button"))
    )
    done = [(Step("browse_fill"), Meaning("write", n, t, "text box")) for n, t in (("Name", "Asha"), ("City", "Pune"))]
    assert _asked_for(goal, done, before) is whole


def test_a_choice_and_a_switch_must_be_the_ones_that_were_asked_for():
    before = View(
        "web:a.com",
        "",
        (
            Part("Country", "list box", "India"),
            Part("News", "checkbox", "off"),
            Part("Email", "text box"),
            Part("Email", "checkbox", "off"),
        ),
    )
    pick = (Step("browse_select"), Meaning("choose", "Country", "Nepal", "list box"))
    flip = (Step("browse_click"), Meaning("press", "News", "", "checkbox"))
    mail = (Step("browse_fill"), Meaning("write", "Email", "a@b.com", "text box"))
    assert _asked_for("choose Nepal in Country and turn on News", [pick, flip], before)
    assert not _asked_for("pick my country in Country and turn on News", [pick, flip], before)
    assert not _asked_for("choose Nepal in Country and turn off News", [pick, flip], before)
    assert not _asked_for("type a@b.com in Email and turn on Email", [mail], before)
