"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Icon } from "./icons";

interface Ask {
  what: string;
  answer: "" | "yes" | "no";
}
interface Job {
  id: string;
  at: number;
  where: string;
  goal: string;
  status: string;
  result: string;
  seconds: number;
  by_hand: number | null;
  asks: Ask[];
}
interface Totals {
  jobs: number;
  done: number;
  asked: number;
  yes: number;
  no: number;
  saved_seconds: number;
  with_a_number: number;
}
interface Regular {
  id: number;
  goal: string;
  when: string;
  uses: string[];
  next_at: number;
  paused: boolean;
  running: boolean;
}
interface News {
  id: number;
  at: number;
  kind: string;
  title: string;
  body: string;
}
interface Fact {
  id: number;
  text: string;
}
type Tab = "regular" | "done" | "knows";

const TABS: [Tab, string][] = [
  ["regular", "Regular"],
  ["done", "Done"],
  ["knows", "Remembers"],
];
const ENDED: Record<string, string> = {
  working: "Working on it",
  done: "Done",
  partly_done: "Partly done",
  stopped: "Stopped by you",
  refused: "You said no",
  failed: "Didn’t finish",
  no_answer: "No answer from you, so nothing was done",
  cut_off: "Cut off",
};
const HOW_OFTEN: [string, string][] = [
  ["daily", "Every day"],
  ["weekdays", "Monday to Friday"],
  ["monday", "Every Monday"],
  ["friday", "Every Friday"],
  ["hours", "Every 3 hours"],
];
const IDEAS = [
  "A short brief on today’s weather in Chennai and what to carry",
  "The three biggest technology stories today, with links",
  "Tell me when a new date for the exam is announced",
];
const BY_HAND = [5, 15, 30, 60];

