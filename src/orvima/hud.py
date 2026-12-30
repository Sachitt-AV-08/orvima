"""Wispr-Flow-inspired ambient floating HUD for Orvima.

Two modes, one aesthetic:
1. Web HUD served at `/hud` (zero-CDN, textContent-only, token-gated actions) —
   idle compact pill that breathes softly and morphs into a live bar or
   one-click Sentinel approval card when an action needs a human.
2. Native desktop pill (`orvima hud`) — borderless, always-on-top `tkinter`
   pill floating at the bottom-center of the screen, polling `127.0.0.1:8301`
   for active sessions and pending Sentinel approvals.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
import webbrowser

from fastapi.responses import HTMLResponse

from .phone import PAGE_HEADERS, QUESTION_JS

HUD_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<meta name="description" content="Orvima in a small window: what it is doing, and questions for you.">
<title>orvima &middot; small window</title>
<link rel="stylesheet" href="/glass/fonts.css">
<style>
/* The same glass as Orvima Chat. */
  :root {
    --card: #ffffffc4; --input-bg: #ffffff; --btn-bg: #ffffffc4; --line: #06282c24; --line-strong: #06282c55;
    --line-hi: #c9701f8c; --edge: #ffffffe0; --solid: #f6fbfa; --meta-bg: #ffffff80; --ink: #06282c;
    --ink-soft: #06282c66; --dim: #2f5a5f; --accent: #0a6b72; --accent-soft: #ffdf6b; --accent-border: #c9701f66;
    --accent-ink: #ffffff; --badge-ink: #06282c; --ok: #0a6b72; --no: #b83112; --no-btn-bg: #ffffff;
    --no-soft: #b83112; --no-border: #b8311266; --no-ink: #8a2a10;
    --disabled-bg: #ffffff80; --disabled-ink: #4a7075;
    --sky: linear-gradient(#a9dedd, #dff2f0 46%, #f3faf6 62%); --water: linear-gradient(#7fc8c8, #2f9aa0);
    --sun: radial-gradient(circle at 50% 32%, #ffc14d, #ff7440 62%, #f8552a); --glow: #ff94487a;
    --ease-spring: cubic-bezier(0.22, 1, 0.36, 1);
    --mono: ui-monospace, "Cascadia Code", Consolas, monospace;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --card: #0c2c35d9; --input-bg: #08222a; --btn-bg: #17414b; --line: #ffffff2b; --line-strong: #ffffff66;
      --line-hi: #ffdf6b70; --edge: #ffffff30; --solid: #0c2c35; --meta-bg: #ffffff0f; --ink: #eef6f3;
      --ink-soft: #eef6f366; --dim: #a9c6c9; --accent: #ffdf6b; --accent-ink: #06282c; --ok: #8fe0d2; --no: #ffab91;
      --no-btn-bg: #17414b; --no-border: #ffab9170; --no-ink: #ffc9a8; --disabled-bg: #ffffff14;
      --disabled-ink: #9dbcc0;
      --sky: linear-gradient(#04161f, #0b2f3a 60%, #14434d); --water: linear-gradient(#0c333d, #04161f);
      --sun: radial-gradient(circle at 42% 36%, #ffffff, #dfeae6 60%, #b9cfcd); --glow: #dff2f052;
    }
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0; min-height: 100vh; overflow-x: clip;
    color: var(--ink);
    font: 16px/1.45 Geologica, system-ui, -apple-system, "Segoe UI", sans-serif;
    display: flex; align-items: flex-end; justify-content: center;
    padding-bottom: max(28px, env(safe-area-inset-bottom));
  }
  .stage {
    width: 100%; max-width: 440px; padding: 0 16px;
    display: flex; flex-direction: column; align-items: center; gap: 12px;
  }
  /* Expanded drawer (command bar or Sentinel hold card) */
  .drawer {
    width: 100%;
    background: var(--card);
    border: 1px solid var(--edge);
    border-radius: 26px;
    padding: 18px;
    box-shadow: inset 0 1px 0 var(--edge), 0 18px 44px #04363c29;
    -webkit-backdrop-filter: blur(16px) saturate(1.3); backdrop-filter: blur(16px) saturate(1.3);
    transition: opacity .22s var(--ease-spring), transform .24s var(--ease-spring), border-color .18s ease;
    animation: drawerIn .24s var(--ease-spring) both;
  }
  .drawer.hold { border-color: var(--line-hi); }
  .drawer-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px; margin-bottom: 12px;
  }
  .badge {
    font-size: 12px; font-weight: 600;
    padding: 2px 8px; border-radius: 999px;
    background: var(--accent-soft); color: var(--badge-ink, #06282c);
    border: 1px solid var(--accent-border);
  }
  .badge.destructive {
    background: #b83112; color: #ffffff;
    border-color: var(--no-border);
  }
  .tool { font-size: 17px; color: var(--ink); font-weight: 500; letter-spacing: -.01em; }
  .reason { margin: 8px 0 12px; color: var(--dim); font-size: 15px; }
  .meta-line {
    font-size: 14px; color: var(--ink); white-space: pre-wrap; max-height: 40vh; overflow-y: auto;
    background: var(--meta-bg); border: 1px solid var(--line);
    border-radius: 8px; padding: 8px 12px; word-break: break-word;
  }
  .reason::first-letter { text-transform: uppercase; }
  .badge { white-space: nowrap; }
  ::placeholder { color: var(--dim); opacity: 1; }
  .row { display: flex; gap: 8px; margin-top: 12px; }
  .row button { flex: 1; }
  #cmd-form button { flex: none; padding-inline: 20px; }
  input.cmd {
    flex: 1; min-width: 0; border-radius: 12px; min-height: 44px;
    border: 1px solid var(--line); background: var(--input-bg); color: var(--ink);
    padding: 8px 12px; font-size: 16px;
  }
  input.cmd:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  button {
    border: 1px solid var(--line); background: var(--btn-bg); color: var(--ink);
    border-radius: 16px; padding: 8px 12px; font-size: 16px; font-weight: 600; font-family: inherit;
    cursor: pointer; min-height: 50px; transition: transform .14s var(--ease-spring), border-color .15s ease;
  }
  button:hover { border-color: var(--line-strong); }
  button:active { transform: scale(0.97); }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  button:disabled {
    background: var(--disabled-bg); border-color: var(--line);
    color: var(--disabled-ink); cursor: not-allowed;
  }
  button.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); }
  button.danger { background: var(--no-btn-bg); border-color: var(--no-border); color: var(--no-ink); }
  button.ghost { background: transparent; color: var(--dim); }

  /* Wispr-style ambient pill */
  .pill {
    display: inline-flex; align-items: center; gap: 12px;
    height: 56px; padding: 0 20px 0 12px; white-space: nowrap;
    border-radius: 999px;
    background: var(--card);
    border: 1px solid var(--edge);
    box-shadow: inset 0 1px 0 var(--edge), 0 14px 34px #04363c2e;
    -webkit-backdrop-filter: blur(16px) saturate(1.3); backdrop-filter: blur(16px) saturate(1.3);
    cursor: pointer; user-select: none;
    transition: transform .24s var(--ease-spring), border-color .2s ease, background-color .2s ease;
    max-width: 100%;
  }
  .pill:hover { border-color: var(--line-strong); transform: translateY(-1px); }
  .pill.active { border-color: var(--line-hi); }
  .pill.hold { border-color: var(--no-border); }

  .dot {
    width: 32px; height: 32px; border-radius: 50%;
    background: linear-gradient(#ffbe45, #ff5a34); box-shadow: 0 0 18px #ff783c80; flex-shrink: 0;
    transition: background-color .2s ease, transform .24s var(--ease-spring);
  }
  .pill.active .dot { transform: scale(1.08); }
  .pill.hold .dot { box-shadow: 0 0 0 4px #ffdf6b, 0 0 22px #ff783cb0; }

  .bars { display: inline-flex; align-items: center; gap: 4px; height: 14px; }
  .bars span {
    width: 3px; height: 12px; border-radius: 99px;
    background: var(--ink-soft); transform-origin: center bottom;
    transform: scaleY(0.32);
    transition: transform .22s var(--ease-spring), background-color .18s ease;
  }
  .pill.active .bars span {
    background: var(--accent);
    transform: scaleY(1);
    animation: waveScale 0.85s var(--ease-spring) 3 alternate;
  }
  .pill.active .bars span:nth-child(2) { animation-delay: .08s; }
  .pill.active .bars span:nth-child(3) { animation-delay: .16s; }
  .pill.active .bars span:nth-child(4) { animation-delay: .24s; }
  .pill.active .bars span:nth-child(5) { animation-delay: .32s; }

  .label {
    font-size: 16px; color: var(--ink); font-weight: 500;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 240px;
  }
  .pill.active .label, .pill.hold .label { color: var(--ink); }
  .kbd {
    font-family: var(--mono); font-size: 11px; color: var(--dim);
    border: 1px solid var(--line); border-radius: 6px; padding: 4px 8px;
  }

  /* The sky behind the glass: a sun by day, a moon by night. */
  html { min-height: 100%; background: var(--sky) fixed; }
  .sky { position: fixed; inset: 0; z-index: -1; overflow: hidden; pointer-events: none; }
  .sky i { position: absolute; display: block; }
  .sun { width: 190px; height: 190px; right: -34px; top: 76px; border-radius: 50%;
    background: var(--sun); box-shadow: 0 0 90px 34px var(--glow); }
  .water { left: -10%; right: -10%; bottom: 0; height: 13vh; background: var(--water);
    border-radius: 50% 50% 0 0 / 34px 34px 0 0; }
  .ridges { inset: 0; background: repeating-linear-gradient(90deg, #ffffff38 0 1px, #ffffff12 1px 9px,
    #06282c0d 17px 18px); }
  .sun { top: 24px; }
  [hidden] { display: none !important; }
  @media (prefers-reduced-transparency: reduce) { .drawer, .pill { background: var(--solid); backdrop-filter: none; } }

  @keyframes drawerIn {
    from { opacity: 0; transform: translateY(10px) scale(0.985); }
    to { opacity: 1; transform: translateY(0) scale(1); }
  }
  @keyframes waveScale {
    from { transform: scaleY(0.32); }
    to { transform: scaleY(1); }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation: none !important; transition: none !important; }
  }
</style>
</head>
<body>
<div class="sky" aria-hidden="true"><i class="sun"></i><i class="water"></i><i class="ridges"></i></div>
<div class="stage">
  <div id="hold-drawer" class="drawer hold" hidden></div>

  <div id="cmd-drawer" class="drawer" hidden>
    <div class="drawer-head">
      <span class="tool">A quick task</span>
      <a href="/control" style="color: var(--accent); font-size: 13px; text-decoration: none;">Open control</a>
    </div>
    <form id="cmd-form" class="row">
      <input id="cmd-input" class="cmd" type="text" aria-label="Your task"
        placeholder="What should I do?" autocomplete="off">
      <button type="submit" class="primary">Run</button>
    </form>
    <div id="hud-msg" style="font-size: 12px; color: var(--dim); margin-top: 8px;"></div>
  </div>

  <button id="pill" type="button" class="pill idle" aria-expanded="false" aria-label="Orvima">
    <span class="dot" aria-hidden="true"></span>
    <span class="bars" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span></span>
    <span id="pill-label" class="label">Ready</span>
    <span class="kbd">Ctrl+K</span>
  </button>
</div>

<script>
(() => {
  "use strict";
  /* QUESTIONS */
  const TOKEN_KEY = "orvima.token";
  const el = (id) => document.getElementById(id);
  const token = () => localStorage.getItem(TOKEN_KEY) || "";
  let expanded = false;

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
    const res = await fetch(path, { ...opts, headers: hdrs(opts.headers) });
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  }

  function toggleCmd(force) {
    expanded = force !== undefined ? force : !expanded;
    el("cmd-drawer").hidden = !expanded;
    el("pill").setAttribute("aria-expanded", String(expanded));
    if (expanded) el("cmd-input").focus();
  }

  el("pill").addEventListener("click", () => toggleCmd());
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      toggleCmd();
    } else if (e.key === "Escape" && expanded) {
      toggleCmd(false);
    }
  });

  el("cmd-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const goal = el("cmd-input").value.trim();
    if (!goal) return;
    el("hud-msg").textContent = "Starting...";
    try {
      const r = await api("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal }),
      });
      await api("/api/sessions/" + encodeURIComponent(r.session.id) + "/goal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal }),
      });
      el("cmd-input").value = "";
      el("hud-msg").textContent = "Started.";
      tick();
    } catch (err) {
      el("hud-msg").textContent = "That did not start: " + (err.message || "error");
    }
  });

  function renderHold(req) {
    const box = el("hold-drawer");
    box.textContent = "";
    if (!req) { box.hidden = true; return; }
    box.hidden = false;

    const detail = req.detail || {};
    const head = node("div", "drawer-head");
    head.appendChild(node("span", "tool", question(req, detail)));
    head.appendChild(node("span", "badge" + (req.risk === "destructive" ? " destructive" : ""),
      req.risk === "destructive" ? "Cannot be undone" : "Needs your yes"));
    box.appendChild(head);

    if (req.reason) box.appendChild(node("p", "reason", req.reason));
    // Everything the AI gave: nobody should say yes to a message or an amount they cannot see.
    const info = [detail.page_url, detail.element && (detail.element.label || detail.element.text)].filter(Boolean);
    for (const [k, v] of Object.entries(req.args || {})) {
      info.push(k.replace(/_/g, " ") + ": " + (typeof v === "string" ? v : JSON.stringify(v)));
    }
    if (info.length) box.appendChild(node("div", "meta-line", info.join("\\n")));

    const row = node("div", "row");
    const approve = node("button", "primary", "Approve");
    const deny = node("button", "danger", "Deny");
    approve.type = deny.type = "button";
    const send = async (ok) => {
      approve.disabled = deny.disabled = true;
      try {
        await api("/api/approvals/" + encodeURIComponent(req.id), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ approved: ok }),
        });
      } catch (e) {}
      tick();
    };
    approve.addEventListener("click", () => send(true));
    deny.addEventListener("click", () => send(false));
    row.append(approve, deny);
    box.appendChild(row);
  }

  async function tick() {
    try {
      const [sessPayload, appPayload] = await Promise.all([
        api("/api/sessions"),
        api("/api/approvals?gate=1"),
      ]);
      const sessions = sessPayload.sessions || [];
      const approvals = appPayload.approvals || [];
      const active = sessions.find((s) => s.status === "running" || s.status === "awaiting_approval");

      const pill = el("pill");
      const label = el("pill-label");
      if (approvals.length > 0) {
        pill.className = "pill hold";
        label.textContent = approvals.length > 1 ? approvals.length + " questions for you" : "Needs your yes";
        renderHold(approvals[0]);
      } else if (active) {
        pill.className = "pill active";
        label.textContent = active.goal ? active.goal : "Working";
        renderHold(null);
      } else {
        pill.className = "pill idle";
        label.textContent = "Ready";
        renderHold(null);
      }
    } catch (e) {
      el("pill").className = "pill idle";
      el("pill-label").textContent = "Orvima is closed";
    }
  }

  tick();
  setInterval(tick, 1500);
})();
</script>
</body>
</html>
""".replace("  /* QUESTIONS */\n", QUESTION_JS)


