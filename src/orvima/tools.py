"""browse_* tools: the whole automation surface, as plain dict-in/dict-out
functions over any object that acts like BrowserController/DemoBrowser.

Writing them this way keeps the MCP server, the HTTP API and the agent loop
on one tested contract, and lets docs/agent-visible docstrings be exact.
"""

from __future__ import annotations

import re

from .errors import BrowserError
from .expectations import DEFAULT_EXPECT_TIMEOUT_MS

REF_RE = re.compile(r"^(?:f\d+:)?e\d+$")


def _resolve(browser, ref: str | None, selector: str | None) -> str:
    """Resolve a ref or selector to a CSS selector the browser understands.

    - If ``ref`` is given, it must match ``e<number>`` on the main document, or
      ``f<frame>:e<number>`` inside a frame, and is converted to
      ``[data-orvima-ref="eN"]`` which works on the real browser and is
      intercepted by DemoBrowser for scripted navigation.
    - If only ``selector`` is given, it is passed through unchanged.
    - Exactly one of ``ref`` or ``selector`` must be provided.
    """
    if ref is not None and selector is not None:
        raise BrowserError("provide either 'ref' or 'selector', not both")
    if ref is not None:
        if not REF_RE.match(ref):
            raise BrowserError(f"invalid ref {ref!r} — expected e.g. e12")
        return f'[data-orvima-ref="{ref}"]'
    if selector is None:
        raise BrowserError("provide 'ref' or 'selector'")
    return selector


def _candidates(browser):
    """Return a list of candidate elements from a fresh snapshot for error recovery."""
    try:
        snap = browser.snapshot()
        return snap.get("items", [])[:10]
    except Exception:
        return []


#: The keys an action accepts as an expectation, in the order they are passed.
_EXPECT_KEYS = ("expect_url", "expect_text", "expect_count", "expect_timeout_ms")

# --- bounded output -------------------------------------------------------
#
# A snapshot of a real page can be thousands of elements. Returned whole, it
# does not inform an agent, it just consumes the context window that the agent
# needed in order to act, and the part that mattered is somewhere in the middle
# of the paste. So the readers are bounded by default.
#
# Two rules make the bound safe rather than lossy-in-silence:
#
# 1. A truncated response says so, and says how to get the rest. `next_offset` is
#    not advisory; it is the value to pass back to continue.
# 2. The bound can be raised, but not removed. A caller who genuinely needs
#    every element can ask for up to _MAX_*, which is still finite, because an
#    unbounded read on an attacker-influenced page is how a context window gets
#    filled with content chosen by someone else.

#: Elements returned by browse_snapshot when the caller states no limit.
SNAPSHOT_DEFAULT_ITEMS = 60
#: Hard ceiling on browse_snapshot items, whatever the caller asks for.
SNAPSHOT_MAX_ITEMS = 500
#: Characters of page text returned by browse_snapshot when the caller states no limit.
SNAPSHOT_DEFAULT_TEXT = 4000
#: Hard ceiling on snapshot body text.
SNAPSHOT_MAX_TEXT = 40000
#: Characters returned by browse_extract when the caller states no limit.
EXTRACT_DEFAULT_CHARS = 8000
#: Hard ceiling on extracted text.
EXTRACT_MAX_CHARS = 100000


def _clamp(value, low: int, high: int, default: int) -> int:
    """A stated limit, clamped into range; a missing one becomes the default.

    Clamping rather than erroring matters because the limit is a safety bound
    and the caller is an agent that cannot be asked a follow-up question. A
    request for 10 million elements is a bug in the caller, and the right
    response is the largest bounded read, not an exception.
    """
    if value is None:
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    if n < 0:
        return 0
    return max(low, min(high, n))


def _truncate_text(text: str, max_chars: int) -> tuple[str, int, bool]:
    """Return (text, total_length, was_truncated)."""
    if text is None:
        return "", 0, False
    text = str(text)
    total = len(text)
    if total <= max_chars:
        return text, total, False
    return text[:max_chars], total, True


