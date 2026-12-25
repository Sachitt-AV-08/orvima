"use client";

import Made, { type MadeThing } from "./Made";
import { useEffect, useRef, useState } from "react";
import { Icon } from "./icons";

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
  made?: MadeThing;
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

interface StageProps {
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

/** What Orvima made, what it is looking at, and what it is waiting for. */
export default function Stage({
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
}: StageProps) {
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

  const again = () => {
    setFrameError(false);
    setFrameTick((t) => t + 1);
  };
  const pick = (t: typeof tab) => {
    onTabChange(t);
    if (t === "screen") again();
  };

  async function download() {
    if (!artifact?.downloadUrl) return;
    const url = artifact.downloadUrl;
    try {
      const headers: Record<string, string> = {};
      if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
      const res = await fetch(`${url}${url.includes("?") ? "&" : "?"}download=1`, { headers });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const objUrl = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = url.split("/").pop()?.split("?")[0] || "orvima.pdf";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(objUrl);
    } catch {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  }

  const isPdf = Boolean(artifact?.url && !artifact.html && artifact.url.toLowerCase().includes(".pdf"));

  return (
    <aside className="pane stage" aria-label="What Orvima is looking at" hidden={!open}>
      <header>
        <div className="seg" role="group" aria-label="Show">
          <button type="button" aria-pressed={tab === "artifact"} onClick={() => pick("artifact")}>
            Made
          </button>
          <button type="button" aria-pressed={tab === "screen"} onClick={() => pick("screen")}>
            Screen
          </button>
          <button type="button" aria-pressed={tab === "gate"} onClick={() => pick("gate")}>
            Waiting{pendingApprovals.length > 0 ? ` (${pendingApprovals.length})` : ""}
          </button>
        </div>
        <button
          type="button"
          className="ib"
          aria-label="Refresh"
          onClick={() => {
            onRefresh();
            again();
          }}
        >
          <Icon n="again" />
        </button>
        <button type="button" className="ib" aria-label="Close this panel" onClick={onClose}>
          <Icon n="x" />
        </button>
      </header>
      <div className="view">
        {tab === "artifact" && !artifact && <p className="cap">Pages, pictures, models and clips that Orvima makes show up here.</p>}
        {tab === "artifact" && artifact && (
          <>
            <h2>{artifact.title}</h2>
            {artifact.kind === "html" && (artifact.html || artifact.url) && (
              <div className="win page">
                {isPdf ? (
                  <object data={artifact.url} type="application/pdf" aria-label={artifact.title}>
                    <p className="cap">This browser can’t show the PDF here. Save it instead.</p>
                  </object>
                ) : (
                  <iframe
                    title={artifact.title}
                    sandbox="allow-scripts"
                    srcDoc={artifact.html || undefined}
                    src={artifact.html ? undefined : artifact.url}
                  />
                )}
              </div>
            )}
            {artifact.made && <Made thing={artifact.made} base={base} password={orvimaApiKey.trim()} />}
            {artifact.kind === "image" && artifact.url && (
              <div className="win">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={artifact.url} alt={artifact.title} />
              </div>
            )}
            {artifact.kind === "video" && artifact.url && (
              <div className="win">
                <video src={artifact.url} controls autoPlay loop muted playsInline />
              </div>
            )}
            {artifact.kind === "voice" && artifact.url && <audio key={artifact.id} src={artifact.url} controls />}
            {(artifact.downloadUrl || artifact.openUrl) && (
              <div className="acts">
                {artifact.downloadUrl && (
                  <button type="button" className="btn k" onClick={download}>
                    Save the PDF
                  </button>
                )}
                {artifact.openUrl && (
                  <a className="btn" href={artifact.openUrl} target="_blank" rel="noreferrer">
                    Open in a new tab
                  </a>
                )}
              </div>
            )}
            {artifact.content && <pre tabIndex={0}>{artifact.content}</pre>}
          </>
        )}

        {tab === "screen" && (
          <>
            <select aria-label="Which device" value={activePeer} onChange={(e) => { onPeerChange(e.target.value); again(); }}>
              {remotePeers.length === 0 && <option value="local:desktop">This computer</option>}
              {remotePeers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.hostname || p.id} ({p.kind})
                </option>
              ))}
            </select>
            {!frameError && frameBlobUrl ? (
              <div className="win">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={frameBlobUrl} alt="The device’s screen, a moment ago" />
              </div>
            ) : (
              <p className="cap">
                No picture from this device. Start Orvima on it, or link your Android phone, then press Refresh.
              </p>
            )}
          </>
        )}

        {tab === "gate" && (
          <>
            {pendingApprovals.length === 0 && (
              <p className="cap">
                {gateStatus === "on" ? "Nothing is waiting for your yes." : "Orvima isn’t reporting anything that needs your yes."}
              </p>
            )}
            {pendingApprovals.map((a) => (
              <section key={a.id} className="hold">
                <h2>{a.target}</h2>
                <p>{a.reason}</p>
                <div className="acts">
                  <button type="button" className="btn" onClick={() => onResolveApproval(a.id, "deny")}>
                    Not now
                  </button>
                  <button type="button" className="btn go" onClick={() => onResolveApproval(a.id, "approve")}>
                    Yes, do it
                  </button>
                </div>
              </section>
            ))}
          </>
        )}
      </div>
    </aside>
  );
}
