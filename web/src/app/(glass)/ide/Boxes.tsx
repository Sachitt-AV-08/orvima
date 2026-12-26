"use client";

import { useEffect, useRef, useState } from "react";
import { find, HITS, open, pathOf, secret, Unreadable, walk, type Doc, type Hit, type Item } from "./files";

/* The small windows over the code: looking through files, picking files to send, and making, renaming or deleting one. */

function Box({ label, onClose, children }: { label: string; onClose: () => void; children: React.ReactNode }) {
  const box = useRef<HTMLDialogElement | null>(null);
  useEffect(() => {
    if (!box.current?.open) box.current?.showModal();
  }, []);
  return (
    <dialog ref={box} aria-label={label} onClose={onClose} onClick={(e) => e.target === e.currentTarget && e.currentTarget.close()}>
      {children}
    </dialog>
  );
}
/** Closed by the browser itself, so the focus goes back to where it was. */
const shut = (from: Element) => from.closest("dialog")?.close();

export function Find({ tree, docs, onPick, onClose }: { tree: Item[]; docs: Record<string, Doc>; onPick: (h: Hit) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setHits([]);
    setBusy(Boolean(q.trim()));
    if (!q.trim()) return;
    const own = new AbortController();
    const t = window.setTimeout(() => find(tree, q, docs, own.signal, setHits).then(() => own.signal.aborted || setBusy(false)), 250);
    return () => {
      window.clearTimeout(t);
      own.abort();
    };
  }, [q, tree, docs]);
  const pick = (from: Element, h: Hit) => {
    shut(from);
    onPick(h);
  };
  const count = new Set(hits.map((h) => h.item.id)).size;
  const sum = `${hits.length} ${hits.length === 1 ? "line" : "lines"} in ${count} ${count === 1 ? "file" : "files"}`;
  return (
    <Box label="Find in files" onClose={onClose}>
      <input
        aria-label="Find in files"
        placeholder="Find in files"
        autoComplete="off"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && hits[0]) {
            e.preventDefault();
            pick(e.currentTarget, hits[0]);
          }
        }}
      />
      <p role="status">
        {!q.trim() ? "Files that can hold passwords are left out." : hits.length >= HITS ? `The first ${HITS} lines. Type more to narrow it down.` : busy ? (hits.length ? `${sum} so far…` : "Looking…") : hits.length ? sum : "Nothing found"}
      </p>
      <div>
        {hits.map((h) => (
          <button key={`${h.item.id}:${h.line}`} type="button" className="hit" onClick={(e) => pick(e.currentTarget, h)}>
            <span>{pathOf(h.item.id)}</span> <small>Line {h.line}</small> <code>{h.text}</code>
          </button>
        ))}
      </div>
    </Box>
  );
}

const MANY = 5000;

export function Also({ tree, now, ticks, onTick, onClose }: { tree: Item[]; now: string; ticks: Item[]; onTick: (x: Item, on: boolean) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [all, setAll] = useState<Item[] | null>(null);
  const [why, setWhy] = useState("");
  useEffect(() => {
    const own = new AbortController();
    const list: Item[] = [];
    walk(tree, own.signal, (x) => {
      if (!secret(x.name)) list.push(x);
      if (list.length >= MANY) own.abort();
    }).then(() => setAll(list));
    return () => own.abort();
  }, [tree]);
  const fit = (all || []).filter((x) => x.id !== now && pathOf(x.id).toLowerCase().includes(q.trim().toLowerCase()));
  async function tick(x: Item, on: boolean) {
    setWhy("");
    try {
      if (on) await open(x);
      onTick(x, on);
    } catch (e) {
      setWhy(`${x.name}: ${e instanceof Unreadable ? e.message : "I couldn’t open that file."}`);
    }
  }
  return (
    <Box label="Also look at" onClose={onClose}>
      <input aria-label="Find a file to add" placeholder="Also look at…" autoComplete="off" value={q} onChange={(e) => setQ(e.target.value)} />
      <p role="status" className={why ? "bad" : undefined}>
        {why || (!all ? "Looking…" : !fit.length ? "No other files" : fit.length > 60 ? "The first 60 files. Type a name to find others." : "Tick the files to send with your request. Files that can hold passwords aren’t listed.")}
        {!why && all && all.length >= MANY && ` This folder is very big, so only ${MANY} files are here.`}
      </p>
      <div>
        {fit.slice(0, 60).map((x) => (
          <label key={x.id} className="tick">
            <input type="checkbox" checked={ticks.some((t) => t.id === x.id)} onChange={(e) => tick(x, e.target.checked)} />
            <span>{pathOf(x.id)}</span>
          </label>
        ))}
      </div>
      <footer>
        <button type="button" className="btn k" onClick={(e) => shut(e.currentTarget)}>
          Done
        </button>
      </footer>
    </Box>
  );
}

/** Asks for a name, or only for a yes when there is no `name`. */
export function Sure({ title, note, name, yes, run, onClose }: { title: string; note?: string; name?: string; yes: string; run: (name: string) => Promise<void>; onClose: () => void }) {
  const [to, setTo] = useState(name || "");
  const [why, setWhy] = useState("");
  const busy = useRef(false);
  async function go(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    if (busy.current || (name !== undefined && !to.trim())) return;
    busy.current = true;
    try {
      if (!name || to.trim() !== name) await run(to.trim());
      shut(form);
    } catch (err) {
      setWhy(err instanceof Unreadable ? err.message : "That didn’t work. The file may be open in another program, or your browser can’t write there.");
    }
    busy.current = false;
  }
  return (
    <Box label={title} onClose={onClose}>
      <form onSubmit={go}>
        <h3>{title}</h3>
        {note && <p>{note}</p>}
        {name !== undefined && <input aria-label="Name" placeholder="Name" autoComplete="off" autoCapitalize="off" spellCheck={false} value={to} onChange={(e) => (setTo(e.target.value), setWhy(""))} />}
        {why && (
          <p role="alert" className="bad">
            {why}
          </p>
        )}
        <footer>
          <button type="button" className="btn f" onClick={(e) => shut(e.currentTarget)}>
            No
          </button>
          <button className="btn k" disabled={name !== undefined && !to.trim()}>
            {yes}
          </button>
        </footer>
      </form>
    </Box>
  );
}
