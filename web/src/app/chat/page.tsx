"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Bot,
  Check,
  Copy,
  Cpu,
  ExternalLink,
  Home,
  Layers,
  MessageSquare,
  Monitor,
  PanelRight,
  Play,
  Plus,
  RefreshCw,
  Send,
  Settings,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  X,
} from "lucide-react";
import PreviewWindow, { GeneratedArtifact, LiveApproval } from "./PreviewWindow";

type ChatMode = "chat" | "agent" | "media";
type MediaKind = "3d" | "image" | "video" | "voice";
type ProviderChoice = "auto" | "bhaasm" | "pi" | "ollama" | "gemini" | "claude" | "openai";

interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
  ts: string;
  model?: string;
  latencyMs?: number;
  meta?: string;
}

interface ChatThread {
  id: string;
  title: string;
  messages: ChatMessage[];
  updatedAt: number;
}

const DEFAULT_BACKEND =
  typeof process !== "undefined" && process.env.NEXT_PUBLIC_ORVIMA_API_URL
    ? process.env.NEXT_PUBLIC_ORVIMA_API_URL
    : "http://127.0.0.1:8301";

const STORAGE_THREADS = "orvima_chat_threads_v2";

function OrvimaOrbIcon({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" className="shrink-0">
      <circle cx="12" cy="12" r="9.5" stroke="#F5A524" strokeWidth="1.6" strokeOpacity="0.9" />
      <circle cx="12" cy="12" r="5.5" stroke="#F5A524" strokeWidth="1.4" strokeOpacity="0.55" />
      <circle cx="12" cy="12" r="2.2" fill="#F5A524" />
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
          className="rounded border border-[#222838] bg-[#0b0d14] px-1.5 py-0.5 font-mono text-[12px] text-[#f5c26b]"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length >= 4) {
      return (
        <strong key={i} className="font-semibold text-[#f5f7fb]">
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
}: {
  lang: string;
  code: string;
  onPreviewHtml: (html: string) => void;
}) {
  const [copied, setCopied] = useState(false);
  const looksHtml =
    lang === "html" ||
    code.trimStart().startsWith("<!DOCTYPE html") ||
    code.trimStart().startsWith("<html");

  return (
    <div className="my-2.5 overflow-hidden rounded-lg border border-[#1f2535] bg-[#080a0f]">
      <div className="flex items-center justify-between border-b border-[#181d2a] bg-[#0d1018] px-3 py-1.5 text-[11px] text-[#8a94a8]">
        <span className="font-mono uppercase">{lang || "code"}</span>
        <div className="flex items-center gap-2">
          {looksHtml && (
            <button
              type="button"
              onClick={() => onPreviewHtml(code)}
              className="inline-flex items-center gap-1 rounded bg-[#182130] px-2 py-0.5 text-[10px] font-medium text-[#4cc2ff] hover:bg-[#1e2a3d]"
            >
              <Play className="h-2.5 w-2.5" />
              <span>Preview HTML</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              navigator.clipboard?.writeText(code).catch(() => {});
              setCopied(true);
              setTimeout(() => setCopied(false), 1200);
            }}
            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-[#98a2b6] hover:bg-[#171c29] hover:text-[#f2f4f8]"
          >
            {copied ? <Check className="h-3 w-3 text-[#4ec9a0]" /> : <Copy className="h-3 w-3" />}
            <span>{copied ? "Copied" : "Copy"}</span>
          </button>
        </div>
      </div>
      <pre className="overflow-x-auto p-3 font-mono text-[12px] leading-relaxed text-[#dbe2ef]">
        <code>{code}</code>
      </pre>
    </div>
  );
}

function MessageBody({
  content,
  onPreviewHtml,
}: {
  content: string;
  onPreviewHtml: (html: string) => void;
}) {
  const segments = content.split(/(```[\w-]*\n[\s\S]*?```)/g);
  return (
    <div className="space-y-2 text-[14px] leading-relaxed text-[#dce2ee]">
      {segments.map((seg, idx) => {
        if (seg.startsWith("```") && seg.endsWith("```")) {
          const firstNewline = seg.indexOf("\n");
          const lang = firstNewline > 3 ? seg.slice(3, firstNewline).trim() : "";
          const inner = firstNewline >= 0 ? seg.slice(firstNewline + 1, -3).trimEnd() : seg.slice(3, -3);
          return <CodeBlockCard key={idx} lang={lang} code={inner} onPreviewHtml={onPreviewHtml} />;
        }
        const lines = seg.split("\n");
        return (
          <div key={idx} className="space-y-1.5">
            {lines.map((line, li) => {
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
                  <div key={li} className="flex gap-2 pl-1">
                    <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#f5a524]/80" />
                    <span>{renderInlineFormatting(trimmed.slice(2))}</span>
                  </div>
                );
              }
              return <p key={li}>{renderInlineFormatting(line)}</p>;
            })}
          </div>
        );
      })}
    </div>
  );
}

