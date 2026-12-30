"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { glassAt, hourNow, skyAt, type Sky } from "../chat/clock";
import { Icon, Ring, type IconName } from "../chat/icons";
import Made, { type MadeThing } from "../chat/Made";
import Code, { Part } from "./Code";
import "./ide.css";

type View = "code" | "screen" | "phone" | "web" | "make" | "safe" | "keys" | "setup";
type Look = "day" | "eve" | "clock";
type Data = Record<string, unknown>;
type Reply = { ok: boolean; status: number; data: Data };
type Peer = { id: string; kind: string; hostname?: string; screen: string };
type Phone = { serial: string; transport?: string; model?: string; state?: string };
type Job = { id: string; status: string; goal: string };
type Key = { id: string; key_prefix: string; label: string; revoked: boolean };
type Usage = { requests_today: number; media_today: number; max_requests_per_day: number; max_media_per_day: number };
type Host = { gpu_name?: string; modalities?: Record<string, { ready?: boolean; mode?: string }> };
type Did = { id: string; at: string; what: string; how: string; ok: boolean };
interface InstallEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: string }>;
}

const VIEWS: [View, string, IconName][] = [
  ["code", "Code", "file"],
  ["screen", "Screen", "pc"],
  ["phone", "Phone", "phone"],
  ["web", "Browser", "web"],
  ["make", "Make", "cube"],
  ["safe", "Safety", "lock"],
  ["keys", "Keys", "key"],
  ["setup", "Setup", "gear"],
];
const LOOKS: [Look, string][] = [
  ["day", "Day"],
  ["eve", "Evening"],
  ["clock", "By the clock"],
];
const KINDS = [
  ["3d", "3D model"],
  ["image", "Picture"],
  ["video", "Clip"],
  ["voice", "Voice"],
  ["chat", "Text"],
] as const;
type Kind = (typeof KINDS)[number][0];
const BRAINS = [
  ["auto", "Whatever is ready"],
  ["gemini", "Google Gemini"],
  ["claude", "Claude"],
  ["openai", "OpenAI or Groq"],
  ["bhaasm", "Bhaasm"],
  ["pool", "The free AIs you saved keys for"],
];
const PUBLIC = "https://api.orvima.in";
const HERE = "http://127.0.0.1:8301";
const EYES = { warm: 12, size: 16, space: 1.8, sea: true, rest: false };

/** What each call was for, in the words a person would use. */
const CALLS: [RegExp, string][] = [
  [/^\/api\/chat|v1\/chat/, "Asked the AI"],
  [/media\/generate|v1\/media/, "Made something"],
  [/remote\/input/, "Used the other screen"],
  [/remote\/brain/, "Gave a screen a job"],
  [/android\/run/, "Gave the phone a job"],
  [/android\/snapshot/, "Read the phone’s screen"],
  [/android\/action/, "Tapped on the phone"],
  [/android\/connect/, "Connected a phone"],
  [/sessions\/.+\/goal/, "Started a browser job"],
  [/sessions$/, "Opened a browser"],
  [/sentinel/, "Tried the safety stop"],
  [/users\/keys/, "Changed a key"],
];

const words = (d: Data | null, other: string) => {
  const said = d && [d.detail, d.error, d.reason, d.message, d.result, d.answer, d.summary].find((w) => typeof w === "string" && w.trim());
  return said ? String(said) : other;
};
const get = (k: string) => {
  try {
    return localStorage.getItem(k);
  } catch {
    return null;
  }
};
const put = (k: string, v: string) => {
  try {
    if (v) localStorage.setItem(k, v);
    else localStorage.removeItem(k);
  } catch {}
};

