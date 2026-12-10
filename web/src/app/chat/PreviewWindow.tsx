"use client";

import { useState } from "react";
import {
  Activity,
  BarChart3,
  CheckCircle2,
  ChevronRight,
  Cpu,
  FolderKanban,
  LayoutDashboard,
  Maximize2,
  Minimize2,
  Monitor,
  Settings2,
  Users,
  X,
} from "lucide-react";

export interface PreviewProps {
  visible: boolean;
  onClose: () => void;
  title: string;
  briefName: string;
  backendUrl: string;
  remotePeer: string;
  changeNotes: string[];
  mode: "preview" | "remote";
  onModeChange: (m: "preview" | "remote") => void;
}

const WEEKLY_BARS = [
  { day: "Mon", a: 42, b: 28 },
  { day: "Tue", a: 58, b: 36 },
  { day: "Wed", a: 74, b: 48 },
  { day: "Thu", a: 62, b: 41 },
  { day: "Fri", a: 84, b: 56 },
  { day: "Sat", a: 91, b: 64 },
  { day: "Sun", a: 68, b: 49 },
];

export default function PreviewWindow({
  visible,
  onClose,
  title,
  briefName,
  backendUrl,
  remotePeer,
  changeNotes,
  mode,
  onModeChange,
}: PreviewProps) {
  const [nav, setNav] = useState("Overview");
  const [expanded, setExpanded] = useState(false);

  if (!visible) return null;

  return (
    <div
      className={`flex flex-col overflow-hidden rounded-xl border border-[#232838] bg-[#0b0d14] shadow-2xl transition-all ${
        expanded ? "fixed inset-6 z-40" : "w-full"
      }`}
    >
      {/* Window Title Bar */}
      <div className="flex items-center justify-between border-b border-[#191d29] bg-[#0e111a] px-3 py-2 text-[11px]">
        <div className="flex items-center gap-2">
          <span className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-[#f5a524]/60 text-[#f5a524]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#f5a524]" />
          </span>
          <span className="font-medium text-[#e4e8f0]">Orvima</span>
          <span className="text-[#5e687e]">/</span>
          <span className="font-mono text-[#9ba5b8]">{title}</span>
        </div>

        <div className="flex items-center gap-1.5">
          <div className="flex rounded border border-[#202636] bg-[#090b10] p-0.5 text-[10px]">
            <button
              type="button"
              onClick={() => onModeChange("preview")}
              className={`rounded px-2 py-0.5 ${
                mode === "preview" ? "bg-[#1a2030] text-[#f2f4f8]" : "text-[#7d879c]"
              }`}
            >
              App Preview
            </button>
            <button
              type="button"
              onClick={() => onModeChange("remote")}
              className={`rounded px-2 py-0.5 ${
                mode === "remote" ? "bg-[#1a2030] text-[#f2f4f8]" : "text-[#7d879c]"
              }`}
            >
              Live Screen
            </button>
          </div>
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            title={expanded ? "Restore preview" : "Expand preview"}
            className="rounded p-1 text-[#7d879c] hover:bg-[#181d2b] hover:text-[#e4e8f0]"
          >
            {expanded ? <Minimize2 className="h-3 w-3" /> : <Maximize2 className="h-3 w-3" />}
          </button>
          <button
            type="button"
            onClick={onClose}
            title="Hide preview"
            className="rounded p-1 text-[#7d879c] hover:bg-[#181d2b] hover:text-[#e4e8f0]"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      </div>

      {mode === "remote" ? (
        <div className="flex min-h-[280px] flex-1 flex-col items-center justify-center bg-[#07090e] p-3">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={`${backendUrl.replace(/\/+$/, "")}/api/remote/frame/${encodeURIComponent(remotePeer || "local:desktop")}?t=${Date.now()}`}
            alt={`Remote frame for ${remotePeer}`}
            className="max-h-[360px] w-auto rounded border border-[#1d2332]"
          />
          <div className="mt-2 flex items-center gap-2 font-mono text-[10px] text-[#7c869b]">
            <Monitor className="h-3 w-3 text-[#4ec9a0]" />
            <span>Peer: {remotePeer || "local:desktop"}</span>
          </div>
        </div>
      ) : (
        <div className="grid min-h-[300px] grid-cols-[120px_1fr] bg-[#0b0d14]">
          {/* Nested App Mini Sidebar */}
          <div className="flex flex-col justify-between border-r border-[#161a26] bg-[#0c0e16] p-2.5 text-[11px]">
            <div className="space-y-1">
              {[
                { label: "Overview", icon: LayoutDashboard },
                { label: "Customers", icon: Users },
                { label: "Metrics", icon: BarChart3 },
                { label: "Activity", icon: Activity },
                { label: "Sessions", icon: Cpu },
                { label: "Settings", icon: Settings2 },
              ].map((item) => {
                const Icon = item.icon;
                const active = nav === item.label;
                return (
                  <button
                    key={item.label}
                    type="button"
                    onClick={() => setNav(item.label)}
                    className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors ${
                      active
                        ? "bg-[#171c29] text-[#f2f4f8]"
                        : "text-[#7a8499] hover:text-[#cbd3e1]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">{item.label}</span>
                  </button>
                );
              })}
            </div>
            <div className="truncate rounded border border-[#1a1f2e] bg-[#090b10] px-2 py-1 font-mono text-[9px] text-[#7a8499]">
              {briefName}
            </div>
          </div>

          {/* Nested App Content Area */}
          <div className="space-y-3 p-3.5">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-1.5 text-base font-semibold tracking-tight text-[#f2f4f8]">
                  <span>Welcome, Jane!</span>
                  <span className="rounded bg-[#1a2234] px-1.5 py-0.5 font-mono text-[10px] text-[#669df6]">
                    {nav}
                  </span>
                </div>
                <p className="mt-0.5 text-[11px] leading-relaxed text-[#7f899d]">
                  Live telemetry workspace compiled from {briefName} behind SentinelGate verification.
                </p>
              </div>
              <span className="rounded-md border border-[#26b899]/30 bg-[#102621] px-2 py-0.5 font-mono text-[10px] text-[#4ec9a0]">
                Verified DOM
              </span>
            </div>

            {/* Middle Split: Action Notice + Weekly Bar Chart */}
            <div className="grid gap-2.5 lg:grid-cols-[1.05fr_1fr]">
              <div className="flex flex-col justify-between rounded-lg border border-[#1b202e] bg-[#10131d] p-2.5">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-[#f5a524]/40 bg-[#1f1910]">
                    <span className="h-2.5 w-2.5 rounded-full bg-[#f5a524]" />
                  </div>
                  <div className="min-w-0">
                    <div className="truncate text-xs font-medium text-[#e6eaf2]">
                      Dashboard action verified
                    </div>
                    <div className="truncate font-mono text-[10px] text-[#7c869b]">
                      chain_problems=0 · gate=active
                    </div>
                  </div>
                </div>
                <div className="mt-3 flex items-center justify-between border-t border-[#181d2b] pt-2 text-[10px] text-[#8a94a8]">
                  <span>Target: app/frontend</span>
                  <span className="inline-flex items-center gap-0.5 text-[#f5a524]">
                    Inspect <ChevronRight className="h-3 w-3" />
                  </span>
                </div>
              </div>

              <div className="rounded-lg border border-[#1b202e] bg-[#10131d] p-2.5">
                <div className="mb-2 flex items-center justify-between text-[10px] text-[#8a94a8]">
                  <span>Customer throughput</span>
                  <span className="font-mono text-[#669df6]">+18.4%</span>
                </div>
                <div className="flex h-14 items-end gap-1.5">
                  {WEEKLY_BARS.map((bar) => (
                    <div key={bar.day} className="flex flex-1 flex-col items-center gap-1">
                      <div className="flex w-full items-end justify-center gap-0.5">
                        <div
                          style={{ height: `${Math.round(bar.a * 0.44)}px` }}
                          className="w-1.5 rounded-t bg-[#4cc2ff]"
                        />
                        <div
                          style={{ height: `${Math.round(bar.b * 0.44)}px` }}
                          className="w-1.5 rounded-t bg-[#f5a524]/85"
                        />
                      </div>
                      <span className="font-mono text-[8px] text-[#667085]">{bar.day[0]}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* Bottom Two Cards: Conversion Metric & Browser Session Donut */}
            <div className="grid gap-2.5 sm:grid-cols-2">
              <div className="rounded-lg border border-[#1b202e] bg-[#10131d] p-2.5">
                <div className="flex items-center justify-between text-[10px] text-[#8a94a8]">
                  <span className="inline-flex items-center gap-1">
                    <FolderKanban className="h-3 w-3 text-[#4cc2ff]" />
                    Account metrics
                  </span>
                  <span className="rounded bg-[#112620] px-1.5 py-0.5 font-mono text-[9px] text-[#4ec9a0]">
                    LIVE
                  </span>
                </div>
                <div className="mt-2 flex items-baseline gap-2">
                  <span className="font-mono text-xl font-semibold text-[#f2f4f8]">4,152</span>
                  <span className="text-[10px] text-[#7c869b]">active seats</span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#1a1f2e]">
                  <div className="h-full w-[76%] rounded-full bg-gradient-to-r from-[#4cc2ff] to-[#4ec9a0]" />
                </div>
              </div>

              <div className="flex items-center justify-between rounded-lg border border-[#1b202e] bg-[#10131d] p-2.5">
                <div className="space-y-1">
                  <div className="text-[11px] font-medium text-[#e4e8f0]">Browser Session</div>
                  <div className="text-[10px] text-[#7c869b]">Verified passes</div>
                  <div className="font-mono text-[10px] text-[#f5a524]">100% gated</div>
                </div>
                <div className="relative flex h-12 w-12 items-center justify-center rounded-full border-4 border-[#1f2637]">
                  <span className="absolute inset-0 rounded-full border-4 border-t-[#f5a524] border-r-[#4cc2ff] border-b-[#4ec9a0] border-l-transparent" />
                  <span className="font-mono text-xs font-semibold text-[#f2f4f8]">9.90</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Preview Footer: Change Summary */}
      <div className="border-t border-[#191d29] bg-[#0d1018] px-3.5 py-2.5 text-[11px]">
        <div className="mb-1 flex items-center gap-1.5 font-medium text-[#cbd3e1]">
          <CheckCircle2 className="h-3.5 w-3.5 text-[#4ec9a0]" />
          <span>Change summary</span>
        </div>
        <ul className="space-y-0.5 pl-5 text-[#8892a7]">
          {changeNotes.map((note) => (
            <li key={note} className="list-disc">
              {note}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