const STARTER_CARDS: {
  title: string;
  subtitle: string;
  mode: ChatMode;
  mediaKind?: MediaKind;
  prompt: string;
}[] = [
  {
    title: "Fast Bhaasm Code & Reasoning",
    subtitle: "Streams directly from local RTX 5070 Bhaasm v2.1 or Raspberry Pi 4B",
    mode: "chat",
    prompt: "Write a clean FastAPI WebSocket endpoint with JSON heartbeat handling in Python.",
  },
  {
    title: "Build Interactive HTML App",
    subtitle: "Generate runnable UI with live sandbox preview in one click",
    mode: "chat",
    prompt:
      "Build a minimal dark-mode Pomodoro timer with start, pause, reset controls in a single self-contained HTML file inside a ```html code block.",
  },
  {
    title: "3D CAD via Forma + RTX 5070",
    subtitle: "Capability-routed CAD generation on the local GPU worker",
    mode: "media",
    mediaKind: "3d",
    prompt: "Design a ventilated Raspberry Pi 4B aluminum enclosure with side mounting tabs",
  },
  {
    title: "Drive Android / Remote Desktop",
    subtitle: "Run Orvima Brain against a connected device behind SentinelGate",
    mode: "agent",
    prompt: "Inspect the current screen and report what window or app is open.",
  },
];

