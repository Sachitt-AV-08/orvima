"use client";

import { useEffect, useRef, useState } from "react";
import { Icon, type IconName } from "./icons";
import Keys, { type KeyState } from "./Keys";

const HOLD = 700;

export interface FirstJob {
  text: string;
  icon: IconName;
  run: () => void;
}

/** The first few minutes with Orvima: an AI key, its voice, how it asks, and a first job. Every step can be skipped. */
export default function Guide({
  home,
  password,
  keys,
  hasAi,
  jobs,
  onKeys,
  onDone,
}: {
  home: string;
  password: string;
  keys: KeyState[];
  hasAi: boolean;
  jobs: FirstJob[];
  onKeys: () => Promise<void>;
  onDone: () => void;
}) {
  const [step, setStep] = useState(0);
  const [all, setAll] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);

  useEffect(() => {
    if (moved.current) title.current?.focus({ preventScroll: true });
  }, [step]);

  function go(to: number) {
    moved.current = true;
    setStep(to);
  }

  const TITLES = ["Give it a mind", "Hear it, and let it hear you", "It asks before it matters", "What shall we do first?"];

  return (
    <section className="guide" aria-label="Setting up Orvima">
      <div className="rise" style={{ "--at": step / (TITLES.length - 1) } as React.CSSProperties} aria-hidden="true">
        <i />
      </div>
      <p className="at">
        Step {step + 1} of {TITLES.length}
      </p>
      <h2 ref={title} tabIndex={-1}>
        {TITLES[step]}
      </h2>

      {step === 0 && (
        <>
          <p>
            Orvima thinks with an AI service, and you choose which. One free key is enough to start, and the key stays on this computer.
          </p>
          <Keys home={home} password={password} keys={all ? keys : keys.filter((k, n) => n === 0 || k.saved)} onChange={onKeys} />
          {!all && keys.some((k, n) => n > 0 && !k.saved) && (
            <button type="button" className="btn" style={{ justifySelf: "start" }} onClick={() => setAll(true)}>
              Use another service
            </button>
          )}
          <p className="tiny">Free services may keep what you send them, so leave out anything private.</p>
        </>
      )}
      {step === 1 && <Voice />}
      {step === 2 && <Ask />}
      {step === 3 && (
        <>
          <p>Pick one, or close this and ask in your own words.</p>
          <div className="jobs">
            {jobs.map((j) => (
              <button
                key={j.text}
                type="button"
                onClick={() => {
                  onDone();
                  j.run();
                }}
              >
                <Icon n={j.icon} />
                <span>{j.text}</span>
              </button>
            ))}
          </div>
        </>
      )}

      <div className="acts">
        {step > 0 && (
          <button type="button" className="btn" onClick={() => go(step - 1)}>
            Back
          </button>
        )}
        {step < TITLES.length - 1 && (
          <button type="button" className="btn k" onClick={() => go(step + 1)}>
            {step === 0 && !hasAi ? "Do this later" : "Next"}
          </button>
        )}
        <button type="button" className="btn plain" onClick={onDone}>
          {step < TITLES.length - 1 ? "Skip the setup" : "Close"}
        </button>
      </div>
    </section>
  );
}

