"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUp,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Home,
  Layers,
  Menu,
  Monitor,
  PanelRight,
  Plus,
  RefreshCw,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Square,
  Trash2,
  X,
} from "lucide-react";
import PreviewWindow, { GeneratedArtifact, LiveApproval } from "./PreviewWindow";
import { WisprPill } from "./WisprPill";

type ChatMode = "chat" | "agent" | "media";
type MediaKind = "3d" | "image" | "video" | "voice";
type ProviderChoice = "auto" | "bhaasm" | "pi" | "ollama" | "gemini" | "claude" | "openai";

interface ComposerPreset {
  id: string;
  label: string;
  tag: string;
  desc: string;
  dot: string;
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
}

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

const COMPOSER_PRESETS: ComposerPreset[] = [
  {
    id: "chat",
    label: "Chat",
    tag: "Private",
    desc: "Fast answers, writing & code",
    dot: "#3b82f6",
    mode: "chat",
  },
  {
    id: "agent",
    label: "Device",
    tag: "Chrome / Phone",
    desc: "Control your browser, PC, or Android safely",
    dot: "#4ec9a0",
    mode: "agent",
  },
  {
    id: "3d",
    label: "3D Model",
    tag: "3D",
    desc: "Generate 3D models & renders",
    dot: "#3b82f6",
    mode: "media",
    mediaKind: "3d",
  },
  {
    id: "image",
    label: "Image",
    tag: "Visual",
    desc: "Create images on your device",
    dot: "#3b82f6",
    mode: "media",
    mediaKind: "image",
  },
  {
    id: "video",
    label: "Video & Voice",
    tag: "Media",
    desc: "Render short video clips or audio",
    dot: "#4ec9a0",
    mode: "media",
    mediaKind: "video",
  },
];

function OrvimaLogoMark({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" fill="none" aria-hidden="true" className="shrink-0">
      <rect width="128" height="128" rx="28" fill="#090a0f" />
      <rect x="6" y="6" width="116" height="116" rx="22" stroke="#1e2433" strokeWidth="4" />
      <circle cx="64" cy="64" r="30" stroke="#3b82f6" strokeWidth="9" />
      <circle cx="64" cy="64" r="10" fill="#f2f4f8" />
    </svg>
  );
}

function renderInlineFormatting(text: string): React.ReactNode[] {
  const tokens = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length >= 2) {
      return (
        <code
          key={i}
          className="rounded border border-[#252c3f] bg-[#131724] px-1.5 py-0.5 font-mono text-[12px] text-[#3b82f6]"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length >= 4) {
      return (
        <strong key={i} className="font-semibold text-[#f4f6fa]">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    return <span key={i}>{tok}</span>;
  });
}

