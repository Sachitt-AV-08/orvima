"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowRight, Check, Copy, Eye, GitBranch, Menu, ShieldCheck, Terminal, X } from "lucide-react";

type HeroTab = "gate" | "pixel" | "errand";
type SurfaceId = "mcp" | "android" | "proxy" | "errands";
type ArenaId = "privacy" | "cost" | "safety" | "scope";
type HudDemoState = "idle" | "active" | "hold";
type InstallTab = "win" | "unix" | "mcp" | "apk";

const HERO_MODES: Record<
  HeroTab,
  {
    label: string;
    targetNode: string;
    rows: [string, string, "good" | "hold"][];
    holdText: string;
    canAct: boolean;
  }
> = {
  gate: {
    label: "sentinel hold",
    targetNode: "Chrome",
    rows: [
      ["ATTACH", "Attached logged-in Chrome tab in 11ms", "good"],
      ["VERIFY", "browse_fill('#email', 'ops@orvima.in') -> verified=true", "good"],
      ["HOLD", "browse_click('Delete workspace') -> risk=destructive", "hold"],
    ],
    holdText: "Stopped pre-dispatch at SentinelGate.",
    canAct: true,
  },
  pixel: {
    label: "android 2fa",
    targetNode: "Pixel",
    rows: [
      ["DAEMON", "OrvimaAccessibilityService connected over WS", "good"],
      ["NOTIF", "Read SMS OTP 849210 via OrvimaNotificationService", "good"],
      ["HOLD", "android_tap('Confirm Payout') awaiting human hold", "hold"],
    ],
    holdText: "Zero USB cable / zero Developer Mode required.",
    canAct: true,
  },
  errand: {
    label: "0-tok errand",
    targetNode: "Recipe",
    rows: [
      ["MATCH", "Loaded compiled Errand 'daily-invoice-sync'", "good"],
      ["CHECK", "Preflight DOM checksum matched · drift=0", "good"],
      ["REPLAY", "Completed 7 steps in 1.12s · 0 LLM tokens", "good"],
    ],
    holdText: "Hash-chained trace sealed locally to disk.",
    canAct: false,
  },
};

const SURFACES: {
  id: SurfaceId;
  name: string;
  badge: string;
  short: string;
  title: string;
  desc: string;
  cmd: string;
  trace: [string, string, "good" | "hold"][];
}[] = [
  {
    id: "mcp",
    name: "Guarded MCP",
    badge: "22 tools",
    short: "Attach real Chrome behind SentinelGate",
    title: "Every browser mutation verified before dispatch",
    desc: "Drop into Claude, Cursor, or Codex with --packs core --watch. Reuses your real Chrome cookies while holding outward and destructive clicks.",
    cmd: "$ orvima mcp --packs core --watch",
    trace: [
      ["ATTACH", "Single-tab raw WebSocket attach (12ms)", "good"],
      ["GATE", "browse_click('Submit order') -> needs_human", "hold"],
      ["SEAL", "SHA-256 chain written locally to ~/.orvima/traces", "good"],
    ],
  },
  {
    id: "android",
    name: "Android Brain",
    badge: "no dev mode",
    short: "Drive any phone via Accessibility APK",
    title: "Full OS, notifications, and app control over WS",
    desc: "Install app-debug.apk, enable Accessibility once, and let Gemini, Claude, or Bhaasm launch apps, read OTPs, and automate UI safely.",
    cmd: '$ orvima android goal "Play Rick Roll on YouTube"',
    trace: [
      ["DAEMON", "OrvimaAccessibilityService bound (zero ADB USB)", "good"],
      ["OPEN", "android_open_app('YouTube') -> ok=True", "good"],
      ["VERIFY", "Multi-window snapshot confirmed playback", "good"],
    ],
  },
  {
    id: "proxy",
    name: "Universal Proxy",
    badge: "1-line wrap",
    short: "Wrap Playwright MCP with Sentinel",
    title: "Firewall any external MCP server instantly",
    desc: "Keep your existing Playwright or community MCP tools while intercepting dangerous calls and redacting tokens before traces hit disk.",
    cmd: "$ orvima proxy -- npx @playwright/mcp@latest",
    trace: [
      ["PROXY", "Intercepting @playwright/mcp stdio frames", "good"],
      ["HOLD", "browser_click('Delete account') held pre-dispatch", "hold"],
      ["AUDIT", "chain_problems=0 · ungated_effects=0", "good"],
    ],
  },
  {
    id: "errands",
    name: "0-Token Errands",
    badge: "$0 replay",
    short: "Compile runs into drift-checked recipes",
    title: "Explore once with LLM, replay forever at zero tokens",
    desc: "Turn any verified trace into a deterministic Errand with DOM preflight guards—waking an LLM only if a selector drifts.",
    cmd: "$ orvima learn run.jsonl --name checkout && orvima errand run checkout",
    trace: [
      ["LEARN", "Compiled 8 verified actions -> checkout.json", "good"],
      ["CHECK", "Preflight selector & URL checks passed", "good"],
      ["REPLAY", "Completed workflow in 0.9s · 0 LLM tokens", "good"],
    ],
  },
];

