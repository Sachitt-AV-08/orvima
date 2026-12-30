"use client";

import { useEffect, useState } from "react";

const CHOICES = [
  ["sun", "Sun on the screen", "When Orvima’s window is away, a small sun shows what it’s doing. Click it to come back."],
  ["cursor", "Orvima’s own cursor", "A ring with an orange dot flies to what Orvima presses. Your mouse stays yours where the app allows it."],
  ["drawing", "Pointing and drawing", "Orvima can circle, underline and label things on your screen. It never clicks when it does."],
  ["voice", "Say it too", "Orvima can say a line about what it points at."],
  ["hole", "Make room for a job", "When a job opens an app, Orvima’s window falls into a small black hole and becomes the sun."],
  ["motion", "Movement", "The sun’s water moves and lines draw themselves. Off, everything just appears."],
  ["key", "Shortcut key", "Press Windows + Alt + O in any program to call Orvima. Press it again to send it away."],
  ["in_shares", "Show in screen shares", "Others in a call see the sun and drawings too. Off, only you see them."],
] as const;

/** The sun at the edge of the screen. Only Orvima's app for Windows has it, so anywhere else this shows nothing. */
export default function Sun({ home, password }: { home: string; password: string }) {
  const [on, setOn] = useState<Record<string, boolean> | null>(null);
  const [taken, setTaken] = useState(false);
  const [said, setSaid] = useState("");

  async function ask(path: string, body?: object) {
    const res = await fetch(`${home}/api/sun${path}`, {
      method: body ? "POST" : "GET",
      headers: { "Content-Type": "application/json", "X-API-Key": password },
      body: body && JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That didn’t work.");
    if (data.settings) setTaken(!!data.key_taken);
    return data;
  }

  useEffect(() => {
    let gone = false;
    ask("").then((d) => !gone && d.here && setOn(d.settings), () => {});
    return () => {
      gone = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [home, password]);

  async function send(path: string, body: object) {
    setSaid("");
    try {
      const data = await ask(path, body);
      if (data.settings) setOn(data.settings);
    } catch (e) {
      setSaid(e instanceof TypeError ? "Orvima didn’t answer. Try again." : (e as Error).message);
    }
  }

  if (!on) return null;
  return (
    <>
      {CHOICES.map(([name, title, about]) => (
        <div key={name} className="onoff">
          <span>
            <b>{title}</b>
            <small>
              {name === "key" && taken && on.key ? "Another program uses Windows + Alt + O, so it can’t call Orvima now." : about}
            </small>
          </span>
          <div className="seg" role="group" aria-label={title}>
            {[true, false].map((v) => (
              <button key={String(v)} type="button" aria-pressed={on[name] === v} onClick={() => send("", { [name]: v })}>
                {v ? "On" : "Off"}
              </button>
            ))}
          </div>
        </div>
      ))}
      <div>
        <span>
          <b>Draw it yourself</b>
          <small role="status">{said || "Orvima’s window steps aside and you get a pen. Press Esc to stop."}</small>
        </span>
        <div className="acts">
          <button type="button" className="btn" onClick={() => send("/draw", { act: "pen" })}>
            Draw on the screen
          </button>
          <button type="button" className="btn" onClick={() => send("/draw", { act: "board" })}>
            Whiteboard
          </button>
        </div>
      </div>
    </>
  );
}
