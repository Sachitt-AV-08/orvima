"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowRight, Check, Copy, Lock, Menu, ShieldCheck, Smartphone, Sparkles, X, Zap } from "lucide-react";

type HeroTab = "guard" | "phone" | "replay";
type SurfaceId = "browser" | "android" | "routines" | "safety";
type CompareId = "privacy" | "cost" | "safety";
type CompanionState = "idle" | "working" | "paused";
type InstallTab = "win" | "mac" | "android" | "dev";

const HERO_MODES: Record<
  HeroTab,
  {
    label: string;
    targetNode: string;
    rows: [string, string, "ok" | "hold"][];
    holdText: string;
    canAct: boolean;
  }
> = {
  guard: {
    label: "Approval guard",
    targetNode: "Chrome",
    rows: [
      ["OPENED", "Signed in to your workspace using your Chrome profile", "ok"],
      ["FILLED", "Drafted invoice & updated recipient details", "ok"],
      ["PAUSED", "Ready to click 'Send & Pay $149' — waiting for you", "hold"],
    ],
    holdText: "Paused before clicking Send.",
    canAct: true,
  },
  phone: {
    label: "Phone helper",
    targetNode: "Android",
    rows: [
      ["LINKED", "Connected wirelessly to your Android phone", "ok"],
      ["2FA CODE", "Read one-time login code from notifications", "ok"],
      ["PAUSED", "Tap 'Confirm Transfer' — waiting for your approval", "hold"],
    ],
    holdText: "No USB cable or Developer Mode needed.",
    canAct: true,
  },
  replay: {
    label: "1-click replay",
    targetNode: "Routine",
    rows: [
      ["MATCHED", "Loaded saved routine 'Weekly Expense Sync'", "ok"],
      ["CHECKED", "Verified page layout matches your last run", "ok"],
      ["DONE", "Finished 7 steps in 1.1s at $0 AI cost", "ok"],
    ],
    holdText: "Saved locally on your device.",
    canAct: false,
  },
};

const SURFACES: {
  id: SurfaceId;
  name: string;
  badge: string;
  title: string;
  desc: string;
  steps: [string, string, "ok" | "hold"][];
}[] = [
  {
    id: "browser",
    name: "Browser",
    badge: "Your Chrome",
    title: "Works inside the browser you already use",
    desc: "No clunky cloud browsers or re-logging into every account. Orvima works with your real tabs and cookies while keeping everything on your computer.",
    steps: [
      ["ATTACH", "Connects to your active Chrome tab in milliseconds", "ok"],
      ["VERIFY", "Checks every form fill and button target before clicking", "ok"],
      ["GUARD", "Pauses automatically on checkout, send, or delete buttons", "hold"],
    ],
  },
  {
    id: "android",
    name: "Android",
    badge: "Wireless",
    title: "Control your Android phone without cables",
    desc: "Install the lightweight Orvima app once, grant Accessibility permission, and let your assistant open apps, read 2FA codes, and complete phone tasks.",
    steps: [
      ["CONNECT", "Links wirelessly over your local network — no USB needed", "ok"],
      ["OPEN", "Launches apps, searches, and navigates screens for you", "ok"],
      ["SAFE", "Asks your permission before any sensitive tap", "hold"],
    ],
  },
  {
    id: "routines",
    name: "Routines",
    badge: "$0 replay",
    title: "Teach it once, replay it in a second",
    desc: "After Orvima completes a multi-step task once, it saves a clean routine you can replay anytime—without paying for AI tokens again.",
    steps: [
      ["LEARN", "Saves your verified clicks and steps after the first run", "ok"],
      ["CHECK", "Confirms buttons and fields are still in the right place", "ok"],
      ["REPLAY", "Runs the entire workflow in ~1 second for free", "ok"],
    ],
  },
  {
    id: "safety",
    name: "Safety",
    badge: "Always on",
    title: "Never clicks Buy, Send, or Delete behind your back",
    desc: "Every important action is checked before it happens. If a click could spend money, send a message, or delete data, Orvima stops and asks you first.",
    steps: [
      ["INSPECT", "Labels every action as safe, outward, or destructive", "ok"],
      ["PAUSE", "Holds outward or risky clicks in your approval bar", "hold"],
      ["HISTORY", "Keeps a private, tamper-evident log on your own disk", "ok"],
    ],
  },
];

