import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  LoaderCircle,
  Mic,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { ttsSupported } from "./tts";

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  length: number;
  [index: number]: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionErrorEventLike {
  error: string;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechWindow = Window & {
  SpeechRecognition?: new () => SpeechRecognitionLike;
  webkitSpeechRecognition?: new () => SpeechRecognitionLike;
};

export function Composer({
  value,
  set,
  send,
  voiceAllowed,
  busy,
  stop,
  voiceOut = false,
  toggleVoiceOut,
}: {
  value: string;
  set: (s: string) => void;
  send: () => void;
  voiceAllowed: () => boolean;
  busy: boolean;
  stop?: () => void;
  voiceOut?: boolean;
  toggleVoiceOut?: () => void;
}) {
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null),
    timer = useRef(0),
    transcriptRef = useRef("");
  const [mode, change] = useState(""),
    [hint, note] = useState("");
  const disposed = useRef(false);

  useEffect(() => {
    disposed.current = false;
    return () => {
      disposed.current = true;
      window.clearTimeout(timer.current);
      const rec = recognitionRef.current;
      if (rec) {
        rec.onresult = null;
        rec.onerror = null;
        rec.onend = null;
        try {
          rec.abort();
        } catch {
          // Ignore teardown errors if recognition has already ended.
        }
        recognitionRef.current = null;
      }
    };
  }, []);

  async function mic() {
    if (!voiceAllowed()) return;
    if (mode === "recording" && recognitionRef.current) {
      recognitionRef.current.stop();
      return;
    }
    note("");
    change("asking");

    if (navigator.mediaDevices?.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          audio: true,
        });
        stream.getTracks().forEach((t) => t.stop());
      } catch {
        if (disposed.current) return;
        change("");
        note("Microphone unavailable. Allow access or type your request.");
        return;
      }
    }
    if (disposed.current) return;

    const speechWindow = window as SpeechWindow;
    const SpeechCtor =
      speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition;
    if (!SpeechCtor) {
      change("");
      note(
        "Browser voice input requires Chrome, Edge, or Safari. Please type your request.",
      );
      return;
    }

    const baseDraft = value.trim() ? value.trimEnd() + " " : "";
    transcriptRef.current = "";
    let recognitionError = "";

    const rec = new SpeechCtor();
    rec.lang = "en-IN";
    rec.interimResults = true;
    rec.continuous = true;
    rec.maxAlternatives = 1;
    recognitionRef.current = rec;

    rec.onresult = (event) => {
      if (disposed.current) return;
      const parts: string[] = [];
      for (let i = 0; i < event.results.length; i++) {
        const item = event.results[i]?.[0]?.transcript;
        if (item) parts.push(item.trim());
      }
      const spoken = parts.join(" ").trim();
      transcriptRef.current = spoken;
      if (spoken) {
        set((baseDraft + spoken).slice(0, 256));
      }
    };

    rec.onerror = (event) => {
      recognitionError = event.error || "error";
    };

    rec.onend = () => {
      window.clearTimeout(timer.current);
      recognitionRef.current = null;
      if (disposed.current) return;
      change("");
      if (
        recognitionError === "not-allowed" ||
        recognitionError === "service-not-allowed" ||
        recognitionError === "audio-capture"
      ) {
        note("Microphone unavailable. Allow access or type your request.");
        return;
      }
      if (recognitionError === "no-speech" && !transcriptRef.current) {
        note("No speech detected — stopped listening.");
        return;
      }
      if (transcriptRef.current) {
        note(
          "Review the transcript, especially quantities and allergens, before sending.",
        );
      } else if (recognitionError) {
        note("Voice recognition stopped. Please type or try again.");
      }
    };

    try {
      rec.start();
      change("recording");
      timer.current = window.setTimeout(() => {
        try {
          rec.stop();
        } catch {
          // Ignore if already stopped.
        }
      }, 29000);
    } catch {
      recognitionRef.current = null;
      change("");
      note("Microphone unavailable. Allow access or type your request.");
    }
  }

  return (
    <div className="composer">
      <textarea
        aria-label="Message Genie"
        maxLength={256}
        rows={2}
        value={value}
        disabled={!!mode}
        onChange={(e) => {
          set(e.target.value);
          note("");
        }}
        placeholder={
          mode === "recording"
            ? "Listening… tap stop to review"
            : mode
              ? "Preparing voice input…"
              : "Ask for a dish, set a budget, or tell me your mood…"
        }
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (!busy && value.trim()) send();
          }
        }}
      />
      <div className="row spread">
        <span />
        <div className="row gap">
          {value.length > 210 && <small>{value.length}/256</small>}
          {toggleVoiceOut && ttsSupported() && (
            <button
              type="button"
              aria-label={voiceOut ? "Mute voice replies" : "Voice replies"}
              aria-pressed={voiceOut}
              title={voiceOut ? "Voice replies on" : "Read Genie replies aloud"}
              className="icon"
              onClick={toggleVoiceOut}
            >
              {voiceOut ? <Volume2 /> : <VolumeX />}
            </button>
          )}
          <button
            type="button"
            aria-label={
              mode === "recording" ? "Finish recording" : "Voice input"
            }
            title="Voice input"
            disabled={busy || mode === "asking"}
            className="icon"
            onClick={mic}
          >
            {mode === "recording" ? <Square fill="#fc591f" /> : <Mic />}
          </button>
          {busy ? (
            <button
              className="send"
              aria-label="Stop response"
              onClick={stop}
              disabled={!stop}
            >
              {stop ? (
                <Square fill="white" size={16} />
              ) : (
                <LoaderCircle className="spin" />
              )}
            </button>
          ) : (
            <button
              className="send"
              aria-label="Send message"
              disabled={!value.trim() || !!mode}
              onClick={send}
            >
              <ArrowUp />
            </button>
          )}
        </div>
      </div>
      {hint && <small role="status">{hint}</small>}
    </div>
  );
}
