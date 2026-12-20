"use client";

import type { AnswerStatusInput } from "@/lib/api";

/**
 * «Нет» / «Не знаю» для пустого поля анкеты (аллергии, хронические болезни, лекарства).
 * Пустое поле без ответа — это «не заполнено», и врач не должен прочитать его как «нет».
 */
export default function AnswerStatusToggle({
  value,
  onChange,
  noneLabel = "Нет",
  hint,
}: {
  value: AnswerStatusInput;
  onChange: (next: AnswerStatusInput) => void;
  noneLabel?: string;
  hint?: string;
}) {
  const btn = (status: AnswerStatusInput, label: string) => {
    const active = value === status;
    return (
      <button
        type="button"
        aria-pressed={active}
        onClick={() => onChange(active ? "unknown" : status)}
        className={`px-3 py-1.5 rounded-full border text-xs font-semibold transition ${
          active
            ? "bg-teal-700 border-teal-700 text-white"
            : "bg-white border-slate-300 text-slate-700 hover:bg-slate-50"
        }`}
      >
        {active ? "✓ " : ""}
        {label}
      </button>
    );
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-xs text-slate-500">
        {value === "unknown" ? hint || "Если нечего добавить, отметьте:" : "Ответ сохранится для врача:"}
      </span>
      {btn("none", noneLabel)}
      {btn("dont_know", "Не знаю")}
    </div>
  );
}
