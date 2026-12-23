"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Box,
  Check,
  Command,
  Copy,
  Download,
  KeyRound,
  Layers,
  Monitor,
  Play,
  Plus,
  RefreshCw,
  Search,
  Server,
  Shield,
  Smartphone,
  Sparkles,
  Terminal,
  Trash2,
  X,
} from "lucide-react";

type ActivityId = "remote" | "operator" | "android" | "studio" | "keys" | "sentinel" | "install";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

interface UserProfile {
  id: string;
  email: string;
  name: string;
  plan: string;
  max_requests_per_day: number;
  max_media_per_day: number;
}

interface ApiKeyItem {
  id: string;
  key_prefix: string;
  label: string;
  scopes: string;
  requests_today: number;
  media_today: number;
  revoked: boolean;
}

interface UsageSummary {
  day: string;
  requests_today: number;
  media_today: number;
  max_requests_per_day: number;
  max_media_per_day: number;
}

interface ConsoleEntry {
  id: string;
  ts: string;
  method: string;
  path: string;
  status: number | string;
  ms: number;
  summary: string;
}

interface HostCapabilities {
  hostname?: string;
  tier?: string;
  gpu_name?: string;
  vram_free_mb?: number;
  arch?: string;
  modalities?: Record<string, { ready?: boolean; mode?: string }>;
}

const DEFAULT_BACKEND =
  typeof process !== "undefined" && process.env.NEXT_PUBLIC_ORVIMA_API_URL
    ? process.env.NEXT_PUBLIC_ORVIMA_API_URL
    : "http://127.0.0.1:8301";

const ACTIVITY_ITEMS: { id: ActivityId; label: string; tabTitle: string }[] = [
  { id: "remote", label: "Remote Desk", tabTitle: "remote.desk" },
  { id: "operator", label: "Operator", tabTitle: "operator.session" },
  { id: "android", label: "Android", tabTitle: "android.device" },
  { id: "studio", label: "Media & AI", tabTitle: "bhaasm.studio" },
  { id: "keys", label: "Users & Keys", tabTitle: "keys.api" },
  { id: "sentinel", label: "Sentinel", tabTitle: "sentinel.gate" },
  { id: "install", label: "Install", tabTitle: "install.app" },
];

