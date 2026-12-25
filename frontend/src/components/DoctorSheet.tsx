import React from "react";
import { APP_NAME } from "@/lib/api";

export { SHEET_NAME_KEY } from "@/lib/auth";

// Statuses the backend treats as out of range (lab_parser.ABNORMAL_STATUSES).
// "unknown" (no reference range) is deliberately not highlighted.
export const DEVIATION: Record<string, string> = {
  high: "↑ выше нормы",
  low: "↓ ниже нормы",
  critical: "‼ критично",
  abnormal: "≠ отклонение",
};

function ruDate(iso: string | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  return m ? `${m[3]}.${m[2]}.${m[1]}` : iso || "";
}

/** "6.58 (2025-04-15) -> 7.1 (2025-06-01)" → пары [дата, значение] для показа. */
export function trendPoints(trend: string | undefined): { date: string; value: string }[] {
  if (!trend) return [];
  return trend
    .split("->")
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => {
      const m = /^(.*?)\s*\((\d{4}-\d{2}-\d{2})\)$/.exec(part);
      return m ? { value: m[1], date: ruDate(m[2]) } : { value: part, date: "" };
    });
}

function trendText(trend: string | undefined): string {
  return trendPoints(trend)
    .map((p) => (p.date ? `${p.date}: ${p.value}` : p.value))
    .join(" → ");
}

/**
 * Пустое поле на листе: врач не должен прочитать «не заполнено» как «нет».
 * Статус приходит с сервера: unknown | none | dont_know (listed — когда есть список).
 */
export const EMPTY_FIELD_TEXT: Record<"allergies" | "chronic" | "medications", Record<string, string>> = {
  allergies: {
    none: "Со слов пациента, известных аллергий нет",
    dont_know: "Пациент не знает",
    unknown: "Нет данных",
  },
  chronic: {
    none: "Со слов пациента, хронических заболеваний нет",
    dont_know: "Пациент не знает",
    unknown: "Нет данных",
  },
  medications: {
    none: "Со слов пациента, постоянно ничего не принимает",
    dont_know: "Пациент не знает",
    unknown: "Нет данных",
  },
};

export function emptyFieldText(kind: keyof typeof EMPTY_FIELD_TEXT, status: string | undefined): string {
  const texts = EMPTY_FIELD_TEXT[kind];
  return texts[status || "unknown"] || texts.unknown;
}

export function countAbnormal(data: any): { total: number; abnormal: number } {
  const list: any[] = data?.all_latest_biomarkers || [];
  return { total: list.length, abnormal: list.filter((b) => DEVIATION[b.status]).length };
}

