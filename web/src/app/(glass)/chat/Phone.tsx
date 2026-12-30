"use client";

import { useCallback, useEffect, useRef, useState } from "react";

interface LinkedPhone {
  id: string;
  name: string;
  linked: number;
  seen: number;
  online: boolean;
}

interface Code {
  code: string;
  qr: string;
  /** When it stops working, in this page's own time. */
  until: number;
  /** The phones that were linked before, so a new one is noticed. */
  before: string[];
}

function lastSeen(p: LinkedPhone): string {
  if (p.online) return "Online now";
  const at = new Date(p.seen * 1000);
  const time = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (at.toDateString() === new Date().toDateString()) return `Last seen today at ${time}`;
  return `Last seen ${at.toLocaleDateString([], { day: "numeric", month: "short" })} at ${time}`;
}

/** Link the owner's phone to this computer, see which phones are linked, and remove one. */
export default function Phone({ home, password, open }: { home: string; password: string; open: boolean }) {
  const [phones, setPhones] = useState<LinkedPhone[] | null>(null);
  const [code, setCode] = useState<Code | null>(null);
  const [left, setLeft] = useState(0);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [sure, setSure] = useState("");
  const panelRef = useRef<HTMLDivElement | null>(null);
  const startRef = useRef<HTMLButtonElement | null>(null);
  /** The part that had the keyboard is about to go. */
  const back = useRef(false);

  const ask = useCallback(
    async (path: string, method = "GET") => {
      const res = await fetch(`${home}/api/phones${path}`, { method, headers: { "X-API-Key": password } });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That didn’t work.");
      return data;
    },
    [home, password],
  );

  const wrong = (e: unknown) => setSaid(e instanceof TypeError ? "Orvima didn’t answer. Try again." : (e as Error).message);

  /** The code is gone from the page, and the keyboard goes back to the button that asked for it. */
  const put = useCallback((words: string) => {
    back.current = true;
    setCode(null);
    setSaid(words);
  }, []);
  useEffect(() => {
    if (!back.current || code) return;
    back.current = false;
    const now = document.activeElement;
    if (!now || now === document.body || now.tagName === "DIALOG") startRef.current?.focus({ preventScroll: true });
  });

  // Every 2 seconds while a phone is being linked, and now and then while Settings is open.
  useEffect(() => {
    if (!open) return;
    let gone = false;
    const look = async () => {
      try {
        const data = await ask("");
        if (gone) return;
        setPhones(data.phones);
        if (!code) return;
        const fresh = (data.phones as LinkedPhone[]).find((p) => !code.before.includes(p.id));
        if (fresh) put(`${fresh.name} is linked`);
        else if (!data.open) put(Date.now() >= code.until ? "The code ran out. Press Link my phone for a new one." : "Linking has stopped. Press Link my phone for a new code.");
      } catch {
        // Asked again in a moment.
      }
    };
    look();
    const every = setInterval(look, code ? 2000 : 10000);
    return () => {
      gone = true;
      clearInterval(every);
    };
  }, [open, code, ask, put]);

  useEffect(() => {
    if (!code) return;
    const tick = () => {
      const now = Math.max(0, Math.ceil((code.until - Date.now()) / 1000));
      setLeft(now);
      if (!now) put("The code ran out. Press Link my phone for a new one.");
    };
    tick();
    const every = setInterval(tick, 1000);
    return () => clearInterval(every);
  }, [code, put]);

  // Settings was closed: a code nobody can see must not go on working.
  useEffect(() => {
    if (open || !code) return;
    setCode(null);
    ask("/link", "DELETE").catch(() => {});
  }, [open, code, ask]);
  useEffect(() => {
    if (!open) {
      setSaid("");
      setSure("");
    }
  }, [open]);

  async function start() {
    setBusy(true);
    setSaid("");
    setSure("");
    try {
      const before = (await ask("")).phones as LinkedPhone[];
      const data = await ask("/link", "POST");
      setPhones(before);
      setLeft(data.seconds);
      setCode({ code: data.code, qr: data.qr, until: Date.now() + data.seconds * 1000, before: before.map((p) => p.id) });
      setTimeout(() => panelRef.current?.focus(), 20);
    } catch (e) {
      wrong(e);
    }
    setBusy(false);
  }

  async function stop() {
    put("");
    await ask("/link", "DELETE").catch(wrong);
  }

  async function remove(p: LinkedPhone) {
    setSure("");
    try {
      await ask(`/${encodeURIComponent(p.id)}`, "DELETE");
      setPhones((all) => all && all.filter((x) => x.id !== p.id));
      put(`${p.name} is removed. It can’t reach this computer any more.`);
    } catch (e) {
      wrong(e);
    }
  }

  if (!phones && !said) return null;
  return (
    <div className="col fone">
      <span>
        <b>Your phone</b>
        <small>
          Link your phone to use this computer from it: see the screen, press and type, give it jobs and say yes to a step. Both
          need to be on the same network.
        </small>
      </span>
      {code ? (
        <div className="code" ref={panelRef} tabIndex={-1} role="group" aria-labelledby="fone-how">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={`data:image/svg+xml,${encodeURIComponent(code.qr)}`} alt="QR code that links your phone" width={220} height={220} />
          <div>
            <p id="fone-how">Open Orvima on your phone, press Link to my computer, and scan this.</p>
            <p>
              <small>Or type this code</small>
              <strong>{code.code}</strong>
            </p>
            <small role="timer">
              It works for {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")} more, for one phone
            </small>
            <button type="button" className="btn" onClick={stop}>
              Cancel
            </button>
          </div>
          {/Windows/.test(navigator.userAgent) && (
            <small>Windows may ask whether Orvima may be reached on your network. Allow it on private networks.</small>
          )}
        </div>
      ) : (
        <button type="button" className="btn k" ref={startRef} disabled={busy} onClick={start}>
          Link my phone
        </button>
      )}
      <p className="fone-said" role="status">
        {said}
      </p>
      {!!phones?.length && (
        <ul aria-label="Linked phones">
          {phones.map((p) => (
            <li key={p.id}>
              <span>
                <b>{p.name}</b>
                <small className="state">
                  <i className={p.online ? "ok" : ""} />
                  {sure === p.id ? "It will need a new code to come back." : lastSeen(p)}
                </small>
              </span>
              {sure === p.id ? (
                <span className="acts">
                  <button type="button" className="btn k" autoFocus onClick={() => remove(p)} aria-label={`Yes, remove ${p.name}`}>
                    Yes, remove
                  </button>
                  <button type="button" className="btn" onClick={() => setSure("")} aria-label={`Keep ${p.name}`}>
                    Keep
                  </button>
                </span>
              ) : (
                <button type="button" className="btn" onClick={() => setSure(p.id)} aria-label={`Remove ${p.name}`}>
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
