"""A click is judged by the words on the button, and Enter by the button it would press.

A selector such as `#b2` says nothing, so a click on Send used to go through
unasked. The pages here are real ones in an unseen browser.
"""

from __future__ import annotations

import threading
import time

import pytest

from orvima import tools
from orvima.agent import AgentLoop, Session
from orvima.browser import BrowserController
from orvima.errors import BrowserError
from orvima.mcp_guard import McpGuard
from orvima.sentinel_gate import NOTHING_SENT, UNSURE, make_gate, with_label

pytest.importorskip("orvima.sentinel")

DONE = "document.title = 'PRESSED'; return false"


@pytest.fixture(scope="module")
def ctl():
    with BrowserController(headless=True, base_url="about:blank") as browser:
        yield browser


@pytest.fixture
def gate():
    return make_gate(classifier_mode="off")


@pytest.fixture
def guard(ctl, tmp_path):
    session = Session(id="mcp", mode="real", browser=ctl)
    return McpGuard(session, gate=make_gate(classifier_mode="off"), trace_dir=tmp_path)


def _click(guard, ctl, selector="#b"):
    return guard.execute_browser("browse_click", tools.tool_browse_click, ctl, selector)


def _press(guard, ctl, key="Enter"):
    return guard.execute_browser("browse_press", tools.tool_browse_press, ctl, key)


def _verdict(gate, ctl, tool, **args):
    return gate.check(tool, with_label(ctl, tool, args), session_id="s")


# ---------------------------------------------------------------- clicks ----


@pytest.mark.parametrize(
    "button",
    [
        "<button id=b>Send</button>",
        "<button id=b>Pay ₹500</button>",
        "<button id=b>Delete</button>",
        "<button id=b>Place your order</button>",
        "<button id=b>भेजें</button>",
        "<button id=b>支付</button>",
        "<button id=b aria-label='Send message'><svg></svg></button>",
        "<button id=b title='Delete chat'></button>",
        "<button id=b><svg><title>Send</title></svg></button>",
        "<button id=b><img alt='Pay' src=''></button>",
        "<button><span id=b><i>Pay now</i></span></button>",
        "<div role=button><b id=b>Delete</b></div>",
        "<a href='#' id=b>Unsubscribe</a>",
        "<form><input type=submit id=b value='Buy'></form>",
        "<form><button id=b></button></form>",
        "<button id=b aria-label='Continue'>Send</button>",
    ],
)
def test_a_click_on_a_button_that_commits_is_held(ctl, gate, button):
    ctl.page.set_content(button)
    verdict = _verdict(gate, ctl, "browse_click", selector="#b")
    assert verdict.allowed is False, ctl.words_on_target("#b")
    assert "button says" in verdict.reason


@pytest.mark.parametrize(
    "button",
    [
        "<button id=b>Show more</button>",
        "<button id=b>Cancel</button>",
        "<button id=b>Sign in</button>",
        "<button id=b>Order history</button>",
        "<button id=b>Clear filters</button>",
        "<a href='#' id=b>How to send a parcel abroad</a>",
        "<button id=b><svg></svg></button>",
        "<div id=b>Next</div>",
    ],
)
def test_a_harmless_click_is_not_held(ctl, gate, button):
    ctl.page.set_content(button)
    assert _verdict(gate, ctl, "browse_click", selector="#b").allowed is True


def test_the_right_button_is_read_for_any_kind_of_selector(ctl, gate):
    ctl.page.set_content("<button class=ok>More</button><p>text</p><button class=go>Send</button>")
    for selector in (".go", "button >> nth=1", "xpath=//button[2]", "p + button", "body > :nth-child(3)"):
        assert _verdict(gate, ctl, "browse_click", selector=selector).allowed is False, selector
    for selector in (".ok", "button >> nth=0", "xpath=//button[1]"):
        assert _verdict(gate, ctl, "browse_click", selector=selector).allowed is True, selector


def test_a_ref_selector_reads_the_element_it_names(ctl, gate):
    ctl.page.set_content("<button>More</button><button>Pay</button>")
    refs = {i["label"] or i["text"]: i["ref"] for i in ctl.snapshot()["items"]}
    pay, more = (f'[data-orvima-ref="{refs[name]}"]' for name in ("Pay", "More"))
    assert ctl.words_on_target(pay) == ["Pay"]
    assert _verdict(gate, ctl, "browse_click", selector=pay).allowed is False
    assert _verdict(gate, ctl, "browse_click", selector=more).allowed is True


