"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { glassAt, hourNow, skyAt, type Sky } from "./clock";
import * as move from "./movement";
import { Icon, IconName, Ring } from "./icons";
import Made, { type MadeThing } from "./Made";
import Keys, { type KeyState } from "./Keys";
import Guide from "./Guide";
import Work from "./Work";
import Phone from "./Phone";
import Sun from "./Sun";
import Stage, { GeneratedArtifact, LiveApproval } from "./Stage";
import { useVoice } from "./useVoice";
import "./chat.css";

declare global {
  interface Window {
    sky?: (cv: HTMLCanvasElement, look: () => Sky & { time: number }) => () => void;
  }
}

type ChatMode = "chat" | "agent" | "media";
type MediaKind = "3d" | "image" | "video" | "voice";
type ProviderChoice = "auto" | "bhaasm" | "pi" | "ollama" | "gemini" | "claude" | "openai";

type Look = "day" | "eve" | "clock";

const LOOKS: [Look, string, string][] = [
  ["day", "Day", "The sun stays up"],
  ["eve", "Evening", "The sun stays low"],
  ["clock", "By the clock", "The sun rises about 6 and sets about 6, by this device’s clock. It doesn’t use your location."],
];

interface Preset {
  id: string;
  label: string;
  desc: string;
  icon: IconName;
  ask: string;
  mode: ChatMode;
  mediaKind?: MediaKind;
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
  ts: string;
  model?: string;
  latencyMs?: number;
  meta?: string;
  artifactUrl?: string;
  artifactHtmlUrl?: string;
  made?: MadeThing;
  /** What it is busy with, while there is no answer yet. */
  wait?: string;
  /** For a failure: what to send to try again, and whether Settings can help. */
  again?: { text: string; mode: ChatMode; media: MediaKind };
  settings?: boolean;
}

/** Something that went wrong, with the server's status if it gave one. */
class Trouble extends Error {
  constructor(message: string, readonly status = 0) {
    super(message);
  }
}

/** The server's own words for what went wrong. */
function trouble(res: Response, data: { detail?: unknown; error?: unknown }): Trouble {
  const said = [data.detail, data.error].find((w) => typeof w === "string" && w.trim());
  return new Trouble(said ? String(said).trim() : "", res.status);
}

const WAITS: Record<string, string> = {
  "3d": "Building it, then looking it over from every side. About 20 seconds.",
  image: "Making the picture. This can take a minute or two.",
  video: "Making the clip. This can take a few minutes.",
};

interface ChatThread {
  id: string;
  title: string;
  messages: ChatMessage[];
  updatedAt: number;
}

const PI_TUNNEL_BACKEND = "https://api.orvima.in";

const DEFAULT_BACKEND =
  typeof process !== "undefined" && process.env.NEXT_PUBLIC_ORVIMA_API_URL
    ? process.env.NEXT_PUBLIC_ORVIMA_API_URL
    : "http://127.0.0.1:8301";

const STORAGE_THREADS = "orvima_chat_threads_v2";

const LOCAL_BACKEND = "http://127.0.0.1:8301";
const STORAGE_LOOK = "orvima-look";
const STORAGE_SLIM = "orvima-slim";
const STORAGE_SET_UP = "orvima-set-up";

const STORAGE_OWN = "orvima_own_run";

/** This run's password when Orvima opened the page itself ("" when it has none), or null on any other page. */
function ownPassword(): string | null {
  if (!/^(127\.0\.0\.1|localhost)$/.test(window.location.hostname)) return null;
  const given = new URLSearchParams(window.location.hash.slice(1)).get("token");
  try {
    if (given !== null) {
      // Kept for this window only, so a reload still works, and taken out of the address at once.
      sessionStorage.setItem(STORAGE_OWN, given);
      window.history.replaceState(null, "", window.location.pathname);
      return given;
    }
    return sessionStorage.getItem(STORAGE_OWN);
  } catch {
    return given;
  }
}

const PRESETS: Preset[] = [
  { id: "chat", label: "Chat", desc: "Answers, writing, sums and code", icon: "chat", ask: "Ask anything", mode: "chat" },
  { id: "agent", label: "Device", desc: "Uses your computer or phone", icon: "device", ask: "What should I do?", mode: "agent" },
  { id: "3d", label: "3D model", desc: "Something you can turn and print", icon: "cube", ask: "What should I model?", mode: "media", mediaKind: "3d" },
  { id: "image", label: "Image", desc: "Needs an NVIDIA graphics card", icon: "image", ask: "Describe a picture", mode: "media", mediaKind: "image" },
  { id: "video", label: "Clip", desc: "Two seconds long. Needs an NVIDIA graphics card", icon: "wave", ask: "Describe a clip", mode: "media", mediaKind: "video" },
];

const BRAINS: { id: ProviderChoice; label: string; desc: string; icon: IconName }[] = [
  { id: "auto", label: "Auto", desc: "Picks the quickest one that can do it", icon: "auto" },
  { id: "bhaasm", label: "Bhaasm", desc: "Orvima’s own small model", icon: "chat" },
  { id: "ollama", label: "Ollama", desc: "A model on the computer Orvima runs on", icon: "pc" },
  { id: "gemini", label: "Gemini", desc: "Google has a free key", icon: "web" },
  { id: "claude", label: "Claude", desc: "Needs your key", icon: "web" },
  { id: "openai", label: "OpenAI or Groq", desc: "Needs your key", icon: "web" },
];

/** "Show me how to turn on battery saver on this laptop": Orvima points at each thing on the screen, and the person presses it. */
function wantsShowing(text: string) {
  return (
    /\b(show me (how|where)|teach me|(guide|walk) me)\b/i.test(text) &&
    /\b(laptop|computer|pc|windows|screen|settings?|desktop|app|wi-?fi|bluetooth|battery|printer)\b/i.test(text)
  );
}

/** "/home/me/models/bhaasm-v2-q4_k_m.gguf" is nobody's idea of a name. */
function modelName(raw?: string) {
  if (!raw) return "";
  const file = raw.split(/[\\/]/).pop() || raw;
  return file.replace(/\.gguf$/i, "").replace(/[-_.]q\d\w*$/i, "");
}

function renderInlineFormatting(text: string): React.ReactNode[] {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((tok, i) => {
    if (tok.length >= 2 && tok.startsWith("`") && tok.endsWith("`")) return <code key={i}>{tok.slice(1, -1)}</code>;
    if (tok.length >= 4 && tok.startsWith("**") && tok.endsWith("**")) return <strong key={i}>{tok.slice(2, -2)}</strong>;
    return <span key={i}>{tok}</span>;
  });
}

function CopyButton({ text }: { text: string }) {
  const [label, setLabel] = useState("Copy");
  return (
    <button
      type="button"
      className="btn"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setLabel("Copied");
        } catch {
          setLabel("Could not copy");
        }
        setTimeout(() => setLabel("Copy"), 1500);
      }}
    >
      {label}
    </button>
  );
}

function CodeBlockCard({ lang, code, onPreviewHtml }: { lang: string; code: string; onPreviewHtml: (html: string) => void }) {
  const isHtml = lang.toLowerCase() === "html" || /^\s*<(!doctype html|html)/i.test(code);
  return (
    <div className="code">
      <pre tabIndex={0} aria-label={lang ? `${lang} code` : "Code"}>
        {code}
      </pre>
      <div className="acts">
        {isHtml && (
          <button type="button" className="btn k" onClick={() => onPreviewHtml(code)}>
            Open it
          </button>
        )}
        <CopyButton text={code} />
      </div>
    </div>
  );
}

/** Group unfenced multi-line code patterns (e.g. `def foo():\n    ...`) into clean code cards cleanly. */
function splitProseAndUnfencedCode(segment: string): { kind: "prose" | "code"; text: string; lang?: string }[] {
  const lines = segment.split("\n");
  const blocks: { kind: "prose" | "code"; text: string; lang?: string }[] = [];
  let i = 0;
  const codeStarterRe =
    /^(def |async def |class |from \S+ import |import |@app\.|@router\.|function |const |let |export |<!DOCTYPE |<html)/;

  while (i < lines.length) {
    if (codeStarterRe.test(lines[i])) {
      const collected: string[] = [lines[i]];
      i++;
      while (
        i < lines.length &&
        (lines[i].trim() === "" ||
          /^[ \t]/.test(lines[i]) ||
          /^(elif |else:|except|finally:|while |for |if |try:|return |await |@|\}|\)|<)/.test(lines[i]) ||
          codeStarterRe.test(lines[i]))
      ) {
        collected.push(lines[i]);
        i++;
      }
      while (collected.length > 0 && collected[collected.length - 1].trim() === "") collected.pop();
      if (collected.length >= 2) {
        const first = collected[0];
        const guessedLang = first.startsWith("<") ? "html" : /\b(const|let|function|export)\b/.test(first) ? "ts" : "python";
        blocks.push({ kind: "code", text: collected.join("\n"), lang: guessedLang });
        continue;
      }
      blocks.push({ kind: "prose", text: collected.join("\n") });
      continue;
    }
    const proseLines: string[] = [lines[i]];
    i++;
    while (i < lines.length && !codeStarterRe.test(lines[i])) {
      proseLines.push(lines[i]);
      i++;
    }
    blocks.push({ kind: "prose", text: proseLines.join("\n") });
  }
  return blocks;
}

