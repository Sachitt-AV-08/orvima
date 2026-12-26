"""A phone page for the approval queue.

orvima's gate holds an irreversible action until a human answers, and that human
has to be at the laptop. So an unattended run - the thing the gate exists to make
safe - has to be attended, which is the trade the gate was supposed to remove.

This is that surface, and it is deliberately *only* that surface. It reads the
existing endpoints (`/api/approvals`, `/api/sessions/{id}/frame`, `/api/gate/stats`)
and posts a decision back. It adds no new capability and no new authority: it
cannot make orvima do anything the API did not already permit, and it cannot
approve anything the token does not already permit.

Design constraints that are load-bearing rather than stylistic:

- **No framework, no build step, no CDN.** One HTML file served by orvima
  itself. A control surface for a logged-in browser should not need to fetch
  code from a third party to decide whether to approve a purchase.
- **Nothing is rendered from page text via innerHTML.** The page text being
  judged is attacker-controlled by definition - that is the prompt-injection
  case orvima exists to survive - so every value goes in via textContent.
- **The token does not stay in the URL.** `orvima mcp --watch` prints a link that
  carries it after the `#`, which no server is ever sent. The page stores it and
  takes it out of the address before anything else, and it is worth nothing once
  that run ends. A token of your own is never put in a link.
- **The decision buttons are absent when there is no token.** Not disabled:
  absent. A disabled button still renders whatever the page knows.
"""

from __future__ import annotations

from fastapi.responses import HTMLResponse

