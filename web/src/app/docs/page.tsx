import Link from "next/link";

const CLI_COMMANDS = [
  ["orvima mcp --packs core --watch", "Start guarded MCP server (~28 browser/gate tools) + live viewport & /phone queue on :8301"],
  ["orvima proxy -- npx @playwright/mcp@latest", "Wrap any external stdio MCP server behind SentinelGate + hash-chained traces"],
  ["orvima hud", "Launch the Wispr-style ambient desktop pill HUD connected to 127.0.0.1:8301"],
  ["orvima serve", "Start the local FastAPI control dashboard (/), /hud, and /phone approval UI"],
  ["orvima trace audit <file.jsonl>", "Verify hash-chain integrity, gate ordering, and ungated HTTP effects"],
  ["orvima trace view <file.jsonl>", "Compile a trace into a zero-CDN single-file HTML flight recorder"],
  ["orvima learn <file.jsonl> --name <recipe>", "Compile a verified trace into a deterministic Errand recipe JSON"],
  ["orvima run \"<goal>\"", "Run the headless autonomous agent loop (--mode demo for offline simulator)"],
  ["orvima doctor", "Check installed browser, profile, port 8301, LLM endpoint, and optional extras"],
];

const CORE_TOOLS = [
  ["browse_navigate / browse_click / browse_type / browse_fill", "DOM-verified actions with hit-test occlusion guards and expect_url/expect_text/expect_count assertions."],
  ["browse_snapshot / browse_extract / browse_screenshot", "Bounded accessibility + text extraction so untrusted pages cannot flood your context window."],
  ["browse_eval / browse_eval_audit", "Audited JS escape hatch explicitly annotated non-read-only, paired with an eval audit trail."],
  ["gate_classify / gate_describe_action / gate_risk_concepts", "Local Sentinel policy inspection for safe, outward, and destructive risk tiers."],
  ["goal_list_recipes / goal_route", "Deterministic Errands recipe router — matches reviewed recipes or refuses cleanly."],
  ["vision_ocr_screenshot", "Local Tesseract + OpenCV fallback for Canvas, PDFs, or image-only UI."],
];

export default function DocsPage() {
  return (
    <main className="min-h-screen bg-[#07090d] text-[#eef2f7]">
      <header className="border-b border-white/10 bg-[#07090d]/90 backdrop-blur-xl">
        <nav className="mx-auto flex max-w-5xl items-center justify-between px-5 py-4">
          <Link href="/" className="flex items-center gap-2 font-mono text-sm font-bold">
            <span className="h-2.5 w-2.5 rounded-full bg-[#F5A524]" />
            <span>orvima</span>
          </Link>
          <div className="flex items-center gap-5 text-sm text-[#8b95a7]">
            <Link href="/" className="hover:text-white">Home</Link>
            <a href="https://github.com/Sachitt-AV-08/orvima" target="_blank" rel="noopener noreferrer" className="hover:text-white">
              GitHub
            </a>
          </div>
        </nav>
      </header>

      <div className="mx-auto max-w-5xl px-5 py-16">
        <p className="font-mono text-xs uppercase tracking-[0.2em] text-[#F5A524]">Documentation</p>
        <h1 className="mt-3 text-4xl font-semibold tracking-tight text-white">CLI, MCP Firewall &amp; Trace Reference</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-[#9ca6b8]">
          Orvima runs locally on <code className="font-mono text-white">127.0.0.1</code>. Every browser mutation is
          guarded by SentinelGate, verified against the live DOM, and written to a hash-chained{" "}
          <code className="font-mono text-white">orvima.trace/1</code> log.
        </p>

        <section className="mt-12">
          <h2 className="text-xl font-semibold text-white">CLI Commands</h2>
          <div className="mt-4 divide-y divide-white/10 rounded-2xl border border-white/10 bg-[#0d1017]">
            {CLI_COMMANDS.map(([cmd, desc]) => (
              <div key={cmd} className="grid gap-2 p-4 md:grid-cols-[340px_1fr] md:items-center">
                <code className="font-mono text-xs text-[#F5A524]">{cmd}</code>
                <span className="text-sm text-[#9ca6b8]">{desc}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="mt-12">
          <h2 className="text-xl font-semibold text-white">Core MCP Pack (`--packs core`)</h2>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            {CORE_TOOLS.map(([name, desc]) => (
              <div key={name} className="rounded-2xl border border-white/10 bg-[#0d1017] p-5">
                <div className="font-mono text-xs font-semibold text-[#F5A524]">{name}</div>
                <p className="mt-2 text-sm leading-relaxed text-[#9ca6b8]">{desc}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mt-12 rounded-2xl border border-white/10 bg-[#0d1017] p-6">
          <h2 className="text-lg font-semibold text-white">HTTP Control Surfaces (:8301)</h2>
          <ul className="mt-3 space-y-2 font-mono text-xs text-[#9ca6b8]">
            <li><span className="text-[#F5A524]">GET /</span> — Live control dashboard (sessions, 1fps viewport, timeline, Sentinel queue)</li>
            <li><span className="text-[#F5A524]">GET /hud</span> — Wispr-style ambient floating pill UI + Ctrl+K command bar</li>
            <li><span className="text-[#F5A524]">GET /phone</span> — Mobile-first approval queue (zero-CDN, textContent-only)</li>
            <li><span className="text-[#F5A524]">GET /api/gate/stats</span> — Gate status (on / degraded / off) &amp; stats</li>
          </ul>
        </section>
      </div>
    </main>
  );
}