function MessageBody({ content, onPreviewHtml }: { content: string; onPreviewHtml: (html: string) => void }) {
  const segments = content.split(/(```[\w-]*\r?\n[\s\S]*?```)/g);
  return (
    <>
      {segments.map((seg, idx) => {
        if (seg.startsWith("```") && seg.endsWith("```")) {
          const normalized = seg.replace(/\r\n/g, "\n");
          const nl = normalized.indexOf("\n");
          const lang = nl > 3 ? normalized.slice(3, nl).trim() : "";
          const inner = nl >= 0 ? normalized.slice(nl + 1, -3).trimEnd() : normalized.slice(3, -3);
          return <CodeBlockCard key={idx} lang={lang} code={inner} onPreviewHtml={onPreviewHtml} />;
        }
        return splitProseAndUnfencedCode(seg).map((sub, si) =>
          sub.kind === "code" ? (
            <CodeBlockCard key={`${idx}-${si}`} lang={sub.lang || "python"} code={sub.text} onPreviewHtml={onPreviewHtml} />
          ) : (
            sub.text.split("\n").map((line, li) => {
              const t = line.trim();
              const key = `${idx}-${si}-${li}`;
              if (!t) return null;
              if (/^#{1,4} /.test(t)) return <h3 key={key}>{renderInlineFormatting(t.replace(/^#+ /, ""))}</h3>;
              if (/^[-*] /.test(t))
                return (
                  <p key={key} className="li">
                    {renderInlineFormatting(t.slice(2))}
                  </p>
                );
              return <p key={key}>{renderInlineFormatting(line)}</p>;
            })
          )
        );
      })}
    </>
  );
}

export default function OrvimaChatPage() {
  const [threads, setThreads] = useState<ChatThread[]>([
    { id: "main", title: "New chat", messages: [], updatedAt: Date.now() },
  ]);
  const [activeId, setActiveId] = useState("main");
  const [input, setInput] = useState("");
  const [mode, setMode] = useState<ChatMode>("chat");
  const [mediaKind, setMediaKind] = useState<MediaKind>("3d");
  const [activePresetId, setActivePresetId] = useState<string>("chat");
  const [menu, setMenu] = useState<"mode" | "brain" | null>(null);
  const [find, setFind] = useState("");
  const [look, setLook] = useState<Look | null>(null);
  const [moves, setMoves] = useState(true);
  const [toast, setToast] = useState<{ text: string; act?: string; run?: () => void } | null>(null);
  const [callWords, setCallWords] = useState("");
  const [provider, setProvider] = useState<ProviderChoice>("auto");
  const [selectedModel, setSelectedModel] = useState("");
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [providerKey, setProviderKey] = useState("");
  const [orvimaApiKey, setOrvimaApiKey] = useState("");
  const [backendUrl, setBackendUrl] = useState(DEFAULT_BACKEND);
  // Nothing is fetched until the saved address is known, so a visitor's own
  // computer is never contacted unless they chose it.
  const [ready, setReady] = useState(false);
  // Set when Orvima itself opened this page: in the laptop app, or `orvima serve`.
  const [home, setHome] = useState("");
  const [keys, setKeys] = useState<KeyState[] | null>(null);
  const [online, setOnline] = useState<boolean | null>(null);
  const [remotePeers, setRemotePeers] = useState<{ id: string; kind: string; hostname: string; screen: string }[]>([]);
  const [activePeer, setActivePeer] = useState("local:desktop");
  const [pendingApprovals, setPendingApprovals] = useState<LiveApproval[]>([]);
  const [gateStatus, setGateStatus] = useState("unknown");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<"screen" | "artifact" | "gate">("artifact");
  const [artifact, setArtifact] = useState<GeneratedArtifact | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [workOpen, setWorkOpen] = useState(false);
  const [news, setNews] = useState(0);
  /** The setup guide, for someone opening their own Orvima for the first time. */
  const [guide, setGuide] = useState(false);
  const [railOpen, setRailOpen] = useState(false);
  /** On a wide screen, the chats folded down to a strip of icons. */
  const [slim, setSlim] = useState(false);
  const findRef = useRef<HTMLInputElement>(null);
  const [streaming, setStreaming] = useState(false);
  const [holdProgress, setHoldProgress] = useState(0);

  const abortRef = useRef<AbortController | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const logRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const skyRef = useRef<Sky | null>(null);
  const settingsRef = useRef<HTMLDialogElement | null>(null);
  const modeBtnRef = useRef<HTMLButtonElement | null>(null);
  const brainBtnRef = useRef<HTMLButtonElement | null>(null);
  const holdTimerRef = useRef<number | null>(null);
  const holdStartRef = useRef<number>(0);

  const normalizedBackend = useMemo(
    () => backendUrl.trim().replace(/\/+$/, "") || DEFAULT_BACKEND,
    [backendUrl]
  );

  const activeThread = useMemo(
    () => threads.find((t) => t.id === activeId) || threads[0],
    [threads, activeId]
  );

  const activePreset = useMemo(
    () => PRESETS.find((p) => p.id === activePresetId) || PRESETS[0],
    [activePresetId]
  );

  // Orvima's own server is a small one for trying things out. It is not the
  // visitor's computer, so it is never asked to use a device or make media.
  const onPublicServer = normalizedBackend === PI_TUNNEL_BACKEND && !orvimaApiKey.trim();
  const onThisComputer = /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(normalizedBackend);
  const wide = () => window.innerWidth > 1180;

  // Hydrate persisted threads & settings
  useEffect(() => {
    // Orvima puts this run's password after the #, where no server ever sees it.
    const own = ownPassword();
    try {
      const savedBackend = localStorage.getItem("orvima_ide_backend");
      const savedKey = localStorage.getItem("orvima_ide_provider_key");
      const savedOrv = localStorage.getItem("orvima_ide_api_key");
      const isRemoteHost =
        typeof window !== "undefined" &&
        window.location.hostname !== "127.0.0.1" &&
        window.location.hostname !== "localhost";
      const isStaleLocal = savedBackend && /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?\/?$/.test(savedBackend);
      const isStaleTunnel =
        savedBackend &&
        (savedBackend.includes(".lhr.life") || savedBackend.includes(".serveousercontent.com")) &&
        savedBackend !== PI_TUNNEL_BACKEND;
      const choseLocal = localStorage.getItem("orvima_where") === "local";
      if (own !== null) {
        setHome(window.location.origin);
        setBackendUrl(window.location.origin);
      } else if (savedBackend && !isStaleTunnel && !(isRemoteHost && isStaleLocal && !choseLocal)) {
        setBackendUrl(savedBackend);
      } else if (isRemoteHost) {
        setBackendUrl(PI_TUNNEL_BACKEND);
      } else {
        setBackendUrl(LOCAL_BACKEND);
      }
      if (savedKey) setProviderKey(savedKey);
      if (own) setOrvimaApiKey(own);
      else if (savedOrv) setOrvimaApiKey(savedOrv);
      setSlim(localStorage.getItem(STORAGE_SLIM) === "1");
      const savedLook = localStorage.getItem(STORAGE_LOOK);
      const picked = LOOKS.find(([v]) => v === savedLook)?.[0];
      // Nobody has chosen yet: start on the one that suits their device.
      setLook(picked || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "eve" : "day"));

      const raw = localStorage.getItem(STORAGE_THREADS);
      setGuide(!localStorage.getItem(STORAGE_SET_UP) && !/"role":/.test(raw || ""));
      if (raw) {
        const parsed = JSON.parse(raw) as ChatThread[];
        if (Array.isArray(parsed) && parsed.length > 0) {
          setThreads(parsed);
          setActiveId(parsed[0].id);
        }
      }
    } catch {
      // Storage is blocked: use the public server unless this is a local copy.
      if (!/^(127\.0\.0\.1|localhost)$/.test(window.location.hostname)) setBackendUrl(PI_TUNNEL_BACKEND);
    }
    setReady(true);
  }, []);

  useEffect(() => {
    // A browser keeps about 5 MB. When that is full, the oldest chats go, not every new one from then on.
    for (let keep = 20; keep > 0; keep = Math.floor(keep / 2)) {
      try {
        localStorage.setItem(STORAGE_THREADS, JSON.stringify(threads.slice(0, keep)));
        break;
      } catch {
        // too much: try with fewer
      }
    }
  }, [threads]);

  // Kept apart from syncBackend: that one waits on model discovery, which can
  // take seconds, and someone may be waiting for this answer.
  const syncApprovals = useCallback(async () => {
    const key = orvimaApiKey.trim();
    const auth = { headers: key ? { "X-API-Key": key } : undefined };
    const [aRes, dRes] = await Promise.all([
      fetch(`${normalizedBackend}/api/approvals?gate=1`, auth).catch(() => null),
      fetch(`${normalizedBackend}/api/device/approvals`, auth).catch(() => null),
    ]);
    const readJson = async (res: Response | null) => (res && res.ok ? await res.json().catch(() => null) : null);
    const [aJson, dJson] = await Promise.all([readJson(aRes), readJson(dRes)]);
    const toCard = (item: Record<string, unknown>, id: unknown, device: boolean): LiveApproval => {
      const args = (item.args || {}) as Record<string, unknown>;
      const tool = String(item.tool || "action");
      const what = args.target_label || args.text || args.target || args.keys || args.key || args.selector || args.url;
      return {
        id: String(id || ""),
        tool,
        risk: String(item.risk || "outward"),
        reason: String(item.reason || "Waiting for your OK"),
        target: `${tool.replace(/^(browse|desktop|android)_/, "").replace(/_/g, " ")}${what ? ` "${what}"` : ""}`,
        device,
      };
    };
    setGateStatus(aJson ? (aJson.available ? "on" : "off") : "unknown");
    setPendingApprovals([
      ...(dJson?.pending || []).map((i: Record<string, unknown>) => toCard(i, i.approval_id, true)),
      ...(aJson?.approvals || []).map((i: Record<string, unknown>) => toCard(i, i.id, false)),
    ]);
  }, [normalizedBackend, orvimaApiKey]);

  const syncBackend = useCallback(async () => {
    const key = orvimaApiKey.trim();
    const auth = { headers: key ? { "X-API-Key": key } : undefined };
    try {
      const hRes = await fetch(`${normalizedBackend}/api/health`);
      const hJson = await hRes.json().catch(() => ({}));
      const isOk = Boolean(hRes.ok && hJson.ok);
      setOnline(isOk);
      const [bRes, pRes] = await Promise.all([
        fetch(`${normalizedBackend}/api/brain`).catch(() => null),
        onPublicServer ? null : fetch(`${normalizedBackend}/api/remote/peers`, auth).catch(() => null),
      ]);

      if (bRes && bRes.ok) {
        const bJson = await bRes.json().catch(() => ({}));
        const modelsList = Array.isArray(bJson?.ollama_models) ? (bJson.ollama_models as string[]) : [];
        setOllamaModels(modelsList);
      }

      if (pRes && pRes.ok) {
        const pJson = await pRes.json().catch(() => ({}));
        if (Array.isArray(pJson.peers)) {
          setRemotePeers(pJson.peers);
          if (pJson.peers.length > 0 && !pJson.peers.some((p: { id: string }) => p.id === activePeer)) {
            setActivePeer(String(pJson.peers[0].id));
          }
        }
      }
    } catch {
      setOnline(false);
    }
  }, [normalizedBackend, activePeer, orvimaApiKey, onPublicServer]);

  const loadKeys = useCallback(async () => {
    if (!home) return;
    const res = await fetch(`${home}/api/keys`, { headers: { "X-API-Key": orvimaApiKey.trim() } }).catch(() => null);
    const data = res && res.ok ? await res.json().catch(() => null) : null;
    if (Array.isArray(data?.services)) setKeys(data.services);
  }, [home, orvimaApiKey]);

  useEffect(() => {
    // An app opens ready to type.
    if (home) composerRef.current?.focus({ preventScroll: true });
    // And is ready again when the shortcut key calls it, unless something else is being filled in.
    const called = () => {
      if (!document.activeElement?.matches("input, textarea, select")) composerRef.current?.focus({ preventScroll: true });
    };
    window.addEventListener("orvima-called", called);
    return () => window.removeEventListener("orvima-called", called);
  }, [home]);

  useEffect(() => {
    if (ready) loadKeys();
  }, [ready, loadKeys]);

  useEffect(() => {
    // Wait for a pause in typing before trying a new address.
    if (!ready) return;
    const t = window.setTimeout(syncBackend, 250);
    return () => window.clearTimeout(t);
  }, [syncBackend, ready]);

  // A hold can appear at any moment, so keep asking while the page is visible.
  useEffect(() => {
    if (!ready) return;
    if (onPublicServer) {
      setPendingApprovals([]);
      setGateStatus("unknown");
      return;
    }
    syncApprovals();
    const timer = window.setInterval(() => {
      if (!document.hidden) syncApprovals();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [syncApprovals, onPublicServer, ready]);

  const lastText = activeThread.messages[activeThread.messages.length - 1]?.content;
  const nearEnd = useRef(true);
  useEffect(() => {
    nearEnd.current = true;
  }, [activeThread.messages.length, activeId]);
  useEffect(() => {
    // Follow the answer as it is written, unless the reader has scrolled up.
    const log = logRef.current;
    if (log && nearEnd.current) log.scrollTop = log.scrollHeight;
  }, [activeThread.messages.length, lastText, pendingApprovals.length]);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), toast.act ? 6000 : 3600);
    return () => window.clearTimeout(t);
  }, [toast]);

  // The sky behind the glass: day, evening, or whatever the clock says.
  useEffect(() => {
    if (!look) return;
    const page = document.documentElement;
    const calm = !moves;
    const small = () => window.innerWidth < 821;
    const target = (): Sky => {
      if (look === "clock") return skyAt(hourNow(), small());
      const night = look === "eve" ? 1 : 0;
      const [x, y, r] = small() ? [0.7, 0.25, 0.34] : [0.72, 0.33, 0.33];
      return { x, y: y + 0.34 * night, r, night, deep: 0, moon: 0, clear: 0, waves: 0 };
    };
    let sky = skyRef.current || target();
    let draw = () => {};
    let frame = 0;
    // The sun shifts a little behind the glass as the pointer moves, and each pane catches the light there.
    const drift = { x: 0, y: 0, tx: 0, ty: 0, frame: 0 };
    const follow = () => {
      drift.x += (drift.tx - drift.x) * 0.09;
      drift.y += (drift.ty - drift.y) * 0.09;
      draw();
      drift.frame =
        Math.abs(drift.tx - drift.x) + Math.abs(drift.ty - drift.y) > 0.0006 ? requestAnimationFrame(follow) : 0;
    };
    const onPointer = (e: PointerEvent) => {
      if (e.pointerType !== "mouse") return;
      document.querySelectorAll<HTMLElement>(".glint").forEach((g) => {
        const r = g.getBoundingClientRect();
        g.style.setProperty("--gx", `${e.clientX - r.left}px`);
        g.style.setProperty("--gy", `${e.clientY - r.top}px`);
      });
      drift.tx = (e.clientX / window.innerWidth - 0.5) * 0.05;
      drift.ty = (e.clientY / window.innerHeight - 0.5) * 0.04;
      if (!drift.frame) drift.frame = requestAnimationFrame(follow);
    };
    if (!calm) window.addEventListener("pointermove", onPointer, { passive: true });
    let turning = 0;
    const dress = () => {
      const glass = look === "clock" ? glassAt(hourNow(), target()) : null;
      const eve = glass ? glass.evening : look === "eve";
      if (page.classList.contains("eve") !== eve && !calm) {
        page.classList.add("turning");
        window.clearTimeout(turning);
        turning = window.setTimeout(() => page.classList.remove("turning"), 900);
      }
      page.classList.toggle("eve", eve);
      page.classList.toggle("hours", Boolean(glass));
      page.classList.toggle("moonlit", Boolean(glass?.moon));
      page.style.setProperty("--tint", glass?.tint || "#0000");
      page.style.setProperty("--from", glass?.from || "135deg");
    };
    // From day to evening the sun really goes down, and the water moves while it does.
    let swell = 0;
    const setting = (from: Sky, to: Sky) => {
      const ease = (a: number, b: number, v: number) => {
        const t = Math.min(1, Math.max(0, (v - a) / (b - a)));
        return t * t * (3 - 2 * t);
      };
      const began = performance.now();
      let dressed = false;
      const step = (now: number) => {
        const v = Math.min(1, Math.max(0, (now - began) / 1700));
        const mix = (k: keyof Sky, t: number) => from[k] + (to[k] - from[k]) * t;
        const all = Object.keys(to).map((k) => [k, mix(k as keyof Sky, ease(0, 1, v))]);
        sky = { ...(Object.fromEntries(all) as Sky), night: mix("night", ease(0.1, 0.95, v)) };
        sky.waves = Math.max(sky.waves, Math.sin(Math.PI * v));
        if (v === 1) sky = to;
        swell = v * 5;
        skyRef.current = sky;
        if (!dressed && v > 0.35) {
          dressed = true;
          dress();
        }
        draw();
        if (v < 1) frame = requestAnimationFrame(step);
      };
      frame = requestAnimationFrame(step);
    };
    const go = () => {
      cancelAnimationFrame(frame);
      if (!calm && !document.hidden && Math.abs(target().night - sky.night) > 0.5) {
        setting(sky, target());
        return;
      }
      dress();
      const step = () => {
        const to = target();
        const parts = Object.keys(to) as (keyof Sky)[];
        const near = calm || parts.every((k) => Math.abs(to[k] - sky[k]) < 0.004);
        sky = near ? to : (Object.fromEntries(parts.map((k) => [k, sky[k] + (to[k] - sky[k]) * 0.07])) as Sky);
        skyRef.current = sky;
        draw();
        if (!near) frame = requestAnimationFrame(step);
      };
      step();
    };
    const begin = () => {
      if (window.sky && canvasRef.current)
        draw = window.sky(canvasRef.current, () => ({
          ...sky,
          x: sky.x - drift.x,
          y: sky.y - drift.y,
          time: look === "clock" ? hourNow() * 4 : swell,
        }));
      go();
    };
    if (window.sky) begin();
    else {
      go();
      const tag = document.createElement("script");
      tag.src = "/glass/sky.js";
      tag.onload = begin;
      document.head.appendChild(tag);
    }
    // Twice a minute is enough for a sun that takes twelve hours to cross.
    const tick = look === "clock" ? window.setInterval(go, 30000) : 0;
    const back = () => !document.hidden && go();
    window.addEventListener("resize", go);
    if (tick) document.addEventListener("visibilitychange", back);
    return () => {
      window.clearInterval(tick);
      window.clearTimeout(turning);
      page.classList.remove("turning");
      window.removeEventListener("resize", go);
      document.removeEventListener("visibilitychange", back);
      cancelAnimationFrame(frame);
      cancelAnimationFrame(drift.frame);
      window.removeEventListener("pointermove", onPointer);
    };
  }, [look, moves]);

  // Movement: as the device asks, until the person chooses.
  useEffect(() => {
    const read = () => {
      let choice: string | null = null;
      try {
        choice = localStorage.getItem(move.STORAGE_MOVE);
      } catch {}
      move.setStill(choice);
      setMoves(!move.still());
    };
    read();
    const less = window.matchMedia("(prefers-reduced-motion: reduce)");
    less.addEventListener("change", read);
    const stop = move.watchPresses();
    return () => {
      less.removeEventListener("change", read);
      stop();
    };
  }, []);

  const listRef = useRef<HTMLDivElement | null>(null);
  const modesRef = useRef<HTMLDivElement | null>(null);
  const looksRef = useRef<HTMLDivElement | null>(null);
  const seen = useRef({ chat: "", place: -1, count: 0, blank: false });
  useLayoutEffect(() => {
    move.settle(listRef.current);
    move.slide(listRef.current, ".th.on");
  }, [threads, activeId, find, slim]);
  useLayoutEffect(() => move.slide(modesRef.current, "[aria-pressed=true]"), [activePresetId]);
  useLayoutEffect(() => move.slide(looksRef.current, "[aria-pressed=true]"), [look, settingsOpen]);
  useLayoutEffect(() => {
    const was = seen.current;
    const said = activeThread.messages;
    const last = said[said.length - 1];
    const place = threads.findIndex((t) => t.id === activeThread.id);
    const blank = Boolean(last && last.role !== "user" && !last.content);
    seen.current = { chat: activeThread.id, place, count: said.length, blank };
    if (!was.chat) return;
    if (was.chat !== activeThread.id) {
      move.arrive(logRef.current, place >= was.place);
      return;
    }
    const shown = logRef.current?.querySelector(".in")?.children;
    if (!shown) return;
    if (said.length > was.count) {
      const fresh = Array.from(shown).slice(was.count);
      fresh.forEach((el) => (el.classList.contains("u") ? move.lift(el) : move.rise(el)));
    } else if (was.blank && !blank) move.flow(shown[shown.length - 1] as HTMLElement);
  }, [activeThread, threads]);

  useEffect(() => {
    const d = settingsRef.current;
    if (settingsOpen && d && !d.open) d.showModal();
  }, [settingsOpen]);

  const wisprHistory = useMemo(
    () =>
      activeThread.messages
        .filter(
          (m): m is typeof m & { role: "user" | "assistant" } =>
            (m.role === "user" || m.role === "assistant") && Boolean(m.content?.trim())
        )
        .slice(-12)
        .map((m) => ({
          role: m.role,
          content: m.content,
        })),
    [activeThread.messages]
  );

  const handleDictation = useCallback((text: string) => {
    setInput((prev) => (prev.trim() ? `${prev.trim()} ${text}` : text));
    setTimeout(() => composerRef.current?.focus(), 20);
  }, []);

  const handleVoiceError = useCallback((msg: string) => {
    const text = /"detail":|HTTP \d/i.test(msg)
      ? /not found|404/i.test(msg)
        ? "This Orvima server has no voice yet, so it can’t take calls."
        : "Orvima couldn’t answer by voice just now. You can still type."
      : /denied|not ?allowed/i.test(msg)
      ? "Your browser is blocking the microphone. Allow it for this page, then try again."
      : /no speech/i.test(msg)
        ? "I didn’t hear anything. Try again a little closer."
        : /not available|not found/i.test(msg)
          ? "I can’t find a microphone here."
          : /failed to fetch|networkerror/i.test(msg)
            ? "I couldn’t reach Orvima, so the call ended."
            : "Talking isn’t working right now. You can still type.";
    setToast({ text });
  }, []);

  function updateThread(id: string, fn: (t: ChatThread) => ChatThread) {
    setThreads((prev) => prev.map((t) => (t.id === id ? fn(t) : t)));
  }

  function newThread() {
    const id = `t-${Date.now().toString(36)}`;
    setThreads((prev) => [{ id, title: "New chat", messages: [], updatedAt: Date.now() }, ...prev]);
    setActiveId(id);
    setInput("");
    setMenu(null);
    setDrawerOpen(false);
    setRailOpen(false);
    setTimeout(() => composerRef.current?.focus({ preventScroll: true }), 20);
  }

  function deleteThread(id: string) {
    const gone = threads.find((t) => t.id === id);
    const wasActive = activeId === id;
    if (gone)
      setToast({
        text: "Chat deleted",
        act: "Undo",
        run: () => {
          setThreads((prev) => [gone, ...prev.filter((t) => t.messages.length > 0)].sort((x, y) => y.updatedAt - x.updatedAt));
          if (wasActive) setActiveId(id);
        },
      });
    setThreads((prev) => {
      const rest = prev.filter((t) => t.id !== id);
      if (rest.length === 0) {
        const fresh = { id: `t-${Date.now().toString(36)}`, title: "New chat", messages: [], updatedAt: Date.now() };
        setActiveId(fresh.id);
        return [fresh];
      }
      if (activeId === id) setActiveId(rest[0].id);
      return rest;
    });
  }

  function openHtmlArtifact(html: string) {
    setArtifact({
      id: `html-${Date.now()}`,
      title: "Your page",
      kind: "html",
      html,
      meta: "sandboxed",
    });
    setDrawerTab("artifact");
    setDrawerOpen(true);
  }

  function applyPreset(preset: Preset) {
    setMenu(null);
    if (onPublicServer && preset.mode !== "chat") {
      setToast({ text: `${preset.label} needs Orvima on your own computer`, act: "Set it up", run: () => setSettingsOpen(true) });
      return;
    }
    setActivePresetId(preset.id);
    setMode(preset.mode);
    if (preset.mediaKind) setMediaKind(preset.mediaKind);
    composerRef.current?.focus();
  }

  function describeDeviceRun(data: Record<string, unknown>) {
    if (data.blocked_by_sentinel) {
      return `**I’ve stopped.** ${data.reason}. Say yes or not now just above the message box.`;
    }
    return String(data.summary || data.error || "Done.");
  }

  async function resolveApproval(reqId: string, decision: "approve" | "deny") {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
    const held = pendingApprovals.find((a) => a.id === reqId);
    const threadId = activeThread.id;
    // Gone at once, so a second press cannot answer it twice.
    setPendingApprovals((list) => list.filter((a) => a.id !== reqId));
    const say = (content: string, role: "assistant" | "error") =>
      updateThread(threadId, (t) => ({
        ...t,
        messages: [...t.messages, { id: `appr-${reqId}`, role, content, ts: new Date().toISOString() }],
      }));
    try {
      const base = held?.device ? "/api/device/approvals/" : "/api/approvals/";
      const res = await fetch(`${normalizedBackend}${base}${encodeURIComponent(reqId)}`, {
        method: "POST",
        headers,
        body: JSON.stringify({ approved: decision === "approve" }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (held?.device) say(describeDeviceRun(data), "assistant");
    } catch (err) {
      say(`Your answer didn’t go through: ${err instanceof Error ? err.message : "no connection"}. Nothing was sent.`, "error");
    }
    await syncApprovals();
  }

  function troubleText(msg: string, status = 0) {
    if (/failed to fetch|networkerror|load failed/i.test(msg))
      return onThisComputer
        ? home
          ? "Orvima has stopped. Close this window and open Orvima again."
          : "I can’t reach Orvima on this computer. Start it with `orvima serve --mode real`, and if your browser asks to reach your local network, allow it."
        : onPublicServer
          ? "Orvima’s public server isn’t answering right now. Try again in a minute, or run Orvima on your own computer."
          : `I can’t reach Orvima at ${normalizedBackend}. Check the address in Settings.`;
    if (status === 401 || status === 403)
      return home
        ? "Orvima was restarted since this window opened. Close it and open Orvima again."
        : "Orvima wants its password. Add it in Settings, under Password.";
    if (!msg) return "Something went wrong inside Orvima, and it didn’t say what. Try again.";
    return `${msg[0].toUpperCase()}${msg.slice(1)}${/[.!?]$/.test(msg) ? "" : "."}`;
  }

  function stopStreaming() {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
  }

  async function sendPrompt(overridePrompt?: string, overrideMode?: ChatMode, overrideMedia?: MediaKind) {
    const promptText = (overridePrompt ?? input).trim();
    const showing = Boolean(home) && mode === "chat" && activePeer === "local:desktop" && wantsShowing(promptText);
    const targetMode = overrideMode ?? (showing ? "agent" : mode);
    const targetMedia = overrideMedia ?? mediaKind;
    if (!promptText || streaming) return;

    if (!overridePrompt) {
      setInput("");
      if (composerRef.current) composerRef.current.style.height = "auto";
    }
    const threadId = activeThread.id;
    const nowTs = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const userMsg: ChatMessage = {
      id: `u-${Date.now().toString(36)}`,
      role: "user",
      content: promptText,
      ts: nowTs,
    };
    const asstId = `a-${Date.now().toString(36)}`;
    const asstMsg: ChatMessage = {
      id: asstId,
      role: "assistant",
      content: "",
      ts: nowTs,
      wait: targetMode === "media" ? WAITS[targetMedia] : undefined,
    };

    const historyMsgs = activeThread.messages
      .filter(
        (m) =>
          (m.role === "user" || m.role === "assistant") &&
          m.content.trim().length > 0 &&
          !m.content.startsWith("(The model sent back nothing")
      )
      .slice(-10)
      .map((m) => ({ role: m.role, content: m.content }));

    updateThread(threadId, (t) => ({
      ...t,
      title: t.messages.length === 0 ? promptText.slice(0, 48) : t.title,
      updatedAt: Date.now(),
      messages: [...t.messages, userMsg, asstMsg],
    }));

    setStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
      if (providerKey.trim()) headers["X-Provider-Key"] = providerKey.trim();

      if (targetMode === "media") {
        const res = await fetch(`${normalizedBackend}/api/media/generate`, {
          method: "POST",
          headers,
          signal: controller.signal,
          body: JSON.stringify({ kind: targetMedia, prompt: promptText, prefer: "auto", provider, model: selectedModel }),
        });
        const data = await res.json().catch(() => ({}));
        if (data.reason === "needs_forma_code")
          throw new Trouble(
            onPublicServer
              ? "The public Orvima can’t make 3D models. Install Orvima, and it makes them on your own computer."
              : "This Orvima is too old to make 3D models from a chat. Update it, and try again."
          );
        if (!res.ok || data.ok === false) throw trouble(res, data);
        const own = (u: unknown) => (typeof u === "string" && u.startsWith("/api/media/files/") ? u : undefined);
        const shown = own(targetMedia === "3d" ? data.preview_url : data.url);
        if (!shown) throw new Trouble("Orvima made it, but sent it back in a way this page can’t show.");
        const thing: MadeThing = {
          kind: targetMedia === "image" || targetMedia === "video" ? targetMedia : "3d",
          title: promptText.slice(0, 80),
          url: shown,
          modelUrl: own(targetMedia === "3d" ? data.url : data.model_url),
        };
        const called = thing.kind === "3d" ? "3D model" : thing.kind === "video" ? "clip" : "picture";
        const summary = data.note
          ? `Here’s your ${called}. I built it out of 3D shapes, because ${data.note}.`
          : `Here’s your ${called}.`;
        updateThread(threadId, (t) => ({
          ...t,
          messages: t.messages.map((m) => (m.id === asstId ? { ...m, content: summary, meta: "made", made: thing } : m)),
        }));
        setArtifact({ id: `media-${Date.now()}`, title: thing.title, kind: thing.kind, made: thing });
        setDrawerTab("artifact");
        return;
      }

      if (targetMode === "agent") {
        setDrawerTab("screen");
        if (wide()) setDrawerOpen(true);
        const bodyJson = JSON.stringify({
          peer_id: activePeer,
          goal: promptText,
          provider,
          model: selectedModel,
          max_steps: 25,
        });
        const res = await fetch(`${normalizedBackend}/api/remote/brain`, {
          method: "POST",
          headers,
          signal: controller.signal,
          body: bodyJson,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw trouble(res, data);
        const out = describeDeviceRun(data);
        updateThread(threadId, (t) => ({
          ...t,
          messages: t.messages.map((m) =>
            m.id === asstId
              ? { ...m, content: out }
              : m
          ),
        }));
        await syncApprovals();
        return;
      }

      const payloadBody = {
        prompt: promptText,
        messages: historyMsgs,
        provider,
        model: selectedModel,
        max_tokens: 900,
      };
      const res = await fetch(`${normalizedBackend}/api/chat/stream`, {
        method: "POST",
        headers,
        signal: controller.signal,
        body: JSON.stringify(payloadBody),
      });

      if (!res.ok || !res.body) {
        throw trouble(res, await res.json().catch(() => ({})));
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      let accum = "";
      let usedModel = "";
      let latencyMs: number | undefined;

      const processSseBlock = (block: string) => {
        for (const rawLine of block.split("\n")) {
          const trimmed = rawLine.trim();
          if (!trimmed.startsWith("data:")) continue;
          const jsonStr = trimmed.slice(5).trim();
          if (!jsonStr || jsonStr === "[DONE]") continue;
          let evt: Record<string, unknown>;
          try {
            evt = JSON.parse(jsonStr);
          } catch {
            continue;
          }
          if (evt.error) throw new Error(String(evt.error));
          if (evt.model) usedModel = String(evt.model);
          if (typeof evt.latency_ms === "number") latencyMs = evt.latency_ms;
          if (evt.delta) {
            accum += String(evt.delta);
            updateThread(threadId, (t) => ({
              ...t,
              messages: t.messages.map((m) =>
                m.id === asstId
                  ? { ...m, content: accum, model: usedModel || undefined, latencyMs }
                  : m
              ),
            }));
          } else if (evt.done && evt.reply) {
            accum = String(evt.reply);
            updateThread(threadId, (t) => ({
              ...t,
              messages: t.messages.map((m) =>
                m.id === asstId
                  ? { ...m, content: accum, model: usedModel || undefined, latencyMs }
                  : m
              ),
            }));
          }
        }
      };

      while (true) {
        const { value, done } = await reader.read();
        if (value) {
          buf += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
          const parts = buf.split("\n\n");
          buf = parts.pop() || "";
          for (const chunk of parts) processSseBlock(chunk);
        }
        if (done) {
          if (buf.trim()) processSseBlock(buf);
          break;
        }
      }

      if (!accum.trim()) {
        const fbRes = await fetch(`${normalizedBackend}/api/chat`, {
          method: "POST",
          headers,
          signal: controller.signal,
          body: JSON.stringify(payloadBody),
        });
        if (fbRes.ok) {
          const fb = await fbRes.json().catch(() => ({}));
          if (fb.reply) {
            accum = String(fb.reply);
            usedModel = String(fb.model || usedModel);
            latencyMs = typeof fb.latency_ms === "number" ? fb.latency_ms : latencyMs;
          }
        }
      }

      const finalText = accum.trim()
        ? accum
        : "(The model sent back nothing. Try again, or pick another one at the top.)";

      updateThread(threadId, (t) => ({
        ...t,
        messages: t.messages.map((m) =>
          m.id === asstId ? { ...m, content: finalText, model: usedModel || undefined, latencyMs } : m
        ),
      }));
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        updateThread(threadId, (t) => ({
          ...t,
          messages: t.messages.map((m) =>
            m.id === asstId ? { ...m, content: m.content.trim() || "Stopped." } : m
          ),
        }));
        return;
      }
      const msg = err instanceof Error ? err.message : String(err);
      const status = err instanceof Trouble ? err.status : 0;
      updateThread(threadId, (t) => ({
        ...t,
        messages: t.messages.map((m) =>
          m.id === asstId
            ? {
                ...m,
                role: "error",
                content: troubleText(msg, status),
                again: { text: promptText, mode: targetMode, media: targetMedia },
                settings: status === 503 || (!home && (status === 401 || status === 403 || /fetch|network/i.test(msg))),
              }
            : m
        ),
      }));
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  }

  /** Send the same thing once more, in place of the try that failed. */
  function tryAgain(failed: ChatMessage) {
    if (!failed.again || streaming) return;
    updateThread(activeThread.id, (t) => {
      const at = t.messages.findIndex((m) => m.id === failed.id);
      return { ...t, messages: t.messages.filter((_, i) => i !== at && i !== at - 1) };
    });
    sendPrompt(failed.again.text, failed.again.mode, failed.again.media);
  }

  function cancelHold() {
    if (holdTimerRef.current !== null) {
      window.clearInterval(holdTimerRef.current);
      holdTimerRef.current = null;
    }
    setHoldProgress(0);
  }

  function startHoldApprove(approvalId: string) {
    cancelHold();
    holdStartRef.current = Date.now();
    holdTimerRef.current = window.setInterval(() => {
      const pct = Math.min(100, Math.round(((Date.now() - holdStartRef.current) / 600) * 100));
      setHoldProgress(pct);
      if (pct >= 100) {
        cancelHold();
        resolveApproval(approvalId, "approve");
      }
    }, 30);
  }

  const firstApproval = pendingApprovals[0] || null;
  const activeBrain = BRAINS.find((b) => b.id === provider) || BRAINS[0];
  const brainLabel = provider === "ollama" && selectedModel ? modelName(selectedModel) : activeBrain.label;
  const whereName = onPublicServer ? "Orvima’s public server" : onThisComputer ? "This computer" : "Your Orvima server";
  const whereState = online === null ? "Connecting" : online ? "Connected" : "Can’t reach it";

  const startCallRef = useRef<() => void>(() => {});
  const voice = useVoice({
    backendUrl: normalizedBackend,
    mode: onPublicServer ? "chat" : mode,
    activePeer,
    provider,
    providerKey,
    orvimaApiKey,
    history: wisprHistory,
    onDictation: handleDictation,
    onConversationTurn: ({ transcript, reply, audioUrl, artifactUrl, artifactHtmlUrl, artifactHtml, artifactTitle, deviceAction }) => {
      const ts = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      const said = reply || (artifactUrl ? "Your PDF is ready." : "I heard you, but I have no answer.");
      setCallWords(said);
      updateThread(activeThread.id, (t) => ({
        ...t,
        title: t.messages.length === 0 && transcript ? transcript.slice(0, 48) : t.title,
        updatedAt: Date.now(),
        messages: [
          ...t.messages,
          ...(transcript ? [{ id: `m-${Date.now()}-u`, role: "user" as const, content: transcript, ts }] : []),
          {
            id: `m-${Date.now()}-a`,
            role: "assistant" as const,
            content: said,
            artifactUrl: artifactUrl || undefined,
            artifactHtmlUrl: artifactHtmlUrl || undefined,
            ts,
          },
        ],
      }));
      if (deviceAction) void syncBackend();
      if (artifactHtml || artifactHtmlUrl || artifactUrl) {
        setArtifact({
          id: `doc-${Date.now()}`,
          kind: "html",
          title: artifactTitle || "Your document",
          html: artifactHtml || undefined,
          url: artifactHtmlUrl || artifactUrl || undefined,
          downloadUrl: artifactUrl || undefined,
          openUrl: artifactHtmlUrl || artifactUrl || undefined,
        });
        setDrawerTab("artifact");
        setDrawerOpen(true);
      } else if (audioUrl) {
        setArtifact({
          id: `voice-${Date.now()}`,
          kind: "voice",
          title: transcript ? transcript.slice(0, 44) : "Orvima’s answer",
          url: audioUrl,
        });
      }
    },
    onError: handleVoiceError,
    onShortcut: () => startCallRef.current(),
  });
  const dictating = !voice.calling && voice.state !== "idle";

  const hangUpRef = useRef(voice.hangUp);
  hangUpRef.current = voice.hangUp;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || settingsRef.current?.open) return;
      if (menu) {
        (menu === "mode" ? modeBtnRef : brainBtnRef).current?.focus();
        setMenu(null);
      } else if (voice.calling) hangUpRef.current();
      else if (railOpen) setRailOpen(false);
      else if (drawerOpen && window.innerWidth <= 1180) setDrawerOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menu, voice.calling, railOpen, drawerOpen]);

  function chooseWhere(where: "public" | "local" | "other") {
    const url = where === "public" ? PI_TUNNEL_BACKEND : where === "local" ? LOCAL_BACKEND : "https://";
    setBackendUrl(url);
    setOnline(null);
    if (where === "public" && mode !== "chat") {
      setActivePresetId("chat");
      setMode("chat");
    }
    save("orvima_where", where);
    save("orvima_ide_backend", url);
  }
  function save(key: string, value: string) {
    try {
      localStorage.setItem(key, value);
    } catch {
      // private window: it lasts until the tab closes
    }
  }

  const shown = threads.filter((t) => t.title.toLowerCase().includes(find.trim().toLowerCase()));
  const today = new Date().toDateString();
  const groups = [
    ["Today", shown.filter((t) => new Date(t.updatedAt).toDateString() === today)],
    ["Earlier", shown.filter((t) => new Date(t.updatedAt).toDateString() !== today)],
  ] as [string, ChatThread[]][];

  function startVoice(kind: "call" | "dictate") {
    if (onPublicServer) {
      setToast({
        text: kind === "call" ? "Calls need Orvima on your own computer" : "Talking to Orvima needs it on your own computer",
        act: "Set it up",
        run: () => setSettingsOpen(true),
      });
      return;
    }
    setCallWords("");
    voice.start(kind);
  }
  const startCall = () => startVoice("call");
  startCallRef.current = startCall;

  const tiles: { text: string; art: React.ReactNode; run: () => void }[] = [
    {
      text: "Plan a dinner for six with no nuts",
      art: (
        <div className="art mini">
          <i />
          <i />
          <i />
          <i />
        </div>
      ),
      run: () => sendPrompt("Plan a simple Indian dinner for six people with no nuts. List the dishes and how much of each to make.", "chat"),
    },
    home
      ? {
          text: "Show me how to save battery",
          art: (
            <div className="art dev-art">
              <Icon n="pc" />
            </div>
          ),
          run: () => sendPrompt("Show me how to turn on battery saver on this laptop", "agent"),
        }
      : {
      text: "Build me a 25 minute timer",
      art: <div className="art clock">25:00</div>,
      run: () =>
        sendPrompt(
          "Build a 25 minute timer with start, pause and reset, as one self-contained HTML file inside a ```html code block. Keep it short.",
          "chat"
        ),
    },
    onPublicServer
      ? {
          text: "Write a kind note about a late invoice",
          art: (
            <div className="art note">
              <Icon n="file" />
            </div>
          ),
          run: () => sendPrompt("Write a short, kind message asking a client to pay an invoice that is two weeks late. Leave blanks for the names and the amount.", "chat"),
        }
      : {
      text: "Call Orvima and talk",
      art: (
        <div className="art sunny">
          <Ring />
        </div>
      ),
      run: startCall,
    },
    {
      text: "Let it use your computer",
      art: (
        <div className="art dev-art">
          <Icon n="device" />
        </div>
      ),
      run: () => (onPublicServer ? setSettingsOpen(true) : applyPreset(PRESETS[1])),
    },
  ];


  const callTitle =
    voice.state === "speaking"
      ? "Orvima is talking"
      : voice.state === "processing"
        ? "One moment"
        : voice.state === "listening"
          ? voice.speechDetected
            ? "I can hear you"
            : "I’m listening"
          : "Connecting";

  const hasAi = !!keys?.some((k) => k.saved) || ollamaModels.length > 0 || !!providerKey.trim();

  function guideDone() {
    setGuide(false);
    save(STORAGE_SET_UP, "1");
    composerRef.current?.focus({ preventScroll: true });
  }

  function fold(on: boolean) {
    setSlim(on);
    save(STORAGE_SLIM, on ? "1" : "");
  }

  return (
    <>
      <canvas id="wp" ref={canvasRef} aria-hidden="true" />
      <div className={`app${drawerOpen ? " open" : ""}${railOpen ? " nav" : ""}${slim ? " slim" : ""}`}>
        <button type="button" className="scrim" aria-label="Close your chats" onClick={() => setRailOpen(false)} />

        <nav className="pane rail" aria-label="Your chats">
          <i className="glint" aria-hidden="true" />
          <div className="brand">
            <a href={home ? "https://orvima.in/" : "/"} target={home ? "_blank" : undefined} rel="noreferrer" title={slim ? "Orvima" : undefined}>
              <Ring />
              <span>Orvima</span>
            </a>
            <button
              type="button"
              className="ib fold"
              aria-expanded={!slim}
              aria-label={slim ? "Show your chats" : "Fold your chats away"}
              title={slim ? "Show your chats" : "Fold your chats away"}
              onClick={() => fold(!slim)}
            >
              <Icon n="rail" />
            </button>
          </div>
          <button type="button" className="btn k" onClick={newThread} title={slim ? "New chat" : undefined}>
            <Icon n="plus" />
            <span>New chat</span>
          </button>
          {slim && (
            <button
              type="button"
              className="ib seek"
              aria-label="Find a chat"
              title="Find a chat"
              onClick={() => {
                fold(false);
                window.setTimeout(() => findRef.current?.focus({ preventScroll: true }), 60);
              }}
            >
              <Icon n="find" />
            </button>
          )}
          <label className="find">
            <Icon n="find" />
            <input ref={findRef} type="search" placeholder="Find a chat" aria-label="Find a chat" value={find} onChange={(e) => setFind(e.target.value)} />
          </label>
          <div className="list" ref={listRef}>
            {shown.length === 0 && <h2>No chat has that name</h2>}
            {groups.map(
              ([day, list]) =>
                list.length > 0 && (
                  <div key={day}>
                    <h2>{day}</h2>
                    {list.map((th) => (
                      <div key={th.id} ref={move.rowRef(th.id)} className={`th${th.id === activeThread.id ? " on" : ""}`}>
                        <button
                          type="button"
                          aria-current={th.id === activeThread.id ? "true" : undefined}
                          onClick={() => {
                            setActiveId(th.id);
                            setRailOpen(false);
                          }}
                        >
                          <b>{th.title}</b>
                        </button>
                        {(threads.length > 1 || th.messages.length > 0) && (
                          <button type="button" className="ib x" aria-label={`Delete ${th.title}`} onClick={() => deleteThread(th.id)}>
                            <Icon n="bin" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )
            )}
          </div>
          <div className="dev">
            <button
              type="button"
              title={slim ? `${whereName}: ${whereState}` : undefined}
              onClick={() => {
                setRailOpen(false);
                setSettingsOpen(true);
              }}
            >
              <Icon n={onPublicServer ? "web" : "pc"} />
              <span>
                {whereName}
                <small>
                  <i className={online ? "ok" : online === null ? "" : "off"} />
                  {whereState}
                </small>
              </span>
            </button>
            {home && (
              <button
                type="button"
                title={slim ? "Your work" : undefined}
                onClick={() => {
                  setRailOpen(false);
                  setWorkOpen(true);
                }}
              >
                <Icon n="tick" />
                <span>Your work</span>
                {news > 0 && (
                  <i className="new-n" aria-label={`${news} new`}>
                    {news > 99 ? "99+" : news}
                  </i>
                )}
              </button>
            )}
            {home && (
              <button
                type="button"
                title={slim ? "Meeting" : undefined}
                onClick={() => {
                  // Only Orvima on this computer has it, and it needs the same password as this page.
                  window.location.href = `${home}/meeting#token=${encodeURIComponent(ownPassword() || "")}`;
                }}
              >
                <Icon n="mic" />
                <span>Meeting</span>
              </button>
            )}
            <button
              type="button"
              title={slim ? "IDE" : undefined}
              onClick={() => {
                window.location.href = "/ide/";
              }}
            >
              <Icon n="code" />
              <span>IDE</span>
            </button>
            <button
              type="button"
              title={slim ? "Settings" : undefined}
              onClick={() => {
                setRailOpen(false);
                setSettingsOpen(true);
              }}
            >
              <Icon n="gear" />
              <span>Settings</span>
            </button>
          </div>
        </nav>

        <main className="pane main">
          <i className="glint" aria-hidden="true" />
          <div className="top">
            <button type="button" className="ib menu" aria-label="Your chats" onClick={() => setRailOpen(true)}>
              <Icon n="menu" />
            </button>
            <h1>{activeThread.title}</h1>
            <button
              type="button"
              className="brain"
              ref={brainBtnRef}
              aria-haspopup="menu"
              aria-expanded={menu === "brain"}
              aria-label={`Who answers: ${brainLabel}`}
              onClick={() => setMenu(menu === "brain" ? null : "brain")}
            >
              <Icon n={activeBrain.icon} />
              <span>{brainLabel}</span>
              <Icon n="down" />
            </button>
            <button type="button" className="btn l" aria-label="Call Orvima" onClick={startCall}>
              <Icon n="call" />
              <span>Call</span>
            </button>
            <button
              type="button"
              className="ib"
              aria-label="Show what Orvima is looking at"
              aria-expanded={drawerOpen}
              onClick={() => {
                if (!drawerOpen) setDrawerTab(artifact ? "artifact" : pendingApprovals.length ? "gate" : onPublicServer ? "artifact" : "screen");
                setDrawerOpen(!drawerOpen);
              }}
            >
              <Icon n="side" />
            </button>
          </div>

          <div
            className="log"
            ref={logRef}
            role="log"
            aria-busy={streaming}
            onScroll={(e) => {
              const l = e.currentTarget;
              nearEnd.current = l.scrollHeight - l.scrollTop - l.clientHeight < 90;
            }}
          >
            {activeThread.messages.length === 0 ? (
              <div className="hello">
                {guide && home && keys ? (
                  <Guide
                    home={home}
                    password={orvimaApiKey.trim()}
                    keys={keys}
                    hasAi={hasAi}
                    jobs={[
                      { text: tiles[0].text, icon: "chat", run: tiles[0].run },
                      { text: tiles[2].text, icon: "call", run: tiles[2].run },
                      { text: tiles[3].text, icon: "device", run: tiles[3].run },
                    ]}
                    onKeys={loadKeys}
                    onDone={guideDone}
                  />
                ) : (
                <>
                <h2>What shall we get done?</h2>
                {home && keys && !hasAi && (
                  <div className="first">
                    <p>
                      <b>One thing first: Orvima needs an AI</b>
                      Google gives you a key for free. It takes about two minutes.
                    </p>
                    <button type="button" className="btn k" onClick={() => setSettingsOpen(true)}>
                      Add a free key
                    </button>
                  </div>
                )}
                <div className="tiles">
                  {tiles.map((t) => (
                    <button key={t.text} type="button" className="tile" onClick={t.run}>
                      {t.art}
                      <span>{t.text}</span>
                    </button>
                  ))}
                </div>
                </>
                )}
              </div>
            ) : (
              <div className="in">
                {activeThread.messages.map((m) =>
                  m.role === "user" ? (
                    <div key={m.id} className="u">
                      {m.content}
                    </div>
                  ) : (
                    <div key={m.id} className={`a${m.role === "error" ? " err" : ""}`}>
                      {m.content ? (
                        <MessageBody content={m.content} onPreviewHtml={openHtmlArtifact} />
                      ) : (
                        <div className="busy" role="status">
                          <div className="dots" aria-label="Orvima is thinking">
                            <i />
                            <i />
                            <i />
                          </div>
                          {m.wait && <small>{m.wait}</small>}
                        </div>
                      )}
                      {m.made && <Made thing={m.made} base={normalizedBackend} password={orvimaApiKey.trim()} />}
                      {(m.artifactUrl || m.artifactHtmlUrl) && (
                        <div className="acts">
                          {m.artifactHtmlUrl && (
                            <a className="btn" href={m.artifactHtmlUrl} target="_blank" rel="noreferrer">
                              Open it
                            </a>
                          )}
                          {m.artifactUrl && (
                            <a className="btn" href={m.artifactUrl} target="_blank" rel="noreferrer">
                              Open the PDF
                            </a>
                          )}
                        </div>
                      )}
                      {m.role === "error" && (
                        <div className="acts">
                          {m.again && (
                            <button type="button" className="btn k" disabled={streaming} onClick={() => tryAgain(m)}>
                              Try again
                            </button>
                          )}
                          {(m.settings || !m.again) && (
                            <button type="button" className="btn" onClick={() => setSettingsOpen(true)}>
                              Open Settings
                            </button>
                          )}
                        </div>
                      )}
                      {m.role === "assistant" && m.content && !(streaming && m.content === lastText) && (
                        <div className="foot-a">
                          <CopyButton text={m.content} />
                          {m.model && <small>{modelName(m.model)}</small>}
                        </div>
                      )}
                    </div>
                  )
                )}
              </div>
            )}
          </div>

          <div className="foot">
            {firstApproval && (
              <section className="hold" ref={move.holdRef} aria-label="Orvima needs your yes">
                <h2>May I {firstApproval.target}?</h2>
                <p>{firstApproval.reason}</p>
                <div className="acts">
                  <button type="button" className="btn" onClick={() => resolveApproval(firstApproval.id, "deny")}>
                    Not now
                  </button>
                  <button
                    type="button"
                    className="btn go"
                    style={{ "--p": holdProgress / 100 } as React.CSSProperties}
                    onPointerDown={(e) => {
                      if (e.button === 0) startHoldApprove(firstApproval.id);
                    }}
                    onPointerUp={cancelHold}
                    onPointerLeave={cancelHold}
                    onPointerCancel={cancelHold}
                    onContextMenu={(e) => e.preventDefault()}
                    onKeyDown={(e) => {
                      if ((e.key === "Enter" || e.key === " ") && !e.repeat) {
                        e.preventDefault();
                        startHoldApprove(firstApproval.id);
                      }
                    }}
                    onKeyUp={cancelHold}
                    onBlur={cancelHold}
                  >
                    <span>{holdProgress > 0 ? "Keep holding" : "Hold to say yes"}</span>
                  </button>
                </div>
              </section>
            )}

            {dictating && (
              <div className="dict" role="status">
                <div className="wave" aria-hidden="true">
                  {voice.bars.map((v, i) => (
                    <i key={i} style={{ height: `${Math.round(5 + v * 24)}px` }} />
                  ))}
                </div>
                <span>{voice.state === "listening" ? "Say it. I’ll write it down." : "Writing it down"}</span>
                {voice.state === "listening" && (
                  <button type="button" className="btn k" onClick={voice.finishTurn}>
                    Done
                  </button>
                )}
              </div>
            )}

            <form
              className="box"
              onSubmit={(e) => {
                e.preventDefault();
                sendPrompt();
              }}
            >
              <textarea
                ref={composerRef}
                rows={1}
                aria-label="Your message"
                value={input}
                placeholder={activePreset.ask}
                onChange={(e) => {
                  setInput(e.target.value);
                  e.currentTarget.style.height = "auto";
                  e.currentTarget.style.height = `${Math.min(150, e.currentTarget.scrollHeight)}px`;
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    sendPrompt();
                  }
                }}
              />
              <div className="ctl">
                <button
                  type="button"
                  className="one"
                  ref={modeBtnRef}
                  aria-haspopup="menu"
                  aria-expanded={menu === "mode"}
                  aria-label={`What to make or do: ${activePreset.label}`}
                  onClick={() => setMenu(menu === "mode" ? null : "mode")}
                >
                  <Icon n={activePreset.icon} />
                  <span>{activePreset.label}</span>
                  <Icon n="down" />
                </button>
                <div className="modes" ref={modesRef} role="group" aria-label="What to make or do">
                  {PRESETS.map((p) => (
                    <button key={p.id} type="button" aria-pressed={p.id === activePresetId} onClick={() => applyPreset(p)}>
                      <Icon n={p.icon} />
                      <span>{p.label}</span>
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="ib"
                  aria-label="Say it instead of typing"
                  disabled={voice.state !== "idle"}
                  onClick={() => startVoice("dictate")}
                >
                  <Icon n="mic" />
                </button>
                {streaming ? (
                  <button type="button" className="send" aria-label="Stop" onClick={stopStreaming}>
                    <Icon n="stop" />
                  </button>
                ) : (
                  <button type="submit" className="send" aria-label="Send to Orvima" disabled={!input.trim()}>
                    <Icon n="up" />
                  </button>
                )}
              </div>
            </form>
            <p className="say">
              {onPublicServer
                ? "A small model on Orvima’s public server. It can be wrong, so don’t send anything private."
                : gateStatus === "on"
                  ? "Orvima can be wrong. It asks before it sends, pays or deletes."
                  : online
                    ? "Orvima can be wrong. Its safety stop isn’t answering, so check what it does."
                    : "Orvima can be wrong."}
            </p>
          </div>

          {voice.calling && (
            <section
              ref={move.callRef}
              className={`call ${voice.state === "speaking" ? "talk" : voice.state === "processing" ? "think" : "hear"}`}
              aria-label="Call with Orvima"
            >
              <div className="orb">
                <Ring />
              </div>
              <h2 role="status">{callTitle}</h2>
              <p className="words">{callWords || "Just talk. I answer when you pause."}</p>
              <div className="acts">
                {voice.state === "listening" && voice.speechDetected && (
                  <button type="button" className="btn" onClick={voice.finishTurn}>
                    That’s all
                  </button>
                )}
                {voice.state === "speaking" && (
                  <button type="button" className="btn" onClick={voice.interrupt}>
                    Let me speak
                  </button>
                )}
                <button type="button" className="btn end" autoFocus onClick={voice.hangUp}>
                  <Icon n="end" />
                  Hang up
                </button>
              </div>
            </section>
          )}
        </main>

        <Stage
          open={drawerOpen}
          onClose={() => setDrawerOpen(false)}
          tab={drawerTab}
          onTabChange={setDrawerTab}
          backendUrl={normalizedBackend}
          orvimaApiKey={orvimaApiKey}
          remotePeers={onPublicServer ? [] : remotePeers}
          activePeer={activePeer}
          onPeerChange={setActivePeer}
          artifact={artifact}
          pendingApprovals={pendingApprovals}
          gateStatus={gateStatus}
          onResolveApproval={resolveApproval}
          onRefresh={() => {
            syncBackend();
            if (!onPublicServer) syncApprovals();
          }}
        />
      </div>

      {menu === "mode" && (
        <Pop
          from={modeBtnRef.current}
          now={activePresetId}
          items={PRESETS}
          onClose={() => setMenu(null)}
          onPick={(id) => applyPreset(PRESETS.find((p) => p.id === id) || PRESETS[0])}
        />
      )}
      {menu === "brain" && (
        <Pop
          from={brainBtnRef.current}
          now={provider === "ollama" && selectedModel ? `ollama:${selectedModel}` : provider}
          items={BRAINS.flatMap((b) =>
            b.id !== "ollama"
              ? [b]
              : ollamaModels.map((m) => ({ id: `ollama:${m}`, label: modelName(m), desc: "On the computer Orvima runs on", icon: "pc" as IconName }))
          )}
          onClose={() => setMenu(null)}
          onPick={(id) => {
            setMenu(null);
            if (id.startsWith("ollama:")) {
              setProvider("ollama");
              setSelectedModel(id.slice(7));
              return;
            }
            setProvider(id as ProviderChoice);
            setSelectedModel("");
            if (["gemini", "claude", "openai"].includes(id) && !providerKey.trim())
              setToast({ text: "This one needs your key", act: "Add it", run: () => setSettingsOpen(true) });
          }}
        />
      )}

      {home && ready && (
        <Work home={home} password={orvimaApiKey.trim()} open={workOpen} onClose={() => setWorkOpen(false)} onNews={setNews} onAgain={(goal) => {
          setInput(goal);
          setTimeout(() => composerRef.current?.focus(), 20);
        }} />
      )}

      <dialog
        ref={settingsRef}
        aria-labelledby="sett"
        onClose={() => {
          setSettingsOpen(false);
          syncBackend();
        }}
        onClick={(e) => {
          if (e.target === e.currentTarget) e.currentTarget.close();
        }}
      >
        <header>
          <h2 id="sett">Settings</h2>
          <button type="button" className="ib" aria-label="Close settings" onClick={() => settingsRef.current?.close()}>
            <Icon n="x" />
          </button>
        </header>
        <div className="set">
          <div>
            <span>
              <b>Look</b>
              <small>{LOOKS.find(([v]) => v === look)?.[2]}</small>
            </span>
            <div className="seg" ref={looksRef} role="group" aria-label="Look">
              {LOOKS.map(([v, name]) => (
                <button
                  key={v}
                  type="button"
                  aria-pressed={look === v}
                  onClick={() => {
                    setLook(v);
                    save(STORAGE_LOOK, v);
                  }}
                >
                  {name}
                </button>
              ))}
            </div>
          </div>
          {home && <Sun home={home} password={orvimaApiKey.trim()} />}
          <div>
            <span>
              <b>Movement in the chat</b>
              <small>{moves ? "Things glide, and the sun sets when you switch to Evening." : "Things simply appear."}</small>
            </span>
            <button
              type="button"
              className="sees"
              role="switch"
              aria-checked={moves}
              aria-label="Movement in the chat"
              onClick={() => {
                const choice = moves ? "off" : "on";
                save(move.STORAGE_MOVE, choice);
                move.setStill(choice);
                setMoves(!moves);
              }}
            >
              <i />
            </button>
          </div>
          {home && keys && (
            <div className="col">
              <span>
                <b>Free AI keys</b>
                <small>One is enough. With more, Orvima moves on when one is busy. They’re saved on this computer only. Free services may keep what you send them, so leave out anything private.</small>
              </span>
              <Keys home={home} password={orvimaApiKey.trim()} keys={keys} onChange={loadKeys} />
              <button
                type="button"
                className="btn"
                onClick={() => {
                  settingsRef.current?.close();
                  newThread();
                  setGuide(true);
                }}
              >
                Show the setup again
              </button>
            </div>
          )}
          {home && <Phone home={home} password={orvimaApiKey.trim()} open={settingsOpen} />}
          {!home && (
          <div className="col">
            <span>
              <b>Where Orvima runs</b>
              <small>
                {onPublicServer
                  ? "The public server is for trying it out. Your messages go to it, and it can’t reach your devices."
                  : onThisComputer
                    ? "Your chats stay here, and Orvima can use this computer. The AI you pick still sees what it needs."
                    : "Your own Orvima on another machine."}
              </small>
            </span>
            <div className="seg" role="group" aria-label="Where Orvima runs">
              <button type="button" aria-pressed={normalizedBackend === PI_TUNNEL_BACKEND} onClick={() => chooseWhere("public")}>
                Public server
              </button>
              <button type="button" aria-pressed={onThisComputer} onClick={() => chooseWhere("local")}>
                This computer
              </button>
              <button
                type="button"
                aria-pressed={normalizedBackend !== PI_TUNNEL_BACKEND && !onThisComputer}
                onClick={() => chooseWhere("other")}
              >
                Another address
              </button>
            </div>
            {normalizedBackend !== PI_TUNNEL_BACKEND && (
              <label className="field">
                Address
                <input
                  type="url"
                  value={backendUrl}
                  onChange={(e) => {
                    setBackendUrl(e.target.value);
                    save("orvima_ide_backend", e.target.value);
                  }}
                />
              </label>
            )}
            <p className="state" role="status">
              <i className={online ? "ok" : online === null ? "" : "off"} />
              {online
                ? "Connected"
                : online === null
                  ? "Connecting"
                  : onThisComputer
                    ? "Not running yet. Install Orvima, start it with the line below, and allow the local network if your browser asks."
                    : "Can’t reach it"}
            </p>
            {onThisComputer && !online && (
              <>
                <pre tabIndex={0}>orvima serve --mode real</pre>
                <a className="btn" href="/#install">
                  How to install Orvima
                </a>
              </>
            )}
          </div>
          )}
          <div className="col">
            <label className="field">
              <b>{home ? "Another AI key" : "Your AI key"}</b>
              <small>
                Only if you pick Gemini, Claude, OpenAI or Groq. It’s kept in this browser and sent to{" "}
                {onPublicServer ? "Orvima’s public server" : whereName === "This computer" ? "Orvima on this computer" : "your Orvima server"} with each
                message.{onPublicServer ? " It’s safer to use your own computer for this." : ""}
              </small>
              <input
                type="password"
                autoComplete="off"
                value={providerKey}
                onChange={(e) => {
                  setProviderKey(e.target.value);
                  save("orvima_ide_provider_key", e.target.value);
                }}
              />
            </label>
          </div>
          {!home && (
          <div className="col">
            <label className="field">
              <b>Password</b>
              <small>Only if you set ORVIMA_API_TOKEN when you started Orvima.</small>
              <input
                type="password"
                autoComplete="off"
                value={orvimaApiKey}
                onChange={(e) => {
                  setOrvimaApiKey(e.target.value);
                  save("orvima_ide_api_key", e.target.value);
                }}
              />
            </label>
          </div>
          )}
        </div>
      </dialog>

      {toast && (
        <div className="toast" ref={move.toastRef} role="status">
          <span>{toast.text}</span>
          {toast.act && (
            <button
              type="button"
              onClick={() => {
                toast.run?.();
                setToast(null);
              }}
            >
              {toast.act}
            </button>
          )}
        </div>
      )}
    </>
  );
}

/** A small menu next to the button that opened it. Arrow keys move, Escape closes. */
function Pop({
  from,
  items,
  now,
  onPick,
  onClose,
}: {
  from: HTMLElement | null;
  items: { id: string; label: string; desc: string; icon: IconName }[];
  now: string;
  onPick: (id: string) => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  useLayoutEffect(() => {
    const p = ref.current;
    if (!p || !from) return;
    const r = from.getBoundingClientRect();
    const below = r.bottom + 8 + p.offsetHeight <= window.innerHeight;
    p.style.top = `${Math.max(8, below ? r.bottom + 8 : r.top - 8 - p.offsetHeight)}px`;
    p.style.left = `${Math.max(12, Math.min(window.innerWidth - p.offsetWidth - 12, r.right - p.offsetWidth))}px`;
    const fold = move.unfold(p, r);
    (p.querySelector<HTMLElement>("[aria-checked=true]") || p.querySelector("button"))?.focus();
    const away = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!p.contains(t) && !from.contains(t)) onClose();
    };
    document.addEventListener("pointerdown", away);
    return () => {
      document.removeEventListener("pointerdown", away);
      fold();
    };
    // Placed once, when it opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div
      ref={ref}
      className="pop"
      role="menu"
      onKeyDown={(e) => {
        const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
        if (!step || !ref.current) return;
        e.preventDefault();
        const all = Array.from(ref.current.querySelectorAll("button"));
        all[(all.indexOf(document.activeElement as HTMLButtonElement) + step + all.length) % all.length].focus();
      }}
    >
      {items.map((it) => (
        <button key={it.id} type="button" role="menuitemradio" aria-checked={it.id === now} onClick={() => onPick(it.id)}>
          <Icon n={it.icon} />
          <span>
            {it.label}
            <small>{it.desc}</small>
          </span>
          <Icon n="tick" className="tick" />
        </button>
      ))}
    </div>
  );
}
