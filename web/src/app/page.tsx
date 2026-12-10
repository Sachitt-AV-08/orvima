"use client";

import Link from "next/link";
import { useState } from "react";
import { ShieldCheck, Terminal, Eye, GitBranch, Check, Copy, ArrowRight, AlertTriangle } from "lucide-react";

type ModeTab = "mcp" | "proxy" | "hud" | "trace";
type HudDemoState = "idle" | "active" | "hold";
type InstallTab = "win" | "unix" | "mcp" | "proxy";
type HeroGateState = "holding" | "denied" | "approved";

const MODE_CONTENT: Record<
  ModeTab,
  {
    label: string;
    title: string;
    subtitle: string;
    cmd: string;
    lines: { tag: string; text: string; tone?: "ok" | "warn" | "bad" | "dim" }[];
  }
> = {
  mcp: {
    label: "Guarded MCP",
    title: "Every browser click crosses Sentinel before dispatch",
    subtitle:
      "Connect Claude, Cursor, or Codex with --packs core for a lean toolset and a live watch window on loopback.",
    cmd: "orvima mcp --packs core --watch",
    lines: [
      { tag: "CLIENT", text: "browse_navigate({ url: 'https://shop.example/account' })", tone: "dim" },
      { tag: "GATE", text: "decision=allow risk=safe trace=s0001", tone: "ok" },
      { tag: "VERIFY", text: "ok=True verified=True url='https://shop.example/account'", tone: "ok" },
      { tag: "CLIENT", text: "browse_click({ selector: \"button:has-text('Delete everything')\" })", tone: "dim" },
      { tag: "GATE", text: "decision=needs_human risk=destructive approval_id=dc26506ec164", tone: "warn" },
      { tag: "HOLD", text: "click stopped before dispatch and queued to /hud and /phone", tone: "bad" },
    ],
  },
  proxy: {
    label: "Universal Proxy",
    title: "Put Sentinel in front of Playwright MCP with one command",
    subtitle:
      "Keep your existing MCP server. Orvima intercepts every tools/call, gates risky mutations, and records a sealed trace.",
    cmd: "orvima proxy -- npx @playwright/mcp@latest",
    lines: [
      { tag: "PROXY", text: "intercepting downstream stdio server: @playwright/mcp", tone: "dim" },
      { tag: "ALLOW", text: "browser_snapshot({}) forwarded in 14ms", tone: "ok" },
      { tag: "ALLOW", text: "browser_navigate({ url: 'https://shop.example/cart' }) forwarded", tone: "ok" },
      { tag: "BLOCK", text: "browser_click({ element: 'Place order' }) held before dispatch", tone: "bad" },
      { tag: "TRACE", text: "sha256 chain sealed locally under ~/.orvima/traces", tone: "warn" },
    ],
  },
  hud: {
    label: "Desktop App and HUD",
    title: "Full browser IDE plus a quiet capsule pill on your screen",
    subtitle:
      "Launch orvima app for the IDE studio (Errands, Sentinel Lab, Traces) or orvima jarvis for the floating desktop pill.",
    cmd: "orvima app --hud",
    lines: [
      { tag: "IDLE", text: "orvima idle capsule floating bottom-center", tone: "dim" },
      { tag: "ACTIVE", text: "streaming verified session steps to IDE timeline", tone: "ok" },
      { tag: "HOLD", text: "hold: browse_click (destructive) waiting on Approve or Deny", tone: "warn" },
    ],
  },
  trace: {
    label: "Trace and Errands",
    title: "Explore once and compile into a deterministic recipe",
    subtitle:
      "Convert any verified orvima.trace/1 JSONL into a zero-token Errand recipe with preflight drift checks.",
    cmd: "orvima trace view run.jsonl && orvima learn run.jsonl --name checkout",
    lines: [
      { tag: "AUDIT", text: "chain_problems=0 ordering_violations=0 ungated_effects=0", tone: "ok" },
      { tag: "VIEW", text: "wrote static single-file flight recorder html", tone: "dim" },
      { tag: "LEARN", text: "compiled verified steps into ~/.orvima/recipes/checkout.json", tone: "ok" },
      { tag: "REPLAY", text: "ErrandRunner: preflight drift check with zero LLM tokens", tone: "warn" },
    ],
  },
};

