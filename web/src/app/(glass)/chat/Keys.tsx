"use client";

import { useState } from "react";

export interface KeyState {
  name: string;
  title: string;
  get: string;
  saved: boolean;
}

/** Save, check and remove the free AI keys Orvima keeps on this computer. A saved key is never sent back here. */
export default function Keys({
  home,
  password,
  keys,
  onChange,
}: {
  home: string;
  password: string;
  keys: KeyState[];
  onChange: () => Promise<void>;
}) {
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [said, setSaid] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");

  async function send(name: string, method: "POST" | "DELETE") {
    setBusy(name);
    setSaid((p) => ({ ...p, [name]: method === "POST" ? "Trying it" : "" }));
    let words = "";
    try {
      const res = await fetch(`${home}/api/keys/${name}`, {
        method,
        headers: { "Content-Type": "application/json", "X-API-Key": password },
        body: method === "POST" ? JSON.stringify({ key: typed[name].trim() }) : undefined,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) words = typeof data.detail === "string" ? data.detail : "That didn’t save.";
      else if (method === "DELETE") words = "Removed from this computer";
      else words = data.works ? "It works" : `Saved, but it didn’t answer: ${data.why}`;
      if (res.ok) setTyped((p) => ({ ...p, [name]: "" }));
    } catch {
      words = "Orvima didn’t answer. Try again.";
    }
    setSaid((p) => ({ ...p, [name]: words }));
    setBusy("");
    await onChange();
  }

  return (
    <div className="keys">
      {keys.map((k) => (
        <form
          key={k.name}
          onSubmit={(e) => {
            e.preventDefault();
            if (typed[k.name]?.trim()) send(k.name, "POST");
          }}
        >
          <span>
            <b>{k.title}</b>
            <a href={k.get} target="_blank" rel="noreferrer">
              Get a free key
            </a>
          </span>
          <input
            type="password"
            autoComplete="off"
            aria-label={`${k.title} key`}
            placeholder={k.saved ? "Saved. Paste a new one to replace it" : "Paste the key here"}
            value={typed[k.name] || ""}
            onChange={(e) => setTyped((p) => ({ ...p, [k.name]: e.target.value }))}
          />
          {k.saved && !typed[k.name]?.trim() ? (
            <button type="button" className="btn" disabled={busy === k.name} onClick={() => send(k.name, "DELETE")}>
              Remove
            </button>
          ) : (
            <button type="submit" className="btn k" disabled={busy === k.name || !typed[k.name]?.trim()}>
              Save
            </button>
          )}
          {said[k.name] && <p role="status">{said[k.name]}</p>}
        </form>
      ))}
    </div>
  );
}
