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

from fastapi.responses import HTMLResponse

from .phone import PAGE_HEADERS

HUD_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<meta name="description" content="Orvima ambient HUD: live session status, quick commands, and Sentinel approvals.">
<title>orvima &middot; hud</title>
<style>
/* Hallmark · v2.0.0 · genre: modern-minimal · scope: app · Orvima Ambient HUD */
  :root {
    --bg: #07090d;
    --card: #12161f;
    --input-bg: #0a0c10;
    --btn-bg: #181c26;
    --line: rgba(255, 255, 255, 0.10);
    --line-strong: rgba(255, 255, 255, 0.24);
    --line-hi: rgba(245, 165, 36, 0.45);
    --stage-glow: rgba(245, 165, 36, 0.06);
    --meta-bg: rgba(255, 255, 255, 0.03);
    --ink: #f0f2f5;
    --ink-soft: rgba(240, 242, 245, 0.35);
    --dim: #8b949e;
    --accent: #F5A524;
    --accent-soft: rgba(245, 165, 36, 0.16);
    --accent-border: rgba(245, 165, 36, 0.35);
    --accent-ink: #141004;
    --ok: #3fb950;
    --no: #f85149;
    --no-btn-bg: #b82c25;
    --no-soft: rgba(248, 81, 73, 0.16);
    --no-border: rgba(248, 81, 73, 0.45);
    --no-ink: #f7f2f2;
    --disabled-bg: #151821;
    --disabled-ink: #7d8594;
    --ease-spring: cubic-bezier(0.22, 1, 0.36, 1);
    --mono: ui-monospace, "Cascadia Code", Consolas, monospace;
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0; min-height: 100vh; overflow-x: clip;
    background: radial-gradient(circle at 50% 85%, var(--stage-glow), transparent 55%), var(--bg);
    color: var(--ink);
    font: 16px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif;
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
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 16px;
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
    background: var(--accent-soft); color: var(--accent);
    border: 1px solid var(--accent-border);
  }
  .badge.destructive {
    background: var(--no-soft); color: var(--no);
    border-color: var(--no-border);
  }
  .tool { font-family: var(--mono); font-size: 12px; color: var(--ink); font-weight: 600; }
  .reason { margin: 8px 0 12px; color: var(--dim); font-size: 13px; }
  .meta-line {
    font-family: var(--mono); font-size: 11px; color: var(--dim);
    background: var(--meta-bg); border: 1px solid var(--line);
    border-radius: 8px; padding: 8px 12px; word-break: break-word;
  }
  .row { display: flex; gap: 8px; margin-top: 12px; }
  input.cmd {
    flex: 1; min-width: 0; border-radius: 12px; min-height: 44px;
    border: 1px solid var(--line); background: var(--input-bg); color: var(--ink);
    padding: 8px 12px; font-size: 16px;
  }
  input.cmd:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  button {
    border: 1px solid var(--line); background: var(--btn-bg); color: var(--ink);
    border-radius: 12px; padding: 8px 12px; font-size: 13px; font-weight: 600;
    cursor: pointer; min-height: 44px; transition: transform .14s var(--ease-spring), border-color .15s ease;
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
    height: 44px; padding: 0 16px; white-space: nowrap;
    border-radius: 999px;
    background: var(--card);
    border: 1px solid var(--line);
    cursor: pointer; user-select: none;
    transition: transform .24s var(--ease-spring), border-color .2s ease, background-color .2s ease;
    max-width: 100%;
  }
  .pill:hover { border-color: var(--line-strong); transform: translateY(-1px); }
  .pill.active { border-color: var(--line-hi); }
  .pill.hold { border-color: var(--no-border); }

  .dot {
    width: 8px; height: 8px; border-radius: 50%;
    background: var(--dim); flex-shrink: 0;
    transition: background-color .2s ease, transform .24s var(--ease-spring);
  }
  .pill.idle .dot { background: var(--accent); opacity: 0.72; }
  .pill.active .dot { background: var(--ok); transform: scale(1.15); }
  .pill.hold .dot { background: var(--no); transform: scale(1.25); }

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
    font-size: 13px; color: var(--dim);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 240px;
  }
  .pill.active .label, .pill.hold .label { color: var(--ink); }
  .kbd {
    font-family: var(--mono); font-size: 11px; color: var(--dim);
    border: 1px solid var(--line); border-radius: 6px; padding: 4px 8px;
  }
  [hidden] { display: none !important; }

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
<div class="stage">
  <div id="hold-drawer" class="drawer hold" hidden></div>

  <div id="cmd-drawer" class="drawer" hidden>
    <div class="drawer-head">
      <span class="tool">orvima &middot; quick command</span>
      <a href="/control" style="color: var(--accent); font-size: 13px; text-decoration: none;">Open control</a>
    </div>
    <form id="cmd-form" class="row">
      <input id="cmd-input" class="cmd" type="text" placeholder="Tell Orvima what to do..." autocomplete="off">
      <button type="submit" class="primary">Run</button>
    </form>
    <div id="hud-msg" style="font-size: 12px; color: var(--dim); margin-top: 8px;"></div>
  </div>

  <button id="pill" type="button" class="pill idle" aria-expanded="false" aria-label="Orvima ambient HUD">
    <span class="dot" aria-hidden="true"></span>
    <span class="bars" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span></span>
    <span id="pill-label" class="label">orvima &middot; idle</span>
    <span class="kbd">Ctrl+K</span>
  </button>