def test_a_button_named_by_another_element_is_held(ctl, gate):
    """aria-labelledby is how many icon buttons get the name that a screen reader speaks."""
    ctl.page.set_content("<span id=name hidden>Send</span><button id=b aria-labelledby=name><svg></svg></button>")
    assert _verdict(gate, ctl, "browse_click", selector="#b").allowed is False


def test_a_button_that_appears_late_is_not_pressed_unasked(ctl, guard):
    """A click waits ten seconds for its button, so the gate has to wait for the same one."""
    ctl.page.set_content(
        "<div id=box></div><script>setTimeout(() => { box.innerHTML = "
        "`<button id=b onclick=\"document.title = 'PRESSED'\">Send</button>`; }, 2500)</script>"
    )
    result = _click(guard, ctl)
    assert ctl.page.title() != "PRESSED", "Send was pressed and nobody was asked"
    assert result["ok"] is False


GROWS_UP = (
    "<button id=b disabled onclick=\"document.title = 'PRESSED'\">Loading</button>"
    "<script>setTimeout(() => { b.disabled = false; b.textContent = 'Pay now'; }, 1500)</script>"
)


@pytest.mark.parametrize("by", ["selector", "ref"])
def test_a_button_that_becomes_pay_while_the_click_waits_is_not_pressed(ctl, guard, by, tmp_path):
    """The click waits until a button can be pressed, and by then it may say something else."""
    ctl.page.set_content(GROWS_UP)
    if by == "selector":
        result = _click(guard, ctl)
        again = _click(guard, ctl)
        assert again["held"] is True, "looking again finds the new words"
    else:
        guard = McpGuard(guard.session, trace_dir=tmp_path)  # its own gate knows the last snapshot
        snap = guard.execute_browser("browse_snapshot", tools.tool_browse_snapshot, ctl)
        (ref,) = [i["ref"] for i in snap["items"] if i["tag"] == "button"]
        result = guard.execute_browser("browse_click", tools.tool_browse_click, ctl, None, ref)
    assert result["ok"] is False and "now says 'Pay now'" in result.get("error", ""), result
    assert ctl.page.title() != "PRESSED"


def test_trying_again_without_looking_again_does_not_get_through(ctl):
    ctl.page.set_content("<p>empty</p>")
    ctl.CLICK_WAIT_MS = 200
    try:
        with pytest.raises(Exception, match="Timeout"):
            ctl.words_on_target("#b")
        ctl.CLICK_WAIT_MS = 10000  # from here the button is there, and a slow computer needs its time
        ctl.page.set_content(f"<button id=b onclick=\"{DONE}\">Send</button>")
        for _ in range(2):
            with pytest.raises(BrowserError, match="Look again"):
                ctl.click("#b")
        assert ctl.page.title() != "PRESSED"
        assert ctl.words_on_target("#b") == ["Send"]
        ctl.click("#b")
        assert ctl.page.title() == "PRESSED"
    finally:
        del ctl.CLICK_WAIT_MS


def test_words_that_change_and_stay_harmless_do_not_stop_a_click(ctl, guard):
    ctl.page.set_content(
        f"<button id=b disabled onclick=\"{DONE}\">Skip in 1</button>"
        "<script>setTimeout(() => { b.disabled = false; b.textContent = 'Skip'; }, 500)</script>"
    )
    assert _click(guard, ctl)["ok"] is True
    assert ctl.page.title() == "PRESSED"


def test_other_tools_that_click_do_not_get_around_the_question(ctl, guard):
    """Downloading and typing both start with a click."""
    ctl.page.set_content(f"<button id=b onclick=\"{DONE}\"><span id=s>Send</span></button>")
    assert guard.execute_browser("browse_download", tools.tool_browse_download, ctl, "#b")["held"] is True
    for selector in ("#b", "#s"):
        typed = guard.execute_browser("browse_type", tools.tool_browse_type, ctl, "", selector)
        assert typed["ok"] is False and "button or link (Send)" in typed["error"]
    assert ctl.page.title() != "PRESSED"