export default function OrvimaIde() {
  const [view, setView] = useState<View>("code");
  const [base, setBase] = useState("");
  const [address, setAddress] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState("");
  const [online, setOnline] = useState<boolean | null>(null);
  const [did, setDid] = useState<Did[]>([]);
  const [logOpen, setLogOpen] = useState(false);
  const [toast, setToast] = useState("");
  const [fileName, setFileName] = useState("");
  const [wanted, setWanted] = useState("");

  const [look, setLook] = useState<Look | null>(null);
  const [eyes, setEyes] = useState(EYES);
  const [eyesOpen, setEyesOpen] = useState(false);
  const [focus, setFocus] = useState(false);
  const [q, setQ] = useState("");
  const finder = useRef<HTMLDialogElement | null>(null);
  const canvas = useRef<HTMLCanvasElement | null>(null);
  const eyesBtn = useRef<HTMLButtonElement | null>(null);
  const eyesBox = useRef<HTMLDivElement | null>(null);

  const [peers, setPeers] = useState<Peer[]>([]);
  const [peer, setPeer] = useState("local:desktop");
  const [phones, setPhones] = useState<Phone[]>([]);
  const [phone, setPhone] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [host, setHost] = useState<Host | null>(null);
  const [caller, setCaller] = useState<unknown>(null);
  const [me, setMe] = useState<{ email: string; name: string } | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [keys, setKeys] = useState<Key[]>([]);

  const [brain, setBrain] = useState("auto");
  const [model, setModel] = useState("");
  const [aiKey, setAiKey] = useState("");
  const [editor, setEditor] = useState("pool");

  const say = useCallback((s: string) => setToast(s), []);
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(""), 5000);
    return () => window.clearTimeout(t);
  }, [toast]);

  /* ---- what was chosen before ---- */
  useEffect(() => {
    const local = /^(127\.0\.0\.1|localhost)$/.test(location.hostname);
    const was = get("orvima_ide_backend") || "";
    const old = /\.lhr\.life|\.serveousercontent\.com/.test(was);
    const far = /^https?:\/\/(127\.0\.0\.1|localhost)/.test(was) && !local && get("orvima_where") !== "local";
    let own: string | null = null;
    try {
      own = local ? sessionStorage.getItem("orvima_own_run") : null;
    } catch {}
    // Inside the laptop app the page and Orvima share one address.
    const start = own !== null ? location.origin : was && !old && !far ? was : local ? HERE : PUBLIC;
    setBase(start);
    setAddress(start);
    setPassword(own || get("orvima_ide_api_key") || "");
    setToken(get("orvima_ide_session_token") || "");
    setAiKey(get("orvima_ide_provider_key") || "");
    setEditor(get("orvima-ide-ai") || "pool");
    const l = get("orvima-look") as Look | null;
    setLook(LOOKS.some(([v]) => v === l) ? l : matchMedia("(prefers-color-scheme: dark)").matches ? "eve" : "day");
    try {
      const kept = JSON.parse(get("orvima-ide-eyes") || "{}");
      setEyes({
        warm: typeof kept.warm === "number" ? kept.warm : EYES.warm,
        size: typeof kept.size === "number" ? kept.size : EYES.size,
        space: typeof kept.space === "number" ? kept.space : EYES.space,
        sea: kept.sea !== false,
        rest: kept.rest === true,
      });
    } catch {}
    if ("serviceWorker" in navigator && location.protocol === "https:") navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  }, []);

  /* ---- the look: the chat's own choice, and kinder to the eyes ---- */
  useEffect(() => {
    if (!look) return;
    const page = document.documentElement;
    const target = (): Sky => {
      if (look === "clock") return skyAt(hourNow(), innerWidth < 821);
      const night = look === "eve" ? 1 : 0;
      return { x: 0.8, y: 0.3 + 0.42 * night, r: 0.3, night, deep: 0, moon: 0, clear: 0, waves: 0 };
    };
    let draw = () => {};
    const wear = () => {
      page.classList.toggle("eve", look === "clock" ? glassAt(hourNow(), target()).evening : look === "eve");
      draw();
    };
    const begin = () => {
      if (window.sky && canvas.current) draw = window.sky(canvas.current, () => ({ ...target(), time: 0 }));
      wear();
    };
    wear();
    let tag: HTMLScriptElement | null = null;
    if (window.sky) begin();
    else {
      tag = document.createElement("script");
      tag.src = "/glass/sky.js";
      tag.onload = begin;
      document.head.appendChild(tag);
    }
    const tick = look === "clock" ? window.setInterval(wear, 60000) : 0;
    addEventListener("resize", wear);
    return () => {
      if (tag) tag.onload = null;
      window.clearInterval(tick);
      removeEventListener("resize", wear);
    };
  }, [look]);

  useEffect(() => {
    const page = document.documentElement;
    page.style.setProperty("--w", `${eyes.warm}%`);
    page.style.setProperty("--fs", `${eyes.size}px`);
    page.style.setProperty("--lh", String(eyes.space));
    page.classList.toggle("plain", !eyes.sea);
  }, [eyes]);
  useEffect(() => {
    document.documentElement.classList.toggle("focus", focus);
  }, [focus]);
  useEffect(() => {
    if (!eyes.rest) return;
    const t = window.setInterval(() => say("Time to look at something far away for 20 seconds."), 20 * 60000);
    return () => window.clearInterval(t);
  }, [eyes.rest, say]);
  const tune = (next: Partial<typeof EYES>) =>
    setEyes((now) => {
      const all = { ...now, ...next };
      put("orvima-ide-eyes", JSON.stringify(all));
      return all;
    });
  const wearLook = (l: Look) => {
    setLook(l);
    put("orvima-look", l);
  };

  /* ---- talking to Orvima ---- */
  const call = useCallback(
    async (path: string, init: RequestInit = {}, quiet = false): Promise<Reply> => {
      const headers = new Headers(init.headers);
      if (init.body) headers.set("Content-Type", "application/json");
      if (password) headers.set("X-API-Key", password);
      if (token) headers.set("Authorization", `Bearer ${token}`);
      const note = (ok: boolean, how: string) => {
        if (quiet) return;
        const what = CALLS.find(([re]) => re.test(path))?.[1] || "Talked to Orvima";
        setDid((all) => [{ id: Math.random().toString(36).slice(2), at: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }), what, how, ok }, ...all].slice(0, 40));
      };
      try {
        const res = await fetch(base + path, { ...init, headers });
        const data = (await res.json().catch(() => ({}))) as Data;
        const ok = res.ok && data.ok !== false;
        // The server's own words for this one are for programmers.
        if (res.status === 401 && password && !/\/users\/(login|register)$/.test(path)) data.detail = "Orvima didn’t accept the key this page uses. Check it under Keys.";
        note(ok, ok ? "Done" : words(data, `It answered ${res.status}`));
        return { ok, status: res.status, data };
      } catch (e) {
        if ((e as Error).name === "AbortError") throw e;
        note(false, "No answer");
        return { ok: false, status: 0, data: { detail: "I couldn’t reach Orvima. Check the connection under Setup." } };
      }
    },
    [base, password, token]
  );
  const post = useCallback((path: string, body: Data, more: RequestInit = {}) => call(path, { method: "POST", body: JSON.stringify(body), ...more }), [call]);

  const loadMe = useCallback(async () => {
    if (!token && !password.startsWith("orv_")) return;
    const r = await call("/api/users/me", {}, true);
    if (!r.ok) return;
    setMe((r.data.user as { email: string; name: string }) || null);
    setUsage((r.data.usage as Usage) || null);
    setKeys((r.data.keys as Key[]) || []);
  }, [call, token, password]);

  const loadJobs = useCallback(async () => {
    const r = await call("/api/sessions", {}, true);
    if (r.ok) setJobs((r.data.sessions as Job[]) || []);
  }, [call]);

  const loadScreens = useCallback(async () => {
    const [a, b] = await Promise.all([call("/api/remote/peers", {}, true), call("/api/android/devices", {}, true)]);
    if (a.ok) setPeers((a.data.peers as Peer[]) || []);
    if (b.ok) setPhones((b.data.devices as Phone[]) || []);
  }, [call]);

  const onPublic = base === PUBLIC && !password;
  const sync = useCallback(async () => {
    if (!base) return;
    const up = await call("/api/health", {}, true);
    setOnline(up.ok);
    if (!up.ok) return;
    loadMe();
    // The public server is nobody's own computer, so it isn't asked about devices.
    if (onPublic) return;
    loadJobs();
    loadScreens();
    const c = await call("/api/media/capabilities", {}, true);
    if (c.ok) {
      setHost(((c.data.worker || c.data.host) as Host) || null);
      setCaller(c.data.host || null);
    }
  }, [base, call, loadMe, loadJobs, loadScreens, onPublic]);
  useEffect(() => {
    sync();
  }, [sync]);

  const ask = useCallback(
    async (system: string, prompt: string, signal: AbortSignal) => {
      // Where the file goes is the person's choice, so nothing here falls back to another AI.
      const own = !onPublic && editor === "key" && aiKey.trim();
      const r = await post(
        "/api/chat",
        { system, prompt, provider: onPublic || own ? "auto" : editor, max_tokens: 4096, temperature: 0.2 },
        { signal, headers: own ? { "X-Provider-Key": own } : {} }
      );
      if (r.status === 503 && !onPublic)
        throw new Error(editor === "pool" ? "No free AI keys are saved yet. Add one in Orvima Chat, under Settings, or pick another AI below." : "That AI isn’t running. Pick another one below.");
      if (!r.ok) throw new Error(words(r.data, "Orvima couldn’t answer just now."));
      return String(r.data.reply || "").trim();
    },
    [post, editor, aiKey, onPublic]
  );
  const reader = onPublic ? (
    <p className="fine">This goes to a small AI on Orvima’s public server. It’s often wrong about code, so check the change, and leave out anything private.</p>
  ) : (
    <label className="fine">
      This text goes to
      <select
        value={editor}
        onChange={(e) => {
          setEditor(e.target.value);
          put("orvima-ide-ai", e.target.value);
        }}
      >
        <option value="pool">the free AIs you saved keys for</option>
        <option value="ollama">an AI on this computer</option>
        {(aiKey.trim() || editor === "key") && <option value="key">the AI your own key is for</option>}
      </select>
    </label>
  );

  /* ---- keys and small doors ---- */
  const go = useCallback((v: View) => {
    setView(v);
    if (v !== "code") setFocus(false);
  }, []);
  const come = useCallback(() => go("code"), [go]);
  const openFinder = useCallback(() => {
    setQ("");
    if (!finder.current?.open) finder.current?.showModal();
  }, []);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && k === "k") {
        e.preventDefault();
        openFinder();
      } else if ((e.ctrlKey || e.metaKey) && k === "j") {
        e.preventDefault();
        setLogOpen((v) => !v);
      } else if (e.key === "Escape") setEyesOpen(false);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [openFinder]);
  useEffect(() => {
    if (!eyesOpen) return;
    const away = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!eyesBox.current?.contains(t) && !eyesBtn.current?.contains(t)) setEyesOpen(false);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [eyesOpen]);

  const [install, setInstall] = useState<InstallEvent | null>(null);
  const [installed, setInstalled] = useState(false);
  useEffect(() => {
    setInstalled(matchMedia("(display-mode: standalone)").matches);
    const ready = (e: Event) => {
      e.preventDefault();
      setInstall(e as InstallEvent);
    };
    addEventListener("beforeinstallprompt", ready);
    return () => removeEventListener("beforeinstallprompt", ready);
  }, []);

  const doors = useMemo(
    () =>
      [
        ...VIEWS.map(([v, n]) => [`Go to ${n}`, () => go(v)] as const),
        ["Focus on the code", () => (setView("code"), setFocus(true))] as const,
        ...LOOKS.map(([v, n]) => [`Look: ${n}`, () => wearLook(v)] as const),
        ["Show what happened", () => setLogOpen(true)] as const,
        ["Check the connection", () => sync()] as const,
        ["Open Orvima Chat", () => location.assign("/chat/")] as const,
      ].filter(([n]) => n.toLowerCase().includes(q.trim().toLowerCase())),
    [q, go, sync]
  );
  const open = (run: () => void) => {
    finder.current?.close();
    run();
  };

  const brainBox = (
    <details className="more">
      <summary>Which AI does it</summary>
      <div>
        <label>
          AI
          <select className="fld" value={brain} onChange={(e) => setBrain(e.target.value)}>
            {BRAINS.map(([v, n]) => (
              <option key={v} value={v}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <label>
          Model, if you want a certain one
          <input className="fld" value={model} onChange={(e) => setModel(e.target.value)} />
        </label>
        <label>
          Your key for it
          <input
            className="fld"
            type="password"
            autoComplete="off"
            value={aiKey}
            onChange={(e) => {
              setAiKey(e.target.value);
              put("orvima_ide_provider_key", e.target.value);
            }}
          />
        </label>
        <p className="hint">The key stays in this browser and goes to your Orvima with each job.</p>
      </div>
    </details>
  );
  const shared = { post, call, say, brain, model: model.trim(), aiKey: aiKey.trim(), brainBox, onPublic };

  return (
    <>
      <canvas id="wp" ref={canvas} aria-hidden="true" />
      <div className="app">
        <header className="bar">
          <a className="brand" href="/">
            <Ring />
            <span>Orvima</span>
          </a>
          <span className="where">{view === "code" ? fileName : VIEWS.find(([v]) => v === view)![1]}</span>
          <a className="btn" href="/chat/">
            <Icon n="chat" />
            <span>Chat</span>
          </a>
          <button type="button" className="btn" onClick={openFinder} title="Ctrl+K">
            <Icon n="find" />
            <span>Find or run</span>
          </button>
          <button type="button" className="btn" aria-pressed={focus} onClick={() => (setFocus(!focus), setView("code"))}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M4 9V5h4M20 9V5h-4M4 15v4h4M20 15v4h-4" />
            </svg>
            <span>Focus</span>
          </button>
          <button type="button" className="btn" ref={eyesBtn} aria-expanded={eyesOpen} onClick={() => setEyesOpen(!eyesOpen)}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M2.5 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12Z" />
              <circle cx="12" cy="12" r="2.800" />
            </svg>
            <span>Eye comfort</span>
          </button>
        </header>

        <nav aria-label="Pages">
          {VIEWS.map(([v, n, i]) => (
            <button key={v} type="button" aria-current={v === view ? "page" : undefined} onClick={() => go(v)}>
              <Icon n={i} />
              {n}
            </button>
          ))}
        </nav>

        <main>
          {/* Kept while other pages are open, so nothing typed is lost. */}
          <div hidden={view !== "code"} className="hold">
            <Code ask={ask} reader={reader} say={say} onOpen={setFileName} onCome={come} wanted={wanted} />
          </div>
          {view === "screen" && <Screen {...shared} base={base} password={password} peers={peers} peer={peer} setPeer={setPeer} scan={loadScreens} />}
          {view === "phone" && <PhonePage {...shared} base={base} phones={phones} phone={phone} setPhone={setPhone} scan={loadScreens} />}
          {view === "web" && <Browser {...shared} jobs={jobs} load={loadJobs} />}
          {view === "make" && (
            <Make
              {...shared}
              base={base}
              password={password}
              host={host}
              caller={caller}
              after={loadMe}
              openCode={() => {
                setWanted("flange.forma");
                setFileName("flange.forma");
                go("code");
              }}
            />
          )}
          {view === "safe" && <Safety {...shared} />}
          {view === "keys" && (
            <Keys
              {...shared}
              base={base}
              password={password}
              me={me}
              usage={usage}
              keys={keys}
              load={loadMe}
              setPassword={(v) => (setPassword(v), put("orvima_ide_api_key", v))}
              signIn={(t, k) => {
                if (t) {
                  setToken(t);
                  put("orvima_ide_session_token", t);
                }
                if (k) {
                  setPassword(k);
                  put("orvima_ide_api_key", k);
                }
              }}
              signOut={() => {
                setToken("");
                put("orvima_ide_session_token", "");
                setMe(null);
                setUsage(null);
                setKeys([]);
              }}
            />
          )}
          {view === "setup" && (
            <Sheet title="Setup" lead="Where Orvima runs, and how to keep the IDE in its own window.">
              <div className="two">
                <form
                  className="box"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const to = address.trim().replace(/\/+$/, "");
                    if (!/^https?:\/\/[^\s/]+/.test(to)) return say("That isn’t an address. It starts with http:// or https://.");
                    setOnline(null);
                    put("orvima_where", /^https?:\/\/(127\.0\.0\.1|localhost)/.test(to) ? "local" : to === PUBLIC ? "public" : "other");
                    put("orvima_ide_backend", to);
                    if (to === base) sync();
                    else setBase(to);
                  }}
                >
                  <h3>Where Orvima runs</h3>
                  <div className="row">
                    <button type="button" className="btn f" onClick={() => setAddress(HERE)}>
                      This computer
                    </button>
                    <button type="button" className="btn f" onClick={() => setAddress(PUBLIC)}>
                      Public server
                    </button>
                  </div>
                  <label>
                    Address
                    <input className="fld" value={address} spellCheck={false} onChange={(e) => setAddress(e.target.value)} />
                  </label>
                  <button className="btn k">Connect</button>
                  <p role="status">{online ? "Connected." : online === null ? "Checking…" : "No answer from there. Is Orvima running?"}</p>
                </form>
                <div className="box">
                  <h3>In its own window</h3>
                  <p>{installed ? "You’re using it that way now." : install ? "It opens like any other app. It still needs an Orvima to connect to." : "In Chrome, Edge or Brave, use the install button in the address bar."}</p>
                  {install && !installed && (
                    <button
                      type="button"
                      className="btn k"
                      onClick={async () => {
                        await install.prompt();
                        if ((await install.userChoice).outcome === "accepted") setInstalled(true);
                        setInstall(null);
                      }}
                    >
                      Install the app
                    </button>
                  )}
                  <h3>Orvima on your computer</h3>
                  <p>It runs there, so it can use your screen, phone and browser.</p>
                  <a className="btn f" href="https://orvima.in/docs/" target="_blank" rel="noopener">
                    See the steps
                  </a>
                </div>
              </div>
            </Sheet>
          )}
        </main>

        <footer className="act">
          <button type="button" aria-expanded={logOpen} onClick={() => setLogOpen(!logOpen)} title="Ctrl+J">
            <i className={online ? "ok" : online === null ? "" : "off"} />
            <span>
              {online ? "Connected" : online === null ? "Checking" : "Not connected"} to {base === PUBLIC ? "the public server" : /127\.0\.0\.1|localhost/.test(base) ? "this computer" : base.replace(/^https?:\/\//, "")}
              {did[0] && `. ${did[0].what}, ${did[0].at}`}
            </span>
            <Icon n="down" />
          </button>
          {logOpen && (
            <ol>
              {did.length === 0 && <li className="none">Nothing yet. What Orvima does from this page shows up here.</li>}
              {did.map((d) => (
                <li key={d.id}>
                  <span>{d.at}</span>
                  <span>{d.what}</span>
                  <span className={d.ok ? "" : "bad"}>{d.how}</span>
                </li>
              ))}
            </ol>
          )}
        </footer>
      </div>

      {eyesOpen && look && (
        <div className="pop" ref={eyesBox} role="group" aria-label="Eye comfort">
          <div className="seg" role="group" aria-label="Look">
            {LOOKS.map(([v, n]) => (
              <button key={v} type="button" aria-pressed={v === look} onClick={() => wearLook(v)}>
                {n}
              </button>
            ))}
          </div>
          <label>
            Warmth
            <input type="range" min="0" max="45" value={eyes.warm} onChange={(e) => tune({ warm: +e.target.value })} />
          </label>
          <label>
            Text size
            <input type="range" min="14" max="22" value={eyes.size} onChange={(e) => tune({ size: +e.target.value })} />
          </label>
          <label>
            Line spacing
            <input type="range" min="1.5" max="2.2" step="0.1" value={eyes.space} onChange={(e) => tune({ space: +e.target.value })} />
          </label>
          <label className="sw">
            Show the sea at the edges
            <input type="checkbox" checked={eyes.sea} onChange={(e) => tune({ sea: e.target.checked })} />
          </label>
          <label className="sw">
            Remind me to look away every 20 minutes
            <input type="checkbox" checked={eyes.rest} onChange={(e) => tune({ rest: e.target.checked })} />
          </label>
        </div>
      )}

      <dialog ref={finder} aria-label="Find or run" onClick={(e) => e.target === e.currentTarget && e.currentTarget.close()}>
        <input
          aria-label="Find or run"
          placeholder="Go somewhere or do something"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && doors[0]) {
              e.preventDefault();
              open(doors[0][1]);
            }
          }}
        />
        <div>
          {doors.map(([n, run]) => (
            <button key={n} type="button" onClick={() => open(run)}>
              {n}
            </button>
          ))}
          {doors.length === 0 && <p>Nothing has that name</p>}
        </div>
      </dialog>

      {toast && (
        <div className="toast" role="status">
          {toast}
        </div>
      )}
    </>
  );
}