function CodeBlockCard({
  lang,
  code,
  onPreviewHtml,
  onOpenStage,
}: {
  lang: string;
  code: string;
  onPreviewHtml: (html: string) => void;
  onOpenStage?: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const isHtml =
    lang.toLowerCase() === "html" ||
    code.trimStart().startsWith("<!DOCTYPE html") ||
    code.trimStart().startsWith("<html");
  const lines = code.split("\n");

  return (
    <div className="my-2 overflow-hidden rounded-2xl border border-[#1d2333] bg-[#0c0f17]">
      <div className="flex items-center justify-between border-b border-[#181e2c] bg-[#090b11] px-3.5 py-2 font-mono text-[11px] text-[#8a94a8]">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-[#3b82f6]" />
          <span>{lang || "code"}</span>
        </div>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => {
              navigator.clipboard?.writeText(code).catch(() => {});
              setCopied(true);
              setTimeout(() => setCopied(false), 1400);
            }}
            className="inline-flex items-center gap-1 hover:text-[#eef2f7]"
          >
            {copied ? <Check className="h-3 w-3 text-[#4ec9a0]" /> : <Copy className="h-3 w-3" />}
            <span>{copied ? "copied" : "copy"}</span>
          </button>
          {isHtml ? (
            <button
              type="button"
              onClick={() => onPreviewHtml(code)}
              className="text-[#3b82f6] hover:underline"
            >
              preview stage &rarr;
            </button>
          ) : (
            onOpenStage && (
              <button type="button" onClick={onOpenStage} className="text-[#9aa4b8] hover:text-[#f4f6fa]">
                stage
              </button>
            )
          )}
        </div>
      </div>
      <div className="overflow-x-auto p-3 font-mono text-[12px] leading-relaxed text-[#dbe2ef]">
        {lines.map((ln, idx) => (
          <div key={idx} className="flex gap-4 rounded px-1 hover:bg-[#131826]/70">
            <span className="w-5 shrink-0 select-none text-right tabular-nums text-[#4e586e]">{idx + 1}</span>
            <span className="whitespace-pre">{ln || " "}</span>
          </div>
        ))}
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

function MessageBody({
  content,
  onPreviewHtml,
  onOpenStage,
}: {
  content: string;
  onPreviewHtml: (html: string) => void;
  onOpenStage?: () => void;
}) {
  const segments = content.split(/(```[\w-]*\r?\n[\s\S]*?```)/g);
  return (
    <div className="space-y-3 text-sm leading-[1.65] text-[#dfe4ee]">
      {segments.map((seg, idx) => {
        if (seg.startsWith("```") && seg.endsWith("```")) {
          const normalized = seg.replace(/\r\n/g, "\n");
          const firstNewline = normalized.indexOf("\n");
          const lang = firstNewline > 3 ? normalized.slice(3, firstNewline).trim() : "";
          const inner = firstNewline >= 0 ? normalized.slice(firstNewline + 1, -3).trimEnd() : normalized.slice(3, -3);
          return (
            <CodeBlockCard
              key={idx}
              lang={lang}
              code={inner}
              onPreviewHtml={onPreviewHtml}
              onOpenStage={onOpenStage}
            />
          );
        }

        const subBlocks = splitProseAndUnfencedCode(seg);
        return (
          <div key={idx} className="space-y-2">
            {subBlocks.map((sub, si) => {
              if (sub.kind === "code") {
                return (
                  <CodeBlockCard
                    key={si}
                    lang={sub.lang || "python"}
                    code={sub.text}
                    onPreviewHtml={onPreviewHtml}
                    onOpenStage={onOpenStage}
                  />
                );
              }
              return (
                <div key={si} className="space-y-1.5">
                  {sub.text.split("\n").map((line, li) => {
                    const trimmed = line.trim();
                    if (!trimmed) return null;
                    if (trimmed.startsWith("### ")) {
                      return (
                        <h4 key={li} className="pt-1 text-sm font-semibold text-[#f4f6fa]">
                          {renderInlineFormatting(trimmed.slice(4))}
                        </h4>
                      );
                    }
                    if (trimmed.startsWith("## ")) {
                      return (
                        <h3 key={li} className="pt-1 text-base font-semibold text-[#f4f6fa]">
                          {renderInlineFormatting(trimmed.slice(3))}
                        </h3>
                      );
                    }
                    if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
                      return (
                        <div key={li} className="flex gap-2.5 pl-1">
                          <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#3b82f6]/80" />
                          <span>{renderInlineFormatting(trimmed.slice(2))}</span>
                        </div>
                      );
                    }
                    return (
                      <p key={li} className="whitespace-pre-wrap">
                        {renderInlineFormatting(line)}
                      </p>
                    );
                  })}
                </div>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

export default function OrvimaChatPage() {
  const [threads, setThreads] = useState<ChatThread[]>([
    { id: "main", title: "home", messages: [], updatedAt: Date.now() },
  ]);
  const [activeId, setActiveId] = useState("main");
  const [input, setInput] = useState("");
  const [mode, setMode] = useState<ChatMode>("chat");
  const [mediaKind, setMediaKind] = useState<MediaKind>("3d");
  const [activePresetId, setActivePresetId] = useState<string>("chat");
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [provider, setProvider] = useState<ProviderChoice>("auto");
  const [selectedModel, setSelectedModel] = useState("");
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [providerKey, setProviderKey] = useState("");
  const [orvimaApiKey, setOrvimaApiKey] = useState("");
  const [backendUrl, setBackendUrl] = useState(DEFAULT_BACKEND);
  const [online, setOnline] = useState<boolean | null>(null);
  const [activeEngineLabel, setActiveEngineLabel] = useState("Connecting local brain...");
  const [workerGpu, setWorkerGpu] = useState("");
  const [remotePeers, setRemotePeers] = useState<{ id: string; kind: string; hostname: string; screen: string }[]>([]);
  const [activePeer, setActivePeer] = useState("local:desktop");
  const [pendingApprovals, setPendingApprovals] = useState<LiveApproval[]>([]);
  const [gateStatus, setGateStatus] = useState("unknown");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<"screen" | "artifact" | "gate">("artifact");
  const [artifact, setArtifact] = useState<GeneratedArtifact | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [mobileRailOpen, setMobileRailOpen] = useState(false);
  const [expandedPills, setExpandedPills] = useState<Record<string, boolean>>({});
  const [streaming, setStreaming] = useState(false);
  const [holdProgress, setHoldProgress] = useState(0);

  const abortRef = useRef<AbortController | null>(null);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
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
    () => COMPOSER_PRESETS.find((p) => p.id === activePresetId) || COMPOSER_PRESETS[0],
    [activePresetId]
  );

  // Hydrate persisted threads & settings
  useEffect(() => {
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
      if (savedBackend && !isStaleTunnel && !(isRemoteHost && isStaleLocal)) {
        setBackendUrl(savedBackend);
      } else if (isRemoteHost) {
        setBackendUrl(PI_TUNNEL_BACKEND);
      } else {
        setBackendUrl("http://127.0.0.1:8301");
      }
      if (savedKey) setProviderKey(savedKey);
      if (savedOrv) setOrvimaApiKey(savedOrv);

      const raw = localStorage.getItem(STORAGE_THREADS);
      if (raw) {
        const parsed = JSON.parse(raw) as ChatThread[];
        if (Array.isArray(parsed) && parsed.length > 0) {
          setThreads(parsed);
          setActiveId(parsed[0].id);
        }
      }
    } catch {
      // ignore storage errors
    }
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_THREADS, JSON.stringify(threads.slice(0, 20)));
    } catch {
      // ignore quota errors
    }
  }, [threads]);

  // Close mode dropdown on outside click
  useEffect(() => {
    if (!modeMenuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setModeMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [modeMenuOpen]);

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
      // Model discovery below can take seconds; don't keep saying "offline" meanwhile.
      if (isOk) setActiveEngineLabel((label) => (label === "Local daemon offline" ? "Finding models" : label));
      const [bRes, pRes] = await Promise.all([
        fetch(`${normalizedBackend}/api/brain`).catch(() => null),
        fetch(`${normalizedBackend}/api/remote/peers`, auth).catch(() => null),
      ]);

      if (bRes && bRes.ok) {
        const bJson = await bRes.json().catch(() => ({}));
        const ollamaModel = bJson?.ollama?.model;
        const modelsList = Array.isArray(bJson?.ollama_models) ? (bJson.ollama_models as string[]) : [];
        if (modelsList.length > 0) setOllamaModels(modelsList);
        const bhaasmUrl = bJson?.bhaasm?.url;
        const bhaasmModel = bJson?.bhaasm?.model;
        const gpu = bJson?.capabilities?.gpu_name || "";
        setWorkerGpu(gpu);
        if (ollamaModel && String(ollamaModel).toLowerCase().includes("bhaasm")) {
          setActiveEngineLabel(`${ollamaModel} · Local GPU`);
        } else if (bhaasmUrl) {
          const shortModel = String(bhaasmModel || "bhaasm").split("/").pop();
          setActiveEngineLabel(`${shortModel} · Pi LAN`);
        } else if (ollamaModel) {
          setActiveEngineLabel(`${ollamaModel} · Ollama`);
        } else {
          setActiveEngineLabel(isOk ? "Backend ready" : "Backend offline");
        }
      } else if (!isOk) {
        setActiveEngineLabel("Local daemon offline");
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
      setActiveEngineLabel("Local daemon offline");
    }
  }, [normalizedBackend, activePeer, orvimaApiKey]);

  useEffect(() => {
    syncBackend();
  }, [syncBackend]);

  // A hold can appear at any moment, so keep asking while the page is visible.
  useEffect(() => {
    syncApprovals();
    const timer = window.setInterval(() => {
      if (!document.hidden) syncApprovals();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [syncApprovals]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [activeThread.messages.length, streaming]);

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

  const handleVoiceError = useCallback(
    (msg: string) => {
      const ts = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      updateThread(activeThread.id, (t) => ({
        ...t,
        updatedAt: Date.now(),
        messages: [
          ...t.messages,
          {
            id: `m-${Date.now()}-err`,
            role: "error" as const,
            content: `Voice pill error: ${msg}`,
            ts,
          },
        ],
      }));
    },
    [activeThread.id]
  );

  function updateThread(id: string, fn: (t: ChatThread) => ChatThread) {
    setThreads((prev) => prev.map((t) => (t.id === id ? fn(t) : t)));
  }

  function newThread() {
    const id = `t-${Date.now().toString(36)}`;
    setThreads((prev) => [{ id, title: "new thread", messages: [], updatedAt: Date.now() }, ...prev]);
    setActiveId(id);
    setInput("");
    setMobileRailOpen(false);
  }

  function deleteThread(id: string) {
    setThreads((prev) => {
      const rest = prev.filter((t) => t.id !== id);
      if (rest.length === 0) {
        const fresh = { id: `t-${Date.now().toString(36)}`, title: "new thread", messages: [], updatedAt: Date.now() };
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
      title: "Interactive Preview",
      kind: "html",
      html,
      meta: "sandboxed",
    });
    setDrawerTab("artifact");
    setDrawerOpen(true);
  }

  function applyPreset(preset: ComposerPreset) {
    setActivePresetId(preset.id);
    setMode(preset.mode);
    if (preset.mediaKind) setMediaKind(preset.mediaKind);
    setModeMenuOpen(false);
  }

  function describeDeviceRun(data: Record<string, unknown>) {
    if (data.blocked_by_sentinel) {
      return `**Waiting for your OK.** ${data.reason}. Approve or deny it above the message box.`;
    }
    return `${data.summary || data.error || "Completed"} (steps: ${data.steps ?? 0})`;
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
      say(`Your answer did not go through: ${err instanceof Error ? err.message : "network error"}`, "error");
    }
    await syncApprovals();
  }

  function stopStreaming() {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
  }

  async function sendPrompt(overridePrompt?: string, overrideMode?: ChatMode, overrideMedia?: MediaKind) {
    const promptText = (overridePrompt ?? input).trim();
    const targetMode = overrideMode ?? mode;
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
    };

    const historyMsgs = activeThread.messages
      .filter(
        (m) =>
          (m.role === "user" || m.role === "assistant") &&
          m.content.trim().length > 0 &&
          !m.content.startsWith("(Model returned empty")
      )
      .slice(-10)
      .map((m) => ({ role: m.role, content: m.content }));

    updateThread(threadId, (t) => ({
      ...t,
      title: t.messages.length === 0 ? promptText.slice(0, 36).toLowerCase() : t.title,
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
          body: JSON.stringify({ kind: targetMedia, prompt: promptText, prefer: "auto" }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || data.ok === false) {
          throw new Error(data.detail || data.error || `HTTP ${res.status}`);
        }
        const artUrl = data.url ? String(data.url) : undefined;
        const summary = [
          `Generated **${targetMedia.toUpperCase()}** artifact on \`${data.executed_on || data.tier || "host"}\`.`,
          data.path ? `- Output path: \`${data.path}\`` : "",
          data.forma_code ? `\n\`\`\`python\n${data.forma_code}\n\`\`\`` : "",
        ]
          .filter(Boolean)
          .join("\n");

        updateThread(threadId, (t) => ({
          ...t,
          messages: t.messages.map((m) =>
            m.id === asstId
              ? { ...m, content: summary, model: `${targetMedia} worker`, meta: data.executed_on || "ok" }
              : m
          ),
        }));
        setArtifact({
          id: `media-${Date.now()}`,
          title: `${targetMedia.toUpperCase()} · ${promptText.slice(0, 32)}`,
          kind: targetMedia === "image" || targetMedia === "video" || targetMedia === "voice" ? targetMedia : "3d",
          url: artUrl,
          content: data.forma_code || JSON.stringify(data, null, 2),
          meta: String(data.executed_on || "worker"),
        });
        setDrawerTab("artifact");
        setDrawerOpen(true);
        return;
      }

      if (targetMode === "agent") {
        setDrawerTab("screen");
        setDrawerOpen(true);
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
        if (!res.ok) {
          throw new Error(data.detail || data.error || `HTTP ${res.status}`);
        }
        const out = describeDeviceRun(data);
        updateThread(threadId, (t) => ({
          ...t,
          messages: t.messages.map((m) =>
            m.id === asstId
              ? { ...m, content: out, model: `${activePeer} · Brain` }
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
        const errData = await res.json().catch(() => ({}));
        throw new Error(
          errData.detail ||
            `Backend HTTP ${res.status}. Start \`orvima serve --mode real --port 8301\` locally.`
        );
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
        : "(Model returned empty text — try retrying or switching checkpoint)";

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
            m.id === asstId ? { ...m, content: m.content.trim() || "(Stopped)" } : m
          ),
        }));
        return;
      }
      const msg = err instanceof Error ? err.message : String(err);
      updateThread(threadId, (t) => ({
        ...t,
        messages: t.messages.map((m) =>
          m.id === asstId
            ? {
                ...m,
                role: "error",
                content: `Request failed: ${msg}\n\nVerify local backend at \`${normalizedBackend}\` or set a Gemini / Claude key in Backend & Keys.`,
              }
            : m
        ),
      }));
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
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
  const activeEngineTone =
    online === null ? "text-[#9aa4b8]" : online ? "text-[#4ec9a0]" : "text-[#818cf8]";
  const activeEngineDot =
    online === null ? "bg-[#3b82f6]" : online ? "bg-[#4ec9a0]" : "bg-[#818cf8]";

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#07080d] text-[#eef2f7]">
      {/* Mobile Backdrop */}
      {mobileRailOpen && (
        <button
          type="button"
          aria-label="Close sidebar"
          onClick={() => setMobileRailOpen(false)}
          className="fixed inset-0 z-30 bg-black/60 md:hidden"
        />
      )}

      {/* Compact Obsidian Left Rail */}
      <aside
        className={`${
          mobileRailOpen ? "fixed inset-y-0 left-0 z-40 flex" : "hidden"
        } w-[238px] shrink-0 flex-col justify-between border-r border-[#171b27] bg-[#0a0c12] p-3.5 md:static md:flex`}
      >
        <div className="flex min-h-0 flex-1 flex-col gap-4">
          <div className="flex items-center justify-between px-1">
            <Link href="/" className="flex items-center gap-2.5">
              <OrvimaLogoMark size={26} />
              <div className="leading-tight">
                <div className="text-sm font-semibold tracking-tight text-[#f4f6fa]">orvima</div>
                <div className="font-mono text-[10px] text-[#7c869b]">local // v0.3</div>
              </div>
            </Link>
            <button
              type="button"
              onClick={newThread}
              className="inline-flex items-center gap-1 rounded-full border border-[#222839] bg-[#121622] px-2.5 py-1 font-mono text-[11px] text-[#e4e8f0] hover:border-[#3b82f6]/50"
            >
              <Plus className="h-3 w-3 text-[#3b82f6]" />
              <span>new</span>
            </button>
          </div>

          <div className="min-h-0 flex-1 space-y-1 overflow-y-auto pt-1">
            <div className="px-2 pb-1 font-mono text-[10px] text-[#667085]">threads</div>
            {threads.map((th) => {
              const active = th.id === activeThread.id;
              return (
                <div
                  key={th.id}
                  className={`group flex items-center gap-1 rounded-xl border px-2.5 py-2 font-mono text-xs transition-colors ${
                    active
                      ? "border-[#3b82f6]/45 bg-[#10192d] text-[#f4f6fa]"
                      : "border-transparent text-[#8e97aa] hover:bg-[#111520] hover:text-[#e4e8f0]"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => {
                      setActiveId(th.id);
                      setMobileRailOpen(false);
                    }}
                    className="min-w-0 flex-1 truncate text-left"
                  >
                    {th.title}
                  </button>
                  {threads.length > 1 && (
                    <button
                      type="button"
                      onClick={() => deleteThread(th.id)}
                      title="Delete thread"
                      className="hidden rounded p-0.5 text-[#667085] hover:text-[#818cf8] group-hover:block"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Bottom Nav + Kinetic Telemetry Sparkline Card */}
        <div className="space-y-2.5 border-t border-[#171b27] pt-3 text-xs">
          <div className="grid grid-cols-2 gap-1.5 text-xs font-medium">
            <Link
              href="/"
              className="flex items-center gap-1.5 rounded-xl border border-[#1a1f2d] bg-[#0e111a] px-2.5 py-1.5 text-[#98a2b6] hover:text-[#f2f4f8]"
            >
              <Home className="h-3 w-3" />
              <span>Home</span>
            </Link>
            <Link
              href="/ide"
              className="flex items-center gap-1.5 rounded-xl border border-[#1a1f2d] bg-[#0e111a] px-2.5 py-1.5 text-[#98a2b6] hover:text-[#f2f4f8]"
            >
              <Layers className="h-3 w-3" />
              <span>Studio</span>
            </Link>
          </div>

          <button
            type="button"
            onClick={() => {
              setSettingsOpen((v) => !v);
              setMobileRailOpen(false);
            }}
            className="flex w-full items-center justify-between rounded-xl px-2.5 py-1.5 text-left text-xs font-medium text-[#98a2b6] hover:bg-[#121622] hover:text-[#f2f4f8]"
          >
            <span className="inline-flex items-center gap-2">
              <Settings className="h-3.5 w-3.5" />
              <span>Settings &amp; Keys</span>
            </span>
          </button>

          <div className="space-y-2 rounded-2xl border border-[#1b2030] bg-[#0d1018] p-3">
            <div className="flex items-center justify-between text-xs">
              <span className="truncate font-medium text-[#dce2ee]">
                {online === null ? "Connecting..." : online ? "Orvima ready" : "Offline"}
              </span>
              <span className={`inline-flex items-center gap-1.5 ${activeEngineTone}`}>
                <span className={`h-1.5 w-1.5 rounded-full ${activeEngineDot}`} />
              </span>
            </div>
            <svg viewBox="0 0 180 22" className="h-5 w-full overflow-visible" aria-hidden="true">
              <path
                d="M0 18 L28 14 L52 16 L80 8 L108 11 L136 4 L162 6 L180 3"
                fill="none"
                stroke="#3b82f6"
                strokeWidth="1.8"
                strokeLinecap="round"
              />
              <circle cx="180" cy="3" r="2.5" fill="#4ec9a0" />
            </svg>
            <div className="flex justify-between font-mono text-[10px] text-[#7c869b]">
              <span className="truncate">{workerGpu ? "5070 · pi" : activeEngineLabel}</span>
              <span>{online ? "connected" : "not connected"}</span>
            </div>
          </div>
        </div>
      </aside>

      {/* Main Studio Workspace */}
      <div
        className="relative flex min-w-0 flex-1 flex-col overflow-hidden"
        style={{
          backgroundImage: "radial-gradient(rgba(255,255,255,0.055) 1px, transparent 1px)",
          backgroundSize: "18px 18px",
        }}
      >
        {/* Minimal Pill Header */}
        <header className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-[#161a26] bg-[#080a10]/90 px-4 text-xs backdrop-blur-md md:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              onClick={() => setMobileRailOpen(true)}
              aria-label="Open menu"
              className="inline-flex items-center gap-1.5 rounded-full border border-[#202638] bg-[#111521] px-2.5 py-1 font-mono text-[11px] text-[#dce2ee] md:hidden"
            >
              <Menu className="h-3.5 w-3.5" />
              <span>menu</span>
            </button>
            <span className="truncate font-mono text-xs text-[#cbd3e1]">{activeThread.title}</span>
            <span
              className={`hidden shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] sm:inline-flex ${
                online === null
                  ? "border-[#23293a] bg-[#10141f] text-[#9aa4b8]"
                  : online
                    ? "border-[#1f3b35] bg-[#0e1f1c] text-[#4ec9a0]"
                    : "border-[#263354] bg-[#13192e] text-[#818cf8]"
              }`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${activeEngineDot}`} />
              <span>{provider === "auto" ? activeEngineLabel : provider}</span>
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={syncBackend}
              title="Refresh models & peers"
              className="rounded-full border border-[#202638] bg-[#111521] p-1.5 text-[#9aa4b8] hover:text-[#f2f4f8]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => {
                setDrawerTab(artifact ? "artifact" : "screen");
                setDrawerOpen((v) => !v);
              }}
              className="inline-flex items-center gap-1.5 rounded-full border border-[#202638] bg-[#111521] px-3 py-1 font-mono text-[11px] text-[#d6dce8] hover:border-[#3b82f6]/45"
            >
              <PanelRight className="h-3.5 w-3.5 text-[#3b82f6]" />
              <span>{drawerOpen ? "hide stage" : "stage"}</span>
            </button>
          </div>
        </header>

        {/* Backend & Keys Drawer */}
        {settingsOpen && (
          <div className="border-b border-[#1a1f2d] bg-[#0c0f18] px-4 py-3 text-xs">
            <div className="mx-auto grid max-w-4xl gap-2 sm:grid-cols-[1.2fr_150px_1fr_1fr_auto]">
              <input
                aria-label="Orvima Backend URL"
                value={backendUrl}
                onChange={(e) => {
                  setBackendUrl(e.target.value);
                  try {
                    localStorage.setItem("orvima_ide_backend", e.target.value);
                  } catch {
                    // ignore
                  }
                }}
                placeholder="http://127.0.0.1:8301"
                className="rounded-xl border border-[#23293a] bg-[#08090f] px-3 py-1.5 font-mono text-[11px] text-[#f2f4f8]"
              />
              <select
                aria-label="Backend Provider"
                value={provider}
                onChange={(e) => setProvider(e.target.value as ProviderChoice)}
                className="rounded-xl border border-[#23293a] bg-[#08090f] px-2.5 py-1.5 font-mono text-[11px] text-[#f2f4f8]"
              >
                <option value="auto">Auto (Bhaasm)</option>
                <option value="bhaasm">Bhaasm</option>
                <option value="pi">Pi Bhaasm LAN</option>
                <option value="ollama">Local Ollama</option>
                <option value="gemini">Gemini</option>
                <option value="claude">Claude</option>
                <option value="openai">OpenAI / Groq</option>
              </select>
              <input
                type="password"
                aria-label="External LLM Key"
                value={providerKey}
                onChange={(e) => {
                  setProviderKey(e.target.value);
                  try {
                    localStorage.setItem("orvima_ide_provider_key", e.target.value);
                  } catch {
                    // ignore
                  }
                }}
                placeholder="Optional AIza.../AQ... / sk-ant-..."
                className="rounded-xl border border-[#23293a] bg-[#08090f] px-3 py-1.5 font-mono text-[11px] text-[#f2f4f8]"
              />
              <input
                type="password"
                aria-label="Owner token or Orvima API key"
                value={orvimaApiKey}
                onChange={(e) => {
                  setOrvimaApiKey(e.target.value);
                  try {
                    localStorage.setItem("orvima_ide_api_key", e.target.value);
                  } catch {
                    // ignore
                  }
                }}
                placeholder="Owner token, or orv_... key"
                className="rounded-xl border border-[#23293a] bg-[#08090f] px-3 py-1.5 font-mono text-[11px] text-[#f2f4f8]"
              />
              <button
                type="button"
                onClick={() => {
                  syncBackend();
                  setSettingsOpen(false);
                }}
                className="rounded-xl bg-[#3b82f6] px-3.5 py-1.5 font-mono text-[11px] font-semibold text-[#f8fafc]"
              >
                apply
              </button>
            </div>
          </div>
        )}

        {/* Messages Stream */}
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-44 pt-6 sm:px-8">
          <div className="mx-auto w-full max-w-4xl space-y-6">
            {activeThread.messages.length === 0 ? (
              <div className="space-y-5 pt-4">
                {/* Hardware Constellation Card with Official Orvima Icon */}
                <div className="space-y-4 rounded-3xl border border-[#1b2131] bg-[#0b0e16]/95 p-6 text-center">
                  <svg viewBox="0 0 460 108" className="mx-auto h-auto w-full max-w-md" aria-hidden="true">
                    <path d="M84 54 L194 54" stroke="#3b82f6" strokeWidth="1.6" strokeDasharray="4 4" />
                    <path d="M266 54 L372 24" stroke="#262e42" strokeWidth="1.5" />
                    <path d="M266 54 L372 54" stroke="#4ec9a0" strokeWidth="1.6" strokeDasharray="4 4" />
                    <path d="M266 54 L372 84" stroke="#262e42" strokeWidth="1.5" />

                    <rect x="14" y="34" width="70" height="40" rx="12" fill="#080a10" stroke="#22293b" />
                    <text x="49" y="52" textAnchor="middle" fill="#eef2f7" fontSize="11" fontFamily="monospace">
                      Bhaasm
                    </text>
                    <text x="49" y="65" textAnchor="middle" fill="#4ec9a0" fontSize="10" fontFamily="monospace">
                      RTX 5070
                    </text>

                    <rect x="196" y="20" width="68" height="68" rx="16" fill="#090a0f" stroke="#1e2433" strokeWidth="2" />
                    <circle cx="230" cy="54" r="17" fill="none" stroke="#3b82f6" strokeWidth="4.5" />
                    <circle cx="230" cy="54" r="5.5" fill="#f2f4f8" />

                    <rect x="372" y="12" width="76" height="24" rx="12" fill="#080a10" stroke="#22293b" />
                    <text x="410" y="28" textAnchor="middle" fill="#eef2f7" fontSize="10.5" fontFamily="monospace">
                      Chrome
                    </text>

                    <rect x="372" y="42" width="76" height="24" rx="12" fill="#080a10" stroke="#4ec9a0" />
                    <text x="410" y="58" textAnchor="middle" fill="#4ec9a0" fontSize="10.5" fontFamily="monospace">
                      Pixel
                    </text>

                    <rect x="372" y="72" width="76" height="24" rx="12" fill="#080a10" stroke="#22293b" />
                    <text x="410" y="88" textAnchor="middle" fill="#eef2f7" fontSize="10.5" fontFamily="monospace">
                      3D CAD
                    </text>
                  </svg>

                  <div className="space-y-1.5">
                    <h1 className="text-xl font-semibold tracking-tight text-[#f4f6fa]">
                      One prompt. Any device. It asks first.
                    </h1>
                    <p className="mx-auto max-w-md text-xs leading-relaxed text-[#8a94a8]">
                      Switch modes cleanly inside the dropdown below—stream local GPU code, build live HTML previews, render 3D CAD, or run Chrome &amp; Android behind SentinelGate.
                    </p>
                  </div>
                </div>

                {/* 3 Visual Bento Starter Cards */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <button
                    type="button"
                    onClick={() =>
                      sendPrompt(
                        "Write a clean FastAPI WebSocket endpoint with JSON heartbeat handling in Python.",
                        "chat"
                      )
                    }
                    className="space-y-3 rounded-2xl border border-[#1c2232] bg-[#0c0f17] p-4 text-left transition-transform hover:-translate-y-0.5 hover:border-[#3b82f6]/50"
                  >
                    <div className="rounded-xl border border-[#1a2030] bg-[#080a10] p-2.5 font-mono text-[11px] text-[#8a94a8]">
                      <div className="text-[#3b82f6]">async def ws():</div>
                      <div>&nbsp;&nbsp;await ws.accept()</div>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-[#f2f4f8]">fast local code</div>
                      <div className="text-[11px] text-[#7c869b]">gpu stream + indented blocks</div>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() =>
                      sendPrompt(
                        "Build a minimal dark-mode Pomodoro timer with start, pause, reset controls in a single self-contained HTML file inside a ```html code block.",
                        "chat"
                      )
                    }
                    className="space-y-3 rounded-2xl border border-[#1c2232] bg-[#0c0f17] p-4 text-left transition-transform hover:-translate-y-0.5 hover:border-[#3b82f6]/50"
                  >
                    <div className="flex items-center justify-between rounded-xl border border-[#1a2030] bg-[#080a10] p-2.5">
                      <svg width="26" height="26" viewBox="0 0 36 36" aria-hidden="true">
                        <circle cx="18" cy="18" r="14" fill="none" stroke="#1e2433" strokeWidth="3" />
                        <circle
                          cx="18"
                          cy="18"
                          r="14"
                          fill="none"
                          stroke="#3b82f6"
                          strokeWidth="3"
                          strokeDasharray="66 88"
                          strokeLinecap="round"
                          transform="rotate(-90 18 18)"
                        />
                      </svg>
                      <span className="font-mono text-xs tabular-nums text-[#eef2f7]">25:00</span>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-[#f2f4f8]">live html stage</div>
                      <div className="text-[11px] text-[#7c869b]">render ui preview side by side</div>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      applyPreset(COMPOSER_PRESETS[1]);
                      sendPrompt("Inspect the current screen and report what window or app is open.", "agent");
                    }}
                    className="space-y-3 rounded-2xl border border-[#1c2232] bg-[#0c0f17] p-4 text-left transition-transform hover:-translate-y-0.5 hover:border-[#4ec9a0]/50"
                  >
                    <div className="flex items-center justify-between rounded-xl border border-[#1a2030] bg-[#080a10] p-2.5 font-mono text-[11px]">
                      <span className="text-[#4ec9a0]">{activePeer}</span>
                      <span className="rounded-full border border-[#3b82f6]/50 px-2 py-0.5 text-[10px] text-[#3b82f6]">
                        gate
                      </span>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-[#f2f4f8]">device autopilot</div>
                      <div className="text-[11px] text-[#7c869b]">chrome / pixel + sentinel hold</div>
                    </div>
                  </button>
                </div>
              </div>
            ) : (
              activeThread.messages.map((m) => (
                <div key={m.id} className="flex w-full flex-col">
                  {m.role === "user" ? (
                    <div className="ml-auto max-w-[75%] rounded-2xl border border-[#3b82f6]/30 bg-transparent px-4 py-2.5 text-sm leading-relaxed text-[#f4f6fa]">
                      {m.content}
                    </div>
                  ) : m.role === "error" ? (
                    <div className="mr-auto max-w-[78%] rounded-2xl border border-[#263354]/60 bg-transparent p-4 text-xs text-[#93c5fd]">
                      <MessageBody content={m.content} onPreviewHtml={openHtmlArtifact} />
                    </div>
                  ) : (
                    <article className="group mr-auto w-full max-w-[78%] space-y-3 rounded-2xl border border-white/10 bg-transparent p-4">
                      {/* Quiet Header + Inline Collapsible Meta Pill */}
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-2 font-mono text-[#cbd3e1]">
                          <span className="h-2 w-2 rounded-full bg-[#3b82f6]" />
                          <span>bhaasm</span>
                        </div>
                        <button
                          type="button"
                          onClick={() => setExpandedPills((p) => ({ ...p, [m.id]: !p[m.id] }))}
                          className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-transparent px-3 py-1 font-mono text-[11px] text-[#8a94a8] hover:border-[#3b82f6]/40 hover:text-[#eef2f7]"
                        >
                          <span className="h-1.5 w-1.5 rounded-full bg-[#4ec9a0]" />
                          <span>
                            {m.model || "local"} · {m.latencyMs ? `${(m.latencyMs / 1000).toFixed(2)}s` : m.ts}
                          </span>
                          {expandedPills[m.id] ? (
                            <ChevronUp className="h-3 w-3" />
                          ) : (
                            <ChevronDown className="h-3 w-3" />
                          )}
                        </button>
                      </div>

                      {expandedPills[m.id] && (
                        <div className="rounded-xl border border-white/10 bg-transparent p-3 font-mono text-[11px] text-[#8a94a8]">
                          <div>backend: {normalizedBackend} · zero telemetry · sent {m.ts}</div>
                        </div>
                      )}

                      {m.content ? (
                        <MessageBody
                          content={m.content}
                          onPreviewHtml={openHtmlArtifact}
                          onOpenStage={() => setDrawerOpen(true)}
                        />
                      ) : (
                        <div className="flex items-center gap-2 py-1 font-mono text-xs text-[#8a94a8]">
                          <span className="h-2 w-2 animate-pulse rounded-full bg-[#3b82f6]" />
                          <span>streaming from {provider === "auto" ? activeEngineLabel : provider}...</span>
                        </div>
                      )}

                      {(m.artifactUrl || m.artifactHtmlUrl) && (
                        <div className="mt-2.5 flex flex-wrap items-center gap-2">
                          {m.artifactUrl && (
                            <button
                              type="button"
                              onClick={async () => {
                                try {
                                  const dlUrl = `${m.artifactUrl}${m.artifactUrl!.includes("?") ? "&" : "?"}download=1`;
                                  const hdrs: Record<string, string> = {};
                                  if (orvimaApiKey.trim()) hdrs["X-API-Key"] = orvimaApiKey.trim();
                                  const res = await fetch(dlUrl, { headers: hdrs });
                                  if (!res.ok) throw new Error(`HTTP ${res.status}`);
                                  const blob = await res.blob();
                                  const objUrl = URL.createObjectURL(blob);
                                  const a = document.createElement("a");
                                  a.href = objUrl;
                                  a.download = m.artifactUrl!.split("/").pop()?.split("?")[0] || "orvima_document.pdf";
                                  document.body.appendChild(a);
                                  a.click();
                                  a.remove();
                                  URL.revokeObjectURL(objUrl);
                                } catch {
                                  window.open(m.artifactUrl, "_blank", "noopener,noreferrer");
                                }
                              }}
                              className="inline-flex items-center gap-1.5 rounded-full bg-[#3b82f6] px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:opacity-90"
                            >
                              Download PDF
                            </button>
                          )}
                          {m.artifactHtmlUrl && (
                            <a
                              href={m.artifactHtmlUrl}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-[#10182b]/80 px-3.5 py-1.5 text-xs font-medium text-[#dbeafe] hover:border-[#3b82f6]/50"
                            >
                              Open Interactive Diagram
                            </a>
                          )}
                        </div>
                      )}
                    </article>
                  )}
                </div>
              ))
            )}
            <div ref={scrollEndRef} />
          </div>
        </div>

        {/* Bottom Floating Frosted Capsule Composer */}
        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 px-4 pb-3.5 pt-10 sm:px-8"
          style={{ background: "linear-gradient(to top, rgba(7, 8, 13, 0.55) 30%, transparent)" }}
        >
          <div className="pointer-events-auto relative mx-auto max-w-[68ch] space-y-2.5">
            {/* Contextual SentinelGate Hold Card (visible ONLY when a mutation waits) */}
            {firstApproval && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#3b82f6]/45 bg-[#0e1018]/60 px-4 py-3 text-xs shadow-[0_12px_36px_rgba(0,0,0,0.45)] backdrop-blur-xl">
                <div className="flex min-w-0 items-center gap-3">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#3b82f6]/40 bg-[#0f172a]">
                    <ShieldAlert className="h-4 w-4 text-[#3b82f6]" />
                  </div>
                  <div className="min-w-0">
                    <div className="font-semibold text-[#f4f6fa]">
                      Orvima needs your OK: {firstApproval.target}
                    </div>
                    <div className="truncate text-[11px] text-[#8a94a8]">{firstApproval.reason}</div>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <button
                    type="button"
                    onClick={() => resolveApproval(firstApproval.id, "deny")}
                    className="rounded-full border border-[#263354] bg-[#13192e] px-3 py-1.5 font-mono text-[11px] font-medium text-[#818cf8]"
                  >
                    Deny
                  </button>
                  <button
                    type="button"
                    onMouseDown={() => startHoldApprove(firstApproval.id)}
                    onMouseUp={cancelHold}
                    onMouseLeave={cancelHold}
                    onTouchStart={() => startHoldApprove(firstApproval.id)}
                    onTouchEnd={cancelHold}
                    onKeyDown={(e) => {
                      if ((e.key === "Enter" || e.key === " ") && !e.repeat) startHoldApprove(firstApproval.id);
                    }}
                    onKeyUp={cancelHold}
                    onBlur={cancelHold}
                    className="relative overflow-hidden rounded-full bg-[#3b82f6] px-4 py-1.5 font-mono text-[11px] font-semibold text-[#f8fafc]"
                  >
                    {holdProgress > 0 && (
                      <span style={{ width: `${holdProgress}%` }} className="absolute inset-y-0 left-0 bg-white/30" />
                    )}
                    <span className="relative z-10">
                      {holdProgress > 0 ? `holding ${holdProgress}%` : "Hold to approve"}
                    </span>
                  </button>
                </div>
              </div>
            )}

            {/* Unified Mode Dropdown Popover */}
            <div ref={popoverRef} className="relative">
              {modeMenuOpen && (
                <div className="absolute bottom-full left-0 z-30 mb-2 w-full space-y-1 rounded-2xl border border-white/10 bg-[#0d1018]/65 p-2 text-xs shadow-2xl backdrop-blur-xl sm:w-80">
                  <div className="px-2.5 py-1 font-mono text-[10px] text-[#7c869b]">select execution mode</div>
                  {COMPOSER_PRESETS.map((preset) => {
                    const active = preset.id === activePresetId;
                    return (
                      <button
                        key={preset.id}
                        type="button"
                        onClick={() => applyPreset(preset)}
                        className={`flex w-full items-center justify-between gap-3 rounded-xl border px-3 py-2 text-left transition-colors ${
                          active
                            ? "border-[#3b82f6]/45 bg-[#101a2e]"
                            : "border-transparent hover:bg-[#131824]"
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-2.5">
                          <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: preset.dot }} />
                          <div className="min-w-0">
                            <div className="font-medium text-[#f4f6fa]">{preset.label}</div>
                            <div className="truncate text-[11px] text-[#848ea3]">{preset.desc}</div>
                          </div>
                        </div>
                        <span className="shrink-0 rounded-full border border-[#22283a] bg-[#080a0f] px-2 py-0.5 font-mono text-[10px] text-[#8a94a8]">
                          {preset.tag}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}

              {/* Wispr-style Voice Pill (Talk / Dictate) */}
              <WisprPill
                backendUrl={normalizedBackend}
                mode={mode}
                activePeer={activePeer}
                provider={provider}
                providerKey={providerKey}
                orvimaApiKey={orvimaApiKey}
                history={wisprHistory}
                onDictation={handleDictation}
                onConversationTurn={({
                  transcript,
                  reply,
                  audioUrl,
                  artifactUrl,
                  artifactHtmlUrl,
                  artifactHtml,
                  artifactTitle,
                  deviceAction,
                  sttMs,
                  llmMs,
                  ttsMs,
                }) => {
                  const ts = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
                  const threadId = activeThread.id;
                  const fullReply = reply || (artifactUrl ? "Done! I've created your PDF with the flow diagram." : "I heard you, but didn't get a reply.");
                  updateThread(threadId, (t) => ({
                    ...t,
                    title: t.messages.length === 0 && transcript ? transcript.slice(0, 42) : t.title,
                    updatedAt: Date.now(),
                    messages: [
                      ...t.messages,
                      ...(transcript
                        ? [
                            {
                              id: `m-${Date.now()}-u`,
                              role: "user" as const,
                              content: transcript,
                              ts,
                            },
                          ]
                        : []),
                      {
                        id: `m-${Date.now()}-a`,
                        role: "assistant" as const,
                        content: fullReply,
                        model: `stt ${Math.round(sttMs || 0)}ms · llm ${Math.round(llmMs || 0)}ms · tts ${Math.round(ttsMs || 0)}ms`,
                        artifactUrl: artifactUrl || undefined,
                        artifactHtmlUrl: artifactHtmlUrl || undefined,
                        ts,
                      },
                    ],
                  }));
                  if (deviceAction) {
                    void syncBackend();
                  }
                  if (artifactHtml || artifactHtmlUrl || artifactUrl) {
                    setArtifact({
                      id: `doc-${Date.now()}`,
                      kind: "html",
                      title: artifactTitle || "Orvima Flow Diagram & PDF",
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
                      title: transcript ? `Voice · ${transcript.slice(0, 32)}` : "Orvima Voice Reply",
                      url: audioUrl,
                    });
                  }
                }}
                onError={handleVoiceError}
              />

              {/* Clean Translucent Capsule Input */}
              <div className="rounded-3xl border border-white/10 bg-[#0e111a]/45 p-3.5 shadow-[0_12px_40px_rgba(0,0,0,0.45)] backdrop-blur-xl focus-within:border-[#3b82f6]/60">
                <textarea
                  ref={composerRef}
                  rows={1}
                  value={input}
                  onChange={(e) => {
                    setInput(e.target.value);
                    e.currentTarget.style.height = "auto";
                    e.currentTarget.style.height = `${Math.min(144, e.currentTarget.scrollHeight)}px`;
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      sendPrompt();
                    }
                  }}
                  placeholder={
                    mode === "agent"
                      ? `Command ${activePeer} (Desktop / Android Daemon)...`
                      : mode === "media"
                        ? `Describe the ${mediaKind.toUpperCase()} asset to render...`
                        : "Drop a prompt, code idea, or phone task..."
                  }
                  className="max-h-36 w-full resize-none bg-transparent px-1 text-sm leading-relaxed text-[#f4f6fa] placeholder-[#646f85] focus:outline-none"
                />

                <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-2.5 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    {/* Single Mode Dropdown Pill */}
                    <button
                      type="button"
                      aria-expanded={modeMenuOpen}
                      onClick={() => setModeMenuOpen((v) => !v)}
                      className="inline-flex items-center gap-2 rounded-full border border-[#3b82f6]/45 bg-[#101a2e]/65 px-3 py-1.5 font-mono text-[11px] font-medium text-[#f4f6fa] backdrop-blur-md hover:opacity-90"
                    >
                      <span
                        className="h-1.5 w-1.5 rounded-full"
                        style={{ backgroundColor: activePreset.dot }}
                      />
                      <span>{activePreset.label}</span>
                      <ChevronDown className="h-3 w-3 text-[#9aa4b8]" />
                    </button>

                    {/* Contextual peer selector ONLY when Device mode active */}
                    {mode === "agent" && (
                      <select
                        aria-label="Remote peer"
                        value={activePeer}
                        onChange={(e) => setActivePeer(e.target.value)}
                        className="max-w-[140px] truncate rounded-full border border-[#23293a] bg-[#080a10] px-2.5 py-1.5 font-mono text-[11px] text-[#4ec9a0]"
                      >
                        {remotePeers.length === 0 && <option value="local:desktop">local:desktop</option>}
                        {remotePeers.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.id}
                          </option>
                        ))}
                      </select>
                    )}

                    {/* Quiet Provider / Checkpoint Selector */}
                    <select
                      aria-label="Model provider or checkpoint"
                      value={provider === "ollama" && selectedModel ? `ollama:${selectedModel}` : provider}
                      onChange={(e) => {
                        const val = e.target.value;
                        if (val.startsWith("ollama:")) {
                          setProvider("ollama");
                          setSelectedModel(val.slice(7));
                        } else {
                          setProvider(val as ProviderChoice);
                          setSelectedModel("");
                        }
                      }}
                      className="max-w-[165px] truncate rounded-full border border-white/10 bg-[#080a10]/50 px-3 py-1.5 text-xs font-medium text-[#9aa4b8] backdrop-blur-md hover:text-[#eef2f7] focus:outline-none"
                    >
                      <option value="auto">Auto · Fastest</option>
                      {ollamaModels.map((om) => (
                        <option key={om} value={`ollama:${om}`}>
                          {om}
                        </option>
                      ))}
                      {ollamaModels.length === 0 && <option value="ollama">Local Ollama</option>}
                      <option value="bhaasm">Bhaasm</option>
                      <option value="pi">Bhaasm · Raspberry Pi</option>
                      <option value="gemini">Gemini 3 Flash</option>
                      <option value="claude">Claude Sonnet</option>
                      <option value="openai">OpenAI / Groq</option>
                    </select>
                  </div>

                  <div className="flex items-center gap-1.5">
                    {input && (
                      <button
                        type="button"
                        onClick={() => setInput("")}
                        title="Clear"
                        className="rounded-full p-1.5 text-[#8a94a8] hover:bg-[#171c29] hover:text-[#eef2f7]"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        setDrawerTab("screen");
                        setDrawerOpen((v) => !v);
                      }}
                      title="Device Screen"
                      className="rounded-full p-1.5 text-[#8a94a8] hover:bg-[#171c29] hover:text-[#eef2f7]"
                    >
                      <Monitor className="h-3.5 w-3.5" />
                    </button>
                    {streaming ? (
                      <button
                        type="button"
                        onClick={stopStreaming}
                        className="inline-flex items-center gap-1.5 rounded-full border border-[#263354] bg-[#13192e] px-3.5 py-1.5 font-mono text-[11px] font-medium text-[#818cf8]"
                      >
                        <Square className="h-3 w-3 fill-current" />
                        <span>stop</span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => sendPrompt()}
                        disabled={!input.trim()}
                        className="inline-flex items-center gap-1.5 rounded-full bg-[#3b82f6] px-4 py-1.5 text-xs font-semibold text-[#f8fafc] transition-opacity hover:opacity-90 disabled:opacity-45"
                      >
                        <span>Send</span>
                        <ArrowUp className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between px-2 text-[11px] text-[#5c667a]">
              <span className="inline-flex items-center gap-1.5">
                <ShieldCheck className="h-3 w-3 text-[#4ec9a0]" />
                <span>
                  {gateStatus === "on"
                    ? "Asks before risky actions"
                    : online
                      ? "Safety check unavailable: add your owner token in settings"
                      : "Not connected"}
                </span>
              </span>
              <span className="hidden sm:inline">Enter to send · Shift+Enter for new line</span>
            </div>
          </div>
        </div>
      </div>

      {/* On-Demand Right Stage Drawer */}
      <PreviewWindow
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        tab={drawerTab}
        onTabChange={setDrawerTab}
        backendUrl={normalizedBackend}
        orvimaApiKey={orvimaApiKey}
        remotePeers={remotePeers}
        activePeer={activePeer}
        onPeerChange={setActivePeer}
        artifact={artifact}
        pendingApprovals={pendingApprovals}
        gateStatus={gateStatus}
        onResolveApproval={resolveApproval}
        onRefresh={() => {
          syncBackend();
          syncApprovals();
        }}
      />
    </div>
  );
}