const ARENA: Record<ArenaId, [string, string, string[]][]> = {
  privacy: [
    [
      "Generic Cloud / Browser Wrappers",
      "telemetry on by default",
      [
        "PostHog telemetry enabled unless opt-out flags are manually configured",
        "Task prompts, URLs & answers can route outside your host",
        "Cloud runners store session traces off-machine",
      ],
    ],
    [
      "Orvima Runtime",
      "strict 127.0.0.1",
      [
        "Zero outbound telemetry endpoints — nothing leaves localhost",
        "Real logged-in Chrome cookies stay purely on disk",
        "Local SHA-256 hash-chained JSONL audit logs",
      ],
    ],
  ],
  cost: [
    [
      "Generic Cloud / Browser Wrappers",
      "llm tokens every run",
      [
        "Re-pays vision & planner LLM tokens on repeat runs",
        "No automatic deterministic trace-to-recipe compiler",
        "Hosted parallel cloud bills per browser-hour",
      ],
    ],
    [
      "Orvima Runtime",
      "0-token errands + local gpu",
      [
        "Explore once, compile trace into deterministic Errands",
        "Offline Ollama / RTX 5070 / Pi 4B Bhaasm support",
        "Only wakes frontier models on actual DOM drift",
      ],
    ],
  ],
  safety: [
    [
      "Generic Cloud / Browser Wrappers",
      "direct click dispatch",
      [
        "Model clicks execute immediately without hold policies",
        "Prompt injection on untrusted DOM risks outward mutations",
        "No unified mobile/desktop human approval queue",
      ],
    ],
    [
      "Orvima Runtime",
      "fail-closed sentinel",
      [
        "Stops outward & destructive actions pre-dispatch",
        "Native /hud capsule, Chat Hold card & Android Queue",
        "Works across Chrome, Remote PC, and Android APK",
      ],
    ],
  ],
  scope: [
    [
      "Generic Cloud / Browser Wrappers",
      "browser tab only",
      [
        "Stops at the browser viewport edge",
        "No native Android accessibility or notification bridge",
        "No AnyDesk-style PC/Pi desktop screen brain",
      ],
    ],
    [
      "Orvima Runtime",
      "cross-device brain",
      [
        "Single kernel orchestrates Chrome + Desktop + Android",
        "No-Dev-Mode APK reads 2FA notifications directly",
        "Outbound orvima node streams Pi or Linux desktops",
      ],
    ],
  ],
};

