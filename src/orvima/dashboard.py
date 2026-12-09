"""Orvima Studio IDE & local control workbench: served at `127.0.0.1:8301`.

Calm IDE workbench shaped by Hallmark, Unslop, and 21st design discipline:
- Full-height edge-to-edge sidebar with IDE views (Operator, Errands, Sentinel,
  Traces, Runtime), live Sessions, Approvals queue, and loopback token bar
- Calm hero prompt stage when idle, switching to live viewport + trace split
- Built-in Errands Studio, Sentinel Gate dry-run Lab, Hash-Chained Trace
  Inspector, and Bhaasm/Ollama Brain status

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
<meta name="description" content="Orvima local browser IDE: operator console, Errands, Sentinel, and traces.">
<link rel="manifest" href="/manifest.webmanifest">
<title>orvima &middot; control</title>
<style>
/* Hallmark · v2.0.0 · genre: modern-minimal · scope: app · Orvima Studio IDE */
/* Critique: All tokens lifted to :root, sentence-case navigation, zero glow clutter */
  :root {
    --bg: #090a0f;
    --sidebar: #0d0f16;
    --surface: #131620;
    --surface-hi: #191d2a;
    --surface-tint: rgba(242, 244, 248, 0.03);
    --surface-tint-hi: rgba(242, 244, 248, 0.06);
    --canvas-bg: #06070b;
    --stage-glow: rgba(242, 244, 248, 0.03);
    --line: rgba(242, 244, 248, 0.08);
    --line-hi: rgba(242, 244, 248, 0.16);
    --ink: #f2f4f8;
    --dim: #9aa3b4;
    --muted: #6c768a;
    --cta: #eef0f6;
    --cta-hover: #f7f8fb;
    --cta-ink: #090a0f;
    --disabled-bg: #171a24;
    --disabled-ink: #8d97ab;
    --accent: #f5a524;
    --accent-soft: rgba(245, 165, 36, 0.08);
    --accent-border: rgba(245, 165, 36, 0.34);
    --ok: #3fb950;
    --ok-soft: rgba(63, 185, 80, 0.08);
    --no: #f85149;
    --no-soft: rgba(248, 81, 73, 0.14);
    --no-border: rgba(248, 81, 73, 0.4);
    --no-ink: #ffb8b3;
    --no-hover: #b82c25;
    --no-hover-ink: #f7f2f2;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
    --mono: ui-monospace, "Cascadia Code", Consolas, monospace;
    --ease-spring: cubic-bezier(0.22, 1, 0.36, 1);
    --ease-snap: cubic-bezier(0.2, 0.8, 0.2, 1);
    --shadow-dock: 0 12px 32px rgba(4, 6, 12, 0.42);
    --shadow-card: 0 6px 20px rgba(4, 6, 12, 0.28);
  }
  * { box-sizing: border-box; }
  html, body {
    height: 100%; margin: 0; overflow-x: clip;
    background: var(--bg); color: var(--ink);
    font: 16px/1.5 var(--sans);
    -webkit-font-smoothing: antialiased;
  }
  a { color: inherit; text-decoration: none; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  .app { min-height: 100vh; display: grid; grid-template-columns: 264px minmax(0, 1fr); }
  .app > * { min-width: 0; }

  /* Sidebar */
  .sidebar {
    background: var(--sidebar); border-right: 1px solid var(--line);
    display: flex; flex-direction: column;
    padding: 1rem .85rem max(1rem, env(safe-area-inset-bottom));
    gap: .85rem; min-width: 0;
  }
  .sidebar > * { min-width: 0; }
  .brand-row { display: flex; align-items: center; justify-content: space-between; padding: .15rem .35rem; }
  .brand {
    display: flex; align-items: center; gap: .55rem; font-weight: 600; font-size: .95rem;
    letter-spacing: -.015em;
  }
  .brand-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
  #stats {
    margin: 0; font-size: .75rem; color: var(--dim);
    font-variant-numeric: tabular-nums;
  }

  /* IDE View Tabs */
  .ide-nav { position: relative; display: grid; gap: .25rem; }
  .ide-nav-pill {
    position: absolute; left: 0; right: 0; top: 0; height: 44px;
    border-radius: 9px; background: var(--surface); border: 1px solid var(--line-hi);
    pointer-events: none; z-index: 0; transform-origin: top center;
    transform: translateY(var(--pill-y, 0px)) scaleY(var(--pill-sy, 1));
    transition: transform .26s var(--ease-spring), opacity .18s ease;
  }
  .ide-tab {
    position: relative; z-index: 1;
    display: flex; align-items: center; justify-content: space-between;
    width: 100%; min-height: 44px; padding: .45rem .65rem; border-radius: 9px;
    border: 1px solid transparent; background: transparent; color: var(--dim);
    font-size: .86rem; font-weight: 500; text-align: left; white-space: nowrap;
    transition: background-color .16s ease, border-color .16s ease, color .16s ease, transform .18s var(--ease-spring);
  }
  .ide-tab:hover { background: var(--surface-tint); color: var(--ink); transform: translateX(2px); }
  .ide-tab.active { background: transparent; border-color: transparent; color: var(--ink); }
  .ide-tab-tag {
    font-size: .74rem; color: var(--muted);
    transition: color .18s ease, transform .18s var(--ease-spring);
  }
  .ide-tab.active .ide-tab-tag { color: var(--ink); }

  .nav-links { display: grid; grid-template-columns: 1fr 1fr; gap: .4rem; }
  .nav-link {
    display: inline-flex; align-items: center; justify-content: center;
    min-height: 44px; padding: .35rem .5rem; border-radius: 9px;
    border: 1px solid var(--line); background: var(--surface-tint);
    font-size: .78rem; font-weight: 500; color: var(--dim);
    transition: border-color .14s ease, color .14s ease, background-color .14s ease;
  }
  .nav-link:hover { border-color: var(--line-hi); color: var(--ink); background: var(--surface-tint-hi); }

  .rail-section { display: flex; flex-direction: column; gap: .38rem; min-height: 0; }
  .rail-grow { flex: 1; overflow-y: auto; }
  .rail-label {
    display: flex; align-items: center; justify-content: space-between;
    padding: 0 .35rem; font-size: .76rem; font-weight: 600; color: var(--dim);
  }
  .badge {
    font-size: .72rem; color: var(--dim); font-variant-numeric: tabular-nums;
    padding: .08rem .45rem; border-radius: 999px; background: var(--surface-tint-hi);
  }

  ul#sessions { list-style: none; margin: 0; padding: 0; }
  li.session {
    padding: .52rem .62rem; border-radius: 9px; cursor: pointer;
    display: grid; gap: .16rem; border: 1px solid transparent;
    transition: background-color .16s ease, border-color .16s ease, transform .18s var(--ease-spring);
    animation: itemRise .24s var(--ease-spring) both;
    animation-delay: calc(var(--i, 0) * 22ms);
  }
  li.session:hover { background: var(--surface-tint); transform: translateX(2px); }
  li.session.active { background: var(--surface); border-color: var(--line-hi); }
  li.session .goal-line {
    font-size: .84rem; font-weight: 500; color: var(--ink);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  li.session .id { font-family: var(--mono); font-size: .7rem; color: var(--muted); }
  li.session .meta {
    display: flex; justify-content: space-between; gap: .4rem;
    font-family: var(--mono); font-size: .7rem; color: var(--dim);
  }

  #queue .card {
    border: 1px solid var(--accent-border); border-radius: 10px;
    padding: .65rem; margin-bottom: .45rem; background: var(--accent-soft);
    animation: itemRise .26s var(--ease-spring) both;
    transition: border-color .18s ease, transform .18s var(--ease-spring);
  }
  #queue .card:hover { transform: translateY(-1px); border-color: var(--accent); }
  #queue .head { display: flex; justify-content: space-between; align-items: center; gap: .4rem; }
  #queue .tool { font-family: var(--mono); font-size: .78rem; font-weight: 600; }
  #queue .risk { font-size: .72rem; color: var(--accent); font-weight: 600; }
  #queue .risk.destructive { color: var(--no); }
  #queue dl { margin: .4rem 0 0; display: grid; grid-template-columns: auto 1fr; gap: .15rem .5rem; font-size: .74rem; }
  #queue dt { color: var(--muted); font-family: var(--mono); }
  #queue dd { margin: 0; color: var(--dim); word-break: break-word; }
  #queue .actions { display: flex; gap: .4rem; margin-top: .55rem; }

  .rail-footer {
    border-top: 1px solid var(--line); padding-top: .75rem;
    display: grid; grid-template-columns: minmax(0, 1fr); gap: .5rem;
  }
  .notice { font-size: .74rem; line-height: 1.4; color: var(--dim); margin: 0; overflow-wrap: anywhere; }
  .notice[hidden] { display: none; }
  form#auth { display: flex; gap: .35rem; margin: 0; width: 100%; min-width: 0; }
  form#auth[hidden] { display: none; }
  form#auth input {
    min-width: 0; width: 100%; flex: 1 1 0; padding: .45rem .6rem; font-size: 1rem;
    min-height: 44px; border-radius: 8px;
  }
  form#auth button { flex: 0 0 auto; min-height: 44px; padding: .4rem .7rem; font-size: .78rem; border-radius: 8px; }

  /* Stage */
  .stage {
    position: relative; display: flex; flex-direction: column; min-height: 100vh;
    background: radial-gradient(ellipse 65% 40% at 50% 0%, var(--stage-glow), transparent 70%), var(--bg);
  }
  .stage-bar {
    min-height: 52px; padding: .4rem 1.4rem; border-bottom: 1px solid var(--line);
    display: flex; align-items: center; justify-content: space-between; gap: .75rem; flex-wrap: wrap;
  }
  .status {
    display: inline-flex; align-items: center; gap: .45rem;
    font-family: var(--mono); font-size: .78rem; color: var(--dim);
    font-variant-numeric: tabular-nums;
  }
  .status .dot {
    width: 7px; height: 7px; border-radius: 50%; background: var(--muted);
    transition: background-color .2s ease, transform .24s var(--ease-spring);
  }
  .status.status-changed .dot { animation: dotPop .32s var(--ease-spring); }
  .status.running .dot { background: var(--ok); }
  .status.awaiting_approval .dot { background: var(--accent); }
  .status.paused .dot, .status.cancelled .dot { background: var(--no); }

  .controls { display: flex; gap: .4rem; }
  .controls[hidden] { display: none; }
  .controls button { min-height: 44px; padding: .35rem .75rem; font-size: .8rem; }

  #err:not(:empty) {
    margin: .75rem 1.4rem 0; padding: .5rem .8rem; border-radius: 9px;
    background: var(--no-soft); border: 1px solid var(--no-border);
    color: var(--no-ink); font-size: .82rem;
  }

  /* Controls & Inputs */
  input, select, textarea {
    font-family: inherit; font-size: 1rem; color: var(--ink);
    background: var(--surface-tint); border: 1px solid var(--line);
    border-radius: 9px; padding: .5rem .75rem; min-height: 44px;
    transition: border-color .14s ease, background-color .14s ease;
  }
  input:focus, select:focus, textarea:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
  button {
    font: inherit; font-weight: 550; cursor: pointer;
    min-height: 44px; padding: .5rem .95rem; border-radius: 9px;
    border: 1px solid var(--line); background: var(--surface); color: var(--ink);
    transition: background-color .14s ease, border-color .14s ease, transform .1s ease;
  }
  button:hover { background: var(--surface-hi); border-color: var(--line-hi); }
  button:active { transform: scale(0.985); }
  button.primary { background: var(--cta); border-color: var(--cta); color: var(--cta-ink); font-weight: 600; }
  button.primary:hover { background: var(--cta-hover); border-color: var(--cta-hover); }
  button.ghost { background: transparent; border-color: transparent; color: var(--dim); }
  button.ghost:hover { background: var(--surface-tint-hi); color: var(--ink); }
  button.danger { background: var(--no-soft); border-color: var(--no-border); color: var(--no-ink); }
  button.danger:hover { background: var(--no-hover); border-color: var(--no-hover); color: var(--no-hover-ink); }
  button.small { min-height: 44px; padding: .4rem .75rem; font-size: .8rem; }
  button:disabled {
    background: var(--disabled-bg); border-color: var(--line);
    color: var(--disabled-ink); cursor: not-allowed;
  }

  /* Views */
  .view-panel { flex: 1; display: flex; flex-direction: column; }
  .view-panel:not([hidden]) { animation: ideViewIn .24s var(--ease-spring) both; }
  .view-panel[hidden] { display: none; }

  .workspace {
    flex: 1; display: flex; flex-direction: column; justify-content: center;
    padding: 1.5rem 1.4rem max(2rem, env(safe-area-inset-bottom));
    max-width: 960px; width: 100%; margin: 0 auto; gap: 1.25rem;
  }
  .workspace.has-session {
    max-width: 100%; justify-content: flex-start;
    padding: 1rem 1.4rem max(1.5rem, env(safe-area-inset-bottom));
  }

  .hero-copy { text-align: center; margin-bottom: .35rem; animation: itemRise .32s var(--ease-spring) both; }
  .hero-copy h1 {
    margin: 0; font-size: clamp(1.55rem, 2.8vw, 2.1rem);
    font-weight: 600; letter-spacing: -.03em; color: var(--ink);
    text-wrap: balance;
  }
  .hero-copy p { margin: .45rem auto 0; max-width: 500px; font-size: .92rem; color: var(--dim); }
  .workspace.has-session .hero-copy { display: none; }

  .dock {
    width: 100%; max-width: 720px; margin: 0 auto;
    background: var(--surface); border: 1px solid var(--line-hi); border-radius: 16px;
    padding: .7rem .8rem;
    transition: border-color .2s ease, transform .22s var(--ease-spring);
  }
  .dock:focus-within { border-color: var(--accent-border); transform: translateY(-1px); }
  .workspace.has-session .dock { max-width: 100%; padding: .55rem .7rem; border-radius: 12px; }
  form#create { display: flex; flex-direction: column; gap: .55rem; }
  form#create textarea {
    width: 100%; resize: none; border: none; background: transparent;
    padding: .35rem .35rem; min-height: 52px; font-size: 1rem;
  }
  .workspace.has-session form#create textarea { min-height: 44px; padding: .25rem .35rem; }
  .dock-bar {
    display: flex; align-items: center; justify-content: space-between; gap: .5rem; flex-wrap: wrap;
    border-top: 1px solid var(--line); padding-top: .55rem;
  }
  .dock-inputs { display: flex; align-items: center; gap: .45rem; flex: 1 1 280px; min-width: 0; }
  .dock-inputs select { flex: 0 0 auto; background: var(--surface-tint); font-size: 1rem; }
  .dock-inputs input {
    flex: 1 1 160px; min-width: 0; background: transparent;
    border-color: transparent; font-size: 1rem;
  }
  .dock-inputs input:focus { background: var(--surface-tint); }
  form#create button[type="submit"] { min-height: 44px; padding: .45rem 1.05rem; font-size: .88rem; }

  .starters { display: flex; flex-wrap: wrap; justify-content: center; gap: .5rem; }
  .workspace.has-session .starters { display: none; }
  .starter {
    min-height: 44px; padding: .45rem .9rem; border-radius: 999px;
    background: transparent; border: 1px solid var(--line); color: var(--dim);
    font-size: .82rem; font-weight: 450;
    transition: border-color .16s ease, color .16s ease, background-color .16s ease, transform .2s var(--ease-spring);
  }
  .starter:hover {
    border-color: var(--line-hi); color: var(--ink);
    background: var(--surface-tint); transform: translateY(-1px);
  }

  .live-split {
    display: none; grid-template-columns: minmax(0, 1.35fr) minmax(290px, .65fr);
    gap: 1rem; align-items: start;
  }
  .workspace.has-session .live-split { display: grid; animation: splitIn .28s var(--ease-spring) both; }
  .live-split > * { min-width: 0; }

  .canvas-pane {
    border: 1px solid var(--line); border-radius: 12px;
    background: var(--canvas-bg); overflow: hidden;
    aspect-ratio: 16/10; min-height: 300px;
    display: flex; align-items: center; justify-content: center; position: relative;
    transition: border-color .22s ease, box-shadow .26s var(--ease-spring);
  }
  img.frame { width: 100%; height: 100%; object-fit: contain; display: block; }
  img.frame.swap { animation: frameSwap .22s var(--ease-snap); }
  img.frame:not([src]), img.frame[src=""] { display: none; }
  img.frame.demo-thumb { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }

  .viewport-hint { text-align: center; padding: 1.5rem; max-width: 380px; }
  .viewport-hint[hidden] { display: none; }
  .viewport-hint p { margin: 0; color: var(--dim); font-size: .88rem; }

  .trace-pane {
    border: 1px solid var(--line); border-radius: 12px; background: var(--sidebar); overflow: hidden;
  }
  .trace-head {
    padding: .65rem .85rem; border-bottom: 1px solid var(--line);
    display: flex; align-items: center; justify-content: space-between;
    font-size: .8rem; font-weight: 600; color: var(--dim);
  }
  ul#transcript {
    list-style: none; margin: 0; padding: .6rem;
    max-height: 58vh; min-height: 260px; overflow-y: auto;
    font-family: var(--mono); font-size: .78rem;
  }
  ul#transcript li {
    padding: .45rem .55rem; border-left: 2px solid var(--line-hi);
    margin-bottom: .35rem; border-radius: 0 7px 7px 0;
    background: var(--surface-tint);
    display: grid; grid-template-columns: auto 1fr; gap: .5rem; align-items: start;
    animation: stepIn .2s var(--ease-spring) both;
  }
  ul#transcript li.verified-ok { border-left-color: var(--ok); background: var(--ok-soft); }
  ul#transcript li.gate-hold { border-left-color: var(--accent); background: var(--accent-soft); }
  ul#transcript .k { color: var(--muted); font-size: .7rem; padding-top: .12rem; }
  ul#transcript li.verified-ok .k { color: var(--ok); }
  ul#transcript li.gate-hold .k { color: var(--accent); }
  ul#transcript .t { color: var(--ink); word-break: break-word; line-height: 1.45; }
  ul#transcript li.empty {
    border-left: none; background: transparent; grid-template-columns: 1fr;
    color: var(--muted); font-family: inherit; padding: .6rem .3rem;
  }

  /* Secondary IDE Views: Errands, Sentinel Lab, Traces, Runtime */
  .ide-shell {
    padding: 1.25rem 1.4rem max(2rem, env(safe-area-inset-bottom));
    max-width: 1120px; width: 100%; display: grid; gap: 1rem;
  }
  .ide-header h2 { margin: 0; font-size: 1.25rem; font-weight: 600; letter-spacing: -.02em; text-wrap: balance; }
  .ide-header p { margin: .25rem 0 0; font-size: .88rem; color: var(--dim); }
  .ide-grid { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 1rem; align-items: start; }
  .ide-card {
    border: 1px solid var(--line); border-radius: 12px; background: var(--sidebar);
    color: var(--ink); padding: .9rem; display: grid; gap: .65rem; min-width: 0;
  }
  .ide-list { list-style: none; margin: 0; padding: 0; display: grid; gap: .35rem; }
  .ide-item {
    width: 100%; text-align: left; padding: .55rem .65rem; border-radius: 8px;
    border: 1px solid transparent; background: var(--surface-tint); color: var(--ink);
    min-height: 44px; font-size: .84rem; display: grid; gap: .15rem;
    animation: itemRise .22s var(--ease-spring) both;
    animation-delay: calc(var(--i, 0) * 24ms);
    transition: border-color .16s ease, background-color .16s ease, transform .18s var(--ease-spring);
  }
  .ide-item:hover { border-color: var(--line-hi); background: var(--surface-tint-hi); transform: translateX(2px); }
  .ide-item.active { border-color: var(--accent-border); background: var(--accent-soft); }
  .ide-meta { font-family: var(--mono); font-size: .72rem; color: var(--dim); }
  .sg-meter {
    height: 6px; width: 100%; border-radius: 999px;
    background: var(--surface-tint-hi); overflow: hidden;
    border: 1px solid var(--line);
  }
  .sg-meter-fill {
    height: 100%; width: 100%; border-radius: 999px; background: var(--muted);
    transform-origin: left center; transform: scaleX(var(--meter-scale, 0));
    transition: transform .42s var(--ease-spring), background-color .22s ease;
  }
  .sg-meter-fill.allow { background: var(--ok); }
  .sg-meter-fill.hold { background: var(--accent); }
  .sg-meter-fill.block { background: var(--no); }
  .code-box {
    margin: 0; padding: .75rem; border-radius: 9px; border: 1px solid var(--line);
    background: var(--bg); font-family: var(--mono); font-size: .78rem;
    color: var(--ink); overflow-x: auto; white-space: pre-wrap; word-break: break-word;
    transition: border-color .2s ease;
  }
  .code-box.flash { animation: verdictFlash .28s var(--ease-spring); }
  .field-grid { display: grid; gap: .65rem; }
  .field-row { display: grid; gap: .25rem; }
  .field-row label { font-size: .8rem; color: var(--dim); font-weight: 500; }
  .kv-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: .75rem; }
  .kv-tile {
    border: 1px solid var(--line); border-radius: 10px; background: var(--surface);
    padding: .8rem .9rem; display: grid; gap: .25rem;
    animation: itemRise .26s var(--ease-spring) both;
    animation-delay: calc(var(--i, 0) * 32ms);
    transition: border-color .18s ease, transform .2s var(--ease-spring);
  }
  .kv-tile:hover { border-color: var(--line-hi); transform: translateY(-2px); }
  .kv-label { font-size: .78rem; color: var(--dim); }
  .kv-val { font-family: var(--mono); font-size: .95rem; font-weight: 600; color: var(--ink); }

  .empty { color: var(--muted); font-size: .8rem; margin: 0; padding: 0 .35rem; }

  @keyframes ideViewIn {
    from { opacity: 0; transform: translateY(8px) scale(0.994); }
    to { opacity: 1; transform: translateY(0) scale(1); }
  }
  @keyframes splitIn {
    from { opacity: 0; transform: translateY(10px); }
    to { opacity: 1; transform: translateY(0); }
  }
  @keyframes itemRise {
    from { opacity: 0; transform: translateY(6px); }
    to { opacity: 1; transform: translateY(0); }
  }
  @keyframes stepIn {
    from { opacity: 0; transform: translateX(-8px); }
    to { opacity: 1; transform: translateX(0); }
  }
  @keyframes frameSwap {
    from { opacity: 0.55; transform: scale(0.994); }
    to { opacity: 1; transform: scale(1); }
  }
  @keyframes verdictFlash {
    from { opacity: 0.55; transform: translateY(4px); }
    to { opacity: 1; transform: translateY(0); }
  }
  @keyframes dotPop {
    0% { transform: scale(1); }
    45% { transform: scale(1.65); }
    100% { transform: scale(1); }
  }

  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation: none !important; transition: none !important; }
  }
  @media (max-width: 980px) {
    .live-split, .ide-grid { grid-template-columns: minmax(0, 1fr); }
  }
  @media (max-width: 860px) {
    .app { grid-template-columns: minmax(0, 1fr); }
    .sidebar { border-right: none; border-bottom: 1px solid var(--line); }
    .stage { min-height: auto; }
    .dock-inputs { flex-wrap: wrap; }
  }
  .ide-palette-backdrop {
    position: fixed; inset: 0; z-index: 600;
    background: rgba(5, 7, 11, 0.72);
    display: flex; align-items: flex-start; justify-content: center; padding-top: 14vh;
  }
  .ide-palette-backdrop[hidden] { display: none; }
  .ide-palette-box {
    width: min(520px, calc(100vw - 32px));
    background: var(--surface); border: 1px solid var(--line-hi); border-radius: 12px;
    box-shadow: var(--shadow-dock); overflow: hidden;
  }
  .ide-palette-input {
    width: 100%; border: 0; border-bottom: 1px solid var(--line);
    background: transparent; color: var(--ink); font: 16px var(--sans);
    padding: .75rem .9rem; outline: none;
  }
  .ide-palette-list { max-height: 260px; overflow-y: auto; padding: .35rem; display: grid; gap: .2rem; }
  .ide-palette-item {
    display: flex; justify-content: space-between; align-items: center;
    padding: .5rem .65rem; border: 0; border-radius: 8px;
    background: transparent; color: var(--ink); font: .82rem var(--sans); cursor: pointer; text-align: left;
  }
  .ide-palette-item:hover { background: var(--surface-hi); }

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

    <nav class="ide-nav" aria-label="Workspace views">
      <span id="ide-nav-pill" class="ide-nav-pill" aria-hidden="true"></span>
      <button type="button" class="ide-tab active" data-view="operator">
        <span>Operator</span><span class="ide-tab-tag">Live</span>
      </button>
      <button type="button" class="ide-tab" data-view="errands">
        <span>Errands</span><span id="errands-badge" class="ide-tab-tag">0</span>
      </button>
      <button type="button" class="ide-tab" data-view="sentinel">
        <span>Sentinel Lab</span><span class="ide-tab-tag">Gate</span>
      </button>
      <button type="button" class="ide-tab" data-view="traces">
        <span>Traces</span><span id="traces-badge" class="ide-tab-tag">0</span>
      </button>
      <button type="button" class="ide-tab" data-view="runtime">
        <span>Runtime</span><span class="ide-tab-tag">Local</span>
      </button>
    </nav>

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
        <button type="submit">Save key</button>
      </form>
    </div>
  </aside>

  <main class="stage">
    <header class="stage-bar">
      <span id="status" class="status"><span class="dot"></span><span>idle</span></span>
      <div style="display:flex;align-items:center;gap:.45rem">
        <button id="palette-open" type="button" class="small">Ctrl+K</button>
        <div id="controls" class="controls" hidden></div>
      </div>
    </header>

    <p id="err" role="alert"></p>

    <!-- View 1: Operator Workbench -->
    <section id="view-operator" class="view-panel">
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
          <button type="button" class="starter" data-launch="acme">Run demo check</button>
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
    </section>

    <!-- View 2: Errands Recipe IDE -->
    <section id="view-errands" class="view-panel" hidden>
      <div class="ide-shell">
        <div class="ide-header">
          <h2>Errands Recipe Studio</h2>
          <p>Deterministic, zero-token recipes compiled from verified traces or authored directly.</p>
        </div>
        <div class="ide-grid">
          <div class="ide-card">
            <div class="rail-label"><span>Saved recipes</span><span id="recipes-dir" class="ide-meta"></span></div>
            <ul id="recipes-list" class="ide-list"></ul>
          </div>
          <div class="ide-card">
            <div class="rail-label">
              <span>Recipe inspection</span>
              <button id="refresh-recipes" type="button" class="small">Refresh</button>
            </div>
            <pre id="recipe-detail" class="code-box">Select a recipe or run orvima learn.</pre>
          </div>
        </div>
      </div>
    </section>

    <!-- View 3: Sentinel Gate Lab -->
    <section id="view-sentinel" class="view-panel" hidden>
      <div class="ide-shell">
        <div class="ide-header">
          <h2>Sentinel Gate Lab</h2>
          <p>Dry-run any browser tool and selector against the local Sentinel classifier before live execution.</p>
        </div>
        <div class="ide-grid">
          <form id="sentinel-form" class="ide-card field-grid">
            <div class="field-row">
              <label for="sg-tool">Tool name</label>
              <input id="sg-tool" value="browse_click">
            </div>
            <div class="field-row">
              <label for="sg-args">Arguments JSON</label>
              <textarea id="sg-args" rows="3">{"selector": "button:has-text('Delete everything')"}</textarea>
            </div>
            <div class="field-row">
              <label for="sg-plan">Plan context (optional)</label>
              <input id="sg-plan" placeholder="e.g. remove old test account">
            </div>
            <button type="submit" class="primary">Evaluate policy</button>
          </form>
          <div class="ide-card">
            <div class="rail-label"><span>Gate verdict</span><span id="sg-status" class="ide-meta">ready</span></div>
            <div class="sg-meter" aria-hidden="true"><div id="sg-meter-fill" class="sg-meter-fill"></div></div>
            <pre id="sg-output" class="code-box">Run a policy check to inspect allowed, risk, and reason.</pre>
          </div>
        </div>
      </div>
    </section>

    <!-- View 4: Trace Flight Recorder Inspector -->
    <section id="view-traces" class="view-panel" hidden>
      <div class="ide-shell">
        <div class="ide-header">
          <h2>Hash-Chained Trace Inspector</h2>
          <p>Audit cryptographic chains, gate ordering, and verified browser mutations.</p>
        </div>
        <div class="ide-grid">
          <div class="ide-card">
            <div class="rail-label">
              <span>Trace logs</span>
              <button id="refresh-traces" type="button" class="small">Refresh</button>
            </div>
            <ul id="traces-list" class="ide-list"></ul>
          </div>
          <div class="ide-card">
            <div class="rail-label"><span>Audit &amp; timeline</span></div>
            <pre id="trace-detail" class="code-box">Select a trace log on the left to verify its SHA-256 chain.</pre>
          </div>
        </div>
      </div>
    </section>

    <!-- View 5: Brain & Runtime Status -->
    <section id="view-runtime" class="view-panel" hidden>
      <div class="ide-shell">
        <div class="ide-header">
          <h2>Brain &amp; Local Runtime</h2>
          <p>
            Configured planners, hardware media routing, and user API keys.
          </p>
        </div>
        <div id="brain-cards" class="kv-grid"></div>
        <div class="ide-grid" style="margin-top:1rem">
          <div class="ide-card">
            <div class="rail-label">
              <span>Capability Media Run</span>
              <span id="media-tier" class="ide-meta">checking</span>
            </div>
            <form id="media-form" style="display:grid;gap:.5rem;margin-top:.5rem">
              <select id="media-kind">
                <option value="3d">3D CAD (Forma)</option>
                <option value="image">Image (CUDA GPU / worker)</option>
                <option value="video">Video (GPU / CAD turntable)</option>
                <option value="voice">Voice (TTS)</option>
              </select>
              <input id="media-prompt" placeholder="Prompt (e.g. 40mm steel flange with 12mm bore)">
              <input id="media-code" placeholder="Optional Forma DSL: flange = pipe(20, 6, 8)">
              <button type="submit" class="primary">Run capability-routed generation</button>
            </form>
            <pre id="media-output" class="code-box" style="margin-top:.5rem">Ready.</pre>
          </div>
          <div class="ide-card">
            <div class="rail-label"><span>User API Key</span><span class="ide-meta">per-user quota</span></div>
            <form id="user-reg-form" style="display:grid;gap:.5rem;margin-top:.5rem">
              <input id="reg-email" type="email" placeholder="user@orvima.in">
              <input id="reg-pass" type="password" placeholder="Password (min 6 chars)">
              <button type="submit" class="primary">Create user + mint key</button>
            </form>
            <pre id="user-reg-out" class="code-box" style="margin-top:.5rem">
Register to mint an orv_... API key.</pre>
          </div>
        </div>
      </div>
    </section>
  </main>
</div>

<div id="cmd-palette" class="ide-palette-backdrop" hidden>
  <div class="ide-palette-box" role="dialog" aria-label="Command palette">
    <input id="palette-input" class="ide-palette-input"
      placeholder="Type a command (Operator, Errands, Sentinel, Traces, Runtime)...">
    <div id="palette-list" class="ide-palette-list"></div>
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

  // ------------------------------------------------------- IDE View Switcher

  function syncNavPill(activeBtn) {
    const pill = el("ide-nav-pill");
    if (!pill || !activeBtn) return;
    pill.style.setProperty("--pill-y", activeBtn.offsetTop + "px");
    pill.style.setProperty("--pill-sy", String(activeBtn.offsetHeight / 44));
  }

  function flashBox(nodeEl) {
    if (!nodeEl) return;
    nodeEl.classList.remove("flash");
    void nodeEl.offsetWidth;
    nodeEl.classList.add("flash");
  }

  function switchView(name) {
    let activeBtn = null;
    document.querySelectorAll(".ide-tab").forEach((b) => {
      const match = b.getAttribute("data-view") === name;
      b.classList.toggle("active", match);
      if (match) activeBtn = b;
    });
    syncNavPill(activeBtn);
    document.querySelectorAll(".view-panel").forEach((p) => {
      p.hidden = p.id !== "view-" + name;
    });
    if (name === "errands") loadRecipes();
    if (name === "traces") loadTraces();
    if (name === "runtime") loadBrain();
  }

  document.querySelectorAll(".ide-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.getAttribute("data-view")));
  });

  // ------------------------------------------------------- Operator actions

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
      for (let idx = 0; idx < items.length; idx++) {
        const s = items[idx];
        const li = node("li", "session" + (s.id === current ? " active" : ""));
        li.style.setProperty("--i", String(Math.min(idx, 10)));
        li.appendChild(node("span", "goal-line", s.goal || s.id));
        const meta = node("div", "meta");
        meta.appendChild(node("span", null, s.status || "?"));
        meta.appendChild(node("span", null, (s.steps || 0) + " steps"));
        li.appendChild(meta);
        li.addEventListener("click", () => {
          switchView("operator");
          select(s.id);
        });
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
            img.classList.remove("swap");
            void img.offsetWidth;
            img.classList.add("swap");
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
    void s.offsetWidth;
    s.classList.add("status-changed");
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

  // ------------------------------------------------ Errands / Sentinel / Trace

  async function loadRecipes() {
    try {
      const data = await api("/api/errands");
      const list = el("recipes-list");
      const items = data.recipes || [];
      el("errands-badge").textContent = String(items.length);
      el("recipes-dir").textContent = data.directory || "";
      list.textContent = "";
      if (!items.length) {
        list.appendChild(node("li", "empty", "No recipes saved yet."));
        return;
      }
      for (let idx = 0; idx < items.length; idx++) {
        const r = items[idx];
        const li = document.createElement("li");
        const btn = node("button", "ide-item");
        btn.style.setProperty("--i", String(Math.min(idx, 12)));
        btn.type = "button";
        btn.appendChild(node("span", null, r.name));
        btn.appendChild(node("span", "ide-meta", r.steps.length + " steps"));
        btn.addEventListener("click", () => {
          list.querySelectorAll(".ide-item").forEach((x) => x.classList.remove("active"));
          btn.classList.add("active");
          el("recipe-detail").textContent = JSON.stringify(r, null, 2);
          flashBox(el("recipe-detail"));
        });
        li.appendChild(btn);
        list.appendChild(li);
      }
    } catch (e) {}
  }

  async function loadTraces() {
    try {
      const data = await api("/api/traces");
      const list = el("traces-list");
      const items = data.traces || [];
      el("traces-badge").textContent = String(items.length);
      list.textContent = "";
      if (!items.length) {
        list.appendChild(node("li", "empty", "No traces saved yet."));
        return;
      }
      for (let idx = 0; idx < items.length; idx++) {
        const t = items[idx];
        const li = document.createElement("li");
        const btn = node("button", "ide-item");
        btn.style.setProperty("--i", String(Math.min(idx, 12)));
        btn.type = "button";
        btn.appendChild(node("span", null, t.name));
        btn.appendChild(node("span", "ide-meta", t.size + " bytes"));
        btn.addEventListener("click", async () => {
          list.querySelectorAll(".ide-item").forEach((x) => x.classList.remove("active"));
          btn.classList.add("active");
          const full = await api("/api/traces/" + encodeURIComponent(t.name));
          el("trace-detail").textContent = JSON.stringify(full, null, 2);
          flashBox(el("trace-detail"));
        });
        li.appendChild(btn);
        list.appendChild(li);
      }
    } catch (e) {}
  }

  async function loadBrain() {
    try {
      const data = await api("/api/brain");
      const box = el("brain-cards");
      box.textContent = "";
      const cards = [
        ["Session mode", data.mode || "real"],
        ["Loaded MCP tools", String(data.tools_count || 0)],
        ["Cloud LLM", data.llm && data.llm.configured ? data.llm.model : "not configured"],
        ["Local Ollama", data.ollama ? data.ollama.model : "not running"],
        [
          "Bhaasm Transformer",
          data.bhaasm && data.bhaasm.configured
            ? (data.bhaasm.url || "connected")
            : "awaiting ORVIMA_BHAASM_URL",
        ],
        ["Host Tier", data.capabilities && data.capabilities.tier ? data.capabilities.tier : "edge_cpu"],
        ["Media Worker", data.media_worker || "local host"],
      ];
      if (el("media-tier") && data.capabilities) {
        el("media-tier").textContent = data.capabilities.gpu_name || data.capabilities.tier || "ready";
      }
      for (let idx = 0; idx < cards.length; idx++) {
        const [k, v] = cards[idx];
        const tile = node("div", "kv-tile");
        tile.style.setProperty("--i", String(idx));
        tile.appendChild(node("span", "kv-label", k));
        tile.appendChild(node("span", "kv-val", v));
        box.appendChild(tile);
      }
    } catch (e) {}
  }

  const PALETTE_CMDS = [
    ["View: Operator Workbench", () => switchView("operator")],
    ["View: Errands Studio", () => switchView("errands")],
    ["View: Sentinel Gate Lab", () => switchView("sentinel")],
    ["View: Trace Inspector", () => switchView("traces")],
    ["View: Runtime, Media & API Keys", () => switchView("runtime")],
    ["Open: Ambient HUD", () => { window.location.href = "/hud"; }],
    ["Open: Phone Approval Queue", () => { window.location.href = "/phone"; }],
    ["Action: Refresh Sessions", () => refreshSessions()],
  ];

  function renderPalette(q) {
    const list = el("palette-list");
    if (!list) return;
    list.textContent = "";
    const low = (q || "").trim().toLowerCase();
    for (const [label, fn] of PALETTE_CMDS) {
      if (low && !label.toLowerCase().includes(low)) continue;
      const btn = node("button", "ide-palette-item", label);
      btn.type = "button";
      btn.addEventListener("click", () => {
        el("cmd-palette").hidden = true;
        fn();
      });
      list.appendChild(btn);
    }
  }

  if (el("palette-open")) {
    el("palette-open").addEventListener("click", () => {
      el("cmd-palette").hidden = false;
      el("palette-input").value = "";
      renderPalette("");
      el("palette-input").focus();
    });
  }
  if (el("cmd-palette")) {
    el("cmd-palette").addEventListener("click", (e) => {
      if (e.target === el("cmd-palette")) el("cmd-palette").hidden = true;
    });
  }
  if (el("palette-input")) {
    el("palette-input").addEventListener("input", (e) => renderPalette(e.target.value));
  }
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      const p = el("cmd-palette");
      if (!p) return;
      p.hidden = !p.hidden;
      if (!p.hidden) {
        el("palette-input").value = "";
        renderPalette("");
        el("palette-input").focus();
      }
    } else if (e.key === "Escape" && el("cmd-palette")) {
      el("cmd-palette").hidden = true;
    }
  });

  if (el("media-form")) {
    el("media-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      el("media-output").textContent = "running...";
      try {
        const res = await api("/api/media/generate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            kind: el("media-kind").value,
            prompt: el("media-prompt").value.trim() || "40mm steel flange",
            forma_code: el("media-code").value.trim(),
          }),
        });
        el("media-output").textContent = JSON.stringify(res, null, 2);
      } catch (err) {
        el("media-output").textContent = err.message || "failed";
      }
    });
  }

  if (el("user-reg-form")) {
    el("user-reg-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/users/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            email: el("reg-email").value.trim(),
            password: el("reg-pass").value,
          }),
        });
        el("user-reg-out").textContent = JSON.stringify(res, null, 2);
      } catch (err) {
        el("user-reg-out").textContent = err.message || "failed";
      }
    });
  }

  el("refresh-recipes").addEventListener("click", loadRecipes);
  el("refresh-traces").addEventListener("click", loadTraces);
  el("sentinel-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    el("sg-status").textContent = "evaluating...";
    try {
      const args = JSON.parse(el("sg-args").value || "{}");
      const out = await api("/api/sentinel/evaluate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tool: el("sg-tool").value.trim(),
          args,
          plan: el("sg-plan").value.trim(),
        }),
      });
      el("sg-status").textContent = (out.allowed ? "allow" : "hold") + " (" + out.risk + ")";
      const fill = el("sg-meter-fill");
      if (fill) {
        const ratio = Math.max(0.12, Math.min(1, out.probability || (out.allowed ? 0.15 : 0.72)));
        fill.className = "sg-meter-fill " + (out.allowed ? "allow" : (out.risk === "destructive" ? "block" : "hold"));
        fill.style.setProperty("--meter-scale", String(ratio));
      }
      el("sg-output").textContent = JSON.stringify(out, null, 2);
      flashBox(el("sg-output"));
    } catch (err) {
      el("sg-status").textContent = "error";
      const fill = el("sg-meter-fill");
      if (fill) { fill.className = "sg-meter-fill block"; fill.style.setProperty("--meter-scale", "1"); }
      el("sg-output").textContent = err.message || "evaluation failed";
    }
  });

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
    syncNavPill(document.querySelector(".ide-tab.active"));
    applyToken();
    await refreshHealth();
    refreshSessions();
    pollApprovals();
    loadRecipes();
    loadTraces();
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
