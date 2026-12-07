import Link from "next/link";

const CLI_COMMANDS = [
  ["orvima app", "Open the 5-view Orvima Studio IDE in a dedicated desktop app window (--hud for pill)"],
  ["orvima mcp --packs core --watch", "Start guarded MCP server (22 verified tools) + live viewport & IDE on :8301"],
  ["orvima proxy -- npx @playwright/mcp@latest", "Wrap any external stdio MCP server behind SentinelGate + hash-chained traces"],
  ["orvima hud", "Launch the ambient desktop pill HUD connected to 127.0.0.1:8301"],
  ["orvima serve", "Start the local FastAPI Studio IDE (/), /hud, and /phone approval UI"],
  ["orvima trace audit <file.jsonl>", "Verify SHA-256 hash-chain integrity, gate ordering, and ungated HTTP effects"],
  ["orvima trace view <file.jsonl>", "Compile a trace into a zero-CDN single-file HTML flight recorder"],
  ["orvima learn <file.jsonl> --name <recipe>", "Compile a verified trace into a deterministic Errand recipe JSON"],
  ["orvima run \"<goal>\"", "Run the autonomous agent loop via OpenAI-compatible LLM, Ollama, or Bhaasm (:8765)"],
  ["orvima doctor", "Check installed browser, profile, port 8301, Bhaasm/LLM endpoint, and optional extras"],
];

const CORE_TOOLS = [
  ["browse_navigate / browse_click / browse_type / browse_fill", "DOM-verified actions with hit-test occlusion guards and expect_url/expect_text/expect_count assertions."],
  ["browse_snapshot / browse_extract / browse_screenshot", "Bounded accessibility snapshot with implicit ARIA roles, input types, and secret redaction."],
  ["browse_eval / browse_eval_audit", "Audited JS escape hatch explicitly annotated non-read-only, paired with an eval audit trail."],
  ["gate_classify / gate_describe_action / gate_risk_concepts", "Local Sentinel policy inspection for safe, outward, and destructive risk tiers."],
  ["goal_list_recipes / goal_route", "Deterministic Errands recipe router — matches reviewed recipes or refuses cleanly."],
  ["vision_ocr_screenshot", "Local Tesseract + OpenCV fallback for Canvas, PDFs, or image-only UI."],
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
    <main className="min-h-screen bg-[var(--bg)] text-[var(--ink)]">
      <header className="border-b border-[var(--line)] bg-[var(--bg)]">
        <nav className="mx-auto flex max-w-5xl items-center justify-between px-5 py-4">
          <Link href="/" className="flex items-center gap-2 text-sm font-bold text-[var(--ink)]">
            <span className="h-2.5 w-2.5 rounded-full bg-[var(--accent)]" />
            <span>orvima</span>
          </Link>
          <div className="flex items-center gap-5 text-sm text-[var(--dim)]">
            <Link href="/" className="min-h-[44px] inline-flex items-center hover:text-[var(--ink)]">Home</Link>
            <a
              href="https://github.com/Sachitt-AV-08/orvima"
              target="_blank"
              rel="noopener noreferrer"
              className="min-h-[44px] inline-flex items-center hover:text-[var(--ink)]"
            >
              GitHub
            </a>
          </div>
        </nav>
      </header>

      <div className="mx-auto max-w-5xl px-5 py-16">
        <p className="text-xs text-[var(--accent)]">Documentation</p>
        <h1 className="mt-3 text-4xl font-semibold tracking-tight text-[var(--ink)]">
          CLI, MCP Firewall &amp; Trace Reference
        </h1>
        <p className="mt-4 max-w-2xl text-base leading-relaxed text-[var(--dim)]">
          Orvima runs locally on <code className="font-mono text-[var(--ink)]">127.0.0.1</code>. Every browser mutation
          crosses SentinelGate, verifies against the live DOM, and writes to a hash-chained{" "}
          <code className="font-mono text-[var(--ink)]">orvima.trace/1</code> log.
        </p>

        <section className="mt-12">
          <h2 className="text-xl font-semibold text-[var(--ink)]">CLI Commands</h2>
          <div className="mt-4 divide-y divide-[var(--line)] rounded-2xl border border-[var(--line)] bg-[var(--surface)]">
            {CLI_COMMANDS.map(([cmd, desc]) => (
              <div key={cmd} className="grid gap-2 p-4 md:grid-cols-[340px_1fr] md:items-center">
                <code className="font-mono text-xs text-[var(--accent)]">{cmd}</code>
                <span className="text-sm text-[var(--dim)]">{desc}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="mt-12">
          <h2 className="text-xl font-semibold text-[var(--ink)]">Core MCP Pack (22 Verified Tools)</h2>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            {CORE_TOOLS.map(([name, desc]) => (
              <div key={name} className="rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-5">
                <div className="font-mono text-xs font-semibold text-[var(--accent)]">{name}</div>
                <p className="mt-2 text-sm leading-relaxed text-[var(--dim)]">{desc}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mt-12 rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-6">
          <h2 className="text-lg font-semibold text-[var(--ink)]">HTTP Control Surfaces (:8301)</h2>
          <ul className="mt-4 space-y-2.5 font-mono text-xs text-[var(--dim)]">
            {ENDPOINTS.map(([route, desc]) => (
              <li key={route}>
                <span className="text-[var(--accent)]">{route}</span>: {desc}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </main>
  );
}