/** Orvima's voice on request, and a microphone check that keeps nothing. */
function Voice() {
  const [playing, setPlaying] = useState(false);
  const [mic, setMic] = useState<"" | "asking" | "on" | "heard" | "no">("");
  const [loud, setLoud] = useState(0);
  const audio = useRef<HTMLAudioElement | null>(null);
  const stop = useRef<() => void>(() => {});

  useEffect(
    () => () => {
      audio.current?.pause();
      stop.current();
      stop.current = () => {};
    },
    []
  );

  function hear() {
    audio.current?.pause();
    const a = new Audio("/glass/hello.mp3");
    audio.current = a;
    a.onended = () => setPlaying(false);
    setPlaying(true);
    a.play().catch(() => setPlaying(false));
  }

  async function listen() {
    setMic("asking");
    let gone = false;
    stop.current = () => {
      gone = true;
    };
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (gone) return stream.getTracks().forEach((t) => t.stop());
      const ctx = new AudioContext();
      const ear = ctx.createAnalyser();
      ctx.createMediaStreamSource(stream).connect(ear);
      const wave = new Uint8Array(ear.fftSize);
      let heard = 0;
      const timer = window.setInterval(() => {
        ear.getByteTimeDomainData(wave);
        const level = Math.min(1, Math.sqrt(wave.reduce((s, v) => s + ((v - 128) / 128) ** 2, 0) / wave.length) * 7);
        setLoud(level);
        if (level > 0.25 && ++heard === 4) setMic("heard");
      }, 60);
      const end = window.setTimeout(() => {
        stop.current();
        setMic((m) => (m === "on" ? "" : m));
      }, 15000);
      stop.current = () => {
        window.clearInterval(timer);
        window.clearTimeout(end);
        stream.getTracks().forEach((t) => t.stop());
        void ctx.close();
        setLoud(0);
        stop.current = () => {};
      };
      setMic("on");
    } catch {
      setMic("no");
    }
  }

  return (
    <>
      <p>You can type, or just talk. Orvima answers in this voice.</p>
      <div className="two">
        <button type="button" onClick={hear}>
          <Icon n="wave" />
          <span>
            <b>{playing ? "Playing" : "Hear Orvima"}</b>
            <small>A short hello</small>
          </span>
        </button>
        <button type="button" onClick={listen} disabled={mic === "asking" || mic === "on"}>
          <Icon n="mic" />
          <span>
            <b>{mic === "heard" ? "I can hear you" : mic === "on" ? "Say something" : "Try your microphone"}</b>
            {mic === "on" || mic === "heard" ? (
              <i className="meter" style={{ "--loud": loud } as React.CSSProperties} />
            ) : (
              <small>{mic === "asking" ? "Say yes to the question that pops up" : "Nothing is recorded or sent"}</small>
            )}
          </span>
        </button>
      </div>
      <p role="status" className="tiny">
        {mic === "heard" && "Your microphone works."}
        {mic === "no" && "The microphone is off for Orvima, or none is plugged in. You can still type everything."}
      </p>
    </>
  );
}

/** A practice question. Nothing real is behind it. */
function Ask() {
  const [held, setHeld] = useState(0);
  const [answer, setAnswer] = useState<"" | "yes" | "no">("");
  const timer = useRef<number>(0);

  function let_go() {
    window.clearInterval(timer.current);
    setHeld(0);
  }
  function hold() {
    window.clearInterval(timer.current);
    const from = performance.now();
    timer.current = window.setInterval(() => {
      const p = Math.min(1, (performance.now() - from) / HOLD);
      setHeld(p);
      if (p === 1) {
        let_go();
        setAnswer("yes");
      }
    }, 16);
  }
  useEffect(() => () => window.clearInterval(timer.current), []);

  return (
    <>
      <p>Before it sends, pays or deletes, Orvima stops and shows you a card like this. Try it. This one is only practice.</p>
      {answer ? (
        <div className="after" role="status">
          <p>
            <b>{answer === "yes" ? "That’s a yes" : "That’s a no"}</b>
            {answer === "yes" ? "Holding for a moment means you can’t agree by accident." : "Orvima leaves it undone and tells you where it stopped."}
          </p>
          <button type="button" className="btn" onClick={() => setAnswer("")}>
            Try again
          </button>
        </div>
      ) : (
        <div className="hold" role="group" aria-label="A practice question">
          <h3>May I send the invoice?</h3>
          <p>Practice only: ₹4,500 to a made-up customer</p>
          <div className="acts">
            <button type="button" className="btn" onClick={() => setAnswer("no")}>
              Not now
            </button>
            <button
              type="button"
              className="btn go"
              style={{ "--p": held } as React.CSSProperties}
              onPointerDown={(e) => {
                if (e.button === 0) hold();
              }}
              onPointerUp={let_go}
              onPointerLeave={let_go}
              onPointerCancel={let_go}
              onContextMenu={(e) => e.preventDefault()}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  if (!e.repeat) hold();
                }
              }}
              onKeyUp={let_go}
              onBlur={let_go}
            >
              <span>{held > 0 ? "Keep holding" : "Hold to say yes"}</span>
            </button>
          </div>
        </div>
      )}
    </>
  );
}