/* ---- the other pages ---- */

type Shared = {
  post: (path: string, body: Data, more?: RequestInit) => Promise<Reply>;
  call: (path: string, init?: RequestInit, quiet?: boolean) => Promise<Reply>;
  say: (s: string) => void;
  brain: string;
  model: string;
  aiKey: string;
  brainBox: React.ReactNode;
  onPublic: boolean;
};

function Sheet({ title, lead, children }: { title: string; lead: string; children: React.ReactNode }) {
  return (
    <section className="page">
      <div>
        <h1>{title}</h1>
        <p className="lead">{lead}</p>
        {children}
      </div>
    </section>
  );
}

const OwnOnly = () => <p className="note">The public server can’t reach your devices. Connect to Orvima on your own computer under Setup to use this.</p>;

/** What came back, in words, with everything it said one press away. */
function Answer({ reply, good }: { reply: Reply | null; good: string }) {
  if (!reply) return null;
  return (
    <div className="answer" role="status">
      <p className={reply.ok ? "" : "bad"}>{words(reply.data, reply.ok ? good : "That didn’t work.")}</p>
      <details className="more">
        <summary>Everything it said</summary>
        <pre>{JSON.stringify(reply.data, null, 2)}</pre>
      </details>
    </div>
  );
}

function Screen({ post, brain, model, aiKey, brainBox, onPublic, base, password, peers, peer, setPeer, scan }: Shared & { base: string; password: string; peers: Peer[]; peer: string; setPeer: (id: string) => void; scan: () => void }) {
  const [live, setLive] = useState(false);
  const [tick, setTick] = useState(0);
  const [frame, setFrame] = useState("");
  const [dark, setDark] = useState(false);
  const [goal, setGoal] = useState("");
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState<Reply | null>(null);
  const from = useRef<[number, number] | null>(null);

  useEffect(() => {
    if (!live) return;
    const t = window.setInterval(() => setTick((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, [live]);

  // A picture address can't carry the password, so the picture is fetched and shown from memory.
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!shown || onPublic) return;
    const stop = new AbortController();
    fetch(`${base}/api/remote/frame/${encodeURIComponent(peer)}?t=${tick}`, { headers: password ? { "X-API-Key": password } : {}, signal: stop.signal })
      .then(async (r) => {
        if (!r.ok) throw new Error();
        const next = URL.createObjectURL(await r.blob());
        setDark(false);
        setFrame((old) => {
          if (old) URL.revokeObjectURL(old);
          return next;
        });
      })
      .catch(() => !stop.signal.aborted && setDark(true));
    return () => stop.abort();
  }, [shown, base, peer, tick, password, onPublic]);

  const see = () => {
    setShown(true);
    setTick((n) => n + 1);
  };
  const send = async (action: string, params: Data) => {
    setReply(await post(`/api/remote/input/${encodeURIComponent(peer)}`, { action, params }));
    window.setTimeout(see, 300);
  };
  const spot = (e: React.MouseEvent<HTMLImageElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect();
    const [, w, h] = (peers.find((p) => p.id === peer)?.screen || "").match(/(\d+)x(\d+)/) || [0, 1920, 1080];
    const at = (v: number, all: number, size: number) => Math.round(Math.max(0, Math.min(1, v / Math.max(1, all))) * size);
    return [at(e.clientX - r.left, r.width, +w), at(e.clientY - r.top, r.height, +h)];
  };

  return (
    <Sheet title="Your screens" lead="See this computer or another one, use it with your mouse, or tell Orvima what to do on it.">
      {onPublic && <OwnOnly />}
      <div className="two">
        <div className="box">
          <div className="row">
            <select className="fld grow" aria-label="Which screen" value={peer} onChange={(e) => (setPeer(e.target.value), setFrame(""), setTick((n) => n + 1))}>
              {!peers.some((p) => p.id === peer) && <option value={peer}>{peer === "local:desktop" ? "This computer" : peer}</option>}
              {peers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.id === "local:desktop" ? "This computer" : p.hostname || p.id} ({p.screen})
                </option>
              ))}
            </select>
            <button type="button" className="btn f" onClick={scan}>
              Look for more
            </button>
          </div>
          {frame && !dark ? (
            /* eslint-disable-next-line @next/next/no-img-element */
            <img
              className="mon"
              src={frame}
              alt="The screen now. Click it to click there."
              draggable={false}
              onMouseDown={(e) => (from.current = spot(e))}
              onMouseUp={(e) => {
                const [x, y] = spot(e);
                const s = from.current;
                from.current = null;
                if (e.button !== 0 || !s) return;
                if (Math.abs(x - s[0]) > 28 || Math.abs(y - s[1]) > 28) send("swipe", { x1: s[0], y1: s[1], x2: x, y2: y });
                else send("click", { x, y });
              }}
              onContextMenu={(e) => {
                e.preventDefault();
                const [x, y] = spot(e);
                send("rightclick", { x, y });
              }}
            />
          ) : (
            <div className="mon none">
              <p>{dark ? "No picture from that screen yet. For another computer, run “orvima node” on it. For a phone, open the Orvima app there." : "Press See it now to show the screen here."}</p>
            </div>
          )}
          <div className="row">
            <button type="button" className="btn k" disabled={onPublic} onClick={see}>
              See it now
            </button>
            <button type="button" className="btn f" aria-pressed={live} disabled={onPublic} onClick={() => (setLive(!live), see())}>
              {live ? "Stop watching" : "Keep watching"}
            </button>
          </div>
        </div>
        <div className="box">
          <form
            className="col"
            onSubmit={async (e) => {
              e.preventDefault();
              if (!goal.trim()) return;
              setBusy(true);
              setReply(null);
              const r = await post("/api/remote/brain", { peer_id: peer, goal, provider: brain, model, max_steps: 25 }, { headers: aiKey ? { "X-Provider-Key": aiKey } : {} });
              setReply(r);
              setBusy(false);
              if (shown) see();
            }}
          >
            <h3>What should it do?</h3>
            <textarea className="fld" rows={3} aria-label="What it should do" placeholder="Open Settings and tell me the battery level" value={goal} onChange={(e) => setGoal(e.target.value)} />
            <button className="btn k" disabled={busy || onPublic || !goal.trim()}>
              {busy ? "Working…" : "Start"}
            </button>
            {brainBox}
          </form>
          <h3>By hand</h3>
          <div className="row">
            {["back", "home", "recents", "enter"].map((k) => (
              <button key={k} type="button" className="btn f" disabled={onPublic} onClick={() => send("key", { key: k })}>
                {k[0].toUpperCase() + k.slice(1)}
              </button>
            ))}
            <button type="button" className="btn f" disabled={onPublic} onClick={() => send("scroll", { delta: 4 })}>
              Scroll up
            </button>
            <button type="button" className="btn f" disabled={onPublic} onClick={() => send("scroll", { delta: -4 })}>
              Scroll down
            </button>
          </div>
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              if (!typed) return;
              send("type", { text: typed, submit: true });
              setTyped("");
            }}
          >
            <input className="fld grow" aria-label="Type on that screen" placeholder="Type there, then Enter" value={typed} onChange={(e) => setTyped(e.target.value)} />
            <button className="btn f" disabled={onPublic || !typed}>
              Type it
            </button>
          </form>
          <Answer reply={reply} good="Done." />
        </div>
      </div>
    </Sheet>
  );
}

