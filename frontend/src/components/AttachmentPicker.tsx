"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiErrorMessage, apiFetch, ConsiliumAttachment } from "@/lib/api";
import {
  CameraIcon,
  FileMedicalIcon,
  ImageIcon,
  PaperclipIcon,
  PlusIcon,
} from "@/components/Icons";

/*
 * Вложения к жалобе: кнопка «+» внизу поля симптомов.
 *
 * Телефон: «+» открывает меню из трёх пунктов (сделать фото, фото и видео, выбрать файл).
 * Такое же меню у блока «Добавьте анализы и обследования» (useFilePicker).
 * Компьютер: «+» сразу открывает выбор файла; ещё можно перетащить файл в поле или
 * вставить скриншот через Ctrl+V.
 *
 * Приватность: фото уменьшаются и перекодируются прямо в браузере (метаданные и геометки
 * теряются), видео на сервер не уходит вообще: берём из него 3 кадра. Сервер ещё раз чистит
 * всё в памяти и ничего не сохраняет.
 */

export const MAX_ATTACHMENTS = 5;
const MAX_SIDE = 1600;
const VIDEO_FRAMES = 3;

export interface AttachmentItem {
  id: string;
  label: string;
  /** tile — квадратное превью фото/кадра, chip — плашка документа */
  shape: "tile" | "chip";
  fromVideo?: boolean;
  status: "processing" | "ready";
  data?: ConsiliumAttachment;
}

let seq = 0;
const nextId = () => `att-${Date.now()}-${seq++}`;

function canvasToJpeg(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("toBlob"))), "image/jpeg", 0.85)
  );
}

function fitSize(w: number, h: number, maxSide = MAX_SIDE) {
  const k = Math.min(1, maxSide / Math.max(w, h));
  return { w: Math.round(w * k), h: Math.round(h * k) };
}

/** Уменьшает фото и перекодирует в JPEG: EXIF и геометка в новый файл не попадают. */
async function downscaleImage(file: File, maxSide = MAX_SIDE): Promise<Blob> {
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" } as ImageBitmapOptions);
  const { w, h } = fitSize(bitmap.width, bitmap.height, maxSide);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, w, h);
  bitmap.close();
  return canvasToJpeg(canvas);
}

// Для распознавания бланка нужен крупный снимок: на 1600 px мелкие цифры читаются с ошибками
const DOCUMENT_PHOTO_SIDE = 3200;
const DOCUMENT_PHOTO_AS_IS_BYTES = 2 * 1024 * 1024;

/** Фото бланка перед отправкой: тяжёлые снимки ужимаем, небольшие отправляем как есть. */
export async function prepareDocumentPhoto(file: File): Promise<{ blob: Blob; name: string }> {
  if (file.size <= DOCUMENT_PHOTO_AS_IS_BYTES && !/hei[cf]/i.test(`${file.type} ${file.name}`)) {
    return { blob: file, name: file.name };
  }
  try {
    return { blob: await downscaleImage(file, DOCUMENT_PHOTO_SIDE), name: "photo.jpg" };
  } catch {
    // браузер не умеет открыть формат: пусть решит сервер
    return { blob: file, name: file.name };
  }
}

/** Достаёт несколько кадров из видео прямо в браузере. Само видео никуда не отправляется. */
async function extractVideoFrames(file: File, count: number): Promise<Blob[]> {
  const url = URL.createObjectURL(file);
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.preload = "auto";
  video.src = url;
  try {
    await new Promise<void>((resolve, reject) => {
      video.onloadeddata = () => resolve();
      video.onerror = () => reject(new Error("video"));
      setTimeout(() => reject(new Error("timeout")), 15000);
    });
    const duration = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 1;
    const marks = count === 1 ? [0.5] : Array.from({ length: count }, (_, i) => 0.1 + (0.8 * i) / (count - 1));
    const { w, h } = fitSize(video.videoWidth, video.videoHeight);
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d")!;
    const frames: Blob[] = [];
    for (const m of marks) {
      await new Promise<void>((resolve) => {
        video.onseeked = () => resolve();
        video.currentTime = Math.min(duration - 0.05, Math.max(0, duration * m));
      });
      ctx.drawImage(video, 0, 0, w, h);
      frames.push(await canvasToJpeg(canvas));
    }
    return frames;
  } finally {
    URL.revokeObjectURL(url);
  }
}

async function uploadForPrep(blob: Blob, filename: string): Promise<ConsiliumAttachment> {
  const fd = new FormData();
  fd.append("file", blob, filename);
  return apiFetch<ConsiliumAttachment>("/consilium/attachments", { method: "POST", body: fd });
}

