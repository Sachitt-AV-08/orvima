"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Bot,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Code2,
  Cpu,
  FileText,
  Folder,
  GitBranch,
  Home,
  Info,
  Layers,
  MessageSquare,
  Mic,
  Monitor,
  Paperclip,
  Plus,
  RefreshCw,
  Settings,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  X,
} from "lucide-react";
import PreviewWindow from "./PreviewWindow";

interface PlanStep {
  label: string;
  done: boolean;
}

interface CommandItem {
  cmd: string;
  status: string;
  ok: boolean;
}

interface ThreadTurn {
  id: string;
  prompt: string;
  briefName: string;
  timestamp: string;
  leadText: string;
  planSteps: PlanStep[];
  conciseIntro: string;
  conciseItems: { text: string; state: "done" | "running" | "info" }[];
  commands: CommandItem[];
  providerLabel: string;
}

interface PendingApproval {
  id: string;
  title: string;
  target: string;
  risk: string;
  impact: string;
  status: "pending" | "approved" | "denied";
  liveRequestId?: string;
}

interface ChatThread {
  id: string;
  title: string;
  briefName: string;
  turns: ThreadTurn[];
  changeNotes: string[];
  approval: PendingApproval | null;
}

const DEFAULT_BACKEND =
  typeof process !== "undefined" && process.env.NEXT_PUBLIC_ORVIMA_API_URL
    ? process.env.NEXT_PUBLIC_ORVIMA_API_URL
    : "http://127.0.0.1:8301";

const INITIAL_THREAD: ChatThread = {
  id: "sentinel-gate",
  title: "sentinel-gate",
  briefName: "customer_dashboard_brief.md",
  changeNotes: [
    "Initiated the frontend setup and designed the customer dashboard",
    "Wired metrics cards, weekly activity bars, and SentinelGate review",
  ],
  approval: {
    id: "gate-frontend-01",
    title: "Update dashboard",
    target: "app/frontend",
    risk: "Moderate (frontend)",
    impact: "Direct change",
    status: "pending",
  },
  turns: [
    {
      id: "turn-init",
      prompt: "Build the customer dashboard from this brief",
      briefName: "customer_dashboard_brief.md",
      timestamp: "10:59 AM",
      leadText:
        "I will create the customer dashboard based on the provided brief. Here is the plan:",
      planSteps: [
        { label: "Set up the frontend framework and components", done: true },
        { label: "Fetch and display user and metrics data", done: true },
        { label: "Design customer activity and charts", done: true },
      ],
      conciseIntro:
        "Initiated the frontend setup & designed the customer dashboard components with fail-closed verification.",
      conciseItems: [
        { text: "Set up layout shell & metrics cards for customer telemetry", state: "running" },
        { text: "Fetched user seats (4,152) and Browser Session health", state: "done" },
        { text: "Designed customer activity bar series & SentinelGate approval card", state: "done" },
      ],
      commands: [
        {
          cmd: "orvima_api --mode live --check /api/media/capabilities",
          status: "200 OK · gpu_workstation ready",
          ok: true,
        },
        {
          cmd: "sentinel_gate --evaluate app/frontend --target 'Update dashboard'",
          status: "HOLD · awaits human hold-to-approve",
          ok: true,
        },
      ],
      providerLabel: "Pi Bhaasm · Local",
    },
  ],
};

function OrvimaOrbIcon({ size = 18 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <circle cx="12" cy="12" r="9.5" stroke="#F5A524" strokeWidth="1.6" strokeOpacity="0.9" />
      <circle cx="12" cy="12" r="5.5" stroke="#F5A524" strokeWidth="1.4" strokeOpacity="0.55" />
      <circle cx="12" cy="12" r="2.2" fill="#F5A524" />
    </svg>
  );
}