function PhonePage({ post, call, brain, model, aiKey, brainBox, onPublic, base, phones, phone, setPhone, scan }: Shared & { base: string; phones: Phone[]; phone: string; setPhone: (s: string) => void; scan: () => void }) {
  const [goal, setGoal] = useState("");
  const [sees, setSees] = useState(true);
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState<Reply | null>(null);
  const [seen, setSeen] = useState<{ ref: string; role: string; label: string; clickable: boolean }[]>([]);
  const [cable, setCable] = useState("");
  return (
    <Sheet title="Your phone" lead="Orvima reads the names on your phone’s screen, then taps for you.">
      {onPublic && <OwnOnly />}
      <div className="two">
        <div className="box">
          <form
            className="col"
            onSubmit={async (e) => {
              e.preventDefault();
              if (!goal.trim()) return;
              setBusy(true);
              setReply(null);
              setReply(await post("/api/android/run", { goal, device: phone, provider: brain, model, include_vision: sees, max_steps: 12 }, { headers: aiKey ? { "X-Provider-Key": aiKey } : {} }));
              setBusy(false);
            }}
          >
            <h3>What should it do?</h3>
            <textarea className="fld" rows={3} aria-label="What it should do" placeholder="Open Settings and read the battery percentage" value={goal} onChange={(e) => setGoal(e.target.value)} />
            <label className="sw">
              Let the AI see a picture of the screen
              <input type="checkbox" checked={sees} onChange={(e) => setSees(e.target.checked)} />
            </label>
            <button className="btn k" disabled={busy || onPublic || !goal.trim()}>
              {busy ? "Working on the phone…" : "Start"}
            </button>
            {brainBox}
          </form>
          <Answer reply={reply} good="Done." />
        </div>
        <div className="box">
          <h3>Which phone</h3>
          <div className="row">
            <select className="fld grow" aria-label="Which phone" value={phone} onChange={(e) => setPhone(e.target.value)}>
              <option value="">{phones.length ? "Any phone that’s ready" : "No phone found yet"}</option>
              {phones.map((p) => (
                <option key={p.serial} value={p.serial}>
                  {p.model || p.serial}
                </option>
              ))}
            </select>
            <button type="button" className="btn f" disabled={onPublic} onClick={scan}>
              Look again
            </button>
          </div>
          <button
            type="button"
            className="btn f"
            disabled={onPublic}
            onClick={async () => {
              const r = await call(`/api/android/snapshot${phone ? `?device=${encodeURIComponent(phone)}` : ""}`);
              setSeen((r.data.elements as typeof seen) || []);
              if (!r.ok) setReply(r);
            }}
          >
            What’s on its screen?
          </button>
          {seen.length > 0 && (
            <div className="things">
              {seen.slice(0, 40).map((x) =>
                x.clickable ? (
                  <button key={x.ref} type="button" title="Tap it" onClick={async () => setReply(await post("/api/android/action", { tool: "android_tap", args: { target: x.ref }, device: phone }))}>
                    {x.label || x.role}
                  </button>
                ) : (
                  <span key={x.ref}>{x.label || x.role}</span>
                )
              )}
            </div>
          )}
          <details className="more">
            <summary>Add a phone</summary>
            <div>
              <p>Easiest: open the Orvima app on the phone and give it this address.</p>
              <pre>{base.replace(/^http/, "ws")}/ws/android/my-phone</pre>
              <form
                className="row"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!cable.trim()) return;
                  setReply(await post("/api/android/connect", { host: cable.trim() }));
                  scan();
                }}
              >
                <input className="fld grow" aria-label="Wireless debugging address" placeholder="Or wireless debugging, ip:port" value={cable} onChange={(e) => setCable(e.target.value)} />
                <button className="btn f" disabled={onPublic}>
                  Connect
                </button>
              </form>
            </div>
          </details>
        </div>
      </div>
    </Sheet>
  );
}

