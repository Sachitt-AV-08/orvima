"use client";

import { useEffect, useRef, useState } from "react";
import {
  Box,
  CheckCircle2,
  Code2,
  Maximize2,
  Minimize2,
  Monitor,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";

export interface GeneratedArtifact {
  id: string;
  title: string;
  kind: "html" | "image" | "video" | "3d" | "voice" | "json";
  html?: string;
  url?: string;
  downloadUrl?: string;
  openUrl?: string;
  content?: string;
  meta?: string;
}

export interface LiveApproval {
  id: string;
  tool: string;
  risk: string;
  reason: string;
  target: string;
  /** A held PC or phone action, answered on its own endpoint. */
  device?: boolean;
}

interface InspectorDrawerProps {
  open: boolean;
  onClose: () => void;
  tab: "screen" | "artifact" | "gate";
  onTabChange: (tab: "screen" | "artifact" | "gate") => void;
  backendUrl: string;
  orvimaApiKey?: string;
  remotePeers: { id: string; kind: string; hostname: string; screen: string }[];
  activePeer: string;
  onPeerChange: (peerId: string) => void;
  artifact: GeneratedArtifact | null;
  pendingApprovals: LiveApproval[];
  gateStatus: string;
  onResolveApproval: (id: string, decision: "approve" | "deny") => Promise<void>;
  onRefresh: () => void;
}

export default function PreviewWindow({
  open,
  onClose,
  tab,
  onTabChange,
  backendUrl,
  orvimaApiKey = "",
  remotePeers,
  activePeer,
  onPeerChange,
  artifact,
  pendingApprovals,
  gateStatus,
  onResolveApproval,
  onRefresh,
}: InspectorDrawerProps) {
  const [expanded, setExpanded] = useState(false);
  const [frameTick, setFrameTick] = useState(0);
  const [frameBlobUrl, setFrameBlobUrl] = useState<string | null>(null);
  const frameBlobUrlRef = useRef<string | null>(null);
  const [frameError, setFrameError] = useState(false);

  useEffect(() => {
    frameBlobUrlRef.current = frameBlobUrl;
  }, [frameBlobUrl]);

  useEffect(() => {
    return () => {
      if (frameBlobUrlRef.current) URL.revokeObjectURL(frameBlobUrlRef.current);
    };
  }, []);

  const base = backendUrl.replace(/\/+$/, "");

  // Fetch remote frames via fetch() -> ObjectURL so non-200 headless 503 responses never trigger Chrome ORB errors.
  useEffect(() => {
    if (!open || tab !== "screen") return;
    let cancelled = false;
    const controller = new AbortController();

    const path = `/api/remote/frame/${encodeURIComponent(activePeer)}?t=${frameTick}`;
    const headers: Record<string, string> = {};
    if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
    fetch(`${base}${path}`, { signal: controller.signal, headers })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const ct = res.headers.get("content-type") || "";
        if (!ct.startsWith("image/")) throw new Error("Non-image response");
        return res.blob();
      })
      .then((blob) => {
        if (cancelled) return;
        const nextUrl = URL.createObjectURL(blob);
        setFrameError(false);
        setFrameBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return nextUrl;
        });
      })
      .catch((err) => {
        if (cancelled || (err instanceof DOMException && err.name === "AbortError")) return;
        setFrameError(true);
        setFrameBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return null;
        });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [open, tab, base, activePeer, frameTick, orvimaApiKey]);

  if (!open) return null;

  return (
    <aside
      className={`flex flex-col overflow-hidden border-l border-[#1c2231] bg-[#0a0c12] ${
        expanded ? "fixed inset-4 z-40 rounded-2xl border shadow-2xl" : "w-full shrink-0 md:w-[390px] xl:w-[440px]"
      }`}
    >
      {/* Stage Header */}
      <div className="flex h-12 shrink-0 items-center justify-between border-b border-[#1c2231] bg-[#0d1018] px-3.5">
        <div className="flex items-center gap-1 rounded-full border border-[#1f2536] bg-[#080a0f] p-0.5 font-mono text-[11px]">
          <button
            type="button"
            onClick={() => onTabChange("artifact")}
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 transition-colors ${
              tab === "artifact"
                ? "border border-[#3b82f6]/45 bg-[#101a2e] text-[#3b82f6]"
                : "text-[#848ea3] hover:text-[#dce2ee]"
            }`}
          >
            <Code2 className="h-3 w-3" />
            <span>preview</span>
          </button>
          <button
            type="button"
            onClick={() => {
              onTabChange("screen");
              setFrameError(false);
              setFrameTick((t) => t + 1);
            }}
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 transition-colors ${
              tab === "screen"
                ? "border border-[#3b82f6]/45 bg-[#101a2e] text-[#3b82f6]"
                : "text-[#848ea3] hover:text-[#dce2ee]"
            }`}
          >
            <Monitor className="h-3 w-3" />
            <span>screen</span>
          </button>
          <button
            type="button"
            onClick={() => onTabChange("gate")}
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 transition-colors ${
              tab === "gate"
                ? "border border-[#3b82f6]/45 bg-[#101a2e] text-[#3b82f6]"
                : "text-[#848ea3] hover:text-[#dce2ee]"
            }`}
          >
            <ShieldCheck className="h-3 w-3" />
            <span>gate</span>
            {pendingApprovals.length > 0 && (
              <span className="rounded-full bg-[#3b82f6] px-1.5 text-[9px] font-bold text-[#f8fafc]">
                {pendingApprovals.length}
              </span>
            )}
          </button>
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => {
              onRefresh();
              setFrameError(false);
              setFrameTick((t) => t + 1);
            }}
            title="Refresh"
            className="rounded-full p-1.5 text-[#7d879c] hover:bg-[#171c29] hover:text-[#f4f6fa]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            title={expanded ? "Restore size" : "Expand panel"}
            className="rounded-full p-1.5 text-[#7d879c] hover:bg-[#171c29] hover:text-[#f4f6fa]"
          >
            {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          </button>
          <button
            type="button"
            onClick={onClose}
            title="Close stage"
            className="rounded-full p-1.5 text-[#7d879c] hover:bg-[#171c29] hover:text-[#f4f6fa]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Stage Content */}
      <div className="min-h-0 flex-1 overflow-y-auto p-3.5 text-xs">
        {tab === "artifact" && (
          <div className="flex h-full flex-col gap-3">
            {!artifact ? (
              <div className="flex flex-1 flex-col items-center justify-center rounded-2xl border border-dashed border-[#22283a] bg-[#0d1018] p-6 text-center">
                <Box className="mb-2.5 h-6 w-6 text-[#3b82f6]" />
                <div className="font-medium text-[#e4e8f0]">No active artifact</div>
                <p className="mt-1 max-w-xs text-[11px] leading-relaxed text-[#7c869b]">
                  Ask Bhaasm to build an HTML/UI preview, or switch composer mode to 3D CAD / Media to render here.
                </p>
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#9aa4b8]">
                  <span className="truncate font-medium text-[#e8ecf4]">{artifact.title}</span>
                  <div className="flex items-center gap-1.5">
                    {artifact.downloadUrl && (
                      <button
                        type="button"
                        onClick={async () => {
                          try {
                            const dlUrl = `${artifact.downloadUrl}${artifact.downloadUrl!.includes("?") ? "&" : "?"}download=1`;
                            const headers: Record<string, string> = {};
                            if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
                            const res = await fetch(dlUrl, { headers });
                            if (!res.ok) throw new Error(`HTTP ${res.status}`);
                            const blob = await res.blob();
                            const objUrl = URL.createObjectURL(blob);
                            const a = document.createElement("a");
                            a.href = objUrl;
                            a.download = artifact.downloadUrl!.split("/").pop()?.split("?")[0] || "orvima_artifact.pdf";
                            document.body.appendChild(a);
                            a.click();
                            a.remove();
                            URL.revokeObjectURL(objUrl);
                          } catch {
                            window.open(artifact.downloadUrl, "_blank", "noopener,noreferrer");
                          }
                        }}
                        className="inline-flex items-center gap-1 rounded-full bg-[#3b82f6] px-2.5 py-1 text-[11px] font-semibold text-white hover:opacity-90"
                      >
                        Download PDF
                      </button>
                    )}
                    {artifact.openUrl && (
                      <a
                        href={artifact.openUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-[#10182b] px-2.5 py-1 text-[11px] text-[#dbeafe] hover:border-[#3b82f6]/50"
                      >
                        Open
                      </a>
                    )}
                    {artifact.meta && (
                      <span className="shrink-0 rounded-full border border-[#1f3b35] bg-[#0e1f1c] px-2.5 py-0.5 font-mono text-[10px] text-[#4ec9a0]">
                        {artifact.meta}
                      </span>
                    )}
                  </div>
                </div>

                {artifact.kind === "html" && (artifact.html || artifact.url) && (
                  artifact.url && !artifact.html && artifact.url.toLowerCase().includes(".pdf") ? (
                    <object
                      data={artifact.url}
                      type="application/pdf"
                      className="min-h-[420px] w-full flex-1 rounded-xl border border-[#22283a] bg-white"
                    >
                      <div className="flex flex-col items-center justify-center gap-2 p-6 text-center text-xs text-[#9aa4b8]">
                        <span>PDF preview unavailable in this browser pane.</span>
                        <a
                          href={`${artifact.url}${artifact.url.includes("?") ? "&" : "?"}download=1`}
                          download
                          className="rounded-full bg-[#3b82f6] px-3 py-1.5 font-semibold text-white"
                        >
                          Download PDF
                        </a>
                      </div>
                    </object>
                  ) : (
                    <iframe
                      title={artifact.title}
                      sandbox="allow-scripts"
                      srcDoc={artifact.html || undefined}
                      src={artifact.html ? undefined : artifact.url}
                      className="min-h-[380px] w-full flex-1 rounded-xl border border-[#22283a] bg-white"
                    />
                  )
                )}

                {artifact.kind === "image" && artifact.url && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={artifact.url}
                    alt={artifact.title}
                    className="w-full rounded-xl border border-[#22283a]"
                  />
                )}

                {artifact.kind === "video" && artifact.url && (
                  <video
                    src={artifact.url}
                    controls
                    autoPlay
                    loop
                    className="w-full rounded-xl border border-[#22283a]"
                  />
                )}

                {artifact.kind === "voice" && artifact.url && (
                  <audio key={artifact.id} src={artifact.url} controls className="w-full" />
                )}

                {artifact.content && (
                  <pre className="max-h-80 overflow-auto rounded-xl border border-[#1d2232] bg-[#080a0f] p-3 font-mono text-[11px] leading-relaxed text-[#cbd3e1]">
                    {artifact.content}
                  </pre>
                )}
              </>
            )}
          </div>
        )}

        {tab === "screen" && (
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <select
                value={activePeer}
                onChange={(e) => {
                  onPeerChange(e.target.value);
                  setFrameError(false);
                  setFrameTick((t) => t + 1);
                }}
                className="min-w-0 flex-1 rounded-xl border border-[#23293a] bg-[#0e111a] px-2.5 py-1.5 font-mono text-[11px] text-[#eef2f7]"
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
                onClick={() => {
                  setFrameError(false);
                  setFrameTick((t) => t + 1);
                }}
                className="rounded-xl border border-[#23293a] bg-[#141824] px-3 py-1.5 font-mono text-[11px] text-[#d6dce8] hover:border-[#3b82f6]/45"
              >
                capture
              </button>
            </div>

            <div className="flex min-h-[260px] flex-col items-center justify-center overflow-hidden rounded-2xl border border-[#1d2232] bg-[#06070b] p-3">
              {!frameError && frameBlobUrl ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={frameBlobUrl}
                  alt={`Screen frame for ${activePeer}`}
                  className="max-h-[420px] w-auto rounded-lg"
                />
              ) : (
                <div className="space-y-2 p-4 text-center text-[11px] text-[#848ea3]">
                  <div className="font-medium text-[#e4e8f0]">No live frame for {activePeer}</div>
                  <p className="leading-relaxed">
                    Connect an Android phone with Orvima Daemon APK or run{" "}
                    <code className="rounded border border-[#252c3f] bg-[#101420] px-1.5 py-0.5 font-mono text-[10px] text-[#3b82f6]">
                      orvima node
                    </code>{" "}
                    on any desktop peer.
                  </p>
                </div>
              )}
            </div>
          </div>
        )}

        {tab === "gate" && (
          <div className="space-y-3">
            <div className="flex items-center justify-between rounded-xl border border-[#1d2232] bg-[#0e111a] p-3">
              <div className="flex items-center gap-2">
                {gateStatus === "on" ? (
                  <CheckCircle2 className="h-4 w-4 text-[#4ec9a0]" />
                ) : (
                  <ShieldAlert className="h-4 w-4 text-[#3b82f6]" />
                )}
                <span className="font-medium text-[#e8ecf4]">SentinelGate Policy</span>
              </div>
              <span className="rounded-full border border-[#1f3b35] bg-[#0e1f1c] px-2.5 py-0.5 font-mono text-[10px] text-[#4ec9a0]">
                {gateStatus}
              </span>
            </div>

            {pendingApprovals.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-[#22283a] bg-[#0d1018] p-5 text-center text-[11px] text-[#7c869b]">
                No risky mutations waiting for confirmation right now.
              </div>
            ) : (
              pendingApprovals.map((app) => (
                <div key={app.id} className="space-y-2.5 rounded-2xl border border-[#243554] bg-[#12141c] p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-[#3b82f6]">{app.tool}</span>
                    <span className="rounded-full bg-[#131b30] px-2 py-0.5 font-mono text-[10px] text-[#818cf8]">
                      {app.risk}
                    </span>
                  </div>
                  <div className="text-[11px] text-[#cbd3e1]">{app.reason}</div>
                  <div className="font-mono text-[10px] text-[#7c869b]">target: {app.target}</div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => onResolveApproval(app.id, "deny")}
                      className="flex-1 rounded-full border border-[#263354] bg-[#13192e] py-1.5 font-mono text-[11px] font-medium text-[#818cf8]"
                    >
                      deny
                    </button>
                    <button
                      type="button"
                      onClick={() => onResolveApproval(app.id, "approve")}
                      className="flex-1 rounded-full border border-[#214b42] bg-[#122b26] py-1.5 font-mono text-[11px] font-medium text-[#4ec9a0]"
                    >
                      approve
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