#: For every page with an Approve button: never inside another page, where it could be clicked unseen.
PAGE_HEADERS = {
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
}

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light">
<title>orvima &middot; approvals</title>
<link rel="stylesheet" href="/glass/fonts.css">
<style>
  /* The same glass as Orvima Chat, drawn here so the page still needs nothing from anywhere else.
     The font is Orvima's own and optional. */
  :root {
    --ink: #06282c; --dim: #2f5a5f; --line: #06282c2e; --card: #ffffffb8; --edge: #ffffffe0; --field: #ffffff;
    --ok: #0a6b72; --ok-ink: #ffffff; --no: #ffffff; --no-ink: #06282c; --warn: #ffdf6b; --bad: #b83112;
      --alert: #8a2a10;
    --sky: linear-gradient(#a9dedd, #dff2f0 46%, #f3faf6 62%); --water: linear-gradient(#7fc8c8, #2f9aa0);
    --sun: radial-gradient(circle at 50% 32%, #ffc14d, #ff7440 62%, #f8552a); --glow: #ff94487a;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --ink: #eef6f3; --dim: #a9c6c9; --line: #ffffff2b; --card: #0c2c35d9; --edge: #ffffff30; --field: #08222a;
      --ok: #ffdf6b; --ok-ink: #06282c; --no: #17414b; --no-ink: #eef6f3; --alert: #ffc9a8;
      --sky: linear-gradient(#04161f, #0b2f3a 60%, #14434d); --water: linear-gradient(#0c333d, #04161f);
      --sun: radial-gradient(circle at 42% 36%, #ffffff, #dfeae6 60%, #b9cfcd); --glow: #dff2f052;
    }
  }
  * { box-sizing: border-box; }
  html { min-height: 100%; background: var(--sky) fixed; }
  body {
    margin: 0; color: var(--ink); min-height: 100vh; min-height: 100dvh;
    font: 16px/1.5 Geologica, system-ui, -apple-system, "Segoe UI", sans-serif;
    padding: env(safe-area-inset-top) 1.1rem 7rem;
    max-width: 36rem; margin-inline: auto; -webkit-font-smoothing: antialiased;
  }
  .sky { position: fixed; inset: 0; z-index: -1; overflow: hidden; pointer-events: none; }
  .sky i { position: absolute; display: block; }
  .sun { width: 200px; height: 200px; right: max(-46px, calc(50vw - 21rem)); top: 26px; border-radius: 50%;
         background: var(--sun); box-shadow: 0 0 90px 34px var(--glow); }
  .water { left: -10%; right: -10%; bottom: 0; height: 13vh; background: var(--water);
    border-radius: 50% 50% 0 0 / 34px 34px 0 0; }
  .ridges { inset: 0; background: repeating-linear-gradient(90deg, #ffffff38 0 1px, #ffffff12 1px 9px,
    #06282c0d 17px 18px); }
  header { display: flex; align-items: center; gap: .6rem; margin: 1.35rem 0 0; font-size: 1.15rem;
    font-weight: 500; }
  header svg { width: 1.7rem; height: 1.7rem; flex: none; }
  h1 { font-size: 2.1rem; line-height: 1.08; letter-spacing: -.035em; font-weight: 500; margin: 1.6rem 0 .5rem;
       max-width: 11em; text-wrap: balance; }
  h1 span { display: block; }
  #gate { font-size: .95rem; color: var(--dim); margin-bottom: 1.4rem; }
  #gate.bad { color: var(--alert); font-weight: 600; }
  form#auth { margin: 1rem 0; display: flex; gap: .5rem; }
  input {
    flex: 1; min-width: 0; padding: .7rem 1rem; font-size: 1rem; border-radius: 16px;
    border: 1.5px solid var(--line); background: var(--field); color: var(--ink);
  }
  button {
    font: inherit; font-weight: 600; padding: .8rem 1.1rem; border-radius: 18px;
    border: 1.5px solid var(--line); background: var(--field); color: var(--ink);
    cursor: pointer; min-height: 56px;
  }
  button.primary { background: var(--ok); border-color: var(--ok); color: var(--ok-ink); }
  button.danger  { background: var(--no); color: var(--no-ink); }
  button:disabled { opacity: .5; cursor: default; }
  :focus-visible { outline: 3px solid #ff7440; outline-offset: 3px; }
  .card {
    background: var(--card); border: 1px solid var(--edge); border-radius: 28px;
    -webkit-backdrop-filter: blur(16px) saturate(1.3); backdrop-filter: blur(16px) saturate(1.3);
    box-shadow: inset 0 1px 0 var(--edge), 0 18px 44px #04363c29;
    padding: 1.25rem 1.25rem 1.35rem; margin-bottom: 1rem;
  }
  /* The badge is a small block of colour with small bold text on it, so the pairing
     has to clear a real contrast ratio to be readable on a phone in daylight. */
  .risk {
    display: inline-block; font-size: .85rem; font-weight: 600;
    padding: .22rem .75rem; border-radius: 99px;
    background: var(--warn); color: #06282c; margin-bottom: .7rem;
  }
  .risk.destructive { background: var(--bad); color: #fff; }
  h2 { font-size: 1.5rem; line-height: 1.2; letter-spacing: -.02em; font-weight: 500; margin: 0;
    overflow-wrap: anywhere; text-wrap: balance; }
  .why { margin: .5rem 0 0; }
  .why::first-letter { text-transform: uppercase; }
  dl { margin: 1rem 0 0; font-size: .95rem; display: grid; grid-template-columns: minmax(4.5rem, auto) 1fr;
    gap: .35rem 1rem;
       border-top: 1px solid var(--line); padding-top: .85rem; }
  dt { color: var(--dim); overflow-wrap: anywhere; }
  dd { margin: 0; min-width: 0; overflow-wrap: anywhere; white-space: pre-wrap; max-height: 12rem;
    overflow-y: auto; }
  dd.quote { font-weight: 600; }
  .actions { display: grid; grid-template-columns: 1fr 1fr; gap: .7rem; margin-top: 1.15rem; }
  .ttl { font-size: .9rem; color: var(--dim); margin: .9rem 0 0; font-variant-numeric: tabular-nums; }
  .ttl.soon, .ttl.gone { color: var(--alert); font-weight: 600; }
  .empty { padding: 1.6rem 1.4rem; margin: 0; font-size: 1.2rem; }
  .empty small { display: block; font-size: 1rem; color: var(--dim); margin-top: .3rem; }
  .note { font-size: .95rem; color: var(--dim); margin: 1.3rem .2rem 0; }
  .locked { background: var(--card); border: 1px solid var(--edge); border-radius: 22px; padding: 1rem 1.2rem; }
  [hidden] { display: none !important; }
  @media (max-width: 700px) {
    .sun { width: 128px; height: 128px; right: -40px; top: -22px; box-shadow: 0 0 60px 20px var(--glow); }
    h1 { max-width: 7.6em; }
  }
  @media (prefers-reduced-transparency: reduce) { .card, .locked { background: var(--field);
    backdrop-filter: none; } }
</style>
</head>
<body>
<div class="sky" aria-hidden="true"><i class="sun"></i><i class="water"></i><i class="ridges"></i></div>
<header>
  <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M13.6 3.6A8.6 8.6 0 1 0 20.4 10.4" stroke="currentColor" stroke-width="3.4" stroke-linecap="round"/>
    <circle cx="18.6" cy="5.4" r="2.5" fill="#ff7440"/>
  </svg>
  Orvima
</header>
<h1>You have the last word</h1>
<div id="gate">connecting&hellip;</div>

<form id="auth" hidden>
  <input id="token" type="password" autocomplete="off" autocapitalize="off"
         spellcheck="false" placeholder="API token" aria-label="API token">
  <button type="submit">Save</button>
</form>

<p class="locked" id="locked" hidden>
  This page has no API token, so it can only show what is waiting. To answer
  from here, open the link that Orvima printed when it started
  (<code>orvima mcp --watch</code> makes a new one every time), or enter your
  own API token above. Without one, nobody can say yes.
</p>

<div id="queue"></div>

<p class="note">
  No answer counts as no. If a question looks wrong, deny it and look at the page it came from.
</p>

<script>
(() => {
  "use strict";

  const TOKEN_KEY = "orvima.token";
  const el = (id) => document.getElementById(id);
  const token = () => localStorage.getItem(TOKEN_KEY) || "";

  function takeToken() {
    const given = /^#token=([\\w-]+)$/.exec(location.hash);
    if (!given) return;
    localStorage.setItem(TOKEN_KEY, given[1]);
    history.replaceState(null, "", location.pathname);
  }
  takeToken();
  addEventListener("hashchange", () => { takeToken(); poll(); });

  // Gate health from the last poll, so a card can work out its own deadline.
  let ttl = null;

  function duration(seconds) {
    const s = Math.max(0, Math.round(seconds));
    if (s < 60) return s + "s";
    const m = Math.floor(s / 60);
    if (m < 60) return m + "m";
    return Math.floor(m / 60) + "h " + (m % 60) + "m";
  }

  // Seconds left before this decision stops being answerable, or null when the
  // gate in force has no deadline. null is not the same as 0: 0 means "already
  // dead, take the buttons away", null means "I do not know, so leave the
  // decision to the human". Removing a control because information is missing
  // would be the same error as removing it because it is unsafe.
  function remaining(request) {
    if (typeof ttl !== "number" || ttl <= 0) return null;
    if (typeof request.created !== "number") return null;
    return ttl - (Date.now() / 1000 - request.created);
  }

  // Every value from the page under judgement goes in as textContent. The page
  // text is attacker-controlled by definition, so innerHTML is not used
  // anywhere in this file.
  function node(tag, className, text) {
    const n = document.createElement(tag);
    if (className) n.className = className;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function headers() {
    const t = token();
    return t ? { "X-Orvima-Token": t } : {};
  }

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: { ...headers(), ...(options.headers || {}) } });
    if (res.status === 401) {
      localStorage.removeItem(TOKEN_KEY);
      render({ error: "token rejected" });
      throw new Error("unauthorised");
    }
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  }

  // What is being asked, as a person would say it. The words on the element come from the page itself
  // when there are any, and from the AI only when there are not.
  const ASKS = {
    mail_send: "Send this email?", whatsapp_send: "Send this WhatsApp message?",
      whatsapp_react: "React to this WhatsApp message?",
    voice_call_phone: "Call this phone number?", voice_listen: "Turn on the microphone?",
      voice_call_listen: "Turn on the microphone?",
    voice_call_local: "Turn on the microphone and talk?", voice_call_answer: "Turn on the microphone and talk?",
    voice_call_record: "Record from the microphone?", browse_navigate: "Open this address?",
      browse_open_tab: "Open this address?",
    android_open_url: "Open this address on the phone?", browse_eval: "Run code on this page?",
      browse_upload: "Upload this file?",
  };
  function question(request, detail) {
    const a = request.args || {}, tool = String(request.tool || "");
    if (Object.hasOwn(ASKS, tool)) return ASKS[tool];
    const on = detail.element && (detail.element.label || detail.element.text);
    const short = (v) => { const t = String(v).trim(); return t.length > 70 ? t.slice(0, 69) + "\u2026" : t; };
    const said = on || a.target_label;
    if (/(_click|_tap|_long_press|_tap_xy|_download)$/.test(tool)) return said
      ? "Press \u201c" + short(said) + "\u201d?" : "Press something without a name?";
    if (/(_press|_key|_hotkey)$/.test(tool)) return "Press the keys \u201c" + short(a.keys || a.key || "?")
      + "\u201d?";
    if (/_type$/.test(tool)) return "Type this and press Enter?";
    if (/(_open|_open_app)$/.test(tool)) return "Open \u201c"
      + short(a.target || a.package_or_name || a.app || a.name || "a program") + "\u201d?";
    return "Allow this step: " + tool.replace(/^(browse|desktop|android)_/, "").replace(/_/g, " ") + "?";
  }

  function field(dl, label, value, quote) {
    if (value === undefined || value === null || value === "") return;
    dl.appendChild(node("dt", null, label));
    dl.appendChild(node("dd", quote ? "quote" : null, value));
  }

  function card(request) {
    const card = node("div", "card");
    const detail = request.detail || {};

    card.appendChild(node("div", "risk " + (request.risk === "destructive" ? "destructive" : ""),
      request.risk === "destructive" ? "Destructive: cannot be undone" : "Needs your yes"));
    card.appendChild(node("h2", null, question(request, detail)));
    if (request.reason) card.appendChild(node("p", "why", request.reason));

    const dl = node("dl");
    // The page and the element, in that order: what am I on, and what is it
    // about to touch. A risk label alone is not enough to answer.
    field(dl, "on page", detail.page_title);
    field(dl, "url", detail.page_url);
    if (detail.element) {
      field(dl, "element", detail.element.label || detail.element.text, true);
      field(dl, "role", [detail.element.tag, detail.element.role].filter(Boolean).join(" · "));
    }
    // Everything the AI gave, one line each, so an address or an amount is not lost in a row of code.
    for (const [k, v] of Object.entries(request.args || {})) {
      field(dl, k.replace(/_/g, " "), typeof v === "string" ? v : JSON.stringify(v));
    }
    field(dl, "step", request.tool);
    card.appendChild(dl);

    // How long this decision is still answerable. A queued approval that has
    // already outlived its deadline cannot be approved - the gate drops it and
    // returns nothing - so showing buttons on it invites a tap that silently
    // does nothing and looks like a broken queue.
    const left = remaining(request);
    if (left !== null) {
      const label = left <= 0
        ? "expired - this decision can no longer be answered"
        : "expires in " + duration(left);
      card.appendChild(node("p", "ttl" + (left <= 0 ? " gone" : left < 30 ? " soon" : ""), label));
    }

    // The decision controls. Absent entirely unless there is a token, and
    // absent on a card that is already past its deadline.
    const dead = left !== null && left <= 0;
    if (token() && !dead) {
      const actions = node("div", "actions");
      const approve = node("button", "primary", "Approve");
      const deny = node("button", "danger", "Deny");
      approve.type = deny.type = "button";
      const decide = async (approved) => {
        approve.disabled = deny.disabled = true;
        try {
          await api("/api/approvals/" + encodeURIComponent(request.id), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ approved }),
          });
        } catch (e) { /* rendered by the next refresh */ }
        poll();
      };
      approve.addEventListener("click", () => decide(true));
      deny.addEventListener("click", () => decide(false));
      actions.append(approve, deny);
      card.appendChild(actions);
    }

    return card;
  }

  function render(payload) {
    const gate = el("gate");
    if (payload.error) { gate.textContent = payload.error; gate.className = "bad"; ttl = null; }
    else {
      // Gate health arrives as sibling fields of `approvals`, not nested under
      // `gate` - `gate` itself is the status string. Reading payload.gate as an
      // object silently yields undefined for every field, which is how the
      // "gate unavailable" warning below went years without ever firing.
      const status = typeof payload.gate === "string" ? payload.gate : "?";
      const unavailable = payload.available === false;
      // A gate payload reporting no deadline must clear the cached one, or a
      // card from a later poll keeps counting down against a stale TTL.
      ttl = typeof payload.approval_ttl === "number" && payload.approval_ttl > 0
        ? payload.approval_ttl
        : null;
      gate.textContent = unavailable
        ? "The stop is unavailable, so every step waits for you"
        : status === "on"
          ? "The stop is on" + (payload.mode && payload.mode !== "off" ? " (" + payload.mode + " mode)" : "")
          : "The stop is " + (status === "?" ? "not answering" : status);
      gate.className = unavailable ? "bad" : "";
    }

    // The tab says how many are waiting. It still starts with the name Orvima knows this page by.
    const waiting = (payload.approvals || []).length;
    document.title = "orvima \u00b7 approvals" + (waiting ? " (" + waiting + ")" : "");

    const queue = el("queue");
    queue.textContent = "";

    if (payload.approvals && payload.approvals.length) {
      for (const request of payload.approvals) queue.appendChild(card(request));
    } else {
      const empty = node("p", "card empty", "Nothing waiting.");
      empty.appendChild(node("small", null, "When your AI wants to send, pay, delete or listen, it asks here."));
      queue.appendChild(empty);
    }

    // The token field and the explanatory note are complementary: a loopback
    // server genuinely has no buttons to show, and a token one does.
    el("auth").hidden = !!token();
    el("locked").hidden = !!token();
  }

  async function poll() {
    try { render(await api("/api/approvals?gate=1")); }
    catch (e) { /* keep the last render; the next tick retries */ }
  }

  el("auth").addEventListener("submit", (event) => {
    event.preventDefault();
    localStorage.setItem(TOKEN_KEY, el("token").value.trim());
    el("token").value = "";
    poll();
  });

  poll();
  setInterval(poll, 2500);
})();
</script>
</body>
</html>
"""

#: How a waiting step is asked about. The control page and the small window use these same lines,
#: so a step never reads differently from one page to the next.
QUESTION_JS = PAGE[PAGE.index("  const ASKS = {"):PAGE.index("  function field(dl")]


def phone_page() -> HTMLResponse:
    """The approval page.

    Served from orvima so the whole thing is one file on the machine it governs,
    with no third-party request in the path of a purchase decision.
    """
    return HTMLResponse(PAGE, headers=PAGE_HEADERS)