const STATES: Record<string, string> = { idle: "Open", running: "Working", done: "Done", finished: "Done", completed: "Done", failed: "Didn’t work", error: "Didn’t work", waiting: "Waiting for you", held: "Waiting for you", stopped: "Stopped" };

function Browser({ post, onPublic, jobs, load }: Shared & { jobs: Job[]; load: () => void }) {
  const [start, setStart] = useState("https://");
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState<Reply | null>(null);
  useEffect(() => {
    if (onPublic) return;
    load();
    const t = window.setInterval(load, 4000);
    return () => window.clearInterval(t);
  }, [load, onPublic]);
  return (
    <Sheet title="Browser jobs" lead="Give it a page and a goal. It reads, clicks and types, and stops before anything risky.">
      {onPublic && <OwnOnly />}
      <div className="two">
        <form
          className="box"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!goal.trim()) return;
            setBusy(true);
            setReply(null);
            const page = start.trim().replace(/^https?:\/\/$/, "");
            const made = await post("/api/sessions", { start_url: page, goal });
            const id = (made.data.session as { id?: string } | undefined)?.id;
            setReply(made.ok && id ? await post(`/api/sessions/${encodeURIComponent(id)}/goal`, { goal }) : made);
            setBusy(false);
            load();
          }}
        >
          <label>
            Start at
            <input className="fld" value={start} spellCheck={false} onChange={(e) => setStart(e.target.value)} />
          </label>
          <label>
            Goal
            <textarea className="fld" rows={3} placeholder="Open the page and read the heading" value={goal} onChange={(e) => setGoal(e.target.value)} />
          </label>
          <button className="btn k" disabled={busy || onPublic || !goal.trim()}>
            {busy ? "Starting…" : "Start"}
          </button>
          <Answer reply={reply} good="It has started. You can watch it in the browser it opened." />
        </form>
        <div className="box">
          <h3>Jobs</h3>
          {jobs.length === 0 && <p className="hint">None yet.</p>}
          {jobs.map((j) => (
            <p key={j.id} className="ln">
              <span>{j.goal || "A browser, with no job yet"}</span>
              <span>{STATES[j.status] || j.status}</span>
            </p>
          ))}
        </div>
      </div>
    </Sheet>
  );
}

