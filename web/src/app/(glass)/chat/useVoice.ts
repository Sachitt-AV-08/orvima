"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type VoiceState = "idle" | "listening" | "processing" | "speaking";
type VoiceMode = "call" | "dictate";

interface VoiceProps {
  backendUrl: string;
  mode?: "chat" | "agent" | "media";
  activePeer?: string;
  provider?: string;
  providerKey?: string;
  orvimaApiKey?: string;
  history?: Array<{ role: "user" | "assistant"; content: string }>;
  onDictation: (text: string) => void;
  onConversationTurn: (turn: {
    transcript: string;
    reply: string;
    audioUrl?: string | null;
    artifactUrl?: string | null;
    artifactHtmlUrl?: string | null;
    artifactHtml?: string | null;
    artifactTitle?: string | null;
    deviceAction?: boolean;
    sttMs?: number;
    llmMs?: number;
    ttsMs?: number;
  }) => void;
  onError: (msg: string) => void;
  /** Alt+V was pressed while nothing is running. */
  onShortcut: () => void;
}

const BAR_COUNT = 14;
const SPEECH_RMS_THRESHOLD = 0.025;
/** How long a pause ends your turn. Shorter feels quicker, but cuts off people who stop to think. */
const SILENCE_HANGOVER_MS = 850;
const MIN_TURN_MS = 550;
/** A pause this long may be the end, so what was said is read already. Going on talking throws that away. */
const EARLY_MS = 350;

function pickSupportedMime(): { mimeType?: string; ext: string } {
  if (typeof MediaRecorder === "undefined" || typeof MediaRecorder.isTypeSupported !== "function") {
    return { mimeType: undefined, ext: "webm" };
  }
  if (MediaRecorder.isTypeSupported("audio/webm;codecs=opus")) {
    return { mimeType: "audio/webm;codecs=opus", ext: "webm" };
  }
  if (MediaRecorder.isTypeSupported("audio/webm")) {
    return { mimeType: "audio/webm", ext: "webm" };
  }
  if (MediaRecorder.isTypeSupported("audio/mp4")) {
    return { mimeType: "audio/mp4", ext: "m4a" };
  }
  return { mimeType: undefined, ext: "webm" };
}

