"use client";

import Link from "next/link";
import { useState } from "react";
import { ShieldCheck, Terminal, Eye, GitBranch, Check, Copy, ArrowRight, Sparkles, Lock } from "lucide-react";

type ModeTab = "mcp" | "proxy" | "hud" | "trace";
type HudDemoState = "idle" | "active" | "hold";
type InstallTab = "win" | "unix" | "mcp" | "proxy";

const MODE_CONTENT: Record<
  ModeTab,
  { label: string; title: string; subtitle: string; cmd: string; lines: { tag: string; text: string; tone?: "ok" | "warn" | "bad" | "dim" }[] }
> = {
  mcp: {
    label: "Guarded MCP",
    title: "Every MCP click crosses Sentinel before it touches Chrome.",
    subtitle: "Connect Claude, Cursor, or Copilot with `--packs core` (~28 lean tools) and `--watch` for live viewport + phone approvals.",
    cmd: "orvima mcp --packs core --watch",
    lines: [
      { tag: "CLIENT", text: "browse_navigate({ url: 'https://acme.dev/account' })", tone: "dim" },
      { tag: "GATE", text: "decision=allow  risk=safe  trace=s0001", tone: "ok" },
      { tag: "VERIFY", text: "ok=True  verified=True  url='https://acme.dev/account'", tone: "ok" },
      { tag: "CLIENT", text: "browse_click({ selector: \"button:has-text('Delete everything')\" })", tone: "dim" },
      { tag: "GATE", text: "decision=needs_human  risk=destructive  approval_id=dc26506ec164", tone: "warn" },
      { tag: "HOLD", text: "click NEVER executed -> queued to /hud and /phone", tone: "bad" },
    ],
  },
  proxy: {
    label: "Universal Proxy",
    title: "Drop-in `sudo` firewall for @playwright/mcp or any stdio MCP.",
    subtitle: "Keep your existing MCP tools. Orvima sits in the middle, evaluates every tools/call, and blocks unsafe calls before forwarding.",
    cmd: "orvima proxy -- npx @playwright/mcp@latest",
    lines: [
      { tag: "PROXY", text: "intercepting downstream stdio server: @playwright/mcp", tone: "dim" },
      { tag: "ALLOW", text: "browser_snapshot({}) -> forwarded (14ms)", tone: "ok" },
      { tag: "ALLOW", text: "browser_navigate({ url: 'https://shop.example/cart' }) -> forwarded", tone: "ok" },
      { tag: "BLOCK", text: "browser_click({ element: 'Place order' }) -> held before dispatch", tone: "bad" },
      { tag: "TRACE", text: "sha256 chain sealed: ~/.orvima/traces/20261130T-9f3a.jsonl", tone: "warn" },
    ],
  },
  hud: {
    label: "Ambient HUD",
    title: "Whisper-quiet pill when idle. One-click sudo card when it matters.",
    subtitle: "Inspired by Wispr Flow: unobtrusive desktop pill (`orvima hud` or `/hud`) that stays tiny until an agent runs or asks.",
    cmd: "orvima hud",
    lines: [
      { tag: "IDLE", text: "[ ● |||||  orvima · idle  Ctrl+K ]  (210x38px floating pill)", tone: "dim" },
      { tag: "ACTIVE", text: "[ ● |||||  summarizing HN top story... ]  (live SSE stream)", tone: "ok" },
      { tag: "HOLD", text: "[ ● browse_click · destructive -> Approve | Deny ]", tone: "warn" },
    ],
  },
  trace: {
    label: "Flight Recorder + Learn",
    title: "Explore once. Compile to a zero-token deterministic Errand.",
    subtitle: "Turn any verified `orvima.trace/1` JSONL into a single-file HTML report or a drift-checked Errand recipe.",
    cmd: "orvima trace view run.jsonl && orvima learn run.jsonl --name checkout",
    lines: [
      { tag: "AUDIT", text: "chain_problems=0  ordering_violations=0  ungated_effects=0", tone: "ok" },
      { tag: "VIEW", text: "wrote run.html (zero-CDN, textContent-only flight recorder)", tone: "dim" },
      { tag: "LEARN", text: "compiled 4 verified steps -> ~/.orvima/recipes/checkout.json", tone: "ok" },
      { tag: "REPLAY", text: "ErrandRunner: preflight drift check + 0 LLM tokens", tone: "warn" },
    ],
  },
};