</div>

<script>
(() => {
  "use strict";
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
    el("hud-msg").textContent = "starting...";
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
      el("hud-msg").textContent = "running session " + r.session.id;
      tick();
    } catch (err) {
      el("hud-msg").textContent = "failed: " + (err.message || "error");
    }
  });

  function renderHold(req) {
    const box = el("hold-drawer");
    box.textContent = "";
    if (!req) { box.hidden = true; return; }
    box.hidden = false;

    const head = node("div", "drawer-head");
    head.appendChild(node("span", "tool", req.tool));
    head.appendChild(node("span", "badge" + (req.risk === "destructive" ? " destructive" : ""), req.risk));
    box.appendChild(head);

    if (req.reason) box.appendChild(node("p", "reason", req.reason));
    const detail = req.detail || {};
    const info = [detail.page_url, detail.element && (detail.element.label || detail.element.text)]
      .filter(Boolean).join(" — ");
    if (info) box.appendChild(node("div", "meta-line", info));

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
        label.textContent = "hold: " + approvals[0].tool + " (" + approvals[0].risk + ")";
        renderHold(approvals[0]);
      } else if (active) {
        pill.className = "pill active";
        label.textContent = active.goal ? active.goal : ("running · " + active.id);
        renderHold(null);
      } else {
        pill.className = "pill idle";
        label.textContent = "orvima · idle";
        renderHold(null);
      }
    } catch (e) {
      el("pill").className = "pill idle";
      el("pill-label").textContent = "orvima · offline";
    }
  }

  tick();
  setInterval(tick, 1500);
})();
</script>
</body>
</html>
"""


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
        return {"state": "offline", "label": "orvima · offline", "approval": None}

    if approvals:
        req = approvals[0]
        return {
            "state": "hold",
            "label": f"hold: {req.get('tool')} ({req.get('risk')})",
            "approval": req,
        }
    active = next((s for s in sessions if s.get("status") in ("running", "awaiting_approval")), None)
    if active:
        goal = (active.get("goal") or "").strip()
        label = goal[:36] + ("…" if len(goal) > 36 else "") if goal else f"running · {active.get('id')}"
        return {"state": "active", "label": label, "approval": None}
    return {"state": "idle", "label": "orvima · idle", "approval": None}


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

    bg = "#0b0d12"
    border = "#262d38"
    accent = "#F5A524"
    fg = "#f0f2f5"
    dim = "#8b949e"
    ok_col = "#3fb950"
    no_col = "#f85149"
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

    dot = tk.Label(top, text="●", bg=bg, fg=accent, font=("Segoe UI", 10))
    dot.pack(side="left", padx=(0, 7))

    status_var = tk.StringVar(value="orvima · idle")
    lbl = tk.Label(top, textvariable=status_var, bg=bg, fg=dim, font=("Consolas", 10))
    lbl.pack(side="left")

    cmd_open = {"on": False}
    cmd_frame = tk.Frame(inner, bg=bg)
    goal_entry = None
    if hasattr(tk, "Entry"):
        goal_var = tk.StringVar(value="")
        goal_entry = tk.Entry(
            cmd_frame,
            textvariable=goal_var,
            bg="#12161f",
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
            fg="#141004",
            relief="flat",
            padx=9,
            command=_submit_goal,
        ).pack(side="left")

    action_frame = tk.Frame(inner, bg=bg)
    current_approval: dict = {"id": None}

    def _answer(approved: bool) -> None:
        rid = current_approval.get("id")
        if not rid:
            return
        try:
            _post_json(f"{base_url.rstrip('/')}/api/approvals/{rid}", {"approved": approved}, token=token)
        except Exception:
            pass
        _refresh()

    tk.Button(
        action_frame,
        text="Approve",
        bg=accent,
        fg="#141004",
        relief="flat",
        padx=10,
        command=lambda: _answer(True),
    ).pack(side="left", padx=(0, 6))
    tk.Button(
        action_frame,
        text="Deny",
        bg=no_col,
        fg="#ffffff",
        relief="flat",
        padx=10,
        command=lambda: _answer(False),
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
            dot.configure(fg=no_col)
            lbl.configure(fg=fg)
            current_approval["id"] = info["approval"].get("id")
            cmd_frame.pack_forget()
            if not action_frame.winfo_ismapped():
                action_frame.pack(pady=(8, 0))
            _place_pill(370, 84, accent)
        elif cmd_open["on"]:
            status_var.set("orvima · ask Jarvis")
            dot.configure(fg=accent)
            lbl.configure(fg=fg)
            current_approval["id"] = None
            action_frame.pack_forget()
            if not cmd_frame.winfo_ismapped():
                cmd_frame.pack(pady=(6, 0))
            _place_pill(370, 82, accent)
        elif st == "active":
            status_var.set(f"{bars[beat['i']]} {info['label']}")
            dot.configure(fg=ok_col)
            lbl.configure(fg=fg)
            current_approval["id"] = None
            cmd_frame.pack_forget()
            action_frame.pack_forget()
            _place_pill(300, 40, ok_col)
        else:
            status_var.set(info["label"])
            dot.configure(fg=accent if st == "idle" else dim)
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