const COMPARE: Record<CompareId, [string, string, string[]][]> = {
  privacy: [
    [
      "Typical Cloud AI Tools",
      "uploads your activity",
      [
        "Sends your prompts, visited URLs, and screenshots to third-party servers",
        "Requires logging into your accounts inside remote cloud browsers",
        "Stores your session history off your device",
      ],
    ],
    [
      "Orvima",
      "private on your device",
      [
        "Zero tracking or telemetry — your data stays on your machine",
        "Uses your own Chrome profile and real logins locally",
        "Works with local models (like Bhaasm) or your own API key",
      ],
    ],
  ],
  cost: [
    [
      "Typical Cloud AI Tools",
      "pays every single run",
      [
        "Charges AI tokens on every repeat task, even for identical steps",
        "Often bills per hour for cloud browser infrastructure",
        "Requires an internet cloud subscription to run",
      ],
    ],
    [
      "Orvima",
      "free local + $0 replay",
      [
        "Learn once, then replay saved routines at zero AI cost",
        "Run completely free using local hardware or your Raspberry Pi",
        "Only asks a cloud model for help if a webpage layout changes",
      ],
    ],
  ],
  safety: [
    [
      "Typical Cloud AI Tools",
      "clicks immediately",
      [
        "Executes clicks right away without pausing for confirmation",
        "Vulnerable to hidden prompts on untrusted webpages",
        "No unified approval flow across desktop and phone",
      ],
    ],
    [
      "Orvima",
      "asks before acting",
      [
        "Automatically pauses before purchases, sends, or deletions",
        "One-tap Approve or Deny in Chat, Desktop HUD, or Android",
        "Verifies the right element is visible before any click",
      ],
    ],
  ],
};