def test_the_ai_cannot_say_what_the_button_says(ctl, gate):
    ctl.page.set_content("<button id=b>Send</button>")
    assert _verdict(gate, ctl, "browse_click", selector="#b", target_label="Cancel").allowed is False
    assert _verdict(gate, ctl, "browse_type", text="rm x\n", selector="#b", target_label=NOTHING_SENT).allowed is False


# ----------------------------------------------------------------- Enter ----


def _focus(ctl, page: str) -> None:
    ctl.page.set_content(page)
    ctl.page.locator("#f").focus()


@pytest.mark.parametrize(
    "page",
    [
        "<form><input id=f><button>Pay</button></form>",
        "<form><input id=f><button type=button>Cancel</button><button type=submit>Send</button></form>",
        "<form><input id=f><input type=submit value='Place order'></form>",
        "<form><input type=checkbox id=f><button>Confirm</button></form>",
        "<div><textarea id=f></textarea><button>Send</button></div>",
        "<div><div id=f contenteditable></div><button aria-label=Send><svg></svg></button></div>",
        "<div><div id=f role=textbox tabindex=0></div><button>Send</button></div>",
        "<div><div><div id=f contenteditable></div></div><p></p><button>Reply</button></div>",
        "<form><textarea id=f></textarea><button>Post</button></form>",
        "<button id=f>Delete</button>",
    ],
)
def test_enter_is_judged_by_the_button_it_would_press(ctl, gate, page):
    _focus(ctl, page)
    verdict = _verdict(gate, ctl, "browse_press", key="Enter")
    assert verdict.allowed is False, ctl.words_on_target()
    assert "button says" in verdict.reason


@pytest.mark.parametrize(
    "page",
    [
        "<form role=search><input id=f type=search><button>Search</button></form>",
        "<form><input id=f name=q><button type=submit aria-label='Google Search'></button></form>",
        "<form action='/s'><input id=f type=search name=q></form>",
        "<input id=f type=search>",
        "<div><textarea id=f></textarea><button>Search by voice</button></div>",
        "<div><textarea id=f></textarea><button>Save draft</button></div>",
        "<form><input id=f><button>Sign in</button></form>",
        "<button id=f>Show more</button>",
        "<p id=f tabindex=0>text</p><button>Send</button>",
        "<textarea id=f placeholder='Your notes'></textarea>",
        "<form name=search><input id=f><input type=submit></form>",
        "<search><input id=f><button>Submit search</button></search>",
    ],
)
def test_enter_in_a_search_box_or_on_something_harmless_is_not_held(ctl, gate, page):
    _focus(ctl, page)
    assert _verdict(gate, ctl, "browse_press", key="Enter").allowed is True, ctl.words_on_target()


def test_enter_in_a_search_box_with_only_a_picture_on_its_button(ctl, gate):
    """Most search buttons are a bare magnifying glass; it is given the name "Submit" and then held."""
    _focus(ctl, "<form role=search><input id=f type=search><button type=submit><svg></svg></button></form>")
    assert _verdict(gate, ctl, "browse_press", key="Enter").allowed is True, ctl.words_on_target()


@pytest.mark.parametrize(
    "page",
    [
        "<form role=search><input id=f type=search><button>Search</button><button>Buy now</button></form>",
        "<form action='/research'><input id=f><button>Send</button></form>",
        "<form><input id=f name=frequency><button>Order</button></form>",
    ],
)
def test_calling_itself_a_search_does_not_hide_a_risky_button(ctl, gate, page):
    _focus(ctl, page)
    assert _verdict(gate, ctl, "browse_press", key="Enter").allowed is False, ctl.words_on_target()


@pytest.mark.parametrize(
    "page",
    [
        "<div id=f contenteditable aria-label='Message #general'></div><button>Emoji</button>",
        "<textarea id=f placeholder='संदेश लिखें'></textarea>",
        "<input id=f placeholder='Type here'>",
        "<form><input id=f></form>",
        "<div><textarea id=f></textarea><button><svg></svg></button></div>",
    ],
    ids=["no-send-button", "hindi", "one-line", "form-without-button", "nameless-button"],
)
def test_when_it_is_not_clear_whether_enter_sends_a_person_is_asked(ctl, gate, page):
    _focus(ctl, page)
    assert UNSURE in ctl.words_on_target()
    verdict = _verdict(gate, ctl, "browse_press", key="Enter")
    assert verdict.allowed is False and "may send" in verdict.reason


