"use client";

import React, { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import {
  AlertTriangleIcon,
  CheckCircleIcon,
  CopyIcon,
  ShieldCheckIcon,
  SparklesIcon,
  StethoscopeIcon,
} from "@/components/Icons";

interface Props {
  accountId: string;
  hasDocuments: boolean;
  onGoToDoctorView: () => void;
}

const URGENCY_META: Record<
  string,
  { label: string; bg: string; border: string; dot: string; text: string }
> = {
  routine_planned: {
    label: "Плановый визит",
    bg: "bg-emerald-50",
    border: "border-emerald-200",
    dot: "bg-emerald-500",
    text: "text-emerald-900",
  },
  soon_days: {
    label: "Визит в ближайшие дни",
    bg: "bg-amber-50",
    border: "border-amber-200",
    dot: "bg-amber-500",
    text: "text-amber-950",
  },
  urgent_24h: {
    label: "Осмотр врача в течение 24 часов",
    bg: "bg-orange-50",
    border: "border-orange-300",
    dot: "bg-orange-600",
    text: "text-orange-950",
  },
  emergency_103: {
    label: "Экстренная помощь (103 / 112)",
    bg: "bg-rose-50",
    border: "border-rose-300",
    dot: "bg-rose-600",
    text: "text-rose-950",
  },
};

export function ConsiliumView({
  accountId,
  hasDocuments,
  onGoToDoctorView,
}: Props) {
  const [complaints, setComplaints] = useState("");
  const [questions, setQuestions] = useState<string[]>([]);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [redFlag, setRedFlag] = useState<any | null>(null);
  const [result, setResult] = useState<any | null>(null);
  const [loadingStage, setLoadingStage] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState<number>(0);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!loadingStage) {
      setElapsedSec(0);
      return;
    }
    const id = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [loadingStage]);

  // Interactive checklist & feedback
  const [checkedQuestions, setCheckedQuestions] = useState<Record<number, boolean>>({});
  const [copiedQuestions, setCopiedQuestions] = useState(false);
  const [rating, setRating] = useState<number>(0);
  const [feedbackNote, setFeedbackNote] = useState("");
  const [feedbackSaved, setFeedbackSaved] = useState(false);

  async function handleStartInterview() {
    if (!complaints.trim()) return;
    setLoadingStage("Проверяем «красные флаги» и готовим уточняющие вопросы...");
    setErrorMsg(null);
    setRedFlag(null);
    setResult(null);
    setRating(0);
    setFeedbackSaved(false);
    try {
      const res = await apiFetch<{
        red_flag_triggered: boolean;
        red_flag: any;
        questions: string[];
      }>("/consilium/interview", {
        method: "POST",
        body: JSON.stringify({ account_id: accountId, complaints }),
      });
      if (res.red_flag_triggered) {
        setRedFlag(res.red_flag);
        setQuestions([]);
      } else {
        setQuestions(res.questions);
        const init: Record<string, string> = {};
        res.questions.forEach((q) => (init[q] = ""));
        setAnswers(init);
      }
    } catch (err: any) {
      setErrorMsg(`Не удалось начать разбор: ${err.message}`);
    } finally {
      setLoadingStage(null);
    }
  }

  async function handleRunConsilium() {
    setLoadingStage(
      "Анонимизируем карту → независимо опрашиваем 3 модели (GPT, Claude, Gemini) → синтезируем заключение..."
    );
    setErrorMsg(null);
    try {
      const res = await apiFetch<any>("/consilium/run", {
        method: "POST",
        body: JSON.stringify({
          account_id: accountId,
          complaints,
          clarifications: answers,
        }),
      });
      if (res.red_flag_triggered) {
        setRedFlag(res.red_flag);
        setResult(null);
      } else {
        setResult(res);
      }
    } catch (err: any) {
      setErrorMsg(`Ошибка работы ИИ-консилиума: ${err.message}`);
    } finally {
      setLoadingStage(null);
    }
  }

  async function handleCopyQuestions() {
    const qs: string[] = result?.synthesis?.questions_for_doctor || [];
    if (!qs.length) return;
    const text = "Вопросы к врачу на приёме:\n" + qs.map((q, i) => `${i + 1}. ${q}`).join("\n");
    try {
      await navigator.clipboard.writeText(text);
      setCopiedQuestions(true);
      setTimeout(() => setCopiedQuestions(false), 2200);
    } catch {
      // ignore
    }
  }

  async function handleSubmitFeedback() {
    if (!result?.session_id || rating === 0) return;
    try {
      await apiFetch(`/consilium/${result.session_id}/feedback`, {
        method: "POST",
        body: JSON.stringify({ rating, note: feedbackNote || null }),
      });
      setFeedbackSaved(true);
    } catch {
      // ignore
    }
  }

  const urgencyInfo =
    URGENCY_META[result?.synthesis?.urgency_level || "soon_days"] ||
    URGENCY_META.soon_days;

  return (
    <div className="space-y-6">
      {/* Main Input Card */}
      <section className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm">
        <div className="flex items-start gap-3">
          <div className="w-10 h-10 rounded-2xl bg-teal-50 text-teal-700 flex items-center justify-center shrink-0">
            <SparklesIcon className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-slate-900">
              ИИ-консилиум из 3 независимых моделей
            </h2>
            <p className="text-sm text-slate-600 mt-0.5 leading-relaxed">
              Опишите, что вас беспокоит. Система сначала проверит экстренные «красные флаги», затем обезличенно сопоставит жалобу с вашей медкартой и соберёт мнения трёх независимых нейросетей.
            </p>
          </div>
        </div>

        {!hasDocuments && (
          <div className="mt-4 px-3.5 py-2.5 rounded-xl bg-sky-50 border border-sky-200/80 text-xs text-sky-900">
            Совет: если загрузить хотя бы 1 бланк анализа во вкладке «Медкарта», консилиум учтёт ваши биомаркеры и лекарства — разбор будет намного точнее.
          </div>
        )}

        {/* Quick example chips */}
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() =>
              setComplaints(
                "Последние полтора месяца сильная утомляемость уже к обеду, зябкость рук, стали заметно выпадать волосы и периодически кружится голова при вставании."
              )
            }
            className="text-xs bg-slate-100 hover:bg-teal-50 hover:text-teal-900 hover:border-teal-200 text-slate-700 px-3 py-1.5 rounded-full border border-slate-200 transition"
          >
            Пример: утомляемость и выпадение волос
          </button>
          <button
            type="button"
            onClick={() =>
              setComplaints(
                "Полчаса назад появилась сильная давящая боль за грудиной, отдаёт в левую руку и челюсть, выступил холодный пот."
              )
            }
            className="text-xs bg-rose-50 hover:bg-rose-100 text-rose-800 px-3 py-1.5 rounded-full border border-rose-200 transition"
          >
            Тест «Красного флага»: боль за грудиной
          </button>
        </div>

        <textarea
          rows={3}
          value={complaints}
          onChange={(e) => setComplaints(e.target.value)}
          placeholder="Расскажите своими словами: что болит или беспокоит, как давно началось..."
          className="mt-3.5 w-full rounded-2xl border border-slate-300 px-4 py-3 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-teal-600 focus:border-transparent transition"
        />

        <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            disabled={!!loadingStage || !complaints.trim()}
            onClick={handleStartInterview}
            className="px-5 py-2.5 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 disabled:opacity-50 shadow-sm transition"
          >
            Шаг 1: Проверить и уточнить детали
          </button>
          <span className="inline-flex items-center gap-1.5 text-xs text-slate-500">
            <ShieldCheckIcon className="w-4 h-4 text-teal-600" />
            ФИО и личные данные не покидают ваш контур
          </span>
        </div>

        {/* Animated Progress Banner with Live Timer */}
        {loadingStage && (
          <div className="mt-4 p-4 rounded-2xl bg-teal-50/70 border border-teal-200 flex items-center justify-between gap-3 text-sm text-teal-950">
            <div className="flex items-center gap-3">
              <span className="w-4 h-4 rounded-full border-2 border-teal-700 border-t-transparent animate-spin shrink-0" />
              <span>{loadingStage}</span>
            </div>
            <span className="text-xs font-mono font-semibold text-teal-800 bg-white/80 px-2.5 py-1 rounded-lg border border-teal-200 shrink-0">
              {elapsedSec} сек
            </span>
          </div>
        )}

        {errorMsg && (
          <div className="mt-4 p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-sm text-rose-900">
            {errorMsg}
          </div>
        )}

        {/* Step 2: Clarifying Interview */}
        {questions.length > 0 && !redFlag && (
          <div className="mt-6 pt-6 border-t border-slate-200 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">
                Шаг 2: Короткие уточнения (как на приёме у врача)
              </h3>
              <span className="text-xs text-slate-500">Можно отвечать кратко</span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              {questions.map((q, idx) => (
                <div key={q} className="bg-slate-50/80 border border-slate-200/80 rounded-2xl p-3.5">
                  <label className="block text-xs font-semibold text-slate-700 mb-2">
                    {idx + 1}. {q}
                  </label>
                  <input
                    type="text"
                    value={answers[q] || ""}
                    onChange={(e) =>
                      setAnswers((prev) => ({ ...prev, [q]: e.target.value }))
                    }
                    placeholder="Ваш ответ..."
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
                  />
                </div>
              ))}
            </div>
            <button
              type="button"
              disabled={!!loadingStage}
              onClick={handleRunConsilium}
              className="w-full sm:w-auto px-6 py-3 rounded-xl bg-slate-900 text-white text-sm font-semibold hover:bg-slate-800 disabled:opacity-50 shadow-sm transition"
            >
              Созвать ИИ-консилиум (3 модели + Председатель)
            </button>
          </div>
        )}
      </section>

      {/* EMERGENCY RED FLAG STOP SCREEN */}
      {redFlag && (
        <section className="bg-gradient-to-br from-rose-600 to-rose-700 text-white rounded-3xl p-6 sm:p-7 shadow-lg space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="inline-flex items-center gap-2 text-xs uppercase font-bold tracking-wider bg-white/20 px-3.5 py-1.5 rounded-full">
              <AlertTriangleIcon className="w-4 h-4" />
              Экстренный сигнал («Красный флаг»)
            </div>
            <a
              href="tel:103"
              className="px-5 py-2.5 rounded-xl bg-white text-rose-700 font-bold text-sm shadow hover:bg-rose-50 transition"
            >
              Позвонить 103 (Скорая помощь)
            </a>
          </div>
          <h3 className="text-xl font-bold">{redFlag.title}</h3>
          <p className="text-sm sm:text-base leading-relaxed text-rose-50">
            {redFlag.immediate_message}
          </p>
          <div className="bg-rose-900/40 border border-white/15 rounded-2xl p-4">
            <div className="font-bold text-sm mb-2">
              Чего КАТЕГОРИЧЕСКИ НЕ делать до приезда скорой:
            </div>
            <ul className="list-disc pl-5 space-y-1.5 text-sm text-rose-50">
              {redFlag.strictly_do_not?.map((item: string) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        </section>
      )}

      {/* CONSILIUM SYNTHESIS CARD */}
      {result && !redFlag && (
        <section className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm space-y-6">
          {/* Header + Urgency Traffic Light */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-5 border-b border-slate-100">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-xl font-bold text-slate-900">
                  Итоговая картина консилиума
                </h3>
                {result.synthesis?.demo_mode && (
                  <span className="text-[11px] bg-amber-100 text-amber-900 px-2.5 py-0.5 rounded-full font-semibold">
                    Демо-режим (без ключа OpenRouter)
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500 mt-1">
                Участвовали модели: {result.models_used?.join(" • ")}
              </p>
            </div>
            <div
              className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-2xl border ${urgencyInfo.bg} ${urgencyInfo.border} ${urgencyInfo.text}`}
            >
              <span className={`w-2.5 h-2.5 rounded-full ${urgencyInfo.dot}`} />
              <span className="text-xs font-bold">{urgencyInfo.label}</span>
            </div>
          </div>

          {/* Calm Summary */}
          <div className="p-5 rounded-2xl bg-gradient-to-br from-teal-50/90 to-emerald-50/40 border border-teal-200/80">
            <div className="text-xs font-bold uppercase tracking-wider text-teal-800 mb-1.5">
              Спокойное резюме ситуации
            </div>
            <p className="text-sm sm:text-base text-slate-800 leading-relaxed">
              {result.synthesis?.calm_summary}
            </p>
          </div>

          {/* Ranked Probable Conditions (%) */}
          {result.synthesis?.differential_hypotheses?.length > 0 && (
            <div className="p-5 rounded-2xl bg-white border border-slate-200 space-y-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-sm font-bold text-slate-900">
                    Вероятные состояния (от наиболее к наименее вероятному)
                  </h4>
                  <p className="text-[11px] text-slate-500 mt-0.5">
                    Ориентировочная вероятностная оценка консилиума для обсуждения с врачом — не является официальным диагнозом
                  </p>
                </div>
              </div>
              <div className="space-y-3">
                {result.synthesis.differential_hypotheses.map(
                  (hyp: any, idx: number) => (
                    <div
                      key={idx}
                      className="p-3.5 rounded-xl bg-slate-50/80 border border-slate-200/80 space-y-2"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-teal-700 text-white text-[11px] font-bold shrink-0">
                            {idx + 1}
                          </span>
                          <span className="text-sm font-bold text-slate-900">
                            {hyp.condition}
                          </span>
                          {hyp.models_agreement && (
                            <span className="text-[11px] bg-teal-50 text-teal-800 border border-teal-200 px-2 py-0.5 rounded-full font-medium">
                              {hyp.models_agreement}
                            </span>
                          )}
                        </div>
                        <span className="text-base font-extrabold text-teal-800 shrink-0">
                          {hyp.probability_percent}%
                        </span>
                      </div>
                      <div className="h-2 w-full rounded-full bg-slate-200 overflow-hidden">
                        <div
                          className={`h-full rounded-full ${
                            idx === 0
                              ? "bg-teal-600"
                              : idx === 1
                              ? "bg-teal-500/80"
                              : "bg-slate-400"
                          }`}
                          style={{
                            width: `${Math.min(100, Math.max(4, hyp.probability_percent || 0))}%`,
                          }}
                        />
                      </div>
                      {hyp.rationale && (
                        <p className="text-xs text-slate-600 leading-relaxed">
                          {hyp.rationale}
                        </p>
                      )}
                    </div>
                  )
                )}
              </div>
            </div>
          )}

          {/* Routing & Urgency */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/80">
              <div className="text-xs font-semibold text-slate-500 uppercase">
                К какому врачу обратиться
              </div>
              <div className="mt-1.5 text-sm font-bold text-slate-900 flex items-start gap-2">
                <StethoscopeIcon className="w-5 h-5 text-teal-700 shrink-0 mt-0.5" />
                <span>{result.synthesis?.recommended_specialist}</span>
              </div>
            </div>
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/80">
              <div className="text-xs font-semibold text-slate-500 uppercase">
                Рекомендуемые сроки визита
              </div>
              <div className="mt-1.5 text-sm font-semibold text-slate-800">
                {result.synthesis?.urgency_explanation}
              </div>
            </div>
          </div>

          {/* Consensus vs Divergence */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="p-4 rounded-2xl border border-emerald-200/90 bg-emerald-50/35">
              <div className="flex items-center gap-2 text-sm font-bold text-emerald-950 mb-2.5">
                <CheckCircleIcon className="w-4 h-4 text-emerald-600" />
                В чём 3 модели сошлись
              </div>
              <ul className="space-y-1.5 text-xs sm:text-sm text-slate-800 list-disc pl-4">
                {result.synthesis?.consensus_points?.map((pt: string) => (
                  <li key={pt}>{pt}</li>
                ))}
              </ul>
            </div>
            <div className="p-4 rounded-2xl border border-amber-200/90 bg-amber-50/35">
              <div className="flex items-center gap-2 text-sm font-bold text-amber-950 mb-2.5">
                <AlertTriangleIcon className="w-4 h-4 text-amber-600" />
                Где мнения или акценты разошлись
              </div>
              <ul className="space-y-1.5 text-xs sm:text-sm text-slate-800 list-disc pl-4">
                {result.synthesis?.divergence_points?.map((pt: string) => (
                  <li key={pt}>{pt}</li>
                ))}
              </ul>
            </div>
          </div>

          {/* Strictly DO NOT DO */}
          <div className="p-4 sm:p-5 rounded-2xl border border-rose-200 bg-rose-50/60">
            <div className="text-sm font-bold text-rose-950 mb-2">
              Чего НЕ делать до очного осмотра врача:
            </div>
            <ul className="list-disc pl-5 space-y-1.5 text-xs sm:text-sm text-rose-950">
              {result.synthesis?.do_not_do?.map((pt: string) => (
                <li key={pt}>{pt}</li>
              ))}
            </ul>
          </div>

          {/* Interactive Doctor Questions Checklist */}
          <div className="p-4 sm:p-5 rounded-2xl border border-slate-200 bg-slate-50/70">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <div className="text-sm font-bold text-slate-900">
                Чек-лист вопросов для вашего очного приёма
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleCopyQuestions}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-slate-300 text-xs font-medium text-slate-700 hover:bg-slate-100"
                >
                  <CopyIcon className="w-3.5 h-3.5" />
                  {copiedQuestions ? "Скопировано!" : "Скопировать список"}
                </button>
                <button
                  type="button"
                  onClick={onGoToDoctorView}
                  className="px-3 py-1.5 rounded-lg bg-teal-700 text-white text-xs font-medium hover:bg-teal-800"
                >
                  Собрать сводку для врача →
                </button>
              </div>
            </div>
            <div className="space-y-2">
              {result.synthesis?.questions_for_doctor?.map(
                (q: string, idx: number) => (
                  <label
                    key={q}
                    className="flex items-start gap-2.5 p-2.5 rounded-xl bg-white border border-slate-200/80 cursor-pointer hover:border-teal-300 transition"
                  >
                    <input
                      type="checkbox"
                      checked={!!checkedQuestions[idx]}
                      onChange={() =>
                        setCheckedQuestions((prev) => ({
                          ...prev,
                          [idx]: !prev[idx],
                        }))
                      }
                      className="mt-0.5 rounded text-teal-700 focus:ring-teal-600"
                    />
                    <span
                      className={`text-xs sm:text-sm ${
                        checkedQuestions[idx]
                          ? "line-through text-slate-400"
                          : "text-slate-800"
                      }`}
                    >
                      {q}
                    </span>
                  </label>
                )
              )}
            </div>
          </div>

          {/* Individual Expert Opinions Accordion */}
          <details className="rounded-2xl border border-slate-200 p-4 text-xs">
            <summary className="cursor-pointer font-semibold text-slate-800 select-none">
              Раскрыть независимые ответы каждой из 3 моделей до синтеза
            </summary>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mt-4">
              {result.expert_opinions?.map((exp: any, i: number) => (
                <div
                  key={i}
                  className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1.5"
                >
                  <div className="font-bold text-slate-900">{exp.expert_slot}</div>
                  <div className="text-[11px] font-mono text-slate-500 break-all">
                    {exp.model}
                  </div>
                  <div className="text-slate-700">
                    <b>Врач:</b> {exp.recommended_specialist}
                  </div>
                  {exp.differential_hypotheses?.length > 0 && (
                    <div className="space-y-1 pt-1">
                      {exp.differential_hypotheses.map((h: any, hi: number) => (
                        <div
                          key={hi}
                          className="flex items-center justify-between gap-2 bg-white px-2 py-1 rounded border border-slate-200/80"
                        >
                          <span className="text-slate-800 font-medium">
                            {h.condition}
                          </span>
                          <span className="font-bold text-teal-800 shrink-0">
                            {h.probability_percent}%
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                  <ul className="list-disc pl-4 space-y-1 text-slate-700">
                    {exp.hypotheses?.map((h: string) => (
                      <li key={h}>{h}</li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </details>

          {/* Clinical QA User Feedback Widget */}
          <div className="pt-4 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            {feedbackSaved ? (
              <div className="text-xs font-medium text-emerald-700">
                Спасибо! Ваша оценка сохранена в журнал контроля медицинского качества.
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-slate-600 font-medium">
                  Помог ли разбор снизить тревожность и подготовиться к врачу?
                </span>
                <div className="flex items-center gap-1">
                  {[1, 2, 3, 4, 5].map((star) => (
                    <button
                      key={star}
                      type="button"
                      onClick={() => setRating(star)}
                      className={`w-7 h-7 rounded-lg text-xs font-bold transition ${
                        rating >= star
                          ? "bg-amber-400 text-slate-900"
                          : "bg-slate-100 text-slate-500 hover:bg-slate-200"
                      }`}
                    >
                      {star}
                    </button>
                  ))}
                </div>
                {rating > 0 && (
                  <>
                    <input
                      type="text"
                      value={feedbackNote}
                      onChange={(e) => setFeedbackNote(e.target.value)}
                      placeholder="Комментарий (необязательно)"
                      className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
                    />
                    <button
                      type="button"
                      onClick={handleSubmitFeedback}
                      className="px-3 py-1 rounded-lg bg-slate-900 text-white text-xs font-medium"
                    >
                      Отправить
                    </button>
                  </>
                )}
              </div>
            )}
          </div>

          <p className="text-[11px] text-slate-400 leading-relaxed">
            {result.synthesis?.disclaimer}
          </p>
        </section>
      )}
    </div>
  );
}
