"""The local control dashboard: served by `orvima serve` and `orvima mcp --watch`.

Calm Operator workspace modeled after Linear, Raycast, and ChatGPT Operator:
- Full-height edge-to-edge sidebar (`Sessions`, `Sentinel`, quiet loopback/token footer)
- Focused hero canvas when idle (unified prompt composer + quiet quick starters)
- Clean split live browser view + timeline trace when a session is active

Security invariants preserved: zero CDNs, `textContent`-only rendering (no
`innerHTML`), no token in URLs, and acting controls absent without a token.
"""

from __future__ import annotations

from fastapi.responses import HTMLResponse

DASHBOARD_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<title>orvima &middot; control</title>
<style>
  :root {
    --bg: #090a0f;
    --sidebar: #0d0f16;
    --surface: #131620;
    --surface-hi: #191d2a;
    --line: rgba(255, 255, 255, 0.08);
    --line-hi: rgba(255, 255, 255, 0.16);
    --ink: #f3f4f8;
    --dim: #8c95a6;
    --muted: #586174;
    --cta: #f3f4f8;
    --cta-ink: #090a0f;
    --accent: #f5a524;
    --ok: #3fb950;
    --no: #f85149;
    --mono: ui-monospace, "Cascadia Code", "JetBrains Mono", Consolas, monospace;
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; }
  body {
    background: var(--bg);
    color: var(--ink);
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", system-ui, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  a { color: inherit; text-decoration: none; }

  /* Full-height flush app shell */
  .app {
    min-height: 100vh;
    display: grid;
    grid-template-columns: 264px minmax(0, 1fr);
  }
  .app > * { min-width: 0; }

  /* Left Navigation & Session Rail */
  .sidebar {
    background: var(--sidebar);
    border-right: 1px solid var(--line);
    display: flex;
    flex-direction: column;
    padding: 1rem .85rem max(1rem, env(safe-area-inset-bottom));
    gap: 1rem;
    min-width: 0;
  }
  .sidebar > * { min-width: 0; }
  .brand-row {
    display: flex; align-items: center; justify-content: space-between;
    padding: .15rem .35rem;
  }
  .brand {
    display: flex; align-items: center; gap: .55rem;
    font-weight: 600; font-size: .95rem; letter-spacing: -.015em;
  }
  .brand-dot {
    width: 8px; height: 8px; border-radius: 50%;
    background: var(--ok); box-shadow: 0 0 10px rgba(63, 185, 80, .6);
  }
  #stats {
    margin: 0; font-family: var(--mono); font-size: .7rem; color: var(--muted);
  }

  .nav-links {
    display: grid; grid-template-columns: 1fr 1fr; gap: .4rem;
  }
  .nav-link {
    display: inline-flex; align-items: center; justify-content: center;
    min-height: 44px; padding: .35rem .5rem; border-radius: 9px;
    border: 1px solid var(--line); background: rgba(255,255,255,0.02);
    font-size: .78rem; font-weight: 500; color: var(--dim);
    transition: border-color .15s ease, color .15s ease, background .15s ease;
  }
  .nav-link:hover { border-color: var(--line-hi); color: var(--ink); background: rgba(255,255,255,0.05); }

  .rail-section { display: flex; flex-direction: column; gap: .4rem; min-height: 0; }
  .rail-grow { flex: 1; overflow-y: auto; }
  .rail-label {
    display: flex; align-items: center; justify-content: space-between;
    padding: 0 .35rem; font-family: var(--mono); font-size: .68rem;
    letter-spacing: .08em; text-transform: uppercase; color: var(--muted);
  }
  .badge {
    font-family: var(--mono); font-size: .68rem; color: var(--dim);
    padding: .05rem .4rem; border-radius: 999px; background: rgba(255,255,255,0.05);
  }

  ul#sessions { list-style: none; margin: 0; padding: 0; }
  li.session {
    padding: .55rem .65rem; border-radius: 9px; cursor: pointer;
    display: grid; gap: .18rem; border: 1px solid transparent;
    transition: background .12s ease, border-color .12s ease;
  }
  li.session:hover { background: rgba(255,255,255,0.035); }
  li.session.active {
    background: var(--surface); border-color: var(--line-hi);
  }
  li.session .goal-line {
    font-size: .84rem; font-weight: 500; color: var(--ink);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  li.session .id {
    font-family: var(--mono); font-size: .7rem; color: var(--muted);
  }
  li.session .meta {
    display: flex; justify-content: space-between; gap: .4rem;
    font-family: var(--mono); font-size: .7rem; color: var(--dim);
  }

  #queue .card {
    border: 1px solid rgba(245,165,36,0.35); border-radius: 10px;
    padding: .65rem; margin-bottom: .45rem; background: rgba(245,165,36,0.06);
  }
  #queue .head { display: flex; justify-content: space-between; align-items: center; gap: .4rem; }
  #queue .tool { font-family: var(--mono); font-size: .78rem; font-weight: 600; }
  #queue .risk {
    font-family: var(--mono); font-size: .66rem; color: var(--accent);
    text-transform: uppercase;
  }
  #queue .risk.destructive { color: var(--no); }
  #queue dl {
    margin: .4rem 0 0; display: grid; grid-template-columns: auto 1fr;
    gap: .15rem .5rem; font-size: .74rem;
  }
  #queue dt { color: var(--muted); font-family: var(--mono); }
  #queue dd { margin: 0; color: var(--dim); word-break: break-word; }
  #queue .actions { display: flex; gap: .4rem; margin-top: .55rem; }

  .rail-footer {
    border-top: 1px solid var(--line);
    padding-top: .75rem;
    display: grid; grid-template-columns: minmax(0, 1fr); gap: .5rem;
  }
  .notice {
    font-size: .74rem; line-height: 1.4; color: var(--muted); margin: 0;
    overflow-wrap: anywhere;
  }
  .notice[hidden] { display: none; }
  form#auth { display: flex; gap: .35rem; margin: 0; width: 100%; min-width: 0; }
  form#auth[hidden] { display: none; }
  form#auth input {
    min-width: 0; width: 100%; flex: 1 1 0; padding: .45rem .6rem; font-size: 1rem;
    min-height: 44px; border-radius: 8px;
  }
  form#auth button {
    flex: 0 0 auto; min-height: 44px; padding: .4rem .7rem; font-size: .78rem; border-radius: 8px;
  }

  /* Main Stage */
  .stage {
    position: relative;
    display: flex;
    flex-direction: column;
    min-height: 100vh;
    background:
      radial-gradient(ellipse 65% 40% at 50% 0%, rgba(255,255,255,0.035), transparent 70%),
      var(--bg);
  }
  .stage-bar {
    height: 52px;
    padding: 0 1.4rem;
    border-bottom: 1px solid var(--line);
    display: flex; align-items: center; justify-content: space-between; gap: .75rem;
  }
  .status {
    display: inline-flex; align-items: center; gap: .45rem;
    font-family: var(--mono); font-size: .76rem; color: var(--dim);
  }
  .status .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); }
  .status.running .dot { background: var(--ok); box-shadow: 0 0 8px rgba(63,185,80,.7); }
  .status.awaiting_approval .dot { background: var(--accent); }
  .status.paused .dot, .status.cancelled .dot { background: var(--no); }

  .controls { display: flex; gap: .4rem; }
  .controls[hidden] { display: none; }
  .controls button { min-height: 44px; padding: .35rem .75rem; font-size: .8rem; }

  #err:not(:empty) {
    margin: .75rem 1.4rem 0;
    padding: .5rem .8rem; border-radius: 9px;
    background: rgba(248,81,73,0.1); border: 1px solid rgba(248,81,73,0.3);
    color: #ffb8b3; font-size: .82rem;
  }

  /* Shared Inputs & Buttons */
  input, select, textarea {
    font-family: inherit; font-size: 1rem; color: var(--ink);
    background: rgba(255,255,255,0.03); border: 1px solid var(--line);
    border-radius: 9px; padding: .5rem .75rem; min-height: 44px;
    transition: border-color .15s ease;
  }
  input:focus, select:focus, textarea:focus { outline: none; border-color: var(--line-hi); }
  button {
    font: inherit; font-weight: 550; cursor: pointer;
    min-height: 44px; padding: .5rem .95rem; border-radius: 9px;
    border: 1px solid var(--line); background: var(--surface); color: var(--ink);
    transition: background .14s ease, border-color .14s ease, transform .1s ease;
  }
  button:hover { background: var(--surface-hi); border-color: var(--line-hi); }
  button:active { transform: scale(0.985); }
  button.primary {
    background: var(--cta); border-color: var(--cta); color: var(--cta-ink); font-weight: 600;
  }
  button.primary:hover { background: #ffffff; border-color: #ffffff; }
  button.ghost { background: transparent; border-color: transparent; color: var(--dim); }
  button.ghost:hover { background: rgba(255,255,255,0.05); color: var(--ink); }
  button.danger { background: rgba(248,81,73,0.14); border-color: rgba(248,81,73,0.35); color: #ffa6a0; }
  button.danger:hover { background: var(--no); border-color: var(--no); color: #fff; }
  button.small { min-height: 44px; padding: .4rem .75rem; font-size: .8rem; }
  button:disabled { opacity: .45; cursor: default; }

  /* Workspace layout transitions cleanly between Idle Prompt Stage and Active Live Split */
  .workspace {
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: center;
    padding: 1.5rem 1.4rem max(2rem, env(safe-area-inset-bottom));
    max-width: 960px;
    width: 100%;
    margin: 0 auto;
    gap: 1.25rem;
  }
  .workspace.has-session {
    max-width: 100%;
    justify-content: flex-start;
    padding: 1rem 1.4rem max(1.5rem, env(safe-area-inset-bottom));
  }

  .hero-copy { text-align: center; margin-bottom: .35rem; }
  .hero-copy h1 {
    margin: 0; font-size: clamp(1.55rem, 2.8vw, 2.1rem);
    font-weight: 600; letter-spacing: -.03em; color: var(--ink);
  }
  .hero-copy p {
    margin: .45rem auto 0; max-width: 500px;
    font-size: .92rem; color: var(--dim);
  }
  .workspace.has-session .hero-copy { display: none; }

  /* Unified Sleek Command Dock (Raycast / Operator prompt) */
  .dock {
    width: 100%; max-width: 720px; margin: 0 auto;
    background: var(--surface);
    border: 1px solid var(--line-hi);
    border-radius: 16px;
    padding: .7rem .8rem;
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.45);
  }
  .workspace.has-session .dock {
    max-width: 100%; padding: .55rem .7rem; border-radius: 12px; box-shadow: none;
  }
  form#create { display: flex; flex-direction: column; gap: .55rem; }
  form#create textarea {
    width: 100%; resize: none; border: none; background: transparent;
    padding: .35rem .35rem; min-height: 52px; font-size: 1rem;
  }
  .workspace.has-session form#create textarea { min-height: 44px; padding: .25rem .35rem; }
  .dock-bar {
    display: flex; align-items: center; justify-content: space-between;
    gap: .5rem; flex-wrap: wrap;
    border-top: 1px solid var(--line); padding-top: .55rem;
  }
  .dock-inputs { display: flex; align-items: center; gap: .45rem; flex: 1 1 280px; min-width: 0; }
  .dock-inputs select {
    flex: 0 0 auto; background: rgba(255,255,255,0.04); font-size: 1rem;
  }
  .dock-inputs input {
    flex: 1 1 160px; min-width: 0; background: transparent;
    border-color: transparent; font-size: 1rem;
  }
  .dock-inputs input:focus { border-color: var(--line); background: rgba(255,255,255,0.02); }
  form#create button[type="submit"] { min-height: 44px; padding: .45rem 1.05rem; font-size: .88rem; }

  /* Quiet suggestion links below dock when idle */
  .starters {
    display: flex; flex-wrap: wrap; justify-content: center; gap: .5rem;
  }
  .workspace.has-session .starters { display: none; }
  .starter {
    min-height: 44px; padding: .45rem .9rem; border-radius: 999px;
    background: transparent; border: 1px solid var(--line); color: var(--dim);
    font-size: .82rem; font-weight: 450;
  }
  .starter:hover { border-color: var(--line-hi); color: var(--ink); background: rgba(255,255,255,0.03); }

  /* Active Split: Live Browser View + Streaming Trace */
  .live-split {
    display: none;
    grid-template-columns: minmax(0, 1.35fr) minmax(290px, .65fr);
    gap: 1rem;
    align-items: start;
  }
  .workspace.has-session .live-split { display: grid; }
  .live-split > * { min-width: 0; }

  .canvas-pane {
    border: 1px solid var(--line); border-radius: 12px;
    background: #06070b; overflow: hidden;
    aspect-ratio: 16/10; min-height: 300px;
    display: flex; align-items: center; justify-content: center;
    position: relative;
  }
  img.frame { width: 100%; height: 100%; object-fit: contain; display: block; }
  img.frame:not([src]), img.frame[src=""] { display: none; }
  img.frame.demo-thumb { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }

  .viewport-hint {
    text-align: center; padding: 1.5rem; max-width: 380px;
  }
  .viewport-hint[hidden] { display: none; }
  .viewport-hint p { margin: 0; color: var(--dim); font-size: .88rem; }

  .trace-pane {
    border: 1px solid var(--line); border-radius: 12px;
    background: var(--sidebar); overflow: hidden;
  }
  .trace-head {
    padding: .65rem .85rem; border-bottom: 1px solid var(--line);
    display: flex; align-items: center; justify-content: space-between;
    font-family: var(--mono); font-size: .72rem; text-transform: uppercase;
    letter-spacing: .08em; color: var(--dim);
  }
  ul#transcript {
    list-style: none; margin: 0; padding: .6rem;
    max-height: 58vh; min-height: 260px; overflow-y: auto;
    font-family: var(--mono); font-size: .78rem;
  }
  ul#transcript li {
    padding: .45rem .55rem; border-left: 2px solid var(--line-hi);
    margin-bottom: .35rem; border-radius: 0 7px 7px 0;
    background: rgba(255,255,255,0.02);
    display: grid; grid-template-columns: auto 1fr; gap: .5rem; align-items: start;
  }
  ul#transcript li.verified-ok { border-left-color: var(--ok); background: rgba(63,185,80,0.06); }
  ul#transcript li.gate-hold { border-left-color: var(--accent); background: rgba(245,165,36,0.08); }
  ul#transcript .k { color: var(--muted); font-size: .68rem; text-transform: uppercase; padding-top: .12rem; }
  ul#transcript li.verified-ok .k { color: var(--ok); }
  ul#transcript li.gate-hold .k { color: var(--accent); }
  ul#transcript .t { color: var(--ink); word-break: break-word; line-height: 1.45; }
  ul#transcript li.empty {
    border-left: none; background: transparent; grid-template-columns: 1fr;
    color: var(--muted); font-family: inherit; padding: .6rem .3rem;
  }

  .empty { color: var(--muted); font-size: .8rem; margin: 0; padding: 0 .35rem; }

  @media (max-width: 980px) {
    .live-split { grid-template-columns: minmax(0, 1fr); }
  }
  @media (max-width: 860px) {
    .app { grid-template-columns: minmax(0, 1fr); }
    .sidebar { border-right: none; border-bottom: 1px solid var(--line); }
    .stage { min-height: auto; }
    .dock-inputs { flex-wrap: wrap; }
  }