def hud_page() -> HTMLResponse:
    """Serve the Wispr-style ambient HUD page at `/hud`."""
    return HTMLResponse(HUD_PAGE, headers=PAGE_HEADERS)


def _fetch_json(url: str, timeout: float = 1.5) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - loopback HUD
        return json.loads(resp.read().decode("utf-8"))


def _post_json(url: str, payload: dict, token: str = "") -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Orvima-Token"] = token
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=3.0) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def compute_hud_state(base_url: str = "http://127.0.0.1:8301") -> dict:
    """Poll the local Orvima API and return a concise state dict for any HUD client."""
    base = base_url.rstrip("/")
    try:
        sessions = (_fetch_json(f"{base}/api/sessions") or {}).get("sessions", [])
        approvals = (_fetch_json(f"{base}/api/approvals?gate=1") or {}).get("approvals", [])
    except (OSError, urllib.error.URLError, ValueError):
        return {"state": "offline", "label": "Orvima is closed", "approval": None}

    if approvals:
        req = approvals[0]
        return {
            "state": "hold",
            "label": f"Needs your yes: {str(req.get('tool') or 'a step').replace('_', ' ')}",
            "approval": req,
        }
    active = next((s for s in sessions if s.get("status") in ("running", "awaiting_approval")), None)
    if active:
        goal = (active.get("goal") or "").strip()
        label = goal[:36] + ("…" if len(goal) > 36 else "") if goal else "Working"
        return {"state": "active", "label": label, "approval": None}
    return {"state": "idle", "label": "Ready", "approval": None}