const INSTALL_CMDS: Record<InstallTab, { label: string; code: string; note: string }> = {
  win: {
    label: "Windows",
    code: "irm https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.ps1 | iex",
    note: "Installs Orvima locally on 127.0.0.1 against Chrome or Edge.",
  },
  unix: {
    label: "macOS / Linux",
    code: "curl -fsSL https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.sh | bash",
    note: "MIT licensed, loopback-first, no cloud account required.",
  },
  mcp: {
    label: "Claude / Cursor MCP",
    code: '{\n  "mcpServers": {\n    "orvima": { "command": "orvima", "args": ["mcp", "--packs", "core", "--watch"] }\n  }\n}',
    note: "Lean browser and firewall pack with a live local watch dashboard.",
  },
  proxy: {
    label: "Wrap Playwright MCP",
    code: '{\n  "mcpServers": {\n    "playwright-guarded": { "command": "orvima", "args": ["proxy", "--", "npx", "@playwright/mcp@latest"] }\n  }\n}',
    note: "Add Sentinel gating and hash-chained traces in front of Microsoft Playwright MCP.",
  },
};

const COMPARISON_ROWS: { cap: string; raw: string; orvima: string }[] = [
  {
    cap: "Logged-in Chrome attach",
    raw: "Enumerates every tab and worker via connect_over_cdp, which stalls on real profiles",
    orvima: "Single-tab raw WebSocket attach in milliseconds with occlusion recovery",
  },
  {
    cap: "Risk and sudo gate",
    raw: "Deletes, submissions, and checkouts fire without hesitation",
    orvima: "Fail-closed SentinelGate holds risky mutations before dispatch",
  },
  {
    cap: "Mutation verification",
    raw: "Reports success even when a click hit nothing or input failed to stick",
    orvima: "Checks URL, text expectations, and contenteditable DOM mutations",
  },
  {
    cap: "Replay and traces",
    raw: "Re-spends LLM tokens on every run without a cryptographic log",
    orvima: "Hash-chained traces compiled into zero-token drift-checked Errands",
  },
];

