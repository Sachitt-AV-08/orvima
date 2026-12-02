"""The local control dashboard: served by `orvima serve` and `orvima mcp --watch`.

3-pane Operator workbench inspired by Linear, Browserbase, and Wispr Flow:
- Top bar with server health/mode badge, compact token bar, and HUD/Phone links
- Left rail: active Sessions list + live Sentinel Approvals queue (above the fold)
- Center stage: Raycast-style goal composer + architectural live browser viewport
- Right inspector: real-time verified step timeline (`#transcript`)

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
    --bg: #07090d;
    --bg-elev: #0c0f16;
    --card: #10141d;
    --card-hi: #151b26;
    --line: rgba(255, 255, 255, 0.08);
    --line-hi: rgba(255, 255, 255, 0.16);
    --ink: #eef2f7;
    --dim: #8b95a7;
    --muted: #5b6577;
    --accent: #F5A524;
    --accent-soft: rgba(245, 165, 36, 0.12);
    --ok: #3fb950;
    --warn: #d29922;
    --no: #f85149;
    --mono: ui-monospace, "Cascadia Code", "JetBrains Mono", Consolas, monospace;
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body {
    margin: 0;
    background:
      radial-gradient(ellipse 75% 45% at 50% -10%, rgba(245,165,36,0.09), transparent 65%),
      var(--bg);
    color: var(--ink);
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
    padding-bottom: max(1.5rem, env(safe-area-inset-bottom));
  }
  a { color: inherit; text-decoration: none; }

  /* Sticky glass top bar */
  .topbar {
    position: sticky; top: 0; z-index: 30;
    background: rgba(7, 9, 13, 0.86);
    backdrop-filter: blur(14px);
    border-bottom: 1px solid var(--line);
  }
  .topbar-inner {
    max-width: 1460px; margin: 0 auto; padding: .6rem 1.25rem;
    display: flex; align-items: center; justify-content: space-between; gap: 1rem;
    flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: .6rem; font-weight: 650; letter-spacing: -.01em; }
  .brand-mark {
    width: 9px; height: 9px; border-radius: 50%; background: var(--accent);
    box-shadow: 0 0 12px rgba(245, 165, 36, 0.8);
  }
  .brand-sub { color: var(--dim); font-weight: 400; }
  .top-right { display: flex; align-items: center; gap: .55rem; flex-wrap: wrap; }
  #stats {
    margin: 0; color: var(--dim); font-size: .78rem; font-family: var(--mono);
    padding: .25rem .6rem; border-radius: 999px;
    border: 1px solid var(--line); background: rgba(255,255,255,0.02);
  }
  .nav-pill {
    display: inline-flex; align-items: center; gap: .35rem;
    padding: .34rem .75rem; border-radius: 8px;
    border: 1px solid var(--line); background: rgba(255,255,255,0.03);
    font-size: .8rem; font-weight: 500; color: var(--dim);
    transition: border-color .15s ease, color .15s ease, background .15s ease;
  }
  .nav-pill:hover { border-color: var(--accent); color: var(--ink); background: var(--accent-soft); }

  .shell { max-width: 1460px; margin: 0 auto; padding: .85rem 1.25rem 0; }

  /* Compact utility strip: loopback status + inline token unlock */
  .access-strip {
    display: flex; align-items: center; justify-content: space-between;
    gap: .75rem; flex-wrap: wrap; margin-bottom: .85rem;
  }
  .access-strip:empty { display: none; }
  .notice {
    flex: 1 1 260px; min-width: 0;
    display: flex; align-items: center; gap: .55rem;
    background: rgba(245, 165, 36, 0.05);
    border: 1px solid rgba(245, 165, 36, 0.2);
    border-left: 3px solid var(--accent);
    padding: .5rem .8rem; border-radius: 10px;
    color: var(--dim); font-size: .82rem; line-height: 1.4;
  }
  .notice[hidden] { display: none; }
  form#auth {
    margin: 0; display: flex; align-items: center; gap: .4rem;
    flex: 0 1 340px; min-width: 0; width: 100%; max-width: 340px;
  }
  form#auth[hidden] { display: none; }
  form#auth input { padding: .48rem .75rem; min-height: 44px; border-radius: 9px; }
  form#auth button { min-height: 44px; padding: .45rem .85rem; font-size: .88rem; white-space: nowrap; }

  #err:not(:empty) {
    color: #ffd0cc; background: rgba(248,81,73,0.1);
    border: 1px solid rgba(248,81,73,0.35);
    padding: .48rem .8rem; border-radius: 10px;
    font-size: .84rem; margin: 0 0 .75rem;
  }

  /* Controls & inputs */
  input, select, textarea {
    padding: .62rem .8rem; font-size: 1rem; border-radius: 10px;
    border: 1px solid var(--line); background: var(--bg); color: var(--ink);
    font-family: inherit; transition: border-color .15s ease, box-shadow .15s ease;
  }
  input:focus, select:focus, textarea:focus {
    outline: none; border-color: rgba(245, 165, 36, 0.55);
    box-shadow: 0 0 0 3px rgba(245, 165, 36, 0.12);
  }
  input, select { flex: 1; min-width: 0; }
  textarea { width: 100%; resize: none; }
  button {
    font: inherit; font-weight: 600; padding: .6rem .95rem; border-radius: 10px;
    border: 1px solid var(--line-hi); background: var(--card-hi); color: var(--ink);
    cursor: pointer; min-height: 44px;
    transition: border-color .15s ease, transform .1s ease, background .15s ease;
  }
  button:hover { border-color: var(--dim); background: #1a2130; }
  button:active { transform: scale(0.985); }
  button.primary {
    background: var(--accent); border-color: var(--accent); color: #141004; font-weight: 650;
  }
  button.primary:hover { background: #ffb538; border-color: #ffb538; }
  button.ghost { background: transparent; border-color: var(--line); }
  button.ghost:hover { border-color: var(--line-hi); background: rgba(255,255,255,0.04); }
  button.danger { background: rgba(248, 81, 73, 0.14); border-color: rgba(248,81,73,0.45); color: #ff9c96; }
  button.danger:hover { background: var(--no); border-color: var(--no); color: #fff; }
  button.small { min-height: 44px; padding: .42rem .82rem; font-size: .86rem; }
  button:disabled { opacity: .5; cursor: default; }

  /* 3-pane Operator workbench */
  .layout {
    display: grid;
    grid-template-columns: 265px minmax(0, 1fr) 320px;
    gap: .95rem;
    align-items: start;
  }
  .layout > *, .panel, .composer, .browser-bezel { min-width: 0; }
  @media (max-width: 1240px) {
    .layout { grid-template-columns: 220px minmax(0, 1fr) 265px; gap: .75rem; }
  }
  @media (max-width: 860px) {
    .layout { grid-template-columns: minmax(0, 1fr); }
    .inspector-col { grid-column: auto; }
  }

  .panel {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: .9rem;
    margin-bottom: .95rem;
  }
  .panel-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: .5rem; margin-bottom: .65rem;
  }
  h2 {
    font-size: .72rem; text-transform: uppercase; letter-spacing: .09em;
    color: var(--dim); margin: 0; font-weight: 700; font-family: var(--mono);
  }
  .count-pill {
    font-family: var(--mono); font-size: .7rem; color: var(--dim);
    padding: .1rem .45rem; border-radius: 999px;
    border: 1px solid var(--line); background: rgba(255,255,255,0.03);
  }

  /* Sessions & Approvals in Left Rail */
  ul#sessions { list-style: none; margin: 0; padding: 0; max-height: 36vh; overflow-y: auto; }
  li.session {
    position: relative;
    padding: .6rem .72rem; border: 1px solid var(--line); border-radius: 10px;
    margin-bottom: .45rem; cursor: pointer; display: grid; gap: .2rem;
    background: var(--bg-elev); transition: border-color .15s ease, background .15s ease;
  }
  li.session:hover { border-color: var(--line-hi); background: var(--card-hi); }
  li.session.active {
    border-color: rgba(245, 165, 36, 0.55);
    background: linear-gradient(90deg, rgba(245,165,36,0.12), rgba(16,20,29,0.9));
  }
  li.session .id { font-family: var(--mono); font-size: .74rem; color: var(--muted); }
  li.session .goal-line {
    font-size: .86rem; font-weight: 600; color: var(--ink);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  li.session .meta {
    font-size: .76rem; display: flex; justify-content: space-between;
    gap: .5rem; color: var(--dim); font-family: var(--mono);
  }

  /* Center Composer Card (Raycast / Operator prompt bar) */
  .composer {
    background: linear-gradient(180deg, rgba(255,255,255,0.03), rgba(16,20,29,0.95));
    border: 1px solid var(--line-hi);
    border-radius: 14px;
    padding: .85rem .95rem;
    margin-bottom: .95rem;
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35);
  }
  .composer-top {
    display: flex; align-items: center; justify-content: space-between;
    gap: .6rem; flex-wrap: wrap; margin-bottom: .6rem;
  }
  .presets { display: flex; flex-wrap: wrap; gap: .38rem; }
  .preset {
    font-size: .8rem; padding: .35rem .72rem; border-radius: 999px;
    border: 1px solid var(--line); background: rgba(255,255,255,0.025); color: var(--dim);
    min-height: 44px; font-weight: 500;
  }
  .preset:hover { border-color: var(--accent); color: var(--accent); background: var(--accent-soft); }
  form#create { display: grid; gap: .55rem; }
  .create-row {
    display: grid; grid-template-columns: 150px minmax(110px, 1fr) auto;
    gap: .5rem; align-items: center;
  }
  @media (max-width: 1120px) {
    .create-row { grid-template-columns: 145px minmax(0, 1fr); }
    .create-row button { grid-column: 1 / -1; }
  }
  @media (max-width: 680px) {
    .create-row { grid-template-columns: 1fr; }
    .create-row button { grid-column: auto; }
  }
  form#create textarea {
    min-height: 52px; max-height: 110px;
    background: rgba(7, 9, 13, 0.75);
  }

  /* Architectural Browser Bezel */
  .browser-bezel {
    background: var(--card); border: 1px solid var(--line-hi); border-radius: 14px;
    overflow: hidden; box-shadow: 0 24px 60px rgba(0,0,0,0.45);
  }
  .browser-bar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: .6rem; padding: .55rem .85rem; background: var(--bg-elev);
    border-bottom: 1px solid var(--line);
  }
  .chrome-left { display: flex; align-items: center; gap: .6rem; flex-wrap: wrap; min-width: 0; }
  .dots { display: inline-flex; gap: 5px; }
  .dots span { width: 9px; height: 9px; border-radius: 50%; }
  .dots span:nth-child(1) { background: #f85149; }
  .dots span:nth-child(2) { background: #F5A524; }
  .dots span:nth-child(3) { background: #3fb950; }
  .status {
    font-size: .78rem; color: var(--dim); display: inline-flex; align-items: center;
    gap: .4rem; font-family: var(--mono);
    padding: .2rem .55rem; border-radius: 999px;
    border: 1px solid var(--line); background: rgba(255,255,255,0.02);
  }
  .status .dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--muted); }
  .status.running { color: var(--ink); border-color: rgba(63,185,80,0.35); background: rgba(63,185,80,0.08); }
  .status.running .dot { background: var(--ok); box-shadow: 0 0 8px rgba(63,185,80,.8); }
  .status.awaiting_approval {
    color: var(--accent); border-color: rgba(245,165,36,0.4); background: var(--accent-soft);
  }
  .status.awaiting_approval .dot { background: var(--warn); }
  .status.paused .dot, .status.cancelled .dot { background: var(--no); }
  .controls { display: flex; gap: .4rem; flex-wrap: wrap; }
  .controls button { min-height: 44px; padding: .4rem .78rem; font-size: .84rem; }

  .viewport-wrap {
    position: relative;
    background:
      radial-gradient(circle at 50% 42%, rgba(245,165,36,0.08), transparent 55%),
      radial-gradient(rgba(255,255,255,0.07) 1px, transparent 1px) 0 0 / 20px 20px,
      #06080c;
    aspect-ratio: 16/10;
    min-height: 290px;
    display: flex; align-items: center; justify-content: center;
    overflow: hidden;
  }
  img.frame { width: 100%; height: 100%; object-fit: contain; display: block; background: #05070a; }
  img.frame:not([src]), img.frame[src=""] { display: none; }
  img.frame.demo-thumb { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }

  .viewport-hint {
    width: calc(100% - 1.5rem); max-width: 470px; margin: .75rem;
    text-align: center; padding: 1.35rem 1.15rem;
    background: rgba(12, 15, 22, 0.88);
    border: 1px solid var(--line-hi);
    border-radius: 14px;
    backdrop-filter: blur(10px);
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.5);
  }
  .viewport-hint[hidden] { display: none; }
  .hint-kicker {
    display: inline-flex; align-items: center; gap: .4rem;
    font-family: var(--mono); font-size: .7rem; letter-spacing: .08em;
    text-transform: uppercase; color: var(--accent);
    padding: .18rem .55rem; border-radius: 999px;
    border: 1px solid rgba(245,165,36,0.3); background: var(--accent-soft);
    margin-bottom: .6rem;
  }
  .hint-title { margin: 0 0 .35rem; font-size: 1rem; font-weight: 600; color: var(--ink); }
  .hint-sub { margin: 0 0 .9rem; font-size: .84rem; color: var(--dim); line-height: 1.45; }
  .hint-pills {
    display: flex; flex-wrap: wrap; justify-content: center; gap: .4rem; margin-bottom: .9rem;
  }
  .hint-pill {
    font-family: var(--mono); font-size: .7rem; color: var(--dim);
    padding: .2rem .5rem; border-radius: 6px;
    border: 1px solid var(--line); background: rgba(255,255,255,0.025);
  }
  .hint-actions { display: flex; justify-content: center; gap: .5rem; flex-wrap: wrap; }
  .hint-actions button { min-height: 44px; padding: .45rem .9rem; font-size: .85rem; }

  /* Right Inspector Timeline */
  .inspector-panel { margin-bottom: 0; }
  ul#transcript {
    list-style: none; margin: 0; padding: 0;
    max-height: calc(100vh - 210px); min-height: 360px; overflow-y: auto;
    font-family: var(--mono); font-size: .78rem;
  }
  ul#transcript li {
    padding: .48rem .6rem; border-left: 2px solid var(--line-hi);
    margin-bottom: .35rem; border-radius: 0 8px 8px 0;
    background: rgba(255,255,255,0.02);
    display: grid; grid-template-columns: auto 1fr; gap: .5rem; align-items: start;
  }
  ul#transcript li.verified-ok {
    border-left-color: var(--ok); background: rgba(63,185,80,0.06);
  }
  ul#transcript li.gate-hold {
    border-left-color: var(--accent); background: rgba(245,165,36,0.08);
  }
  ul#transcript .k {
    color: var(--muted); font-size: .7rem; text-transform: uppercase;
    letter-spacing: .04em; padding-top: .12rem; white-space: nowrap;
  }
  ul#transcript li.verified-ok .k { color: var(--ok); }
  ul#transcript li.gate-hold .k { color: var(--accent); }
  ul#transcript .t { word-break: break-word; color: var(--ink); line-height: 1.45; }
  ul#transcript li.empty {
    border-left: none; background: transparent; grid-template-columns: 1fr;
    color: var(--dim); font-family: inherit; padding: .8rem .2rem;
  }

  /* Sentinel Approvals Queue */
  #queue .card {
    border: 1px solid rgba(245, 165, 36, 0.35); border-radius: 10px;
    padding: .75rem; margin-bottom: .6rem; background: var(--bg-elev);
  }
  #queue .head { display: flex; justify-content: space-between; align-items: center; gap: .5rem; }
  #queue .tool { font-family: var(--mono); font-weight: 600; font-size: .84rem; }
  #queue .risk {
    font-family: var(--mono); font-size: .7rem; padding: .14rem .48rem;
    border-radius: 999px; background: var(--accent-soft); color: var(--accent);
    text-transform: uppercase; letter-spacing: .05em;
  }
  #queue .risk.destructive { background: rgba(248,81,73,0.16); color: var(--no); }
  #queue dl {
    margin: .5rem 0 0; display: grid; grid-template-columns: auto 1fr;
    gap: .2rem .65rem; font-size: .78rem;
  }
  #queue dt { color: var(--muted); font-family: var(--mono); }
  #queue dd { margin: 0; word-break: break-word; color: var(--dim); }
  #queue dd.quote { font-family: var(--mono); color: var(--ink); }
  #queue .actions { display: flex; gap: .45rem; margin-top: .7rem; }
  .empty { color: var(--dim); font-size: .82rem; margin: 0; }
</style>
</head>
<body>

<header class="topbar">
  <div class="topbar-inner">
    <div class="brand">
      <span class="brand-mark" aria-hidden="true"></span>
      <span>orvima <span class="brand-sub">&middot; operator</span></span>
    </div>
    <div class="top-right">
      <p id="stats">connecting&hellip;</p>
      <a class="nav-pill" href="/hud">Ambient HUD</a>
      <a class="nav-pill" href="/phone">Phone Queue</a>
    </div>
  </div>
</header>

<div class="shell">
  <div class="access-strip">
    <div id="locked" class="notice" hidden>
      This server has no API token, so it is on loopback only. You can watch,
      but nothing here can pause, cancel or approve &mdash; which is the correct
      state for a machine-reachable port.
    </div>
    <form id="auth" autocomplete="off" hidden>
      <input id="token" type="password" placeholder="API token" aria-label="API token">
      <button type="submit">Unlock</button>
    </form>
  </div>
  <p id="err" role="alert"></p>

  <div class="layout">
    <!-- Left Rail: Sessions & Approvals -->
    <aside>
      <section class="panel">
        <div class="panel-head">
          <h2>Sessions</h2>
          <span id="sess-count" class="count-pill">0</span>
        </div>
        <ul id="sessions"><li class="empty">No active sessions yet.</li></ul>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>Sentinel Approvals</h2>
          <span id="queue-count" class="count-pill">0</span>
        </div>
        <div id="queue"><p class="empty">Nothing waiting &mdash; safe actions run, risky clicks pause here.</p></div>
      </section>
    </aside>

    <!-- Center Stage: Command Composer + Live Browser Canvas -->
    <main>
      <section class="composer">
        <div class="composer-top">
          <h2>Operator Command</h2>
          <div class="presets">
            <button type="button" class="preset" data-preset="hn">Top HN story</button>
            <button type="button" class="preset" data-preset="acme">Acme order check</button>
            <button type="button" class="preset" data-preset="hold">Test Sentinel hold</button>
          </div>
        </div>
        <form id="create">
          <textarea id="goal" rows="2" placeholder="Tell Orvima what to do in your browser..."></textarea>
          <div class="create-row">
            <select id="mode" aria-label="Browser mode">
              <option value="real">real browser</option>
              <option value="demo">offline demo</option>
            </select>
            <input id="start_url" placeholder="start url (optional, e.g. https://news.ycombinator.com)">
            <button class="primary" type="submit">Start session</button>
          </div>
        </form>
      </section>

      <section class="browser-bezel">
        <div class="browser-bar">
          <div class="chrome-left">
            <span class="dots" aria-hidden="true"><span></span><span></span><span></span></span>
            <span id="status" class="status"><span class="dot"></span><span>idle</span></span>
          </div>
          <div id="controls" class="controls" hidden></div>
        </div>
        <div class="viewport-wrap">
          <img id="frame" class="frame" alt="live viewport">
          <div id="viewport-hint" class="viewport-hint">
            <div class="hint-kicker">Fail-Closed Browser Runtime</div>
            <p class="hint-title">Ready to drive &amp; verify live pages</p>
            <p class="hint-sub">
              Every browser action crosses SentinelGate before dispatch and streams real screenshots here.
            </p>
            <div class="hint-pills">
              <span class="hint-pill">Single-Tab CDP</span>
              <span class="hint-pill">SentinelGate Sudo</span>
              <span class="hint-pill">SHA-256 Trace</span>
            </div>
            <div class="hint-actions">
              <button type="button" class="primary" data-launch="acme">Run demo session</button>
              <button type="button" class="ghost" data-launch="hold">Preview Sentinel hold</button>
            </div>
          </div>
        </div>
      </section>
    </main>

    <!-- Right Inspector: Live Timeline -->
    <aside class="inspector-col">
      <section class="panel inspector-panel">
        <div class="panel-head">
          <h2>Live Timeline</h2>
          <span id="step-count" class="count-pill">0 events</span>
        </div>
        <ul id="transcript"><li class="empty">Select or launch a session to inspect every verified step.</li></ul>
      </section>
    </aside>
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
      el("err").textContent = "token rejected (clear or update it above)";
      throw new Error("401");
    }
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  }

  function fmtLeft(seconds) {
    if (seconds <= 0) return "expired";
    if (seconds < 60) return Math.ceil(seconds) + "s";
    return Math.ceil(seconds / 60) + "m";
  }

  function remaining(request) {
    if (ttl === null || !request.created_at) return null;
    return ttl - (Date.now() / 1000 - request.created_at);
  }

  // ----------------------------------------------------------------- presets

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
      el("stats").textContent = "orvima " + (health.version || "?") + " · " +
        (health.mode || "real") + " · " + (health.sessions || 0) + " session(s)";
    } catch (e) { el("stats").textContent = "server not reachable"; }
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

  // ---------------------------------------------------------------- sessions

  async function refreshSessions() {
    try {
      const data = await api("/api/sessions");
      const list = el("sessions");
      const items = data.sessions || [];
      el("sess-count").textContent = String(items.length);
      list.textContent = "";
      if (!items.length) {
        list.appendChild(node("li", "empty", "No active sessions yet."));
        return;
      }
      for (const s of items) {
        const li = node("li", "session" + (s.id === current ? " active" : ""));
        li.appendChild(node("span", "id", s.id));
        if (s.goal) li.appendChild(node("span", "goal-line", s.goal));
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
      setStatus(r.status || action);
    } catch (e) { el("err").textContent = e.message || action + " failed"; }
  }

  // ------------------------------------------------------- approval queue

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
        queue.appendChild(node("p", "empty", "gate unavailable - every action needs a human"));
      } else if (list.length) {
        for (const r of list) queue.appendChild(queueCard(r));
      } else {
        queue.appendChild(node("p", "empty", "Nothing waiting — safe actions run, risky clicks pause here."));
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
