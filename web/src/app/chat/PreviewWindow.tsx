"use client";

import { useState } from "react";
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
  content?: string;
  meta?: string;
}

export interface LiveApproval {
  id: string;
  tool: string;
  risk: string;
  reason: string;
  target: string;
}

interface InspectorDrawerProps {
  open: boolean;
  onClose: () => void;
  tab: "screen" | "artifact" | "gate";
  onTabChange: (tab: "screen" | "artifact" | "gate") => void;
  backendUrl: string;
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
  const [frameError, setFrameError] = useState(false);

  if (!open) return null;

  const base = backendUrl.replace(/\/+$/, "");

  return (
    <aside
      className={`flex flex-col overflow-hidden border-l border-[#181c28] bg-[#0a0c12] ${
        expanded ? "fixed inset-4 z-40 rounded-xl border" : "w-full shrink-0 xl:w-[420px]"
      }`}
    >
      {/* Drawer Header */}
      <div className="flex h-12 shrink-0 items-center justify-between border-b border-[#181c28] bg-[#0d1018] px-3">
        <div className="flex items-center gap-1 rounded-md border border-[#1e2434] bg-[#080a0f] p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => onTabChange("artifact")}
            className={`inline-flex items-center gap-1 rounded px-2 py-1 ${
              tab === "artifact" ? "bg-[#1a2030] text-[#f4f6fa]" : "text-[#7d879c] hover:text-[#cbd3e1]"
            }`}
          >
            <Code2 className="h-3 w-3" />
            <span>Artifact</span>
          </button>
          <button
            type="button"
            onClick={() => {
              onTabChange("screen");
              setFrameError(false);
              setFrameTick((t) => t + 1);
            }}
            className={`inline-flex items-center gap-1 rounded px-2 py-1 ${
              tab === "screen" ? "bg-[#1a2030] text-[#f4f6fa]" : "text-[#7d879c] hover:text-[#cbd3e1]"
            }`}
          >
            <Monitor className="h-3 w-3" />
            <span>Screen</span>
          </button>
          <button
            type="button"
            onClick={() => onTabChange("gate")}
            className={`inline-flex items-center gap-1 rounded px-2 py-1 ${
              tab === "gate" ? "bg-[#1a2030] text-[#f4f6fa]" : "text-[#7d879c] hover:text-[#cbd3e1]"
            }`}
          >
            <ShieldCheck className="h-3 w-3" />
            <span>Gate</span>
            {pendingApprovals.length > 0 && (
              <span className="rounded-full bg-[#f5a524] px-1.5 text-[9px] font-bold text-[#07080d]">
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
            className="rounded p-1.5 text-[#7d879c] hover:bg-[#171c29] hover:text-[#f4f6fa]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            title={expanded ? "Restore size" : "Expand panel"}
            className="rounded p-1.5 text-[#7d879c] hover:bg-[#171c29] hover:text-[#f4f6fa]"
          >
            {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          </button>
          <button
            type="button"
            onClick={onClose}
            title="Close inspector"
            className="rounded p-1.5 text-[#7d879c] hover:bg-[#171c29] hover:text-[#f4f6fa]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Tab Content */}
      <div className="min-h-0 flex-1 overflow-y-auto p-3.5 text-xs">
        {tab === "artifact" && (
          <div className="flex h-full flex-col gap-3">
            {!artifact ? (
              <div className="flex flex-1 flex-col items-center justify-center rounded-xl border border-dashed border-[#22283a] bg-[#0d1018] p-6 text-center">
                <Box className="mb-2.5 h-6 w-6 text-[#5f697e]" />
                <div className="font-medium text-[#d6dce8]">No active artifact yet</div>
                <p className="mt-1 max-w-xs text-[11px] leading-relaxed text-[#7c869b]">
                  Generate HTML/UI code from Bhaasm and click Preview HTML, or generate 3D CAD, images, video, or voice via Media mode.
                </p>
              </div>
            ) : (
              <>
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-medium text-[#e8ecf4]">{artifact.title}</span>
                  {artifact.meta && (
                    <span className="shrink-0 rounded border border-[#1f2c33] bg-[#0e1b1c] px-2 py-0.5 font-mono text-[10px] text-[#4ec9a0]">
                      {artifact.meta}
                    </span>
                  )}
                </div>

                {artifact.kind === "html" && artifact.html && (
                  <iframe
                    title={artifact.title}
                    sandbox="allow-scripts"
                    srcDoc={artifact.html}
                    className="min-h-[380px] w-full flex-1 rounded-lg border border-[#22283a] bg-white"
                  />
                )}

                {artifact.kind === "image" && artifact.url && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={artifact.url}
                    alt={artifact.title}
                    className="w-full rounded-lg border border-[#22283a]"
                  />
                )}

                {artifact.kind === "video" && artifact.url && (
                  <video
                    src={artifact.url}
                    controls
                    autoPlay
                    loop
                    className="w-full rounded-lg border border-[#22283a]"
                  />
                )}

                {artifact.kind === "voice" && artifact.url && (
                  <audio src={artifact.url} controls className="w-full" />
                )}

                {artifact.content && (
                  <pre className="max-h-80 overflow-auto rounded-lg border border-[#1d2232] bg-[#080a0f] p-3 font-mono text-[11px] leading-relaxed text-[#cbd3e1]">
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
                className="min-w-0 flex-1 rounded-md border border-[#23293a] bg-[#0e111a] px-2.5 py-1.5 font-mono text-[11px] text-[#eef2f7]"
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
                className="rounded-md border border-[#23293a] bg-[#141824] px-2.5 py-1.5 text-[11px] text-[#d6dce8] hover:border-[#f5a524]/45"
              >
                Capture
              </button>
            </div>

            <div className="flex min-h-[260px] flex-col items-center justify-center overflow-hidden rounded-xl border border-[#1d2232] bg-[#06070b] p-2">
              {!frameError ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={`${base}/api/remote/frame/${encodeURIComponent(activePeer)}?t=${frameTick}`}
                  alt={`Screen frame for ${activePeer}`}
                  onError={() => setFrameError(true)}
                  className="max-h-[420px] w-auto rounded"
                />
              ) : (
                <div className="space-y-1.5 p-4 text-center text-[11px] text-[#7c869b]">
                  <div className="font-medium text-[#d6dce8]">No active frame for {activePeer}</div>
                  <p>Connect an Android phone via Orvima Daemon APK or run `orvima node` on any desktop peer.</p>
                </div>
              )}
            </div>
          </div>
        )}

        {tab === "gate" && (
          <div className="space-y-3">
            <div className="flex items-center justify-between rounded-lg border border-[#1d2232] bg-[#0e111a] p-3">
              <div className="flex items-center gap-2">
                {gateStatus === "on" ? (
                  <CheckCircle2 className="h-4 w-4 text-[#4ec9a0]" />
                ) : (
                  <ShieldAlert className="h-4 w-4 text-[#f5a524]" />
                )}
                <span className="font-medium text-[#e8ecf4]">SentinelGate Policy</span>
              </div>
              <span className="rounded border border-[#1f2c33] bg-[#0e1b1c] px-2 py-0.5 font-mono text-[10px] text-[#4ec9a0]">
                {gateStatus}
              </span>
            </div>

            {pendingApprovals.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#22283a] bg-[#0d1018] p-5 text-center text-[11px] text-[#7c869b]">
                No risky actions awaiting human approval right now.
              </div>
            ) : (
              pendingApprovals.map((app) => (
                <div key={app.id} className="space-y-2.5 rounded-xl border border-[#2a2315] bg-[#12141c] p-3">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-[#f5a524]">{app.tool}</span>
                    <span className="rounded bg-[#261a14] px-1.5 py-0.5 font-mono text-[10px] text-[#e07c5c]">
                      {app.risk}
                    </span>
                  </div>
                  <div className="text-[11px] text-[#cbd3e1]">{app.reason}</div>
                  <div className="font-mono text-[10px] text-[#7c869b]">Target: {app.target}</div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => onResolveApproval(app.id, "deny")}
                      className="flex-1 rounded-md border border-[#3a1f24] bg-[#211216] py-1.5 text-[11px] font-medium text-[#f0645c]"
                    >
                      Deny
                    </button>
                    <button
                      type="button"
                      onClick={() => onResolveApproval(app.id, "approve")}
                      className="flex-1 rounded-md border border-[#214b42] bg-[#122b26] py-1.5 text-[11px] font-medium text-[#4ec9a0]"
                    >
                      Approve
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