function isVideo(f: File) {
  return f.type.startsWith("video/");
}
export function isImage(f: File) {
  return f.type.startsWith("image/") || /\.(jpe?g|png|webp|gif|bmp|heic|heif)$/i.test(f.name);
}

export function useComplaintAttachments() {
  const [items, setItems] = useState<AttachmentItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const countRef = useRef(0);
  countRef.current = items.length;

  const patch = (id: string, upd: Partial<AttachmentItem> | null) =>
    setItems((prev) =>
      upd === null ? prev.filter((x) => x.id !== id) : prev.map((x) => (x.id === id ? { ...x, ...upd } : x))
    );

  const processOne = useCallback(async (id: string, blob: Blob, filename: string) => {
    try {
      const data = await uploadForPrep(blob, filename);
      // Фото документа сервер возвращает текстом (без картинки): показываем его как файл
      patch(id, data.kind === "document" ? { status: "ready", data, shape: "chip", label: data.name } : { status: "ready", data });
    } catch (err) {
      patch(id, null);
      setError(apiErrorMessage(err, "Не получилось добавить файл. Попробуйте ещё раз."));
    }
  }, []);

  const addFiles = useCallback(
    async (fileList: FileList | File[] | null) => {
      const files = Array.from(fileList || []);
      if (!files.length) return;
      setError(null);
      let free = MAX_ATTACHMENTS - countRef.current;
      if (free <= 0) {
        setError(`Можно приложить не больше ${MAX_ATTACHMENTS} файлов.`);
        return;
      }
      for (const file of files) {
        if (free <= 0) {
          setError(`Можно приложить не больше ${MAX_ATTACHMENTS} файлов, лишние не добавлены.`);
          break;
        }
        if (isVideo(file)) {
          const n = Math.min(VIDEO_FRAMES, free);
          free -= n;
          const ids = Array.from({ length: n }, nextId);
          setItems((prev) => [
            ...prev,
            ...ids.map((id, i) => ({
              id,
              label: `Кадр ${i + 1} из видео`,
              shape: "tile" as const,
              fromVideo: true,
              status: "processing" as const,
            })),
          ]);
          try {
            const frames = await extractVideoFrames(file, n);
            frames.forEach((frame, i) => void processOne(ids[i], frame, `video-frame-${i + 1}.jpg`));
          } catch {
            ids.forEach((id) => patch(id, null));
            setError("Не получилось открыть видео. Попробуйте сделать фото.");
          }
          continue;
        }
        free -= 1;
        const id = nextId();
        const label = isImage(file) ? "Фото" : file.name;
        const shape = isImage(file) ? "tile" : "chip";
        setItems((prev) => [...prev, { id, label, shape, status: "processing" }]);
        let blob: Blob = file;
        let name = file.name || "file";
        if (isImage(file)) {
          try {
            blob = await downscaleImage(file);
            name = "photo.jpg";
          } catch {
            // браузер не умеет открыть формат (например, HEIC в Chrome): пусть решит сервер
          }
        }
        void processOne(id, blob, name);
      }
    },
    [processOne]
  );

  /** Вернуть уже обезличенные вложения из черновика (после перезагрузки или возврата с листа). */
  const restore = useCallback((saved: { label: string; shape: "tile" | "chip"; data: ConsiliumAttachment }[]) => {
    setItems(saved.slice(0, MAX_ATTACHMENTS).map((x) => ({ id: nextId(), label: x.label, shape: x.shape, status: "ready" as const, data: x.data })));
  }, []);

  return {
    items,
    error,
    setError,
    addFiles,
    restore,
    readyItems: items
      .filter((x) => x.status === "ready" && x.data)
      .map((x) => ({ label: x.label, shape: x.shape, data: x.data! })),
    remove: (id: string) => patch(id, null),
    clear: () => {
      setItems([]);
      setError(null);
    },
    busy: items.some((x) => x.status === "processing"),
    ready: items.filter((x) => x.status === "ready" && x.data).map((x) => x.data!),
  };
}

type Attachments = ReturnType<typeof useComplaintAttachments>;

function useIsTouch() {
  const [touch, setTouch] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(pointer: coarse)");
    const upd = () => setTouch(mq.matches);
    upd();
    mq.addEventListener("change", upd);
    return () => mq.removeEventListener("change", upd);
  }, []);
  return touch;
}

const PRIVACY_NOTE =
  "Не снимайте лицо и документы с ФИО. Геометки и данные камеры удаляем, видео не отправляем, файлы не храним.";

type IconComponent = (props: { className?: string }) => React.ReactElement;

