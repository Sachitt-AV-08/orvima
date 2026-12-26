import type { Metadata } from "next";
import { Ring } from "../chat/icons";
import "./docs.css";

export const metadata: Metadata = {
  title: "Orvima docs",
  description: "Install Orvima, connect it to your AI app, say yes from your phone or PC, and the commands and addresses it gives you.",
  alternates: { canonical: "/docs/" },
};

const COMMANDS = [
  ["orvima mcp --watch", "Connects Orvima to an AI app. --watch also opens the page where you say yes."],
  ["orvima serve --mode real", "Runs Orvima on its own, for Orvima Chat and the Studio, at 127.0.0.1:8301."],
  ['orvima run "your request"', "Does one job from the terminal. This one doesn’t stop to ask, so use it with care."],
  ['orvima crew "your request"', "Splits a request into tasks and runs them side by side."],
  ["orvima keys", "Saves free AI keys on your computer, or checks them."],
  ["orvima doctor", "Checks your browser, the port, the AI and the extras."],
  ["orvima demo", "A tour that needs no setup and no AI."],
  ["orvima proxy --watch -- npx @playwright/mcp@latest", "Puts Orvima’s stop in front of another MCP server. Tools it doesn’t know wait for your yes."],
  ["orvima trace audit file.jsonl", "Checks that a saved record of a job hasn’t been changed."],
  ["orvima learn file.jsonl --name my-recipe", "Turns a job that worked into a recipe you can run again."],
];

const TOOLS = [
  ["Websites", "browse_navigate, browse_snapshot, browse_click, browse_fill", "Opens pages, reads them, fills in forms and checks that each step worked."],
  ["Apps on your PC", "desktop_open, desktop_snapshot, desktop_click", "New. Tried on Windows 11 so far."],
  ["Your screen", "screen_point, screen_draw, screen_clear", "Circles, underlines and labels things to show you. It never clicks. Windows only."],
  ["Android phone", "android_snapshot, android_tap, android_type", "An early preview. Needs a connected phone."],
  ["Pictures and scans", "vision_ocr, vision_ocr_screenshot, vision_find_text", "Reads words in images on your computer. Needs the free Tesseract program."],
  ["The stop", "gate_classify, gate_describe_action", "Judges how risky a step is before it happens."],
  ["Recipes", "goal_list_recipes, goal_route", "Matches a job to a reviewed recipe, or says it has none."],
];

const PAGES = [
  ["/phone", "Where you say yes or no. It works on a phone screen and asks for your password."],
  ["/", "Orvima Chat."],
  ["/control", "The control page: watch a job live, pause it or stop it."],
  ["/hud", "A small floating window with a command box."],
  ["/api/health", "Says whether Orvima is running, and which version."],
];

export default function DocsPage() {
  return (
    <>
      <header className="dh">
        <a href="/" className="logo">
          <Ring />
          Orvima
        </a>
        <a href="/#install">Install</a>
        <a href="/chat/">Chat</a>
        <a href="https://github.com/Sachitt-AV-08/orvima">GitHub</a>
      </header>
      <main className="docs">
        <h1>Docs</h1>

        <section>
          <h2>Install it</h2>
          <p>You need Git, uv and one of Chrome, Edge or Brave. All are free. Then run this in PowerShell or a terminal:</p>
          <pre tabIndex={0}>{'uv tool install "orvima[mcp] @ git+https://github.com/Sachitt-AV-08/orvima"'}</pre>
          <p>
            To get uv on Windows, run <code>winget install astral-sh.uv</code>. For voice, use <code>orvima[mcp,voice]</code> in the same line.
          </p>
        </section>

        <section>
          <h2>Connect it, then say yes</h2>
          <p>In Claude Code, run this. Choose your own password first.</p>
          <pre tabIndex={0}>claude mcp add orvima -e ORVIMA_API_TOKEN=choose-a-password -- orvima mcp --watch</pre>
          <p>
            When Orvima stops at a risky step, open <code>http://127.0.0.1:8301/phone</code>, type that password once, and say yes or no. One yes is for one
            step. For Cursor and VS Code, see <a href="/#install">the setup on the home page</a>.
          </p>
          <p>
            The stop follows rules, so it can hold a harmless click or miss a risky one. In today’s version it can miss a button that the AI picks by its code
            name instead of its label. The fix comes in the next version.
          </p>
        </section>

        <section>
          <h2>Commands</h2>
          <dl>
            {COMMANDS.map(([cmd, what]) => (
              <div key={cmd}>
                <dt>
                  <code>{cmd}</code>
                </dt>
                <dd>{what}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section>
          <h2>Tools your AI can use</h2>
          <p>87 come as standard, and the voice extra adds 18. These are the ones you’ll meet first.</p>
          <dl>
            {TOOLS.map(([name, tools, what]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>
                  {what}
                  <code>{tools}</code>
                </dd>
              </div>
            ))}
          </dl>
        </section>

        <section>
          <h2>Pages at 127.0.0.1:8301</h2>
          <dl>
            {PAGES.map(([path, what]) => (
              <div key={path}>
                <dt>
                  <code>{path}</code>
                </dt>
                <dd>{what}</dd>
              </div>
            ))}
          </dl>
        </section>
      </main>
    </>
  );
}
