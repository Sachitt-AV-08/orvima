# Design: Orvima

The locked system (`OpenDesign` + `Hallmark`). Every page, cockpit, and launch surface shares these tokens. Change on purpose; this file is the rule.

## System
- Genre: `modern-minimal` (developer safety & local-first autonomy cockpit)
- Character: `exact, calm under load, unmistakably local`
- Theme: Obsidian Slate & Electric Blue (`#090a0f` base / `#3b82f6` blue signal — zero orange, zero red)
- Architecture: Monolithic dark surfaces (steps `#090a0f` -> `#0f1117` -> `#12151d`) with crisp 1px hairlines (`#1e2330`), zero purple-to-blue gradients, zero ambient blobs, zero glow shadows.

## Tokens
Source of truth lives in `web/src/app/globals.css` (`:root`):
```css
:root {
  color-scheme: dark;
  --background: #090a0f;
  --bg-soft: #0f1117;
  --card: #12151d;
  --line: #1e2330;
  --line-bright: #2b3242;
  --fg: #f0f2f6;
  --fg-dim: #9aa3b2;
  --fg-faint: #6c7587;
  --accent: #3b82f6;
  --accent-dim: #2563eb;
  --accent-ink: #f8fafc;
  --good: #4ec9a0;
  --danger: #818cf8;
  --font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
}
```
Spacing follows a strict `4px` base grid (`8px`, `12px`, `16px`, `20px`, `24px`, `32px`). All metrics, latencies, and step counters use `font-mono tabular-nums`.

## Controls
- **Primary CTA**: `bg-accent text-accent-ink hover:bg-accent-dim` · radius `9999px` (`rounded-full`) or `8px` (`rounded-lg`) · height `36px`/`40px`
- **Secondary / Ghost**: `border border-line bg-bg-soft text-fg hover:border-line-bright` · same radius and height
- **Sentinel Hold**: `border-danger/50 bg-danger/10 text-danger` — cool indigo-blue hold/confirm gate for irreversible actions (no orange/red)
- **Focus Ring**: Instant `:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }` on every control
- **Code & Commands**: Styled `<code>` pills (`bg-bg-soft border border-line px-1.5 py-0.5 rounded font-mono text-xs`), never raw markdown backticks in rendered UI.

## Motion
- Character: `brisk, deterministic` (`120–180ms` ease-out transitions on `transform` and `opacity` only; never `transition: all` or layout `width`/`height` tweening; full `prefers-reduced-motion: reduce` instant settlement).

## Exports
- **Tailwind CSS**: `web/tailwind.config.ts`
- **shadcn/ui**: `web/components.json` + `web/src/lib/utils.ts` + `web/src/components/ui/*`
- **Hallmark Baseline**: `.hallmark/` (`.gitignore`-safe screenshot + audit baseline)
- **Launch Video**: `launch-film/` (`HyperFrames` multi-scene composition)