def test_send_is_found_behind_a_long_row_of_emoji(ctl, gate):
    _focus(ctl, f"<div><textarea id=f></textarea>{'<button>Emoji</button>' * 40}<button>Send</button></div>")
    assert _verdict(gate, ctl, "browse_press", key="Enter").allowed is False


def _type(guard, ctl, text):
    return guard.execute_browser("browse_type", tools.tool_browse_type, ctl, text)


def test_typing_and_enter_in_the_box_with_the_keyboard_is_judged_by_that_box(ctl, guard):
    _focus(ctl, f"<form role=search onsubmit=\"{DONE}\"><input id=f type=search><button>Search</button></form>")
    typed = _type(guard, ctl, "blue shoes\n")
    assert typed["ok"] is True and typed["value"] == "blue shoes" and typed["verified"] is True
    assert ctl.page.title() == "PRESSED"

    for button, box in (("Send", "input"), ("<svg></svg>", "textarea")):
        _focus(ctl, f"<div><{box} id=f></{box}><button>{button}</button></div>")
        assert _type(guard, ctl, "hello\n")["held"] is True
        assert ctl.page.locator("#f").input_value() == ""
        assert _type(guard, ctl, "hello")["value"] == "hello", "without Enter nothing is sent"


def test_only_one_enter_at_the_end_can_be_judged(ctl, guard):
    page = "<form role=search><input id=f type=search></form>"
    for text in ("a\nb", "a\n\n", "\n\n", "a\nb\n"):
        _focus(ctl, page)
        assert _type(guard, ctl, text)["held"] is True, repr(text)


def test_typing_with_nothing_to_type_in_is_an_error(ctl, guard):
    ctl.page.set_content("<button id=f>Send</button>")
    assert "no text box has the keyboard" in _type(guard, ctl, "x")["error"]
    ctl.page.locator("#f").focus()
    assert "no text box has the keyboard" in _type(guard, ctl, " ")["error"]


def test_enter_inside_a_frame_is_judged_too(ctl, gate):
    ctl.page.set_content("<iframe srcdoc=\"<form><input id=f><button>Pay</button></form>\"></iframe>")
    ctl.page.frame_locator("iframe").locator("#f").focus()
    assert ctl.words_on_target() == ["Pay"]
    assert _verdict(gate, ctl, "browse_press", key="Enter").allowed is False


@pytest.mark.parametrize("key", ["Enter", "NumpadEnter", "Control+Enter", "Meta+Enter", "Space", " "])
def test_every_key_that_presses_is_judged(ctl, gate, key):
    _focus(ctl, "<button id=f>Delete</button>")
    assert _verdict(gate, ctl, "browse_press", key=key).allowed is False


@pytest.mark.parametrize("key", ["Escape", "Tab", "ArrowDown", "a", "Backspace"])
def test_other_keys_are_left_alone(ctl, gate, key):
    _focus(ctl, "<form><input id=f><button>Pay</button></form>")
    assert _verdict(gate, ctl, "browse_press", key=key).allowed is True


@pytest.mark.parametrize("key", ["\n", "\r"])
def test_a_line_break_as_the_key_is_enter_too(ctl, guard, key):
    """The browser takes "\\n" and "\\r" as Enter, so the gate must as well."""
    _focus(ctl, f"<form onsubmit=\"{DONE}\"><input id=f><button>Pay</button></form>")
    _press(guard, ctl, key)
    assert ctl.page.title() != "PRESSED", "the form was sent and nobody was asked"


@pytest.mark.parametrize(
    "page",
    [
        # an emoji button beside the box, and Send one level further out, as in most chat apps
        "<div><div><textarea id=f></textarea><button>Emoji</button></div><button>Send</button></div>",
        # a one-line chat box without a form
        "<div><input id=f type=text placeholder='Message'><button>Send</button></div>",
        # a button that belongs to the form without being inside it
        "<form id=order><input id=f></form><button form=order>Pay</button>",
    ],
    ids=["emoji-between", "one-line-box", "button-outside-form"],
)
def test_enter_finds_the_send_button_in_other_layouts(ctl, gate, page):
    _focus(ctl, page)
    assert _verdict(gate, ctl, "browse_press", key="Enter").allowed is False, ctl.words_on_target()


