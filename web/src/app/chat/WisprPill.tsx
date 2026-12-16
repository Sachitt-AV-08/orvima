"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Mic, Phone, PhoneOff, Square, Volume2, Sparkles } from "lucide-react";

type PillState = "idle" | "listening" | "processing" | "speaking";
type VoicePillMode = "call" | "converse" | "dictate";

interface WisprPillProps {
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
}

const BAR_COUNT = 14;
const SPEECH_RMS_THRESHOLD = 0.025;
const SILENCE_HANGOVER_MS = 1150;
const MIN_TURN_MS = 550;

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

export function WisprPill({
  backendUrl,
  mode = "chat",
  activePeer = "local:desktop",
  provider = "auto",
  providerKey = "",
  orvimaApiKey = "",
  history = [],
  onDictation,
  onConversationTurn,
  onError,
}: WisprPillProps) {
  const [state, setState] = useState<PillState>("idle");
  const [pillMode, setPillMode] = useState<VoicePillMode>("call");
  const [elapsed, setElapsed] = useState(0);
  const [bars, setBars] = useState<number[]>(() => Array(BAR_COUNT).fill(0.18));
  const [speechDetected, setSpeechDetected] = useState(false);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const replyAudioRef = useRef<HTMLAudioElement | null>(null);
  const audioQueueRef = useRef<string[]>([]);
  const streamDoneRef = useRef(true);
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
  const historyRef = useRef(history);

  useEffect(() => {
    historyRef.current = history;
  }, [history]);

  const disposeReplyAudio = useCallback(() => {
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
  }, [cleanupAudioGraph, disposeReplyAudio]);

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
        form.append("language", "en");

        if (pillMode === "dictate") {
          const res = await fetch(`${base}/api/voice/transcribe`, {
            method: "POST",
            headers,
            signal: controller.signal,
            body: form,
          });
          if (!res.ok) {
            const errTxt = await res.text();
            throw new Error(errTxt || `HTTP ${res.status}`);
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
        if (pillMode === "call" && mode === "chat") {
          const streamRes = await fetch(`${base}/api/voice/converse/stream`, {
            method: "POST",
            headers,
            signal: controller.signal,
            body: form,
          });
          if (streamRes.ok && streamRes.body) {
            disposeReplyAudio();
            streamDoneRef.current = false;
            let gotAnyAudio = false;
            let emittedTurn = false;

            const playNextQueued = () => {
              if (!mountedRef.current) return;
              if (pillMode === "call" && !callActiveRef.current) {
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
                  if (url) {
                    gotAnyAudio = true;
                    audioQueueRef.current.push(url);
                    if (!replyAudioRef.current) {
                      playNextQueued();
                    }
                  }
                }
              }
            }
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
          throw new Error(errTxt || `HTTP ${res.status}`);
        }
        const data = await res.json();
        if (!mountedRef.current) return;
        if (pillMode === "call" && !callActiveRef.current) {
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
      pillMode,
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
      if (pillMode === "call") {
        callActiveRef.current = true;
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (!mountedRef.current || (pillMode === "call" && !callActiveRef.current)) {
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
        if (pillMode === "call" && !callActiveRef.current) {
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

        if (callActiveRef.current && pillMode === "call") {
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
            }
          } else {
            speechStreakRef.current = 0;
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
  }, [cleanupAudioGraph, onError, pillMode, stopListening]);

  useEffect(() => {
    startListeningRef.current = startListening;
  }, [startListening]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.key.toLowerCase() !== "v") return;
      if (state === "processing") return;
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "SELECT" || target.isContentEditable)) {
        return;
      }
      e.preventDefault();
      if (state === "idle") void startListening();
      else if (state === "listening") {
        if (callActiveRef.current) endCall();
        else stopListening();
      } else if (state === "speaking") {
        stopSpeaking(callActiveRef.current);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [endCall, startListening, state, stopListening, stopSpeaking]);

  const fmtTime = `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`;
  const nextMode = (): VoicePillMode =>
    pillMode === "call" ? "converse" : pillMode === "converse" ? "dictate" : "call";
  const modeLabel = pillMode === "call" ? "Call" : pillMode === "converse" ? "Talk" : "Dictate";

  return (
    <div className="mb-2 flex justify-center">
      <div
        className={`inline-flex items-center gap-2.5 rounded-full border px-3 py-1.5 backdrop-blur-2xl transition-all duration-200 ${
          state === "listening"
            ? "border-[#3b82f6]/75 bg-[#0b1326]/90 shadow-[0_0_28px_rgba(59,130,246,0.35)]"
            : state === "speaking"
              ? "border-[#4ec9a0]/65 bg-[#0b1c1c]/85 shadow-[0_0_24px_rgba(78,201,160,0.28)]"
              : state === "processing"
                ? "border-[#818cf8]/60 bg-[#0e1120]/85 shadow-[0_8px_28px_rgba(0,0,0,0.45)]"
                : "border-white/12 bg-[#0b0f1a]/75 shadow-[0_8px_28px_rgba(0,0,0,0.45)] hover:border-white/25"
        }`}
      >
        {state === "idle" && (
          <>
            <button
              type="button"
              onClick={() => void startListening()}
              title="Click or press Alt+V"
              className="inline-flex items-center gap-2 rounded-full bg-[#3b82f6]/18 px-2.5 py-1 text-xs font-medium text-[#e6edf8] transition hover:bg-[#3b82f6]/30"
            >
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#4ec9a0] opacity-60" />
                <span
                  className={`relative inline-flex h-2 w-2 rounded-full ${
                    pillMode === "call" ? "bg-[#4ec9a0]" : "bg-[#3b82f6]"
                  }`}
                />
              </span>
              {pillMode === "call" ? (
                <Phone className="h-3.5 w-3.5 text-[#4ec9a0]" />
              ) : (
                <Mic className="h-3.5 w-3.5 text-[#60a5fa]" />
              )}
              <span>
                {pillMode === "call"
                  ? "Call Orvima"
                  : pillMode === "converse"
                    ? "Talk to Orvima"
                    : "Dictate"}
              </span>
            </button>

            <div className="h-3.5 w-px bg-white/10" />

            <button
              type="button"
              onClick={() => {
                callActiveRef.current = false;
                setPillMode(nextMode());
              }}
              className="rounded-full px-2 py-0.5 font-mono text-[10px] text-[#9aa4b8] hover:bg-white/10 hover:text-[#f4f6fa]"
              title="Switch between Call (hands-free), Talk (manual), and Dictate"
            >
              {modeLabel}
            </button>
            <span className="hidden pr-1 font-mono text-[10px] text-[#5c667a] sm:inline">
              Alt+V
            </span>
          </>
        )}

        {state === "listening" && (
          <>
            <span className="inline-flex items-center gap-1.5 pl-1 font-mono text-[11px] text-[#93c5fd]">
              <span
                className={`h-2 w-2 rounded-full ${
                  speechDetected ? "animate-pulse bg-[#4ec9a0]" : "animate-pulse bg-[#ef4444]"
                }`}
              />
              <span>{fmtTime}</span>
            </span>

            <div className="flex h-5 items-center gap-[3px] px-1" aria-label="Live microphone waveform">
              {bars.map((val, idx) => (
                <span
                  key={idx}
                  className="w-[3px] rounded-full bg-gradient-to-t from-[#3b82f6] to-[#7dd3fc] transition-[height] duration-75"
                  style={{ height: `${Math.round(4 + val * 16)}px` }}
                />
              ))}
            </div>

            {pillMode === "call" ? (
              <>
                <button
                  type="button"
                  onClick={stopListening}
                  className="rounded-full border border-white/15 bg-white/5 px-2.5 py-1 text-[11px] text-[#dbeafe] hover:bg-white/10"
                  title="Send turn immediately"
                >
                  {speechDetected ? "Send" : "Listening..."}
                </button>
                <button
                  type="button"
                  onClick={endCall}
                  className="inline-flex items-center gap-1 rounded-full bg-[#ef4444]/85 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#ef4444]"
                >
                  <PhoneOff className="h-3 w-3" />
                  <span>End</span>
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={stopListening}
                className="inline-flex items-center gap-1.5 rounded-full bg-[#3b82f6] px-3 py-1 text-[11px] font-semibold text-white hover:opacity-90"
              >
                <Square className="h-2.5 w-2.5 fill-current" />
                <span>Done</span>
              </button>
            )}
          </>
        )}

        {state === "processing" && (
          <div className="inline-flex items-center gap-2 px-2 py-0.5 text-xs text-[#c7d2fe]">
            <Sparkles className="h-3.5 w-3.5 animate-spin text-[#818cf8]" />
            <span className="font-mono text-[11px]">
              {pillMode === "dictate" ? "Transcribing..." : "Thinking..."}
            </span>
            {callActiveRef.current && (
              <button
                type="button"
                onClick={endCall}
                className="ml-1 inline-flex items-center gap-1 rounded-full bg-[#ef4444]/80 px-2 py-0.5 font-mono text-[10px] text-white hover:bg-[#ef4444]"
              >
                <PhoneOff className="h-2.5 w-2.5" />
                <span>End</span>
              </button>
            )}
          </div>
        )}

        {state === "speaking" && (
          <>
            <div className="inline-flex items-center gap-2 pl-1 text-xs text-[#a7f3d0]">
              <Volume2 className="h-3.5 w-3.5 animate-pulse text-[#4ec9a0]" />
              <span className="font-mono text-[11px]">Orvima speaking</span>
            </div>
            {callActiveRef.current ? (
              <>
                <button
                  type="button"
                  onClick={() => stopSpeaking(true)}
                  className="rounded-full border border-[#4ec9a0]/40 bg-[#4ec9a0]/15 px-2.5 py-0.5 font-mono text-[11px] text-[#a7f3d0] hover:bg-[#4ec9a0]/25"
                >
                  Interrupt
                </button>
                <button
                  type="button"
                  onClick={endCall}
                  className="inline-flex items-center gap-1 rounded-full bg-[#ef4444]/85 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-white hover:bg-[#ef4444]"
                >
                  <PhoneOff className="h-3 w-3" />
                  <span>End</span>
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => stopSpeaking(false)}
                className="inline-flex items-center gap-1 rounded-full border border-[#4ec9a0]/40 bg-[#4ec9a0]/15 px-2.5 py-0.5 font-mono text-[11px] text-[#a7f3d0] hover:bg-[#4ec9a0]/25"
              >
                <Square className="h-2.5 w-2.5 fill-current" />
                <span>Stop</span>
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
}
