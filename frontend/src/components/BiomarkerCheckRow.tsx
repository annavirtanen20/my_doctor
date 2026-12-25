"use client";

import React, { useState } from "react";
import { formatTime, TIME_UNIT, type BiomarkerItem } from "@/lib/api";

export interface BiomarkerCorrection {
  corrected_value?: number;
  corrected_text?: string;
  corrected_ref_low?: number | null;
  corrected_ref_high?: number | null;
  remove?: boolean;
}

function showNumber(n: number | null, isTime: boolean): string {
  if (n === null) return "";
  return isTime ? formatTime(n) : String(Number(n.toFixed(3))).replace(".", ",");
}

/** «4,85» → 4.85, для времени «1:15» → 75; пусто → null; не число → NaN */
function parseNumber(s: string, isTime: boolean): number | null {
  const t = s.trim().replace(",", ".");
  if (!t) return null;
  if (isTime) {
    const m = /^(\d{1,3}):([0-5]\d)$/.exec(t);
    return m ? Number(m[1]) * 60 + Number(m[2]) : NaN;
  }
  return /^\d+(\.\d+)?$/.test(t) ? Number(t) : NaN;
}

const INPUT =
  "rounded-lg border border-amber-400 bg-white px-2.5 py-2 text-base font-semibold text-slate-900 focus:outline-none focus:ring-2 focus:ring-amber-600";

/** Показатель, который программа просит сверить с бланком: подтвердить, исправить или убрать. */
export function BiomarkerCheckRow({
  item,
  onSubmit,
}: {
  item: BiomarkerItem;
  /** true — сохранено */
  onSubmit: (fix: BiomarkerCorrection) => Promise<boolean>;
}) {
  // Норма хранится в единицах каталога, а сверяют её с бланком: возвращаем в единицы бланка
  const isTime = item.raw_unit === TIME_UNIT;
  const show = (n: number | null) => showNumber(n, isTime);
  const parse = (s: string) => parseNumber(s, isTime);
  const example = isTime ? "1:15" : "4,85";
  const mult = item.raw_value && item.normalized_value ? item.normalized_value / item.raw_value : 1;
  const low = show(item.ref_low === null ? null : item.ref_low / mult);
  const high = show(item.ref_high === null ? null : item.ref_high / mult);
  const isText = Boolean(item.value_text);
  const current = item.value_text || show(item.raw_value);

  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [refLow, setRefLow] = useState("");
  const [refHigh, setRefHigh] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function startEdit() {
    setValue(current);
    setRefLow(low);
    setRefHigh(high);
    setError(null);
    setEditing(true);
  }

  async function submit(fix: BiomarkerCorrection) {
    setBusy(true);
    try {
      if (await onSubmit(fix)) setEditing(false);
    } finally {
      setBusy(false);
    }
  }

  function save(e: React.FormEvent) {
    e.preventDefault();
    if (isText) {
      if (!value.trim()) return setError("Введите результат, как на бланке.");
      return void submit({ corrected_text: value.trim() });
    }
    const v = parse(value);
    if (v === null || Number.isNaN(v)) return setError(`Введите результат, как на бланке, например ${example}.`);
    const fix: BiomarkerCorrection = {};
    if (value !== current) fix.corrected_value = v;
    // Норму отправляем, только если её правили: иначе она не должна меняться от округления
    if (refLow !== low || refHigh !== high) {
      const l = parse(refLow);
      const h = parse(refHigh);
      if (Number.isNaN(l) || Number.isNaN(h)) return setError(isTime ? "Норму введите как время, например от 0:30 до 2:00." : "В норме должны быть числа, например от 3,15 до 5,3.");
      if (l !== null && h !== null && l > h) return setError("Нижняя граница нормы больше верхней.");
      fix.corrected_ref_low = l;
      fix.corrected_ref_high = h;
    }
    void submit(fix);
  }

  const norm = low && high ? `${low}–${high}` : high ? `до ${high}` : low ? `от ${low}` : "";

  if (!editing) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 bg-white/80 rounded-xl px-3 py-2.5">
        <div className="text-sm">
          {item.display_name}: <b>{current}</b> {item.raw_unit}
          {!isText && <div className="text-xs text-amber-900">{norm ? `Норма: ${norm}` : "Норма не распознана"}</div>}
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => void submit({})}
            aria-label={`${item.display_name}: верно`}
            className="min-h-[44px] px-4 rounded-xl bg-amber-700 text-white text-sm font-semibold hover:bg-amber-800 disabled:opacity-50"
          >
            Верно
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={startEdit}
            aria-label={`${item.display_name}: исправить`}
            className="min-h-[44px] px-4 rounded-xl bg-white border border-amber-700 text-amber-900 text-sm font-semibold hover:bg-amber-100 disabled:opacity-50"
          >
            Исправить
          </button>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={save} className="bg-white rounded-xl px-3 py-3 space-y-3 text-sm">
      <div className="font-semibold">{item.display_name}</div>
      <div className="flex flex-wrap items-end gap-x-5 gap-y-3">
        <label className="block">
          <span className="block mb-1 text-xs">Результат{item.raw_unit ? `, ${item.raw_unit}` : ""}</span>
          <input
            autoFocus
            type="text"
            inputMode={isText || isTime ? "text" : "decimal"}
            maxLength={80}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            className={`${INPUT} ${isText ? "w-56" : "w-28"}`}
          />
        </label>
        {!isText && (
          <div>
            <span className="block mb-1 text-xs">Норма: от и до</span>
            <div className="flex items-center gap-2">
              <input
                type="text"
                inputMode={isTime ? "text" : "decimal"}
                aria-label="Норма от"
                value={refLow}
                onChange={(e) => setRefLow(e.target.value)}
                className={`${INPUT} w-20`}
              />
              <span aria-hidden="true">–</span>
              <input
                type="text"
                inputMode={isTime ? "text" : "decimal"}
                aria-label="Норма до"
                value={refHigh}
                onChange={(e) => setRefHigh(e.target.value)}
                className={`${INPUT} w-20`}
              />
            </div>
          </div>
        )}
      </div>
      {error && (
        <p role="alert" className="text-rose-700 font-medium">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          disabled={busy}
          className="min-h-[44px] px-4 rounded-xl bg-amber-700 text-white font-semibold hover:bg-amber-800 disabled:opacity-50"
        >
          Сохранить
        </button>
        <button
          type="button"
          onClick={() => setEditing(false)}
          className="min-h-[44px] px-4 rounded-xl bg-slate-100 text-slate-800 font-semibold hover:bg-slate-200"
        >
          Отмена
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            if (window.confirm(`Убрать «${item.display_name}» из этого документа?`)) void submit({ remove: true });
          }}
          className="min-h-[44px] px-3 text-rose-700 font-semibold hover:text-rose-900 disabled:opacity-50"
        >
          Такого показателя на бланке нет
        </button>
      </div>
    </form>
  );
}