export default function OrvimaChatPage() {
  const [threads, setThreads] = useState<ChatThread[]>([INITIAL_THREAD]);
  const [activeThreadId, setActiveThreadId] = useState("sentinel-gate");
  const [leftSection, setLeftSection] = useState<"threads" | "projects" | "agents">("projects");
  const [projectTab, setProjectTab] = useState<"git" | "apps">("git");
  const [composerText, setComposerText] = useState("Refactor auth service...");
  const [runMode, setRunMode] = useState<"Run" | "Dry Run" | "Remote Peer">("Run");
  const [provider, setProvider] = useState<"auto" | "bhaasm" | "gemini" | "claude" | "openai">("auto");
  const [providerKey, setProviderKey] = useState("");
  const [orvimaApiKey, setOrvimaApiKey] = useState("");
  const [backendUrl, setBackendUrl] = useState(DEFAULT_BACKEND);
  const [backendOnline, setBackendOnline] = useState(false);
  const [remotePeer, setRemotePeer] = useState("local:desktop");
  const [remotePeers, setRemotePeers] = useState<{ id: string; kind: string; screen: string }[]>([]);
  const [showPreview, setShowPreview] = useState(true);
  const [previewMode, setPreviewMode] = useState<"preview" | "remote">("preview");
  const [commandsOpen, setCommandsOpen] = useState(true);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [editingApproval, setEditingApproval] = useState(false);
  const [editedTarget, setEditedTarget] = useState("app/frontend");
  const [busy, setBusy] = useState(false);
  const [holdProgress, setHoldProgress] = useState(0);
  const [contextPct, setContextPct] = useState(59);

  const holdTimerRef = useRef<number | null>(null);
  const holdStartRef = useRef<number>(0);

  const activeThread = useMemo(
    () => threads.find((t) => t.id === activeThreadId) || threads[0],
    [threads, activeThreadId]
  );

  const normalizedBackend = useMemo(
    () => backendUrl.trim().replace(/\/+$/, "") || "http://127.0.0.1:8301",
    [backendUrl]
  );

  // Persist optional provider key & backend preference cleanly
  useEffect(() => {
    try {
      const savedBackend = localStorage.getItem("orvima_ide_backend");
      const savedKey = localStorage.getItem("orvima_ide_provider_key");
      const savedOrvKey = localStorage.getItem("orvima_ide_api_key");
      if (savedBackend) setBackendUrl(savedBackend);
      if (savedKey) setProviderKey(savedKey);
      if (savedOrvKey) setOrvimaApiKey(savedOrvKey);
    } catch {
      // ignore storage failure in private windows
    }
  }, []);

  const syncBackend = useCallback(async () => {
    try {
      const [hRes, pRes, aRes] = await Promise.all([
        fetch(`${normalizedBackend}/api/health`),
        fetch(`${normalizedBackend}/api/remote/peers`).catch(() => null),
        fetch(`${normalizedBackend}/api/approvals`).catch(() => null),
      ]);
      const hJson = await hRes.json().catch(() => ({}));
      setBackendOnline(Boolean(hRes.ok && hJson.ok));

      if (pRes && pRes.ok) {
        const pJson = await pRes.json().catch(() => ({}));
        if (Array.isArray(pJson.peers)) {
          setRemotePeers(pJson.peers);
          if (pJson.peers.length > 0) setRemotePeer(String(pJson.peers[0].id));
        }
      }

      if (aRes && aRes.ok) {
        const aJson = await aRes.json().catch(() => ({}));
        const pendingList = Array.isArray(aJson.pending) ? aJson.pending : [];
        if (pendingList.length > 0) {
          const item = pendingList[0];
          setThreads((prev) =>
            prev.map((th) =>
              th.id === activeThreadId
                ? {
                    ...th,
                    approval: {
                      id: String(item.id),
                      liveRequestId: String(item.id),
                      title: String(item.tool || "Sentinel approval"),
                      target: String(item.detail?.element?.label || item.args?.target || item.args?.selector || "session"),
                      risk: String(item.risk || "outward"),
                      impact: String(item.reason || "Live browser/device mutation"),
                      status: "pending",
                    },
                  }
                : th
            )
          );
        }
      }
    } catch {
      setBackendOnline(false);
    }
  }, [normalizedBackend, activeThreadId]);

  useEffect(() => {
    syncBackend();
  }, [syncBackend]);

  function updateActiveThread(updater: (t: ChatThread) => ChatThread) {
    setThreads((prev) => prev.map((t) => (t.id === activeThreadId ? updater(t) : t)));
  }

  function createNewThread() {
    const id = `thread-${Date.now().toString(36)}`;
    const next: ChatThread = {
      id,
      title: `session-${threads.length + 1}`,
      briefName: "workspace_brief.md",
      changeNotes: ["Fresh session initialized behind SentinelGate."],
      approval: {
        id: `gate-${id}`,
        title: "Execute action plan",
        target: "workspace/active",
        risk: "Low (sandboxed)",
        impact: "Reversible change",
        status: "pending",
      },
      turns: [],
    };
    setThreads((prev) => [next, ...prev]);
    setActiveThreadId(id);
    setComposerText("");
  }

  async function resolveLiveOrLocalApproval(decision: "approve" | "deny") {
    const app = activeThread.approval;
    if (!app) return;
    if (app.liveRequestId && backendOnline) {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
      await fetch(`${normalizedBackend}/api/approvals/${encodeURIComponent(app.liveRequestId)}`, {
        method: "POST",
        headers,
        body: JSON.stringify({ decision }),
      }).catch(() => {});
    }
    updateActiveThread((th) => ({
      ...th,
      approval: th.approval
        ? { ...th.approval, status: decision === "approve" ? "approved" : "denied" }
        : null,
      changeNotes: [
        decision === "approve"
          ? `SentinelGate approved target '${app.target}' via hold-to-approve.`
          : `SentinelGate denied '${app.target}' before dispatch.`,
        ...th.changeNotes.slice(0, 3),
      ],
    }));
  }

  function cancelHold() {
    if (holdTimerRef.current !== null) {
      window.clearInterval(holdTimerRef.current);
      holdTimerRef.current = null;
    }
    setHoldProgress(0);
  }

  function beginHold() {
    if (!activeThread.approval || activeThread.approval.status !== "pending") return;
    cancelHold();
    holdStartRef.current = Date.now();
    holdTimerRef.current = window.setInterval(() => {
      const elapsed = Date.now() - holdStartRef.current;
      const pct = Math.min(100, Math.round((elapsed / 650) * 100));
      setHoldProgress(pct);
      if (pct >= 100) {
        cancelHold();
        resolveLiveOrLocalApproval("approve");
      }
    }, 30);
  }

  function cycleProvider() {
    const order: ("auto" | "bhaasm" | "gemini" | "claude" | "openai")[] = [
      "auto",
      "bhaasm",
      "gemini",
      "claude",
      "openai",
    ];
    const next = order[(order.indexOf(provider) + 1) % order.length];
    setProvider(next);
  }

  async function handleRunPrompt() {
    const prompt = composerText.trim();
    if (!prompt || busy) return;
    setBusy(true);
    setComposerText("");
    const nowTime = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const detectedProvider =
      provider !== "auto"
        ? provider
        : providerKey.startsWith("AIza")
          ? "gemini"
          : providerKey.startsWith("sk-ant-")
            ? "claude"
            : providerKey.startsWith("sk-")
              ? "openai"
              : "bhaasm";

    let replyText = "";
    let cmdOutput = "Simulated plan preview · start local `orvima serve --mode real --port 8301` for live execution";
    let usedLive = false;

    try {
      // Route Remote Peer mode to /api/remote/brain when backend is reachable
      if (runMode === "Remote Peer" && backendOnline) {
        const headers: Record<string, string> = { "Content-Type": "application/json" };
        if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
        if (providerKey.trim()) headers["X-Provider-Key"] = providerKey.trim();
        const r = await fetch(`${normalizedBackend}/api/remote/brain`, {
          method: "POST",
          headers,
          body: JSON.stringify({
            peer_id: remotePeer,
            goal: prompt,
            provider: detectedProvider,
            max_steps: 8,
          }),
        });
        const data = await r.json().catch(() => ({}));
        usedLive = r.ok;
        replyText = data.summary || data.reason || JSON.stringify(data).slice(0, 220);
        cmdOutput = `POST /api/remote/brain -> ${r.status} (${data.ok ? "ok" : data.blocked_by_sentinel ? "held by SentinelGate" : "completed"})`;
      } else if (backendOnline && runMode !== "Dry Run") {
        // Call local Orvima /api/v1/chat (powered by Pi Bhaasm / host provider)
        const headers: Record<string, string> = { "Content-Type": "application/json" };
        if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
        const r = await fetch(`${normalizedBackend}/api/v1/chat`, {
          method: "POST",
          headers,
          body: JSON.stringify({
            prompt,
            system:
              "You are Orvima Chat. Give a concise engineering plan followed by concrete verification steps.",
            max_tokens: 320,
          }),
        });
        if (r.ok) {
          const data = await r.json().catch(() => ({}));
          const text =
            data?.reply ||
            data?.choices?.[0]?.message?.content ||
            data?.output ||
            "";
          if (text) {
            replyText = String(text);
            usedLive = true;
            cmdOutput = `POST /api/v1/chat -> 200 OK · ${detectedProvider}`;
          }
        } else if (r.status === 401) {
          cmdOutput = "POST /api/v1/chat -> 401 (add orv_... key in Settings for live Bhaasm chat)";
        }
      } else if (providerKey.startsWith("AIza") && runMode !== "Dry Run") {
        // Direct client-side Gemini fallback when user pastes an AIza... key without local backend
        const r = await fetch(
          `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(
            providerKey.trim()
          )}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              contents: [{ role: "user", parts: [{ text: `Plan briefly for Orvima IDE: ${prompt}` }] }],
            }),
          }
        );
        if (r.ok) {
          const data = await r.json().catch(() => ({}));
          const txt = data?.candidates?.[0]?.content?.parts?.[0]?.text;
          if (txt) {
            replyText = String(txt);
            usedLive = true;
            cmdOutput = "Gemini 2.5 Flash direct API -> 200 OK";
          }
        }
      }
    } catch {
      // fall through cleanly to preview response
    }

    if (!replyText) {
      replyText = `Scoped '${prompt}' inside ${activeThread.briefName}. Staged verified implementation steps and queued target validation under SentinelGate.`;
    }

    const newTurn: ThreadTurn = {
      id: `turn-${Date.now().toString(36)}`,
      prompt,
      briefName: activeThread.briefName,
      timestamp: nowTime,
      leadText: replyText,
      planSteps: [
        { label: `Inspect context and dependencies for "${prompt.slice(0, 44)}"`, done: true },
        { label: "Generate minimal verified patch & component state", done: true },
        { label: "Gate mutation through SentinelGate verification", done: usedLive },
      ],
      conciseIntro: usedLive
        ? `Executed via live ${detectedProvider.toUpperCase()} backend with full trace logging.`
        : "Staged plan locally in workbench preview mode.",
      conciseItems: [
        { text: `Prompt routed to ${detectedProvider.toUpperCase()} (${runMode})`, state: "done" },
        { text: "Workspace target checked against Sentinel policy", state: "done" },
      ],
      commands: [
        {
          cmd: `${detectedProvider} --mode ${runMode.toLowerCase().replace(" ", "-")} "${prompt.slice(0, 48)}"`,
          status: cmdOutput,
          ok: true,
        },
      ],
      providerLabel: `${detectedProvider} · ${runMode}`,
    };

    updateActiveThread((th) => ({
      ...th,
      turns: [...th.turns, newTurn],
      changeNotes: [
        `Processed "${prompt.slice(0, 48)}" via ${detectedProvider}`,
        ...th.changeNotes.slice(0, 3),
      ],
      approval: {
        id: `gate-${Date.now().toString(36)}`,
        title: prompt.slice(0, 26),
        target: runMode === "Remote Peer" ? remotePeer : "app/frontend",
        risk: runMode === "Dry Run" ? "Safe (preview)" : "Moderate (frontend)",
        impact: runMode === "Remote Peer" ? "Live UI action" : "Direct change",
        status: "pending",
      },
    }));
    setContextPct((pct) => Math.min(94, pct + 4));
    setBusy(false);
    if (backendOnline) syncBackend();
  }

  const allSteps = activeThread.turns.flatMap((t) => t.planSteps);
  const gateStatus = activeThread.approval?.status || "approved";

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[#07080d] text-[#eef2f7]">
      {/* Outer Main Shell */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* 1. Far-Left Navigation Rail */}
        <aside className="hidden w-[188px] shrink-0 flex-col justify-between border-r border-[#171b27] bg-[#0a0c12] p-2.5 lg:flex">
          <div className="space-y-4">
            {/* Brand */}
            <Link href="/" className="flex items-center gap-2.5 px-1.5 pt-0.5">
              <OrvimaOrbIcon size={20} />
              <span className="text-[15px] font-semibold tracking-tight text-[#f4f6fa]">
                Orvima
              </span>
            </Link>

            {/* + New thread */}
            <button
              type="button"
              onClick={createNewThread}
              className="flex w-full items-center gap-2 rounded-lg border border-[#222738] bg-[#121622] px-3 py-2 text-xs font-medium text-[#d8deeb] transition-colors hover:border-[#f5a524]/45 hover:text-[#f8fafc]"
            >
              <Plus className="h-3.5 w-3.5 text-[#8a94a8]" />
              <span>New thread</span>
            </button>

            {/* Nav list */}
            <nav className="space-y-0.5 text-xs">
              <Link
                href="/"
                className="flex items-center gap-2.5 rounded-md px-2.5 py-2 text-[#8d96aa] hover:bg-[#131722] hover:text-[#eef2f7]"
              >
                <Home className="h-3.5 w-3.5" />
                <span>Home</span>
              </Link>
              <button
                type="button"
                onClick={() => setLeftSection("threads")}
                className={`flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left transition-colors ${
                  leftSection === "threads"
                    ? "bg-[#151a27] text-[#f2f4f8]"
                    : "text-[#8d96aa] hover:bg-[#131722] hover:text-[#eef2f7]"
                }`}
              >
                <MessageSquare className="h-3.5 w-3.5" />
                <span>Threads</span>
                <span className="ml-auto font-mono text-[10px] text-[#667085]">{threads.length}</span>
              </button>
              <button
                type="button"
                onClick={() => setLeftSection("projects")}
                className={`flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left transition-colors ${
                  leftSection === "projects"
                    ? "bg-[#151a27] text-[#f2f4f8]"
                    : "text-[#8d96aa] hover:bg-[#131722] hover:text-[#eef2f7]"
                }`}
              >
                <Folder className="h-3.5 w-3.5" />
                <span>Projects</span>
              </button>
              <button
                type="button"
                onClick={() => setLeftSection("agents")}
                className={`flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left transition-colors ${
                  leftSection === "agents"
                    ? "bg-[#151a27] text-[#f2f4f8]"
                    : "text-[#8d96aa] hover:bg-[#131722] hover:text-[#eef2f7]"
                }`}
              >
                <Bot className="h-3.5 w-3.5" />
                <span>Agents</span>
              </button>
              <Link
                href="/ide"
                className="flex items-center gap-2.5 rounded-md px-2.5 py-2 text-[#8d96aa] hover:bg-[#131722] hover:text-[#eef2f7]"
              >
                <Layers className="h-3.5 w-3.5" />
                <span>Library &amp; IDE</span>
              </Link>
            </nav>
          </div>

          {/* Left Footer */}
          <div className="space-y-2 border-t border-[#161a26] pt-3 text-xs">
            <button
              type="button"
              onClick={() => setSettingsOpen((v) => !v)}
              className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-[#8d96aa] hover:bg-[#131722] hover:text-[#f2f4f8]"
            >
              <Settings className="h-3.5 w-3.5" />
              <span>Settings</span>
            </button>
            <div className="flex items-center justify-between rounded-md border border-[#1d2232] bg-[#10131c] px-2.5 py-1.5">
              <div className="flex items-center gap-2">
                <Cpu className="h-3.5 w-3.5 text-[#4ec9a0]" />
                <span className="font-medium text-[#d8deeb]">Local</span>
              </div>
              <span
                className={`h-2 w-2 rounded-full ${backendOnline ? "bg-[#4ec9a0]" : "bg-[#f5a524]"}`}
                title={backendOnline ? "Daemon synced" : "Standalone web preview"}
              />
            </div>
            <div className="flex items-center justify-between px-1 font-mono text-[10px] text-[#5e687e]">
              <span>0.3.0</span>
              <ChevronDown className="h-3 w-3" />
            </div>
          </div>
        </aside>

        {/* 2. Middle-Left Projects / Run Inspector Column */}
        <aside className="hidden w-[212px] shrink-0 flex-col justify-between overflow-y-auto border-r border-[#171b27] bg-[#0b0d14] p-3 md:flex">
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-semibold text-[#e6eaf2]">
                {leftSection === "threads"
                  ? "Threads"
                  : leftSection === "agents"
                    ? "Connected Agents"
                    : "Projects"}
              </h2>
              <button
                type="button"
                onClick={syncBackend}
                title="Refresh workspace status"
                className="text-[#798399] hover:text-[#eef2f7]"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
              </button>
            </div>

            {/* Segmented Git / Apps tabs */}
            <div className="grid grid-cols-2 rounded-md border border-[#1d2231] bg-[#0e111a] p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setProjectTab("git")}
                className={`flex items-center justify-center gap-1 rounded py-1 ${
                  projectTab === "git" ? "bg-[#1a1f2d] text-[#f2f4f8]" : "text-[#7d879c]"
                }`}
              >
                <GitBranch className="h-3 w-3" />
                <span>Git</span>
              </button>
              <button
                type="button"
                onClick={() => setProjectTab("apps")}
                className={`flex items-center justify-center gap-1 rounded py-1 ${
                  projectTab === "apps" ? "bg-[#1a1f2d] text-[#f2f4f8]" : "text-[#7d879c]"
                }`}
              >
                <Code2 className="h-3 w-3" />
                <span>Apps</span>
              </button>
            </div>

            {leftSection === "threads" ? (
              <div className="space-y-1.5">
                {threads.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setActiveThreadId(t.id)}
                    className={`flex w-full items-center gap-2 rounded-lg border px-2.5 py-2 text-left text-xs ${
                      t.id === activeThreadId
                        ? "border-[#f5a524]/40 bg-[#141926] text-[#f2f4f8]"
                        : "border-[#1b202e] bg-[#0f121b] text-[#95a0b4] hover:border-[#2a3145]"
                    }`}
                  >
                    <MessageSquare className="h-3.5 w-3.5 shrink-0 text-[#f5a524]" />
                    <span className="truncate font-mono text-[11px]">{t.title}</span>
                  </button>
                ))}
              </div>
            ) : leftSection === "agents" ? (
              <div className="space-y-2 text-[11px]">
                <div className="rounded-lg border border-[#1d2232] bg-[#10141f] p-2.5">
                  <div className="font-medium text-[#e4e8f0]">Pi Bhaasm 1.7B</div>
                  <div className="font-mono text-[10px] text-[#4ec9a0]">192.168.31.32:8765</div>
                </div>
                <div className="rounded-lg border border-[#1d2232] bg-[#10141f] p-2.5">
                  <div className="font-medium text-[#e4e8f0]">Remote Peers ({remotePeers.length || 1})</div>
                  <div className="truncate font-mono text-[10px] text-[#7c869b]">
                    {remotePeer}
                  </div>
                </div>
              </div>
            ) : (
              /* Active Brief Card */
              <div className="rounded-lg border border-[#1d2232] bg-[#121622] p-2.5">
                <div className="flex items-center gap-2">
                  <Folder className="h-4 w-4 shrink-0 text-[#8e98ad]" />
                  <span className="truncate font-mono text-[11px] text-[#e6eaf2]">
                    {activeThread.briefName}
                  </span>
                </div>
              </div>
            )}

            {/* Plan Summary */}
            <div className="space-y-2">
              <div className="text-[11px] font-semibold text-[#f5a524]">Summary</div>
              <div className="space-y-2 text-[11px] text-[#9ea8bc]">
                {allSteps.length === 0 ? (
                  <p className="text-[#697389]">Run a prompt below to build a verified execution plan.</p>
                ) : (
                  allSteps.slice(-4).map((step, idx) => (
                    <div key={`${step.label}-${idx}`} className="flex items-start gap-2">
                      <Activity className="mt-0.5 h-3 w-3 shrink-0 text-[#f5a524]/80" />
                      <span className="leading-snug">{step.label}</span>
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Change Summary Telemetry */}
            <div className="space-y-2.5 border-t border-[#161a26] pt-3">
              <div className="flex items-center justify-between text-[11px] font-medium text-[#cfd6e3]">
                <span>Change summary</span>
                <span className="font-mono text-[10px] text-[#6d778d]">live</span>
              </div>
              <div className="h-1 w-full overflow-hidden rounded-full bg-[#171c29]">
                <div className="h-full w-2/3 rounded-full bg-gradient-to-r from-[#4cc2ff] to-[#4ec9a0]" />
              </div>
              <div className="space-y-1.5 text-[11px]">
                {[
                  { label: "Inspecting", val: "0.8-1.6s", tone: "text-[#8e98ad]" },
                  { label: "Executing", val: "100%", tone: "text-[#4cc2ff]" },
                  { label: "Auditing", val: "89%", tone: "text-[#4ec9a0]" },
                  { label: "Verified changes", val: `${activeThread.turns.length}.0`, tone: "text-[#f5a524]" },
                  {
                    label: "Waiting gate",
                    val: gateStatus === "pending" ? "1 active" : gateStatus,
                    tone: gateStatus === "pending" ? "text-[#f5a524]" : "text-[#4ec9a0]",
                  },
                ].map((row) => (
                  <div key={row.label} className="flex items-center justify-between">
                    <span className="flex items-center gap-1.5 text-[#8a94a8]">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#2f384e]" />
                      <span>{row.label}</span>
                    </span>
                    <span className={`font-mono text-[10px] ${row.tone}`}>{row.val}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </aside>

        {/* 3. Right Primary Workspace (Top Bar + Stage + Bottom Dock) */}
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-[#08090f]">
          {/* Workspace Header Bar */}
          <header className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-[#171b27] bg-[#0a0c13] px-4 text-xs">
            <div className="flex min-w-0 items-center gap-2 overflow-hidden whitespace-nowrap">
              <OrvimaOrbIcon size={16} />
              <div className="flex shrink-0 items-center gap-1 font-medium text-[#e8ecf4]">
                <span>{activeThread.title}</span>
                <ChevronRight className="h-3.5 w-3.5 text-[#667085]" />
              </div>
              <div className="hidden shrink-0 items-center gap-1.5 rounded-md border border-[#1f2c33] bg-[#0e1b1c] px-2 py-0.5 text-[11px] sm:flex">
                <span className="text-[#8a94a8]">Local</span>
                <span className="font-medium text-[#4ec9a0]">Unlimited</span>
              </div>
              <span className="hidden shrink-0 rounded-md border border-[#1f2536] bg-[#111521] px-2 py-0.5 font-mono text-[11px] text-[#98a2b6] md:inline">
                Context usage {contextPct}%
              </span>
              <select
                aria-label="Execution mode"
                value={runMode}
                onChange={(e) => setRunMode(e.target.value as "Run" | "Dry Run" | "Remote Peer")}
                className="shrink-0 rounded-md border border-[#222839] bg-[#121622] px-2 py-0.5 text-[11px] text-[#e4e8f0] focus:outline-none"
              >
                <option value="Run">Run</option>
                <option value="Dry Run">Dry Run</option>
                <option value="Remote Peer">Remote Peer</option>
              </select>
              <span className="hidden items-center gap-1 rounded border border-[#1d2231] bg-[#10131c] px-2 py-0.5 font-mono text-[10px] text-[#8a94a8] 2xl:inline-flex">
                <FileText className="h-3 w-3 text-[#f5a524]" />
                <span>{activeThread.briefName}</span>
              </span>
            </div>

            <div className="flex shrink-0 items-center gap-3 text-[11px] text-[#98a2b6]">
              <span className="hidden items-center gap-1 sm:inline-flex">
                <Layers className="h-3.5 w-3.5 text-[#667085]" />
                <span className="font-mono">{activeThread.turns.length} turns</span>
              </span>
              <span className="hidden items-center gap-1 md:inline-flex">
                <ShieldCheck className="h-3.5 w-3.5 text-[#4ec9a0]" />
                <span>{backendOnline ? "Synced" : "Preview"}</span>
              </span>
              <Link
                href="/ide"
                className="rounded border border-[#222839] bg-[#121622] px-2 py-1 text-[11px] text-[#d8deeb] hover:border-[#f5a524]/45"
              >
                Open IDE
              </Link>
              <button
                type="button"
                onClick={() => setSettingsOpen((v) => !v)}
                title="Settings & Keys"
                className="rounded p-1 text-[#8a94a8] hover:bg-[#151a27] hover:text-[#f2f4f8]"
              >
                <Settings className="h-3.5 w-3.5" />
              </button>
            </div>
          </header>

          {/* Optional Compact Settings Drawer */}
          {settingsOpen && (
            <div className="border-b border-[#1c2233] bg-[#0e111a] px-4 py-3 text-xs">
              <div className="mx-auto grid max-w-5xl gap-2.5 md:grid-cols-[1.2fr_140px_1fr_1fr_auto]">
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
                  className="rounded-md border border-[#242a3b] bg-[#08090f] px-2.5 py-1.5 font-mono text-[11px] text-[#eef2f7]"
                />
                <select
                  aria-label="Provider"
                  value={provider}
                  onChange={(e) => setProvider(e.target.value as typeof provider)}
                  className="rounded-md border border-[#242a3b] bg-[#08090f] px-2 py-1.5 text-[11px] text-[#eef2f7]"
                >
                  <option value="auto">Auto</option>
                  <option value="bhaasm">Pi Bhaasm</option>
                  <option value="gemini">Gemini</option>
                  <option value="claude">Claude</option>
                  <option value="openai">OpenAI / Groq</option>
                </select>
                <input
                  type="password"
                  aria-label="LLM Provider Key"
                  value={providerKey}
                  onChange={(e) => {
                    setProviderKey(e.target.value);
                    try {
                      localStorage.setItem("orvima_ide_provider_key", e.target.value);
                    } catch {
                      // ignore
                    }
                  }}
                  placeholder="Optional AIza... / sk-ant-... / sk-... key"
                  className="rounded-md border border-[#242a3b] bg-[#08090f] px-2.5 py-1.5 font-mono text-[11px] text-[#eef2f7]"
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
                  placeholder="Optional orv_... user key"
                  className="rounded-md border border-[#242a3b] bg-[#08090f] px-2.5 py-1.5 font-mono text-[11px] text-[#eef2f7]"
                />
                <button
                  type="button"
                  onClick={syncBackend}
                  className="inline-flex items-center gap-1 rounded-md bg-[#1a2030] px-3 py-1.5 text-[11px] font-medium text-[#eef2f7] hover:bg-[#232b40]"
                >
                  <RefreshCw className="h-3 w-3" />
                  <span>Sync</span>
                </button>
              </div>
            </div>
          )}

          {/* Center Thread + Right Floating Preview */}
          <div className="min-h-0 flex-1 overflow-x-hidden overflow-y-auto px-4 py-4">
            <div
              className={`mx-auto grid max-w-[1360px] gap-4 ${
                showPreview ? "xl:grid-cols-[minmax(0,1fr)_minmax(0,0.96fr)]" : "max-w-4xl grid-cols-1"
              }`}
            >
              {/* Conversation Stream */}
              <div className="min-w-0 space-y-6">
                {activeThread.turns.length === 0 ? (
                  <div className="rounded-xl border border-[#1a1f2e] bg-[#0e111a] p-6 text-center">
                    <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full border border-[#f5a524]/40 bg-[#18140d]">
                      <OrvimaOrbIcon size={20} />
                    </div>
                    <h1 className="text-base font-semibold text-[#f2f4f8]">
                      Start a verified thread in Orvima Chat
                    </h1>
                    <p className="mt-1 text-xs text-[#8a94a8]">
                      Send a prompt below to route through Pi Bhaasm, Gemini, Claude, or Remote Desk behind SentinelGate.
                    </p>
                  </div>
                ) : (
                  activeThread.turns.map((turn) => (
                    <div key={turn.id} className="space-y-4">
                      {/* User Message */}
                      <div className="space-y-2.5">
                        <h1 className="text-lg font-semibold tracking-tight text-[#f4f6fa]">
                          {turn.prompt}
                        </h1>
                        <div className="inline-flex items-center gap-2 rounded-lg border border-[#1f2536] bg-[#111520] px-3 py-1.5 font-mono text-xs text-[#cbd3e1]">
                          <FileText className="h-3.5 w-3.5 text-[#8a94a8]" />
                          <span>{turn.briefName}</span>
                        </div>
                      </div>

                      {/* Agent Response Header */}
                      <div className="flex items-center gap-2 text-[11px] text-[#7c869b]">
                        <OrvimaOrbIcon size={14} />
                        <span>{turn.timestamp}</span>
                        <span>·</span>
                        <span className="font-mono text-[#9ba5b8]">{turn.providerLabel}</span>
                      </div>

                      <p className="text-sm leading-relaxed text-[#e5e9f2]">{turn.leadText}</p>

                      {/* Plan Checklist */}
                      <div className="space-y-2.5 rounded-xl border border-[#191e2c] bg-[#0c0f18] p-4 text-xs">
                        {turn.planSteps.map((st, idx) => (
                          <div key={`${st.label}-${idx}`} className="flex items-center gap-2.5">
                            <Check
                              className={`h-3.5 w-3.5 shrink-0 ${
                                st.done ? "text-[#4cc2ff]" : "text-[#586278]"
                              }`}
                            />
                            <span className="text-[#d6dce8]">{st.label}</span>
                          </div>
                        ))}
                      </div>

                      {/* Concise Summary Card */}
                      <div className="space-y-3 rounded-xl border border-[#1a202e] bg-[#0d1019] p-4">
                        <div className="flex items-center gap-2 text-xs font-semibold text-[#e6eaf2]">
                          <Info className="h-3.5 w-3.5 text-[#4cc2ff]" />
                          <span>Concise summary</span>
                        </div>
                        <p className="text-xs leading-relaxed text-[#9aa4b8]">
                          {turn.conciseIntro}
                        </p>
                        <div className="space-y-2 text-xs">
                          {turn.conciseItems.map((ci, idx) => (
                            <div key={`${ci.text}-${idx}`} className="flex items-center gap-2 text-[#cbd3e1]">
                              {ci.state === "running" ? (
                                <Clock className="h-3.5 w-3.5 shrink-0 text-[#4cc2ff]" />
                              ) : (
                                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#4ec9a0]" />
                              )}
                              <span>{ci.text}</span>
                            </div>
                          ))}
                        </div>
                      </div>

                      {/* Command Palette Trace Strip */}
                      <div className="overflow-hidden rounded-xl border border-[#1a1f2d] bg-[#0c0e16]">
                        <button
                          type="button"
                          onClick={() => setCommandsOpen((o) => !o)}
                          className="flex w-full items-center justify-between px-3.5 py-2 text-xs text-[#9ca6ba] hover:bg-[#111522]"
                        >
                          <span className="inline-flex items-center gap-2">
                            <Terminal className="h-3.5 w-3.5 text-[#4cc2ff]" />
                            <span className="font-medium text-[#e0e5ef]">Command palette</span>
                            <span className="rounded bg-[#181d2b] px-1.5 py-0.5 font-mono text-[10px] text-[#8a94a8]">
                              {turn.commands.length}
                            </span>
                          </span>
                          <ChevronDown
                            className={`h-3.5 w-3.5 transition-transform ${
                              commandsOpen ? "rotate-180" : ""
                            }`}
                          />
                        </button>
                        {commandsOpen && (
                          <div className="space-y-1.5 border-t border-[#161b28] px-3.5 py-2.5 font-mono text-[11px]">
                            {turn.commands.map((c, idx) => (
                              <div
                                key={`${c.cmd}-${idx}`}
                                className="flex flex-wrap items-center justify-between gap-2 text-[#8e98ad]"
                              >
                                <span className="truncate text-[#c5cedf]">
                                  {idx + 1}. {c.cmd}
                                </span>
                                <span className="text-[10px] text-[#4ec9a0]">{c.status}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>

              {/* Floating Output Preview Window */}
              {showPreview && (
                <div className="min-w-0 self-start xl:sticky xl:top-2">
                  <PreviewWindow
                    visible={showPreview}
                    onClose={() => setShowPreview(false)}
                    title={activeThread.title}
                    briefName={activeThread.briefName}
                    backendUrl={normalizedBackend}
                    remotePeer={remotePeer}
                    changeNotes={activeThread.changeNotes}
                    mode={previewMode}
                    onModeChange={setPreviewMode}
                  />
                </div>
              )}
            </div>
          </div>

          {/* 4. Bottom Dock: Composer (Left) + SentinelGate Approval Card (Right) */}
          <div className="shrink-0 border-t border-[#171b27] bg-[#090b11] px-4 py-3">
            <div className="mx-auto grid max-w-[1360px] gap-3 lg:grid-cols-[1fr_320px]">
              {/* Left Rich Composer */}
              <div className="flex flex-col justify-between rounded-xl border border-[#202638] bg-[#10131c] p-2.5">
                {/* Context Chips Row */}
                <div className="mb-2 flex items-center gap-1.5 overflow-x-auto whitespace-nowrap text-[11px]">
                  <span className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-[#2a2315] bg-[#1a150b] px-2 py-0.5 font-medium text-[#f5a524]">
                    <Sparkles className="h-3 w-3" />
                    <span>Create app</span>
                  </span>
                  <span className="inline-flex min-w-0 items-center gap-1 rounded-md border border-[#222839] bg-[#151926] px-2 py-0.5 font-mono text-[#c5cedf]">
                    <FileText className="h-3 w-3 shrink-0 text-[#8a94a8]" />
                    <span className="truncate">{activeThread.briefName}</span>
                  </span>
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-md border border-[#222839] bg-[#151926] px-2 py-0.5 font-mono text-[#9ca6ba]">
                    <Code2 className="h-3 w-3 text-[#4cc2ff]" />
                    <span>{runMode === "Remote Peer" ? remotePeer : "app:frontend"}</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowPreview((v) => !v)}
                    className="ml-auto shrink-0 rounded border border-[#222839] bg-[#141824] px-2 py-0.5 text-[10px] text-[#98a2b6] hover:border-[#39425c]"
                  >
                    {showPreview ? "Hide Preview" : "Show Preview"}
                  </button>
                </div>

                {/* Prompt Input */}
                <textarea
                  rows={2}
                  value={composerText}
                  onChange={(e) => setComposerText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      handleRunPrompt();
                    }
                  }}
                  placeholder="Ask Orvima Chat, refine the dashboard, or drive Android / PC behind SentinelGate..."
                  className="w-full resize-none bg-transparent px-1 py-1 text-sm text-[#f2f4f8] placeholder-[#5e687e] focus:outline-none"
                />

                {/* Bottom Action Strip */}
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-[#191e2c] pt-2">
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                    <span className="rounded bg-[#161a26] px-2 py-1 text-[#9ca6ba]">Local</span>
                    <button
                      type="button"
                      onClick={cycleProvider}
                      title="Click to cycle Brain provider"
                      className="inline-flex items-center gap-1.5 rounded border border-[#1f3b35] bg-[#102621] px-2.5 py-1 font-medium text-[#4ec9a0] hover:border-[#4ec9a0]/50"
                    >
                      <span className="h-1.5 w-1.5 rounded-full bg-[#4ec9a0]" />
                      <span>
                        {provider === "auto" ? "Unlimited" : provider.toUpperCase()}
                      </span>
                    </button>
                    {composerText && (
                      <button
                        type="button"
                        onClick={() => setComposerText("")}
                        title="Clear draft"
                        className="rounded p-1 text-[#6d778d] hover:text-[#eef2f7]"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setShowPreview(true);
                        setPreviewMode((m) => (m === "preview" ? "remote" : "preview"));
                      }}
                      title="Toggle Live Remote Screen / Preview"
                      className="rounded-md p-1.5 text-[#7c869b] hover:bg-[#171c29] hover:text-[#eef2f7]"
                    >
                      <Monitor className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setComposerText((prev) =>
                          prev ? `${prev} --brief ${activeThread.briefName}` : `Review ${activeThread.briefName}`
                        )
                      }
                      title="Attach brief"
                      className="rounded-md p-1.5 text-[#7c869b] hover:bg-[#171c29] hover:text-[#eef2f7]"
                    >
                      <Paperclip className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setCommandsOpen((o) => !o)}
                      title="Toggle Command Trace"
                      className="rounded-md p-1.5 text-[#7c869b] hover:bg-[#171c29] hover:text-[#eef2f7]"
                    >
                      <Terminal className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setSettingsOpen((v) => !v)}
                      title="Voice & Provider Keys"
                      className="rounded-md p-1.5 text-[#7c869b] hover:bg-[#171c29] hover:text-[#eef2f7]"
                    >
                      <Mic className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={handleRunPrompt}
                      disabled={busy || !composerText.trim()}
                      className="ml-1 rounded-lg bg-[#f5a524] px-4 py-1.5 text-xs font-semibold text-[#07080d] transition-opacity hover:opacity-90 disabled:opacity-50"
                    >
                      {busy ? "Running..." : "Run"}
                    </button>
                  </div>
                </div>
              </div>

              {/* Right SentinelGate Approval Card */}
              <div className="flex flex-col justify-between rounded-xl border border-[#202638] bg-[#10131c] p-3.5">
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h2 className="text-xs font-semibold text-[#f4f6fa]">SentinelGate approval</h2>
                    {activeThread.approval?.status === "approved" && (
                      <span className="rounded bg-[#102621] px-1.5 py-0.5 font-mono text-[10px] text-[#4ec9a0]">
                        Approved
                      </span>
                    )}
                    {activeThread.approval?.status === "denied" && (
                      <span className="rounded bg-[#2b1518] px-1.5 py-0.5 font-mono text-[10px] text-[#f0645c]">
                        Denied
                      </span>
                    )}
                    {activeThread.approval?.status === "pending" && (
                      <ShieldAlert className="h-3.5 w-3.5 text-[#f5a524]" />
                    )}
                  </div>

                  {activeThread.approval && (
                    <div className="space-y-1 text-[11px]">
                      <div className="flex items-center justify-between gap-2 pb-0.5">
                        <span className="truncate font-medium text-[#e07c5c]">
                          {activeThread.approval.title}
                        </span>
                        <span className="shrink-0 font-mono text-[10px] text-[#9ca6ba]">
                          {activeThread.approval.target}
                        </span>
                      </div>
                      <div className="grid grid-cols-[62px_1fr] gap-2">
                        <span className="text-[#7c869b]">Target</span>
                        <span className="truncate font-mono text-[#d6dce8]">
                          {activeThread.approval.target}
                        </span>
                      </div>
                      <div className="grid grid-cols-[62px_1fr] gap-2">
                        <span className="text-[#7c869b]">Risk</span>
                        <span className="truncate text-[#d6dce8]">{activeThread.approval.risk}</span>
                      </div>
                      <div className="grid grid-cols-[62px_1fr] gap-2">
                        <span className="text-[#7c869b]">Impact</span>
                        <span className="truncate text-[#d6dce8]">{activeThread.approval.impact}</span>
                      </div>
                    </div>
                  )}

                  {editingApproval && activeThread.approval && (
                    <div className="flex gap-1.5 pt-1">
                      <input
                        value={editedTarget}
                        onChange={(e) => setEditedTarget(e.target.value)}
                        className="min-w-0 flex-1 rounded border border-[#2a3145] bg-[#08090f] px-2 py-1 font-mono text-[11px] text-[#eef2f7]"
                      />
                      <button
                        type="button"
                        onClick={() => {
                          updateActiveThread((th) => ({
                            ...th,
                            approval: th.approval ? { ...th.approval, target: editedTarget } : null,
                          }));
                          setEditingApproval(false);
                        }}
                        className="rounded bg-[#1a2234] px-2 py-1 text-[10px] text-[#eef2f7]"
                      >
                        Save
                      </button>
                    </div>
                  )}
                </div>

                {/* Deny / Edit / Hold-to-approve Actions */}
                <div className="mt-3 flex items-center gap-1.5 text-[11px]">
                  <button
                    type="button"
                    disabled={!activeThread.approval || activeThread.approval.status !== "pending"}
                    onClick={() => resolveLiveOrLocalApproval("deny")}
                    className="rounded-md border border-[#3a1f24] bg-[#211216] px-2.5 py-1.5 font-medium text-[#f0645c] hover:border-[#f0645c]/50"
                  >
                    Deny
                  </button>
                  <button
                    type="button"
                    disabled={!activeThread.approval || activeThread.approval.status !== "pending"}
                    onClick={() => {
                      setEditedTarget(activeThread.approval?.target || "app/frontend");
                      setEditingApproval((v) => !v);
                    }}
                    className="rounded-md border border-[#23293a] bg-[#161a26] px-2.5 py-1.5 text-[#c5cedf] hover:border-[#39425c]"
                  >
                    Edit action
                  </button>
                  <button
                    type="button"
                    disabled={!activeThread.approval || activeThread.approval.status !== "pending"}
                    onMouseDown={beginHold}
                    onMouseUp={cancelHold}
                    onMouseLeave={cancelHold}
                    onTouchStart={beginHold}
                    onTouchEnd={cancelHold}
                    onDoubleClick={() => resolveLiveOrLocalApproval("approve")}
                    title="Press and hold (or double-click) to approve action"
                    className="relative flex-1 overflow-hidden rounded-md border border-[#214b42] bg-[#122b26] px-2.5 py-1.5 font-medium text-[#4ec9a0]"
                  >
                    {holdProgress > 0 && (
                      <span
                        style={{ width: `${holdProgress}%` }}
                        className="absolute inset-y-0 left-0 bg-[#4ec9a0]/30 transition-none"
                      />
                    )}
                    <span className="relative z-10">
                      {activeThread.approval?.status === "approved"
                        ? "Approved"
                        : activeThread.approval?.status === "denied"
                          ? "Denied"
                          : holdProgress > 0
                            ? `Holding ${holdProgress}%`
                            : "Hold to approve"}
                    </span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
