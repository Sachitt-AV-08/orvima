"""Single-file self-contained HTML Flight Recorder for `orvima.trace/1` logs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import trace


def build_timeline(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group flat trace events into ordered per-span step records."""
    spans: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    for ev in events:
        span = ev.get("span")
        if not span:
            continue
        if span not in spans:
            order.append(span)
            spans[span] = {
                "span": span,
                "ts": ev.get("ts"),
                "tool": None,
                "source": None,
                "args": {},
                "decision": None,
                "signals": [],
                "approval": None,
                "effect": None,
                "result": None,
            }
        rec = spans[span]
        etype = ev.get("type")
        data = ev.get("data") or {}
        if etype == "step.proposed":
            rec["tool"] = data.get("tool")
            rec["source"] = data.get("source")
            rec["args"] = data.get("args") or {}
        elif etype == "gate.decision":
            rec["decision"] = data.get("decision")
            rec["signals"] = data.get("signals") or []
        elif etype == "approval.requested":
            rec["approval"] = {"status": "requested", **data}
        elif etype == "approval.resolved":
            rec["approval"] = {"status": data.get("outcome"), **data}
        elif etype == "effect.observed":
            rec["effect"] = data
        elif etype == "step.result":
            rec["result"] = data

    return [spans[s] for s in order]


def render_flight_recorder(events: list[dict[str, Any]]) -> str:
    """Render a zero-CDN, XSS-safe single-file HTML report for a trace."""
    summary = trace.audit(events)
    timeline = build_timeline(events)
    trace_id = events[0]["trace_id"] if events else "empty"
    goal = next((e["data"].get("goal") for e in events if e.get("type") == "run.start"), "")
    payload = {
        "trace_id": trace_id,
        "goal": goal,
        "summary": summary,
        "timeline": timeline,
        "event_count": len(events),
    }
    # Escape `</` so untrusted strings cannot break out of the <script> block.
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>orvima flight recorder · {trace_id}</title>
<style>
  :root {{
    --bg: #090a0d; --card: #111419; --line: #1e242d; --fg: #f0f2f5;
    --dim: #a0a8b3; --accent: #F5A524; --good: #4ec9a0; --bad: #f0645c;
    --mono: ui-monospace, "Cascadia Code", Consolas, monospace;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 24px; background: var(--bg); color: var(--fg);
    font: 14px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif;
  }}
  .wrap {{ max-width: 1020px; margin: 0 auto; }}
  header {{
    display: flex; flex-wrap: wrap; justify-content: space-between;
    gap: 12px; align-items: center; margin-bottom: 20px;
  }}
  h1 {{ margin: 0; font-size: 1.35rem; font-family: var(--mono); }}
  .badge {{
    padding: 5px 12px; border-radius: 999px; font-family: var(--mono);
    font-size: 0.78rem; font-weight: 700; border: 1px solid;
  }}
  .badge.ok {{ color: var(--good); border-color: var(--good); background: rgba(78,201,160,.12); }}
  .badge.bad {{ color: var(--bad); border-color: var(--bad); background: rgba(240,100,92,.12); }}
  .grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 12px; margin-bottom: 24px;
  }}
  .stat {{ background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 14px; }}
  .stat .k {{ color: var(--dim); font-size: 0.76rem; text-transform: uppercase; letter-spacing: .06em; }}
  .stat .v {{ font-family: var(--mono); font-size: 1.25rem; font-weight: 700; color: var(--accent); margin-top: 4px; }}
  .step {{
    background: var(--card); border: 1px solid var(--line); border-radius: 10px;
    padding: 14px 16px; margin-bottom: 12px;
  }}
  .step-head {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between; }}
  .tool {{ font-family: var(--mono); font-weight: 700; color: var(--fg); }}
  .pill {{
    font-family: var(--mono); font-size: 0.75rem; padding: 2px 8px;
    border-radius: 6px; border: 1px solid var(--line); color: var(--dim);
  }}
  .pill.allow {{ color: var(--good); border-color: var(--good); }}
  .pill.needs_human, .pill.refuse {{ color: var(--bad); border-color: var(--bad); }}
  pre {{
    margin: 10px 0 0; padding: 10px; background: #06080a; border: 1px solid var(--line);
    border-radius: 8px; overflow-x: auto; font-family: var(--mono); font-size: 0.78rem; color: var(--dim);
  }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1 id="title"></h1>
      <div id="goal" style="color: var(--dim); font-size: 0.88rem;"></div>
    </div>
    <span id="chain-badge" class="badge"></span>
  </header>
  <section id="stats" class="grid"></section>
  <section id="timeline"></section>
</div>
<script id="trace-data" type="application/json">{safe_json}</script>
<script>
(() => {{
  const data = JSON.parse(document.getElementById('trace-data').textContent);
  document.getElementById('title').textContent = 'orvima.trace/1 · ' + data.trace_id;
  document.getElementById('goal').textContent = data.goal ? 'goal: ' + data.goal : '';

  const s = data.summary;
  const clean = !s.chain_problems.length && !s.ordering_violations.length && !s.ungated_effects.length;
  const badge = document.getElementById('chain-badge');
  badge.className = 'badge ' + (clean ? 'ok' : 'bad');
  badge.textContent = clean ? 'CHAIN & INVARIANTS VERIFIED' : 'INTEGRITY / GATE WARNING';

  const statsEl = document.getElementById('stats');
  const cards = [
    ['Steps', s.steps],
    ['Prompts', s.prompts],
    ['Denied', s.denied],
    ['Ungated effects', s.ungated_effects.length],
    ['Chain errors', s.chain_problems.length],
    ['Events', data.event_count],
  ];
  for (const [k, v] of cards) {{
    const d = document.createElement('div');
    d.className = 'stat';
    const dk = document.createElement('div'); dk.className = 'k'; dk.textContent = k;
    const dv = document.createElement('div'); dv.className = 'v'; dv.textContent = String(v);
    d.appendChild(dk); d.appendChild(dv);
    statsEl.appendChild(d);
  }}

  const tl = document.getElementById('timeline');
  for (const step of data.timeline) {{
    const card = document.createElement('article');
    card.className = 'step';
    const head = document.createElement('div');
    head.className = 'step-head';

    const left = document.createElement('span');
    left.className = 'tool';
    left.textContent = (step.span || '') + ' · ' + (step.tool || 'unknown');

    const right = document.createElement('span');
    right.className = 'pill ' + (step.decision || '');
    const eff = step.effect ? ' · effect=' + step.effect.effect_class : '';
    const ok = step.result ? (' · verified=' + step.result.verified) : ' · held';
    right.textContent = 'gate=' + (step.decision || 'none') + eff + ok;

    head.appendChild(left);
    head.appendChild(right);
    card.appendChild(head);

    const pre = document.createElement('pre');
    pre.textContent = JSON.stringify({{
      args: step.args,
      signals: step.signals,
      approval: step.approval,
      result: step.result,
    }}, null, 2);
    card.appendChild(pre);
    tl.appendChild(card);
  }}
}})();
</script>
</body>
</html>
"""


def write_flight_recorder(trace_path: str | Path, out_path: str | Path | None = None) -> Path:
    """Read a trace JSONL file and write its single-file HTML flight recorder."""
    src = Path(trace_path)
    events = trace.read_trace(src)
    html = render_flight_recorder(events)
    dst = Path(out_path) if out_path else src.with_suffix(".html")
    dst.write_text(html, encoding="utf-8")
    return dst