/** Сам лист для врача: один и тот же для ссылки и для показа/печати владельцем. */
export function DoctorSheet({
  data,
  patientName,
  expiresAt,
}: {
  data: any;
  patientName?: string;
  expiresAt?: string;
}) {
  const pf = data.patient_facts || {};
  // Out-of-range values first (stable sort keeps the backend order inside each group).
  const rawBiomarkers: any[] = data.all_latest_biomarkers || [];
  const biomarkers = [...rawBiomarkers].sort(
    (a, b) => Number(!DEVIATION[a.status]) - Number(!DEVIATION[b.status])
  );
  const abnormalCount = biomarkers.filter((b) => DEVIATION[b.status]).length;
  const hasUnverified = biomarkers.some((b) => b.unverified || String(b.trend || "").includes("не проверено"));
  const name = (patientName || "").trim();
  const notes: any[] = data.recent_clinical_notes || [];
  // Разделы, которые пациент решил не включать, и лист для другого человека (только жалобы)
  const hidden = new Set<string>(data.hidden_sections || []);
  const forOther = !!data.for_other;
  const cc = data.current_complaint;
  const ccAnswers: { question: string; answer: string }[] = cc?.answers || [];
  const showAllergies = !hidden.has("allergies");

  return (
    <div className="max-w-4xl mx-auto px-3 py-4 sm:p-8 bg-white min-h-screen break-words overflow-x-hidden print:overflow-visible">
      <div className="flex items-start justify-between gap-3 border-b border-slate-300 pb-4 mb-5">
        <div className="min-w-0">
          <div className="text-xs uppercase tracking-wider font-semibold text-teal-800">
            {APP_NAME} • {forOther ? "Со слов обратившегося" : "Выписка из архива пациента"}
          </div>
          <h1 className="text-lg sm:text-xl font-bold text-slate-900 mt-1">
            {forOther ? "Жалобы и ответы на уточняющие вопросы" : "Сводка анамнеза и лабораторной динамики"}
          </h1>
          {name && (
            <div className="text-sm font-semibold text-slate-800 mt-1">Пациент: {name}</div>
          )}
          <p className="text-xs text-slate-500 mt-0.5">{data.legal_notice}</p>
        </div>
        <button
          type="button"
          onClick={() => window.print()}
          className="no-print px-3.5 py-2 rounded-xl bg-slate-900 text-white text-xs font-medium shrink-0"
        >
          Печать / PDF
        </button>
      </div>

      {/* Текущее обращение: слова пациента и его ответы, без выводов ИИ */}
      {cc && (cc.complaints || ccAnswers.length > 0) && (
        <div className="mb-5 p-4 rounded-xl border-2 border-slate-300 break-inside-avoid">
          <h2 className="text-sm font-bold text-slate-900 mb-2">
            Текущее обращение{cc.date ? ` от ${ruDate(cc.date)}` : ""} (со слов пациента)
          </h2>
          {cc.complaints && (
            <p className="text-sm text-slate-900 leading-relaxed whitespace-pre-line">{cc.complaints}</p>
          )}
          {ccAnswers.length > 0 && (
            <dl className="mt-3 space-y-1.5 text-xs">
              {ccAnswers.map((a, idx) => (
                <div key={idx} className="break-inside-avoid">
                  <dt className="text-slate-500">{a.question}</dt>
                  <dd className="text-slate-900 font-medium whitespace-pre-line break-words">{a.answer}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      )}

      {!forOther && (
      <>
      {/* Patient Core Facts & Allergies */}
      <div className={`grid grid-cols-1 gap-3 mb-5 ${showAllergies ? "sm:grid-cols-3" : "sm:grid-cols-2"}`}>
        <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50 text-xs space-y-1">
          <div className="font-semibold text-slate-900">Антропометрия</div>
          <div>Пол: {pf.sex === "female" ? "Женский" : pf.sex === "male" ? "Мужской" : "не указан"}</div>
          <div>Год рождения: {pf.birth_year || "—"} ({pf.age_range})</div>
          <div>Группа крови: {pf.blood_type ? pf.blood_type.replace("Rh-", "Rh−") : "—"}</div>
          <div>
            Рост / Вес / ИМТ: {pf.height_cm || "—"} см / {pf.weight_kg || "—"} кг /{" "}
            {pf.bmi || "—"}
          </div>
        </div>

        {showAllergies && (
        <div className="p-3.5 rounded-xl border border-rose-300 bg-rose-50/70 text-xs space-y-1">
          <div className="font-bold text-rose-950 uppercase">
            Аллергии и непереносимость
          </div>
          {pf.allergies?.length ? (
            <ul className="list-disc pl-4 text-rose-950 font-medium">
              {pf.allergies.map((a: string) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          ) : (
            <div className={pf.allergies_status === "none" ? "text-slate-700" : "text-slate-600 italic"}>
              {emptyFieldText("allergies", pf.allergies_status)}
            </div>
          )}
        </div>
        )}

        <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50 text-xs space-y-1">
          <div className="font-semibold text-slate-900">
            Хронические диагнозы (анамнез)
          </div>
          {pf.chronic_conditions?.length ? (
            <ul className="list-disc pl-4 text-slate-800">
              {pf.chronic_conditions.map((c: string) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
          ) : (
            <div className={pf.chronic_status === "none" ? "text-slate-700" : "text-slate-500 italic"}>
              {emptyFieldText("chronic", pf.chronic_status)}
            </div>
          )}
        </div>
      </div>

      {/* Constant Medications */}
      {!hidden.has("medications") && (
      <div className="mb-5 p-4 rounded-xl border border-slate-200">
        <h2 className="text-sm font-bold text-slate-900 mb-2">
          Постоянно принимаемые препараты и добавки (со слов пациента)
        </h2>
        {pf.current_medications?.length ? (
          <>
          <ul className="sm:hidden print:hidden divide-y divide-slate-100 text-sm">
            {pf.current_medications.map((m: any, idx: number) => (
              <li key={idx} className="py-1.5">
                <div className="font-medium text-slate-900">{m.name}</div>
                <div className="text-xs text-slate-600">
                  {[m.dosage, m.schedule].filter(Boolean).join(" · ") || "Дозировка не указана"}
                </div>
              </li>
            ))}
          </ul>
          <table className="hidden sm:table print:table w-full text-xs text-left">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-1">Препарат</th>
                <th className="py-1">Дозировка</th>
                <th className="py-1">Режим приёма</th>
              </tr>
            </thead>
            <tbody>
              {pf.current_medications.map((m: any, idx: number) => (
                <tr key={idx} className="border-b border-slate-100">
                  <td className="py-1.5 font-medium">{m.name}</td>
                  <td className="py-1.5">{m.dosage || "—"}</td>
                  <td className="py-1.5">{m.schedule || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </>
        ) : (
          <p className={`text-xs ${pf.medications_status === "none" ? "text-slate-700" : "text-slate-500 italic"}`}>
            {emptyFieldText("medications", pf.medications_status)}
          </p>
        )}
      </div>
      )}

      {!hidden.has("labs") && (
      <>

      {/* МРТ, УЗИ, КТ, выписки: заключения врачей, самые свежие сверху */}
      {notes.length > 0 && (
        <div className="mb-5 p-4 rounded-xl border border-slate-200">
          <h2 className="text-sm font-bold text-slate-900 mb-2">
            Исследования и выписки (заключения врачей)
          </h2>
          <ul className="divide-y divide-slate-100">
            {notes.map((n: any, idx: number) => (
              <li key={idx} className="py-2.5 first:pt-0 last:pb-0 break-inside-avoid">
                <div className="flex items-baseline gap-2 flex-wrap">
                  <span className="text-xs font-semibold text-slate-500 tabular-nums">
                    {ruDate(n.date)}
                  </span>
                  <span className="text-xs font-bold text-slate-900">{n.title}</span>
                </div>
                {n.summary && (
                  <p className="mt-1 text-xs text-slate-800 leading-relaxed whitespace-pre-line">
                    {n.summary}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Biomarkers Table */}
      <div className="mb-6 p-4 rounded-xl border border-slate-200">
        <div className="flex items-start justify-between gap-3 flex-wrap mb-2">
          <h2 className="text-sm font-bold text-slate-900">
            Лабораторные показатели и динамика (нормализованные единицы)
          </h2>
          {biomarkers.length > 0 && (
            <div
              className={`text-xs font-bold px-2.5 py-1 rounded-lg border-2 ${
                abnormalCount > 0
                  ? "border-rose-700 bg-rose-50 text-rose-800"
                  : "border-emerald-700 bg-emerald-50 text-emerald-800"
              }`}
            >
              {abnormalCount > 0
                ? `Вне референса: ${abnormalCount} из ${biomarkers.length}`
                : `Все ${biomarkers.length} в пределах референса`}
            </div>
          )}
        </div>
        {biomarkers.length ? (
          <>
            {/* Телефон: карточки вместо таблицы (таблица не помещается в 360–400 px) */}
            <ul className="sm:hidden print:hidden -mx-1 divide-y divide-slate-100">
              {biomarkers.map((b: any) => {
                const dev = DEVIATION[b.status as string];
                const points = trendPoints(b.trend);
                return (
                  <li
                    key={b.code}
                    className={
                      dev
                        ? "lab-abnormal my-1.5 rounded-lg border-l-4 border-rose-700 bg-rose-100 px-2.5 py-2 text-rose-950"
                        : "border-l-4 border-transparent px-2.5 py-2"
                    }
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className={`min-w-0 text-sm ${dev ? "font-bold" : "text-slate-900"}`}>
                        {b.name}
                      </div>
                      <div
                        className={`shrink-0 text-right text-sm tabular-nums ${
                          dev ? "font-bold text-rose-800" : "font-medium text-slate-900"
                        }`}
                      >
                        {b.latest_value} {b.unit}
                      </div>
                    </div>
                    <div className="mt-0.5 flex items-center justify-between gap-3 text-xs">
                      <span className={dev ? "text-rose-900" : "text-slate-500"}>
                        Референс: {b.ref_range || "—"}
                      </span>
                      {dev && (
                        <span className="shrink-0 whitespace-nowrap rounded border border-rose-800 bg-white px-1.5 py-px text-[11px] font-bold text-rose-800">
                          {dev}
                        </span>
                      )}
                    </div>
                    {b.unverified && (
                      <div className="mt-1">
                        <span className="inline-block whitespace-nowrap rounded border border-amber-700 bg-white px-1.5 py-px text-[11px] font-bold text-amber-900">
                          Не проверено
                        </span>
                      </div>
                    )}
                    {points.length > 1 && (
                      <div className={`mt-1 text-xs ${dev ? "text-rose-900" : "text-slate-600"}`}>
                        Динамика: {points.map((p) => (p.date ? `${p.date}: ${p.value}` : p.value)).join(" → ")}
                      </div>
                    )}
                    {points.length === 1 && points[0].date && (
                      <div className="mt-0.5 text-[11px] text-slate-500">Дата анализа: {points[0].date}</div>
                    )}
                  </li>
                );
              })}
            </ul>
            <table className="hidden sm:table print:table w-full text-xs text-left">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-1.5 pl-2">Показатель</th>
                  <th className="py-1.5">Последнее значение</th>
                  <th className="py-1.5">Референс</th>
                  <th className="py-1.5">Динамика по датам</th>
                </tr>
              </thead>
              <tbody>
                {biomarkers.map((b: any) => {
                  const dev = DEVIATION[b.status as string];
                  return (
                    <tr
                      key={b.code}
                      className={
                        dev
                          ? "lab-abnormal border-b border-rose-200 bg-rose-100 text-rose-950"
                          : "border-b border-slate-100"
                      }
                    >
                      <td
                        className={`py-1.5 pl-2 ${
                          dev ? "border-l-4 border-rose-700 font-bold" : "border-l-4 border-transparent"
                        }`}
                      >
                        {b.name}
                      </td>
                      <td className="py-1.5">
                        <span className={dev ? "font-bold text-rose-800" : ""}>
                          {b.latest_value} {b.unit}
                        </span>
                        {dev && (
                          <span className="ml-1.5 inline-block whitespace-nowrap rounded border border-rose-800 bg-white px-1.5 py-px text-[11px] font-bold text-rose-800">
                            {dev}
                          </span>
                        )}
                        {b.unverified && (
                          <span className="ml-1.5 inline-block whitespace-nowrap rounded border border-amber-700 bg-white px-1.5 py-px text-[11px] font-bold text-amber-900">
                            Не проверено
                          </span>
                        )}
                      </td>
                      <td className="py-1.5">{b.ref_range || "—"}</td>
                      <td className={`py-1.5 ${dev ? "text-rose-900" : "text-slate-600"}`}>
                        {trendText(b.trend)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {hasUnverified && (
              <p className="mt-2 text-xs font-medium text-amber-900">
                «Не проверено»: программа не уверена, что верно прочитала цифру, и пациент её ещё не подтвердил. Сверьте с
                бланком.
              </p>
            )}
            {abnormalCount > 0 && (
              <p className="mt-2 text-[11px] text-slate-500">
                Показатели вне референса выделены и стоят в начале списка: ↑ выше нормы, ↓ ниже нормы, ≠ качественное отклонение.
              </p>
            )}
          </>
        ) : (
          <p className="text-xs text-slate-500">
            Лабораторные бланки ещё не загружены.
          </p>
        )}
      </div>

      </>
      )}
      </>
      )}

      <footer className="border-t border-slate-200 pt-3 text-[11px] text-slate-500 flex items-center justify-between flex-wrap gap-2">
        <span>
          {forOther
            ? "Составлено со слов обратившегося в сервисе"
            : "Сводка сформирована автоматически из загруженных бланков пациента в сервисе"}{" "}
          <b>{APP_NAME}</b>.
        </span>
        {expiresAt && (
          <span>Доступ по ссылке истекает: {new Date(expiresAt).toLocaleString("ru-RU")}</span>
        )}
      </footer>
    </div>
  );
}