export default function OrvimaWorkbenchPage() {
  const [backendUrl, setBackendUrl] = useState(DEFAULT_BACKEND);
  const [activeView, setActiveView] = useState<ActivityId>("keys");
  const [openTabs, setOpenTabs] = useState<ActivityId[]>(["keys", "studio", "operator"]);
  const [sidebarWidth, setSidebarWidth] = useState(268);
  const [consoleOpen, setConsoleOpen] = useState(true);
  const [consoleHeight, setConsoleHeight] = useState(164);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteQuery, setPaletteQuery] = useState("");
  const [copiedId, setCopiedId] = useState("");

  // PWA install prompt & standalone status
  const [installPrompt, setInstallPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [isInstalled, setIsInstalled] = useState(false);

  // Backend telemetry
  const [healthOk, setHealthOk] = useState(false);
  const [backendMode, setBackendMode] = useState("offline");
  const [brainInfo, setBrainInfo] = useState<{ url?: string; model?: string } | null>(null);
  const [hostCaps, setHostCaps] = useState<HostCapabilities | null>(null);
  const [workerCaps, setWorkerCaps] = useState<HostCapabilities | null>(null);
  const [workerUrl, setWorkerUrl] = useState<string | null>(null);
  const [userStats, setUserStats] = useState<{ users: number; max_users: number } | null>(null);

  // Per-user auth + API key state
  const [authMode, setAuthMode] = useState<"register" | "login">("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [sessionToken, setSessionToken] = useState("");
  const [activeApiKey, setActiveApiKey] = useState("");
  const [userProfile, setUserProfile] = useState<UserProfile | null>(null);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [keys, setKeys] = useState<ApiKeyItem[]>([]);
  const [newKeyLabel, setNewKeyLabel] = useState("cli-agent");
  const [authError, setAuthError] = useState("");
  const [authBusy, setAuthBusy] = useState(false);

  // Media & AI Studio state
  const [studioKind, setStudioKind] = useState<"chat" | "3d" | "image" | "video" | "voice">("3d");
  const [studioPrompt, setStudioPrompt] = useState("Create a 40mm steel flange with a 12mm center bore.");
  const [formaCode, setFormaCode] = useState("flange = pipe(20, 6, 8)");
  const [studioBusy, setStudioBusy] = useState(false);
  const [studioResult, setStudioResult] = useState<Record<string, unknown> | null>(null);

  // Operator & Sentinel state
  const [goalText, setGoalText] = useState("Open example.com and read the heading");
  const [startUrl, setStartUrl] = useState("https://example.com");
  const [sessions, setSessions] = useState<{ id: string; status: string; goal: string }[]>([]);
  const [sentinelTool, setSentinelTool] = useState("browse_click");
  const [sentinelArgs, setSentinelArgs] = useState('{"selector": "button:has-text(\'Delete account\')"}');
  const [sentinelResult, setSentinelResult] = useState<Record<string, unknown> | null>(null);

  // Android phone control state
  const [adbHost, setAdbHost] = useState("");
  const [androidDevice, setAndroidDevice] = useState("");
  const [androidDevices, setAndroidDevices] = useState<
    { serial: string; model: string; state: string; transport?: string; developer_mode_required?: boolean }[]
  >([]);
  const [androidProvider, setAndroidProvider] = useState("auto");
  const [androidApiKey, setAndroidApiKey] = useState("");
  const [androidModel, setAndroidModel] = useState("");
  const [androidGoal, setAndroidGoal] = useState("Open Settings and read Battery percentage");
  const [androidVision, setAndroidVision] = useState(true);
  const [androidBusy, setAndroidBusy] = useState(false);
  const [androidOutput, setAndroidOutput] = useState<Record<string, unknown> | null>(null);
  const [androidElements, setAndroidElements] = useState<{ ref: string; role: string; label: string; clickable: boolean }[]>([]);

  // AnyDesk Remote Desk state
  const [remotePeers, setRemotePeers] = useState<{ id: string; kind: string; hostname: string; transport: string; screen: string }[]>([]);
  const [activePeer, setActivePeer] = useState("local:desktop");
  const [remoteGoal, setRemoteGoal] = useState("Open Settings and read current screen");
  const [remoteTypeText, setRemoteTypeText] = useState("");
  const [remoteStreaming, setRemoteStreaming] = useState(false);
  const [remoteFrameTick, setRemoteFrameTick] = useState(0);
  const [remoteFrameError, setRemoteFrameError] = useState(false);
  const [remoteFrameUrl, setRemoteFrameUrl] = useState("");
  const [remoteBusy, setRemoteBusy] = useState(false);
  const [remoteResult, setRemoteResult] = useState<Record<string, unknown> | null>(null);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);

  const [consoleLogs, setConsoleLogs] = useState<ConsoleEntry[]>([]);
  const paletteInputRef = useRef<HTMLInputElement | null>(null);

  const pushLog = useCallback((method: string, path: string, status: number | string, ms: number, summary: string) => {
    const entry: ConsoleEntry = {
      id: `${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
      ts: new Date().toLocaleTimeString(),
      method,
      path,
      status,
      ms: Math.round(ms),
      summary,
    };
    setConsoleLogs((prev) => [entry, ...prev].slice(0, 40));
  }, []);

  const normalizedBackend = useMemo(() => backendUrl.trim().replace(/\/+$/, ""), [backendUrl]);

  // Restore saved IDE preferences & register PWA service worker
  useEffect(() => {
    try {
      const savedUrl = localStorage.getItem("orvima_ide_backend");
      const savedKey = localStorage.getItem("orvima_ide_api_key");
      const savedTok = localStorage.getItem("orvima_ide_session_token");
      const savedProvKey = localStorage.getItem("orvima_ide_provider_key");
      const isRemoteHost =
        typeof window !== "undefined" &&
        window.location.hostname !== "127.0.0.1" &&
        window.location.hostname !== "localhost";
      const isStaleLocal = savedUrl && /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?\/?$/.test(savedUrl);
      const isStaleTunnel = savedUrl && (savedUrl.includes(".lhr.life") || savedUrl.includes(".serveousercontent.com"));
      if (savedUrl && !isStaleTunnel && !(isRemoteHost && isStaleLocal)) {
        setBackendUrl(savedUrl);
      } else if (isRemoteHost) {
        setBackendUrl("https://api.orvima.in");
      }
      if (savedKey) setActiveApiKey(savedKey);
      if (savedTok) setSessionToken(savedTok);
      if (savedProvKey) setAndroidApiKey(savedProvKey);
    } catch {
      // ignore storage failure in private windows
    }

    if (typeof window !== "undefined") {
      if (window.matchMedia?.("(display-mode: standalone)")?.matches) {
        setIsInstalled(true);
      }
      if ("serviceWorker" in navigator) {
        navigator.serviceWorker.register("/sw.js").catch(() => undefined);
      }
      const handler = (e: Event) => {
        e.preventDefault();
        setInstallPrompt(e as BeforeInstallPromptEvent);
      };
      window.addEventListener("beforeinstallprompt", handler);
      return () => window.removeEventListener("beforeinstallprompt", handler);
    }
    return undefined;
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem("orvima_ide_backend", normalizedBackend);
    } catch {
      // ignore
    }
  }, [normalizedBackend]);

  // Keyboard shortcuts matching Claro Workbench (Ctrl+K palette, Ctrl+J console)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "j") {
        e.preventDefault();
        setConsoleOpen((v) => !v);
      } else if (e.key === "Escape") {
        setPaletteOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (paletteOpen) {
      setPaletteQuery("");
      setTimeout(() => paletteInputRef.current?.focus(), 10);
    }
  }, [paletteOpen]);

  const callApi = useCallback(
    async (path: string, init: RequestInit = {}) => {
      const t0 = performance.now();
      const headers = new Headers(init.headers);
      if (!headers.has("Content-Type") && init.body) {
        headers.set("Content-Type", "application/json");
      }
      if (activeApiKey && !headers.has("X-API-Key")) {
        headers.set("X-API-Key", activeApiKey);
      }
      if (sessionToken && !headers.has("Authorization")) {
        headers.set("Authorization", `Bearer ${sessionToken}`);
      }
      const method = (init.method || "GET").toUpperCase();
      try {
        const res = await fetch(`${normalizedBackend}${path}`, { ...init, headers });
        const data = await res.json().catch(() => ({}));
        pushLog(method, path, res.status, performance.now() - t0, data?.detail || (data?.ok ? "ok" : "error"));
        return { ok: res.ok, status: res.status, data };
      } catch (err) {
        const msg = err instanceof Error ? err.message : "network error";
        pushLog(method, path, "ERR", performance.now() - t0, msg);
        return { ok: false, status: 0, data: { detail: msg } };
      }
    },
    [normalizedBackend, activeApiKey, sessionToken, pushLog]
  );

  // An <img src> cannot send a key, so fetch the frame and show it as a blob.
  useEffect(() => {
    const controller = new AbortController();
    let blobUrl = "";
    fetch(`${normalizedBackend}/api/remote/frame/${encodeURIComponent(activePeer)}?t=${remoteFrameTick}`, {
      headers: activeApiKey ? { "X-API-Key": activeApiKey } : undefined,
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        blobUrl = URL.createObjectURL(await res.blob());
        setRemoteFrameError(false);
        setRemoteFrameUrl(blobUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) setRemoteFrameError(true);
      });
    return () => {
      controller.abort();
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
  }, [normalizedBackend, activePeer, remoteFrameTick, activeApiKey]);

  const refreshBackend = useCallback(async () => {
    const [health, brain, caps, stats, peersRes, adevRes] = await Promise.all([
      callApi("/api/health"),
      callApi("/api/brain"),
      callApi("/api/media/capabilities"),
      callApi("/api/users/stats"),
      callApi("/api/remote/peers"),
      callApi("/api/android/devices"),
    ]);
    setHealthOk(Boolean(health.ok && health.data?.ok));
    setBackendMode(health.ok ? String(health.data?.mode || "live") : "offline");
    if (brain.ok) {
      setBrainInfo(brain.data?.bhaasm || null);
    }
    if (caps.ok) {
      setHostCaps(caps.data?.host || null);
      setWorkerCaps(caps.data?.worker || null);
      setWorkerUrl(caps.data?.worker_url || null);
    }
    if (stats.ok) {
      setUserStats({ users: Number(stats.data?.users || 0), max_users: Number(stats.data?.max_users || 50) });
    }
    if (peersRes.ok && Array.isArray(peersRes.data?.peers)) {
      setRemotePeers(peersRes.data.peers);
    }
    if (adevRes.ok && Array.isArray(adevRes.data?.devices)) {
      setAndroidDevices(adevRes.data.devices);
    }
    if (sessionToken || activeApiKey) {
      const me = await callApi("/api/users/me");
      if (me.ok) {
        setUserProfile(me.data?.user || null);
        setUsage(me.data?.usage || null);
        setKeys(Array.isArray(me.data?.keys) ? me.data.keys : []);
      }
    }
    const sess = await callApi("/api/sessions");
    if (sess.ok && Array.isArray(sess.data?.sessions)) {
      setSessions(sess.data.sessions);
    }
  }, [callApi, sessionToken, activeApiKey]);

  useEffect(() => {
    refreshBackend();
  }, [refreshBackend]);

  function openView(id: ActivityId) {
    setActiveView(id);
    setOpenTabs((prev) => (prev.includes(id) ? prev : [...prev, id]));
  }

  function closeTab(id: ActivityId) {
    setOpenTabs((prev) => {
      const next = prev.filter((t) => t !== id);
      if (next.length === 0) return ["keys"];
      if (activeView === id) setActiveView(next[next.length - 1]);
      return next;
    });
  }

  function copyValue(id: string, value: string) {
    navigator.clipboard?.writeText(value).catch(() => {});
    setCopiedId(id);
    setTimeout(() => setCopiedId(""), 1500);
  }

  const triggerInstall = useCallback(async () => {
    if (installPrompt) {
      await installPrompt.prompt();
      const choice = await installPrompt.userChoice;
      if (choice.outcome === "accepted") {
        setIsInstalled(true);
        setInstallPrompt(null);
      }
      return;
    }
    openView("install");
  }, [installPrompt]);

  async function handleAuthSubmit(e: React.FormEvent) {
    e.preventDefault();
    setAuthError("");
    setAuthBusy(true);
    try {
      const endpoint = authMode === "register" ? "/api/users/register" : "/api/users/login";
      const payload = authMode === "register" ? { email, password, name: displayName } : { email, password };
      const res = await fetch(`${normalizedBackend}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setAuthError(String(data?.detail || "Authentication failed"));
        return;
      }
      const tok = String(data?.session_token || "");
      const rawKey = String(data?.api_key || "");
      if (tok) {
        setSessionToken(tok);
        localStorage.setItem("orvima_ide_session_token", tok);
      }
      if (rawKey) {
        setActiveApiKey(rawKey);
        localStorage.setItem("orvima_ide_api_key", rawKey);
      }
      setUserProfile(data?.user || null);
      if (Array.isArray(data?.keys)) setKeys(data.keys);
      setPassword("");
      pushLog("POST", endpoint, res.status, 0, data?.user?.email || "signed in");
      await refreshBackend();
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Could not reach Orvima API host.");
    } finally {
      setAuthBusy(false);
    }
  }

  async function mintApiKey() {
    if (!sessionToken && !activeApiKey) return;
    const res = await callApi("/api/users/keys", {
      method: "POST",
      body: JSON.stringify({ label: newKeyLabel || "agent", scopes: "browse,brain,media" }),
    });
    if (res.ok && res.data?.api_key) {
      setActiveApiKey(String(res.data.api_key));
      localStorage.setItem("orvima_ide_api_key", String(res.data.api_key));
      await refreshBackend();
    }
  }

  async function revokeKey(keyId: string) {
    const res = await callApi(`/api/users/keys/${encodeURIComponent(keyId)}`, { method: "DELETE" });
    if (res.ok) await refreshBackend();
  }

  async function runStudio() {
    setStudioBusy(true);
    setStudioResult(null);
    try {
      if (studioKind === "chat") {
        const res = await callApi("/api/v1/chat", {
          method: "POST",
          body: JSON.stringify({ prompt: studioPrompt, max_tokens: 320 }),
        });
        setStudioResult(res.data);
      } else {
        const useV1 = Boolean(activeApiKey);
        const path = useV1 ? "/api/v1/media" : "/api/media/generate";
        const res = await callApi(path, {
          method: "POST",
          body: JSON.stringify({
            kind: studioKind,
            prompt: studioPrompt,
            forma_code: studioKind === "3d" ? formaCode : "",
            caller_capabilities: hostCaps,
          }),
        });
        setStudioResult(res.data);
      }
      if (activeApiKey) await refreshBackend();
    } finally {
      setStudioBusy(false);
    }
  }

  async function startSession() {
    const res = await callApi("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ start_url: startUrl, goal: goalText }),
    });
    if (res.ok) await refreshBackend();
  }

  async function dryRunSentinel() {
    let parsed: Record<string, unknown> = {};
    try {
      parsed = JSON.parse(sentinelArgs);
    } catch {
      setSentinelResult({ error: "Invalid JSON arguments" });
      return;
    }
    const res = await callApi("/api/sentinel/evaluate", {
      method: "POST",
      body: JSON.stringify({ tool: sentinelTool, args: parsed, plan: goalText, user_requested: true }),
    });
    setSentinelResult(res.data);
  }

  function renderIcon(id: ActivityId) {
    if (id === "remote") return <Monitor className="h-4 w-4" />;
    if (id === "operator") return <Terminal className="h-4 w-4" />;
    if (id === "android") return <Smartphone className="h-4 w-4" />;
    if (id === "studio") return <Sparkles className="h-4 w-4" />;
    if (id === "keys") return <KeyRound className="h-4 w-4" />;
    if (id === "sentinel") return <Shield className="h-4 w-4" />;
    return <Download className="h-4 w-4" />;
  }

  const refreshRemotePeers = useCallback(async () => {
    const res = await callApi("/api/remote/peers");
    if (res.ok && Array.isArray(res.data?.peers)) {
      setRemotePeers(res.data.peers);
      if (res.data.peers.length > 0 && !res.data.peers.some((p: { id: string }) => p.id === activePeer)) {
        setActivePeer(res.data.peers[0].id);
      }
    }
  }, [callApi, activePeer]);

  useEffect(() => {
    if (!remoteStreaming || activeView !== "remote") return undefined;
    const id = setInterval(() => setRemoteFrameTick((t) => t + 1), 1000);
    return () => clearInterval(id);
  }, [remoteStreaming, activeView]);

  const currentPeerObj = useMemo(
    () => remotePeers.find((p) => p.id === activePeer) || null,
    [remotePeers, activePeer]
  );

  function parsePeerScreen(): [number, number] {
    const raw = String(currentPeerObj?.screen || "1920x1080");
    const m = raw.match(/(\d+)x(\d+)/);
    return m ? [Number(m[1]), Number(m[2])] : [1920, 1080];
  }

  function mapCanvasCoords(e: React.MouseEvent<HTMLImageElement>): [number, number] {
    const rect = e.currentTarget.getBoundingClientRect();
    const [devW, devH] = parsePeerScreen();
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(1, rect.height)));
    return [Math.round(nx * devW), Math.round(ny * devH)];
  }

  async function sendRemoteInput(action: string, params: Record<string, unknown>) {
    const res = await callApi(`/api/remote/input/${encodeURIComponent(activePeer)}`, {
      method: "POST",
      body: JSON.stringify({ action, params }),
    });
    setRemoteResult(res.data);
    setTimeout(() => setRemoteFrameTick((t) => t + 1), 300);
  }

  async function runRemoteBrain() {
    setRemoteBusy(true);
    setRemoteResult(null);
    try {
      const res = await callApi("/api/remote/brain", {
        method: "POST",
        headers: androidApiKey.trim() ? { "X-Provider-Key": androidApiKey.trim() } : {},
        body: JSON.stringify({
          peer_id: activePeer,
          goal: remoteGoal,
          provider: androidProvider,
          model: androidModel.trim(),
          max_steps: 25,
        }),
      });
      setRemoteResult(res.data);
      setRemoteFrameTick((t) => t + 1);
    } finally {
      setRemoteBusy(false);
    }
  }

  async function refreshAndroidDevices() {
    const res = await callApi("/api/android/devices");
    if (res.ok && Array.isArray(res.data?.devices)) {
      setAndroidDevices(res.data.devices);
      if (!androidDevice && res.data.devices[0]?.serial) {
        setAndroidDevice(String(res.data.devices[0].serial));
      }
    }
    setAndroidOutput(res.data);
  }

  async function connectWirelessAdb() {
    if (!adbHost.trim()) return;
    const res = await callApi("/api/android/connect", {
      method: "POST",
      body: JSON.stringify({ host: adbHost.trim() }),
    });
    setAndroidOutput(res.data);
    if (res.ok) await refreshAndroidDevices();
  }

  async function readAndroidTree() {
    const q = androidDevice ? `?device=${encodeURIComponent(androidDevice)}` : "";
    const res = await callApi(`/api/android/snapshot${q}`);
    if (res.ok && Array.isArray(res.data?.elements)) {
      setAndroidElements(res.data.elements);
    }
    setAndroidOutput(res.data);
  }

  async function tapAndroidRef(refId: string) {
    const res = await callApi("/api/android/action", {
      method: "POST",
      body: JSON.stringify({ tool: "android_tap", args: { target: refId }, device: androidDevice }),
    });
    setAndroidOutput(res.data);
  }

  async function runAndroidGoal() {
    setAndroidBusy(true);
    setAndroidOutput(null);
    try {
      const res = await callApi("/api/android/run", {
        method: "POST",
        headers: androidApiKey.trim() ? { "X-Provider-Key": androidApiKey.trim() } : {},
        body: JSON.stringify({
          goal: androidGoal,
          device: androidDevice,
          provider: androidProvider,
          model: androidModel.trim(),
          include_vision: androidVision,
          max_steps: 12,
        }),
      });
      setAndroidOutput(res.data);
    } finally {
      setAndroidBusy(false);
    }
  }

  const startSidebarResize = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    let lastX = e.clientX;
    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - lastX;
      lastX = ev.clientX;
      setSidebarWidth((w) => Math.max(200, Math.min(420, w + dx)));
    };
    const cleanup = () => {
      window.removeEventListener("pointermove", onMove);
      document.body.style.cursor = "";
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", cleanup, { once: true });
    document.body.style.cursor = "col-resize";
  };

  const paletteCommands = useMemo(
    () =>
      [
        { id: "view.remote", label: "Open Remote Desk (AnyDesk + Brain)", group: "View", run: () => openView("remote") },
        { id: "view.keys", label: "Open Users & Per-User API Keys", group: "View", run: () => openView("keys") },
        { id: "view.android", label: "Open Android Phone Control (ADB)", group: "View", run: () => openView("android") },
        { id: "view.studio", label: "Open Bhaasm & Media Studio", group: "View", run: () => openView("studio") },
        { id: "view.operator", label: "Open Browser Operator", group: "View", run: () => openView("operator") },
        { id: "view.sentinel", label: "Open Sentinel Gate Lab", group: "View", run: () => openView("sentinel") },
        { id: "view.install", label: "Install Orvima IDE App", group: "App", run: triggerInstall },
        { id: "api.refresh", label: "Refresh Backend & Capabilities", group: "Runtime", run: refreshBackend },
        { id: "console.toggle", label: "Toggle Bottom API Console (Ctrl+J)", group: "Panel", run: () => setConsoleOpen((v) => !v) },
        { id: "backend.local", label: "Use Localhost (http://127.0.0.1:8301)", group: "Host", run: () => setBackendUrl("http://127.0.0.1:8301") },
      ].filter((c) => {
        const q = paletteQuery.trim().toLowerCase();
        return !q || c.label.toLowerCase().includes(q) || c.group.toLowerCase().includes(q);
      }),
    [paletteQuery, refreshBackend, triggerInstall]
  );

  const effectiveCaps = workerCaps || hostCaps;

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[#090a0f] text-[#e8ebf2]">
      {/* Claro-style 36px TitleBar */}
      <header className="flex h-9 shrink-0 items-center justify-between border-b border-[#1c202e] bg-[#11131c] px-3 text-xs select-none">
        <div className="flex items-center gap-3">
          <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight text-[#f2f4f8]">
            <span className={`h-2.5 w-2.5 rounded-full ${healthOk ? "bg-[#a3e635]" : "bg-[#3b82f6]"}`} />
            <span>Orvima Studio</span>
          </Link>
          <span className="hidden rounded border border-[#242938] bg-[#0c0e15] px-2 py-0.5 font-mono text-[11px] text-[#9aa3b4] sm:inline">
            {backendMode}
          </span>
          {effectiveCaps?.gpu_name && (
            <span className="hidden rounded border border-[#242938] bg-[#0c0e15] px-2 py-0.5 font-mono text-[11px] text-[#c8d0de] md:inline">
              {effectiveCaps.gpu_name}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-1.5 rounded border border-[#242938] bg-[#090a0f] px-2 py-0.5 md:flex">
            <Server className="h-3 w-3 text-[#7a8499]" />
            <input
              aria-label="Backend API URL"
              value={backendUrl}
              onChange={(e) => setBackendUrl(e.target.value)}
              className="w-52 bg-transparent font-mono text-[11px] text-[#d6dce8] focus:outline-none"
              placeholder="https://api.orvima.in or http://127.0.0.1:8301"
            />
          </div>
          <Link
            href="/chat"
            className="inline-flex items-center gap-1 rounded border border-[#242938] bg-[#161a26] px-2.5 py-1 text-[11px] font-medium text-[#d8deeb] hover:border-[#3b82f6]/45"
          >
            <span>Orvima Chat</span>
          </Link>
          <button
            type="button"
            onClick={refreshBackend}
            title="Refresh backend telemetry"
            className="inline-flex items-center gap-1 rounded border border-[#242938] bg-[#161a26] px-2 py-1 text-[11px] text-[#c8d0de] hover:border-[#39425c]"
          >
            <RefreshCw className="h-3 w-3" />
            <span className="hidden sm:inline">Sync</span>
          </button>
          <button
            type="button"
            onClick={() => setPaletteOpen(true)}
            className="inline-flex items-center gap-1.5 rounded border border-[#242938] bg-[#161a26] px-2 py-1 font-mono text-[11px] text-[#c8d0de] hover:border-[#39425c]"
          >
            <Command className="h-3 w-3" />
            <span>Ctrl+K</span>
          </button>
          <button
            type="button"
            onClick={triggerInstall}
            className="inline-flex items-center gap-1 rounded bg-[#3b82f6] px-2.5 py-1 text-[11px] font-semibold text-[#f8fafc] hover:opacity-90"
          >
            <Download className="h-3 w-3" />
            <span>{isInstalled ? "Installed" : "Install IDE"}</span>
          </button>
        </div>
      </header>

      {/* Main Workbench Area */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* 48px Claro ActivityBar */}
        <aside className="flex w-12 shrink-0 flex-col items-center justify-between border-r border-[#1c202e] bg-[#0d0f16] py-2">
          <div className="flex flex-col items-center gap-1">
            {ACTIVITY_ITEMS.map((item) => {
              const active = activeView === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  title={item.label}
                  onClick={() => openView(item.id)}
                  className={`relative flex h-10 w-10 items-center justify-center rounded-md transition-colors ${
                    active ? "bg-[#1a1f2e] text-[#f2f4f8]" : "text-[#7a8499] hover:text-[#c8d0de]"
                  }`}
                >
                  {active && <span className="absolute left-0 top-2 bottom-2 w-0.5 rounded-r bg-[#3b82f6]" />}
                  {renderIcon(item.id)}
                </button>
              );
            })}
          </div>
          <Link
            href="/docs"
            title="Documentation"
            className="flex h-9 w-9 items-center justify-center rounded-md text-[#7a8499] hover:text-[#f2f4f8]"
          >
            <Layers className="h-4 w-4" />
          </Link>
        </aside>

        {/* Resizable Left Explorer / Inspector Sidebar */}
        <aside
          style={{ width: sidebarWidth }}
          className="hidden shrink-0 flex-col overflow-y-auto border-r border-[#1c202e] bg-[#0d0f16] p-3 text-xs md:flex"
        >
          <div className="mb-3 flex items-center justify-between text-[11px] font-medium text-[#8a94a8]">
            <span>Explorer</span>
            <span className="font-mono text-[10px] text-[#687287]">{hostCaps?.tier || "web_client"}</span>
          </div>

          <div className="space-y-3">
            <div className="rounded-lg border border-[#1d2231] bg-[#12151f] p-2.5">
              <div className="mb-1.5 flex items-center justify-between font-medium text-[#d8deeb]">
                <span>Hosted Userbase</span>
                <span className="font-mono text-[11px] text-[#9aa3b4]">
                  {userStats ? `${userStats.users}/${userStats.max_users}` : "0/50"}
                </span>
              </div>
              <p className="text-[11px] text-[#7e889c]">
                {userProfile ? `${userProfile.email} (${userProfile.plan})` : "Not signed in to backend node."}
              </p>
              {usage && (
                <div className="mt-2 space-y-1 font-mono text-[11px] text-[#9aa3b4]">
                  <div className="flex justify-between">
                    <span>Requests</span>
                    <span>
                      {usage.requests_today}/{usage.max_requests_per_day}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span>Media</span>
                    <span>
                      {usage.media_today}/{usage.max_media_per_day}
                    </span>
                  </div>
                </div>
              )}
            </div>

            <div className="rounded-lg border border-[#1d2231] bg-[#12151f] p-2.5">
              <div className="mb-1.5 font-medium text-[#d8deeb]">Compute Modalities</div>
              <div className="space-y-1 font-mono text-[11px]">
                {["text", "3d", "image", "video", "voice"].map((m) => {
                  const mod = effectiveCaps?.modalities?.[m];
                  return (
                    <div key={m} className="flex items-center justify-between text-[#9aa3b4]">
                      <span>{m}</span>
                      <span className={mod?.ready ? "text-[#3fb950]" : "text-[#7a8499]"}>
                        {mod?.mode || (healthOk ? "unavailable" : "standby")}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="rounded-lg border border-[#1d2231] bg-[#12151f] p-2.5">
              <div className="mb-1.5 flex items-center justify-between font-medium text-[#d8deeb]">
                <span>Live Sessions</span>
                <span className="font-mono text-[11px] text-[#9aa3b4]">{sessions.length}</span>
              </div>
              {sessions.length === 0 ? (
                <p className="text-[11px] text-[#7a8499]">No active browser sessions.</p>
              ) : (
                <ul className="space-y-1">
                  {sessions.slice(0, 6).map((s) => (
                    <li key={s.id} className="truncate font-mono text-[11px] text-[#b4bdd0]">
                      {s.id} · {s.status}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </aside>

        {/* Claro Draggable Column Splitter */}
        <div
          onPointerDown={startSidebarResize}
          onDoubleClick={() => setSidebarWidth(268)}
          title="Drag to resize · double-click to reset"
          className="hidden w-1 shrink-0 cursor-col-resize bg-transparent transition-colors hover:bg-[#3b82f6]/60 md:block"
        />

        {/* Center Workbench + Bottom Console */}
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-[#090a0f]">
          {/* TabStrip */}
          <div className="flex h-9 shrink-0 items-center justify-between border-b border-[#1c202e] bg-[#0d0f16] px-2">
            <div className="flex items-center gap-1 overflow-x-auto">
              {openTabs.map((tabId) => {
                const def = ACTIVITY_ITEMS.find((i) => i.id === tabId)!;
                const active = activeView === tabId;
                return (
                  <div
                    key={tabId}
                    className={`flex items-center gap-2 rounded-t border px-2.5 py-1 font-mono text-[11px] ${
                      active
                        ? "border-[#242938] border-b-[#090a0f] bg-[#090a0f] text-[#f2f4f8]"
                        : "border-transparent text-[#7a8499] hover:text-[#c8d0de]"
                    }`}
                  >
                    <button type="button" onClick={() => setActiveView(tabId)}>
                      {def.tabTitle}
                    </button>
                    {openTabs.length > 1 && (
                      <button
                        type="button"
                        aria-label={`Close ${def.tabTitle}`}
                        onClick={() => closeTab(tabId)}
                        className="text-[#6c768a] hover:text-[#f2f4f8]"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
            <button
              type="button"
              onClick={() => setConsoleOpen((v) => !v)}
              className="hidden font-mono text-[11px] text-[#7a8499] hover:text-[#f2f4f8] sm:inline"
            >
              {consoleOpen ? "Hide Console" : "Show Console"}
            </button>
          </div>

          {/* Scrollable Workspace Content */}
          <div className="min-h-0 flex-1 overflow-y-auto p-4 md:p-6">
            {activeView === "remote" && (
              <div className="mx-auto max-w-5xl space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h1 className="text-lg font-semibold text-[#f2f4f8]">Remote desk (AnyDesk + Orvima Brain)</h1>
                    <p className="text-xs text-[#8e97aa]">
                      Click or drag on the live device screen to control manually, or give the goal bar to Orvima&apos;s Brain.
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      value={activePeer}
                      onChange={(e) => {
                        setActivePeer(e.target.value);
                        setRemoteFrameError(false);
                        setRemoteFrameTick((t) => t + 1);
                      }}
                      className="rounded-md border border-[#242938] bg-[#10131c] px-2.5 py-1.5 font-mono text-xs text-[#f2f4f8]"
                    >
                      {remotePeers.length === 0 && <option value="local:desktop">local:desktop</option>}
                      {remotePeers.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.id} ({p.kind} · {p.screen})
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      onClick={refreshRemotePeers}
                      className="rounded-md border border-[#242938] bg-[#161a26] px-2.5 py-1.5 text-xs text-[#d8deeb]"
                    >
                      Scan Fleet
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setRemoteStreaming((s) => !s);
                        setRemoteFrameTick((t) => t + 1);
                      }}
                      className={`rounded-md px-3 py-1.5 text-xs font-semibold ${
                        remoteStreaming ? "bg-[#3fb950] text-[#090a0f]" : "bg-[#3b82f6] text-[#f8fafc]"
                      }`}
                    >
                      {remoteStreaming ? "Live Stream ON" : "Start Live View"}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setRemoteFrameError(false);
                        setRemoteFrameTick((t) => t + 1);
                      }}
                      className="rounded-md border border-[#242938] bg-[#161a26] px-2.5 py-1.5 text-xs text-[#d8deeb]"
                    >
                      Frame
                    </button>
                  </div>
                </div>

                <div className="space-y-2 rounded-xl border border-[#1d2231] bg-[#10131c] p-3">
                  <div className="grid gap-2 lg:grid-cols-[1fr_auto]">
                    <input
                      value={remoteGoal}
                      onChange={(e) => setRemoteGoal(e.target.value)}
                      placeholder="Ask Orvima Brain to control this peer (or use mouse/keyboard directly below)..."
                      className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 text-xs text-[#f2f4f8]"
                    />
                    <button
                      type="button"
                      onClick={runRemoteBrain}
                      disabled={remoteBusy}
                      className="inline-flex items-center justify-center gap-1.5 rounded-md bg-[#3b82f6] px-4 py-2 text-xs font-semibold text-[#f8fafc] disabled:opacity-60"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      <span>{remoteBusy ? "Brain Driving..." : "Let Brain Drive"}</span>
                    </button>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-[160px_160px_1fr_auto]">
                    <select
                      value={androidProvider}
                      onChange={(e) => setAndroidProvider(e.target.value)}
                      className="rounded-md border border-[#242938] bg-[#090a0f] px-2.5 py-1.5 text-xs text-[#f2f4f8]"
                    >
                      <option value="auto">Auto (Key / Bhaasm)</option>
                      <option value="gemini">Gemini</option>
                      <option value="claude">Claude</option>
                      <option value="openai">OpenAI / Groq</option>
                      <option value="bhaasm">Pi Bhaasm</option>
                    </select>
                    <input
                      value={androidModel}
                      onChange={(e) => setAndroidModel(e.target.value)}
                      placeholder="Model override"
                      className="rounded-md border border-[#242938] bg-[#090a0f] px-2.5 py-1.5 font-mono text-xs text-[#f2f4f8]"
                    />
                    <input
                      type="password"
                      value={androidApiKey}
                      onChange={(e) => {
                        setAndroidApiKey(e.target.value);
                        localStorage.setItem("orvima_ide_provider_key", e.target.value);
                      }}
                      placeholder="Provider API key (AIza.../AQ..., sk-ant-..., sk-...) or blank for Bhaasm"
                      className="rounded-md border border-[#242938] bg-[#090a0f] px-2.5 py-1.5 font-mono text-xs text-[#f2f4f8]"
                    />
                    {androidApiKey && (
                      <button
                        type="button"
                        onClick={() => {
                          setAndroidApiKey("");
                          localStorage.removeItem("orvima_ide_provider_key");
                        }}
                        className="rounded-md border border-[#242938] bg-[#161a26] px-2.5 py-1.5 text-xs text-[#9aa3b4]"
                      >
                        Clear
                      </button>
                    )}
                  </div>
                </div>

                <div className="overflow-hidden rounded-xl border border-[#1d2231] bg-[#06070b]">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#181c29] bg-[#0d0f16] px-3 py-2 text-[11px]">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {(["back", "home", "recents", "enter"] as const).map((k) => (
                        <button
                          key={k}
                          type="button"
                          onClick={() => sendRemoteInput("key", { key: k })}
                          className="rounded border border-[#242938] bg-[#141824] px-2 py-1 font-mono text-[#c8d0de] hover:border-[#3b82f6]"
                        >
                          {k}
                        </button>
                      ))}
                      <button
                        type="button"
                        onClick={() => sendRemoteInput("scroll", { delta: 4 })}
                        className="rounded border border-[#242938] bg-[#141824] px-2 py-1 font-mono text-[#c8d0de]"
                      >
                        scroll up
                      </button>
                      <button
                        type="button"
                        onClick={() => sendRemoteInput("scroll", { delta: -4 })}
                        className="rounded border border-[#242938] bg-[#141824] px-2 py-1 font-mono text-[#c8d0de]"
                      >
                        scroll down
                      </button>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <input
                        value={remoteTypeText}
                        onChange={(e) => setRemoteTypeText(e.target.value)}
                        placeholder="Type remotely..."
                        className="w-40 rounded border border-[#242938] bg-[#090a0f] px-2 py-1 text-xs text-[#f2f4f8]"
                      />
                      <button
                        type="button"
                        onClick={() => {
                          if (!remoteTypeText) return;
                          sendRemoteInput("type", { text: remoteTypeText, submit: true });
                          setRemoteTypeText("");
                        }}
                        className="rounded bg-[#1e2436] px-2.5 py-1 text-xs text-[#f2f4f8]"
                      >
                        Send
                      </button>
                    </div>
                  </div>
                  <div className="flex min-h-[320px] flex-col items-center justify-center p-2">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={remoteFrameUrl || undefined}
                      alt={`Live viewport of ${activePeer}`}
                      onLoad={() => setRemoteFrameError(false)}
                      onError={() => setRemoteFrameError(true)}
                      onMouseDown={(e) => {
                        const [x, y] = mapCanvasCoords(e);
                        dragStartRef.current = { x, y };
                      }}
                      onMouseUp={(e) => {
                        const [x, y] = mapCanvasCoords(e);
                        const start = dragStartRef.current;
                        dragStartRef.current = null;
                        if (start && (Math.abs(x - start.x) > 28 || Math.abs(y - start.y) > 28)) {
                          sendRemoteInput("swipe", { x1: start.x, y1: start.y, x2: x, y2: y });
                        } else {
                          sendRemoteInput("click", { x, y });
                        }
                      }}
                      onContextMenu={(e) => {
                        e.preventDefault();
                        const [x, y] = mapCanvasCoords(e);
                        sendRemoteInput("rightclick", { x, y });
                      }}
                      className={`max-h-[62vh] w-auto cursor-crosshair rounded border border-[#1d2231] select-none ${
                        remoteFrameError || !remoteFrameUrl ? "hidden" : "block"
                      }`}
                    />
                    {remoteFrameError && (
                      <div className="max-w-lg space-y-2 rounded-lg border border-[#242938] bg-[#10131c] p-5 text-center text-xs text-[#9aa3b4]">
                        <div className="font-semibold text-[#f2f4f8]">
                          No live screen frame available yet for {activePeer}
                        </div>
                        <p>
                          For a phone (no Developer Mode): install Orvima Daemon APK, allow restricted settings in App Info, enable Accessibility Service, and point WS URL at this server.
                        </p>
                        <p className="font-mono text-[11px] text-[#7c8599]">
                          For another PC/Pi desktop: run <code className="rounded bg-[#090a0f] px-1.5 py-0.5 font-mono text-[#60a5fa]">orvima node --server ws://HOST:8301 --id my-pc</code>
                        </p>
                      </div>
                    )}
                  </div>
                </div>

                {remoteResult && (
                  <pre className="overflow-x-auto rounded-xl border border-[#1d2231] bg-[#0d1017] p-4 font-mono text-[11px] text-[#c8d0de]">
                    {JSON.stringify(remoteResult, null, 2)}
                  </pre>
                )}
              </div>
            )}

            {activeView === "keys" && (
              <div className="mx-auto max-w-4xl space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h1 className="text-lg font-semibold text-[#f2f4f8]">User account and per-user API keys</h1>
                    <p className="text-xs text-[#8e97aa]">
                      Small-userbase multi-tenant keys (<code className="rounded bg-[#090a0f] px-1 py-0.5 font-mono text-[#60a5fa]">orv_...</code>) with daily request and media quota enforcement.
                    </p>
                  </div>
                  <div className="flex rounded-md border border-[#242938] bg-[#11141d] p-0.5 text-xs">
                    <button
                      type="button"
                      onClick={() => setAuthMode("register")}
                      className={`rounded px-3 py-1 ${authMode === "register" ? "bg-[#1d2232] text-[#f2f4f8]" : "text-[#8e97aa]"}`}
                    >
                      Register
                    </button>
                    <button
                      type="button"
                      onClick={() => setAuthMode("login")}
                      className={`rounded px-3 py-1 ${authMode === "login" ? "bg-[#1d2232] text-[#f2f4f8]" : "text-[#8e97aa]"}`}
                    >
                      Sign in
                    </button>
                  </div>
                </div>

                <div className="grid gap-5 lg:grid-cols-2">
                  <form
                    onSubmit={handleAuthSubmit}
                    className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4"
                  >
                    <div className="text-xs font-medium text-[#d8deeb]">
                      {authMode === "register" ? "Create hosted user account" : "Sign in to existing user"}
                    </div>
                    {authMode === "register" && (
                      <input
                        value={displayName}
                        onChange={(e) => setDisplayName(e.target.value)}
                        placeholder="Display name"
                        className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 text-xs text-[#f2f4f8] focus:border-[#3b82f6] focus:outline-none"
                      />
                    )}
                    <input
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="you@orvima.in"
                      className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 text-xs text-[#f2f4f8] focus:border-[#3b82f6] focus:outline-none"
                    />
                    <input
                      type="password"
                      required
                      minLength={6}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Password (min 6 chars)"
                      className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 text-xs text-[#f2f4f8] focus:border-[#3b82f6] focus:outline-none"
                    />
                    {authError && <p className="text-xs text-[#f85149]">{authError}</p>}
                    <button
                      type="submit"
                      disabled={authBusy}
                      className="w-full rounded-md bg-[#3b82f6] px-3 py-2 text-xs font-semibold text-[#f8fafc] hover:opacity-90 disabled:opacity-60"
                    >
                      {authBusy ? "Working..." : authMode === "register" ? "Create account + mint key" : "Sign in"}
                    </button>
                  </form>

                  <div className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-medium text-[#d8deeb]">Active API key</span>
                      {activeApiKey && (
                        <button
                          type="button"
                          onClick={() => copyValue("apikey", activeApiKey)}
                          className="inline-flex items-center gap-1 rounded border border-[#242938] px-2 py-0.5 font-mono text-[11px] text-[#c8d0de]"
                        >
                          {copiedId === "apikey" ? <Check className="h-3 w-3 text-[#3fb950]" /> : <Copy className="h-3 w-3" />}
                          <span>Copy key</span>
                        </button>
                      )}
                    </div>
                    <input
                      value={activeApiKey}
                      onChange={(e) => {
                        setActiveApiKey(e.target.value);
                        localStorage.setItem("orvima_ide_api_key", e.target.value);
                      }}
                      placeholder="orv_... (paste existing or mint on left)"
                      className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 font-mono text-xs text-[#f2f4f8] focus:border-[#3b82f6] focus:outline-none"
                    />
                    <div className="flex gap-2">
                      <input
                        value={newKeyLabel}
                        onChange={(e) => setNewKeyLabel(e.target.value)}
                        placeholder="New key label"
                        className="flex-1 rounded-md border border-[#242938] bg-[#090a0f] px-2.5 py-1.5 text-xs text-[#f2f4f8]"
                      />
                      <button
                        type="button"
                        onClick={mintApiKey}
                        disabled={!sessionToken && !activeApiKey}
                        className="inline-flex items-center gap-1 rounded-md border border-[#2a3145] bg-[#181d2b] px-3 py-1.5 text-xs font-medium text-[#f2f4f8] disabled:opacity-40"
                      >
                        <Plus className="h-3.5 w-3.5" />
                        <span>New key</span>
                      </button>
                    </div>
                    <div className="space-y-1.5 pt-1">
                      {keys.map((k) => (
                        <div
                          key={k.id}
                          className="flex items-center justify-between rounded border border-[#1d2231] bg-[#090a0f] px-2.5 py-1.5 font-mono text-[11px]"
                        >
                          <div className="min-w-0 truncate">
                            <span className="text-[#f2f4f8]">{k.key_prefix}...</span>{" "}
                            <span className="text-[#7a8499]">({k.label})</span>{" "}
                            {k.revoked && <span className="text-[#f85149]">revoked</span>}
                          </div>
                          {!k.revoked && (
                            <button
                              type="button"
                              onClick={() => revokeKey(k.id)}
                              className="text-[#7a8499] hover:text-[#f85149]"
                              title="Revoke key"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                  <div className="mb-2 flex items-center justify-between text-xs font-medium text-[#d8deeb]">
                    <span>Per-user API usage snippet</span>
                    <button
                      type="button"
                      onClick={() =>
                        copyValue(
                          "curl",
                          `curl -X POST "${normalizedBackend}/api/v1/media" -H "X-API-Key: ${
                            activeApiKey || "orv_your_key"
                          }" -H "Content-Type: application/json" -d '{"kind":"3d","prompt":"40mm flange","forma_code":"flange = pipe(20, 6, 8)"}'`
                        )
                      }
                      className="inline-flex items-center gap-1 rounded border border-[#242938] px-2 py-0.5 font-mono text-[11px] text-[#c8d0de]"
                    >
                      {copiedId === "curl" ? <Check className="h-3 w-3 text-[#3fb950]" /> : <Copy className="h-3 w-3" />}
                      <span>Copy curl</span>
                    </button>
                  </div>
                  <pre className="overflow-x-auto rounded-md bg-[#090a0f] p-3 font-mono text-[11px] text-[#c4ccdc]">
                    {`curl -X POST "${normalizedBackend}/api/v1/media" \\\n  -H "X-API-Key: ${
                      activeApiKey || "orv_your_key"
                    }" \\\n  -H "Content-Type: application/json" \\\n  -d '{"kind":"3d","prompt":"40mm flange","forma_code":"flange = pipe(20, 6, 8)"}'`}
                  </pre>
                </div>
              </div>
            )}

            {activeView === "android" && (
              <div className="mx-auto max-w-4xl space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h1 className="text-lg font-semibold text-[#f2f4f8]">Android phone control (ADB + any LLM key)</h1>
                    <p className="text-xs text-[#8e97aa]">
                      Drive an attached USB or wireless ADB Android phone using Gemini, Claude, OpenAI, or Bhaasm behind Sentinel.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={refreshAndroidDevices}
                    className="inline-flex items-center gap-1 rounded border border-[#242938] bg-[#161a26] px-3 py-1.5 text-xs text-[#d8deeb]"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    <span>Scan ADB devices</span>
                  </button>
                </div>

                <div className="grid gap-4 lg:grid-cols-2">
                  <div className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                    <div className="text-xs font-medium text-[#d8deeb]">No-Dev-Mode Accessibility Daemon (AOD-style) or ADB</div>
                    <div className="rounded border border-[#1d2231] bg-[#090a0f] px-3 py-2 font-mono text-[11px] text-[#b4bdd0]">
                      <div>Phone Daemon WebSocket: {normalizedBackend.replace(/^http/, "ws")}/ws/android/my-phone</div>
                      <div className="mt-1 text-[#7a8499]">Install Orvima Daemon APK -&gt; Enable Accessibility -&gt; Connect (no USB debugging).</div>
                    </div>
                    <div className="flex gap-2">
                      <input
                        value={adbHost}
                        onChange={(e) => setAdbHost(e.target.value)}
                        placeholder="Optional wireless ADB ip:port"
                        className="flex-1 rounded-md border border-[#242938] bg-[#090a0f] px-3 py-1.5 font-mono text-xs text-[#f2f4f8]"
                      />
                      <button
                        type="button"
                        onClick={connectWirelessAdb}
                        className="rounded-md border border-[#2a3145] bg-[#181d2b] px-3 py-1.5 text-xs text-[#f2f4f8]"
                      >
                        Connect
                      </button>
                    </div>
                    <div className="flex gap-2">
                      <select
                        value={androidDevice}
                        onChange={(e) => setAndroidDevice(e.target.value)}
                        className="flex-1 rounded-md border border-[#242938] bg-[#090a0f] px-3 py-1.5 font-mono text-xs text-[#f2f4f8]"
                      >
                        <option value="">Auto-pick daemon/ADB phone ({androidDevices.length} online)</option>
                        {androidDevices.map((d) => (
                          <option key={d.serial} value={d.serial}>
                            {d.serial} [{d.transport || "adb"}] ({d.model || d.state})
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={readAndroidTree}
                        className="rounded-md border border-[#2a3145] bg-[#181d2b] px-3 py-1.5 text-xs text-[#f2f4f8]"
                      >
                        Read screen
                      </button>
                    </div>
                  </div>

                  <div className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                    <div className="text-xs font-medium text-[#d8deeb]">Planner provider &amp; API key</div>
                    <div className="grid grid-cols-2 gap-2">
                      <select
                        value={androidProvider}
                        onChange={(e) => setAndroidProvider(e.target.value)}
                        className="rounded-md border border-[#242938] bg-[#090a0f] px-2.5 py-1.5 text-xs text-[#f2f4f8]"
                      >
                        <option value="auto">Auto-detect from key</option>
                        <option value="gemini">Google Gemini</option>
                        <option value="anthropic">Anthropic Claude</option>
                        <option value="openai">OpenAI</option>
                        <option value="openrouter">OpenRouter</option>
                        <option value="groq">Groq</option>
                      </select>
                      <input
                        value={androidModel}
                        onChange={(e) => setAndroidModel(e.target.value)}
                        placeholder="Optional model override"
                        className="rounded-md border border-[#242938] bg-[#090a0f] px-2.5 py-1.5 font-mono text-xs text-[#f2f4f8]"
                      />
                    </div>
                    <input
                      type="password"
                      value={androidApiKey}
                      onChange={(e) => {
                        setAndroidApiKey(e.target.value);
                        localStorage.setItem("orvima_ide_provider_key", e.target.value);
                      }}
                      placeholder="Paste AIza.../AQ... (Gemini), sk-ant-... (Claude), sk-... (OpenAI), or leave blank for host Bhaasm"
                      className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-1.5 font-mono text-xs text-[#f2f4f8]"
                    />
                    <label className="flex items-center gap-2 text-xs text-[#9aa3b4]">
                      <input
                        type="checkbox"
                        checked={androidVision}
                        onChange={(e) => setAndroidVision(e.target.checked)}
                      />
                      <span>Attach screen PNG to Gemini / Claude / OpenAI vision planners</span>
                    </label>
                  </div>
                </div>

                <div className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                  <textarea
                    rows={2}
                    value={androidGoal}
                    onChange={(e) => setAndroidGoal(e.target.value)}
                    placeholder="What should Orvima do on your phone?"
                    className="w-full rounded-md border border-[#242938] bg-[#090a0f] p-3 text-xs text-[#f2f4f8]"
                  />
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={runAndroidGoal}
                      disabled={androidBusy}
                      className="inline-flex items-center gap-1.5 rounded-md bg-[#3b82f6] px-4 py-1.5 text-xs font-semibold text-[#f8fafc] disabled:opacity-60"
                    >
                      <Play className="h-3.5 w-3.5" />
                      <span>{androidBusy ? "Running on phone..." : "Run on phone"}</span>
                    </button>
                  </div>
                </div>

                {androidElements.length > 0 && (
                  <div className="rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                    <div className="mb-2 text-xs font-medium text-[#d8deeb]">Screen elements ({androidElements.length}) — click to tap</div>
                    <div className="flex flex-wrap gap-1.5">
                      {androidElements.slice(0, 30).map((el) => (
                        <button
                          key={el.ref}
                          type="button"
                          onClick={() => tapAndroidRef(el.ref)}
                          className="rounded border border-[#242938] bg-[#090a0f] px-2 py-1 font-mono text-[11px] text-[#c8d0de] hover:border-[#3b82f6]"
                        >
                          {el.ref}: {el.label.slice(0, 28)}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {androidOutput && (
                  <pre className="overflow-x-auto rounded-xl border border-[#1d2231] bg-[#0d1017] p-4 font-mono text-[11px] text-[#c8d0de]">
                    {JSON.stringify(androidOutput, null, 2)}
                  </pre>
                )}
              </div>
            )}

            {activeView === "studio" && (
              <div className="mx-auto max-w-4xl space-y-5">
                <div>
                  <h1 className="text-lg font-semibold text-[#f2f4f8]">Bhaasm & capability-aware media studio</h1>
                  <p className="text-xs text-[#8e97aa]">
                    Routes chat to {brainInfo?.url || "local LLM"} and routes 3D, image, video, and voice based on host and GPU worker capabilities.
                  </p>
                </div>

                <div className="flex flex-wrap gap-2">
                  {(["3d", "image", "video", "voice", "chat"] as const).map((k) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setStudioKind(k)}
                      className={`rounded-md border px-3 py-1.5 text-xs font-medium ${
                        studioKind === k
                          ? "border-[#3b82f6] bg-[#3b82f6]/15 text-[#f2f4f8]"
                          : "border-[#242938] bg-[#10131c] text-[#8e97aa]"
                      }`}
                    >
                      {k === "3d" ? "3D CAD (Forma)" : k === "chat" ? "Chat (Bhaasm)" : k}
                    </button>
                  ))}
                </div>

                <div className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                  <textarea
                    rows={3}
                    value={studioPrompt}
                    onChange={(e) => setStudioPrompt(e.target.value)}
                    className="w-full rounded-md border border-[#242938] bg-[#090a0f] p-3 text-xs text-[#f2f4f8] focus:border-[#3b82f6] focus:outline-none"
                  />
                  {studioKind === "3d" && (
                    <div>
                      <div className="mb-1 text-[11px] text-[#8e97aa]">Optional Forma-Pipe DSL (blank lets Bhaasm generate it)</div>
                      <input
                        value={formaCode}
                        onChange={(e) => setFormaCode(e.target.value)}
                        className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 font-mono text-xs text-[#d6dce8]"
                      />
                    </div>
                  )}
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] text-[#7a8499]">
                      Worker: {workerUrl || "local host"} · Auth: {activeApiKey ? `${activeApiKey.slice(0, 10)}...` : "loopback"}
                    </span>
                    <button
                      type="button"
                      onClick={runStudio}
                      disabled={studioBusy}
                      className="inline-flex items-center gap-1.5 rounded-md bg-[#3b82f6] px-4 py-1.5 text-xs font-semibold text-[#f8fafc] disabled:opacity-60"
                    >
                      <Play className="h-3.5 w-3.5" />
                      <span>{studioBusy ? "Running..." : "Run generation"}</span>
                    </button>
                  </div>
                </div>

                {studioResult && (
                  <pre className="overflow-x-auto rounded-xl border border-[#1d2231] bg-[#0d1017] p-4 font-mono text-[11px] text-[#c8d0de]">
                    {JSON.stringify(studioResult, null, 2)}
                  </pre>
                )}
              </div>
            )}

            {activeView === "operator" && (
              <div className="mx-auto max-w-4xl space-y-5">
                <div>
                  <h1 className="text-lg font-semibold text-[#f2f4f8]">Browser operator session</h1>
                  <p className="text-xs text-[#8e97aa]">Launch and monitor a gated Chrome/Edge session on the connected host.</p>
                </div>
                <div className="grid gap-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4 sm:grid-cols-[1fr_auto]">
                  <div className="space-y-2">
                    <input
                      value={startUrl}
                      onChange={(e) => setStartUrl(e.target.value)}
                      placeholder="https://example.com"
                      className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 font-mono text-xs text-[#f2f4f8]"
                    />
                    <input
                      value={goalText}
                      onChange={(e) => setGoalText(e.target.value)}
                      placeholder="Describe browser task"
                      className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 text-xs text-[#f2f4f8]"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={startSession}
                    className="self-end rounded-md bg-[#3b82f6] px-4 py-2 text-xs font-semibold text-[#f8fafc]"
                  >
                    Create session
                  </button>
                </div>
                <div className="rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                  <div className="mb-2 text-xs font-medium text-[#d8deeb]">Sessions ({sessions.length})</div>
                  {sessions.length === 0 ? (
                    <p className="text-xs text-[#7a8499]">No active sessions yet.</p>
                  ) : (
                    <div className="space-y-2">
                      {sessions.map((s) => (
                        <div key={s.id} className="flex items-center justify-between rounded border border-[#1d2231] bg-[#090a0f] px-3 py-2 font-mono text-xs">
                          <span>{s.id}</span>
                          <span className="truncate text-[#9aa3b4]">{s.goal || "(idle)"}</span>
                          <span className="text-[#3fb950]">{s.status}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {activeView === "sentinel" && (
              <div className="mx-auto max-w-4xl space-y-5">
                <div>
                  <h1 className="text-lg font-semibold text-[#f2f4f8]">Sentinel gate dry-run</h1>
                  <p className="text-xs text-[#8e97aa]">Test fail-closed tool classification without executing browser actions.</p>
                </div>
                <div className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                  <input
                    value={sentinelTool}
                    onChange={(e) => setSentinelTool(e.target.value)}
                    className="w-full rounded-md border border-[#242938] bg-[#090a0f] px-3 py-2 font-mono text-xs text-[#f2f4f8]"
                  />
                  <textarea
                    rows={3}
                    value={sentinelArgs}
                    onChange={(e) => setSentinelArgs(e.target.value)}
                    className="w-full rounded-md border border-[#242938] bg-[#090a0f] p-3 font-mono text-xs text-[#f2f4f8]"
                  />
                  <button
                    type="button"
                    onClick={dryRunSentinel}
                    className="rounded-md bg-[#3b82f6] px-4 py-1.5 text-xs font-semibold text-[#f8fafc]"
                  >
                    Evaluate action
                  </button>
                </div>
                {sentinelResult && (
                  <pre className="overflow-x-auto rounded-xl border border-[#1d2231] bg-[#0d1017] p-4 font-mono text-[11px] text-[#c8d0de]">
                    {JSON.stringify(sentinelResult, null, 2)}
                  </pre>
                )}
              </div>
            )}

            {activeView === "install" && (
              <div className="mx-auto max-w-4xl space-y-5">
                <div>
                  <h1 className="text-lg font-semibold text-[#f2f4f8]">Install Orvima IDE</h1>
                  <p className="text-xs text-[#8e97aa]">
                    Install the web workbench as a standalone desktop/mobile app, or install the full local runtime CLI.
                  </p>
                </div>
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                    <div className="flex items-center gap-2 text-xs font-semibold text-[#f2f4f8]">
                      <Box className="h-4 w-4 text-[#3b82f6]" />
                      <span>Desktop / Mobile App (PWA)</span>
                    </div>
                    <p className="text-xs text-[#8e97aa]">
                      Runs as a standalone window from Chrome or Edge using this page&apos;s service worker and manifest.
                    </p>
                    <button
                      type="button"
                      onClick={triggerInstall}
                      className="rounded-md bg-[#3b82f6] px-3.5 py-2 text-xs font-semibold text-[#090a0f]"
                    >
                      {installPrompt ? "Install app window now" : isInstalled ? "Already running installed" : "Use browser menu -> Install Orvima IDE"}
                    </button>
                  </div>
                  <div className="space-y-3 rounded-xl border border-[#1d2231] bg-[#10131c] p-4">
                    <div className="flex items-center gap-2 text-xs font-semibold text-[#f2f4f8]">
                      <Terminal className="h-4 w-4 text-[#3b82f6]" />
                      <span>Local Runtime + orvima app</span>
                    </div>
                    <p className="text-xs text-[#8e97aa]">
                      Installs Chrome/Edge CDP control, Sentinel gate, Pi/CUDA Bhaasm support, and native <code className="rounded bg-[#090a0f] px-1 py-0.5 font-mono text-[#60a5fa]">orvima app</code> window launcher.
                    </p>
                    <pre className="overflow-x-auto rounded bg-[#090a0f] p-2.5 font-mono text-[11px] text-[#c8d0de]">
                      irm https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.ps1 | iex{"\n"}orvima app --hud
                    </pre>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Claro Collapsible Bottom API Console */}
          {consoleOpen && (
            <div style={{ height: consoleHeight }} className="flex shrink-0 flex-col border-t border-[#1c202e] bg-[#0c0e14]">
              <div
                onPointerDown={(e) => {
                  e.preventDefault();
                  let lastY = e.clientY;
                  const onMove = (ev: PointerEvent) => {
                    const dy = lastY - ev.clientY;
                    lastY = ev.clientY;
                    setConsoleHeight((h) => Math.max(96, Math.min(360, h + dy)));
                  };
                  const done = () => {
                    window.removeEventListener("pointermove", onMove);
                    document.body.style.cursor = "";
                  };
                  window.addEventListener("pointermove", onMove);
                  window.addEventListener("pointerup", done, { once: true });
                  document.body.style.cursor = "row-resize";
                }}
                className="flex h-7 cursor-row-resize items-center justify-between border-b border-[#181c29] px-3 text-[11px] text-[#8a94a8]"
              >
                <span className="font-mono">API Console ({consoleLogs.length})</span>
                <div className="flex items-center gap-3">
                  <button type="button" onClick={() => setConsoleLogs([])} className="hover:text-[#f2f4f8]">
                    Clear
                  </button>
                  <button type="button" onClick={() => setConsoleOpen(false)} className="hover:text-[#f2f4f8]">
                    Close
                  </button>
                </div>
              </div>
              <div className="flex-1 overflow-y-auto px-3 py-1.5 font-mono text-[11px]">
                {consoleLogs.length === 0 ? (
                  <div className="text-[#687287]">Ready. Press Ctrl+K for Command Palette.</div>
                ) : (
                  consoleLogs.map((log) => (
                    <div key={log.id} className="flex gap-3 border-b border-[#141722] py-0.5 text-[#b4bdd0]">
                      <span className="text-[#687287]">{log.ts}</span>
                      <span className="w-10 text-[#3b82f6]">{log.method}</span>
                      <span className="w-10">{String(log.status)}</span>
                      <span className="w-12 text-[#7a8499]">{log.ms}ms</span>
                      <span className="min-w-0 flex-1 truncate">{log.path}</span>
                      <span className="truncate text-[#8a94a8]">{log.summary}</span>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Claro 24px Status Bar */}
      <footer className="flex h-6 shrink-0 items-center justify-between border-t border-[#1c202e] bg-[#11131c] px-3 font-mono text-[11px] text-[#8a94a8]">
        <div className="flex items-center gap-4 truncate">
          <span className="inline-flex items-center gap-1.5">
            <Activity className="h-3 w-3 text-[#3fb950]" />
            <span>{normalizedBackend}</span>
          </span>
          <span className="hidden sm:inline">{userProfile ? userProfile.email : "guest"}</span>
        </div>
        <div className="flex items-center gap-4">
          {activeApiKey && <span className="hidden sm:inline">key: {activeApiKey.slice(0, 10)}...</span>}
          {usage && (
            <span>
              quota: {usage.requests_today}/{usage.max_requests_per_day} req · {usage.media_today}/{usage.max_media_per_day} media
            </span>
          )}
          <span className="hidden md:inline">Ctrl+K Palette</span>
        </div>
      </footer>

      {/* Claro Ctrl+K Command Palette */}
      {paletteOpen && (
        <div
          onClick={() => setPaletteOpen(false)}
          className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 pt-24 px-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg overflow-hidden rounded-xl border border-[#2a3145] bg-[#12151f] shadow-2xl"
          >
            <div className="flex items-center gap-2 border-b border-[#1d2231] px-3 py-2.5">
              <Search className="h-4 w-4 text-[#7a8499]" />
              <input
                ref={paletteInputRef}
                value={paletteQuery}
                onChange={(e) => setPaletteQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && paletteCommands[0]) {
                    paletteCommands[0].run();
                    setPaletteOpen(false);
                  }
                }}
                placeholder="Type a command..."
                className="flex-1 bg-transparent text-xs text-[#f2f4f8] focus:outline-none"
              />
              <span className="rounded border border-[#242938] px-1.5 py-0.5 font-mono text-[10px] text-[#7a8499]">esc</span>
            </div>
            <div className="max-h-72 overflow-y-auto p-1.5">
              {paletteCommands.length === 0 ? (
                <div className="p-3 text-center text-xs text-[#7a8499]">No commands match.</div>
              ) : (
                paletteCommands.map((cmd) => (
                  <button
                    key={cmd.id}
                    type="button"
                    onClick={() => {
                      cmd.run();
                      setPaletteOpen(false);
                    }}
                    className="flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-xs text-[#d6dce8] hover:bg-[#1c2132]"
                  >
                    <span>{cmd.label}</span>
                    <span className="font-mono text-[10px] text-[#7a8499]">{cmd.group}</span>
                  </button>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
