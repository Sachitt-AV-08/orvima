"""Every tool that presses something found by a plain selector asks first.

`#del` and `button` say nothing about what they press, so "Delete account", "Send"
and "Place order and pay" used to be clicked without a word. Everything here goes
through the same guard as an AI app's calls, in a real browser, and looks at whether
the button was really pressed and not only at the verdict.
"""

from __future__ import annotations

import asyncio
import html
from concurrent.futures import ThreadPoolExecutor

import pytest

from orvima import android, mcp_server, remote_desktop, tools, vision
from orvima.agent import Session
from orvima.browser import BrowserController
from orvima.mcp_guard import McpGuard
from orvima.sentinel_gate import make_gate

pytest.importorskip("orvima.sentinel")

PRESSED = "top.document.title = 'PRESSED ' + this.id; return false"
RISKY = {"del": "Delete account", "snd": "Send", "pay": "Place order and pay"}


def _button(name: str, inside: str | None = None, more: str = "") -> str:
    text = RISKY.get(name, "") if inside is None else inside
    return f'<button id="{name}" {more} onclick="{PRESSED}">{text}</button>'


MORE = _button("more", "Show more")


@pytest.fixture(scope="module")
def ctl():
    with BrowserController(headless=True, base_url="about:blank") as browser:
        yield browser


@pytest.fixture
def show(ctl):
    def _show(body: str, shadow: str = "") -> None:
        ctl.page.set_content(f"<title>untouched</title>{body}")
        if shadow:
            ctl.page.evaluate(
                "h => { document.querySelector('#host').attachShadow({mode: 'open'}).innerHTML = h }", shadow)

    return _show


@pytest.fixture
def call(ctl, tmp_path):
    guard = McpGuard(
        Session(id="mcp", mode="real", browser=ctl), gate=make_gate(classifier_mode="off"), trace_dir=tmp_path)
    return lambda tool, *args: guard.execute_browser(tool, getattr(tools, f"tool_{tool}"), ctl, *args)


def _held(ctl, answer: dict) -> bool:
    assert ctl.page.title() == "untouched", "it was pressed"
    return answer.get("held") is True


@pytest.mark.parametrize("name", RISKY)
@pytest.mark.parametrize("tool", ["browse_click", "browse_download"])
def test_a_risky_button_is_held_by_id_and_by_tag(ctl, show, call, name, tool):
    show(_button(name))
    for selector in (f"#{name}", "button", "body > *", f"xpath=//*[@id='{name}']", "button >> nth=0"):
        assert _held(ctl, call(tool, selector)), selector


@pytest.mark.parametrize("name", RISKY)
@pytest.mark.parametrize("key", ["Enter", "Space", " "])
def test_a_key_on_a_risky_button_is_held(ctl, show, call, name, key):
    show(_button(name))
    ctl.page.focus(f"#{name}")
    assert _held(ctl, call("browse_press", key))


@pytest.mark.parametrize("ending", ["\n", "\r", "\r\n"])
def test_typing_a_line_end_into_a_field_is_held(ctl, show, call, ending):
    show(f"<form>\n<input id=box>{_button('snd')}</form>")
    assert _held(ctl, call("browse_type", f"hello{ending}", "#box"))
    ctl.page.focus("#box")
    assert _held(ctl, call("browse_type", f"hello{ending}"))
    assert ctl.page.input_value("#box") == "", "nothing may be typed before the answer"
    call("browse_fill", f"hello{ending}", "#box")
    assert ctl.page.title() == "untouched", "filling sets the value and presses nothing"


@pytest.mark.parametrize("tool", ["browse_type", "browse_fill"])
def test_text_cannot_be_used_to_press_a_button(ctl, show, call, tool):
    show(_button("del"))
    answer = call(tool, "x", "#del")
    assert ctl.page.title() == "untouched" and answer["ok"] is False


# ------------------------------------------------ a selector with many matches ----


@pytest.mark.parametrize("name", RISKY)
def test_with_several_matches_the_one_that_is_pressed_is_judged(ctl, show, call, name):
    show(_button(name) + MORE)
    assert _held(ctl, call("browse_click", "button"))
    show(MORE + _button(name))
    assert call("browse_click", "button")["ok"] is True
    assert ctl.page.title() == "PRESSED more", "only the first match is ever pressed"


def test_a_hidden_first_match_does_not_hide_the_risky_one(ctl, show, call):
    show(_button("more", "Show more", "hidden") + _button("del"))
    assert _held(ctl, call("browse_click", "button:visible"))
    call("browse_click", "button")
    assert ctl.page.title() == "untouched"


