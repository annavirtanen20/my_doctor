"use client";

import React, { useEffect, useRef, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { MicIcon, StopIcon } from "@/components/Icons";

/*
 * Голосовой ввод жалобы и ответов на вопросы: кнопка микрофона в правом нижнем углу поля.
 * Нажали — пишем, нажали ещё раз — запись уходит на наш сервер, он возвращает текст.
 * Распознаём у себя (Whisper), запись нигде не сохраняется и в сторонние сервисы не уходит.
 */

const MAX_SECONDS = 120;
const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];

// Меньше этого запись пустая: доли секунды или тишина
const MIN_BYTES = 1000;
// Полная тишина (микрофон выключен или не передаёт звук) сжимается до ~230 байт в секунду,
// любой настоящий звук, даже очень тихий, занимает в десятки раз больше
const SILENCE_BYTES_PER_SEC = 300;

type State = "idle" | "recording" | "transcribing";

function pickMime(): string | undefined {
  if (typeof MediaRecorder === "undefined" || !MediaRecorder.isTypeSupported) return undefined;
  return MIME_CANDIDATES.find((m) => MediaRecorder.isTypeSupported(m));
}

function extFor(mime: string): string {
  if (mime.includes("mp4")) return "m4a";
  if (mime.includes("ogg")) return "ogg";
  return "webm";
}

function fmt(sec: number): string {
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
}

export function VoiceInputButton({
  onText,
  onError,
  onBusyChange,
  label = "Надиктовать жалобу голосом",
  disabled,
}: {
  onText: (text: string) => void;
  onError: (message: string | null) => void;
  /** Идёт запись или распознавание */
  onBusyChange?: (busy: boolean) => void;
  label?: string;
  disabled?: boolean;
}) {
  const [supported, setSupported] = useState(false);
  const [state, setState] = useState<State>("idle");
  const [seconds, setSeconds] = useState(0);
  const recRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const cancelledRef = useRef(false);

  useEffect(() => {
    cancelledRef.current = false;
    setSupported(typeof window !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined");
    return () => {
      cancelledRef.current = true;
      stopTracks();
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, []);

  useEffect(() => {
    onBusyChange?.(state !== "idle");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  function stopTracks() {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
  }

  async function send(blob: Blob, mime: string) {
    setState("transcribing");
    try {
      const fd = new FormData();
      fd.append("audio", blob, `voice.${extFor(mime)}`);
      const res = await apiFetch<{ text: string }>("/speech/transcribe", { method: "POST", body: fd });
      if (!cancelledRef.current && res.text) onText(res.text);
    } catch (err) {
      if (!cancelledRef.current) onError(apiErrorMessage(err, "Не получилось распознать запись. Попробуйте ещё раз или напишите текстом."));
    } finally {
      if (!cancelledRef.current) setState("idle");
    }
  }

  async function start() {
    onError(null);
    if (!window.isSecureContext) {
      onError("Микрофон в браузере работает только на защищённом сайте (https). Напишите текстом.");
      return;
    }
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      const name = (err as DOMException)?.name;
      onError(
        name === "NotAllowedError" || name === "SecurityError"
          ? "Нет доступа к микрофону. Разрешите его в настройках браузера для этого сайта."
          : "Не нашли микрофон. Проверьте, что он подключён, или напишите текстом."
      );
      return;
    }
    // Пока браузер спрашивал разрешение, поле могли закрыть: микрофон не оставляем включённым
    if (cancelledRef.current) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    streamRef.current = stream;
    const mime = pickMime();
    const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    recRef.current = rec;
    chunksRef.current = [];
    rec.ondataavailable = (e) => e.data.size && chunksRef.current.push(e.data);
    rec.onstop = () => {
      stopTracks();
      if (timerRef.current) clearInterval(timerRef.current);
      const type = rec.mimeType || mime || "audio/webm";
      const blob = new Blob(chunksRef.current, { type });
      chunksRef.current = [];
      if (cancelledRef.current) return;
      const recordedSec = (Date.now() - startedAt) / 1000;
      if (blob.size < Math.max(MIN_BYTES, recordedSec * SILENCE_BYTES_PER_SEC)) {
        setState("idle");
        onError(
          recordedSec < 1
            ? "Запись слишком короткая. Нажмите на микрофон, говорите, а когда закончите, нажмите ещё раз."
            : "Микрофон включился, но звука не слышно. Проверьте, что он не выключен и что в браузере выбран нужный микрофон, или напишите текстом."
        );
        return;
      }
      void send(blob, type);
    };
    const startedAt = Date.now();
    rec.start();
    setSeconds(0);
    setState("recording");
    timerRef.current = setInterval(() => {
      setSeconds((s) => {
        if (s + 1 >= MAX_SECONDS) stop();
        return s + 1;
      });
    }, 1000);
  }

  function stop() {
    if (recRef.current && recRef.current.state !== "inactive") recRef.current.stop();
  }

  if (!supported) return null;

  const recording = state === "recording";
  const busy = state === "transcribing";

  return (
    <div className="ml-auto flex items-center gap-2">
      {recording && (
        <span className="text-sm font-medium text-rose-700 tabular-nums" aria-live="polite">
          <span className="inline-block w-2 h-2 mr-1.5 rounded-full bg-rose-600 animate-pulse align-middle" aria-hidden="true" />
          {fmt(seconds)}
        </span>
      )}
      {busy && <span className="text-sm text-slate-500" aria-live="polite">Распознаём…</span>}
      <button
        type="button"
        disabled={(disabled && !recording) || busy}
        onClick={recording ? stop : start}
        aria-label={recording ? "Остановить запись и распознать" : label}
        aria-pressed={recording}
        title={recording ? "Остановить запись" : "Надиктовать голосом"}
        className={`w-11 h-11 shrink-0 rounded-full inline-flex items-center justify-center focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-600 disabled:opacity-40 ${
          recording ? "bg-rose-600 text-white hover:bg-rose-700" : "bg-slate-100 text-slate-800 hover:bg-teal-50 hover:text-teal-800"
        }`}
      >
        {busy ? (
          <span className="w-5 h-5 rounded-full border-[3px] border-teal-700 border-t-transparent animate-spin" aria-hidden="true" />
        ) : recording ? (
          <StopIcon className="w-5 h-5" />
        ) : (
          <MicIcon className="w-6 h-6" />
        )}
      </button>
    </div>
  );
}