export interface PickerOption {
  key: string;
  Icon: IconComponent;
  label: string;
  hint: string;
  accept: string;
  capture?: "environment" | "user";
}

/*
 * Общий выбор файлов для «+» под жалобой и для блока «Добавьте анализы и обследования».
 * Телефон: нижнее меню (галерея, камера, файл). Компьютер: сразу системный выбор файла.
 */
export function useFilePicker({
  options,
  desktopAccept,
  onFiles,
  note,
  title,
}: {
  options: PickerOption[];
  desktopAccept: string;
  onFiles: (files: FileList | null) => void;
  note: string;
  title: string;
}) {
  const isTouch = useIsTouch();
  const [menuOpen, setMenuOpen] = useState(false);
  const inputs = useRef<Record<string, HTMLInputElement | null>>({});

  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenuOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  function onInput(e: React.ChangeEvent<HTMLInputElement>) {
    onFiles(e.target.files);
    e.target.value = "";
  }

  function pick(key: string) {
    setMenuOpen(false);
    inputs.current[key]?.click();
  }

  const open = () => (isTouch ? setMenuOpen(true) : inputs.current.__desktop?.click());

  const element = (
    <>
      {options.map((o) => (
        <input
          key={o.key}
          ref={(el) => {
            inputs.current[o.key] = el;
          }}
          type="file"
          accept={o.accept}
          capture={o.capture}
          multiple={!o.capture}
          hidden
          onChange={onInput}
        />
      ))}
      <input
        ref={(el) => {
          inputs.current.__desktop = el;
        }}
        type="file"
        accept={desktopAccept}
        multiple
        hidden
        onChange={onInput}
      />

      {menuOpen && (
        <div className="fixed inset-0 z-50 flex items-end" role="dialog" aria-modal="true" aria-label={title}>
          <button
            type="button"
            aria-label="Закрыть"
            className="absolute inset-0 bg-slate-900/40"
            onClick={() => setMenuOpen(false)}
          />
          <div className="relative w-full bg-white rounded-t-3xl p-4 pb-[max(1rem,env(safe-area-inset-bottom))] shadow-xl">
            <div className="mx-auto mb-3 h-1.5 w-10 rounded-full bg-slate-300" aria-hidden="true" />
            <div className="flex flex-col gap-1">
              {options.map(({ key, Icon, label, hint }) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => pick(key)}
                  className="min-h-[60px] w-full flex items-center gap-4 px-3 rounded-2xl text-left hover:bg-slate-50 active:bg-slate-100"
                >
                  <span className="w-11 h-11 rounded-full bg-teal-50 text-teal-700 flex items-center justify-center shrink-0">
                    <Icon className="w-6 h-6" />
                  </span>
                  <span>
                    <span className="block text-lg font-semibold text-slate-900">{label}</span>
                    <span className="block text-sm text-slate-500">{hint}</span>
                  </span>
                </button>
              ))}
            </div>
            <p className="mt-3 px-3 text-sm text-slate-500">{note}</p>
            <button
              type="button"
              onClick={() => setMenuOpen(false)}
              className="mt-3 w-full min-h-[52px] rounded-2xl bg-slate-100 text-lg font-semibold text-slate-800"
            >
              Отмена
            </button>
          </div>
        </div>
      )}
    </>
  );

  return { open, isTouch, element };
}

const COMPLAINT_OPTIONS: PickerOption[] = [
  { key: "camera", Icon: CameraIcon, label: "Сделать фото", hint: "Сыпь, отёк, рана, лекарство", accept: "image/*", capture: "environment" },
  { key: "library", Icon: ImageIcon, label: "Фото и видео", hint: "Из галереи телефона", accept: "image/*,video/*" },
  { key: "file", Icon: PaperclipIcon, label: "Выбрать файл", hint: "PDF или текст: выписка, заключение", accept: ".pdf,.txt,application/pdf,text/plain" },
];

/** Пункты меню для блока анализов: те же, что у «+», но без видео и с подсказками про бланки. */
export const DOCUMENT_OPTIONS: PickerOption[] = [
  { key: "camera", Icon: CameraIcon, label: "Сфотографировать документ", hint: "Бланк анализа, заключение УЗИ, выписка", accept: "image/*", capture: "environment" },
  { key: "library", Icon: ImageIcon, label: "Фото из галереи", hint: "Снимок или скриншот документа", accept: "image/*" },
  { key: "file", Icon: PaperclipIcon, label: "Выбрать файл", hint: "PDF из лаборатории или текст", accept: ".pdf,.txt,application/pdf,text/plain" },
];
export const DOCUMENT_DESKTOP_ACCEPT = ".pdf,.txt,application/pdf,text/plain,image/*";
export const DOCUMENT_NOTE = "ФИО, телефон и адрес удаляем до сохранения. Само фото не храним, только распознанный текст.";