/** The microphone, the turn-taking and the spoken replies. Draws nothing. */
export function useVoice({
  backendUrl,
  mode = "chat",
  activePeer = "local:desktop",
  provider = "auto",
  providerKey = "",
  orvimaApiKey = "",
  history = [],
  onDictation,
  onConversationTurn,
  onError: report,
  onShortcut,
}: VoiceProps) {
  const [state, setState] = useState<VoiceState>("idle");
  const [calling, setCalling] = useState(false);
  const voiceModeRef = useRef<VoiceMode>("call");
  const [elapsed, setElapsed] = useState(0);
  const [bars, setBars] = useState<number[]>(() => Array(BAR_COUNT).fill(0.18));
  const [speechDetected, setSpeechDetected] = useState(false);

  const onError = useCallback(
    (msg: string) => {
      setCalling(false);
      report(msg);
    },
    [report]
  );

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const replyAudioRef = useRef<HTMLAudioElement | null>(null);
  const audioQueueRef = useRef<string[]>([]);
  const streamDoneRef = useRef(true);
  /** Which reply may be heard. It changes when one is cut short, so what still arrives of it stays silent. */
  const replyIdRef = useRef(0);
  const startingRef = useRef(false);
  const mountedRef = useRef(true);
  const callActiveRef = useRef(false);
  const hasSpeechRef = useRef(false);
  const speechStreakRef = useRef(0);
  const lastSpeechAtRef = useRef(0);
  const turnStartedAtRef = useRef(0);
  const startListeningRef = useRef<() => Promise<void>>(async () => {});
  const uploadRecordingRef = useRef<(blob: Blob, ext: string) => Promise<void>>(async () => {});
  const fetchAbortRef = useRef<AbortController | null>(null);
  const earlyRef = useRef<{ words: Promise<string>; stop: AbortController } | null>(null);
  const historyRef = useRef(history);

  useEffect(() => {
    historyRef.current = history;
  }, [history]);

  const disposeReplyAudio = useCallback(() => {
    replyIdRef.current += 1;
    audioQueueRef.current = [];
    streamDoneRef.current = true;
    const audio = replyAudioRef.current;
    if (!audio) return;
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
    audio.src = "";
    replyAudioRef.current = null;
  }, []);

  const dropEarly = useCallback(() => {
    earlyRef.current?.stop.abort();
    earlyRef.current = null;
  }, []);

  const readEarly = useCallback(() => {
    const stop = new AbortController();
    const form = new FormData();
    const type = mediaRecorderRef.current?.mimeType || "audio/webm";
    form.append("file", new Blob(chunksRef.current, { type }), `wispr_mic.${type.includes("mp4") ? "m4a" : "webm"}`);
    form.append("language", "auto");
    const words = fetch(`${backendUrl.replace(/\/+$/, "")}/api/voice/transcribe`, {
      method: "POST",
      headers: orvimaApiKey.trim() ? { "X-API-Key": orvimaApiKey.trim() } : {},
      signal: stop.signal,
      body: form,
    })
      .then((r) => (r.ok ? r.json() : {}))
      .then((d: { text?: string }) => (d.text || "").trim())
      .catch(() => "");
    earlyRef.current = { words, stop };
  }, [backendUrl, orvimaApiKey]);

  const cleanupAudioGraph = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (timerRef.current !== null) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (mountedRef.current) {
      setBars(Array(BAR_COUNT).fill(0.18));
      setSpeechDetected(false);
    }
  }, []);

  const endCall = useCallback(() => {
    callActiveRef.current = false;
    dropEarly();
    fetchAbortRef.current?.abort();
    fetchAbortRef.current = null;
    const rec = mediaRecorderRef.current;
    if (rec) {
      rec.onstop = null;
      rec.onerror = null;
      if (rec.state !== "inactive") {
        try {
          rec.stop();
        } catch {
          // ignore
        }
      }
      mediaRecorderRef.current = null;
    }
    cleanupAudioGraph();
    disposeReplyAudio();
    if (mountedRef.current) setState("idle");
  }, [cleanupAudioGraph, disposeReplyAudio, dropEarly]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      callActiveRef.current = false;
      fetchAbortRef.current?.abort();
      fetchAbortRef.current = null;
      const rec = mediaRecorderRef.current;
      if (rec) {
        rec.onstop = null;
        rec.onerror = null;
        if (rec.state !== "inactive") {
          try {
            rec.stop();
          } catch {
            // ignore
          }
        }
        mediaRecorderRef.current = null;
      }
      cleanupAudioGraph();
      disposeReplyAudio();
    };
  }, [cleanupAudioGraph, disposeReplyAudio]);

  const stopSpeaking = useCallback(
    (resumeCall = false) => {
      disposeReplyAudio();
      if (!mountedRef.current) return;
      if (resumeCall && callActiveRef.current) {
        setState("idle");
        void startListeningRef.current();
      } else {
        callActiveRef.current = false;
        setState("idle");
      }
    },
    [disposeReplyAudio]
  );

  const uploadRecording = useCallback(
    async (blob: Blob, ext: string) => {
      if (!mountedRef.current) return;
      setState("processing");
      try {
        const base = backendUrl.replace(/\/+$/, "");
        fetchAbortRef.current?.abort();
        const controller = new AbortController();
        fetchAbortRef.current = controller;
        const headers: Record<string, string> = {};
        if (orvimaApiKey.trim()) headers["X-API-Key"] = orvimaApiKey.trim();
        if (providerKey.trim()) headers["X-Provider-Key"] = providerKey.trim();

        const form = new FormData();
        form.append("file", blob, `wispr_mic.${ext}`);
        form.append("language", "auto");

        if (voiceModeRef.current === "dictate") {
          const res = await fetch(`${base}/api/voice/transcribe`, {
            method: "POST",
            headers,
            signal: controller.signal,
            body: form,
          });
          if (!res.ok) {
            const errTxt = await res.text();
            throw new Error(`HTTP ${res.status} ${errTxt.slice(0, 200)}`);
          }
          const data = await res.json();
          const txt = (data?.text || "").trim();
          if (!mountedRef.current) return;
          if (txt) {
            onDictation(txt);
          } else {
            onError("No speech detected in microphone recording.");
          }
          setState("idle");
          return;
        }

        form.append("speaker_profile", "orvima_core");
        form.append("history", JSON.stringify(historyRef.current.slice(-12)));
        form.append("mode", mode);
        form.append("peer_id", activePeer);
        form.append("provider", provider);
        if (providerKey.trim()) form.append("api_key", providerKey.trim());

        const resolveUrl = (u: string | null | undefined) =>
          u ? (u.startsWith("http") ? u : `${base}${u}`) : null;

        // Use NDJSON streaming endpoint in Call mode for sub-second first-sentence playback
        const early = earlyRef.current;
        earlyRef.current = null;
        if (voiceModeRef.current === "call" && mode === "chat") {
          const words = early ? await early.words : "";
          if (controller.signal.aborted) return;
          if (words) form.append("transcript", words);
          const streamRes = await fetch(`${base}/api/voice/converse/stream`, {
            method: "POST",
            headers,
            signal: controller.signal,
            body: form,
          });
          if (streamRes.ok && streamRes.body) {
            disposeReplyAudio();
            streamDoneRef.current = false;
            const replyId = replyIdRef.current;
            let gotAnyAudio = false;
            let emittedTurn = false;

            const playNextQueued = () => {
              if (!mountedRef.current) return;
              if (voiceModeRef.current === "call" && !callActiveRef.current) {
                disposeReplyAudio();
                setState("idle");
                return;
              }
              const nextUrl = audioQueueRef.current.shift();
              if (!nextUrl) {
                replyAudioRef.current = null;
                if (streamDoneRef.current) {
                  setState("idle");
                  if (callActiveRef.current) {
                    void startListeningRef.current();
                  }
                }
                return;
              }
              setState("speaking");
              const audio = new Audio(nextUrl);
              replyAudioRef.current = audio;
              audio.onended = playNextQueued;
              audio.onerror = playNextQueued;
              void audio.play().catch(playNextQueued);
            };

            const reader = streamRes.body.getReader();
            const decoder = new TextDecoder();
            let buf = "";
            while (true) {
              const { value, done } = await reader.read();
              if (done) break;
              buf += decoder.decode(value, { stream: true });
              let nl = buf.indexOf("\n");
              while (nl !== -1) {
                const line = buf.slice(0, nl).trim();
                buf = buf.slice(nl + 1);
                nl = buf.indexOf("\n");
                if (!line) continue;
                let ev: Record<string, unknown>;
                try {
                  ev = JSON.parse(line) as Record<string, unknown>;
                } catch {
                  continue;
                }
                if (ev.type === "error") {
                  throw new Error(String(ev.detail || "Voice stream failed"));
                }
                if (ev.type === "text") {
                  const transcript = String(ev.transcript || "").trim();
                  const reply = String(ev.reply || "").trim();
                  if (!transcript && !reply) {
                    streamDoneRef.current = true;
                    if (callActiveRef.current) {
                      setState("idle");
                      void startListeningRef.current();
                      return;
                    }
                    onError("No speech detected in microphone recording.");
                    setState("idle");
                    return;
                  }
                  emittedTurn = true;
                  onConversationTurn({
                    transcript,
                    reply,
                    audioUrl: null,
                    artifactUrl: resolveUrl(ev.artifact_url as string | null | undefined),
                    artifactHtmlUrl: resolveUrl(ev.artifact_html_url as string | null | undefined),
                    artifactHtml: (ev.artifact_html as string | null | undefined) || null,
                    artifactTitle: (ev.artifact_title as string | null | undefined) || null,
                    deviceAction: Boolean(ev.device_action),
                    sttMs: Number(ev.stt_ms || 0),
                    llmMs: Number(ev.llm_ms || 0),
                    ttsMs: 0,
                  });
                } else if (ev.type === "audio" && ev.audio_url) {
                  const url = resolveUrl(String(ev.audio_url));
                  if (url && replyIdRef.current === replyId) {
                    gotAnyAudio = true;
                    audioQueueRef.current.push(url);
                    if (!replyAudioRef.current) {
                      playNextQueued();
                    }
                  }
                }
              }
            }
            if (replyIdRef.current !== replyId) return; // you spoke over it, and are being heard already
            streamDoneRef.current = true;
            if (!gotAnyAudio && emittedTurn) {
              setState("idle");
              if (callActiveRef.current) {
                void startListeningRef.current();
              }
            } else if (!replyAudioRef.current && audioQueueRef.current.length === 0) {
              setState("idle");
              if (callActiveRef.current) {
                void startListeningRef.current();
              }
            }
            return;
          }
        }

        const res = await fetch(`${base}/api/voice/converse`, {
          method: "POST",
          headers,
          signal: controller.signal,
          body: form,
        });
        if (!res.ok) {
          const errTxt = await res.text();
          throw new Error(`HTTP ${res.status} ${errTxt.slice(0, 200)}`);
        }
        const data = await res.json();
        if (!mountedRef.current) return;
        if (voiceModeRef.current === "call" && !callActiveRef.current) {
          setState("idle");
          return;
        }

        const transcript = (data?.transcript || "").trim();
        const reply = (data?.reply || "").trim();
        const fullAudioUrl = resolveUrl(data?.audio_url as string | null | undefined);
        const fullArtifactUrl = resolveUrl(data?.artifact_url as string | null | undefined);
        const fullArtifactHtmlUrl = resolveUrl(data?.artifact_html_url as string | null | undefined);

        if (!transcript && !reply) {
          if (callActiveRef.current) {
            setState("idle");
            void startListeningRef.current();
            return;
          }
          onError("No speech detected in microphone recording.");
          setState("idle");
          return;
        }

        onConversationTurn({
          transcript,
          reply,
          audioUrl: fullAudioUrl,
          artifactUrl: fullArtifactUrl,
          artifactHtmlUrl: fullArtifactHtmlUrl,
          artifactHtml: (data?.artifact_html as string | null | undefined) || null,
          artifactTitle: (data?.artifact_title as string | null | undefined) || null,
          deviceAction: Boolean(data?.device_action),
          sttMs: data?.stt_ms,
          llmMs: data?.llm_ms,
          ttsMs: data?.tts_ms,
        });

        if (fullAudioUrl) {
          disposeReplyAudio();
          setState("speaking");
          const audio = new Audio(fullAudioUrl);
          replyAudioRef.current = audio;
          const finishTurn = () => {
            disposeReplyAudio();
            if (!mountedRef.current) return;
            setState("idle");
            if (callActiveRef.current) {
              void startListeningRef.current();
            }
          };
          audio.onended = finishTurn;
          audio.onerror = finishTurn;
          await audio.play().catch(finishTurn);
        } else {
          setState("idle");
          if (callActiveRef.current) {
            void startListeningRef.current();
          }
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (mountedRef.current) {
          callActiveRef.current = false;
          onError(err instanceof Error ? err.message : String(err));
          setState("idle");
        }
      } finally {
        fetchAbortRef.current = null;
      }
    },
    [
      activePeer,
      backendUrl,
      disposeReplyAudio,
      mode,
      onConversationTurn,
      onDictation,
      onError,
      orvimaApiKey,
      provider,
      providerKey,
    ]
  );

  useEffect(() => {
    uploadRecordingRef.current = uploadRecording;
  }, [uploadRecording]);

  const stopListening = useCallback(() => {
    const rec = mediaRecorderRef.current;
    if (rec && rec.state !== "inactive") {
      rec.stop();
    }
  }, []);

  const startListening = useCallback(async () => {
    if (startingRef.current) return;
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") return;
    startingRef.current = true;
    try {
      if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
        throw new Error("Microphone access is not available in this browser context.");
      }
      if (voiceModeRef.current === "call") {
        callActiveRef.current = true;
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (!mountedRef.current || (voiceModeRef.current === "call" && !callActiveRef.current)) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      streamRef.current = stream;

      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioCtx();
      if (ctx.state === "suspended") {
        await ctx.resume();
      }
      audioCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 128;
      source.connect(analyser);

      const freqData = new Uint8Array(analyser.frequencyBinCount);
      const timeData = new Uint8Array(analyser.fftSize);
      dropEarly();
      hasSpeechRef.current = false;
      speechStreakRef.current = 0;
      turnStartedAtRef.current = performance.now();
      lastSpeechAtRef.current = turnStartedAtRef.current;

      const { mimeType, ext } = pickSupportedMime();
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onerror = () => {
        mediaRecorderRef.current = null;
        cleanupAudioGraph();
        if (mountedRef.current) {
          callActiveRef.current = false;
          onError("Microphone recording failed.");
          setState("idle");
        }
      };
      recorder.onstop = () => {
        const blobType = recorder.mimeType || mimeType || "audio/webm";
        const blob = new Blob(chunksRef.current, { type: blobType });
        mediaRecorderRef.current = null;
        cleanupAudioGraph();
        if (!mountedRef.current) return;
        if (voiceModeRef.current === "call" && !callActiveRef.current) {
          setState("idle");
          return;
        }
        if (blob.size > 0) {
          void uploadRecordingRef.current(blob, ext);
        } else if (callActiveRef.current) {
          void startListeningRef.current();
        } else {
          setState("idle");
        }
      };

      const tickWave = () => {
        analyser.getByteFrequencyData(freqData);
        const nextBars: number[] = [];
        for (let i = 0; i < BAR_COUNT; i++) {
          const idx = Math.min(freqData.length - 1, Math.floor((i / BAR_COUNT) * (freqData.length * 0.7)));
          const norm = Math.max(0.15, Math.min(1, freqData[idx] / 190));
          nextBars.push(norm);
        }
        setBars(nextBars);

        if (callActiveRef.current && voiceModeRef.current === "call") {
          analyser.getByteTimeDomainData(timeData);
          let sumSq = 0;
          for (let i = 0; i < timeData.length; i++) {
            const v = (timeData[i] - 128) / 128;
            sumSq += v * v;
          }
          const rms = Math.sqrt(sumSq / timeData.length);
          const now = performance.now();
          if (rms >= SPEECH_RMS_THRESHOLD) {
            speechStreakRef.current += 1;
            if (!hasSpeechRef.current && speechStreakRef.current >= 3) {
              hasSpeechRef.current = true;
              setSpeechDetected(true);
            }
            if (hasSpeechRef.current) {
              lastSpeechAtRef.current = now;
              if (speechStreakRef.current >= 3) dropEarly();
            }
          } else {
            speechStreakRef.current = 0;
            if (hasSpeechRef.current && !earlyRef.current && mode === "chat" && now - lastSpeechAtRef.current >= EARLY_MS) {
              readEarly();
            }
            if (
              hasSpeechRef.current &&
              now - turnStartedAtRef.current >= MIN_TURN_MS &&
              now - lastSpeechAtRef.current >= SILENCE_HANGOVER_MS
            ) {
              stopListening();
              return;
            }
          }
        }

        rafRef.current = requestAnimationFrame(tickWave);
      };
      mediaRecorderRef.current = recorder;
      turnStartedAtRef.current = performance.now();
      lastSpeechAtRef.current = turnStartedAtRef.current;
      recorder.start(120);
      rafRef.current = requestAnimationFrame(tickWave);
      setElapsed(0);
      setState("listening");
      timerRef.current = setInterval(() => setElapsed((s) => s + 1), 1000);
    } catch (err) {
      cleanupAudioGraph();
      if (mountedRef.current) {
        callActiveRef.current = false;
        onError(err instanceof Error ? err.message : String(err));
        setState("idle");
      }
    } finally {
      startingRef.current = false;
    }
  }, [cleanupAudioGraph, dropEarly, mode, onError, readEarly, stopListening]);

  useEffect(() => {
    startListeningRef.current = startListening;
  }, [startListening]);

  const start = useCallback(
    (next: VoiceMode) => {
      if (state !== "idle") return;
      voiceModeRef.current = next;
      setCalling(next === "call");
      // The first answer would otherwise wait for the program that hears to load.
      void fetch(`${backendUrl.replace(/\/+$/, "")}/api/voice/warm`, {
        method: "POST",
        headers: orvimaApiKey.trim() ? { "X-API-Key": orvimaApiKey.trim() } : {},
      }).catch(() => {});
      void startListening();
    },
    [backendUrl, orvimaApiKey, startListening, state]
  );
  const hangUp = useCallback(() => {
    setCalling(false);
    endCall();
  }, [endCall]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.key.toLowerCase() !== "v") return;
      if (state === "processing") return;
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "SELECT" || target.isContentEditable)) {
        return;
      }
      e.preventDefault();
      if (state === "idle") onShortcut();
      else if (state === "listening") {
        if (callActiveRef.current) hangUp();
        else stopListening();
      } else if (state === "speaking") {
        stopSpeaking(callActiveRef.current);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [hangUp, onShortcut, state, stopListening, stopSpeaking]);

  return { state, calling, bars, elapsed, speechDetected, start, hangUp, finishTurn: stopListening, interrupt: () => stopSpeaking(true) };
}