def _expect_kwargs(**given) -> dict:
    """Only the expectations the caller actually stated.

    Passing the rest as None would change the call for every caller that uses no
    expectations, and would break any browser implementation that has not adopted
    them - including DemoBrowser, which is a shipped class rather than a test
    double. "No expectation given" must mean "behave exactly as before", so an
    absent expectation is not forwarded at all.
    """
    out = {k: v for k, v in given.items() if v is not None}
    # A timeout or a count target on their own is meaningless, and forwarding
    # either alone would make an implementation that does not know the option
    # fail for no stated reason.
    if not any(k in out for k in ("expect_url", "expect_text", "expect_count")):
        return {}
    return out


def _error(exc, candidates=None):
    """Build a structured error dict with optional recovery candidates."""
    msg = str(exc)
    err = {"ok": False, "error": msg}
    if getattr(exc, "nothing_done", False) is True:
        err["nothing_done"] = True
    if candidates:
        err["candidates"] = candidates
        err["error_type"] = "not_found"
    return err


def tool_browse_navigate(
    browser,
    url: str,
    expect_url: str | None = None,
    expect_text: str | None = None,
    expect_timeout_ms: int = DEFAULT_EXPECT_TIMEOUT_MS,
) -> dict:
    """Open a URL. Waits for the page to be interactive and returns URL + title.

    Optional ``expect_url`` / ``expect_text`` state what the page should look like
    once it has loaded. If one is given and does not come true within
    ``expect_timeout_ms``, the call fails with the mismatch rather than reporting
    a successful navigation - which is how a redirect to a login page or the
    wrong account goes unnoticed. Omit them for today's behaviour.

    The check is the same on every backend, real browser or offline. A backend
    that cannot read the page it claims to have reached reports ``verified:
    false`` rather than ``verified: true``.
    """
    try:
        return {
            "ok": True,
            **browser.navigate(
                url,
                **_expect_kwargs(
                    expect_url=expect_url,
                    expect_text=expect_text,
                    expect_timeout_ms=expect_timeout_ms,
                )
            ),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_click(
    browser,
    selector: str | None = None,
    ref: str | None = None,
    expect_url: str | None = None,
    expect_text: str | None = None,
    expect_count: int | None = None,
    expect_for: str | None = None,
    expect_timeout_ms: int = DEFAULT_EXPECT_TIMEOUT_MS,
) -> dict:
    """Click an element by CSS selector OR stable ref (e.g. 'e12' from snapshot).

    Prefer refs — they survive DOM churn. Returns ``verified: true`` if the
    click caused a navigation or DOM mutation; otherwise ``verified: false``.

    That check only asks whether *something* changed, which a click on the wrong
    element can pass. To judge the click against intent instead, state what you
    expected:

    - ``expect_url`` - a substring the resulting url must contain
    - ``expect_text`` - a substring the resulting page must show
    - ``expect_count`` - the exact number of matching elements afterwards, and
      ``expect_for`` a selector to count (default: the element you clicked)

    All optional and all polled for up to ``expect_timeout_ms``, since the
    result of a click is often asynchronous. If any expectation is unmet the
    call fails and names every mismatch, rather than reporting success.
    """
    try:
        sel = _resolve(browser, ref, selector)
        return {
            "ok": True,
            **browser.click(
                sel,
                **_expect_kwargs(
                    expect_url=expect_url,
                    expect_text=expect_text,
                    expect_count=expect_count,
                    expect_for=expect_for,
                    expect_timeout_ms=expect_timeout_ms,
                )
            ),
        }
    except Exception as exc:
        return _error(exc, _candidates(browser))


def tool_browse_hover(browser, selector: str | None = None, ref: str | None = None) -> dict:
    """Hover an element by selector or ref."""
    try:
        sel = _resolve(browser, ref, selector)
        return {"ok": True, **browser.hover(sel)}
    except Exception as exc:
        return _error(exc, _candidates(browser))


def tool_browse_select(browser, value: str, selector: str | None = None, ref: str | None = None) -> dict:
    """Pick an option in a <select> by value or label, using selector or ref."""
    try:
        sel = _resolve(browser, ref, selector)
        return {"ok": True, **browser.select(sel, value)}
    except Exception as exc:
        return _error(exc, _candidates(browser))


def tool_browse_wait_for(browser, selector: str | None = None, ref: str | None = None, timeout_ms: int = 10000) -> dict:
    """Wait until an element matching selector or ref exists."""
    try:
        sel = _resolve(browser, ref, selector)
        return {"ok": True, **browser.wait_for(sel, timeout_ms)}
    except Exception as exc:
        return _error(exc, _candidates(browser))


def tool_browse_type(browser, text: str, selector: str | None = None, ref: str | None = None) -> dict:
    """Type text into a field at a human-ish pace, by selector or ref.

    With neither, types into the field that already has the keyboard. Returns
    the field's actual value after typing and ``verified``.
    """
    try:
        if ref is None and selector is None and hasattr(browser, "type_focused"):
            return {"ok": True, **browser.type_focused(text)}
        sel = _resolve(browser, ref, selector)
        return {"ok": True, **browser.type(sel, text)}
    except Exception as exc:
        return _error(exc, _candidates(browser))


def tool_browse_fill(browser, text: str, selector: str | None = None, ref: str | None = None) -> dict:
    """Replace the value of a field wholesale, by selector or ref.

    Returns the field's actual value and ``verified``.
    """
    try:
        sel = _resolve(browser, ref, selector)
        return {"ok": True, **browser.fill(sel, text)}
    except Exception as exc:
        return _error(exc, _candidates(browser))


def tool_browse_press(browser, key: str) -> dict:
    """Press a keyboard key, e.g. Enter, Escape, Tab, ArrowDown."""
    try:
        return {"ok": True, **browser.press(key)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_go_back(browser, *_args, **_kw) -> dict:
    """Go back one page in history."""
    try:
        return {"ok": True, **browser.go_back()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_wait(browser, ms: int = 400) -> dict:
    """Pause briefly (e.g. after a submit or before a snapshot)."""
    try:
        return {"ok": True, **browser.wait(int(ms))}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_scroll(browser, direction: str = "down") -> dict:
    """Scroll the viewport: 'down' or 'up'."""
    try:
        return {"ok": True, **browser.scroll(direction)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_snapshot(
    browser,
    limit: int | None = None,
    offset: int = 0,
    max_text: int | None = None,
) -> dict:
    """Describe the current page: URL, title, interactive elements and visible text.

    Use it after every action to confirm the result before reporting success, and
    whenever you need to know what is on the page before choosing a selector.

    **Bounded by default.** A real page can hold thousands of elements, and
    returning all of them fills the context window without informing the agent.
    The first `limit` elements are returned (default 60) along with the visible
    page text (default 4000 characters).

    When the page is larger, the response says so:

    - `total_items` — how many elements the page actually has
    - `returned` — how many you got
    - `truncated` — whether anything was withheld
    - `next_offset` — pass this back as `offset` to continue where this left off

    Raise `limit` (up to 500) and `max_text` (up to 40000) when you need more;
    both are clamped, so a large request is served at the ceiling rather than
    refused. If `truncated` is true and you are looking for a specific element,
    page for it with `browse_wait_for` rather than paging blindly.
    """
    try:
        data = browser.snapshot()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    items = data.get("items") or []
    total = len(items)
    try:
        start = max(0, int(offset or 0))
    except (TypeError, ValueError):
        start = 0
    cap = _clamp(limit, 0, SNAPSHOT_MAX_ITEMS, SNAPSHOT_DEFAULT_ITEMS)
    window = items[start : start + cap] if cap else []
    text_cap = _clamp(max_text, 0, SNAPSHOT_MAX_TEXT, SNAPSHOT_DEFAULT_TEXT)
    body, body_len, body_cut = _truncate_text(data.get("body", ""), text_cap)

    out = dict(data)
    out["ok"] = True
    out["items"] = window
    out["body"] = body
    out["total_items"] = total
    out["returned"] = len(window)
    out["offset"] = start
    if body_cut:
        out["body_truncated"] = True
        out["body_total_chars"] = body_len
    more = start + len(window) < total
    out["truncated"] = more or body_cut
    if more:
        out["next_offset"] = start + len(window)
        out["next_offset_note"] = (
            f"more elements remain: pass next_offset={start + len(window)} "
            "to continue, or raise limit"
        )
    return out


def tool_browse_screenshot(browser, *_args, **_kw) -> dict:
    """Return the current page screenshot as base64 PNG (for the UI and humans)."""
    try:
        return {"ok": True, **browser.screenshot()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _passages(text: str, find: str, around: int = 300, most: int = 8) -> list[str]:
    """The parts of a long text around each mention of a phrase, overlaps joined."""
    spans: list[list[int]] = []
    for hit in re.finditer(re.escape(find.strip()), text, re.IGNORECASE):
        start, end = max(0, hit.start() - around), hit.end() + around
        if spans and start <= spans[-1][1]:
            spans[-1][1] = end
        elif len(spans) == most:
            break
        else:
            spans.append([start, end])
    return [text[a:b].strip() for a, b in spans]


def tool_browse_extract(
    browser,
    selector: str | None = None,
    ref: str | None = None,
    max_chars: int | None = None,
    find: str | None = None,
) -> dict:
    """Read text: the whole page, or the first element matching a selector or ref.

    With neither, it reads the page's main content. On a long page pass ``find``,
    a word or phrase, to get only the passages around it.

    Reach for this when you know which element holds the answer — a price, a
    heading, the text of one row. If you do not know yet, use
    `browse_snapshot` and pick a ref from what it returned.

    Give it `ref` or `selector`, never both. A ref comes from a
    snapshot and is only valid for as long as that element is still on the page;
    a reused ref is refused rather than guessed at, so take a fresh snapshot
    rather than retrying an old ref.

    **Bounded by default** at 8000 characters. A longer result sets
    `truncated: true` and reports `total_chars`, so a partial read is never
    mistaken for a whole one. Raise `max_chars` (up to 100000) to read more;
    it is clamped, not refused.
    """
    try:
        if ref or selector:
            data = browser.extract(_resolve(browser, ref, selector))
        else:
            for sel in ("main", "[role=main]", "article", "body"):
                data = browser.extract(sel)
                if str(data.get("text") or "").strip():
                    break
    except Exception as exc:
        return _error(exc, _candidates(browser))

    cap = _clamp(max_chars, 0, EXTRACT_MAX_CHARS, EXTRACT_DEFAULT_CHARS)
    out = dict(data)
    out["ok"] = True
    if find:
        passages = _passages(str(out.get("text") or ""), find)
        out["matches"] = len(passages)
        out["text"] = "\n...\n".join(passages) or f"{find!r} is not in this text"
    for key in ("text", "value", "html"):
        if key in out and out[key] is not None:
            clipped, total, cut = _truncate_text(out[key], cap)
            out[key] = clipped
            if cut:
                out["truncated"] = True
                out["total_chars"] = total
                out["truncated_note"] = (
                    f"{key} was {total} characters; {len(clipped)} returned. "
                    f"Raise max_chars (max {EXTRACT_MAX_CHARS}) to read the rest."
                )
    return out


def tool_browse_eval(browser, expression: str, reason: str | None = None) -> dict:
    """Run a JS expression in the page. An escape hatch, not a sandbox.

    Use this only when no purpose-built tool fits - the tools cover clicks,
    typing, frames and shadow DOM, and reaching for this first hides bugs that a
    normal action would have surfaced.

    State ``reason``: it is recorded in an audit trail alongside the expression,
    because an agent that can run arbitrary JS on a logged-in page needs a record
    of what it ran and why.

    Two things are enforced rather than promised:

    - An expression that looks irreversible (a delete, a payment, a form submit)
      is refused **before it runs**, using the same classifier that protects a
      click. The previous version of this docstring claimed "read-only where
      possible" and nothing enforced it.
    - ``mutating`` reports whether the expression actually changed the page, from
      a before/after DOM signature - so "read-only" is measured, not assumed.
    """
    try:
        return {"ok": True, **browser.eval(expression, reason=reason)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_eval_audit(browser, *_args, **_kw) -> dict:
    """Everything browse_eval has run this session: expression, reason, effect.

    Newest last. Read this after any eval to see exactly what ran.
    """
    try:
        return {"ok": True, **browser.eval_audit_trail()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_download(browser, selector: str | None = None, ref: str | None = None,
                         timeout_ms: int = 15000) -> dict:
    """Click something that downloads a file, and save it locally.

    Returns ``savedTo``, ``filename`` and ``bytes``. Files go to
    ``~/.orvima/downloads`` unless ``ORVIMA_DOWNLOAD_DIR`` says otherwise.

    Fails explicitly when no download starts. That is not a rare edge case - an
    expired link, a permission prompt or a session timeout all look exactly like
    a working click - so this never reports success on a click alone.
    """
    try:
        sel = _resolve(browser, ref, selector)
        return {"ok": True, **browser.download(sel, timeout_ms=timeout_ms)}
    except Exception as exc:
        return _error(exc, _candidates(browser))


def tool_browse_set_files(browser, paths: list[str], selector: str | None = None,
                          ref: str | None = None) -> dict:
    """Attach files to an ``<input type=file>``.

    ``paths`` are local file paths. Returns ``pageSaw`` - what the page's own
    FileList ended up holding - because attaching the wrong file silently is how
    a resume goes out with someone else's CV.

    Fails if a path does not exist or the target is not a file input. It will not
    guess, and it will not attach an empty selection.
    """
    if isinstance(paths, str):
        return {"ok": False, "error": "paths must be a list of file paths, not a string"}
    if paths is None:
        paths = []
    if not isinstance(paths, (list, tuple)):
        return {"ok": False, "error": "paths must be a list of file paths"}
    if any(not isinstance(p, str) for p in paths):
        return {"ok": False, "error": "paths must be a list of strings"}
    try:
        sel = _resolve(browser, ref, selector)
        return {"ok": True, **browser.set_files(sel, list(paths))}
    except Exception as exc:
        return _error(exc, _candidates(browser))


# --------------------------------------------------------------- tabs ----
def tool_browse_open_tab(browser, url: str) -> dict:
    """Open a URL in a new tab and switch to it."""
    try:
        return {"ok": True, **browser.open_tab(url)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_list_tabs(browser, *_args, **_kw) -> dict:
    """List open tabs with index, url and which one is active."""
    try:
        return {"ok": True, **browser.list_tabs()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_switch_tab(browser, index: int) -> dict:
    """Switch to another open tab by its list index."""
    try:
        return {"ok": True, **browser.switch_tab(index)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def tool_browse_close_tab(browser, index: int) -> dict:
    """Close a tab by index (never the last remaining one)."""
    try:
        return {"ok": True, **browser.close_tab(index)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


TOOLS = (
    tool_browse_navigate,
    tool_browse_click,
    tool_browse_hover,
    tool_browse_select,
    tool_browse_wait_for,
    tool_browse_type,
    tool_browse_fill,
    tool_browse_press,
    tool_browse_go_back,
    tool_browse_wait,
    tool_browse_scroll,
    tool_browse_snapshot,
    tool_browse_screenshot,
    tool_browse_extract,
    tool_browse_eval,
    tool_browse_eval_audit,
    tool_browse_download,
    tool_browse_set_files,
    tool_browse_open_tab,
    tool_browse_list_tabs,
    tool_browse_switch_tab,
    tool_browse_close_tab,
)

TOOL_NAMES = {fn.__name__[5:] for fn in TOOLS}


def call_tool(browser, name: str, args: dict) -> dict:
    """Dispatch ``name`` to the right browse_* function (unknown -> ok: False)."""
    fn = next((f for f in TOOLS if f.__name__ == f"tool_{name}"), None)
    if fn is None:
        from .errors import ToolNotFoundError

        raise ToolNotFoundError(f"unknown tool {name!r}; have {sorted(TOOL_NAMES)}")
    return fn(browser, **args)