/** Строка внизу поля жалобы: «+», превью вложений и подсказка. */
export function AttachmentBar({
  att,
  disabled,
  trailing,
}: {
  att: Attachments;
  disabled?: boolean;
  /** Справа в той же строке: кнопка микрофона */
  trailing?: React.ReactNode;
}) {
  const picker = useFilePicker({
    options: COMPLAINT_OPTIONS,
    desktopAccept: "image/*,video/*,.pdf,.txt,application/pdf,text/plain",
    onFiles: (files) => void att.addFiles(files),
    note: PRIVACY_NOTE,
    title: "Что приложить",
  });
  const isTouch = picker.isTouch;
  const full = att.items.length >= MAX_ATTACHMENTS;

  return (
    <>
      <div className="flex flex-wrap items-center gap-3 px-2 pb-2 pt-1">
        <button
          type="button"
          disabled={disabled || full}
          onClick={picker.open}
          aria-label="Приложить фото, видео или файл"
          aria-haspopup={isTouch ? "dialog" : undefined}
          title={full ? `Не больше ${MAX_ATTACHMENTS} файлов` : "Приложить фото, видео или файл"}
          className="w-11 h-11 shrink-0 rounded-full bg-slate-100 text-slate-800 inline-flex items-center justify-center hover:bg-teal-50 hover:text-teal-800 disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-600"
        >
          <PlusIcon className="w-6 h-6" />
        </button>

        {att.items.map((it) =>
          it.shape === "tile" ? (
            <div key={it.id} className="relative w-11 h-11 shrink-0">
              {it.status === "ready" && it.data?.kind === "image" ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={`data:image/jpeg;base64,${it.data.data_base64}`}
                  alt={it.label}
                  className="w-11 h-11 rounded-xl object-cover border border-slate-200"
                />
              ) : (
                <span
                  className="w-11 h-11 rounded-xl bg-slate-100 border border-slate-200 flex items-center justify-center"
                  aria-label={`${it.label}: обезличиваем`}
                >
                  <span className="w-5 h-5 rounded-full border-[3px] border-teal-700 border-t-transparent animate-spin" aria-hidden="true" />
                </span>
              )}
              {it.fromVideo && (
                <span className="absolute left-1 bottom-1 rounded bg-slate-900/70 px-1 text-[10px] leading-4 text-white" aria-hidden="true">
                  ▶
                </span>
              )}
              <button
                type="button"
                onClick={() => att.remove(it.id)}
                aria-label={`Убрать вложение: ${it.label}`}
                className="absolute -right-2 -top-2 w-6 h-6 rounded-full bg-slate-700 text-white text-xs leading-6 text-center shadow hover:bg-rose-600 after:absolute after:-inset-2 after:content-['']"
              >
                ✕
              </button>
            </div>
          ) : (
            <div
              key={it.id}
              className="relative h-11 rounded-xl border border-slate-200 bg-slate-50 flex items-center gap-2 pl-1 pr-9 max-w-[220px]"
            >
              <span className="w-9 h-9 shrink-0 rounded-lg bg-white border border-slate-200 text-teal-700 flex items-center justify-center">
                {it.status === "processing" ? (
                  <span className="w-5 h-5 rounded-full border-[3px] border-teal-700 border-t-transparent animate-spin" aria-hidden="true" />
                ) : (
                  <FileMedicalIcon className="w-5 h-5" />
                )}
              </span>
              <span className="text-sm text-slate-700 truncate">
                {it.status === "processing" ? "Обезличиваем…" : it.data?.name || it.label}
              </span>
              <button
                type="button"
                onClick={() => att.remove(it.id)}
                aria-label={`Убрать вложение: ${it.label}`}
                className="absolute right-0 top-0 w-9 h-11 text-slate-500 hover:text-rose-600"
              >
                ✕
              </button>
            </div>
          )
        )}

        {!att.items.length && !isTouch && (
          <span className="text-sm text-slate-500">Фото, видео или PDF: перетащите сюда или вставьте скриншот</span>
        )}
        {!att.items.length && isTouch && <span className="text-sm text-slate-500">Фото, видео или файл</span>}
        {trailing}
      </div>

      {att.items.length > 0 && <p className="px-3 pb-2 text-xs text-slate-500">{PRIVACY_NOTE}</p>}

      {picker.element}
    </>
  );
}