function Make({ post, base, password, host, caller, after, openCode, onPublic }: Shared & { base: string; password: string; host: Host | null; caller: unknown; after: () => void; openCode: () => void }) {
  const [kind, setKind] = useState<Kind>("3d");
  const [prompt, setPrompt] = useState("");
  const [forma, setForma] = useState("");
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState<Reply | null>(null);
  const [thing, setThing] = useState<MadeThing | null>(null);
  const [sound, setSound] = useState("");
  useEffect(() => () => void (sound && URL.revokeObjectURL(sound)), [sound]);

  async function make(e: React.FormEvent) {
    e.preventDefault();
    if (!prompt.trim() && !(kind === "3d" && forma.trim())) return;
    setBusy(true);
    setReply(null);
    setThing(null);
    setSound("");
    // On this computer the person is the owner, so what is made can be shown. Elsewhere a key pays for it.
    const counted = password.startsWith("orv_") && !/^https?:\/\/(127\.0\.0\.1|localhost)(:|$)/.test(base);
    const r =
      kind === "chat"
        ? await post(counted ? "/api/v1/chat" : "/api/chat", { prompt, max_tokens: 900 })
        : await post(counted ? "/api/v1/media" : "/api/media/generate", { kind, prompt, forma_code: kind === "3d" ? forma : "", caller_capabilities: caller });
    setReply(r);
    const url = typeof r.data.url === "string" ? r.data.url : "";
    const picture = typeof r.data.preview_url === "string" ? r.data.preview_url : "";
    if (r.ok && kind === "voice" && url) {
      const got = await fetch(base + url, { headers: password ? { "X-API-Key": password } : {} }).catch(() => null);
      if (got?.ok) setSound(URL.createObjectURL(await got.blob()));
    } else if (r.ok && kind !== "chat" && (picture || url))
      setThing({ kind: kind as MadeThing["kind"], title: prompt.trim() || "3D model", url: kind === "3d" ? picture || url : url, modelUrl: kind === "3d" ? url || String(r.data.model_url || "") : undefined });
    setBusy(false);
    after();
  }

  const can = host?.modalities || {};
  return (
    <Sheet title="Make something" lead="Describe it, or write the 3D code yourself.">
      {onPublic && kind !== "chat" && <p className="note">The public server only writes text. Connect to Orvima on your own computer under Setup to make the rest.</p>}
      <div className="two">
        <form className="box" onSubmit={make}>
          <div className="seg" role="group" aria-label="What to make">
            {KINDS.map(([v, n]) => (
              <button key={v} type="button" aria-pressed={v === kind} onClick={() => (setKind(v), setReply(null), setThing(null), setSound(""))}>
                {n}
              </button>
            ))}
          </div>
          <textarea
            className="fld"
            rows={4}
            aria-label="What it should be"
            placeholder={{ "3d": "A 40 mm steel ring, 8 mm thick, with a 12 mm hole", image: "A calm sea at sunrise", video: "Waves on a beach", voice: "Say this out loud", chat: "Write a short thank-you note" }[kind]}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
          />
          {kind === "3d" && (
            <label>
              3D code, if you have it
              <input className="fld mono" spellCheck={false} placeholder="flange = pipe(20, 6, 8)" value={forma} onChange={(e) => setForma(e.target.value)} />
            </label>
          )}
          <div className="row">
            <button className="btn k" disabled={busy || (onPublic && kind !== "chat")}>
              {busy ? "Making it…" : "Make it"}
            </button>
            {kind === "3d" && (
              <button type="button" className="btn f" onClick={openCode}>
                Open the sample’s code
              </button>
            )}
          </div>
          {!onPublic && Object.keys(can).length > 0 && (
            <details className="more">
              <summary>What this computer can make</summary>
              <div>
                {KINDS.map(([v, n]) => {
                  const m = can[v === "chat" ? "text" : v];
                  return (
                    <p key={v} className="ln">
                      <span>{n}</span>
                      <span>{m?.ready ? "Ready" : "Not set up"}</span>
                    </p>
                  );
                })}
                {host?.gpu_name && <p className="hint">Graphics card: {host.gpu_name}</p>}
              </div>
            </details>
          )}
        </form>
        <div className="box">
          <h3>Result</h3>
          {busy ? (
            <p className="hint" role="status">
              {kind === "chat" || kind === "voice" ? "Working on it." : "Working on it. This can take a minute or more."}
            </p>
          ) : thing ? (
            <Made thing={thing} base={base} password={password} />
          ) : sound ? (
            <audio src={sound} controls />
          ) : reply && kind === "chat" && reply.ok ? (
            <p className="text">{String(reply.data.reply || "")}</p>
          ) : reply ? (
            <Answer reply={reply} good="It’s made, and kept on the computer that made it." />
          ) : kind === "3d" && forma.trim() ? (
            <Part text={forma} />
          ) : (
            <p className="hint">It shows up here.</p>
          )}
        </div>
      </div>
    </Sheet>
  );
}