def test_a_risky_button_inside_what_was_named_is_seen(ctl, show, call):
    show(f"<div id=box>{_button('pay')}</div>")
    assert _held(ctl, call("browse_click", "#box"))


def test_a_label_presses_its_button(ctl, show, call):
    show(f"<label id=for for=del>here</label>{_button('del')}")
    assert _held(ctl, call("browse_click", "#for"))
    show(f"<label id=around>here <input type=submit id=pay value='Pay now' onclick=\"{PRESSED}\"></label>")
    assert _held(ctl, call("browse_click", "#around"))


# ------------------------------------------------------- shadow DOM and frames ----


@pytest.mark.parametrize("name", RISKY)
def test_a_button_in_shadow_dom_is_held(ctl, show, call, name):
    show("<div id=host></div>", shadow=_button(name))
    for selector in (f"#{name}", "button", "#host", f"#host >> #{name}"):
        assert _held(ctl, call("browse_click", selector)), selector
    assert _held(ctl, call("browse_download", f"#{name}"))
    ctl.page.locator(f"#{name}").focus()
    assert _held(ctl, call("browse_press", "Enter"))


@pytest.mark.parametrize("name", RISKY)
def test_a_button_in_a_frame_is_held(ctl, show, call, name):
    show(f'<iframe id=inner srcdoc="{html.escape(_button(name))}"></iframe>')
    ctl.page.frame_locator("#inner").locator(f"#{name}").wait_for()
    enter = "#inner >> internal:control=enter-frame >> "
    for selector in (f"{enter}#{name}", f"{enter}button"):
        assert _held(ctl, call("browse_click", selector)), selector
    ref = next(i["ref"] for i in ctl.snapshot()["items"] if RISKY[name] in (i["label"], i["text"]))
    assert _held(ctl, call("browse_click", f'[data-orvima-ref="{ref}"]'))
    ctl.page.frame_locator("#inner").locator(f"#{name}").focus()
    assert _held(ctl, call("browse_press", "Enter"))


# ------------------------------------------------------------ icon-only buttons ----


@pytest.mark.parametrize(
    ("more", "icon"),
    [
        ("aria-label='Delete account'", "<svg></svg>"),
        ("title='Send'", "<svg></svg>"),
        ("", "<svg><title>Place order and pay</title></svg>"),
        ("", "<img alt='Delete' src=''>"),
        # Nothing is said aloud, but the page's makers wrote it down.
        ("data-testid=delete-account", "<svg></svg>"),
        ("class='btn sendMessage'", "<svg></svg>"),
        ("", "<i class='fa fa-trash'></i>"),
        ("", "<svg><use href='#icon-send'></use></svg>"),
        ("", "<img src='/icons/trash.svg?v=2'>"),
    ],
)
def test_an_icon_button_is_judged_by_what_it_is_called(ctl, show, call, more, icon):
    show(_button("b", icon, more))
    for selector in ("#b", "button"):
        assert _held(ctl, call("browse_click", selector)), selector


@pytest.mark.parametrize("more", ["class='btn btn-primary'", "class=menu-toggle", "data-testid=close-dialog", ""])
def test_a_harmless_icon_button_is_not_held(ctl, show, call, more):
    show(_button("b", "<svg></svg>", more))
    assert call("browse_click", "#b")["ok"] is True
    assert ctl.page.title() == "PRESSED b"


def test_the_names_the_makers_used_do_not_count_when_the_button_says_something(ctl, show, call):
    show(_button("b", "Cancel", "class=delete-dialog-close"))
    assert call("browse_click", "#b")["ok"] is True


# --------------------------------------------------------------- nothing is left out ----


def test_every_tool_that_takes_a_selector_is_known_here():
    """A new one that presses something needs its words read first, and a test above."""
    server = mcp_server._server_class()("probe")
    session = Session(id="mcp", mode="demo", browser=None)
    mcp_server.register_tools(server, session)
    mcp_server._register_group(server, vision.VISION_TOOLS_BROWSER, sess=session)
    for group in (android.ANDROID_TOOLS, remote_desktop.REMOTE_TOOLS, vision.VISION_TOOLS):
        mcp_server.register_module_tools(server, group)
    with ThreadPoolExecutor(1) as other_thread:  # Playwright keeps a running loop on this one
        tools_now = other_thread.submit(lambda: asyncio.run(server.list_tools())).result()
    listed = [t.model_dump(by_alias=True) for t in tools_now]
    found = {t["name"] for t in listed if "selector" in t["inputSchema"].get("properties", {})}
    presses = {"browse_click", "browse_download", "browse_type"}
    does_not = {"browse_fill", "browse_hover", "browse_select", "browse_wait_for", "browse_extract", "browse_set_files"}
    assert found == presses | does_not