def test_enter_in_a_web_component_is_judged(ctl, gate):
    ctl.page.set_content(
        "<div id=host></div><script>const r = host.attachShadow({mode: 'open'});"
        "r.innerHTML = '<form><input id=f><button>Pay</button></form>'; r.querySelector('#f').focus()</script>"
    )
    assert _verdict(gate, ctl, "browse_press", key="Enter").allowed is False, ctl.words_on_target()


# ------------------------------------------------------------- approvals ----


def test_a_yes_lets_that_same_step_through_once(ctl, guard):
    ctl.page.set_content("<button id=b onclick=\"document.title += 'x'\">Send</button><button id=c>Delete</button>")
    before = ctl.page.title()
    held = _click(guard, ctl)
    assert held["held"] is True and ctl.page.title() == before
    (request,) = guard.gate.pending("mcp")
    assert request.args["target_label"] == "Send", "the person must see what the button says"

    guard.gate.resolve(held["approval_id"], True)
    assert _click(guard, ctl, "#c")["held"] is True, "the yes was for another button"
    assert _click(guard, ctl)["ok"] is True
    assert ctl.page.title() == before + "x"

    assert _click(guard, ctl)["held"] is True, "one yes is one click"
    assert ctl.page.title() == before + "x"


def test_a_yes_for_enter_lets_that_enter_through(ctl, guard):
    _focus(ctl, f"<form onsubmit=\"{DONE}\"><input id=f><button>Send</button></form>")
    held = _press(guard, ctl)
    assert held["held"] is True and ctl.page.title() != "PRESSED"
    guard.gate.resolve(held["approval_id"], True)
    assert _press(guard, ctl)["ok"] is True
    assert ctl.page.title() == "PRESSED"


def test_a_yes_does_not_follow_the_selector_to_another_button(ctl, guard):
    ctl.page.set_content("<button id=b>Send</button>")
    held = _click(guard, ctl)
    guard.gate.resolve(held["approval_id"], True)
    ctl.page.set_content("<button id=b>Delete account</button>")
    assert _click(guard, ctl)["held"] is True


def test_a_no_stays_a_no(ctl, guard):
    ctl.page.set_content("<button id=b>Send</button>")
    guard.gate.resolve(_click(guard, ctl)["approval_id"], False)
    assert _click(guard, ctl)["held"] is True


# ----------------------------------------------- the same in Orvima's loop ----