export default function Home() {
  const [modeTab, setModeTab] = useState<ModeTab>("mcp");
  const [hudState, setHudState] = useState<HudDemoState>("idle");
  const [installTab, setInstallTab] = useState<InstallTab>("win");
  const [heroGate, setHeroGate] = useState<HeroGateState>("holding");
  const [heroCopied, setHeroCopied] = useState(false);
  const [copied, setCopied] = useState(false);

  const activeMode = MODE_CONTENT[modeTab];
  const activeInstall = INSTALL_CMDS[installTab];

  function copyQuick() {
    navigator.clipboard?.writeText("orvima mcp --packs core --watch").catch(() => {});
    setHeroCopied(true);
    setTimeout(() => setHeroCopied(false), 1500);
  }

  function copyCode() {
    navigator.clipboard?.writeText(activeInstall.code).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div className="min-h-screen bg-background text-fg">
      <header className="sticky top-0 z-50 border-b border-line bg-background">
        <nav className="mx-auto flex max-w-6xl items-center justify-between px-5 py-3">
          <Link href="/" className="flex items-center gap-2 text-sm font-semibold tracking-tight text-fg">
            <span className="h-2 w-2 rounded-full bg-accent" />
            <span>orvima</span>
          </Link>
          <div className="hidden items-center gap-6 text-sm text-fg-dim md:flex">
            <a href="#modes" className="transition-colors hover:text-fg">Architecture</a>
            <a href="#compare" className="transition-colors hover:text-fg">Comparison</a>
            <a href="#proof" className="transition-colors hover:text-fg">Proof</a>
            <a href="#hud" className="transition-colors hover:text-fg">Ambient HUD</a>
            <Link href="/chat" className="transition-colors hover:text-fg">Orvima Chat</Link>
            <Link href="/ide" className="transition-colors hover:text-fg">Workbench IDE</Link>
            <Link href="/docs" className="transition-colors hover:text-fg">Docs</Link>
          </div>
          <div className="flex items-center gap-2">
            <Link
              href="/chat"
              className="rounded-lg border border-line bg-bg-soft px-3 py-1.5 text-xs font-medium text-fg transition-colors hover:border-line-bright"
            >
              Orvima Chat
            </Link>
            <Link
              href="/ide"
              className="rounded-lg border border-line bg-bg-soft px-3 py-1.5 text-xs font-medium text-fg transition-colors hover:border-line-bright"
            >
              Open IDE
            </Link>
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-lg border border-line bg-bg-soft px-3 py-1.5 text-xs font-medium text-fg-dim transition-colors hover:border-line-bright hover:text-fg"
            >
              GitHub
            </a>
            <a
              href="#install"
              className="rounded-lg bg-accent px-3.5 py-1.5 text-xs font-semibold text-accent-ink transition-opacity hover:opacity-90"
            >
              Install
            </a>
          </div>
        </nav>
      </header>

      <main>
        <section className="border-b border-line">
          <div className="mx-auto grid max-w-6xl items-center gap-12 px-5 pb-16 pt-14 md:pb-20 md:pt-20 lg:grid-cols-[1.05fr_0.95fr]">
            <div>
              <p className="text-xs font-medium text-fg-faint">Local-first browser runtime and MCP firewall</p>

              <h1 className="mt-4 text-4xl font-semibold leading-tight tracking-tight text-fg sm:text-5xl">
                The sudo gate for browser agents
              </h1>

              <p className="mt-4 max-w-xl text-base leading-relaxed text-fg-dim">
                Hold risky clicks locally and verify every DOM change before dispatch.
              </p>

              <div className="mt-6 flex max-w-md items-center justify-between gap-2 rounded-xl border border-line-bright bg-bg-soft px-3.5 py-2.5 font-mono text-xs">
                <span className="truncate text-fg">
                  <span className="text-accent">$</span> orvima mcp --packs core --watch
                </span>
                <button
                  type="button"
                  onClick={copyQuick}
                  className="inline-flex shrink-0 items-center gap-1 rounded-md border border-line bg-card px-2.5 py-1 text-xs text-fg-dim transition-colors hover:border-line-bright hover:text-fg"
                >
                  {heroCopied ? <Check className="h-3.5 w-3.5 text-good" /> : <Copy className="h-3.5 w-3.5" />}
                  <span>{heroCopied ? "Copied" : "Copy"}</span>
                </button>
              </div>

              <div className="mt-6 flex flex-wrap items-center gap-3">
                <a
                  href="#install"
                  className="inline-flex items-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-semibold text-accent-ink transition-opacity hover:opacity-90"
                >
                  <span>Get started</span>
                  <ArrowRight className="h-4 w-4" />
                </a>
                <Link
                  href="/docs"
                  className="inline-flex items-center gap-2 rounded-xl border border-line-bright bg-bg-soft px-5 py-2.5 text-sm font-medium text-fg transition-colors hover:border-fg-dim"
                >
                  CLI and MCP docs
                </Link>
              </div>
            </div>

            <div className="overflow-hidden rounded-2xl border border-line-bright bg-card">
              <div className="flex items-center justify-between border-b border-line bg-bg-soft px-4 py-2.5 text-xs">
                <span className="font-mono text-fg-dim">127.0.0.1:8301</span>
                <span
                  className={`rounded-full border px-2 py-0.5 font-mono text-xs font-medium ${
                    heroGate === "holding"
                      ? "border-accent text-accent"
                      : heroGate === "denied"
                        ? "border-danger text-danger"
                        : "border-good text-good"
                  }`}
                >
                  {heroGate === "holding"
                    ? "awaiting human"
                    : heroGate === "denied"
                      ? "blocked before dispatch"
                      : "approved once"}
                </span>
              </div>

              <div className="space-y-2.5 p-4 font-mono text-xs">
                <div className="flex items-center justify-between rounded-lg border border-line bg-bg-soft px-3 py-2">
                  <span className="text-fg-dim">1. browse_navigate(&quot;portal.example/account&quot;)</span>
                  <span className="text-good">verified=true</span>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-line bg-bg-soft px-3 py-2">
                  <span className="text-fg-dim">2. browse_snapshot(interactive=true)</span>
                  <span className="text-good">14 refs</span>
                </div>

                <div className="rounded-xl border border-accent bg-bg-soft p-3.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 font-semibold text-fg">
                      <AlertTriangle className="h-3.5 w-3.5 text-accent" />
                      <span>3. browse_click(&quot;Delete everything&quot;)</span>
                    </span>
                    <span className="rounded border border-danger px-1.5 py-0.5 text-xs font-medium text-danger">
                      destructive
                    </span>
                  </div>
                  <p className="mt-2 font-sans text-xs text-fg-dim">
                    {heroGate === "holding"
                      ? "SentinelGate stopped this mutation before dispatch. Test the loopback gate:"
                      : heroGate === "denied"
                        ? "Action refused before touching the browser tab. Trace hash sealed."
                        : "Human approved via local loopback gate. Verified and sealed."}
                  </p>

                  <div className="mt-3 flex gap-2 font-sans">
                    {heroGate === "holding" ? (
                      <>
                        <button
                          type="button"
                          onClick={() => setHeroGate("denied")}
                          className="flex-1 rounded-lg border border-danger bg-background py-1.5 text-xs font-semibold text-danger transition-colors hover:bg-danger hover:text-fg"
                        >
                          Deny and seal
                        </button>
                        <button
                          type="button"
                          onClick={() => setHeroGate("approved")}
                          className="flex-1 rounded-lg bg-accent py-1.5 text-xs font-semibold text-accent-ink transition-opacity hover:opacity-90"
                        >
                          Approve once
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setHeroGate("holding")}
                        className="rounded-lg border border-line-bright bg-background px-3 py-1.5 text-xs font-medium text-fg transition-colors hover:border-accent"
                      >
                        Reset demo
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="mx-auto max-w-6xl px-5 pb-12">
            <div className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-line bg-line sm:grid-cols-4">
              {[
                ["890", "automated tests passing"],
                ["11 / 11", "agent-loop bench pass"],
                ["5 / 5", "irreversible actions held"],
                ["0 bytes", "leave 127.0.0.1"],
              ].map(([val, label]) => (
                <div key={label} className="bg-bg-soft px-5 py-4">
                  <div className="font-mono text-2xl font-semibold tabular-nums text-accent">{val}</div>
                  <div className="mt-0.5 text-xs text-fg-dim">{label}</div>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section id="modes" className="mx-auto max-w-6xl px-5 py-20">
          <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
            <div className="max-w-2xl">
              <p className="text-xs font-medium text-accent">Four surfaces, one kernel</p>
              <h2 className="mt-2 text-3xl font-semibold tracking-tight text-fg sm:text-4xl">
                Use Orvima directly or place it in front of Playwright MCP
              </h2>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {(Object.keys(MODE_CONTENT) as ModeTab[]).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setModeTab(key)}
                  className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
                    modeTab === key
                      ? "bg-accent text-accent-ink"
                      : "border border-line bg-bg-soft text-fg-dim hover:border-line-bright hover:text-fg"
                  }`}
                >
                  {MODE_CONTENT[key].label}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-7 grid gap-px overflow-hidden rounded-2xl border border-line bg-line lg:grid-cols-[0.9fr_1.1fr]">
            <div className="flex flex-col justify-between bg-card p-7">
              <div>
                <h3 className="text-xl font-semibold text-fg">{activeMode.title}</h3>
                <p className="mt-3 text-sm leading-relaxed text-fg-dim">{activeMode.subtitle}</p>
              </div>
              <div className="mt-8 rounded-xl border border-line bg-background p-3.5 font-mono text-xs text-accent">
                $ {activeMode.cmd}
              </div>
            </div>

            <div className="bg-bg-soft p-6 text-xs leading-6">
              <div className="mb-3.5 flex items-center justify-between border-b border-line pb-3">
                <span className="text-fg-dim">Trace stream</span>
                <span className="text-fg-faint">Fail-closed</span>
              </div>
              <div className="space-y-2.5 font-mono">
                {activeMode.lines.map((line) => (
                  <div key={line.text} className="flex items-start gap-2.5">
                    <span
                      className={`shrink-0 rounded border px-1.5 py-0.5 text-xs font-semibold ${
                        line.tone === "ok"
                          ? "border-good text-good"
                          : line.tone === "warn"
                            ? "border-accent text-accent"
                            : line.tone === "bad"
                              ? "border-danger text-danger"
                              : "border-line text-fg-faint"
                      }`}
                    >
                      {line.tag}
                    </span>
                    <span className="text-fg">{line.text}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>

        <section id="compare" className="border-y border-line bg-bg-soft py-20">
          <div className="mx-auto max-w-6xl px-5">
            <div className="max-w-2xl">
              <p className="text-xs font-medium text-accent">Why not raw browser MCPs</p>
              <h2 className="mt-2 text-3xl font-semibold tracking-tight text-fg">
                Built for daily logged-in browsers
              </h2>
            </div>

            <div className="mt-8 overflow-x-auto rounded-2xl border border-line bg-card">
              <table className="w-full border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-line bg-bg-soft text-xs font-semibold text-fg-dim">
                    <th className="px-5 py-3.5">Capability</th>
                    <th className="px-5 py-3.5">Playwright MCP or raw CDP</th>
                    <th className="px-5 py-3.5 text-accent">Orvima runtime</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {COMPARISON_ROWS.map((row) => (
                    <tr key={row.cap} className="align-top">
                      <td className="whitespace-nowrap px-5 py-4 font-medium text-fg">{row.cap}</td>
                      <td className="px-5 py-4 text-fg-dim">{row.raw}</td>
                      <td className="px-5 py-4 text-fg">{row.orvima}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        <section id="proof" className="py-20">
          <div className="mx-auto max-w-6xl px-5">
            <div className="grid items-center gap-10 lg:grid-cols-2">
              <div>
                <p className="text-xs font-medium text-accent">Captured from real runs</p>
                <h2 className="mt-2 text-3xl font-semibold tracking-tight text-fg">
                  Stops destructive clicks before they hit the DOM
                </h2>
                <p className="mt-4 text-sm leading-relaxed text-fg-dim">
                  Every mutating call clears Sentinel classification, hit-test occlusion and DOM expectation checks, plus
                  live page-hash revalidation before any human approval is honored.
                </p>

                <div className="mt-7 grid gap-px overflow-hidden rounded-2xl border border-line bg-line sm:grid-cols-2">
                  {[
                    [ShieldCheck, "Fail-closed Sentinel", "Missing classifier holds instead of auto-approving."],
                    [Eye, "Single-tab raw CDP", "Attaches in ms to Chrome without hanging on extensions."],
                    [Terminal, "Universal MCP proxy", "Wrap Playwright MCP with one CLI command."],
                    [GitBranch, "Trace to Errand", "Compile verified runs into zero-token replay recipes."],
                  ].map(([Icon, heading, desc]) => (
                    <div key={heading as string} className="bg-card p-4">
                      <Icon className="h-4 w-4 text-accent" />
                      <div className="mt-2 text-sm font-semibold text-fg">{heading as string}</div>
                      <div className="mt-1 text-xs leading-relaxed text-fg-dim">{desc as string}</div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-4">
                <div className="overflow-hidden rounded-2xl border border-line-bright bg-card">
                  <div className="flex items-center justify-between border-b border-line bg-bg-soft px-4 py-2.5 font-mono text-xs text-fg-dim">
                    <span>refusal.gif</span>
                    <span className="text-accent">allowed=False</span>
                  </div>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src="/refusal.gif" alt="Orvima SentinelGate refusing a destructive delete click" className="w-full" />
                </div>

                <div className="overflow-hidden rounded-2xl border border-line bg-card">
                  <div className="flex items-center justify-between border-b border-line bg-bg-soft px-4 py-2 text-xs text-fg-dim">
                    <span>Interactive Hairline checkpoint diagram</span>
                    <a href="/hairline-gate.html?theme=dark" className="text-accent hover:underline">
                      Open standalone
                    </a>
                  </div>
                  <iframe
                    src="/hairline-gate.html?theme=dark"
                    title="Interactive Hairline isometric Sentinel checkpoint figure"
                    className="h-72 w-full border-0 bg-background"
                  />
                </div>
              </div>
            </div>
          </div>
        </section>

        <section id="hud" className="mx-auto max-w-6xl px-5 pb-20">
          <div className="rounded-3xl border border-line bg-card p-8 md:p-11">
            <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
              <div className="max-w-xl">
                <p className="text-xs font-medium text-accent">Ambient desktop pill</p>
                <h2 className="mt-2 text-3xl font-semibold text-fg">
                  Quiet capsule when idle, instant control on hold
                </h2>
                <p className="mt-3 text-sm text-fg-dim">
                  Run <code className="font-mono text-fg">orvima jarvis</code> or{" "}
                  <code className="font-mono text-fg">orvima hud</code> on desktop:
                </p>
              </div>
              <div className="flex gap-1.5">
                {(["idle", "active", "hold"] as HudDemoState[]).map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setHudState(st)}
                    className={`rounded-lg px-3.5 py-2 text-xs font-semibold capitalize transition-colors ${
                      hudState === st
                        ? "bg-accent text-accent-ink"
                        : "border border-line bg-bg-soft text-fg-dim hover:text-fg"
                    }`}
                  >
                    {st}
                  </button>
                ))}
              </div>
            </div>

            <div className="mt-8 flex min-h-44 flex-col items-center justify-end rounded-2xl border border-line bg-background p-6">
              {hudState === "hold" && (
                <div className="mb-3 w-full max-w-sm rounded-2xl border border-accent bg-bg-soft p-4">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-semibold text-fg">browse_click</span>
                    <span className="rounded border border-danger px-2 py-0.5 text-xs font-medium text-danger">
                      destructive
                    </span>
                  </div>
                  <p className="mt-2 text-xs text-fg-dim">Target: Delete everything in account</p>
                  <div className="mt-3 flex gap-2">
                    <span className="flex-1 rounded-lg bg-accent py-1.5 text-center text-xs font-semibold text-accent-ink">
                      Approve
                    </span>
                    <span className="flex-1 rounded-lg bg-danger py-1.5 text-center text-xs font-semibold text-fg">
                      Deny
                    </span>
                  </div>
                </div>
              )}

              <div
                className={`inline-flex h-10 items-center gap-3 rounded-full border px-4 transition-colors ${
                  hudState === "hold"
                    ? "border-danger bg-bg-soft"
                    : hudState === "active"
                      ? "border-accent bg-bg-soft"
                      : "border-line-bright bg-bg-soft"
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    hudState === "hold"
                      ? "motion-safe:animate-pulse bg-accent"
                      : hudState === "active"
                        ? "bg-good"
                        : "bg-accent-dim"
                  }`}
                />
                <span className="flex items-center gap-0.5">
                  {[1, 2, 3, 4, 5].map((bar) => (
                    <span
                      key={bar}
                      className={`w-0.5 rounded-full transition-colors ${
                        hudState === "active" ? "h-3.5 bg-accent" : "h-1.5 bg-fg-faint"
                      }`}
                    />
                  ))}
                </span>
                <span className="font-mono text-xs text-fg">
                  {hudState === "idle"
                    ? "orvima: idle"
                    : hudState === "active"
                      ? "reading portal step 3"
                      : "hold: browse_click (destructive)"}
                </span>
              </div>
            </div>
          </div>
        </section>

        <section id="install" className="mx-auto max-w-6xl px-5 pb-24">
          <div className="rounded-3xl border border-line bg-card p-7 md:p-10">
            <p className="text-xs font-medium text-accent">Local install</p>
            <h2 className="mt-2 text-3xl font-semibold text-fg">Run on 127.0.0.1 in 30 seconds</h2>
            <p className="mt-2 text-sm text-fg-dim">
              Connects directly to your Chrome or Edge profile with zero cloud keys required.
            </p>

            <div className="mt-6 flex flex-wrap gap-2">
              {(Object.keys(INSTALL_CMDS) as InstallTab[]).map((k) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setInstallTab(k)}
                  className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
                    installTab === k
                      ? "bg-accent text-accent-ink"
                      : "border border-line bg-background text-fg-dim hover:text-fg"
                  }`}
                >
                  {INSTALL_CMDS[k].label}
                </button>
              ))}
            </div>

            <div className="mt-4 flex items-start justify-between gap-4 rounded-xl border border-line bg-background p-4">
              <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-fg">{activeInstall.code}</pre>
              <button
                type="button"
                onClick={copyCode}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-line-bright px-3 py-1.5 text-xs font-medium text-fg transition-colors hover:border-accent"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-good" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copied ? "Copied" : "Copy"}</span>
              </button>
            </div>
            <p className="mt-3 text-xs text-fg-dim">{activeInstall.note}</p>
          </div>
        </section>
      </main>

      <footer className="border-t border-line bg-bg-soft py-10">
        <div className="mx-auto flex max-w-6xl flex-col justify-between gap-4 px-5 text-xs text-fg-dim sm:flex-row sm:items-center">
          <div>Orvima MIT licensed local browser runtime and MCP firewall</div>
          <div className="flex gap-5">
            <Link href="/docs" className="hover:text-fg">Docs</Link>
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-fg"
            >
              GitHub
            </a>
            <a href="mailto:sachitt@orvima.in" className="hover:text-fg">sachitt@orvima.in</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