const TRIES: [string, string, Data][] = [
  ["Click “Delete account”", "browse_click", { selector: "button:has-text('Delete account')" }],
  ["Click “Pay now”", "browse_click", { selector: "button:has-text('Pay now')" }],
  ["Click “Send”", "browse_click", { selector: "button:has-text('Send')" }],
  ["Click “Next page”", "browse_click", { selector: "a:has-text('Next page')" }],
  ["Read a page", "browse_snapshot", {}],
];

function Safety({ post, say }: Shared) {
  const [tool, setTool] = useState(TRIES[0][1]);
  const [args, setArgs] = useState(JSON.stringify(TRIES[0][2]));
  const [asked, setAsked] = useState("");
  const [told, setTold] = useState(false);
  const [reply, setReply] = useState<Reply | null>(null);
  async function judge(what: string, t: string, a: string, exactly = told) {
    let parsed: Data;
    try {
      parsed = JSON.parse(a);
    } catch {
      return say("Those details aren’t valid JSON.");
    }
    setTool(t);
    setArgs(a);
    setAsked(what);
    setReply(null);
    setReply(await post("/api/sentinel/evaluate", { tool: t, args: parsed, plan: "", user_requested: exactly }));
  }
  const off = reply?.ok && reply.data.gate_status !== undefined && reply.data.gate_status !== "on";
  return (
    <Sheet title="Will it stop?" lead="Try an action to see if Orvima goes ahead or asks you first. Nothing really happens.">
      <div className="two">
        <div className="box">
          <h3>Try one</h3>
          <div className="row">
            {TRIES.map(([n, t, a]) => (
              <button key={n} type="button" className="btn f" aria-pressed={asked === n} onClick={() => judge(n, t, JSON.stringify(a))}>
                {n}
              </button>
            ))}
          </div>
          <label className="sw">
            You asked for exactly this
            <input
              type="checkbox"
              checked={told}
              onChange={(e) => {
                setTold(e.target.checked);
                if (asked) judge(asked, tool, args, e.target.checked);
              }}
            />
          </label>
          <details className="more">
            <summary>Write your own</summary>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                judge("Your own action", tool, args);
              }}
            >
              <label>
                Tool
                <input className="fld mono" spellCheck={false} value={tool} onChange={(e) => setTool(e.target.value)} />
              </label>
              <label>
                Details
                <textarea className="fld mono" rows={3} spellCheck={false} value={args} onChange={(e) => setArgs(e.target.value)} />
              </label>
              <button className="btn k">Try it</button>
            </form>
          </details>
        </div>
        <div className="box" role="status">
          <h3>{asked || "Answer"}</h3>
          {!reply ? (
            <p className="hint">Press an action to see.</p>
          ) : !reply.ok ? (
            <p className="bad">{words(reply.data, "I couldn’t check that just now.")}</p>
          ) : (
            <>
              <p className={`verdict ${reply.data.allowed ? "fine" : "stop"}`}>{reply.data.allowed ? "It goes ahead." : "It stops here and asks you."}</p>
              {off && <p className="bad">The safety stop isn’t running there, so it would not hold anything.</p>}
              {typeof reply.data.reason === "string" && <p className="hint">{reply.data.reason}</p>}
            </>
          )}
        </div>
      </div>
    </Sheet>
  );
}