const INSTALL_CMDS: Record<InstallTab, { label: string; code: string; note: string; downloadUrl?: string }> = {
  win: {
    label: "Windows",
    code: "irm https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.ps1 | iex",
    note: "Sets up Orvima locally on your Windows PC for Chrome, Edge, and Desktop.",
  },
  mac: {
    label: "Mac / Linux",
    code: "curl -fsSL https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.sh | bash",
    note: "Open-source (MIT), runs locally, no cloud account required.",
  },
  android: {
    label: "Android App",
    code: "https://github.com/Sachitt-AV-08/orvima/releases/download/v0.3.0/app-debug.apk",
    note: "3.78 MB companion APK. Download directly on your phone and enable Accessibility once.",
    downloadUrl: "https://github.com/Sachitt-AV-08/orvima/releases/download/v0.3.0/app-debug.apk",
  },
  dev: {
    label: "For Developers",
    code: 'uv tool install "orvima[mcp] @ https://github.com/Sachitt-AV-08/orvima/archive/main.zip"',
    note: "MCP server for Claude, Cursor, and Codex. Then, for Claude Code: claude mcp add orvima -- orvima mcp",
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
  const [heroTab, setHeroTab] = useState<HeroTab>("guard");
  const [heroOutcome, setHeroOutcome] = useState<"ok" | "deny" | null>(null);
  const [surfaceId, setSurfaceId] = useState<SurfaceId>("browser");
  const [compareId, setCompareId] = useState<CompareId>("privacy");
  const [companionState, setCompanionState] = useState<CompanionState>("paused");
  const [installTab, setInstallTab] = useState<InstallTab>("win");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [instCopied, setInstCopied] = useState(false);
  const [spot, setSpot] = useState<{ x: number; y: number } | null>(null);

  const activeHero = HERO_MODES[heroTab];
  const activeSurface = SURFACES.find((s) => s.id === surfaceId) || SURFACES[0];
  const activeInstall = INSTALL_CMDS[installTab];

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

      {/* Clean Public Navbar */}
      <header className="sticky top-0 z-50 border-b border-line bg-background/80 backdrop-blur-md">
        <nav className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3 text-sm">
          <Link href="/" className="flex items-center gap-2.5 text-base font-semibold tracking-tight text-fg">
            <OrvimaTileLogo size={26} />
            <span>Orvima</span>
          </Link>

          <div className="hidden items-center gap-7 text-xs font-medium text-fg-dim md:flex">
            <a href="#features" className="transition-colors hover:text-fg">
              Features
            </a>
            <a href="#compare" className="transition-colors hover:text-fg">
              Why Orvima
            </a>
            <a href="#safety" className="transition-colors hover:text-fg">
              Safety
            </a>
            <Link href="/docs" className="transition-colors hover:text-fg">
              Docs
            </Link>
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="transition-colors hover:text-fg"
            >
              GitHub
            </a>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileOpen((v) => !v)}
              aria-label="Toggle navigation menu"
              className="inline-flex items-center gap-1.5 rounded-full border border-line bg-bg-soft px-3 py-1.5 text-xs font-medium text-fg md:hidden"
            >
              {mobileOpen ? <X className="h-3.5 w-3.5" /> : <Menu className="h-3.5 w-3.5" />}
              <span>Menu</span>
            </button>
            <Link
              href="/ide"
              className="hidden rounded-full border border-line bg-bg-soft px-3.5 py-1.5 text-xs font-medium text-fg-dim transition-colors hover:border-line-bright hover:text-fg sm:inline-flex"
            >
              Studio
            </Link>
            <Link
              href="/chat"
              className="inline-flex items-center gap-1.5 rounded-full bg-accent px-4 py-1.5 text-xs font-semibold text-accent-ink transition-opacity hover:opacity-90"
            >
              <span>Try Chat</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </nav>

        {mobileOpen && (
          <div className="flex flex-wrap gap-4 border-t border-line bg-bg-soft px-5 py-3 text-xs font-medium text-fg-dim md:hidden">
            <a href="#features" onClick={() => setMobileOpen(false)}>
              Features
            </a>
            <a href="#compare" onClick={() => setMobileOpen(false)}>
              Why Orvima
            </a>
            <a href="#safety" onClick={() => setMobileOpen(false)}>
              Safety
            </a>
            <Link href="/ide" onClick={() => setMobileOpen(false)}>
              Studio
            </Link>
            <Link href="/docs" onClick={() => setMobileOpen(false)}>
              Docs
            </Link>
            <a href="https://github.com/Sachitt-AV-08/orvima" target="_blank" rel="noopener noreferrer">
              GitHub
            </a>
          </div>
        )}
      </header>

      <main className="relative z-10 mx-auto max-w-6xl space-y-24 px-5 py-12 md:py-20">
        {/* Hero Section */}
        <section className="space-y-12">
          <div className="grid grid-cols-1 items-center gap-10 lg:grid-cols-12">
            <div className="space-y-6 lg:col-span-6">
              <div
                className="inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium text-fg"
                style={{ borderColor: "rgba(163,230,53,0.45)", background: "rgba(163,230,53,0.1)" }}
              >
                <span className="h-1.5 w-1.5 rounded-full" style={{ background: "#a3e635" }} />
                <span>Private by default · Runs on your devices</span>
              </div>

              <h1 className="text-4xl font-semibold leading-[1.08] tracking-tight text-fg sm:text-5xl">
                Your AI that uses <span style={{ color: "#a3e635" }}>Chrome, PC &amp; Phone.</span>
              </h1>

              <p className="max-w-lg text-base leading-relaxed text-fg-dim">
                Orvima handles everyday tasks across your browser, desktop, and Android phone—pausing to ask you before
                clicking Buy, Send, or Delete.
              </p>

              <div className="flex flex-wrap items-center gap-3 pt-1">
                <Link
                  href="/chat"
                  className="inline-flex items-center gap-2 rounded-full bg-accent px-6 py-3 text-xs font-semibold text-accent-ink transition-opacity hover:opacity-90"
                >
                  <span>Start chatting</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
                <a
                  href="#install"
                  className="inline-flex items-center gap-2 rounded-full border orvima-glass px-5 py-3 text-xs font-medium transition-colors hover:bg-accent/10"
                  style={{ borderColor: "rgba(163,230,53,0.45)", color: "#a3e635" }}
                >
                  Install on your device
                </a>
              </div>
            </div>

            {/* Interactive Product Preview Card */}
            <div className="space-y-4 rounded-3xl border border-line-bright orvima-glass p-4 md:p-5 lg:col-span-6">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
                <div className="flex flex-wrap gap-1.5 text-xs font-medium">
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
                          ? "border-accent/50 bg-accent/15 text-fg"
                          : "border-line bg-bg-soft text-fg-dim hover:text-fg"
                      }`}
                    >
                      {HERO_MODES[k].label}
                    </button>
                  ))}
                </div>
                <span className="text-xs font-medium text-fg-faint">Interactive demo</span>
              </div>

              <svg
                viewBox="0 0 420 68"
                className="h-auto w-full rounded-2xl border border-line bg-background/80 p-2"
                aria-hidden="true"
              >
                <path d="M76 34 L176 34" stroke="#3b82f6" strokeWidth="1.8" className="orvima-dash-anim" />
                <path d="M244 34 L340 34" stroke="#a3e635" strokeWidth="1.8" className="orvima-dash-anim" />
                <rect x="8" y="16" width="68" height="36" rx="10" fill="#12151d" stroke="#1e2330" />
                <text x="42" y="38" textAnchor="middle" fill="#f0f2f6" fontSize="11" fontFamily="sans-serif">
                  Orvima
                </text>
                <rect x="180" y="6" width="56" height="56" rx="14" fill="#090a0f" stroke="#1e2433" strokeWidth="2" />
                <circle cx="208" cy="34" r="14" fill="none" stroke="#3b82f6" strokeWidth="4" />
                <circle cx="208" cy="34" r="4.5" fill="#a3e635" />
                <rect x="342" y="16" width="70" height="36" rx="10" fill="#12151d" stroke="#a3e635" />
                <text x="377" y="38" textAnchor="middle" fill="#a3e635" fontSize="11" fontFamily="sans-serif">
                  {activeHero.targetNode}
                </text>
              </svg>

              <div className="space-y-2 text-xs">
                {activeHero.rows.map(([tag, text, tone]) => (
                  <div
                    key={text}
                    className="flex items-center justify-between gap-3 rounded-xl border border-line bg-background/80 px-3.5 py-2.5"
                  >
                    <span
                      className={`shrink-0 font-semibold ${tone === "ok" ? "" : "text-danger"}`}
                      style={tone === "ok" ? { color: "#a3e635" } : undefined}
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
                    <span className="font-medium text-good">{activeHero.holdText}</span>
                    <span className="font-medium text-fg-dim">$0 AI cost</span>
                  </>
                ) : heroOutcome ? (
                  <>
                    <span className={`font-medium ${heroOutcome === "ok" ? "text-good" : "text-danger"}`}>
                      {heroOutcome === "ok" ? "Approved & completed safely." : "Cancelled before clicking."}
                    </span>
                    <button
                      type="button"
                      onClick={() => setHeroOutcome(null)}
                      className="rounded-full border border-line px-3 py-1 text-xs font-medium text-fg hover:border-accent"
                    >
                      Reset
                    </button>
                  </>
                ) : (
                  <>
                    <span className="text-fg-dim">{activeHero.holdText}</span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => setHeroOutcome("deny")}
                        className="rounded-full border border-danger/40 bg-danger/10 px-3 py-1 font-medium text-danger"
                      >
                        Deny
                      </button>
                      <button
                        type="button"
                        onClick={() => setHeroOutcome("ok")}
                        className="rounded-full bg-accent px-3.5 py-1 font-semibold text-accent-ink"
                      >
                        Approve
                      </button>
                    </div>
                  </>
                )}
              </div>
            </div>
          </div>

          {/* Clean Value Strip */}
          <div className="grid grid-cols-2 divide-y divide-line overflow-hidden rounded-2xl border border-line orvima-glass sm:grid-cols-4 sm:divide-x sm:divide-y-0">
            {[
              ["Runs Locally", "Cloud AI only if you add a key", "#3b82f6"],
              ["Asks First", "Pauses on risky clicks", "#a3e635"],
              ["1-Sec Replay", "Free after the first run", "var(--fg)"],
              ["No Cables", "Wireless Android control", "#a3e635"],
            ].map(([val, label, color]) => (
              <div key={label} className="px-5 py-4">
                <div className="text-lg font-semibold tracking-tight" style={{ color }}>
                  {val}
                </div>
                <div className="mt-0.5 text-xs text-fg-dim">{label}</div>
              </div>
            ))}
          </div>
        </section>

        {/* Features Switcher */}
        <section id="features" className="space-y-5">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider" style={{ color: "#a3e635" }}>
                Works everywhere you do
              </p>
              <h2 className="mt-1 text-2xl font-semibold tracking-tight text-fg sm:text-3xl">
                One assistant for your browser, computer, and phone
              </h2>
            </div>

            <div className="flex flex-wrap gap-1.5 text-xs font-medium">
              {SURFACES.map((s) => {
                const on = s.id === surfaceId;
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setSurfaceId(s.id)}
                    className={`inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 transition-colors ${
                      on
                        ? "border-accent/55 bg-accent/15 text-fg"
                        : "border-line orvima-glass text-fg-dim hover:border-line-bright hover:text-fg"
                    }`}
                  >
                    <span>{s.name}</span>
                    <span className="text-[11px] opacity-70">{s.badge}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 items-center gap-6 rounded-3xl border border-line orvima-glass p-6 lg:grid-cols-12">
            <div className="space-y-3 lg:col-span-5">
              <div className="text-xs font-semibold uppercase tracking-wider text-accent">{activeSurface.name}</div>
              <h3 className="text-xl font-semibold text-fg">{activeSurface.title}</h3>
              <p className="text-sm leading-relaxed text-fg-dim">{activeSurface.desc}</p>
            </div>
            <div className="space-y-2.5 text-xs lg:col-span-7">
              {activeSurface.steps.map(([t, txt, tone]) => (
                <div
                  key={txt}
                  className="flex items-center gap-3 rounded-xl border border-line bg-background/80 px-4 py-3"
                >
                  <span
                    className={`shrink-0 font-semibold ${tone === "ok" ? "" : "text-danger"}`}
                    style={tone === "ok" ? { color: "#a3e635" } : undefined}
                  >
                    {t}
                  </span>
                  <span className="text-fg-dim">{txt}</span>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Comparison Arena */}
        <section id="compare" className="space-y-4">
          <div className="space-y-5 rounded-3xl border border-line orvima-glass p-6 md:p-8">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold tracking-tight text-fg sm:text-2xl">
                  Built for real life, not just demos
                </h2>
                <p className="mt-1 text-xs text-fg-dim">
                  See how Orvima compares with typical cloud AI tools.
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5 text-xs font-medium">
                {(
                  [
                    ["privacy", "Privacy"],
                    ["cost", "Cost & Speed"],
                    ["safety", "Safety"],
                  ] as [CompareId, string][]
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setCompareId(id)}
                    className={`rounded-full border px-3.5 py-1.5 transition-colors ${
                      compareId === id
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
              {COMPARE[compareId].map(([title, badge, pts], idx) => (
                <div
                  key={title}
                  className={`space-y-3 rounded-2xl border p-5 ${
                    idx === 1 ? "border-accent/45 bg-accent/10" : "border-line bg-background"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-fg">{title}</span>
                    <span className="rounded-full border border-line bg-card px-2.5 py-0.5 text-xs text-fg-dim">
                      {badge}
                    </span>
                  </div>
                  <ul className="space-y-2 text-xs text-fg-dim">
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

            <div className="grid grid-cols-2 gap-3 border-t border-line pt-4 text-xs sm:grid-cols-4">
              {[
                ["11 / 11", "Agent-loop benchmark", "#a3e635"],
                ["5 / 5", "Risky clicks held", "#3b82f6"],
                ["0 tokens", "Saved routine replay", "#a3e635"],
                ["0 bytes", "Outbound tracking", "var(--fg)"],
              ].map(([metric, desc, color]) => (
                <div key={desc} className="rounded-xl border border-line bg-background/80 px-3.5 py-2.5">
                  <div className="font-semibold" style={{ color }}>
                    {metric}
                  </div>
                  <div className="text-[11px] text-fg-dim">{desc}</div>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Safety Guarantees + Desktop Companion */}
        <section id="safety" className="grid items-stretch gap-6 lg:grid-cols-2">
          <div className="flex flex-col justify-between space-y-6 rounded-3xl border border-line orvima-glass p-6 md:p-7">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider" style={{ color: "#a3e635" }}>
                Always in your control
              </p>
              <h2 className="mt-1 text-2xl font-semibold tracking-tight text-fg">
                You approve what matters
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-fg-dim">
                Orvima handles the busywork—navigating, reading, and filling forms—while keeping you in charge of
                every important click.
              </p>
            </div>

            <div className="grid gap-x-6 gap-y-5 sm:grid-cols-2">
              {[
                [ShieldCheck, "Asks before acting", "Pauses automatically on payments, emails, and deletions."],
                [Lock, "Private on your device", "Runs on your own hardware without uploading your cookies."],
                [Zap, "Learns your routines", "Replay repetitive workflows in 1 second with zero AI cost."],
                [Smartphone, "Phone & desktop ready", "Works across Chrome, Windows/Mac, and Android wirelessly."],
              ].map(([Icon, heading, desc]) => (
                <div key={heading as string} className="space-y-1.5 border-l-2 border-line pl-3.5">
                  <div className="flex items-center gap-2">
                    <Icon className="h-4 w-4 text-accent" />
                    <span className="text-xs font-semibold text-fg">{heading as string}</span>
                  </div>
                  <div className="text-xs leading-relaxed text-fg-dim">{desc as string}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Desktop Companion Preview */}
          <div className="flex flex-col justify-between space-y-4 rounded-3xl border border-line orvima-glass p-6 md:p-7">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-lg font-semibold text-fg">Desktop companion bar</h3>
                <p className="text-xs text-fg-dim">A quiet floating pill that shows what Orvima is doing.</p>
              </div>
              <div className="flex gap-1.5 text-xs font-medium">
                {(["idle", "working", "paused"] as CompanionState[]).map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setCompanionState(st)}
                    className={`rounded-full border px-3 py-1 capitalize transition-colors ${
                      companionState === st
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
              <div className="flex items-center justify-between border-b border-line pb-2 text-xs text-fg-dim">
                <span>Active tab: Checkout</span>
                <span
                  className={
                    companionState === "paused"
                      ? "font-medium text-danger"
                      : companionState === "working"
                        ? "font-medium text-good"
                        : ""
                  }
                >
                  {companionState === "paused"
                    ? "Waiting for you"
                    : companionState === "working"
                      ? "Filling form"
                      : "Ready"}
                </span>
              </div>

              {companionState === "paused" ? (
                <div className="mx-auto w-full max-w-sm space-y-1.5 rounded-2xl border border-danger/50 bg-card p-3.5 text-xs">
                  <div className="flex justify-between font-medium">
                    <span className="text-fg">Confirm purchase?</span>
                    <span className="text-danger">Approval needed</span>
                  </div>
                  <div className="text-fg-dim">Button: Place Order ($149.00)</div>
                </div>
              ) : companionState === "working" ? (
                <div className="mx-auto w-full max-w-sm rounded-2xl border border-line bg-card p-3 text-xs text-good">
                  <span className="inline-flex items-center gap-1.5 font-medium">
                    <Sparkles className="h-3.5 w-3.5" />
                    Shipping address verified on page
                  </span>
                </div>
              ) : (
                <div className="mx-auto w-full max-w-sm rounded-2xl border border-dashed border-line p-3 text-center text-xs text-fg-dim">
                  Quietly waiting — press Alt+O anytime
                </div>
              )}

              <div className="flex justify-center">
                <div className="inline-flex items-center gap-2.5 rounded-full border border-line-bright bg-card px-4 py-2 text-xs font-medium text-fg">
                  <span
                    className={`h-2 w-2 rounded-full ${
                      companionState === "paused"
                        ? "bg-danger"
                        : companionState === "working"
                          ? "bg-good"
                          : "bg-accent"
                    }`}
                  />
                  <span>
                    {companionState === "idle"
                      ? "Orvima: Ready"
                      : companionState === "working"
                        ? "Filling shipping details..."
                        : "Paused: Place Order"}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Install Band */}
        <section id="install" className="space-y-4 pb-8">
          <div className="space-y-5 rounded-3xl border border-line orvima-glass p-6 md:p-8">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold text-fg sm:text-2xl">Get started in 30 seconds</h2>
                <p className="mt-1 text-xs text-fg-dim">
                  Choose your device to install Orvima locally, or open Chat right away.
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5 text-xs font-medium">
                {(Object.keys(INSTALL_CMDS) as InstallTab[]).map((k) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setInstallTab(k)}
                    className={`rounded-full border px-3.5 py-1.5 transition-colors ${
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

            <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-line bg-background p-4">
              <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-fg">{activeInstall.code}</pre>
              <div className="flex shrink-0 items-center gap-2">
                {activeInstall.downloadUrl && (
                  <a
                    href={activeInstall.downloadUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-full border border-accent/50 bg-accent/15 px-4 py-1.5 text-xs font-semibold text-fg transition-colors hover:bg-accent/25"
                  >
                    <span>Download APK (3.8 MB)</span>
                  </a>
                )}
                <button
                  type="button"
                  onClick={copyInstall}
                  className="inline-flex items-center gap-1.5 rounded-full bg-accent px-4 py-1.5 text-xs font-semibold text-accent-ink transition-opacity hover:opacity-90"
                >
                  {instCopied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                  <span>{instCopied ? "Copied" : "Copy"}</span>
                </button>
              </div>
            </div>
            <p className="text-xs text-fg-dim">{activeInstall.note}</p>
          </div>
        </section>
      </main>

      <footer className="relative z-10 border-t border-line bg-bg-soft/85 py-8 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl flex-col justify-between gap-4 px-5 text-xs text-fg-dim sm:flex-row sm:items-center">
          <div>Orvima · Open-source &amp; private by default</div>
          <div className="flex flex-wrap gap-5 font-medium">
            <Link href="/chat" className="hover:text-fg">
              Chat
            </Link>
            <Link href="/ide" className="hover:text-fg">
              Studio
            </Link>
            <Link href="/docs" className="hover:text-fg">
              Docs
            </Link>
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-fg"
            >
              GitHub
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
