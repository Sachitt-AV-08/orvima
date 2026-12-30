"use client";

import { useEffect, useState } from "react";

export interface MadeThing {
  kind: "image" | "video" | "3d";
  title: string;
  /** Where the server keeps it, such as /api/media/files/0123456789.png */
  url: string;
  modelUrl?: string;
}

const CALLED = { image: "picture", video: "clip", "3d": "3D model" } as const;

/** A picture, clip or 3D model Orvima made, with a way to keep it. */
export default function Made({ thing, base, password }: { thing: MadeThing; base: string; password: string }) {
  const [src, setSrc] = useState("");
  const [gone, setGone] = useState("");

  useEffect(() => {
    let address = "";
    const stop = new AbortController();
    setSrc("");
    setGone("");
    get(base + thing.url, password, stop.signal)
      .then((blob) => {
        address = URL.createObjectURL(blob);
        setSrc(address);
      })
      .catch((e) => {
        if (stop.signal.aborted) return;
        setGone(e.message === "404" ? `This ${CALLED[thing.kind]} is no longer on the computer.` : `I can’t open this ${CALLED[thing.kind]} right now.`);
      });
    return () => {
      stop.abort();
      if (address) URL.revokeObjectURL(address);
    };
  }, [thing.url, thing.kind, base, password]);

  async function save(url: string) {
    try {
      const address = URL.createObjectURL(await get(base + url, password));
      const a = document.createElement("a");
      a.href = address;
      a.download = `${thing.title.replace(/[\\/:*?"<>|.,\s]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "orvima"}${url.slice(url.lastIndexOf("."))}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(address), 60000);
    } catch {
      setGone(`I can’t save this ${CALLED[thing.kind]} right now.`);
    }
  }

  return (
    <figure className="made">
      {gone ? (
        <p className="cap">{gone}</p>
      ) : !src ? (
        <div className="made-wait" />
      ) : thing.kind === "video" ? (
        <video src={src} controls autoPlay loop muted playsInline onLoadedData={bringUp} />
      ) : (
        /* eslint-disable-next-line @next/next/no-img-element */
        <img src={src} alt={thing.title} onLoad={bringUp} />
      )}
      {!gone && (
        <div className="acts">
          <button type="button" className="btn k" onClick={() => save(thing.modelUrl || thing.url)}>
            Save the {CALLED[thing.kind]}
          </button>
          {thing.modelUrl && (
            <button type="button" className="btn" onClick={() => save(thing.url)}>
              Save a picture of it
            </button>
          )}
        </div>
      )}
    </figure>
  );
}

/** It arrives after the words, so the chat has to move up once more to show all of it. */
function bringUp(e: { currentTarget: HTMLElement }) {
  const log = e.currentTarget.closest(".log");
  if (log && log.scrollHeight - log.scrollTop - log.clientHeight < 760) log.scrollTo({ top: log.scrollHeight });
}

async function get(url: string, password: string, signal?: AbortSignal): Promise<Blob> {
  const res = await fetch(url, { signal, headers: password ? { "X-API-Key": password } : {} });
  if (!res.ok) throw new Error(String(res.status));
  return res.blob();
}
