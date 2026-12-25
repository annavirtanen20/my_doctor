"use client";

import React, { useCallback, useEffect, useState } from "react";
import qrcode from "qrcode-generator";
import { apiFetch } from "@/lib/api";
import { CopyIcon, StethoscopeIcon } from "@/components/Icons";
import { SHEET_NAME_KEY, countAbnormal } from "@/components/DoctorSheet";
import { SHEET_HIDDEN_KEY as HIDDEN_KEY } from "@/lib/auth";
import type { CurrentConsult } from "@/components/ConsiliumView";

interface ShareLink {
  token: string;
  expires_at: string;
  views_count: number;
  share_path: string;
}

function plural(n: number, one: string, few: string, many: string): string {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}

function untilText(iso: string): string {
  const d = new Date(iso);
  const now = new Date();
  const time = d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return `до ${time}`;
  const tomorrow = new Date(now);
  tomorrow.setDate(now.getDate() + 1);
  if (d.toDateString() === tomorrow.toDateString()) return `до завтра, ${time}`;
  return `до ${d.toLocaleDateString("ru-RU")}, ${time}`;
}

/** Полная ссылка для врача. ФИО кладём в #-часть: браузер её на сервер не отправляет. */
function fullUrl(link: ShareLink, name: string): string {
  const base = `${window.location.origin}${link.share_path}`;
  const trimmed = name.trim();
  return trimmed ? `${base}#name=${encodeURIComponent(trimmed)}` : base;
}

function QrCode({ text }: { text: string }) {
  const qr = qrcode(0, "M");
  qr.addData(text);
  qr.make();
  return (
    <div
      className="w-[150px] h-[150px] shrink-0 rounded-lg bg-white p-1.5 border border-emerald-200 [&>svg]:w-full [&>svg]:h-full"
      aria-label="QR-код ссылки для врача"
      dangerouslySetInnerHTML={{ __html: qr.createSvgTag({ cellSize: 4, margin: 0, scalable: true }) }}
    />
  );
}

/** Ответ «нет» или «не знаю» — поле заполнено, хотя список пуст. */
function isAnswered(status: string | undefined): boolean {
  return status === "none" || status === "dont_know";
}

/** Короткая подпись в карточке сводки вместо «0». */
function answerShort(status: string | undefined): string {
  if (status === "none") return "нет";
  if (status === "dont_know") return "не знаю";
  return "не указано";
}

function unansweredText(fields: string[]): string {
  const list =
    fields.length === 1 ? fields[0] : `${fields.slice(0, -1).join(", ")} и ${fields[fields.length - 1]}`;
  const text = `Не указаны ${list}.`;
  return text;
}

function Stat({
  value,
  label,
  alert,
  muted,
}: {
  value: number | string;
  label: string;
  alert?: boolean;
  muted?: boolean;
}) {
  const isWord = typeof value === "string" && value !== "…";
  return (
    <div
      className={`rounded-xl border px-3 py-2.5 ${
        alert ? "bg-rose-50 border-rose-200" : muted ? "bg-white border-dashed border-slate-300" : "bg-slate-50 border-slate-200"
      }`}
    >
      <div
        className={`${isWord ? "text-base" : "text-lg"} font-bold ${
          alert ? "text-rose-800" : muted ? "text-slate-500" : "text-slate-900"
        }`}
      >
        {value}
      </div>
      <div className="text-xs text-slate-600">{label}</div>
    </div>
  );
}

function StepTitle({ n, children }: { n: number; children: React.ReactNode }) {
  return (
    <h3 className="flex items-center gap-2.5 text-base font-bold text-slate-900">
      <span className="w-6 h-6 rounded-full bg-teal-700 text-white text-xs flex items-center justify-center shrink-0">
        {n}
      </span>
      {children}
    </h3>
  );
}

/**
 * Вкладка «Для врача» — единственное место управления листом:
 * 1) что увидит врач и ФИО, 2) как показать (экран, печать, ссылка), 3) действующие ссылки.
 * Сам лист (/doctor/[token]) — только документ для врача.
 */