const INSTALL_CMDS: Record<InstallTab, { label: string; code: string; note: string }> = {
  win: {
    label: "windows",
    code: "irm https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.ps1 | iex",
    note: "Installs Orvima locally on 127.0.0.1 against Chrome or Edge.",
  },
  unix: {
    label: "mac / linux",
    code: "curl -fsSL https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.sh | bash",
    note: "MIT licensed, loopback-first, zero cloud account required.",
  },
  mcp: {
    label: "claude / cursor",
    code: '{\n  "mcpServers": {\n    "orvima": { "command": "orvima", "args": ["mcp", "--packs", "core", "--watch"] }\n  }\n}',
    note: "Lean browser and Sentinel firewall pack with a live local watch dashboard.",
  },
  apk: {
    label: "android apk",
    code: "adb install -r android-daemon/dist/app-debug.apk   # or sideload APK directly (No Dev Mode)",
    note: "3.78 MB Android Daemon APK · Enable Accessibility & Notifications once to control any app via Gemini, Claude, or Bhaasm.",
  },
};

function OrvimaTileLogo({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" fill="none" aria-hidden="true" className="shrink-0">
      <rect width="128" height="128" rx="28" fill="#090a0f" />
      <rect x="6" y="6" width="116" height="116" rx="22" stroke="#1e2433" strokeWidth="4" />
      <circle cx="64" cy="64" r="30" stroke="#3b82f6" strokeWidth="9" />
      <circle cx="64" cy="64" r="10" fill="#a3e635" />
    </svg>
  );
}

