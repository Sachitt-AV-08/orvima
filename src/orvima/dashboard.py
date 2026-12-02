"""The control dashboard: watch the agent live, pause it, approve actions.

Preserves all load-bearing security constraints:
- No framework, no build step, no CDN (single self-contained HTML file).
- Nothing rendered from page text via innerHTML (strictly textContent).
- The token is never in the URL.
- Acting controls (pause, resume, cancel, approve/deny) are absent without a token.
"""

from __future__ import annotations

from fastapi.responses import HTMLResponse

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light">
<title>orvima &middot; control</title>
<style>
  :root {
    --bg: #080a0e; --bg-elev: #0f131a; --card: #131822; --line: #202836;
    --ink: #eef2f7; --dim: #8b95a7; --ok: #3fb950; --no: #f85149; --warn: #d29922;
    --accent: #F5A524; --accent-soft: rgba(245, 165, 36, 0.14);
    --mono: ui-monospace, "Cascadia Code", Consolas, monospace;
  }
  @media (prefers-color-scheme: light) {
    :root {
      --bg: #f6f8fa; --bg-elev: #ffffff; --card: #ffffff; --line: #d0d7de;
      --ink: #1f2328; --dim: #57606a; --ok: #1a7f37; --no: #cf222e; --warn: #9a6700;
      --accent-soft: rgba(245, 165, 36, 0.15);
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--ink);
    font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
    padding: env(safe-area-inset-top) 0 2rem;
  }
  .topbar {
    position: sticky; top: 0; z-index: 20;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: .75rem; padding: .75rem 1.25rem;
    background: var(--bg-elev); border-bottom: 1px solid var(--line);
  }
  .brand-row { display: flex; align-items: center; gap: .65rem; }
  .brand-dot {
    width: 10px; height: 10px; border-radius: 50%; background: var(--accent);
    box-shadow: 0 0 12px rgba(245,165,36,.6);
  }
  h1 { font-size: 1.05rem; margin: 0; letter-spacing: -.01em; font-weight: 700; }
  h1 span { color: var(--dim); font-weight: 400; }
  .top-meta { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; }
  .nav-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: .35rem .7rem; border-radius: 999px; border: 1px solid var(--line);
    color: var(--dim); text-decoration: none; font-size: .82rem; font-weight: 500;
    min-height: 44px;
  }
  .nav-pill:hover { border-color: var(--accent); color: var(--ink); }
  #stats { margin: 0; color: var(--dim); font-size: .85rem; font-family: var(--mono); }
  .shell { max-width: 1320px; margin: 0 auto; padding: 1rem 1.25rem 0; }

  h2 {
    font-size: .74rem; text-transform: uppercase; letter-spacing: .08em;
    color: var(--dim); margin: 0 0 .6rem; font-weight: 700;
  }
  form#auth { margin: .5rem 0 .8rem; display: flex; gap: .5rem; max-width: 30rem; }
  input, select, textarea {
    padding: .65rem .8rem; font-size: 1rem; border-radius: 10px;
    border: 1px solid var(--line); background: var(--bg); color: var(--ink);
  }
  input, select { flex: 1; min-width: 0; }
  textarea { width: 100%; resize: vertical; margin-bottom: .6rem; }
  button {
    font: inherit; font-weight: 600; padding: .65rem 1rem; border-radius: 10px;
    border: 1px solid var(--line); background: var(--card); color: var(--ink);
    cursor: pointer; min-height: 44px; transition: border-color .15s ease, transform .1s ease;
  }
  button:hover { border-color: var(--dim); }
  button:active { transform: scale(0.98); }
  button.primary { background: var(--accent); border-color: var(--accent); color: #141004; }
  button.ghost { background: transparent; }
  button.danger { background: var(--no); border-color: var(--no); color: #fff; }
  button.small { min-height: 44px; padding: .45rem .85rem; font-size: .9rem; }
  button:disabled { opacity: .5; cursor: default; }

  .layout {
    display: grid; grid-template-columns: 23rem 1fr; gap: 1.1rem;
    align-items: start; margin-top: .75rem;
  }
  @media (max-width: 860px) { .layout { grid-template-columns: 1fr; } }

  .panel {
    background: var(--card); border: 1px solid var(--line); border-radius: 14px;
    padding: 1rem; margin-bottom: 1rem;
  }
  .presets { display: flex; flex-wrap: wrap; gap: .35rem; margin-bottom: .65rem; }
  .preset {
    font-size: .76rem; padding: .28rem .55rem; border-radius: 999px;
    border: 1px solid var(--line); background: transparent; color: var(--dim);
    min-height: 32px; font-weight: 500;
  }
  .preset:hover { border-color: var(--accent); color: var(--accent); }
  form#create { display: grid; gap: .5rem; }

  ul#sessions { list-style: none; margin: 0; padding: 0; max-height: 34vh; overflow-y: auto; }
  li.session {
    padding: .65rem .75rem; border: 1px solid var(--line); border-radius: 10px;
    margin-bottom: .45rem; cursor: pointer; display: grid; gap: .2rem;
    background: var(--bg-elev); transition: border-color .15s ease;
  }
  li.session:hover { border-color: var(--dim); }
  li.session.active { border-color: var(--accent); background: var(--accent-soft); }
  li.session .id { font-family: var(--mono); font-size: .78rem; color: var(--dim); }
  li.session .goal-line {
    font-size: .88rem; font-weight: 600; color: var(--ink);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  li.session .meta { font-size: .8rem; display: flex; justify-content: space-between; gap: .5rem; color: var(--dim); }

  .browser-bezel {
    background: var(--card); border: 1px solid var(--line); border-radius: 14px;
    overflow: hidden; margin-bottom: 1rem;
  }
  .browser-bar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: .6rem; padding: .6rem .9rem; background: var(--bg-elev);
    border-bottom: 1px solid var(--line);
  }
  .dots { display: inline-flex; gap: 5px; margin-right: .4rem; }
  .dots span { width: 9px; height: 9px; border-radius: 50%; background: var(--line); }
  .dots span:nth-child(1) { background: #f85149; }
  .dots span:nth-child(2) { background: #F5A524; }
  .dots span:nth-child(3) { background: #3fb950; }
  .status {
    font-size: .85rem; color: var(--dim); display: inline-flex;
    align-items: center; gap: .35rem; font-family: var(--mono);
  }
  .status .dot { display: inline-block; width: .55rem; height: .55rem; border-radius: 50%; background: var(--dim); }
  .status.running .dot { background: var(--ok); box-shadow: 0 0 8px rgba(63,185,80,.7); }
  .status.awaiting_approval .dot { background: var(--warn); }
  .status.paused .dot, .status.cancelled .dot { background: var(--no); }
  .controls { display: flex; gap: .45rem; flex-wrap: wrap; }
  .viewport-wrap {
    position: relative; background: #05070a; aspect-ratio: 16/9;
    display: flex; align-items: center; justify-content: center;
  }
  img.frame { width: 100%; height: 100%; object-fit: contain; display: block; }
  img.frame:not([src]), img.frame[src=""] { display: none; }
  .viewport-hint { position: absolute; color: var(--dim); font-size: .88rem; pointer-events: none; }

  ol#transcript { list-style: none; margin: 0; padding: 0; max-height: 38vh; overflow-y: auto; font-size: .85rem; }
  ol#transcript li {
    border-left: 2px solid var(--line); padding: .45rem .75rem; margin-bottom: .35rem;
    word-break: break-word; background: var(--bg-elev); border-radius: 0 8px 8px 0;
  }
  ol#transcript li.verified-ok { border-left-color: var(--ok); }
  ol#transcript li.gate-hold { border-left-color: var(--accent); }
  ol#transcript li .k {
    color: var(--accent); font-family: var(--mono); font-size: .74rem;
    text-transform: uppercase; font-weight: 700; margin-right: .45rem;
  }
  ol#transcript li .t { color: var(--ink); }
  .locked {
    border-left: 3px solid var(--warn); padding: .5rem .85rem; margin: .6rem 0;
    color: var(--dim); background: var(--card); border-radius: 0 8px 8px 0; font-size: .9rem;
  }
  .empty { color: var(--dim); text-align: center; padding: 1.5rem 0; font-size: .9rem; }
  #queue .card {
    background: var(--bg-elev); border: 1px solid var(--line); border-radius: 10px;
    padding: .85rem; margin-bottom: .6rem;
  }
  #queue .card .head { display: flex; justify-content: space-between; align-items: center; gap: .5rem; }
  #queue .tool { font-family: var(--mono); font-size: .84rem; font-weight: 700; }
  #queue .risk {
    font-size: .68rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
    padding: .2rem .5rem; border-radius: 999px; background: var(--warn); color: #141004;
  }
  #queue .risk.destructive { background: var(--no); color: #fff; }
  #queue dl { margin: .55rem 0 0; font-size: .78rem; display: grid; gap: .18rem; }
  #queue dt { color: var(--dim); text-transform: uppercase; font-size: .68rem; letter-spacing: .05em; }
  #queue dd { margin: 0; word-break: break-all; }
  #queue dd.quote { font-family: inherit; font-weight: 600; color: var(--accent); }
  .actions { display: grid; grid-template-columns: 1fr 1fr; gap: .5rem; margin-top: .65rem; }
  #err { color: var(--no); min-height: 1.2em; font-size: .85rem; margin: .35rem 0; }
  [hidden] { display: none !important; }
</style>
</head>
<body>
<header class="topbar">
  <div class="brand-row">
    <span class="brand-dot" aria-hidden="true"></span>
    <h1>orvima <span>&middot; control</span></h1>
  </div>
  <div class="top-meta">
    <p id="stats">connecting&hellip;</p>
    <a class="nav-pill" href="/hud">Ambient HUD</a>
    <a class="nav-pill" href="/phone">Phone Queue</a>
  </div>
</header>

<div class="shell">
  <form id="auth" hidden>
    <input id="token" type="password" autocomplete="off" autocapitalize="off"
           spellcheck="false" placeholder="API token" aria-label="API token">
    <button type="submit">Save token</button>
  </form>

  <p class="locked" id="locked" hidden>
    This server has no API token, so it is on loopback only. You can watch, but
    nothing here can pause, cancel or approve &mdash; which is the correct state
    for a machine-reachable port.
  </p>
  <p id="err" role="alert"></p>

  <div class="layout">
    <aside>
      <div class="panel">
        <h2>Launch goal</h2>
        <div class="presets" aria-label="Quick goals">
          <button type="button" class="preset" data-goal="summarize the top story on hackernews">Top HN story</button>
          <button type="button" class="preset" data-goal="send a message to Acme support">Acme demo</button>
        </div>
        <form id="create">
          <select id="mode" aria-label="mode">
            <option value="real">real browser</option>
            <option value="demo">offline demo</option>
          </select>
          <input id="start_url" type="text" placeholder="start url (optional)" aria-label="start url">
          <textarea id="goal" rows="2" placeholder="goal, e.g. summarize the top HN story" aria-label="goal"></textarea>
          <button type="submit" class="primary">Start session</button>
        </form>
      </div>

      <div class="panel">
        <h2>Sessions</h2>
        <ul id="sessions"></ul>
      </div>

      <div class="panel">
        <h2>Sentinel approvals</h2>
        <div id="queue"></div>
      </div>
    </aside>

    <section>
      <div class="browser-bezel">
        <div class="browser-bar">
          <div style="display:flex;align-items:center;gap:.4rem;">
            <span class="dots" aria-hidden="true"><span></span><span></span><span></span></span>
            <p class="status" id="status"><span class="dot"></span>none selected</p>
          </div>
          <div class="controls" id="controls" hidden></div>
        </div>
        <div class="viewport-wrap">
          <span id="viewport-hint" class="viewport-hint">Select or start a session to watch live frames</span>
          <img id="frame" class="frame" alt="live viewport">
        </div>
      </div>

      <div class="panel">
        <h2>Live timeline</h2>
        <ol id="transcript"><li class="empty">Select a session to watch it live.</li></ol>
      </div>
    </section>
  </div>
</div>

<script>
(() => {
  "use strict";

  const TOKEN_KEY = "orvima.token";
  const el = (id) => document.getElementById(id);
  const token = () => localStorage.getItem(TOKEN_KEY) || "";
  let current = null;
  let es = null;
  let ttl = null;

  // Every page-derived value goes in as textContent. innerHTML is never used.
  function node(tag, className, text) {
    const n = document.createElement(tag);
    if (className) n.className = className;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function headers(extra) {
    const h = {};
    const t = token();
    if (t) h["X-Orvima-Token"] = t;
    if (extra) Object.assign(h, extra);
    return h;
  }

  async function api(path, options = {}) {
    const res = await fetch(path, { ...options, headers: headers(options.headers) });
    if (res.status === 401) { el("err").textContent = "token rejected"; throw new Error("unauthorised"); }
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  }

  for (const btn of document.querySelectorAll(".preset")) {
    btn.addEventListener("click", () => {
      el("goal").value = btn.getAttribute("data-goal") || "";
      el("goal").focus();
    });
  }

  // ------------------------------------------------------------------ sessions

  function renderSessions(payload) {
    const list = el("sessions");
    list.textContent = "";
    if (!payload.sessions || !payload.sessions.length) {
      list.appendChild(node("li", "empty", "No sessions yet."));
      return;
    }
    for (const s of payload.sessions) {
      const li = node("li", "session" + (s.id === current ? " active" : ""));
      if (s.goal) li.appendChild(node("div", "goal-line", s.goal));
      li.appendChild(node("div", "id", s.id + " · " + s.mode));
      const meta = node("div", "meta");
      meta.appendChild(node("span", null, s.status));
      meta.appendChild(node("span", null, s.steps + " steps"));
      li.appendChild(meta);
      li.addEventListener("click", () => select(s.id));
      list.appendChild(li);
    }
  }

  async function refreshSessions() {
    try { renderSessions(await api("/api/sessions")); }
    catch (e) { /* keep last list */ }
  }

  // ----------------------------------------------------------------- live view

  function describe(row) {
    const parts = [];
    for (const k of ["tool", "step", "risk", "note", "reason", "error"]) {
      const v = row[k];
      if (v !== undefined && v !== null && v !== "") parts.push(String(v));
    }
    if (row.result && typeof row.result === "object") {
      if (typeof row.result.verified === "boolean") {
        parts.push("verified=" + String(row.result.verified));
      }
      if (row.result.url) parts.push(String(row.result.url));
      if (row.result.text) parts.push(String(row.result.text).slice(0, 140));
      else if (row.result.error) parts.push(String(row.result.error).slice(0, 140));
    }
    return parts.join(" · ") || row.kind || "event";
  }

  function select(id) {
    if (current === id) return;
    current = id;
    if (es) { es.close(); es = null; }
    el("transcript").textContent = "";
    el("frame").removeAttribute("src");
    el("viewport-hint").hidden = false;
    el("status").textContent = "";
    el("status").className = "status";
    el("status").appendChild(node("span", "dot", ""));
    el("status").appendChild(node("span", null, "connecting…"));
    el("status").appendChild(document.createTextNode(" " + id));
    refreshSessions();

    es = new EventSource("/api/sessions/" + encodeURIComponent(id) + "/events");
    es.onmessage = (event) => {
      let data;
      try { data = JSON.parse(event.data); } catch (e) { return; }
      if (data.type === "log" && data.row) {
        const row = data.row;
        let cls = "";
        if (row.kind === "gate_hold" || row.kind === "approval_requested") cls = "gate-hold";
        else if (row.result && row.result.verified === true) cls = "verified-ok";
        const li = node("li", cls);
        li.appendChild(node("span", "k", row.kind || "log"));
        li.appendChild(node("span", "t", describe(row)));
        const list = el("transcript");
        const empty = list.querySelector(".empty");
        if (empty) empty.remove();
        list.appendChild(li);
      } else if (data.type === "frame" && data.png_b64) {
        el("frame").src = "data:image/png;base64," + data.png_b64;
        el("viewport-hint").hidden = true;
      } else if (data.type === "status") {
        setStatus(data.status || "idle");
      }
    };
    es.onerror = () => {};
  }

  function setStatus(status) {
    const s = el("status");
    s.textContent = "";
    const live = ["running", "paused", "cancelled", "awaiting_approval"];
    s.className = "status" + (live.includes(status) ? " " + status : "");
    s.appendChild(node("span", "dot", ""));
    s.appendChild(node("span", null, status));
    if (current) s.appendChild(document.createTextNode(" " + current));
  }

  // ---------------------------------------------------------------- controls

  function buildControls() {
    const wrap = el("controls");
    wrap.textContent = "";
    const button = (id, cls, label, action) => {
      const b = node("button", cls, label);
      b.type = "button";
      b.id = id;
      b.addEventListener("click", () => act(action));
      wrap.appendChild(b);
    };
    button("pause", "ghost", "Pause", "pause");
    button("resume", "ghost", "Resume", "resume");
    button("cancel", "danger", "Cancel", "cancel");
  }

  async function act(action) {
    if (!current || !token()) return;
    try {
      const r = await api("/api/sessions/" + encodeURIComponent(current) + "/control", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      });
      setStatus(r.status);
    } catch (e) {}
  }

  // ----------------------------------------------------------------- approvals

  function remaining(request) {
    if (typeof ttl !== "number" || ttl <= 0) return null;
    if (typeof request.created !== "number") return null;
    return ttl - (Date.now() / 1000 - request.created);
  }

  function field(dl, label, value, quote) {
    if (value === undefined || value === null || value === "") return;
    dl.appendChild(node("dt", null, label));
    dl.appendChild(node("dd", quote ? "quote" : null, value));
  }

  function queueCard(request) {
    const card = node("div", "card");
    const head = node("div", "head");
    head.appendChild(node("span", "tool", request.tool));
    head.appendChild(node("span", "risk" + (request.risk === "destructive" ? " destructive" : ""), request.risk));
    card.appendChild(head);

    const dl = node("dl");
    const detail = request.detail || {};
    field(dl, "on page", detail.page_title);
    field(dl, "url", detail.page_url);
    if (detail.element) {
      field(dl, "element", detail.element.label || detail.element.text, true);
      field(dl, "role", [detail.element.tag, detail.element.role].filter(Boolean).join(" · "));
    }
    card.appendChild(dl);
    if (request.reason) card.appendChild(node("p", null, request.reason));

    const left = remaining(request);
    if (left !== null && left <= 0) {
      card.appendChild(node("p", null, "expired - no longer answerable"));
    } else if (token()) {
      const actions = node("div", "actions");
      const approve = node("button", "small primary", "Approve");
      const deny = node("button", "small danger", "Deny");
      approve.type = deny.type = "button";
      const decide = async (approved) => {
        approve.disabled = deny.disabled = true;
        try {
          await api("/api/approvals/" + encodeURIComponent(request.id), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ approved }),
          });
        } catch (e) {}
        pollApprovals();
      };
      approve.addEventListener("click", () => decide(true));
      deny.addEventListener("click", () => decide(false));
      actions.append(approve, deny);
      card.appendChild(actions);
    }
    return card;
  }

  async function pollApprovals() {
    try {
      const payload = await api("/api/approvals?gate=1");
      const queue = el("queue");
      queue.textContent = "";
      if (typeof payload.available === "boolean" && !payload.available) {
        queue.appendChild(node("p", "empty", "gate unavailable - every action needs a human"));
      } else if (payload.approvals && payload.approvals.length) {
        for (const r of payload.approvals) queue.appendChild(queueCard(r));
      } else {
        queue.appendChild(node("p", "empty", "Nothing waiting."));
      }
      ttl = typeof payload.approval_ttl === "number" && payload.approval_ttl > 0
        ? payload.approval_ttl : null;
    } catch (e) {}
  }

  // ---------------------------------------------------------------- plumbing

  function applyToken() {
    const t = !!token();
    el("auth").hidden = t;
    el("locked").hidden = t;
    const controls = el("controls");
    controls.textContent = "";
    controls.hidden = !t;
    if (t) buildControls();
    if (t) el("err").textContent = "";
  }

  el("auth").addEventListener("submit", (event) => {
    event.preventDefault();
    localStorage.setItem(TOKEN_KEY, el("token").value.trim());
    el("token").value = "";
    applyToken();
    pollApprovals();
  });

  el("create").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const body = {
        mode: el("mode").value,
        start_url: el("start_url").value.trim(),
        goal: el("goal").value.trim(),
      };
      const r = await api("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      el("start_url").value = "";
      el("goal").value = "";
      select(r.session.id);
      await refreshSessions();
    } catch (e) { el("err").textContent = e.message || "create failed"; }
  });

  (async () => {
    applyToken();
    try {
      const health = await api("/api/health");
      if (health.mode === "demo" || health.mode === "real") el("mode").value = health.mode;
      el("stats").textContent = "orvima " + (health.version || "?") + " · " +
        (health.mode || "real") + " · " + (health.sessions || 0) + " session(s)";
    } catch (e) { el("stats").textContent = "server not reachable"; }
    refreshSessions();
    pollApprovals();
    setInterval(refreshSessions, 3000);
    setInterval(pollApprovals, 2500);
  })();
})();
</script>
</body>
</html>
"""


def dashboard_page() -> HTMLResponse:
    """The control dashboard, served by orvima itself."""
    return HTMLResponse(PAGE)