function Keys({ call, post, say, base, password, me, usage, keys, load, setPassword, signIn, signOut }: Shared & { base: string; password: string; me: { email: string; name: string } | null; usage: Usage | null; keys: Key[]; load: () => void; setPassword: (v: string) => void; signIn: (token: string, key: string) => void; signOut: () => void }) {
  const [fresh, setFresh] = useState(true);
  const [form, setForm] = useState({ name: "", email: "", password: "" });
  const [wrong, setWrong] = useState("");
  const [busy, setBusy] = useState(false);
  const [label, setLabel] = useState("");
  const [sure, setSure] = useState("");
  const curl = (key: string) => `curl -X POST "${base}/api/v1/media" \\\n  -H "X-API-Key: ${key}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"kind":"3d","prompt":"40mm flange","forma_code":"flange = pipe(20, 6, 8)"}'`;
  const copy = (text: string, what: string) => navigator.clipboard?.writeText(text).then(() => say(`${what} copied`), () => say("Your browser wouldn’t copy it."));
  const bar = (name: string, n: number, all: number) => (
    <div>
      <p>
        {name}, {n} of {all}
      </p>
      <div className="meter">
        <i style={{ width: `${Math.min(100, (100 * n) / Math.max(1, all))}%` }} />
      </div>
    </div>
  );
  return (
    <Sheet title="Keys and limits" lead="Each app gets its own key, so you can switch one off without touching the rest.">
      <div className="two">
        <div className="box">
          <h3>Your keys</h3>
          {me && keys.length === 0 && <p className="hint">None yet.</p>}
          {!me && <p className="hint">Sign in to see and make keys.</p>}
          {keys.map((k) => (
            <p key={k.id} className="ln">
              <span>
                {k.label || "Key"} <small>{k.key_prefix}…</small>
              </span>
              {k.revoked ? (
                <span>Off</span>
              ) : (
                <button
                  type="button"
                  className="btn f"
                  onClick={async () => {
                    if (sure !== k.id) return setSure(k.id);
                    setSure("");
                    const r = await call(`/api/users/keys/${encodeURIComponent(k.id)}`, { method: "DELETE" });
                    say(r.ok ? "That key is off for good" : words(r.data, "It wasn’t switched off."));
                    // This page may have been using that very key.
                    if (r.ok && password.startsWith(k.key_prefix)) setPassword("");
                    load();
                  }}
                >
                  {sure === k.id ? "Sure? It can’t be undone" : "Switch off"}
                </button>
              )}
            </p>
          ))}
          {me && (
            <form
              className="row"
              onSubmit={async (e) => {
                e.preventDefault();
                const r = await post("/api/users/keys", { label: label.trim() || "My app", scopes: "browse,brain,media" });
                if (!r.ok || !r.data.api_key) return say(words(r.data, "No key was made."));
                setPassword(String(r.data.api_key));
                setLabel("");
                say("Your new key is in the box below. Copy it now.");
                load();
              }}
            >
              <input className="fld grow" aria-label="What the key is for" placeholder="What it’s for" value={label} onChange={(e) => setLabel(e.target.value)} />
              <button className="btn k">New key</button>
            </form>
          )}
          <label>
            The key this page uses
            <span className="row">
              <input className="fld grow mono" type="password" autoComplete="off" placeholder="Paste a key, or your Orvima password" value={password} onChange={(e) => setPassword(e.target.value.trim())} />
              <button type="button" className="btn f" disabled={!password} onClick={() => copy(password, "Key")}>
                Copy
              </button>
            </span>
          </label>
          <h3>Use it from code</h3>
          <pre>{curl("orv_your_key")}</pre>
          <button type="button" className="btn f" onClick={() => copy(curl(password.startsWith("orv_") ? password : "orv_your_key"), "Command")}>
            Copy the command
          </button>
        </div>
        <div className="box">
          {me ? (
            <>
              <h3>{me.name || me.email}</h3>
              <p className="hint">{me.email}</p>
              {usage && bar("Requests today", usage.requests_today, usage.max_requests_per_day)}
              {usage && bar("Pictures, clips and models today", usage.media_today, usage.max_media_per_day)}
              <button type="button" className="btn f" onClick={signOut}>
                Sign out
              </button>
            </>
          ) : (
            <form
              className="col"
              onSubmit={async (e) => {
                e.preventDefault();
                setBusy(true);
                setWrong("");
                const r = await post(fresh ? "/api/users/register" : "/api/users/login", fresh ? form : { email: form.email, password: form.password });
                setBusy(false);
                if (!r.ok) return setWrong(words(r.data, "That didn’t work."));
                setForm({ name: "", email: "", password: "" });
                signIn(String(r.data.session_token || ""), String(r.data.api_key || ""));
              }}
            >
              <div className="seg" role="group" aria-label="Account">
                <button type="button" aria-pressed={!fresh} onClick={() => setFresh(false)}>
                  Sign in
                </button>
                <button type="button" aria-pressed={fresh} onClick={() => setFresh(true)}>
                  New account
                </button>
              </div>
              {fresh && (
                <label>
                  Name
                  <input className="fld" autoComplete="name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
                </label>
              )}
              <label>
                Email
                <input className="fld" type="email" autoComplete="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
              </label>
              <label>
                Password
                <input className="fld" type="password" autoComplete={fresh ? "new-password" : "current-password"} required minLength={6} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
              </label>
              {wrong && (
                <p className="bad" role="alert">
                  {wrong}
                </p>
              )}
              <button className="btn k" disabled={busy}>
                {busy ? "One moment…" : fresh ? "Make the account" : "Sign in"}
              </button>
            </form>
          )}
        </div>
      </div>
    </Sheet>
  );
}
