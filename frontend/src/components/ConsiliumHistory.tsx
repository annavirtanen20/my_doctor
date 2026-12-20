"use client";

import React, { useState } from "react";
import { TrashIcon } from "@/components/Icons";

export interface HistoryItem {
  session_id: string;
  created_at: string | null;
  complaints_preview: string;
  /** "self" — для себя, "other" — для другого человека, null — старые разборы */
  subject: "self" | "other" | null;
  red_flag_triggered: boolean;
  urgency_level: string | null;
  recommended_specialist: string | null;
  has_outcome: boolean;
}

const URGENCY_DOT: Record<string, { dot: string; label: string }> = {
  routine_planned: { dot: "bg-emerald-600", label: "низкая срочность" },
  soon_days: { dot: "bg-amber-500", label: "средняя срочность" },
  urgent_24h: { dot: "bg-orange-600", label: "высокая срочность" },
  emergency_103: { dot: "bg-red-600", label: "экстренно" },
  undetermined: { dot: "bg-slate-400", label: "срочность не определена" },
};

export function formatHistoryDate(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "long",
    ...(sameYear ? {} : { year: "numeric" }),
  });
}

const COLLAPSED_COUNT = 5;

interface Props {
  items: HistoryItem[];
  openingId: string | null;
  onOpen: (id: string) => void;
  onDelete: (id: string) => Promise<void>;
}

/** «Мои разборы»: прошлые обращения, новые сверху. */
export function ConsiliumHistory({ items, openingId, onOpen, onDelete }: Props) {
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  if (!items.length) return null;
  const visible = showAll ? items : items.slice(0, COLLAPSED_COUNT);

  async function handleDelete(id: string) {
    setDeletingId(id);
    try {
      await onDelete(id);
    } finally {
      setDeletingId(null);
      setConfirmId(null);
    }
  }

  return (
    <section
      aria-labelledby="history-heading"
      className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-6 flex flex-col gap-3"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="history-heading" className="text-lg font-bold text-slate-900">
          Мои разборы
        </h2>
        <span className="text-sm text-slate-600">{items.length}</span>
      </div>
      <ul className="flex flex-col gap-2">
        {visible.map((it) => {
          const u = it.red_flag_triggered
            ? URGENCY_DOT.emergency_103
            : URGENCY_DOT[it.urgency_level || ""] || null;
          const confirming = confirmId === it.session_id;
          return (
            <li key={it.session_id} className="rounded-2xl border border-slate-200">
              {confirming ? (
                <div className="p-3 flex flex-col sm:flex-row sm:items-center gap-3">
                  <p className="text-base text-slate-800 flex-1">Удалить этот разбор? Вернуть его будет нельзя.</p>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={deletingId === it.session_id}
                      onClick={() => void handleDelete(it.session_id)}
                      className="min-h-[44px] px-4 rounded-xl bg-rose-700 text-white text-base font-semibold hover:bg-rose-800 disabled:opacity-60"
                    >
                      {deletingId === it.session_id ? "Удаляем…" : "Удалить"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmId(null)}
                      className="min-h-[44px] px-4 rounded-xl border border-slate-300 text-base font-semibold text-slate-800 hover:bg-slate-50"
                    >
                      Отмена
                    </button>
                  </div>
                </div>
              ) : (
                <div className="flex items-stretch">
                  <button
                    type="button"
                    onClick={() => onOpen(it.session_id)}
                    disabled={openingId !== null}
                    className="flex-1 min-w-0 text-left p-3 rounded-l-2xl hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-600 disabled:opacity-70"
                  >
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate-600">
                      <span className="font-semibold text-slate-700">{formatHistoryDate(it.created_at)}</span>
                      {u && (
                        <span className="inline-flex items-center gap-1.5">
                          <span aria-hidden="true" className={`w-2.5 h-2.5 rounded-full ${u.dot}`} />
                          {u.label}
                        </span>
                      )}
                      {it.subject === "other" && (
                        <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">для другого человека</span>
                      )}
                      {it.has_outcome && (
                        <span className="px-2 py-0.5 rounded-full bg-teal-50 text-teal-800">есть исход</span>
                      )}
                    </span>
                    <span className="mt-1 block text-base text-slate-900 break-words">
                      {openingId === it.session_id ? "Открываем…" : it.complaints_preview}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmId(it.session_id)}
                    aria-label={`Удалить разбор от ${formatHistoryDate(it.created_at)}`}
                    className="shrink-0 w-12 flex items-center justify-center rounded-r-2xl text-slate-500 hover:text-rose-700 hover:bg-rose-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-600"
                  >
                    <TrashIcon className="w-5 h-5" />
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {items.length > COLLAPSED_COUNT && (
        <button
          type="button"
          onClick={() => setShowAll((v) => !v)}
          className="self-start min-h-[44px] text-base font-semibold text-teal-700 hover:text-teal-900"
        >
          {showAll ? "Свернуть" : `Показать все (${items.length})`}
        </button>
      )}
    </section>
  );
}
