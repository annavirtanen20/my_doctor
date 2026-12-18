"use client";

import React, { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { APP_NAME, apiFetch } from "@/lib/api";

// Statuses the backend treats as out of range (lab_parser.ABNORMAL_STATUSES).
// "unknown" (no reference range) is deliberately not highlighted.
const DEVIATION: Record<string, string> = {
  high: "↑ выше нормы",
  low: "↓ ниже нормы",
  critical: "‼ критично",
  abnormal: "≠ отклонение",
};

export default function DoctorViewPage() {
  const params = useParams<{ token: string }>();
  const token = params?.token;
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [localPatientName, setLocalPatientName] = useState<string>("");
  const [copiedHashLink, setCopiedHashLink] = useState<boolean>(false);

  useEffect(() => {
    if (typeof window !== "undefined" && window.location.hash) {
      const hashParams = new URLSearchParams(window.location.hash.slice(1));
      const fromHash = hashParams.get("name");
      if (fromHash) {
        setLocalPatientName(fromHash);
      }
    }
  }, []);

  useEffect(() => {
    if (!token) return;
    apiFetch<any>(`/doctor-share/${token}`)
      .then(setData)
      .catch((err) => setError(err.message));
  }, [token]);

  async function handleCopyLinkWithLocalName() {
    if (typeof window === "undefined") return;
    const baseUrl = `${window.location.origin}${window.location.pathname}`;
    const trimmed = localPatientName.trim();
    const url = trimmed
      ? `${baseUrl}#name=${encodeURIComponent(trimmed)}`
      : baseUrl;
    try {
      await navigator.clipboard.writeText(url);
      setCopiedHashLink(true);
      setTimeout(() => setCopiedHashLink(false), 2500);
    } catch {
      // ignore clipboard errors
    }
  }

  if (error) {
    return (
      <div className="max-w-2xl mx-auto p-8 mt-10 bg-white border border-rose-200 rounded-2xl text-center">
        <h1 className="text-lg font-bold text-rose-800">
          Временный доступ недоступен
        </h1>
        <p className="text-sm text-slate-600 mt-2">
          Ссылка истекла или была отозвана пациентом ({error}).
        </p>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="max-w-3xl mx-auto p-8 text-center text-sm text-slate-500">
        Загрузка клинической сводки пациента...
      </div>
    );
  }

  const pf = data.patient_facts || {};
  // Out-of-range values first (stable sort keeps the backend order inside each group).
  const rawBiomarkers: any[] = data.all_latest_biomarkers || [];
  const biomarkers = [...rawBiomarkers].sort(
    (a, b) => Number(!DEVIATION[a.status]) - Number(!DEVIATION[b.status])
  );
  const abnormalCount = biomarkers.filter((b) => DEVIATION[b.status]).length;

  return (
    <div className="max-w-4xl mx-auto p-4 sm:p-8 bg-white min-h-screen">
      <div className="flex items-start justify-between border-b border-slate-300 pb-4 mb-5">
        <div>
          <div className="text-xs uppercase tracking-wider font-semibold text-teal-800">
            {APP_NAME} • Одностраничная выписка из архива пациента (Doctor View)
          </div>
          <h1 className="text-xl font-bold text-slate-900 mt-1">
            Объективная сводка анамнеза и лабораторной динамики
          </h1>
          {localPatientName.trim() && (
            <div className="text-sm font-semibold text-slate-800 mt-1">
              Пациент: {localPatientName.trim()}
            </div>
          )}
          <p className="text-xs text-slate-500 mt-0.5">{data.legal_notice}</p>
        </div>
        <button
          type="button"
          onClick={() => window.print()}
          className="no-print px-3.5 py-2 rounded-xl bg-slate-900 text-white text-xs font-medium shrink-0"
        >
          Печать / Сохранить в PDF
        </button>
      </div>

      {/* Optional client-side-only name input (never sent to server!) */}
      <div className="no-print mb-5 p-3.5 rounded-xl bg-slate-50 border border-slate-200 flex flex-col sm:flex-row sm:items-center gap-2.5">
        <div className="flex-1">
          <label className="block text-[11px] font-medium text-slate-600 mb-1">
            Подписать ФИО для печати или онлайн-приёма (хранится только в браузере, на сервер не передаётся):
          </label>
          <input
            type="text"
            value={localPatientName}
            onChange={(e) => setLocalPatientName(e.target.value)}
            placeholder="Например: Иванова Мария Сергеевна (необязательно)"
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-teal-600"
          />
        </div>
        <button
          type="button"
          onClick={handleCopyLinkWithLocalName}
          className="sm:self-end px-3 py-1.5 rounded-lg bg-teal-700 text-white text-xs font-medium hover:bg-teal-800 shrink-0"
        >
          {copiedHashLink ? "Ссылка скопирована!" : "Скопировать ссылку с именем (#)"}
        </button>
      </div>

      {/* Patient Core Facts & Allergies */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-5">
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
            <div className="text-slate-600">Со слов пациента не отмечены</div>
          )}
        </div>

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
            <div className="text-slate-500">Не указаны</div>
          )}
        </div>
      </div>

      {/* Constant Medications */}
      <div className="mb-5 p-4 rounded-xl border border-slate-200">
        <h2 className="text-sm font-bold text-slate-900 mb-2">
          Постоянно принимаемые препараты и добавки (со слов пациента)
        </h2>
        {pf.current_medications?.length ? (
          <table className="w-full text-xs text-left">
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
        ) : (
          <p className="text-xs text-slate-500">Постоянная терапия не указана.</p>
        )}
      </div>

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
            <table className="w-full text-xs text-left">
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
                      </td>
                      <td className="py-1.5">{b.ref_range || "—"}</td>
                      <td className={`py-1.5 ${dev ? "text-rose-900" : "text-slate-600"}`}>
                        {b.trend}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {abnormalCount > 0 && (
              <p className="mt-2 text-[11px] text-slate-500">
                Показатели вне референса выделены и стоят в начале таблицы: ↑ выше нормы, ↓ ниже нормы, ≠ качественное отклонение.
              </p>
            )}
          </>
        ) : (
          <p className="text-xs text-slate-500">
            Лабораторные бланки ещё не загружены.
          </p>
        )}
      </div>

      {/* Footer Viral Hook for Doctors */}
      <footer className="border-t border-slate-200 pt-3 text-[11px] text-slate-500 flex items-center justify-between flex-wrap gap-2">
        <span>
          Сводка сформирована автоматически из загруженных бланков пациента в сервисе{" "}
          <b>{APP_NAME}</b>.
        </span>
        <span>
          Временный доступ истекает:{" "}
          {new Date(data.expires_at).toLocaleString("ru-RU")}
        </span>
      </footer>
    </div>
  );
}