def launch_desktop_hud(base_url: str = "http://127.0.0.1:8301", token: str = "") -> int:
    """Launch a sleek borderless always-on-top desktop pill widget (Wispr Flow style)."""
    try:
        import tkinter as tk
    except ImportError:
        print(f"orvima hud: tkinter unavailable; open {base_url.rstrip('/')}/hud in a browser.", file=sys.stderr)
        return 1

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.94)
    except tk.TclError:
        pass

    # The colours of Orvima at night, and its sun.
    bg = "#0c2c35"
    border = "#2c4c55"
    accent = "#ffdf6b"
    sun = "#ff7440"
    fg = "#eef6f3"
    dim = "#a9c6c9"
    ok_col = "#8fe0d2"
    no_col = "#17414b"
    trans_key = "#010203"
    use_capsule = sys.platform.startswith("win") and hasattr(tk, "Canvas")

    if use_capsule:
        try:
            root.configure(bg=trans_key)
            root.attributes("-transparentcolor", trans_key)
        except Exception:
            use_capsule = False

    if use_capsule:
        canvas = tk.Canvas(root, bg=trans_key, highlightthickness=0, bd=0)
        canvas.pack(fill="both", expand=True)
        inner = tk.Frame(canvas, bg=bg, padx=14, pady=6)
        win_item = canvas.create_window(10, 6, window=inner, anchor="nw")
    else:
        canvas = None
        win_item = None
        root.configure(bg=border)
        inner = tk.Frame(root, bg=bg, padx=14, pady=8)
        inner.pack(padx=1, pady=1, fill="both", expand=True)

    top = tk.Frame(inner, bg=bg)
    top.pack(fill="x")

    dot = tk.Label(top, text="●", bg=bg, fg=sun, font=("Segoe UI", 15))
    dot.pack(side="left", padx=(0, 7))

    status_var = tk.StringVar(value="Ready")
    lbl = tk.Label(top, textvariable=status_var, bg=bg, fg=dim, font=("Segoe UI", 10))
    lbl.pack(side="left")

    cmd_open = {"on": False}
    cmd_frame = tk.Frame(inner, bg=bg)
    goal_entry = None
    if hasattr(tk, "Entry"):
        goal_var = tk.StringVar(value="")
        goal_entry = tk.Entry(
            cmd_frame,
            textvariable=goal_var,
            bg="#08222a",
            fg=fg,
            insertbackground=accent,
            relief="flat",
            width=30,
            font=("Segoe UI", 9),
        )
        goal_entry.pack(side="left", padx=(0, 6), ipady=3)

        def _submit_goal(_ev=None) -> None:
            goal = goal_var.get().strip()
            if not goal:
                return
            try:
                base = base_url.rstrip("/")
                created = _post_json(f"{base}/api/sessions", {"goal": goal}, token=token)
                sid = (created.get("session") or {}).get("id")
                if sid:
                    _post_json(f"{base}/api/sessions/{sid}/goal", {"goal": goal}, token=token)
                goal_var.set("")
                cmd_open["on"] = False
            except Exception:
                pass
            _refresh()

        goal_entry.bind("<Return>", _submit_goal)
        tk.Button(
            cmd_frame,
            text="Run",
            bg=accent,
            fg="#06282c",
            relief="flat",
            padx=9,
            command=_submit_goal,
        ).pack(side="left")

    action_frame = tk.Frame(inner, bg=bg)
    current_approval: dict = {"id": None}

    def _deny() -> None:
        rid = current_approval.get("id")
        if not rid:
            return
        try:
            _post_json(f"{base_url.rstrip('/')}/api/approvals/{rid}", {"approved": False}, token=token)
        except Exception:
            pass
        _refresh()

    def _show_question() -> None:
        # Only a name fits here, and a name is not enough to say yes to. The page shows the whole step.
        webbrowser.open(f"{base_url.rstrip('/')}/phone" + (f"#token={token}" if token else ""))

    tk.Button(
        action_frame,
        text="See the question",
        bg=accent,
        fg="#06282c",
        relief="flat",
        padx=10,
        command=_show_question,
    ).pack(side="left", padx=(0, 6))
    tk.Button(
        action_frame,
        text="Deny",
        bg=no_col,
        fg="#ffffff",
        relief="flat",
        padx=10,
        command=_deny,
    ).pack(side="left")

    def _draw_capsule(width: int, height: int, stroke: str) -> None:
        if canvas is None or win_item is None:
            return
        canvas.configure(width=width, height=height)
        canvas.delete("pillbg")
        r = min(19, height // 2 - 1)
        x0, y0, x1, y1 = 1, 1, width - 2, height - 2
        pts = [
            x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
            x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
            x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
        ]
        canvas.create_polygon(pts, smooth=True, fill=bg, outline=stroke, width=1.5, tags="pillbg")
        canvas.coords(win_item, 12, 4)
        canvas.tag_raise(win_item)

    def _place_pill(width: int, height: int, stroke: str = border) -> None:
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        x = (sw - width) // 2
        y = sh - height - 56
        _draw_capsule(width, height, stroke)
        root.geometry(f"{width}x{height}+{x}+{y}")

    def _start_drag(ev) -> None:
        root._drag_x = ev.x  # type: ignore[attr-defined]
        root._drag_y = ev.y  # type: ignore[attr-defined]
        root._moved = False  # type: ignore[attr-defined]

    def _on_drag(ev) -> None:
        dx = ev.x - getattr(root, "_drag_x", 0)
        dy = ev.y - getattr(root, "_drag_y", 0)
        if abs(dx) > 3 or abs(dy) > 3:
            root._moved = True  # type: ignore[attr-defined]
        x = root.winfo_x() + dx
        y = root.winfo_y() + dy
        root.geometry(f"+{x}+{y}")

    def _on_click(_ev) -> None:
        if getattr(root, "_moved", False) or goal_entry is None:
            return
        cmd_open["on"] = not cmd_open["on"]
        _refresh()
        if cmd_open["on"]:
            goal_entry.focus_set()

    for widget in (inner, top, lbl, dot):
        widget.bind("<ButtonPress-1>", _start_drag)
        widget.bind("<B1-Motion>", _on_drag)
        widget.bind("<ButtonRelease-1>", _on_click)
    root.bind("<Escape>", lambda _e: root.destroy())

    bars = ("▁▂▃", "▂▄▂", "▃▅▃", "▂▃▁")
    beat = {"i": 0}

    def _refresh() -> None:
        info = compute_hud_state(base_url)
        st = info["state"]
        beat["i"] = (beat["i"] + 1) % len(bars)
        if st == "hold" and info["approval"]:
            status_var.set(info["label"])
            dot.configure(fg=accent)
            lbl.configure(fg=fg)
            current_approval["id"] = info["approval"].get("id")
            cmd_frame.pack_forget()
            if not action_frame.winfo_ismapped():
                action_frame.pack(pady=(8, 0))
            _place_pill(370, 84, accent)
        elif cmd_open["on"]:
            status_var.set("What should I do?")
            dot.configure(fg=sun)
            lbl.configure(fg=fg)
            current_approval["id"] = None
            action_frame.pack_forget()
            if not cmd_frame.winfo_ismapped():
                cmd_frame.pack(pady=(6, 0))
            _place_pill(370, 82, accent)
        elif st == "active":
            status_var.set(f"{bars[beat['i']]} {info['label']}")
            dot.configure(fg=sun)
            lbl.configure(fg=fg)
            current_approval["id"] = None
            cmd_frame.pack_forget()
            action_frame.pack_forget()
            _place_pill(300, 40, ok_col)
        else:
            status_var.set(info["label"])
            dot.configure(fg=sun if st == "idle" else dim)
            lbl.configure(fg=dim)
            current_approval["id"] = None
            cmd_frame.pack_forget()
            action_frame.pack_forget()
            _place_pill(220, 38, border)
        root.after(1500, _refresh)

    _place_pill(220, 38, border)
    root.after(100, _refresh)
    root.mainloop()
    return 0