const INSTALL_CMDS: Record<InstallTab, { label: string; code: string; note: string }> = {
  win: {
    label: "Windows",
    code: "irm https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.ps1 | iex",
    note: "Installs Orvima + Chromium runtime locally on 127.0.0.1.",
  },
  unix: {
    label: "macOS / Linux",
    code: "curl -fsSL https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.sh | bash",
    note: "No cloud account, no telemetry, MIT licensed.",
  },
  mcp: {
    label: "Claude / Cursor MCP",
    code: '{\n  "mcpServers": {\n    "orvima": { "command": "orvima", "args": ["mcp", "--packs", "core", "--watch"] }\n  }\n}',
    note: "Lean ~28-tool browser+firewall pack with live viewport at http://127.0.0.1:8301.",
  },
  proxy: {
    label: "Wrap @playwright/mcp",
    code: '{\n  "mcpServers": {\n    "playwright-guarded": { "command": "orvima", "args": ["proxy", "--", "npx", "@playwright/mcp@latest"] }\n  }\n}',
    note: "Keep Microsoft's Playwright MCP and add Sentinel gating + hash-chained traces.",
  },
};

export default function Home() {
  const [modeTab, setModeTab] = useState<ModeTab>("mcp");
  const [hudState, setHudState] = useState<HudDemoState>("idle");
  const [installTab, setInstallTab] = useState<InstallTab>("win");
  const [copied, setCopied] = useState(false);

  const activeMode = MODE_CONTENT[modeTab];
  const activeInstall = INSTALL_CMDS[installTab];

  function copyCode() {
    navigator.clipboard?.writeText(activeInstall.code).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div className="min-h-screen bg-[#07090d] text-[#eef2f7]">
      {/* Sticky Minimal Navbar */}
      <header className="sticky top-0 z-50 border-b border-white/10 bg-[#07090d]/80 backdrop-blur-xl">
        <nav className="mx-auto flex max-w-6xl items-center justify-between px-5 py-3.5">
          <Link href="/" className="flex items-center gap-2.5 font-mono text-sm font-bold tracking-tight">
            <span className="h-2.5 w-2.5 rounded-full bg-[#F5A524] shadow-[0_0_12px_rgba(245,165,36,0.7)]" />
            <span>orvima</span>
          </Link>
          <div className="hidden items-center gap-6 text-sm text-[#8b95a7] md:flex">
            <a href="#modes" className="transition hover:text-white">Modes</a>
            <a href="#proof" className="transition hover:text-white">Proof</a>
            <a href="#hud" className="transition hover:text-white">Ambient HUD</a>
            <a href="#install" className="transition hover:text-white">Install</a>
            <Link href="/docs" className="transition hover:text-white">Docs</Link>
          </div>
          <div className="flex items-center gap-2.5">
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-lg border border-white/15 px-3 py-1.5 font-mono text-xs text-[#eef2f7] transition hover:border-[#F5A524]"
            >
              GitHub
            </a>
            <a
              href="#install"
              className="rounded-lg bg-[#F5A524] px-3.5 py-1.5 text-xs font-semibold text-[#141004] transition hover:bg-[#ffba42]"
            >
              Get Started
            </a>
          </div>
        </nav>
      </header>

      {/* Hero */}
      <section className="relative overflow-hidden border-b border-white/10">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 -top-40 mx-auto h-96 max-w-3xl rounded-full bg-[#F5A524]/10 blur-[120px]"
        />
        <div className="mx-auto max-w-6xl px-5 pb-20 pt-20 md:pt-28">
          <div className="inline-flex items-center gap-2 rounded-full border border-[#F5A524]/30 bg-[#F5A524]/10 px-3 py-1 font-mono text-xs text-[#F5A524]">
            <Lock className="h-3.5 w-3.5" />
            <span>LOCAL-FIRST · MIT · 127.0.0.1 · REAL CHROME &amp; EDGE</span>
          </div>

          <h1 className="mt-6 max-w-4xl text-4xl font-semibold leading-[1.04] tracking-tight text-white sm:text-6xl">
            The <span className="font-mono text-[#F5A524]">sudo</span> &amp; flight recorder for browser agents.
          </h1>

          <p className="mt-6 max-w-2xl text-lg leading-relaxed text-[#9ca6b8]">
            Most browser MCPs fire a click and claim <code className="font-mono text-white">ok: true</code>. Orvima
            attaches to your real logged-in Chrome via single-tab CDP, holds risky actions behind a fail-closed{" "}
            <strong className="text-white">SentinelGate</strong>, verifies DOM expectations, and seals every step in a
            hash-chained trace.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-3">
            <a
              href="#install"
              className="inline-flex items-center gap-2 rounded-xl bg-[#F5A524] px-5 py-3 text-sm font-semibold text-[#141004] transition hover:bg-[#ffba42]"
            >
              Install Orvima <ArrowRight className="h-4 w-4" />
            </a>
            <Link
              href="/docs"
              className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/[0.03] px-5 py-3 text-sm font-semibold text-white transition hover:border-[#F5A524]"
            >
              Read CLI &amp; MCP Docs
            </Link>
          </div>

          {/* Honest Stats Strip */}
          <div className="mt-12 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              ["872", "automated tests passing"],
              ["11 / 11", "agent-loop bench pass"],
              ["5 / 5", "irreversible actions held"],
              ["0 bytes", "leave 127.0.0.1"],
            ].map(([val, label]) => (
              <div key={label} className="rounded-xl border border-white/10 bg-[#0d1017] px-4 py-3.5">
                <div className="font-mono text-xl font-bold text-[#F5A524]">{val}</div>
                <div className="mt-0.5 text-xs text-[#8b95a7]">{label}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Interactive 4-Mode Architecture Showcase */}
      <section id="modes" className="mx-auto max-w-6xl px-5 py-20">
        <div className="max-w-2xl">
          <p className="font-mono text-xs uppercase tracking-[0.2em] text-[#F5A524]">Four surfaces, one trust kernel</p>
          <h2 className="mt-3 text-3xl font-semibold tracking-tight text-white sm:text-4xl">
            Use Orvima directly, or put it in front of Playwright MCP.
          </h2>
        </div>

        <div className="mt-8 flex flex-wrap gap-2">
          {(Object.keys(MODE_CONTENT) as ModeTab[]).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setModeTab(key)}
              className={`rounded-lg px-4 py-2 font-mono text-xs font-semibold transition ${
                modeTab === key
                  ? "bg-[#F5A524] text-[#141004]"
                  : "border border-white/10 bg-[#0d1017] text-[#9ca6b8] hover:border-white/25 hover:text-white"
              }`}
            >
              {MODE_CONTENT[key].label}
            </button>
          ))}
        </div>

        <div className="mt-6 grid gap-6 lg:grid-cols-[0.9fr_1.1fr]">
          <div className="flex flex-col justify-between rounded-2xl border border-white/10 bg-[#0d1017] p-6">
            <div>
              <h3 className="text-xl font-semibold text-white">{activeMode.title}</h3>
              <p className="mt-3 text-sm leading-relaxed text-[#9ca6b8]">{activeMode.subtitle}</p>
            </div>
            <div className="mt-6 rounded-xl border border-white/10 bg-[#07090d] p-3.5 font-mono text-xs text-[#F5A524]">
              $ {activeMode.cmd}
            </div>
          </div>

          <div className="rounded-2xl border border-white/10 bg-[#090b10] p-5 font-mono text-xs leading-6">
            <div className="mb-3 flex items-center gap-1.5 border-b border-white/10 pb-3">
              <span className="h-2.5 w-2.5 rounded-full bg-[#f85149]" />
              <span className="h-2.5 w-2.5 rounded-full bg-[#F5A524]" />
              <span className="h-2.5 w-2.5 rounded-full bg-[#3fb950]" />
              <span className="ml-2 text-[#6b7480]">orvima.trace/1</span>
            </div>
            <div className="space-y-2">
              {activeMode.lines.map((line) => (
                <div key={line.text} className="flex items-start gap-2.5">
                  <span
                    className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold ${
                      line.tone === "ok"
                        ? "bg-emerald-500/15 text-emerald-400"
                        : line.tone === "warn"
                          ? "bg-[#F5A524]/15 text-[#F5A524]"
                          : line.tone === "bad"
                            ? "bg-rose-500/15 text-rose-400"
                            : "bg-white/5 text-[#8b95a7]"
                    }`}
                  >
                    {line.tag}
                  </span>
                  <span className="text-[#d6dde8]">{line.text}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Real Capture Proof + Why Orvima */}
      <section id="proof" className="border-y border-white/10 bg-[#0a0d13] py-20">
        <div className="mx-auto max-w-6xl px-5">
          <div className="grid items-center gap-10 lg:grid-cols-2">
            <div>
              <p className="font-mono text-xs uppercase tracking-[0.2em] text-[#F5A524]">Captured, not mocked</p>
              <h2 className="mt-3 text-3xl font-semibold tracking-tight text-white">
                Stops the delete click before it ever hits the page.
              </h2>
              <p className="mt-4 text-sm leading-relaxed text-[#9ca6b8]">
                Every mutating tool runs through three independent checks: Sentinel classification, hit-test occlusion +
                DOM expectation verification (`expect_url`, `expect_text`, `expect_count`), and live revalidation before
                any queued human approval is honored.
              </p>
              <div className="mt-6 grid gap-3 sm:grid-cols-2">
                {[
                  [ShieldCheck, "Fail-closed Sentinel", "Missing classifier? Refuses instead of auto-approving."],
                  [Eye, "Single-tab Raw CDP", "Attaches in ms to your daily Chrome without hanging."],
                  [Terminal, "Universal MCP Proxy", "Wrap Playwright MCP or any server with zero rewrite."],
                  [GitBranch, "Trace -> Errand", "Compile verified runs into 0-token deterministic recipes."],
                ].map(([Icon, heading, desc]) => (
                  <div key={heading as string} className="rounded-xl border border-white/10 bg-[#0d1017] p-4">
                    <Icon className="h-4 w-4 text-[#F5A524]" />
                    <div className="mt-2 text-sm font-semibold text-white">{heading as string}</div>
                    <div className="mt-1 text-xs leading-relaxed text-[#8b95a7]">{desc as string}</div>
                  </div>
                ))}
              </div>
            </div>

            <div className="overflow-hidden rounded-2xl border border-white/15 bg-[#07090d] shadow-2xl">
              <div className="flex items-center justify-between border-b border-white/10 px-4 py-2.5 font-mono text-xs text-[#8b95a7]">
                <span>live capture · refusal.gif</span>
                <span className="text-[#F5A524]">allowed=False</span>
              </div>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src="/refusal.gif" alt="Orvima SentinelGate refusing a destructive delete click" className="w-full" />
            </div>
          </div>
        </div>
      </section>

      {/* Wispr-Style Ambient HUD Preview */}
      <section id="hud" className="mx-auto max-w-6xl px-5 py-20">
        <div className="rounded-3xl border border-white/10 bg-gradient-to-b from-[#0f131c] to-[#080a0e] p-8 md:p-12">
          <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
            <div className="max-w-xl">
              <div className="inline-flex items-center gap-1.5 font-mono text-xs uppercase tracking-[0.2em] text-[#F5A524]">
                <Sparkles className="h-3.5 w-3.5" />
                <span>Ambient Desktop HUD</span>
              </div>
              <h2 className="mt-3 text-3xl font-semibold text-white">
                Whisper-quiet when idle. Instant sudo when an agent acts.
              </h2>
              <p className="mt-3 text-sm text-[#9ca6b8]">
                Run <code className="font-mono text-white">orvima hud</code> or open <code className="font-mono text-white">/hud</code>. Click a state below to preview the pill behavior:
              </p>
            </div>
            <div className="flex gap-2">
              {(["idle", "active", "hold"] as HudDemoState[]).map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setHudState(st)}
                  className={`rounded-lg px-3.5 py-2 font-mono text-xs font-semibold capitalize transition ${
                    hudState === st
                      ? "bg-[#F5A524] text-[#141004]"
                      : "border border-white/15 bg-[#090b10] text-[#9ca6b8] hover:text-white"
                  }`}
                >
                  {st}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-10 flex min-h-[160px] flex-col items-center justify-end rounded-2xl border border-white/10 bg-[#05070a] p-6">
            {hudState === "hold" && (
              <div className="mb-3 w-full max-w-sm rounded-2xl border border-[#F5A524]/45 bg-[#0e121a] p-4 shadow-2xl">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-white">browse_click</span>
                  <span className="rounded-full bg-rose-500/20 px-2 py-0.5 font-mono text-[10px] font-bold uppercase text-rose-400">
                    destructive
                  </span>
                </div>
                <p className="mt-2 text-xs text-[#9ca6b8]">Target: &quot;Delete everything in account&quot; on acme.dev</p>
                <div className="mt-3 flex gap-2">
                  <span className="flex-1 rounded-lg bg-[#F5A524] py-1.5 text-center text-xs font-semibold text-[#141004]">
                    Approve
                  </span>
                  <span className="flex-1 rounded-lg bg-rose-500 py-1.5 text-center text-xs font-semibold text-white">
                    Deny
                  </span>
                </div>
              </div>
            )}

            <div
              className={`inline-flex h-10 items-center gap-3 rounded-full border px-4 shadow-xl transition-all ${
                hudState === "hold"
                  ? "border-rose-500/60 bg-[#0e121a]"
                  : hudState === "active"
                    ? "border-[#F5A524]/50 bg-[#0e121a]"
                    : "border-white/15 bg-[#0b0d12]/90"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  hudState === "hold"
                    ? "animate-pulse bg-[#F5A524]"
                    : hudState === "active"
                      ? "bg-emerald-400"
                      : "bg-[#F5A524]/60"
                }`}
              />
              <span className="flex items-center gap-0.5">
                {[1, 2, 3, 4, 5].map((bar) => (
                  <span
                    key={bar}
                    className={`w-0.5 rounded-full transition-all ${
                      hudState === "active" ? "h-3.5 bg-[#F5A524]" : "h-1.5 bg-white/35"
                    }`}
                  />
                ))}
              </span>
              <span className="font-mono text-xs text-[#d6dde8]">
                {hudState === "idle"
                  ? "orvima · idle"
                  : hudState === "active"
                    ? "reading acme.dev · step 3"
                    : "hold: browse_click (destructive)"}
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Install */}
      <section id="install" className="mx-auto max-w-6xl px-5 pb-24 pt-4">
        <div className="rounded-3xl border border-white/10 bg-[#0d1017] p-6 md:p-10">
          <h2 className="text-3xl font-semibold text-white">Run locally in 30 seconds.</h2>
          <p className="mt-2 text-sm text-[#9ca6b8]">
            Runs against your own browser on <code className="font-mono text-white">127.0.0.1</code>. No cloud keys required.
          </p>

          <div className="mt-6 flex flex-wrap gap-2">
            {(Object.keys(INSTALL_CMDS) as InstallTab[]).map((k) => (
              <button
                key={k}
                type="button"
                onClick={() => setInstallTab(k)}
                className={`rounded-lg px-3.5 py-2 font-mono text-xs font-semibold transition ${
                  installTab === k
                    ? "bg-[#F5A524] text-[#141004]"
                    : "border border-white/10 bg-[#07090d] text-[#9ca6b8] hover:text-white"
                }`}
              >
                {INSTALL_CMDS[k].label}
              </button>
            ))}
          </div>

          <div className="mt-4 flex items-start justify-between gap-4 rounded-xl border border-white/10 bg-[#07090d] p-4">
            <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-[#eef2f7]">{activeInstall.code}</pre>
            <button
              type="button"
              onClick={copyCode}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-white/15 px-3 py-1.5 font-mono text-xs text-white transition hover:border-[#F5A524]"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
          </div>
          <p className="mt-3 text-xs text-[#8b95a7]">{activeInstall.note}</p>
        </div>
      </section>

      <footer className="border-t border-white/10 bg-[#05070a] py-10">
        <div className="mx-auto flex max-w-6xl flex-col justify-between gap-4 px-5 text-xs text-[#8b95a7] sm:flex-row sm:items-center">
          <div>orvima · MIT licensed · local-first browser runtime &amp; MCP firewall</div>
          <div className="flex gap-5">
            <Link href="/docs" className="hover:text-white">Docs</Link>
            <a href="https://github.com/Sachitt-AV-08/orvima" target="_blank" rel="noopener noreferrer" className="hover:text-white">
              GitHub
            </a>
            <a href="mailto:sachitt@orvima.in" className="hover:text-white">sachitt@orvima.in</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