export default function Home() {
  const [heroTab, setHeroTab] = useState<HeroTab>("gate");
  const [heroOutcome, setHeroOutcome] = useState<"ok" | "deny" | null>(null);
  const [surfaceId, setSurfaceId] = useState<SurfaceId>("mcp");
  const [arenaId, setArenaId] = useState<ArenaId>("privacy");
  const [hudState, setHudState] = useState<HudDemoState>("idle");
  const [installTab, setInstallTab] = useState<InstallTab>("win");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [heroCopied, setHeroCopied] = useState(false);
  const [instCopied, setInstCopied] = useState(false);
  const [spot, setSpot] = useState<{ x: number; y: number } | null>(null);

  const activeHero = HERO_MODES[heroTab];
  const activeSurface = SURFACES.find((s) => s.id === surfaceId) || SURFACES[0];
  const activeInstall = INSTALL_CMDS[installTab];

  function copyQuick() {
    navigator.clipboard?.writeText("pip install orvima[mcp]").catch(() => {});
    setHeroCopied(true);
    setTimeout(() => setHeroCopied(false), 1500);
  }

  function copyInstall() {
    navigator.clipboard?.writeText(activeInstall.code).catch(() => {});
    setInstCopied(true);
    setTimeout(() => setInstCopied(false), 1500);
  }

  return (
    <div
      className="relative min-h-screen bg-background text-fg"
      onPointerMove={(e) => setSpot({ x: e.clientX, y: e.clientY })}
    >
      {/* Aurora Mesh + Circuit Grid + Subtle Cursor Spotlight */}
      <div className="pointer-events-none fixed inset-0 z-0 overflow-hidden orvima-aurora" aria-hidden="true" />
      <div className="pointer-events-none fixed inset-0 z-0 overflow-hidden orvima-grid" aria-hidden="true" />
      <div
        className="pointer-events-none fixed inset-0 z-0 overflow-hidden transition-opacity duration-200"
        aria-hidden="true"
        style={
          spot
            ? {
                background: `radial-gradient(420px circle at ${spot.x}px ${spot.y}px, rgba(59,130,246,0.08), rgba(163,230,53,0.035) 45%, transparent 75%)`,
              }
            : undefined
        }
      />

      {/* Element 01: Single-line frosted navbar */}
      <header className="sticky top-0 z-50 border-b border-line bg-background/80 backdrop-blur-md">
        <nav className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3 text-xs">
          <Link href="/" className="flex items-center gap-2.5 text-sm font-semibold tracking-tight text-fg">
            <OrvimaTileLogo size={26} />
            <span>orvima</span>
            <span className="hidden rounded-full border border-line bg-bg-soft px-2 py-0.5 font-mono text-[11px] text-fg-dim sm:inline">
              v0.3
            </span>
          </Link>

          <div className="hidden items-center gap-6 font-mono text-fg-dim md:flex">
            <a href="#hero-stage" className="transition-colors hover:text-fg">
              runtime
            </a>
            <a href="#surface-bento" className="transition-colors hover:text-fg">
              surfaces
            </a>
            <a href="#compare-arena" className="transition-colors hover:text-fg">
              compare
            </a>
            <Link href="/docs" className="transition-colors hover:text-fg">
              docs
            </Link>
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="transition-colors hover:text-fg"
            >
              github
            </a>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileOpen((v) => !v)}
              aria-label="Toggle navigation menu"
              className="inline-flex items-center gap-1 rounded-full border border-line bg-bg-soft px-3 py-1.5 font-mono text-xs text-fg md:hidden"
            >
              {mobileOpen ? <X className="h-3.5 w-3.5" /> : <Menu className="h-3.5 w-3.5" />}
              <span>menu</span>
            </button>
            <Link
              href="/ide"
              className="hidden rounded-full border border-line bg-bg-soft px-3.5 py-1.5 font-mono text-xs text-fg-dim transition-colors hover:border-line-bright hover:text-fg sm:inline-flex"
            >
              open ide
            </Link>
            <Link
              href="/chat"
              className="inline-flex items-center gap-1.5 rounded-full bg-accent px-4 py-1.5 font-mono text-xs font-semibold text-accent-ink transition-opacity hover:opacity-90"
            >
              <span>open chat</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </nav>

        {mobileOpen && (
          <div className="flex flex-wrap gap-4 border-t border-line bg-bg-soft px-5 py-3 font-mono text-xs text-fg-dim md:hidden">
            <a href="#hero-stage" onClick={() => setMobileOpen(false)}>
              runtime
            </a>
            <a href="#surface-bento" onClick={() => setMobileOpen(false)}>
              surfaces
            </a>
            <a href="#compare-arena" onClick={() => setMobileOpen(false)}>
              compare
            </a>
            <Link href="/ide" onClick={() => setMobileOpen(false)}>
              ide
            </Link>
            <Link href="/docs" onClick={() => setMobileOpen(false)}>
              docs
            </Link>
            <a href="https://github.com/Sachitt-AV-08/orvima" target="_blank" rel="noopener noreferrer">
              github
            </a>
          </div>
        )}
      </header>

      <main className="relative z-10 mx-auto max-w-6xl space-y-20 px-5 py-12 md:py-16">
        {/* Element 02: Dual-Stage Constellation Hero + Verified Stats Ledger */}
        <section id="hero-stage" className="space-y-10">
          <div className="grid grid-cols-1 items-center gap-10 lg:grid-cols-12">
            <div className="space-y-5 lg:col-span-6">
              <div
                className="inline-flex items-center gap-2 rounded-full border px-3 py-1 font-mono text-xs text-fg"
                style={{ borderColor: "rgba(163,230,53,0.45)", background: "rgba(163,230,53,0.1)" }}
              >
                <span className="h-1.5 w-1.5 rounded-full" style={{ background: "#a3e635" }} />
                <span>zero telemetry · runs on 127.0.0.1</span>
              </div>

              <h1 className="text-4xl font-semibold leading-[1.08] tracking-tight text-fg sm:text-5xl">
                one agent kernel for <span style={{ color: "#a3e635" }}>chrome, pc &amp; pixel.</span>
              </h1>

              <p className="max-w-lg text-sm leading-relaxed text-fg-dim sm:text-base">
                Reuse your real logged-in Chrome, hold risky clicks behind SentinelGate, compile verified traces into
                zero-token Errands, and drive Android without Developer Mode.
              </p>

              <div className="flex max-w-md items-center justify-between gap-2 rounded-2xl border border-line-bright orvima-glass px-3.5 py-2.5 font-mono text-xs">
                <span className="truncate text-fg">
                  <span className="text-accent">$</span> pip install orvima[mcp]
                </span>
                <button
                  type="button"
                  onClick={copyQuick}
                  className="inline-flex shrink-0 items-center gap-1 rounded-full border border-line bg-bg-soft px-3 py-1 text-xs text-fg-dim transition-colors hover:border-accent hover:text-fg"
                >
                  {heroCopied ? <Check className="h-3.5 w-3.5 text-good" /> : <Copy className="h-3.5 w-3.5" />}
                  <span>{heroCopied ? "copied" : "copy"}</span>
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <a
                  href="#install"
                  className="inline-flex items-center gap-2 rounded-full bg-accent px-5 py-2.5 font-mono text-xs font-semibold text-accent-ink transition-opacity hover:opacity-90"
                >
                  <span>get started</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </a>
                <Link
                  href="/docs"
                  className="inline-flex items-center gap-2 rounded-full border orvima-glass px-5 py-2.5 font-mono text-xs font-medium transition-colors hover:bg-accent/10"
                  style={{ borderColor: "rgba(163,230,53,0.45)", color: "#a3e635" }}
                >
                  cli &amp; mcp docs
                </Link>
              </div>
            </div>

            {/* Interactive Multi-Surface Hero Stage */}
            <div className="space-y-4 rounded-3xl border border-line-bright orvima-glass p-4 md:p-5 lg:col-span-6">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
                <div className="flex flex-wrap gap-1.5 font-mono text-xs">
                  {(Object.keys(HERO_MODES) as HeroTab[]).map((k) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => {
                        setHeroTab(k);
                        setHeroOutcome(null);
                      }}
                      className={`rounded-full border px-3 py-1 transition-colors ${
                        heroTab === k
                          ? "border-accent/50 bg-accent/15 font-medium text-fg"
                          : "border-line bg-bg-soft text-fg-dim hover:text-fg"
                      }`}
                    >
                      {HERO_MODES[k].label}
                    </button>
                  ))}
                </div>
                <span className="font-mono text-xs tabular-nums text-fg-faint">127.0.0.1:8301</span>
              </div>

              <svg
                viewBox="0 0 420 68"
                className="h-auto w-full rounded-2xl border border-line bg-background/80 p-2"
                aria-hidden="true"
              >
                <path d="M76 34 L176 34" stroke="#3b82f6" strokeWidth="1.8" className="orvima-dash-anim" />
                <path d="M244 34 L340 34" stroke="#a3e635" strokeWidth="1.8" className="orvima-dash-anim" />
                <rect x="8" y="16" width="68" height="36" rx="10" fill="#12151d" stroke="#1e2330" />
                <text x="42" y="38" textAnchor="middle" fill="#f0f2f6" fontSize="11" fontFamily="monospace">
                  Agent
                </text>
                <rect x="180" y="6" width="56" height="56" rx="14" fill="#090a0f" stroke="#1e2433" strokeWidth="2" />
                <circle cx="208" cy="34" r="14" fill="none" stroke="#3b82f6" strokeWidth="4" />
                <circle cx="208" cy="34" r="4.5" fill="#a3e635" />
                <rect x="342" y="16" width="70" height="36" rx="10" fill="#12151d" stroke="#a3e635" />
                <text x="377" y="38" textAnchor="middle" fill="#a3e635" fontSize="11" fontFamily="monospace">
                  {activeHero.targetNode}
                </text>
              </svg>

              <div className="space-y-2 font-mono text-xs">
                {activeHero.rows.map(([tag, text, tone]) => (
                  <div
                    key={text}
                    className="flex items-center justify-between gap-2 rounded-xl border border-line bg-background/80 px-3 py-2"
                  >
                    <span
                      className={`shrink-0 font-semibold ${tone === "good" ? "" : "text-danger"}`}
                      style={tone === "good" ? { color: "#a3e635" } : undefined}
                    >
                      {tag}
                    </span>
                    <span className="min-w-0 truncate text-fg-dim">{text}</span>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-background p-3 text-xs">
                {!activeHero.canAct ? (
                  <>
                    <span className="font-mono text-good">{activeHero.holdText}</span>
                    <span className="font-mono text-fg-dim">0 tokens</span>
                  </>
                ) : heroOutcome ? (
                  <>
                    <span className={`font-mono ${heroOutcome === "ok" ? "text-good" : "text-danger"}`}>
                      {heroOutcome === "ok"
                        ? "Approved & verified in DOM."
                        : "Denied & sealed before dispatch."}
                    </span>
                    <button
                      type="button"
                      onClick={() => setHeroOutcome(null)}
                      className="rounded-full border border-line px-3 py-1 font-mono text-xs text-fg hover:border-accent"
                    >
                      reset
                    </button>
                  </>
                ) : (
                  <>
                    <span className="text-fg-dim">{activeHero.holdText}</span>
                    <div className="flex gap-2 font-mono">
                      <button
                        type="button"
                        onClick={() => setHeroOutcome("deny")}
                        className="rounded-full border border-danger/40 bg-danger/10 px-3 py-1 text-danger"
                      >
                        deny
                      </button>
                      <button
                        type="button"
                        onClick={() => setHeroOutcome("ok")}
                        className="rounded-full bg-accent px-3.5 py-1 font-semibold text-accent-ink"
                      >
                        approve
                      </button>
                    </div>
                  </>
                )}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 font-mono sm:grid-cols-4">
            {[
              ["904", "tests passing (76% cov)", "#3b82f6"],
              ["11 / 11", "agent-loop bench", "#a3e635"],
              ["5 / 5", "destructive holds", "var(--fg)"],
              ["0 bytes", "outbound telemetry", "#a3e635"],
            ].map(([val, label, color]) => (
              <div key={label} className="rounded-2xl border border-line orvima-glass p-4">
                <div className="text-xl font-semibold tabular-nums" style={{ color }}>
                  {val}
                </div>
                <div className="mt-0.5 text-xs text-fg-dim">{label}</div>
              </div>
            ))}
          </div>
        </section>

        {/* Element 03: Balanced 4-Tile Bento Surface Switcher */}
        <section id="surface-bento" className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <p className="font-mono text-xs" style={{ color: "#a3e635" }}>
                four surfaces, one kernel
              </p>
              <h2 className="mt-1 text-2xl font-semibold tracking-tight text-fg sm:text-3xl">
                Direct Chrome, Android, Playwright Proxy &amp; Zero-Token Errands
              </h2>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {SURFACES.map((s) => {
              const on = s.id === surfaceId;
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => setSurfaceId(s.id)}
                  className={`space-y-2 rounded-2xl border p-4 text-left transition-transform hover:-translate-y-0.5 ${
                    on
                      ? "border-accent/50 bg-accent/10"
                      : "border-line orvima-glass hover:border-accent/40"
                  }`}
                >
                  <div className="flex items-center justify-between font-mono text-xs">
                    <span className="font-semibold text-fg">{s.name}</span>
                    <span className="rounded-full border border-line bg-background px-2 py-0.5 text-fg-dim">
                      {s.badge}
                    </span>
                  </div>
                  <div className="text-xs text-fg-dim">{s.short}</div>
                </button>
              );
            })}
          </div>

          <div className="grid grid-cols-1 items-center gap-6 rounded-2xl border border-line orvima-glass p-5 lg:grid-cols-12">
            <div className="space-y-2.5 lg:col-span-5">
              <div className="font-mono text-xs text-accent">{activeSurface.name.toUpperCase()}</div>
              <h3 className="text-lg font-semibold text-fg">{activeSurface.title}</h3>
              <p className="text-xs leading-relaxed text-fg-dim">{activeSurface.desc}</p>
              <div className="mt-2 overflow-x-auto rounded-xl border border-line bg-background px-3 py-2 font-mono text-xs text-accent">
                {activeSurface.cmd}
              </div>
            </div>
            <div className="space-y-2 font-mono text-xs lg:col-span-7">
              {activeSurface.trace.map(([t, txt, tone]) => (
                <div
                  key={txt}
                  className="flex items-center gap-2.5 rounded-xl border border-line bg-background px-3 py-2.5"
                >
                  <span className={`shrink-0 font-semibold ${tone === "good" ? "text-good" : "text-danger"}`}>
                    {t}
                  </span>
                  <span className="text-fg-dim">{txt}</span>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Element 04: Interactive Comparison Arena */}
        <section id="compare-arena" className="space-y-4">
          <div className="space-y-5 rounded-3xl border border-line orvima-glass p-5 md:p-7">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold tracking-tight text-fg sm:text-2xl">
                  Built for real browsers, real privacy, and zero-token replay
                </h2>
                <p className="text-xs text-fg-dim">
                  Filter by capability to compare Orvima against generic browser wrappers.
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5 font-mono text-xs">
                {(
                  [
                    ["privacy", "privacy"],
                    ["cost", "cost & speed"],
                    ["safety", "sentinel gate"],
                    ["scope", "pc + pixel"],
                  ] as [ArenaId, string][]
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setArenaId(id)}
                    className={`rounded-full border px-3 py-1 transition-colors ${
                      arenaId === id
                        ? "border-accent/50 bg-accent/15 text-fg"
                        : "border-line bg-background text-fg-dim hover:text-fg"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {ARENA[arenaId].map(([title, badge, pts], idx) => (
                <div
                  key={title}
                  className={`space-y-3 rounded-2xl border p-4 ${
                    idx === 1 ? "border-accent/45 bg-accent/10" : "border-line bg-background"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-fg">{title}</span>
                    <span className="rounded-full border border-line bg-card px-2.5 py-0.5 font-mono text-xs text-fg-dim">
                      {badge}
                    </span>
                  </div>
                  <ul className="space-y-1.5 text-xs text-fg-dim">
                    {pts.map((p) => (
                      <li key={p} className="flex gap-2">
                        <span className={idx === 1 ? "text-good" : "text-fg-faint"}>•</span>
                        <span>{p}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Element 05: Proof + Contextual Ambient HUD Preview */}
        <section id="proof" className="grid items-stretch gap-6 lg:grid-cols-2">
          <div className="flex flex-col justify-between space-y-5 rounded-3xl border border-line orvima-glass p-6">
            <div>
              <p className="font-mono text-xs" style={{ color: "#a3e635" }}>
                four guarantees
              </p>
              <h2 className="mt-1 text-2xl font-semibold tracking-tight text-fg">
                Stops risky clicks before they touch the DOM
              </h2>
              <p className="mt-2 text-xs leading-relaxed text-fg-dim">
                Every mutation clears Sentinel classification, hit-test occlusion checks, and DOM expectation
                verification before human approval is honored.
              </p>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              {[
                [ShieldCheck, "Fail-closed Sentinel", "Missing classifier holds instead of auto-approving."],
                [Eye, "Single-tab raw CDP", "Attaches in ms to Chrome without hanging on extensions."],
                [Terminal, "Universal MCP proxy", "Wrap Playwright MCP with one CLI command."],
                [GitBranch, "Trace to Errand", "Compile verified runs into zero-token replay recipes."],
              ].map(([Icon, heading, desc]) => (
                <div key={heading as string} className="rounded-2xl border border-line bg-background p-4">
                  <Icon className="h-4 w-4 text-accent" />
                  <div className="mt-2 text-xs font-semibold text-fg">{heading as string}</div>
                  <div className="mt-1 text-xs leading-relaxed text-fg-dim">{desc as string}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Contextual Ambient HUD Preview */}
          <div className="flex flex-col justify-between space-y-4 rounded-3xl border border-line orvima-glass p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-lg font-semibold text-fg">Ambient desktop HUD</h3>
                <p className="text-xs text-fg-dim">Run orvima jarvis or orvima hud on desktop.</p>
              </div>
              <div className="flex gap-1.5 font-mono text-xs">
                {(["idle", "active", "hold"] as HudDemoState[]).map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setHudState(st)}
                    className={`rounded-full border px-3 py-1 transition-colors ${
                      hudState === st
                        ? "border-accent/50 bg-accent/15 text-fg"
                        : "border-line bg-background text-fg-dim hover:text-fg"
                    }`}
                  >
                    {st}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex min-h-[210px] flex-col justify-between gap-4 rounded-2xl border border-line bg-background p-4">
              <div className="flex items-center justify-between border-b border-line pb-2 font-mono text-xs text-fg-dim">
                <span>window: shop.acme.dev/checkout</span>
                <span className={hudState === "hold" ? "text-danger" : hudState === "active" ? "text-good" : ""}>
                  {hudState === "hold" ? "action paused" : hudState === "active" ? "verifying dom" : "watching"}
                </span>
              </div>

              {hudState === "hold" ? (
                <div className="mx-auto w-full max-w-sm space-y-2 rounded-2xl border border-danger/50 bg-card p-3.5 text-xs">
                  <div className="flex justify-between font-mono">
                    <span className="font-semibold text-fg">browse_click</span>
                    <span className="text-danger">destructive</span>
                  </div>
                  <div className="text-fg-dim">Target: Place Order ($149.00)</div>
                </div>
              ) : hudState === "active" ? (
                <div className="mx-auto w-full max-w-sm rounded-2xl border border-line bg-card p-3 font-mono text-xs text-good">
                  verified=True · sha256 trace updated (14ms)
                </div>
              ) : (
                <div className="mx-auto w-full max-w-sm rounded-2xl border border-dashed border-line p-3 text-center font-mono text-xs text-fg-dim">
                  quiet capsule ready — press Alt+O
                </div>
              )}

              <div className="flex justify-center">
                <div className="inline-flex items-center gap-2.5 rounded-full border border-line-bright bg-card px-4 py-2 font-mono text-xs text-fg">
                  <span
                    className={`h-2 w-2 rounded-full ${
                      hudState === "hold" ? "bg-danger" : hudState === "active" ? "bg-good" : "bg-accent"
                    }`}
                  />
                  <span>
                    {hudState === "idle"
                      ? "orvima: idle"
                      : hudState === "active"
                        ? "reading checkout step 3"
                        : "hold: Place Order"}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Element 06: Install Band + Android APK Surface */}
        <section id="install" className="space-y-4 pb-8">
          <div className="space-y-5 rounded-3xl border border-line orvima-glass p-6 md:p-8">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold text-fg sm:text-2xl">Run on 127.0.0.1 in 30 seconds</h2>
                <p className="text-xs text-fg-dim">
                  Switch targets including the No-Dev-Mode Android APK and Claude/Cursor MCP config.
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5 font-mono text-xs">
                {(Object.keys(INSTALL_CMDS) as InstallTab[]).map((k) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setInstallTab(k)}
                    className={`rounded-full border px-3 py-1.5 transition-colors ${
                      installTab === k
                        ? "border-accent/50 bg-accent/15 text-fg"
                        : "border-line bg-background text-fg-dim hover:text-fg"
                    }`}
                  >
                    {INSTALL_CMDS[k].label}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-start justify-between gap-4 rounded-2xl border border-line bg-background p-4">
              <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-fg">{activeInstall.code}</pre>
              <button
                type="button"
                onClick={copyInstall}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-accent px-4 py-1.5 font-mono text-xs font-semibold text-accent-ink transition-opacity hover:opacity-90"
              >
                {instCopied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{instCopied ? "copied" : "copy"}</span>
              </button>
            </div>
            <p className="font-mono text-xs text-fg-dim">{activeInstall.note}</p>
          </div>
        </section>
      </main>

      <footer className="relative z-10 border-t border-line bg-bg-soft/85 backdrop-blur-md py-8">
        <div className="mx-auto flex max-w-6xl flex-col justify-between gap-4 px-5 text-xs text-fg-dim sm:flex-row sm:items-center">
          <div>Orvima MIT licensed local runtime · zero outbound telemetry</div>
          <div className="flex flex-wrap gap-5 font-mono">
            <Link href="/chat" className="hover:text-fg">
              chat
            </Link>
            <Link href="/ide" className="hover:text-fg">
              ide
            </Link>
            <Link href="/docs" className="hover:text-fg">
              docs
            </Link>
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-fg"
            >
              github
            </a>
            <a href="mailto:sachitt@orvima.in" className="hover:text-fg">
              sachitt@orvima.in
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