const minutes = (seconds: number) => {
  const m = Math.round(Math.abs(seconds) / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
};
const took = (seconds: number) => (seconds < 60 ? `${Math.max(1, Math.round(seconds))} sec` : minutes(seconds));
const moment = (at: number) => {
  const d = new Date(at * 1000);
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", hour12: true });
  const days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  const day =
    days === 0
      ? "today"
      : days === 1
        ? "tomorrow"
        : days === -1
          ? "yesterday"
          : d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
  return `${day}, ${time}`;
};

/** The jobs Orvima repeats, what it has done and what it asked, and what it was told to remember. */
export default function Work({
  home,
  password,
  open,
  onClose,
  onNews,
  onAgain,
}: {
  home: string;
  password: string;
  open: boolean;
  onClose: () => void;
  onNews: (count: number) => void;
  /** Put these words back in the message box. Nothing is sent. */
  onAgain: (goal: string) => void;
}) {
  const box = useRef<HTMLDialogElement | null>(null);
  const [tab, setTab] = useState<Tab>("regular");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [regular, setRegular] = useState<Regular[] | null>(null);
  const [news, setNews] = useState<News[]>([]);
  const [work, setWork] = useState<{ keeping: boolean; totals: Totals; jobs: Job[] } | null>(null);
  const [facts, setFacts] = useState<Fact[] | null>(null);
  const [goal, setGoal] = useState("");
  const [often, setOften] = useState("daily");
  const [at, setAt] = useState("08:00");
  const [uses, setUses] = useState<string[]>([]);
  const [fact, setFact] = useState("");
  const [sure, setSure] = useState("");

  const ask = useCallback(
    async (path: string, method = "GET", body?: unknown) => {
      const res = await fetch(`${home}/api/${path}`, {
        method,
        headers: { "Content-Type": "application/json", "X-API-Key": password },
        body: body === undefined ? undefined : JSON.stringify(body),
      }).catch(() => null);
      if (!res) throw new Error("Orvima didn’t answer. Try again.");
      if (path.startsWith("work/sheet")) return res.blob();
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const why = typeof data.detail === "string" ? data.detail : "that didn’t work. Try again";
        throw new Error(`${why[0].toUpperCase()}${why.slice(1)}.`);
      }
      return data;
    },
    [home, password]
  );

  const load = useCallback(
    async (which: Tab) => {
      try {
        if (which === "regular") {
          const [jobs, inbox] = await Promise.all([ask("standing"), ask("inbox")]);
          setRegular(jobs.jobs);
          setNews(inbox.news);
          onNews(inbox.news.length);
        } else if (which === "done") setWork(await ask("work?days=30"));
        else setFacts((await ask("memory")).facts);
      } catch (e) {
        setSaid(e instanceof Error ? e.message : "");
      }
    },
    [ask, onNews]
  );

  useEffect(() => {
    const look = () => ask("inbox").then((d) => onNews(d.news.length)).catch(() => undefined);
    look();
    const every = window.setInterval(look, 60000);
    return () => window.clearInterval(every);
  }, [ask, onNews]);

  useEffect(() => {
    const d = box.current;
    if (open && d && !d.open) d.showModal();
    if (!open) return;
    load(tab);
    const every = window.setInterval(() => load(tab), 8000);
    return () => window.clearInterval(every);
  }, [open, tab, load]);

  async function change(path: string, method: string, body?: unknown, done = "") {
    setBusy(true);
    setSure("");
    try {
      await ask(path, method, body);
      setSaid(done);
      return true;
    } catch (e) {
      setSaid(e instanceof Error ? e.message : "");
      return false;
    } finally {
      setBusy(false);
      await load(tab);
    }
  }

  async function takeAway() {
    try {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await ask("work/sheet"));
      link.download = "orvima-work.csv";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      setSaid("Saved as orvima-work.csv in your downloads.");
    } catch (e) {
      setSaid(e instanceof Error ? e.message : "");
    }
  }

  /** Deleting takes two presses, and the second says what goes. */
  const twice = (key: string, first: string, second: string, run: () => void) => (
    <button type="button" className={sure === key ? "btn k" : "btn"} onClick={() => (sure === key ? run() : setSure(key))}>
      {sure === key ? second : first}
    </button>
  );

  return (
    <dialog
      ref={box}
      className="work"
      aria-labelledby="work-h"
      onClose={() => {
        setSaid("");
        setSure("");
        onClose();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) e.currentTarget.close();
      }}
    >
      <header>
        <h2 id="work-h">Your work</h2>
        <button type="button" className="ib" aria-label="Close your work" onClick={() => box.current?.close()}>
          <Icon n="x" />
        </button>
      </header>
      <div className="seg" role="group" aria-label="What to look at">
        {TABS.map(([v, name]) => (
          <button
            key={v}
            type="button"
            aria-pressed={tab === v}
            onClick={() => {
              setSaid("");
              setSure("");
              setTab(v);
            }}
          >
            {name}
          </button>
        ))}
      </div>
      <p className="state" role="status">
        {said}
      </p>

      {tab === "regular" && (
        <div className="rows">
          {news.length > 0 && (
            <section>
              <h3>News for you</h3>
              {news.map((n) => (
                <article key={n.id} className={n.kind === "news" ? "" : "warn"}>
                  <b>{n.title}</b>
                  <p>{n.body}</p>
                  <footer>
                    <small>{moment(n.at)}</small>
                    <button type="button" className="btn" disabled={busy} onClick={() => change(`inbox/${n.id}/read`, "POST")}>
                      Got it
                    </button>
                  </footer>
                </article>
              ))}
            </section>
          )}
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const when = often === "hours" ? "every 3 hours" : `${often} ${at}`;
              if (await change("standing", "POST", { goal: goal.trim(), when, uses }, "Saved. It runs while Orvima is open.")) {
                setGoal("");
                setUses([]);
              }
            }}
          >
            <label className="field">
              <b>A job for Orvima to repeat</b>
              <textarea rows={2} value={goal} maxLength={4000} placeholder={IDEAS[0]} onChange={(e) => setGoal(e.target.value)} />
            </label>
            {!goal && regular?.length === 0 && (
              <div className="ideas">
                {IDEAS.map((idea) => (
                  <button key={idea} type="button" onClick={() => setGoal(idea)}>
                    {idea}
                  </button>
                ))}
              </div>
            )}
            <div className="when">
              <select aria-label="How often" value={often} onChange={(e) => setOften(e.target.value)}>
                {HOW_OFTEN.map(([v, name]) => (
                  <option key={v} value={v}>
                    {name}
                  </option>
                ))}
              </select>
              {often !== "hours" && <input type="time" aria-label="At what time" required value={at} onChange={(e) => setAt(e.target.value)} />}
              <button type="submit" className="btn k" disabled={busy || !goal.trim()}>
                Save it
              </button>
            </div>
            <fieldset>
              <legend>On its own it only reads public pages. It may also:</legend>
              {(
                [
                  ["mail", "Read my recent mail, and send it to the free AI services I saved keys for"],
                  ["browser", "Use my signed-in browser, and ask me before anything risky"],
                ] as const
              ).map(([v, words]) => (
                <label key={v}>
                  <input
                    type="checkbox"
                    checked={uses.includes(v)}
                    onChange={(e) => setUses((u) => (e.target.checked ? [...u, v] : u.filter((x) => x !== v)))}
                  />
                  {words}
                </label>
              ))}
            </fieldset>
          </form>
          {regular?.map((j) => (
            <article key={j.id}>
              <b>{j.goal}</b>
              <p>
                {j.when[0].toUpperCase()}
                {j.when.slice(1)}
                {j.uses.includes("mail") && ", with your mail"}
                {j.uses.includes("browser") && ", in your browser"}
              </p>
              <footer>
                <small>{j.running ? "Working on it now" : j.paused ? "Paused" : `Next: ${moment(j.next_at)}`}</small>
                {!j.paused && !j.running && (
                  <button type="button" className="btn" disabled={busy} onClick={() => change(`standing/${j.id}/run`, "POST", undefined, "It starts within half a minute.")}>
                    Run now
                  </button>
                )}
                <button type="button" className="btn" disabled={busy} onClick={() => change(`standing/${j.id}/${j.paused ? "resume" : "pause"}`, "POST")}>
                  {j.paused ? "Carry on" : "Pause"}
                </button>
                {twice(`r${j.id}`, "Delete", "Delete this job", () => change(`standing/${j.id}`, "DELETE", undefined, "Deleted."))}
              </footer>
            </article>
          ))}
        </div>
      )}

      {tab === "done" && work && (
        <div className="rows">
          <dl>
            <div>
              <dt>Jobs done in 30 days</dt>
              <dd>{work.totals.done}</dd>
            </div>
            <div>
              <dt>Times it asked you</dt>
              <dd>
                {work.totals.asked}
                {work.totals.no > 0 && <small>You said no to {work.totals.no}</small>}
              </dd>
            </div>
            <div>
              <dt>{work.totals.saved_seconds < 0 ? "Slower than by hand" : "Time given back"}</dt>
              <dd>
                {work.totals.with_a_number ? minutes(work.totals.saved_seconds) : "–"}
                <small>{work.totals.with_a_number ? "By your own numbers" : "Say below how long a job takes you"}</small>
              </dd>
            </div>
          </dl>
          {work.jobs.length === 0 && (
            <p>{work.keeping ? "Nothing yet. Jobs you give Orvima from now on show up here." : "No record is being kept."}</p>
          )}
          {work.jobs.map((j) => (
            <article key={j.id}>
              <b>{j.goal}</b>
              {j.result && <p>{j.result}</p>}
              {j.asks.map((a, i) => (
                <p key={i} className="asked">
                  <Icon n={a.answer === "yes" ? "tick" : a.answer === "no" ? "x" : "lock"} />
                  It asked to {a.what}. {a.answer === "yes" ? "You said yes." : a.answer === "no" ? "You said no." : "No answer."}
                </p>
              ))}
              {(j.status === "done" || j.status === "partly_done") && (
                <div className="hand" role="group" aria-label={`How long “${j.goal}” takes you by hand`}>
                  <span>By hand this takes me</span>
                  {BY_HAND.map((m) => (
                    <button
                      key={m}
                      type="button"
                      aria-pressed={j.by_hand === m}
                      onClick={() => change(`work/${j.id}`, "POST", { minutes: j.by_hand === m ? null : m })}
                    >
                      {m === 60 ? "1 h" : `${m} min`}
                    </button>
                  ))}
                </div>
              )}
              <footer>
                <small>
                  {ENDED[j.status] || j.status}, {moment(j.at)}. {j.where}
                  {j.seconds > 0 && `, ${took(j.seconds)}`}
                </small>
                {j.status !== "working" && (
                  <>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        box.current?.close();
                        onAgain(j.goal);
                      }}
                    >
                      Ask again
                    </button>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        setGoal(j.goal);
                        setSure("");
                        setSaid("Choose how often, then press Save it.");
                        setTab("regular");
                      }}
                    >
                      Make it regular
                    </button>
                  </>
                )}
                {twice(j.id, "Delete", "Delete this one", () => change(`work/${j.id}`, "DELETE", undefined, "Deleted."))}
              </footer>
            </article>
          ))}
          <div className="acts">
            {work.jobs.length > 0 && (
              <button type="button" className="btn" onClick={takeAway}>
                <Icon n="file" />
                Save as a spreadsheet
              </button>
            )}
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => change("work/keep", "POST", { on: !work.keeping }, work.keeping ? "New jobs are no longer written down." : "New jobs are written down again.")}
            >
              {work.keeping ? "Stop keeping a record" : "Keep a record"}
            </button>
            {work.jobs.length > 0 && twice("all", "Delete everything", "Delete the whole record", () => change("work", "DELETE", undefined, "Deleted."))}
          </div>
          <small>Kept only on this computer. What was typed isn’t kept. Passwords and card numbers in a request are hidden when Orvima spots them.</small>
        </div>
      )}

      {tab === "knows" && (
        <div className="rows">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (await change("memory", "POST", { text: fact.trim() }, "I’ll remember that.")) setFact("");
            }}
          >
            <label className="field">
              <b>Something Orvima should always know</b>
              <small>It goes to the AI along with your jobs, so leave out passwords.</small>
              <input value={fact} maxLength={500} placeholder="My shop is closed on Sundays" onChange={(e) => setFact(e.target.value)} />
            </label>
            <button type="submit" className="btn k" disabled={busy || !fact.trim()}>
              Remember it
            </button>
          </form>
          {facts?.length === 0 && <p>Nothing yet. Orvima remembers only what you write here, never what it reads on a page.</p>}
          {facts?.map((f) => (
            <article key={f.id} className="line">
              <p>{f.text}</p>
              {twice(`f${f.id}`, "Forget", "Forget this", () => change(`memory/${f.id}`, "DELETE", undefined, "Forgotten."))}
            </article>
          ))}
        </div>
      )}
    </dialog>
  );
}