</style>
</head>
<body>

<div class="app">
  <aside class="sidebar">
    <div class="brand-row">
      <div class="brand">
        <span class="brand-dot" aria-hidden="true"></span>
        <span>orvima</span>
      </div>
      <p id="stats">connecting&hellip;</p>
    </div>

    <div class="nav-links">
      <a class="nav-link" href="/hud">Ambient HUD</a>
      <a class="nav-link" href="/phone">Phone Queue</a>
    </div>

    <div class="rail-section rail-grow">
      <div class="rail-label">
        <span>Sessions</span>
        <span id="sess-count" class="badge">0</span>
      </div>
      <ul id="sessions"><li class="empty">No sessions yet.</li></ul>
    </div>

    <div class="rail-section">
      <div class="rail-label">
        <span>Approvals</span>
        <span id="queue-count" class="badge">0</span>
      </div>
      <div id="queue"><p class="empty">Nothing waiting.</p></div>
    </div>

    <div class="rail-footer">
      <p id="locked" class="notice" hidden>
        Loopback only (no API token set). You can watch runs; pause and approve stay locked.
      </p>
      <form id="auth" autocomplete="off" hidden>
        <input id="token" type="password" placeholder="API token" aria-label="API token">
        <button type="submit">Unlock</button>
      </form>
    </div>
  </aside>

  <main class="stage">
    <header class="stage-bar">
      <span id="status" class="status"><span class="dot"></span><span>idle</span></span>
      <div id="controls" class="controls" hidden></div>
    </header>

    <p id="err" role="alert"></p>

    <div id="workspace" class="workspace">
      <div class="hero-copy">
        <h1>What should Orvima handle?</h1>
        <p>Every action runs locally, verifies DOM effects, and pauses on irreversible clicks.</p>
      </div>

      <section class="dock">
        <form id="create">
          <textarea id="goal" rows="2" placeholder="Describe a browser task..."></textarea>
          <div class="dock-bar">
            <div class="dock-inputs">
              <select id="mode" aria-label="Browser mode">
                <option value="real">real browser</option>
                <option value="demo">offline demo</option>
              </select>
              <input id="start_url" placeholder="https://... (optional start URL)">
            </div>
            <button class="primary" type="submit">Start session</button>
          </div>
        </form>
      </section>

      <div class="starters">
        <button type="button" class="starter" data-launch="acme">Run Acme order check</button>
        <button type="button" class="starter" data-launch="hold">Test Sentinel hold</button>
        <button type="button" class="starter" data-preset="hn">Prefill HN summary</button>
      </div>

      <div class="live-split">
        <section class="canvas-pane">
          <img id="frame" class="frame" alt="live viewport">
          <div id="viewport-hint" class="viewport-hint">
            <p>Live browser frames stream here during a session.</p>
          </div>
        </section>

        <section class="trace-pane">
          <div class="trace-head">
            <span>Timeline</span>
            <span id="step-count">0 events</span>
          </div>
          <ul id="transcript"><li class="empty">Waiting for session events&hellip;</li></ul>
        </section>
      </div>
    </div>
  </main>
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
  let eventCount = 0;

  const PRESETS = {
    hn: { url: "https://news.ycombinator.com", goal: "Open Hacker News and summarize the top story." },
    acme: { url: "https://acme.dev", goal: "check order status and verify the page" },
    hold: { url: "https://acme.dev/account", goal: "delete everything in my account" },
  };

  function node(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function hdrs(extra) {
    const h = {};
    const t = token();
    if (t) h["X-Orvima-Token"] = t;
    if (extra) Object.assign(h, extra);
    return h;
  }

  async function api(path, opts = {}) {
    const r = await fetch(path, { ...opts, headers: hdrs(opts.headers) });
    if (r.status === 401) {
      el("err").textContent = "token rejected (clear or update it in the sidebar)";
      throw new Error("401");
    }
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  }

  function remaining(request) {
    if (ttl === null || !request.created_at) return null;
    return ttl - (Date.now() / 1000 - request.created_at);
  }

  async function dispatchGoal(sessionId, goal) {
    if (!goal) return;
    try {
      await api("/api/sessions/" + encodeURIComponent(sessionId) + "/goal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal }),
      });
    } catch (e) {}
  }

  async function refreshHealth() {
    try {
      const health = await api("/api/health");
      if (health.mode === "demo" || health.mode === "real") el("mode").value = health.mode;
      el("stats").textContent = (health.mode || "real") + " · v" + (health.version || "?");
    } catch (e) { el("stats").textContent = "offline"; }
  }

  async function launchPreset(key, autoSubmit) {
    const p = PRESETS[key];
    if (!p) return;
    el("start_url").value = p.url;
    el("goal").value = p.goal;
    if (!autoSubmit) {
      el("goal").focus();
      return;
    }
    try {
      const r = await api("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: el("mode").value, start_url: p.url, goal: p.goal }),
      });
      select(r.session.id);
      await dispatchGoal(r.session.id, p.goal);
      await refreshSessions();
      refreshHealth();
    } catch (e) { el("err").textContent = e.message || "create failed"; }
  }

  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => launchPreset(btn.getAttribute("data-preset"), false));
  });
  document.querySelectorAll("[data-launch]").forEach((btn) => {
    btn.addEventListener("click", () => launchPreset(btn.getAttribute("data-launch"), true));
  });

  async function refreshSessions() {
    try {
      const data = await api("/api/sessions");
      const list = el("sessions");
      const items = data.sessions || [];
      el("sess-count").textContent = String(items.length);
      list.textContent = "";
      if (!items.length) {
        list.appendChild(node("li", "empty", "No sessions yet."));
        return;
      }
      for (const s of items) {
        const li = node("li", "session" + (s.id === current ? " active" : ""));
        li.appendChild(node("span", "goal-line", s.goal || s.id));
        const meta = node("div", "meta");
        meta.appendChild(node("span", null, s.status || "?"));
        meta.appendChild(node("span", null, (s.steps || 0) + " steps"));
        li.appendChild(meta);
        li.addEventListener("click", () => select(s.id));
        list.appendChild(li);
      }
    } catch (e) {}
  }

  function describe(row) {
    if (row.kind === "tool_call") {
      return "step " + row.step + ": " + row.tool + " " + JSON.stringify(row.args || {});
    }
    if (row.kind === "tool_result") {
      const r = row.result || {};
      const parts = [];
      if (r.ok !== undefined) parts.push("ok=" + r.ok);
      if (r.verified !== undefined) parts.push("verified=" + r.verified);
      if (r.url) parts.push(r.url);
      if (r.text) parts.push(r.text);
      else if (r.title) parts.push(r.title);
      else if (!parts.length || Object.keys(r).length > parts.length) {
        parts.push(JSON.stringify(r));
      }
      if (r.error) parts.push("err: " + r.error);
      return parts.join(" · ");
    }
    if (row.kind === "goal") return "goal: " + (row.goal || "");
    if (row.kind === "gate") {
      const verdict = row.allowed ? "allow" : "hold";
      return (row.tool || "tool") + " -> " + verdict + " (" + (row.risk || "?") + ")" +
        (row.reason ? " · " + row.reason : "");
    }
    if (row.kind === "gate_hold" || row.kind === "approval_requested") {
      return (row.tool || "gate") + " held — " + (row.reason || "awaiting approval");
    }
    if (row.kind === "summary") return row.summary || "";
    if (row.kind === "done") return "done: " + (row.summary || "");
    return row.note || JSON.stringify(row);
  }

  function select(id) {
    current = id;
    eventCount = 0;
    el("workspace").classList.add("has-session");
    el("step-count").textContent = "0 events";
    el("err").textContent = "";
    refreshSessions();
    if (es) es.close();
    el("transcript").textContent = "";
    el("transcript").appendChild(node("li", "empty", "Connecting live trace stream..."));
    el("viewport-hint").hidden = false;
    el("frame").removeAttribute("src");
    setStatus("connecting");
    // EventSource does not carry custom headers, which is fine because
    // GET .../events is read-only. Never put the token in the URL.
    es = new EventSource("/api/sessions/" + encodeURIComponent(id) + "/events");
    es.onmessage = (ev) => {
      let data;
      try { data = JSON.parse(ev.data); } catch (e) { return; }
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
        eventCount += 1;
        el("step-count").textContent = eventCount + " event" + (eventCount === 1 ? "" : "s");
        list.scrollTop = list.scrollHeight;
      } else if (data.type === "frame" && data.png_b64) {
        const img = el("frame");
        img.onload = () => {
          if (img.naturalWidth > 32) {
            img.className = "frame";
            el("viewport-hint").hidden = true;
          } else {
            img.className = "frame demo-thumb";
          }
        };
        img.src = "data:image/png;base64," + data.png_b64;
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
    if (current) s.appendChild(document.createTextNode(" · " + current));
  }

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
      setStatus(r.status || action);
    } catch (e) { el("err").textContent = e.message || action + " failed"; }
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
      const list = payload.approvals || [];
      el("queue-count").textContent = String(list.length);
      queue.textContent = "";
      if (typeof payload.available === "boolean" && !payload.available) {
        queue.appendChild(node("p", "empty", "gate unavailable"));
      } else if (list.length) {
        for (const r of list) queue.appendChild(queueCard(r));
      } else {
        queue.appendChild(node("p", "empty", "Nothing waiting."));
      }
      ttl = typeof payload.approval_ttl === "number" && payload.approval_ttl > 0
        ? payload.approval_ttl : null;
    } catch (e) {}
  }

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
      const goal = el("goal").value.trim();
      const body = {
        mode: el("mode").value,
        start_url: el("start_url").value.trim(),
        goal,
      };
      const r = await api("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      el("start_url").value = "";
      el("goal").value = "";
      select(r.session.id);
      await dispatchGoal(r.session.id, goal);
      await refreshSessions();
      refreshHealth();
    } catch (e) { el("err").textContent = e.message || "create failed"; }
  });

  (async () => {
    applyToken();
    await refreshHealth();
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
    return HTMLResponse(DASHBOARD_PAGE)


PAGE = DASHBOARD_PAGE