class _Page:
    """One button, whose words can change, on a page that counts its clicks."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.clicked: list[str] = []

    def words_on_target(self, selector: str = "") -> list[str]:
        return [self.label]

    def click(self, selector: str, **_kw) -> dict:
        self.clicked.append(self.label)
        return {"url": "https://x.test/", "verified": True}

    def snapshot(self) -> dict:
        return {"url": "https://x.test/", "title": "X", "items": []}

    def screenshot(self) -> dict:
        return {"png_b64": ""}


class _Script:
    def __init__(self, *steps: dict) -> None:
        self.steps = list(steps)

    def decide(self, _goal, _history):
        return self.steps.pop(0) if self.steps else {"done": True, "summary": "finished"}


CLICK = {"tool": "browse_click", "args": {"selector": "#b"}}


def _run(page: _Page, *steps: dict):
    gate = make_gate(classifier_mode="off")
    loop = AgentLoop(Session(id="s1", mode="demo", browser=page), planner=_Script(*steps), gate=gate)
    result: dict = {}
    thread = threading.Thread(target=lambda: result.update(loop.run("do it")), daemon=True)
    thread.start()
    return gate, loop, thread, result


def _asked(gate, thread, seconds: float = 5):
    until = time.monotonic() + seconds
    while time.monotonic() < until and thread.is_alive():
        if gate.pending("s1"):
            return gate.pending("s1")[0]
        time.sleep(0.01)
    return None


def _answer(gate, loop, request, yes: bool) -> None:
    """As the approval page does it."""
    gate.resolve(request.id, yes)
    loop.resolve_approval(request.id, yes)


def test_the_loop_asks_about_send_and_clicks_after_a_yes():
    page = _Page("Send")
    gate, loop, thread, result = _run(page, CLICK)
    request = _asked(gate, thread)
    assert request is not None and page.clicked == []
    assert request.args == {"selector": "#b", "target_label": "Send"}
    _answer(gate, loop, request, True)
    thread.join(5)
    assert page.clicked == ["Send"] and result["ok"] is True


def test_the_loop_does_not_click_after_a_no_and_does_not_ask_about_more():
    page = _Page("Send")
    gate, loop, thread, result = _run(page, CLICK)
    _answer(gate, loop, _asked(gate, thread), False)
    thread.join(5)
    assert page.clicked == [] and result["ok"] is False

    page = _Page("Show more")
    gate, loop, thread, result = _run(page, CLICK)
    thread.join(5)
    assert page.clicked == ["Show more"] and gate.snapshot_stats()["prompted"] == 0


def test_one_yes_in_the_loop_is_one_click():
    """The used approval must not stay behind and let a second Send through."""
    page = _Page("Send")
    gate, loop, thread, _result = _run(page, CLICK, CLICK)
    _answer(gate, loop, _asked(gate, thread), True)
    second = _asked(gate, thread)
    if second is not None:
        _answer(gate, loop, second, False)
    thread.join(5)
    assert page.clicked == ["Send"], "the second click went through without a question"


def test_a_button_that_changes_while_the_loop_waits_is_not_clicked():
    page = _Page("Send")
    gate, loop, thread, _result = _run(page, CLICK)
    request = _asked(gate, thread)
    page.label = "Delete account"
    _answer(gate, loop, request, True)
    thread.join(5)
    assert page.clicked == [], "the yes was for Send, and Delete account was clicked"


def test_a_recipe_does_not_press_a_button_that_changed_while_it_waited():
    from orvima.errands.core import ApprovalRequest
    from orvima.errands.orvima_bridge import GateApprover, OrvimaBrowser

    page, gate = _Page("Send"), make_gate(classifier_mode="off")
    approver = GateApprover(gate, "s1", timeout=5, poll=0.01, browser=OrvimaBrowser(page))
    request = ApprovalRequest(step_id="s", tool="browse_click", args={"selector": "#b"}, risk="outward", reason="r")
    answers: list[bool] = []
    for changed in ("Send", "Delete account"):
        page.label = "Send"
        thread = threading.Thread(target=lambda: answers.append(approver(request)), daemon=True)
        thread.start()
        asked = _asked(gate, thread)
        page.label = changed
        approver.resolve(asked.id, True)
        thread.join(5)
    assert answers == [True, False]
    assert gate._approval_memory == {}, "each yes is used up"


# ------------------------------------------------------ pages that break ----


class _Broken:
    def words_on_target(self, _selector: str = ""):
        raise RuntimeError("Target page, context or browser has been closed")


@pytest.mark.parametrize(
    "browser",
    [_Broken(), object(), None, type("Odd", (), {"words_on_target": lambda self, _s="": {"not": "a list"}})(),
     type("Odd2", (), {"words_on_target": lambda self, _s="": [None, 7, "  "]})()],
)
def test_a_page_that_raises_does_not_crash_the_gate(browser, gate):
    for tool, args in (("browse_click", {"selector": "#b"}), ("browse_press", {"key": "Enter"})):
        unread = isinstance(browser, _Broken) and tool == "browse_press"
        assert with_label(browser, tool, args) == {**args, **({"target_label": UNSURE} if unread else {})}
        assert gate.check(tool, with_label(browser, tool, args)).risk
    named = with_label(browser, "browse_click", {"selector": "text=Delete account"})
    assert gate.check("browse_click", named).allowed is False, "the selector's own words still count"


def test_a_selector_that_matches_nothing_is_an_error_and_not_a_crash(ctl, guard):
    ctl.page.set_content("<p>empty</p>")
    result = guard.execute_browser(
        "browse_wait_for", tools.tool_browse_wait_for, ctl, "#nothing", None, 100
    )
    assert result["ok"] is False
    assert with_label(ctl, "browse_click", {"selector": "]not css["}) == {"selector": "]not css["}


def test_the_arguments_given_are_not_changed_and_other_tools_are_not_read():
    args = {"selector": "#b"}
    assert with_label(_Page("Send"), "browse_click", args)["target_label"] == "Send"
    assert args == {"selector": "#b"}
    for tool in ("browse_fill", "browse_type", "browse_hover", "browse_snapshot"):
        assert with_label(_Page("Send"), tool, args) == args
    assert with_label(_Page("Send"), "browse_press", {"key": "a"}) == {"key": "a"}