export default function OrvimaChatPage() {
  const [threads, setThreads] = useState<ChatThread[]>([
    { id: "main", title: "New chat", messages: [], updatedAt: Date.now() },
  ]);
  const [activeId, setActiveId] = useState("main");
  const [input, setInput] = useState("");
  const [mode, setMode] = useState<ChatMode>("chat");
  const [mediaKind, setMediaKind] = useState<MediaKind>("3d");
  const [provider, setProvider] = useState<ProviderChoice>("auto");
  const [selectedModel, setSelectedModel] = useState("");
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [providerKey, setProviderKey] = useState("");
  const [orvimaApiKey, setOrvimaApiKey] = useState("");
  const [backendUrl, setBackendUrl] = useState(DEFAULT_BACKEND);
  const [online, setOnline] = useState(false);
  const [activeEngineLabel, setActiveEngineLabel] = useState("Checking background model...");
  const [workerGpu, setWorkerGpu] = useState("");
  const [remotePeers, setRemotePeers] = useState<{ id: string; kind: string; hostname: string; screen: string }[]>([]);
  const [activePeer, setActivePeer] = useState("local:desktop");
  const [pendingApprovals, setPendingApprovals] = useState<LiveApproval[]>([]);
  const [gateStatus, setGateStatus] = useState("on");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<"screen" | "artifact" | "gate">("artifact");
  const [artifact, setArtifact] = useState<GeneratedArtifact | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [holdProgress, setHoldProgress] = useState(0);

  const abortRef = useRef<AbortController | null>(null);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const holdTimerRef = useRef<number | null>(null);
  const holdStartRef = useRef<number>(0);

  const normalizedBackend = useMemo(
    () => backendUrl.trim().replace(/\/+$/, "") || "http://127.0.0.1:8301",
    [backendUrl]
  );

  const activeThread = useMemo(
    () => threads.find((t) => t.id === activeId) || threads[0],
    [threads, activeId]
  );

  // Hydrate persisted threads & settings
  useEffect(() => {
    try {
      const savedBackend = localStorage.getItem("orvima_ide_backend");
      const savedKey = localStorage.getItem("orvima_ide_provider_key");
      const savedOrv = localStorage.getItem("orvima_ide_api_key");
      if (savedBackend) setBackendUrl(savedBackend);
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
      // ignore storage quota errors
    }
  }, [threads]);

  const syncBackend = useCallback(async () => {
    try {
      const [hRes, bRes, pRes, aRes] = await Promise.all([
        fetch(`${normalizedBackend}/api/health`),
        fetch(`${normalizedBackend}/api/brain`).catch(() => null),
        fetch(`${normalizedBackend}/api/remote/peers`).catch(() => null),
        fetch(`${normalizedBackend}/api/approvals`).catch(() => null),
      ]);
      const hJson = await hRes.json().catch(() => ({}));
      const isOk = Boolean(hRes.ok && hJson.ok);
      setOnline(isOk);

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
          setActiveEngineLabel(`${shortModel} · Pi / LAN`);
        } else if (ollamaModel) {
          setActiveEngineLabel(`${ollamaModel} · Ollama`);
        } else {
          setActiveEngineLabel(isOk ? "Backend ready (no local LLM)" : "Backend offline");
        }
      } else if (!isOk) {
        setActiveEngineLabel("Local backend offline (127.0.0.1:8301)");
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

      if (aRes && aRes.ok) {
        const aJson = await aRes.json().catch(() => ({}));
        if (aJson.gate_status) setGateStatus(String(aJson.gate_status));
        const list = Array.isArray(aJson.pending) ? aJson.pending : [];
        setPendingApprovals(
          list.map((item: Record<string, unknown>) => ({
            id: String(item.id || ""),
            tool: String(item.tool || "action"),
            risk: String(item.risk || "outward"),
            reason: String(item.reason || "Awaiting human verification"),
            target: String(
              (item.args as Record<string, unknown> | undefined)?.target ||
                (item.args as Record<string, unknown> | undefined)?.selector ||
                "session"
            ),
          }))
        );
      }
    } catch {
      setOnline(false);
      setActiveEngineLabel("Local backend offline (127.0.0.1:8301)");
    }
  }, [normalizedBackend, activePeer]);

  useEffect(() => {
    syncBackend();
  }, [syncBackend]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [activeThread.messages.length, streaming]);

  function updateThread(id: string, fn: (t: ChatThread) => ChatThread) {
    setThreads((prev) => prev.map((t) => (t.id === id ? fn(t) : t)));
  }

  function newThread() {
    const id = `t-${Date.now().toString(36)}`;
    setThreads((prev) => [{ id, title: "New chat", messages: [], updatedAt: Date.now() }, ...prev]);
    setActiveId(id);
    setInput("");
  }

  function deleteThread(id: string) {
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
      title: "Interactive HTML Preview",
      kind: "html",
      html,
      meta: "sandboxed iframe",
    });
    setDrawerTab("artifact");
    setDrawerOpen(true);
  }

  async function resolveApproval(reqId: string, decision: "approve" | "deny") {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
    await fetch(`${normalizedBackend}/api/approvals/${encodeURIComponent(reqId)}`, {
      method: "POST",
      headers,
      body: JSON.stringify({ decision }),
    }).catch(() => {});
    await syncBackend();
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

    if (!overridePrompt) setInput("");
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
          !m.content.startsWith("(No tokens returned")
      )
      .slice(-10)
      .map((m) => ({ role: m.role, content: m.content }));

    updateThread(threadId, (t) => ({
      ...t,
      title: t.messages.length === 0 ? promptText.slice(0, 40) : t.title,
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
        const res = await fetch(`${normalizedBackend}/api/remote/brain`, {
          method: "POST",
          headers,
          signal: controller.signal,
          body: JSON.stringify({
            peer_id: activePeer,
            goal: promptText,
            provider,
            model: selectedModel,
            max_steps: 8,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || data.error || `HTTP ${res.status}`);
        }
        const out = data.blocked_by_sentinel
          ? `**Held by SentinelGate (${data.risk})**: ${data.reason}\n\nTarget tool: \`${data.tool}\``
          : `${data.summary || data.error || "Completed"} (steps: ${data.steps ?? 0})`;
        updateThread(threadId, (t) => ({
          ...t,
          messages: t.messages.map((m) =>
            m.id === asstId
              ? { ...m, content: out, model: `${activePeer} · Brain` }
              : m
          ),
        }));
        await syncBackend();
        return;
      }

      // Default: Real streaming chat via POST /api/chat/stream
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
            `Backend HTTP ${res.status}. Ensure \`orvima serve --mode real --port 8301\` is running.`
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
          if (evt.error) {
            throw new Error(String(evt.error));
          }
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
          for (const chunk of parts) {
            processSseBlock(chunk);
          }
        }
        if (done) {
          if (buf.trim()) processSseBlock(buf);
          break;
        }
      }

      if (!accum.trim()) {
        // Non-stream JSON safety fallback if SSE stream closed without content tokens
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

      if (!accum.trim()) {
        updateThread(threadId, (t) => ({
          ...t,
          messages: t.messages.map((m) =>
            m.id === asstId
              ? { ...m, content: "(Model returned empty text — try switching to qwen3.5-9b-uncensored or retrying)", model: usedModel, latencyMs }
              : m
          ),
        }));
      } else {
        updateThread(threadId, (t) => ({
          ...t,
          messages: t.messages.map((m) =>
            m.id === asstId ? { ...m, content: accum, model: usedModel || undefined, latencyMs } : m
          ),
        }));
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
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
                content: `Request failed: ${msg}\n\nVerify local backend at \`${normalizedBackend}\` or add a Gemini / Claude key in Settings.`,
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

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#07080d] text-[#eef2f7]">
      {/* Left Sidebar Rail */}
      <aside className="hidden w-[236px] shrink-0 flex-col justify-between border-r border-[#161a26] bg-[#0a0c12] p-3 md:flex">
        <div className="flex min-h-0 flex-1 flex-col gap-3">
          <div className="flex items-center justify-between px-1">
            <Link href="/" className="flex items-center gap-2.5">
              <OrvimaOrbIcon size={19} />
              <span className="text-[15px] font-semibold tracking-tight text-[#f4f6fa]">Orvima Chat</span>
            </Link>
            <span className="rounded border border-[#1d2232] bg-[#11141e] px-1.5 py-0.5 font-mono text-[10px] text-[#7c869b]">
              0.3.0
            </span>
          </div>

          <button
            type="button"
            onClick={newThread}
            className="flex w-full items-center gap-2 rounded-lg border border-[#222839] bg-[#121622] px-3 py-2 text-xs font-medium text-[#e4e8f0] transition-colors hover:border-[#f5a524]/50"
          >
            <Plus className="h-3.5 w-3.5 text-[#f5a524]" />
            <span>New thread</span>
          </button>

          {/* Thread History List */}
          <div className="min-h-0 flex-1 space-y-1 overflow-y-auto pt-1">
            <div className="px-1.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[#667085]">
              Threads
            </div>
            {threads.map((th) => {
              const active = th.id === activeThread.id;
              return (
                <div
                  key={th.id}
                  className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs ${
                    active ? "bg-[#151a27] text-[#f4f6fa]" : "text-[#8e97aa] hover:bg-[#10141f] hover:text-[#e4e8f0]"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => setActiveId(th.id)}
                    className="flex min-w-0 flex-1 items-center gap-2 text-left"
                  >
                    <MessageSquare className={`h-3.5 w-3.5 shrink-0 ${active ? "text-[#f5a524]" : "text-[#667085]"}`} />
                    <span className="truncate">{th.title}</span>
                  </button>
                  {threads.length > 1 && (
                    <button
                      type="button"
                      onClick={() => deleteThread(th.id)}
                      title="Delete thread"
                      className="hidden rounded p-0.5 text-[#667085] hover:text-[#f0645c] group-hover:block"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Navigation & Live Engine Footer */}
        <div className="space-y-2 border-t border-[#161a26] pt-3 text-xs">
          <div className="grid grid-cols-2 gap-1.5">
            <Link
              href="/"
              className="flex items-center gap-1.5 rounded-md border border-[#1a1f2d] bg-[#0e111a] px-2.5 py-1.5 text-[11px] text-[#98a2b6] hover:text-[#f2f4f8]"
            >
              <Home className="h-3 w-3" />
              <span>Home</span>
            </Link>
            <Link
              href="/ide"
              className="flex items-center gap-1.5 rounded-md border border-[#1a1f2d] bg-[#0e111a] px-2.5 py-1.5 text-[11px] text-[#98a2b6] hover:text-[#f2f4f8]"
            >
              <Layers className="h-3 w-3" />
              <span>IDE</span>
            </Link>
          </div>

          <button
            type="button"
            onClick={() => setSettingsOpen((v) => !v)}
            className="flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-[11px] text-[#98a2b6] hover:bg-[#121622] hover:text-[#f2f4f8]"
          >
            <span className="inline-flex items-center gap-2">
              <Settings className="h-3.5 w-3.5" />
              <span>Backend &amp; Keys</span>
            </span>
            <ExternalLink className="h-3 w-3 text-[#667085]" />
          </button>

          <div className="rounded-lg border border-[#1b2030] bg-[#0e111a] p-2.5">
            <div className="flex items-center justify-between text-[11px]">
              <span className="inline-flex items-center gap-1.5 font-medium text-[#dce2ee]">
                <Cpu className="h-3.5 w-3.5 text-[#4ec9a0]" />
                <span>{online ? "Model Ready" : "Offline"}</span>
              </span>
              <span className={`h-2 w-2 rounded-full ${online ? "bg-[#4ec9a0]" : "bg-[#f0645c]"}`} />
            </div>
            <div className="mt-1 truncate font-mono text-[10px] text-[#8a94a8]" title={activeEngineLabel}>
              {activeEngineLabel}
            </div>
            {workerGpu && (
              <div className="mt-0.5 truncate font-mono text-[9px] text-[#5f697e]">{workerGpu}</div>
            )}
          </div>
        </div>
      </aside>

      {/* Main Workspace */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Top Bar */}
        <header className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-[#161a26] bg-[#090b11] px-4 text-xs">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="md:hidden">
              <OrvimaOrbIcon size={16} />
            </span>
            <span className="truncate font-medium text-[#f2f4f8]">{activeThread.title}</span>
            <span
              className={`hidden shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] sm:inline-flex ${
                online
                  ? "border-[#1f3b35] bg-[#0f2420] text-[#4ec9a0]"
                  : "border-[#3a2024] bg-[#211216] text-[#f0645c]"
              }`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${online ? "bg-[#4ec9a0]" : "bg-[#f0645c]"}`} />
              <span>{provider === "auto" ? activeEngineLabel : provider.toUpperCase()}</span>
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={syncBackend}
              title="Refresh backend & models"
              className="rounded-md border border-[#202638] bg-[#111521] p-1.5 text-[#9aa4b8] hover:text-[#f2f4f8]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => {
                setDrawerTab("gate");
                setDrawerOpen((v) => !v);
              }}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#202638] bg-[#111521] px-2.5 py-1 text-[11px] text-[#d6dce8] hover:border-[#f5a524]/45"
            >
              <PanelRight className="h-3.5 w-3.5 text-[#f5a524]" />
              <span className="hidden sm:inline">{drawerOpen ? "Hide Panel" : "Inspector"}</span>
            </button>
          </div>
        </header>

        {/* Settings Drawer */}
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
                className="rounded-md border border-[#23293a] bg-[#08090f] px-2.5 py-1.5 font-mono text-[11px] text-[#f2f4f8]"
              />
              <select
                aria-label="Backend Provider"
                value={provider}
                onChange={(e) => setProvider(e.target.value as ProviderChoice)}
                className="rounded-md border border-[#23293a] bg-[#08090f] px-2 py-1.5 text-[11px] text-[#f2f4f8]"
              >
                <option value="auto">Auto (GPU Bhaasm)</option>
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
                placeholder="Optional AIza.../AQ... / sk-ant-... / sk-..."
                className="rounded-md border border-[#23293a] bg-[#08090f] px-2.5 py-1.5 font-mono text-[11px] text-[#f2f4f8]"
              />
              <input
                type="password"
                aria-label="Orvima API Key"
                value={orvimaApiKey}
                onChange={(e) => {
                  setOrvimaApiKey(e.target.value);
                  try {
                    localStorage.setItem("orvima_ide_api_key", e.target.value);
                  } catch {
                    // ignore
                  }
                }}
                placeholder="Optional orv_... key"
                className="rounded-md border border-[#23293a] bg-[#08090f] px-2.5 py-1.5 font-mono text-[11px] text-[#f2f4f8]"
              />
              <button
                type="button"
                onClick={() => {
                  syncBackend();
                  setSettingsOpen(false);
                }}
                className="rounded-md bg-[#f5a524] px-3 py-1.5 text-[11px] font-semibold text-[#07080d]"
              >
                Apply
              </button>
            </div>
          </div>
        )}

        {/* Messages Area */}
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-6">
          <div className="mx-auto max-w-3xl space-y-6">
            {activeThread.messages.length === 0 ? (
              <div className="space-y-6 pt-6">
                <div className="flex flex-col items-center text-center">
                  <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl border border-[#2a2214] bg-[#14110b]">
                    <OrvimaOrbIcon size={26} />
                  </div>
                  <h1 className="text-xl font-semibold tracking-tight text-[#f4f6fa]">
                    Orvima Chat
                  </h1>
                  <p className="mt-1.5 max-w-md text-xs leading-relaxed text-[#8a94a8]">
                    Powered in the background by{" "}
                    <span className="font-mono text-[#e8ecf4]">{activeEngineLabel}</span>, RTX 5070 Media Worker, and fail-closed SentinelGate.
                  </p>
                </div>

                <div className="grid gap-2.5 sm:grid-cols-2">
                  {STARTER_CARDS.map((card) => (
                    <button
                      key={card.title}
                      type="button"
                      onClick={() => {
                        setMode(card.mode);
                        if (card.mediaKind) setMediaKind(card.mediaKind);
                        sendPrompt(card.prompt, card.mode, card.mediaKind);
                      }}
                      className="rounded-xl border border-[#1c2232] bg-[#0d1018] p-3.5 text-left transition-colors hover:border-[#f5a524]/45 hover:bg-[#111520]"
                    >
                      <div className="flex items-center justify-between gap-2 text-xs font-semibold text-[#f2f4f8]">
                        <span>{card.title}</span>
                        <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#f5a524]" />
                      </div>
                      <p className="mt-1 text-[11px] leading-relaxed text-[#838d9f]">{card.subtitle}</p>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              activeThread.messages.map((m) => (
                <div key={m.id} className="space-y-1.5">
                  {m.role === "user" ? (
                    <div className="ml-auto max-w-xl rounded-2xl rounded-tr-sm border border-[#23293a] bg-[#131723] px-4 py-3 text-sm text-[#f4f6fa]">
                      {m.content}
                    </div>
                  ) : m.role === "error" ? (
                    <div className="rounded-xl border border-[#422026] bg-[#1a0f12] p-4 text-xs text-[#f48b84]">
                      <MessageBody content={m.content} onPreviewHtml={openHtmlArtifact} />
                    </div>
                  ) : (
                    <div className="space-y-2 rounded-2xl border border-[#191e2c] bg-[#0c0f17] p-4">
                      <div className="flex items-center justify-between gap-2 text-[11px] text-[#7c869b]">
                        <span className="inline-flex items-center gap-2">
                          <OrvimaOrbIcon size={14} />
                          <span className="font-medium text-[#cbd3e1]">Bhaasm</span>
                          {m.model && <span className="font-mono text-[#6d778d]">· {m.model}</span>}
                        </span>
                        <span className="font-mono text-[10px]">
                          {m.latencyMs ? `${(m.latencyMs / 1000).toFixed(2)}s · ` : ""}
                          {m.ts}
                        </span>
                      </div>
                      {m.content ? (
                        <MessageBody content={m.content} onPreviewHtml={openHtmlArtifact} />
                      ) : (
                        <div className="flex items-center gap-2 py-1 text-xs text-[#8a94a8]">
                          <span className="h-2 w-2 animate-pulse rounded-full bg-[#f5a524]" />
                          <span>Generating with {provider === "auto" ? activeEngineLabel : provider}...</span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))
            )}
            <div ref={scrollEndRef} />
          </div>
        </div>

        {/* Bottom Composer + Contextual SentinelGate Hold Card */}
        <div className="shrink-0 border-t border-[#161a26] bg-[#090b11] px-4 py-3 sm:px-6">
          <div
            className={`mx-auto grid max-w-3xl gap-3 ${
              firstApproval ? "lg:grid-cols-[1fr_290px]" : "grid-cols-1"
            }`}
          >
            <div className="rounded-2xl border border-[#21273a] bg-[#10131c] p-3 focus-within:border-[#f5a524]/60">
              <textarea
                rows={2}
                value={input}
                onChange={(e) => setInput(e.target.value)}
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
                      ? `Describe the ${mediaKind.toUpperCase()} asset to generate...`
                      : "Message Bhaasm (RTX 5070 / Pi 4B / Gemini / Claude)..."
                }
                className="w-full resize-none bg-transparent px-1 text-sm text-[#f4f6fa] placeholder-[#646f85] focus:outline-none"
              />

              <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-[#191e2c] pt-2 text-[11px]">
                <div className="flex flex-wrap items-center gap-1.5">
                  {(["chat", "media", "agent"] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setMode(m)}
                      className={`rounded-md px-2 py-1 font-medium capitalize transition-colors ${
                        mode === m
                          ? "bg-[#1b2234] text-[#f5a524]"
                          : "text-[#8a94a8] hover:bg-[#151926] hover:text-[#eef2f7]"
                      }`}
                    >
                      {m === "agent" ? "Remote Agent" : m === "media" ? "Media 3D/Img" : "Chat"}
                    </button>
                  ))}

                  {mode === "media" && (
                    <select
                      aria-label="Media kind"
                      value={mediaKind}
                      onChange={(e) => setMediaKind(e.target.value as MediaKind)}
                      className="rounded border border-[#242a3b] bg-[#0a0d14] px-2 py-0.5 font-mono text-[10px] text-[#e4e8f0]"
                    >
                      <option value="3d">3D CAD</option>
                      <option value="image">Image</option>
                      <option value="video">Video</option>
                      <option value="voice">Voice</option>
                    </select>
                  )}

                  {mode === "agent" && (
                    <select
                      aria-label="Remote peer"
                      value={activePeer}
                      onChange={(e) => setActivePeer(e.target.value)}
                      className="rounded border border-[#242a3b] bg-[#0a0d14] px-2 py-0.5 font-mono text-[10px] text-[#e4e8f0]"
                    >
                      {remotePeers.length === 0 && <option value="local:desktop">local:desktop</option>}
                      {remotePeers.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.id}
                        </option>
                      ))}
                    </select>
                  )}

                  <select
                    aria-label="Model provider"
                    value={provider}
                    onChange={(e) => {
                      const v = e.target.value as ProviderChoice;
                      setProvider(v);
                      if (v !== "ollama") setSelectedModel("");
                    }}
                    className="rounded border border-[#202638] bg-[#0c0f17] px-2 py-1 text-[11px] text-[#9aa4b8]"
                  >
                    <option value="auto">Auto (Bhaasm)</option>
                    <option value="bhaasm">Bhaasm</option>
                    <option value="pi">Pi 4B Bhaasm</option>
                    <option value="ollama">Ollama GPU</option>
                    <option value="gemini">Gemini</option>
                    <option value="claude">Claude</option>
                    <option value="openai">OpenAI / Groq</option>
                  </select>

                  {ollamaModels.length > 0 && (provider === "auto" || provider === "ollama" || provider === "bhaasm") && (
                    <select
                      aria-label="Local model checkpoint"
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      className="rounded border border-[#202638] bg-[#0c0f17] px-2 py-1 font-mono text-[10px] text-[#cbd3e1]"
                    >
                      <option value="">Default ({ollamaModels.find((x) => x.includes("bhaasm")) || ollamaModels[0]})</option>
                      {ollamaModels.map((om) => (
                        <option key={om} value={om}>
                          {om}
                        </option>
                      ))}
                    </select>
                  )}
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setDrawerTab("screen");
                      setDrawerOpen((v) => !v);
                    }}
                    title="Live Remote Screen"
                    className="rounded-md p-1.5 text-[#8a94a8] hover:bg-[#171c29] hover:text-[#eef2f7]"
                  >
                    <Monitor className="h-3.5 w-3.5" />
                  </button>
                  {input && (
                    <button
                      type="button"
                      onClick={() => setInput("")}
                      title="Clear input"
                      className="rounded-md p-1.5 text-[#8a94a8] hover:bg-[#171c29] hover:text-[#eef2f7]"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                  {streaming ? (
                    <button
                      type="button"
                      onClick={stopStreaming}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-[#3a2024] bg-[#241317] px-3 py-1.5 text-xs font-medium text-[#f0645c]"
                    >
                      <Square className="h-3 w-3 fill-current" />
                      <span>Stop</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => sendPrompt()}
                      disabled={!input.trim()}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-[#f5a524] px-3.5 py-1.5 text-xs font-semibold text-[#07080d] transition-opacity hover:opacity-90 disabled:opacity-45"
                    >
                      <Send className="h-3 w-3" />
                      <span>Run</span>
                    </button>
                  )}
                </div>
              </div>
            </div>

            {/* Real Pending SentinelGate Hold-to-Approve Card */}
            {firstApproval && (
              <div className="flex flex-col justify-between rounded-2xl border border-[#2c2216] bg-[#12141c] p-3 text-[11px]">
                <div className="space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-[#f5a524]">
                      <Bot className="h-3.5 w-3.5" />
                      <span>SentinelGate approval</span>
                    </span>
                    <span className="rounded bg-[#251814] px-1.5 py-0.5 font-mono text-[10px] text-[#e07c5c]">
                      {firstApproval.risk}
                    </span>
                  </div>
                  <div className="truncate font-mono text-[#e4e8f0]">
                    {firstApproval.tool} · {firstApproval.target}
                  </div>
                  <div className="line-clamp-2 text-[#8a94a8]">{firstApproval.reason}</div>
                </div>
                <div className="mt-2.5 flex gap-1.5">
                  <button
                    type="button"
                    onClick={() => resolveApproval(firstApproval.id, "deny")}
                    className="rounded-md border border-[#3a1f24] bg-[#211216] px-2.5 py-1.5 font-medium text-[#f0645c]"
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
                    onDoubleClick={() => resolveApproval(firstApproval.id, "approve")}
                    className="relative flex-1 overflow-hidden rounded-md border border-[#214b42] bg-[#122b26] py-1.5 font-medium text-[#4ec9a0]"
                  >
                    {holdProgress > 0 && (
                      <span
                        style={{ width: `${holdProgress}%` }}
                        className="absolute inset-y-0 left-0 bg-[#4ec9a0]/30"
                      />
                    )}
                    <span className="relative z-10">
                      {holdProgress > 0 ? `Holding ${holdProgress}%` : "Hold to approve"}
                    </span>
                  </button>
                </div>
              </div>
            )}
          </div>

          <div className="mx-auto mt-1.5 flex max-w-3xl items-center justify-between px-1 text-[10px] text-[#5e687e]">
            <span className="inline-flex items-center gap-1">
              <ShieldCheck className="h-3 w-3 text-[#4ec9a0]" />
              <span>SentinelGate: {gateStatus} · loopback direct chat enabled</span>
            </span>
            <span>Shift+Enter for newline · Enter to send</span>
          </div>
        </div>
      </div>

      {/* Right Contextual Drawer */}
      <PreviewWindow
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        tab={drawerTab}
        onTabChange={setDrawerTab}
        backendUrl={normalizedBackend}
        remotePeers={remotePeers}
        activePeer={activePeer}
        onPeerChange={setActivePeer}
        artifact={artifact}
        pendingApprovals={pendingApprovals}
        gateStatus={gateStatus}
        onResolveApproval={resolveApproval}
        onRefresh={syncBackend}
      />
    </div>
  );
}
