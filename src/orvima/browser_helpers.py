"""Helper utilities for CDP attachment, frame inspection, and browser detection."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_PROFILE = str(Path.home() / ".orvima" / "profile")

# Playwright's default connect_over_cdp timeout is 180s. When another CDP client
# already owns the browser the handshake never completes, so that default turns a
# clear mistake into a silent three-minute freeze. Fail fast and say why instead.
DEFAULT_ATTACH_TIMEOUT_S = 10.0


def _attach_timeout_ms() -> int:
    """Bounded CDP attach budget, overridable with ORVIMA_ATTACH_TIMEOUT (seconds)."""
    raw = os.environ.get("ORVIMA_ATTACH_TIMEOUT")
    try:
        seconds = float(raw) if raw else DEFAULT_ATTACH_TIMEOUT_S
    except ValueError:
        seconds = DEFAULT_ATTACH_TIMEOUT_S
    if seconds <= 0:
        seconds = DEFAULT_ATTACH_TIMEOUT_S
    return int(seconds * 1000)


def _type_delay_ms() -> int:
    """Per-character typing delay, overridable with ORVIMA_TYPE_DELAY_MS.

    Defaults to 0: an agent pays this cost on every character it sends, and
    human-style pacing is the product layer's job (see parley's HumanPacing),
    not the browser driver's.
    """
    raw = os.environ.get("ORVIMA_TYPE_DELAY_MS")
    try:
        ms = float(raw) if raw else 0.0
    except ValueError:
        ms = 0.0
    return max(0, int(ms))


# Common ports where users run browsers with --remote-debugging-port
_DEFAULT_DEBUG_PORTS = (9222, 9223, 9224, 9225, 9229)


def nobody_there(url: str) -> bool:
    """True when nothing on this computer listens at this address. For any other computer: False, so ask it.

    A closed port here takes Windows two seconds to report. An open one takes no time.
    """
    try:
        parts = urlsplit(url)
        if parts.hostname not in ("127.0.0.1", "localhost"):
            return False
        socket.create_connection((parts.hostname, parts.port or 80), timeout=0.25).close()
        return False
    except (OSError, ValueError, OverflowError):
        return True


def _cdp_endpoint_alive(attach: str) -> bool:
    """True when something answers on the CDP HTTP endpoint."""
    if attach.startswith(("ws://", "wss://")):
        return True  # can't cheaply probe a websocket URL; let connect try
    base = attach.rstrip("/")
    url = f"{base}/json/version" if base.startswith("http") else attach
    if nobody_there(url):
        return False
    try:
        with urllib.request.urlopen(url, timeout=2) as resp:  # noqa: S310 - fixed loopback endpoint
            return resp.status < 500
    except urllib.error.HTTPError:
        return True  # something is listening, just not on this path
    except Exception:
        return False


def _auto_detach_url() -> str | None:
    """Return a CDP HTTP endpoint (http://127.0.0.1:PORT) if a browser is already
    running with remote debugging enabled on a common port.

    Scans default ports in order and returns the first one that answers
    /json/version with a valid browser response. This lets orvima adapt to
    the user's already-running Brave/Chrome/Edge instead of launching its own.
    """
    for port in _DEFAULT_DEBUG_PORTS:
        url = f"http://127.0.0.1:{port}"
        if _cdp_endpoint_alive(url):
            return url
    return None


def _cdp_page_sockets(attach: str) -> list[dict]:
    """List the open page targets on a CDP endpoint."""
    base = attach.rstrip("/")
    if not base.startswith("http"):
        return []
    try:
        with urllib.request.urlopen(f"{base}/json/list", timeout=3) as resp:  # noqa: S310
            targets = json.loads(resp.read().decode())
    except Exception:
        return []
    return [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]


def _page_socket_for(attach: str, hint: str) -> str:
    """Find a page target's own debugger socket.

    Browser-level ``connect_over_cdp`` enumerates and auto-attaches to every
    target before finishing its handshake, so against a real daily-driver profile
    (extension service workers, reCAPTCHA iframes, a dozen tabs) it never
    completes - measured past 90s with no other client attached. Connecting to a
    single page's socket skips that entirely and returns in milliseconds.

    Returns "" when no target matches, so the caller can fall back.
    """
    pages = _cdp_page_sockets(attach)
    if not pages:
        return ""
    if hint:
        hint_l = hint.lower()
        for target in pages:
            if hint_l in (target.get("url") or "").lower():
                return target["webSocketDebuggerUrl"]
            if hint_l in (target.get("title") or "").lower():
                return target["webSocketDebuggerUrl"]
        return ""
    return pages[0]["webSocketDebuggerUrl"]

_BROWSER_PATHS = {
    "chrome": (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ),
    "msedge": (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ),
    # Brave is Chromium, so it speaks CDP and drives through the same code path
    # as Chrome and Edge. It is listed here rather than left to autodetection
    # because `--browser brave` was rejected by argparse's `choices`, which meant
    # the documented way to select it could not be used at all.
    "brave": (
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe",
    ),
}

#: Walks a document *and* its open shadow roots and same-origin frames, so a
#: snapshot sees what a user sees. Playwright reaches all of these through its
#: own API, but a single JS walk keeps the outline logic in one place and means
#: the same code produces the ref numbering the identity registry depends on.
#:
#: Cross-origin frames are reported by src and nothing more. Their DOM is not
#: reachable and must not be pretended otherwise.
_OUTLINE_JS = """(() => {
  const out = [];

  // Depth is bounded. A page that nests frames or shadow roots inside each
  // other forever would otherwise hang the agent, and a snapshot that never
  // returns is indistinguishable from a hung browser.
  const MAX_DEPTH = 6;

  const text = (el) => (el.innerText || "").trim().replace(/\\s+/g, " ").slice(0, 400);
  const role = (el) => {
    const explicit = el.getAttribute("role");
    if (explicit) return explicit;
    const tag = el.tagName;
    if (tag === "A" || tag === "BUTTON") return tag.toLowerCase();
    if (tag === "TEXTAREA") return "textbox";
    if (tag === "SELECT") return "combobox";
    if (tag === "INPUT") {
      const t = (el.getAttribute("type") || el.type || "text").toLowerCase();
      if (t === "password") return "password";
      if (t === "search") return "searchbox";
      if (t === "checkbox" || t === "radio") return t;
      if (t === "submit" || t === "button" || t === "reset") return "button";
      return "textbox";
    }
    return "";
  };
  const isVisible = (el) => {
    // The hidden attribute is display:none by UA stylesheet, but a page that
    // sets `display: flex` on the element beats it - so check it directly.
    if (el.hasAttribute("hidden")) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return false;
    if (style.opacity === "0") return false;
    if (el.getAttribute("aria-hidden") === "true") return false;
    if (el.closest("[hidden]")) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };
  // Which document an element belongs to, so the snapshot can say whether a ref
  // sits behind a shadow boundary. querySelectorAll on a document already
  // pierces open shadow roots, so most elements are found directly and this
  // only confirms it rather than driving a second traversal.
  const inShadowRoot = (el) => {
    try {
      const root = el.getRootNode ? el.getRootNode() : document;
      return Boolean(root && root.host);
    } catch (_) { return false; }
  };

  const shadowHosts = Array.from(document.querySelectorAll("*")).filter((el) => {
    try { return Boolean(el.shadowRoot); } catch (_) { return false; }
  }).length;

  const seen = new Set();
  let idx = 0;
  const LIMIT = 60;

  const walk = (root, depth, frameChain) => {
    if (depth > MAX_DEPTH || idx >= LIMIT) return;
    let items;
    try { items = root.querySelectorAll(
      "a,button,input,textarea,select,label,h1,h2,h3,h4,h5,h6,[role='button'],[role='link'],[role='textbox'],[aria-label]"
    ); }
    catch (_) { return; }

    for (const el of items) {
      if (idx >= LIMIT) return;
      if (seen.has(el)) continue;
      seen.add(el);
      if (!isVisible(el)) continue;
      idx++;
      const ref = "e" + idx;
      try { el.setAttribute("data-orvima-ref", ref); } catch (_) {}
      const r = role(el);
      // Most forms name a box with a separate <label>. Without it the box has no
      // name at all, for the planner or for the stale-ref check.
      const named = el.labels && el.labels.length ? text(el.labels[0]) : "";
      const label = el.getAttribute("aria-label") || named || el.getAttribute("placeholder") ||
                    el.getAttribute("title") || (el.tagName === "LABEL" ? text(el) : "") ||
                    (el.matches("input,textarea,select") ? el.getAttribute("name") || "" : "");
      const own = text(el);
      // Redact password values in snapshots
      const isPassword = el.type === "password";
      const rawVal = el.value !== undefined && el.value ? String(el.value).slice(0, 80) : "";
      const val = (el.value !== undefined && el.value)
          ? ` value=${JSON.stringify(isPassword ? "***" : rawVal)}`
          : "";
      const info = [r, label || own, val].filter(Boolean).join(" | ");
      if (info) {
        out.push({
          ref,
          tag: el.tagName.toLowerCase(),
          type: (el.getAttribute("type") || el.type || "").toLowerCase(),
          role: r,
          label: label || own,
          text: own,
          value: isPassword ? "***" : (el.value || ""),
          // How to get back to this element, for click/type/fill/extract.
          inShadow: inShadowRoot(el),
          framePath: frameChain,
        });
      }
    }

    // Open shadow roots are already covered by querySelectorAll piercing, but a
    // nested root inside a root still needs an explicit pass for elements the
    // host's own query cannot reach.
    for (const el of root.querySelectorAll("*")) {
      if (idx >= LIMIT) return;
      if (el.shadowRoot) walk(el.shadowRoot, depth + 1, frameChain);
    }
  };

  walk(document, 0, []);

  const body = document.body ? text(document.body) : "";
  return {
    url: location.href,
    title: document.title,
    items: out,
    body: body.slice(0, 3000),
    truncated: idx >= LIMIT,
    shadowHosts: shadowHosts,
  };
})()
"""


#: Resolves a ref to the element it currently points at, or null if the
#: attribute is gone. Used to notice a hijacked ref before clicking it.
#: Takes the ref as an argument rather than reading a global, so a page cannot
#: spoof the value and convince the guard it is looking at something else.
_IDENTITY_JS = """(ref) => {
  // In-page querySelectorAll does NOT pierce shadow roots - only Playwright's own
  // engine does. A plain document search therefore reports every shadow-hosted
  // ref as gone, and the guard then refuses a perfectly valid click. Walk the
  // open roots by hand.
  const sel = '[data-orvima-ref="' + ref + '"]';
  let el = null;
  const search = (root, depth) => {
    if (el || depth > 6) return;
    try {
      const direct = root.querySelector(':scope > ' + sel);
      if (direct) { el = direct; return; }
    } catch (_) { /* fall through to the full query */ }
    try {
      const hit = root.querySelector(sel);
      if (hit) { el = hit; return; }
    } catch (_) { /* ignore */ }
    let hosts;
    try { hosts = root.querySelectorAll('*'); } catch (_) { return; }
    for (const host of hosts) {
      if (el) return;
      if (host.shadowRoot) search(host.shadowRoot, depth + 1);
    }
  };
  search(document, 0);
  if (!el) return null;
  const text = (e) => (e.innerText || "").trim().replace(/\\s+/g, " ").slice(0, 400);
  const role = (e) => {
    const explicit = e.getAttribute("role");
    if (explicit) return explicit;
    const tag = e.tagName;
    if (tag === "A" || tag === "BUTTON") return tag.toLowerCase();
    if (tag === "TEXTAREA") return "textbox";
    if (tag === "SELECT") return "combobox";
    if (tag === "INPUT") {
      const t = (e.getAttribute("type") || e.type || "text").toLowerCase();
      if (t === "password") return "password";
      if (t === "search") return "searchbox";
      if (t === "checkbox" || t === "radio") return t;
      if (t === "submit" || t === "button" || t === "reset") return "button";
      return "textbox";
    }
    return "";
  };
  // Most forms name a box with a separate <label>. Without it the box has no
  // name at all, for the planner or for the stale-ref check.
  const named = el.labels && el.labels.length ? text(el.labels[0]) : "";
  const label = el.getAttribute("aria-label") || named || el.getAttribute("placeholder") ||
                el.getAttribute("title") || (el.tagName === "LABEL" ? text(el) : "") ||
                (el.matches("input,textarea,select") ? el.getAttribute("name") || "" : "");
  return {
    tag: el.tagName.toLowerCase(),
    type: (el.getAttribute("type") || el.type || "").toLowerCase(),
    role: role(el),
    label: label || text(el),
    text: text(el),
  };
}"""


#: Cap on outlined elements, matching what the per-frame JS walk allows.
_OUTLINE_LIMIT = 60 * 4

#: Matches the ref selector tools hand around, including the per-frame prefix.
#: Refs are ``e3`` on the main document and ``f2:e3`` inside a frame, so a regex
#: that only accepted ``e3`` silently sent every frame ref down the main-document
#: path - which is how a click aimed at a frame timed out.
_REF_SELECTOR_RE = re.compile(r'^\[data-orvima-ref="((?:f(\d+):)?e(\d+))"\]$')


def attachment_verified(attached, resolved) -> bool:
    """Whether the page really holds the files we said we attached.

    Three ways this is False, and each is a way a caller could otherwise be told
    a resume was ready to send:

    - the readback failed entirely (``attached is None``) - the attachment was
      never confirmed
    - the page holds nothing, or holds a different number of files - a filtered
      or rejected upload
    - the page holds a *different* file - the worst case, because something was
      attached and it was the wrong thing

    Named rather than inlined so the rule can be tested directly. Reaching the
    "page holds the wrong file" case through a real page is contrived, and a rule
    that cannot be tested is a rule that quietly stops being true.
    """
    if attached is None or not resolved:
        return False
    if len(attached) != len(resolved):
        return False
    got = sorted(f.get("name") for f in attached)
    want = sorted(Path(p).name for p in resolved)
    return got == want


def _bare_ref(ref: str) -> str:
    """The eN part of a ref, dropping any frame prefix.

    Defined once because getting it wrong is silent: an empty result turns into
    the selector ``[data-orvima-ref=""]``, which matches nothing and then times
    out for ten seconds on a page that was perfectly readable.

    ``partition(":")[2]`` is the obvious implementation and is wrong - for an
    unprefixed ref like ``e3`` there is no separator, so it returns the empty
    string rather than the ref itself.
    """
    head, sep, tail = ref.partition(":")
    return tail if sep and head.startswith("f") and head[1:].isdigit() else ref


def _describe_frames(total: int, traversed: int, not_traversed: list[dict]) -> str:
    """A short, honest account of what happened to the frames on this page."""
    if not total:
        return "none"
    if not not_traversed:
        return f"{total} frame(s), all traversed"
    return (
        f"{total} frame(s); {traversed} traversed; "
        f"{len(not_traversed)} not reachable (see notTraversed)"
    )


def _frame_is_readable(frame, data: dict) -> bool:
    """Whether a frame really gave us its DOM.

    Chromium exposes a cross-origin frame as a frame object that ``evaluate``
    accepts without raising, returning an empty result. Counting that as a
    traversal produces a snapshot claiming "all frames traversed" when part of
    the page was never read - the exact dishonesty this phase is meant to avoid.
    """
    url = (frame.url or "").strip()
    if not url:
        return False
    if url.startswith("chrome-error://") or url.startswith("about:blank"):
        # A load failure or an empty placeholder, never real content.
        return False
    try:
        ready = frame.evaluate("() => document.readyState")
    except Exception:
        return False
    if not ready:
        return False
    # A readable document with genuinely nothing in it is legitimate - an empty
    # frame is not the same as an unreadable one, and the outline having no
    # items is not by itself evidence of anything.
    return True


def available_engines() -> list[str]:
    """Return the list of browser engines Playwright can launch.

    Used by cross-browser support and `orvima doctor`. Always includes
    'chromium'; 'firefox' and 'webkit' are added when their binaries are
    installed.
    """
    engines = ["chromium"]
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        for name in ("firefox", "webkit"):
            try:
                browser = getattr(pw, name).launch(headless=True)
                browser.close()
                engines.append(name)
            except Exception:
                pass
        pw.stop()
    except Exception:
        pass
    return engines


def detect_channel() -> str | None:
    """Return 'chrome', 'msedge', 'brave', or None (use bundled chromium)."""
    env = (os.environ.get("ORVIMA_BROWSER") or "").strip().lower()
    if env in ("chrome", "msedge", "brave", "chromium"):
        return None if env == "chromium" else env
    # Non-Windows: detect executables by command name plus conventional
    # install locations. Windows behaviour is unchanged above.
    if sys.platform != "win32":
        platform_paths = {
            "chrome": [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
                "/usr/bin/google-chrome",
                "/usr/bin/google-chrome-stable",
                "/usr/bin/chromium",
                "/usr/bin/chromium-browser",
            ],
            "msedge": [
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/usr/bin/microsoft-edge",
                "/usr/bin/microsoft-edge-stable",
            ],
            "brave": [
                "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
                "/usr/bin/brave",
                "/usr/bin/brave-browser",
            ],
        }
        commands = {
            "chrome": ("google-chrome-stable", "google-chrome", "chromium", "chrome"),
            "msedge": ("microsoft-edge", "microsoft-edge-stable", "msedge"),
            "brave": ("brave", "brave-browser"),
        }
        for name in ("chrome", "msedge", "brave"):
            for candidate in platform_paths.get(name, []):
                if Path(os.path.expandvars(candidate)).expanduser().exists():
                    return name
            for command in commands.get(name, ()):
                if shutil.which(command):
                    return name
        return None

    for name, candidates in _BROWSER_PATHS.items():
        if sys.platform == "win32" and any(
            # expandvars, because a per-user install path is written with
            # %LOCALAPPDATA% and Path(...).exists() does not expand it - the
            # entry would look present in the table and never match on disk.
            Path(os.path.expandvars(p)).exists() for p in candidates
        ):
            return name
    return None


def bundled_chromium_path() -> str | None:
    """Path to Playwright's bundled Chromium, or ``None`` if it is not present.

    ``detect_channel`` returns ``None`` to mean "use bundled Chromium" - the
    docstring of that function promises a browser when one is found, so a
    ``None`` here is only a real browser if the bundle is actually downloaded.
    Real mode drives this binary, so doctor must treat a present bundle as a
    usable browser rather than as a failure: the previous code reported "no
    Chrome/Edge/Chromium/Brave found on PATH" while a working browser was right
    there, which is the exact lie this check used to tell.
    """
    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        with sync_playwright() as p:
            path = p.chromium.executable_path
    except Exception:
        return None
    # executable_path may return a non-existent path before `playwright install`;
    # existence is the only thing that means "a browser is available".
    if path and Path(path).exists():
        return str(path)
    return None


