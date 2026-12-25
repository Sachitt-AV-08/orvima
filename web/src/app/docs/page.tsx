import Link from "next/link";

const CLI_COMMANDS = [
  ["orvima app", "Open the 5-view Orvima Studio IDE in a dedicated desktop app window (--hud for pill)"],
  ["orvima mcp --packs core --watch", "Start guarded MCP server (22 verified tools) + live viewport on :8301. Prints a private link to the approval page"],
  ["orvima proxy -- npx @playwright/mcp@latest", "Wrap any external stdio MCP server behind SentinelGate + hash-chained traces"],
  ["orvima hud", "Launch the ambient desktop pill HUD connected to 127.0.0.1:8301"],
  ["orvima serve", "Start the local FastAPI Studio IDE (/), /hud, and /phone approval UI"],
  ["orvima trace audit <file.jsonl>", "Verify SHA-256 hash-chain integrity, gate ordering, and ungated HTTP effects"],
  ["orvima trace view <file.jsonl>", "Compile a trace into a zero-CDN single-file HTML flight recorder"],
  ["orvima learn <file.jsonl> --name <recipe>", "Compile a verified trace into a deterministic Errand recipe JSON"],
  ['orvima run "<goal>"', "Run the autonomous agent loop via OpenAI-compatible LLM, Ollama, or Bhaasm (:8765)"],
  ["orvima doctor", "Check installed browser, profile, port 8301, Bhaasm/LLM endpoint, and optional extras"],
];

const CORE_TOOLS = [
  [
    "browse_navigate / browse_click / browse_type / browse_fill",
    "DOM-verified actions with hit-test occlusion guards and expect_url/expect_text/expect_count assertions.",
  ],
  [
    "browse_snapshot / browse_extract / browse_screenshot",
    "Bounded accessibility snapshot with implicit ARIA roles, input types, and secret redaction.",
  ],
  [
    "browse_eval / browse_eval_audit",
    "Audited JS escape hatch explicitly annotated non-read-only, paired with an eval audit trail.",
  ],
  [
    "gate_classify / gate_describe_action / gate_risk_concepts",
    "Local Sentinel policy inspection for safe, outward, and destructive risk tiers.",
  ],
  [
    "goal_list_recipes / goal_route",
    "Deterministic Errands recipe router — matches reviewed recipes or refuses cleanly.",
  ],
  [
    "vision_ocr_screenshot",
    "Local Tesseract + OpenCV fallback for Canvas, PDFs, or image-only UI.",
  ],
];

const ENDPOINTS = [
  ["GET /", "Orvima Studio IDE workbench (Operator, Errands, Sentinel Lab, Traces, Runtime)"],
  ["GET /hud", "Ambient floating pill HUD + quick command bar"],
  ["GET /phone", "Mobile-first approval queue (zero-CDN, textContent-only)"],
  ["GET /api/errands · POST /api/errands", "List compiled recipes or save validated Errands JSON recipes"],
  ["POST /api/sentinel/evaluate", "Dry-run Sentinel classification on any tool call before dispatch"],
  ["GET /api/traces · GET /api/traces/{name}", "List SHA-256 trace logs and audit cryptographic chains"],
  ["GET /api/brain", "Inspect loaded tool packs, Cloud LLM, Ollama, and Bhaasm Transformer status"],
];

export default function DocsPage() {
  return (
    <main
      className="min-h-screen bg-background text-fg"
      style={{
        backgroundImage: "radial-gradient(rgba(255,255,255,0.055) 1px, transparent 1px)",
        backgroundSize: "20px 20px",
      }}
    >
      <header className="sticky top-0 z-40 border-b border-line bg-background/85 backdrop-blur-md">
        <nav className="mx-auto flex max-w-5xl items-center justify-between px-5 py-3 text-xs">
          <Link href="/" className="flex items-center gap-2.5 text-sm font-semibold text-fg">
            <svg width="24" height="24" viewBox="0 0 128 128" fill="none" aria-hidden="true">
              <rect width="128" height="128" rx="28" fill="#090a0f" />
              <rect x="6" y="6" width="116" height="116" rx="22" stroke="#1e2433" strokeWidth="4" />
              <circle cx="64" cy="64" r="30" stroke="#3b82f6" strokeWidth="9" />
              <circle cx="64" cy="64" r="10" fill="#a3e635" />
            </svg>
            <span>Orvima</span>
          </Link>
          <div className="flex items-center gap-5 text-xs font-medium text-fg-dim">
            <Link href="/" className="inline-flex min-h-[36px] items-center hover:text-fg">
              Home
            </Link>
            <Link href="/chat" className="inline-flex min-h-[36px] items-center hover:text-fg">
              Chat
            </Link>
            <Link href="/ide" className="inline-flex min-h-[36px] items-center hover:text-fg">
              Studio
            </Link>
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-[36px] items-center hover:text-fg"
            >
              GitHub
            </a>
          </div>
        </nav>
      </header>

      <div className="mx-auto max-w-5xl px-5 py-14">
        <p className="font-mono text-xs text-accent">documentation</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-fg sm:text-4xl">
          CLI, MCP Firewall &amp; Trace Reference
        </h1>
        <p className="mt-3 max-w-2xl text-sm leading-relaxed text-fg-dim">
          Orvima runs locally on <code className="rounded border border-line bg-card px-1.5 py-0.5 font-mono text-xs text-fg">127.0.0.1</code>. Every browser mutation
          crosses SentinelGate, verifies against the live DOM, and writes to a hash-chained{" "}
          <code className="rounded border border-line bg-card px-1.5 py-0.5 font-mono text-xs text-fg">orvima.trace/1</code> log.
        </p>

        <section className="mt-10">
          <h2 className="text-lg font-semibold text-fg">CLI Commands</h2>
          <div className="mt-4 divide-y divide-line rounded-2xl border border-line bg-card">
            {CLI_COMMANDS.map(([cmd, desc]) => (
              <div key={cmd} className="grid gap-2 p-4 md:grid-cols-[340px_1fr] md:items-center">
                <code className="font-mono text-xs text-accent">{cmd}</code>
                <span className="text-xs text-fg-dim sm:text-sm">{desc}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="mt-10">
          <h2 className="text-lg font-semibold text-fg">Core MCP Pack (22 Verified Tools)</h2>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            {CORE_TOOLS.map(([name, desc]) => (
              <div key={name} className="rounded-2xl border border-line bg-card p-5">
                <div className="font-mono text-xs font-semibold text-accent">{name}</div>
                <p className="mt-2 text-xs leading-relaxed text-fg-dim sm:text-sm">{desc}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mt-10 rounded-2xl border border-line bg-card p-6">
          <h2 className="text-lg font-semibold text-fg">HTTP Control Surfaces (:8301)</h2>
          <ul className="mt-4 space-y-2.5 font-mono text-xs text-fg-dim">
            {ENDPOINTS.map(([route, desc]) => (
              <li key={route}>
                <span className="text-accent">{route}</span>: {desc}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </main>
  );
}