type SheetSection = "complaint" | "answers" | "allergies" | "medications" | "labs";

export function DoctorTab({
  onToast,
  onGoToProfile,
  onGoToRecords,
  currentConsult,
  onBackToConsult,
}: {
  onToast: (type: "ok" | "err", text: string) => void;
  onGoToProfile: () => void;
  onGoToRecords: () => void;
  /** Разбор, открытый на вкладке «Мне плохо» (жалоба и ответы попадут на лист) */
  currentConsult?: CurrentConsult | null;
  onBackToConsult?: () => void;
}) {
  // Что не включать в лист. Только на время вкладки браузера.
  const [hidden, setHidden] = useState<SheetSection[]>([]);
  useEffect(() => {
    try {
      const raw = window.sessionStorage.getItem(HIDDEN_KEY);
      if (raw) setHidden(JSON.parse(raw));
    } catch {
      // нет доступа к sessionStorage
    }
  }, []);
  function toggleSection(key: SheetSection) {
    setHidden((prev) => {
      const next = prev.includes(key) ? prev.filter((x) => x !== key) : [...prev, key];
      try {
        window.sessionStorage.setItem(HIDDEN_KEY, JSON.stringify(next));
      } catch {
        // не страшно: выбор просто не переживёт перезагрузку
      }
      return next;
    });
  }
  // Жалобу «для другого» к листу владельца не пристёгиваем: у неё свой лист
  const consultForSheet = currentConsult && currentConsult.subject === "self" ? currentConsult : null;
  const effectiveHidden = hidden.filter((x) => consultForSheet || (x !== "complaint" && x !== "answers"));
  const withConsult = !!consultForSheet && !(effectiveHidden.includes("complaint") && effectiveHidden.includes("answers"));
  function previewHref(print: boolean): string {
    const q = new URLSearchParams();
    if (withConsult) q.set("session", consultForSheet!.sessionId);
    if (effectiveHidden.length) q.set("hide", effectiveHidden.join(","));
    if (print) q.set("print", "1");
    const qs = q.toString();
    return `/doctor/preview${qs ? `?${qs}` : ""}`;
  }
  const [sheet, setSheet] = useState<any | null>(null);
  const [links, setLinks] = useState<ShareLink[] | null>(null);
  const [name, setName] = useState("");
  const [choosingTtl, setChoosingTtl] = useState(false);
  const [freshToken, setFreshToken] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const [qrOpen, setQrOpen] = useState<string | null>(null);

  const loadLinks = useCallback(async () => {
    try {
      setLinks(await apiFetch<ShareLink[]>("/doctor-share"));
    } catch {
      setLinks([]);
    }
  }, []);

  useEffect(() => {
    setName(window.localStorage.getItem(SHEET_NAME_KEY) || "");
    apiFetch<any>("/doctor-sheet").then(setSheet).catch(() => setSheet(null));
    void loadLinks();
  }, [loadLinks]);

  function changeName(value: string) {
    setName(value);
    if (value.trim()) window.localStorage.setItem(SHEET_NAME_KEY, value);
    else window.localStorage.removeItem(SHEET_NAME_KEY);
  }

  async function createLink(ttlMinutes: number) {
    try {
      const res = await apiFetch<ShareLink>("/doctor-share", {
        method: "POST",
        body: JSON.stringify({
          mode: "doctor_view",
          ttl_minutes: ttlMinutes,
          consilium_session_id: withConsult ? consultForSheet!.sessionId : null,
          hidden_sections: effectiveHidden,
        }),
      });
      setChoosingTtl(false);
      setFreshToken(res.token);
      setQrOpen(res.token);
      await loadLinks();
      onToast("ok", "Ссылка для врача готова.");
    } catch {
      onToast("err", "Не получилось создать ссылку. Попробуйте ещё раз.");
    }
  }

  async function copyLink(link: ShareLink) {
    try {
      await navigator.clipboard.writeText(fullUrl(link, name));
      setCopied(link.token);
      setTimeout(() => setCopied(null), 2000);
    } catch {
      onToast("err", "Не получилось скопировать. Откройте QR-код или «Поделиться».");
    }
  }

  async function shareLink(link: ShareLink) {
    try {
      await navigator.share({ title: "Лист для врача", url: fullUrl(link, name) });
    } catch {
      // пользователь закрыл окно «Поделиться»
    }
  }

  async function revokeLink(link: ShareLink) {
    try {
      await apiFetch(`/doctor-share/${link.token}`, { method: "DELETE" });
      await loadLinks();
      onToast("ok", "Ссылка отключена, врач больше не сможет её открыть.");
    } catch {
      onToast("err", "Не получилось отключить ссылку. Попробуйте ещё раз.");
    }
  }

  const pf = sheet?.patient_facts || {};
  const { total, abnormal } = countAbnormal(sheet);
  const unverified = (sheet?.all_latest_biomarkers || []).filter((b: any) => b.unverified).length;
  const allergies = pf.allergies?.length || 0;
  const meds = pf.current_medications?.length || 0;
  const studies = sheet?.recent_clinical_notes?.length || 0;
  // Поля, по которым пациент ничего не ответил (пустой список без «Нет» / «Не знаю»)
  const unanswered = [
    !(pf.chronic_conditions?.length) && !isAnswered(pf.chronic_status) ? "хронические болезни" : null,
    !allergies && !isAnswered(pf.allergies_status) ? "аллергии" : null,
    !meds && !isAnswered(pf.medications_status) ? "лекарства" : null,
  ].filter(Boolean) as string[];
  const canShare = typeof navigator !== "undefined" && typeof navigator.share === "function";

  const card = "bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm space-y-4";
  const option =
    "flex-1 min-w-[150px] text-left rounded-2xl border px-4 py-3 transition";

  return (
    <div className="space-y-6">
      {currentConsult && onBackToConsult && (
        <div className="rounded-2xl bg-teal-50 border border-teal-200 px-4 py-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-teal-950">
              Открыт разбор{currentConsult.subject === "other" ? " для другого человека" : ""}
            </p>
            {currentConsult.complaints && (
              <p className="text-sm text-slate-700 line-clamp-1 break-words">{currentConsult.complaints}</p>
            )}
          </div>
          <button
            type="button"
            onClick={onBackToConsult}
            className="shrink-0 self-start sm:self-center min-h-[44px] px-4 rounded-xl bg-white border border-teal-300 text-sm font-semibold text-teal-900 hover:bg-teal-100"
          >
            ← Вернуться к разбору
          </button>
        </div>
      )}
      <section className={card}>
        <div className="flex items-start gap-3.5">
          <div className="w-11 h-11 rounded-2xl bg-teal-50 text-teal-700 flex items-center justify-center shrink-0">
            <StethoscopeIcon className="w-6 h-6" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-slate-900">Лист для врача</h2>
            <p className="text-sm text-slate-600 mt-1 leading-relaxed">
              Одна страница A4: жалоба, аллергии, лекарства и анализы, без выводов ИИ.
            </p>
          </div>
        </div>
      </section>

      {/* 1. Что увидит врач */}
      <section className={card}>
        <StepTitle n={1}>Что увидит врач</StepTitle>
        <div className={`grid grid-cols-2 gap-2.5 ${!sheet || total > 0 ? "sm:grid-cols-5" : "sm:grid-cols-4"}`}>
          <Stat
            value={!sheet ? "…" : allergies > 0 ? allergies : answerShort(pf.allergies_status)}
            label={allergies > 0 ? plural(allergies, "аллергия", "аллергии", "аллергий") : "аллергии"}
            muted={!!sheet && allergies === 0 && !isAnswered(pf.allergies_status)}
          />
          <Stat
            value={!sheet ? "…" : meds > 0 ? meds : answerShort(pf.medications_status)}
            label={meds > 0 ? plural(meds, "лекарство", "лекарства", "лекарств") : "лекарства"}
            muted={!!sheet && meds === 0 && !isAnswered(pf.medications_status)}
          />
          <Stat
            value={sheet ? studies : "…"}
            label="МРТ, УЗИ, выписки"
          />
          <Stat value={sheet ? total : "…"} label={plural(total, "анализ", "анализа", "анализов")} />
          {/* Без анализов «0 вне нормы» звучит как «всё в норме»: в этом случае счётчика нет */}
          {(!sheet || total > 0) && (
            <Stat value={sheet ? abnormal : "…"} label="вне нормы" alert={abnormal > 0} />
          )}
        </div>
        {sheet && unanswered.length > 0 && (
          <p className="text-xs text-slate-600">
            {unansweredText(unanswered)} На листе будет «Нет данных».{" "}
            <button type="button" onClick={onGoToProfile} className="font-semibold text-teal-800 underline">
              Указать
            </button>
          </p>
        )}
        {sheet && total === 0 && studies === 0 && (
          <p className="text-xs text-slate-600">
            Анализов пока нет.{" "}
            <button type="button" onClick={onGoToRecords} className="font-semibold text-teal-800 underline">
              Загрузить бланк
            </button>
          </p>
        )}
        {unverified > 0 && !hidden.includes("labs") && (
          <p className="text-sm text-amber-950 bg-amber-50 border border-amber-200 rounded-xl p-3">
            Не проверено показателей: {unverified}. Врач увидит их с пометкой «Не проверено».{" "}
            <button type="button" onClick={onGoToRecords} className="font-semibold text-teal-800 underline">
              Сверить с бланком
            </button>
          </p>
        )}
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold text-slate-800 mb-1.5">Что включить в лист</legend>
          {currentConsult?.subject === "other" && (
            <p className="text-xs text-slate-600">
              Открытый разбор сделан для другого человека, поэтому его жалоба сюда не попадёт. Его лист с жалобами и
              ответами:{" "}
              <a
                href={`/doctor/preview?session=${encodeURIComponent(currentConsult.sessionId)}`}
                className="font-semibold text-teal-800 underline"
              >
                открыть
              </a>
              .
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {(
              [
                ...(consultForSheet
                  ? ([
                      ["complaint", "Жалоба"],
                      ["answers", "Ответы на вопросы"],
                    ] as [SheetSection, string][])
                  : []),
                ["allergies", "Аллергии"],
                ["medications", "Лекарства"],
                ["labs", "Анализы и исследования"],
              ] as [SheetSection, string][]
            ).map(([key, label]) => {
              const on = !effectiveHidden.includes(key);
              return (
                <label
                  key={key}
                  className={`inline-flex items-center gap-2 min-h-[40px] px-3 rounded-xl border text-sm cursor-pointer ${
                    on ? "border-teal-300 bg-teal-50 text-teal-950" : "border-slate-300 bg-white text-slate-500"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={on}
                    onChange={() => toggleSection(key)}
                    className="w-4 h-4 accent-teal-700"
                  />
                  {label}
                </label>
              );
            })}
          </div>
          {consultForSheet ? (
            <p className="text-xs text-slate-500">
              Жалоба и ответы берутся из открытого разбора, без выводов ИИ.
            </p>
          ) : (
            <p className="text-xs text-slate-500">
              Чтобы добавить на лист текущую жалобу, сначала пройдите разбор на вкладке «Мне плохо».
            </p>
          )}
        </fieldset>
        <div>
          <label className="block text-xs font-medium text-slate-600 mb-1">
            ФИО на листе (необязательно). Хранится только на этом устройстве, на сервер не передаётся.
          </label>
          <input
            type="text"
            value={name}
            onChange={(e) => changeName(e.target.value)}
            placeholder="Например: Иванова Мария Сергеевна"
            className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
          />
        </div>
      </section>

      {/* 2. Как показать врачу */}
      <section className={card}>
        <StepTitle n={2}>Как показать врачу</StepTitle>
        <div className="flex flex-wrap gap-3">
          <a href={previewHref(false)} className={`${option} border-slate-300 bg-white hover:bg-slate-50`}>
            <div className="text-sm font-bold text-slate-900">Показать с экрана</div>
            <div className="text-xs text-slate-500 mt-0.5">Открыть лист на весь экран</div>
          </a>
          <a href={previewHref(true)} className={`${option} border-slate-300 bg-white hover:bg-slate-50`}>
            <div className="text-sm font-bold text-slate-900">Распечатать / PDF</div>
            <div className="text-xs text-slate-500 mt-0.5">Без создания ссылки</div>
          </a>
          <button
            type="button"
            onClick={() => setChoosingTtl((v) => !v)}
            aria-expanded={choosingTtl}
            className={`${option} border-teal-700 bg-teal-700 hover:bg-teal-800`}
          >
            <div className="text-sm font-bold text-white">Отправить ссылку</div>
            <div className="text-xs text-teal-50 mt-0.5">Врач откроет лист у себя</div>
          </button>
        </div>
        {choosingTtl && (
          <div className="rounded-2xl border border-teal-200 bg-teal-50 p-3.5 flex flex-wrap items-center gap-2.5">
            <span className="text-sm text-teal-950 mr-1">Сколько будет работать ссылка?</span>
            <button
              type="button"
              onClick={() => createLink(30)}
              className="px-4 py-2 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800"
            >
              30 минут (на приём)
            </button>
            <button
              type="button"
              onClick={() => createLink(1440)}
              className="px-4 py-2 rounded-xl bg-white border border-teal-300 text-teal-900 text-sm font-semibold hover:bg-teal-100"
            >
              24 часа
            </button>
          </div>
        )}
      </section>

      {/* 3. Активные ссылки */}
      <section className={card}>
        <StepTitle n={3}>Активные ссылки</StepTitle>
        {links === null ? (
          <p className="text-sm text-slate-500">Загрузка…</p>
        ) : links.length === 0 ? (
          <p className="text-sm text-slate-500">
            Сейчас по ссылке лист никто открыть не может.
          </p>
        ) : (
          <ul className="space-y-3">
            {links.map((link) => {
              const fresh = link.token === freshToken;
              const showQr = qrOpen === link.token;
              return (
                <li
                  key={link.token}
                  className={`rounded-2xl border p-3.5 ${
                    fresh ? "border-emerald-300 bg-emerald-50/70" : "border-slate-200"
                  }`}
                >
                  <div className="flex gap-4 items-start">
                    {showQr && <QrCode text={fullUrl(link, name)} />}
                    <div className="flex-1 min-w-0 space-y-2">
                      <div>
                        <div className="text-sm font-bold text-slate-900">
                          Ссылка работает {untilText(link.expires_at)}
                        </div>
                        <div className="text-xs text-slate-500">
                          {link.views_count > 0
                            ? `Врач открыл ${link.views_count} ${plural(link.views_count, "раз", "раза", "раз")}`
                            : "Врач ещё не открывал"}
                          {showQr && " · врач может отсканировать QR-код своим телефоном"}
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => copyLink(link)}
                          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-teal-700 text-white text-xs font-semibold hover:bg-teal-800"
                        >
                          <CopyIcon className="w-3.5 h-3.5" />
                          {copied === link.token ? "Скопировано!" : "Копировать"}
                        </button>
                        {canShare && (
                          <button
                            type="button"
                            onClick={() => shareLink(link)}
                            className="px-3.5 py-2 rounded-xl bg-white border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                          >
                            Поделиться…
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setQrOpen(showQr ? null : link.token)}
                          className="px-3.5 py-2 rounded-xl bg-white border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                        >
                          {showQr ? "Скрыть QR" : "QR-код"}
                        </button>
                        <button
                          type="button"
                          onClick={() => revokeLink(link)}
                          className="px-3.5 py-2 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-800 hover:bg-rose-100"
                        >
                          Отключить
                        </button>
                      </div>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
