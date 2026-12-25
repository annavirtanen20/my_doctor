"use client";

import React, { useEffect, useRef, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import {
  ChevronLeftIcon,
  CopyIcon,
  FileMedicalIcon,
  PhoneIcon,
  ShieldCheckIcon,
} from "@/components/Icons";
import type { RedFlagInfo } from "@/components/EmergencyScreen";
import { AttachmentBar, useComplaintAttachments } from "@/components/AttachmentPicker";
import { AnswerField } from "@/components/AnswerField";
import { VoiceInputButton } from "@/components/VoiceInput";
import { ConsiliumHistory, formatHistoryDate, type HistoryItem } from "@/components/ConsiliumHistory";
import { clearDraft, draftHasContent, loadDraft, saveDraft, type ConsultDraft } from "@/lib/consultDraft";

/** Разбор на экране результата: для плашки «Вернуться к разбору» и жалобы на листе врача. */
export interface CurrentConsult {
  sessionId: string;
  subject: "self" | "other";
  complaints: string;
  createdAt: string | null;
}

interface Props {
  accountId: string;
  hasDocuments: boolean;
  onGoToDoctorView: () => void;
  onGoToRecords: () => void;
  onRedFlag: (rf: RedFlagInfo) => void;
  onSos: () => void;
  /** Сообщает странице, какой разбор сейчас на экране (или что его нет) */
  onCurrentResultChange?: (c: CurrentConsult | null) => void;
  /** Подсказка «Установите приложение»: последней на первом экране, ниже блока про 103 */
  installCard?: React.ReactNode;
}

type Stage = "input" | "interview" | "review" | "loading" | "result";
type Subject = "self" | "other";

const SYMPTOM_CHIPS = [
  "Болит голова",
  "Температура",
  "Боль в животе",
  "Слабость, быстро устаю",
  "Кашель",
  "Тошнота",
  "Головокружение",
  "Боль в спине",
];

const QUICK_ANSWERS = ["Да", "Нет", "Не знаю"];

// Кнопки «Да / Нет» показываем только для вопросов, на которые так можно ответить
function isYesNoQuestion(q: string): boolean {
  const t = q.trim().toLowerCase();
  if (/^(как|когда|сколько|где|какой|какая|какие|каким|что|чем|почему|насколько|опишите)(\s|,|$)/.test(t)) return false;
  return /\sли\s/.test(` ${t} `) || /^(есть|был|была|были|было|бывает|принимал|повышал|появил|отмечаете|замечали)/.test(t);
}

const URGENCY_META: Record<
  string,
  { tag: string; title: string; box: string; dot: string; titleColor: string; textColor: string }
> = {
  routine_planned: {
    tag: "Срочность: низкая",
    title: "Можно записаться к врачу в обычном порядке",
    box: "bg-emerald-50 border-emerald-400",
    dot: "bg-emerald-600",
    titleColor: "text-emerald-950",
    textColor: "text-emerald-900",
  },
  soon_days: {
    tag: "Срочность: средняя",
    title: "Покажитесь врачу в ближайшие дни",
    box: "bg-amber-50 border-amber-400",
    dot: "bg-amber-600",
    titleColor: "text-amber-950",
    textColor: "text-amber-900",
  },
  // Модели не дали допустимой срочности: не выдаём это за «плановую»
  undetermined: {
    tag: "Срочность не определена",
    title: "Срочность определить не удалось",
    box: "bg-slate-50 border-slate-400",
    dot: "bg-slate-500",
    titleColor: "text-slate-950",
    textColor: "text-slate-800",
  },
  urgent_24h: {
    tag: "Срочность: высокая",
    title: "Нужен осмотр врача в течение 24 часов",
    box: "bg-orange-50 border-orange-500",
    dot: "bg-orange-600",
    titleColor: "text-orange-950",
    textColor: "text-orange-900",
  },
  emergency_103: {
    tag: "Срочность: экстренная",
    title: "Вызовите скорую: 103 или 112",
    box: "bg-red-50 border-red-500",
    dot: "bg-red-600",
    titleColor: "text-red-900",
    textColor: "text-red-900",
  },
};

// Этапы ожидания зависят от того, для кого разбор: для другого медкарта владельца не используется.
const LOADING_STEPS: Record<Subject, string[]> = {
  self: [
    "Проверяем опасные признаки",
    "Учитываем вашу медкарту и анализы",
    "Три независимых ИИ-эксперта разбирают случай",
    "Сводим мнения в один понятный ответ",
  ],
  other: [
    "Проверяем опасные признаки",
    "Изучаем указанные симптомы",
    "Три независимых ИИ-эксперта разбирают случай",
    "Готовим ответ",
  ],
};

/** Одна и та же пометка в опросе, ожидании и результате разбора для другого человека. */
function OtherPersonBadge() {
  return (
    <div className="self-start inline-flex items-center gap-2 rounded-full bg-amber-50 border border-amber-300 px-3.5 py-1.5 text-sm font-semibold text-amber-900">
      <span aria-hidden="true" className="w-2 h-2 shrink-0 rounded-full bg-amber-500" />
      Разбор для другого человека · ваша медкарта не используется
    </div>
  );
}

export function ConsiliumView({
  accountId,
  hasDocuments,
  onGoToDoctorView,
  onGoToRecords,
  onRedFlag,
  onSos,
  onCurrentResultChange,
  installCard,
}: Props) {
  const [stage, setStage] = useState<Stage>("input");
  const [complaints, setComplaints] = useState("");
  const [questions, setQuestions] = useState<string[]>([]);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [qIndex, setQIndex] = useState(0);
  // Вопрос открыт кнопкой «Изменить» с экрана «Ваши ответы»: после ответа возвращаемся туда
  const [editingAnswer, setEditingAnswer] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [result, setResult] = useState<any | null>(null);
  const [busy, setBusy] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [checkedQuestions, setCheckedQuestions] = useState<Record<number, boolean>>({});
  const [copiedQuestions, setCopiedQuestions] = useState(false);
  const [copiedResult, setCopiedResult] = useState(false);
  const [rating, setRating] = useState(0);
  const [feedbackNote, setFeedbackNote] = useState("");
  const [feedbackSaved, setFeedbackSaved] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [subject, setSubject] = useState<Subject>("self");
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [openingId, setOpeningId] = useState<string | null>(null);
  const [viewingPast, setViewingPast] = useState(false);
  const [outcomeSaved, setOutcomeSaved] = useState<string | null>(null);
  const [outcomeDraft, setOutcomeDraft] = useState("");
  const [outcomeEditing, setOutcomeEditing] = useState(false);
  const [outcomeBusy, setOutcomeBusy] = useState(false);
  const [outcomeMsg, setOutcomeMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const att = useComplaintAttachments();
  // Черновик из sessionStorage (после перезагрузки): спрашиваем «Продолжить / Начать заново»
  const [pendingDraft, setPendingDraft] = useState<ConsultDraft | null>(null);
  const [draftReady, setDraftReady] = useState(false);
  const draftAccountRef = useRef<string>("");
  // Ответ сервера, начатый до входа или выхода, не должен попасть на экран другого аккаунта
  const accountRef = useRef(accountId);
  accountRef.current = accountId;
  const topRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (stage !== "loading") {
      setElapsedSec(0);
      return;
    }
    const id = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [stage]);

  // При смене шага возвращаемся к началу и переводим фокус на заголовок (для экранного диктора)
  useEffect(() => {
    topRef.current?.scrollIntoView({ block: "start" });
    headingRef.current?.focus();
  }, [stage, qIndex]);

  async function loadHistory() {
    try {
      const items = await apiFetch<HistoryItem[]>("/consilium/history");
      if (accountRef.current === accountId) setHistory(items);
    } catch {
      // список прошлых разборов не мешает новому разбору
    }
  }

  useEffect(() => {
    if (accountId) void loadHistory();
  }, [accountId]);

  // Восстановление черновика. При смене аккаунта (выход, вход другим) прежнее обращение убираем.
  useEffect(() => {
    if (!accountId) return;
    const prev = draftAccountRef.current;
    draftAccountRef.current = accountId;
    if (prev && prev !== accountId) {
      resetAll();
      setHistory([]);
      clearDraft();
      setPendingDraft(null);
      setDraftReady(true);
      return;
    }
    if (prev) return;
    const d = loadDraft(accountId);
    if (draftHasContent(d)) {
      if (d!.stage === "result" && d!.sessionId) {
        // Возврат с листа для врача: сразу показываем тот же разбор
        apiFetch<any>(`/consilium/history/${d!.sessionId}`)
          .then((res) => {
            if (accountRef.current !== accountId) return;
            setSubject(d!.subject);
            setComplaints(d!.complaints);
            setQuestions(d!.questions);
            setAnswers(d!.answers);
            att.restore(d!.attachments);
            showResult(res, d!.viewingPast);
          })
          .catch(() => clearDraft())
          .finally(() => setDraftReady(true));
        return;
      }
      setPendingDraft(d);
    }
    setDraftReady(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountId]);

  function continueDraft() {
    const d = pendingDraft;
    if (!d) return;
    setPendingDraft(null);
    setComplaints(d.complaints);
    setSubject(d.subject);
    setQuestions(d.questions);
    setAnswers(d.answers);
    setQIndex(Math.min(d.qIndex, Math.max(0, d.questions.length - 1)));
    att.restore(d.attachments);
    setStage((d.stage === "interview" || d.stage === "review") && d.questions.length ? d.stage : "input");
  }

  function discardDraft() {
    setPendingDraft(null);
    clearDraft();
  }

  // Сохранение черновика при каждом изменении (пока висит вопрос о старом черновике, его не затираем)
  useEffect(() => {
    if (!draftReady || !accountId || pendingDraft) return;
    const draft: ConsultDraft = {
      v: 1,
      accountId,
      savedAt: Date.now(),
      complaints,
      subject,
      stage: stage === "loading" ? (questions.length ? "review" : "input") : stage,
      questions,
      answers,
      qIndex: stage === "loading" ? Math.max(0, questions.length - 1) : qIndex,
      sessionId: stage === "result" ? result?.session_id || null : null,
      viewingPast,
      attachments: att.readyItems,
    };
    if (draftHasContent(draft)) saveDraft(draft);
    else clearDraft();
    // att.items — состояние хука, att.readyItems выводится из него
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftReady, accountId, pendingDraft, complaints, subject, stage, questions, answers, qIndex, result, viewingPast, att.items]);

  // Странице нужен текущий разбор: плашка «Вернуться к разбору» и жалоба на листе врача
  useEffect(() => {
    if (!onCurrentResultChange) return;
    if (stage === "result" && result?.session_id) {
      onCurrentResultChange({
        sessionId: result.session_id,
        subject: result.subject === "other" ? "other" : "self",
        complaints: result.complaints || complaints,
        createdAt: result.created_at || null,
      });
    } else {
      onCurrentResultChange(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage, result]);

  // Общая подготовка экрана результата: новый разбор или открытый из «Моих разборов»
  function showResult(res: any, past: boolean) {
    setResult(res);
    setViewingPast(past);
    setCheckedQuestions({});
    setRating(res.user_rating || 0);
    setFeedbackNote("");
    setFeedbackSaved(!!res.user_rating);
    setOutcomeSaved(res.outcome_note || null);
    setOutcomeDraft("");
    setOutcomeEditing(false);
    setOutcomeMsg(null);
    setStage("result");
  }

  async function openPast(id: string) {
    setOpeningId(id);
    setErrorMsg(null);
    try {
      const res = await apiFetch<any>(`/consilium/history/${id}`);
      if (accountRef.current === accountId) showResult(res, true);
    } catch {
      setErrorMsg("Не получилось открыть разбор. Попробуйте ещё раз.");
    } finally {
      setOpeningId(null);
    }
  }

  async function deletePast(id: string) {
    try {
      await apiFetch(`/consilium/history/${id}`, { method: "DELETE" });
      setHistory((prev) => prev.filter((h) => h.session_id !== id));
    } catch {
      setErrorMsg("Не получилось удалить разбор. Попробуйте ещё раз.");
    }
  }

  async function saveOutcome(note: string) {
    if (!result?.session_id) return;
    setOutcomeBusy(true);
    setOutcomeMsg(null);
    try {
      const res = await apiFetch<{ outcome_note: string | null; redacted_count: number }>(
        `/consilium/history/${result.session_id}/outcome`,
        { method: "PUT", body: JSON.stringify({ note }) }
      );
      setOutcomeSaved(res.outcome_note);
      setResult((prev: any) => (prev ? { ...prev, outcome_note: res.outcome_note } : prev));
      setOutcomeEditing(false);
      setOutcomeMsg({
        type: "ok",
        text: !res.outcome_note
          ? "Запись удалена."
          : res.redacted_count > 0
            ? "Сохранено. Имена, телефоны и другие личные данные мы скрыли."
            : "Сохранено.",
      });
      void loadHistory();
    } catch (err) {
      setOutcomeMsg({ type: "err", text: apiErrorMessage(err, "Не получилось сохранить. Попробуйте ещё раз.") });
    } finally {
      setOutcomeBusy(false);
    }
  }

  function addChip(label: string) {
    setComplaints((prev) => (prev.trim() ? `${prev.trim()}, ${label.toLowerCase()}` : label));
  }

  async function handleStart() {
    if (!complaints.trim()) return;
    setBusy(true);
    setErrorMsg(null);
    setResult(null);
    try {
      const res = await apiFetch<{
        red_flag_triggered: boolean;
        red_flag: RedFlagInfo | null;
        questions: string[];
      }>("/consilium/interview", {
        method: "POST",
        body: JSON.stringify({ account_id: accountId, complaints, attachments: att.ready, subject }),
      });
      if (accountRef.current !== accountId) return;
      if (res.red_flag_triggered && res.red_flag) {
        onRedFlag(res.red_flag);
        return;
      }
      const init: Record<string, string> = {};
      res.questions.forEach((q) => (init[q] = ""));
      setQuestions(res.questions);
      setAnswers(init);
      setQIndex(0);
      setEditingAnswer(false);
      if (res.questions.length === 0) {
        await runConsilium(init);
      } else {
        setStage("interview");
      }
    } catch {
      if (accountRef.current !== accountId) return;
      setErrorMsg("Не получилось связаться с сервером. Проверьте интернет и попробуйте ещё раз.");
    } finally {
      setBusy(false);
    }
  }

  async function runConsilium(finalAnswers: Record<string, string>) {
    setStage("loading");
    setErrorMsg(null);
    try {
      const res = await apiFetch<any>("/consilium/run", {
        method: "POST",
        body: JSON.stringify({
          account_id: accountId,
          complaints,
          clarifications: finalAnswers,
          attachments: att.ready,
          subject,
        }),
      });
      if (accountRef.current !== accountId) return;
      if (res.red_flag_triggered) {
        onRedFlag(res.red_flag || {});
        setStage(Object.keys(finalAnswers).length ? "review" : "input");
        return;
      }
      showResult(res, false);
      void loadHistory();
    } catch {
      if (accountRef.current !== accountId) return;
      setErrorMsg("Разбор не удался. Попробуйте ещё раз через минуту.");
      setStage(Object.keys(finalAnswers).length ? "review" : "input");
    }
  }

  function goNext(answerValue?: string) {
    const q = questions[qIndex];
    const next = { ...answers, [q]: answerValue ?? answers[q] ?? "" };
    setAnswers(next);
    if (!editingAnswer && qIndex + 1 < questions.length) {
      setQIndex(qIndex + 1);
    } else {
      openReview();
    }
  }

  function openReview() {
    setEditingAnswer(false);
    setErrorMsg(null);
    setStage("review");
  }

  function editAnswer(index: number) {
    setQIndex(index);
    setEditingAnswer(true);
    setErrorMsg(null);
    setStage("interview");
  }

  function goBack() {
    if (stage === "interview" && editingAnswer) openReview();
    else if (stage === "interview" && qIndex > 0) setQIndex(qIndex - 1);
    else setStage("input");
  }

  function resetAll() {
    setStage("input");
    setComplaints("");
    att.clear();
    setQuestions([]);
    setAnswers({});
    setQIndex(0);
    setEditingAnswer(false);
    setResult(null);
    setViewingPast(false);
    setSubject("self");
    setErrorMsg(null);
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
      // буфер обмена может быть недоступен
    }
  }

  /** Текст разбора для передачи (режим «для другого»: лист владельца сюда не подходит). */
  async function handleCopyResult() {
    const sy = result?.synthesis || {};
    const meta = URGENCY_META[sy.urgency_level] || URGENCY_META.undetermined;
    const top = (sy.differential_hypotheses || [])[0];
    const lines: string[] = [];
    if (result?.complaints || complaints) lines.push(`Жалобы: ${result?.complaints || complaints}`);
    lines.push(`Срочность: ${meta.title}`);
    if (sy.urgency_explanation) lines.push(sy.urgency_explanation);
    if (sy.recommended_specialist) lines.push(`К кому идти: ${sy.recommended_specialist}`);
    if (top) lines.push(`Вероятный диагноз: ${top.condition}${top.probability_percent != null ? ` (${top.probability_percent}%)` : ""}`);
    const list = (title: string, items: string[] | undefined) => {
      if (items?.length) lines.push("", title, ...items.map((x) => `• ${x}`));
    };
    list("Звоните 103, если:", sy.call_emergency_if);
    list("Чем помочь себе сейчас:", sy.self_care_now);
    list("Чего не делать:", sy.do_not_do);
    list("Вопросы врачу:", sy.questions_for_doctor);
    lines.push("", "Разбор ИИ, не диагноз и не назначение лечения. Решение принимает врач.");
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopiedResult(true);
      setTimeout(() => setCopiedResult(false), 2200);
    } catch {
      // буфер обмена может быть недоступен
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
      // не мешаем пользователю, если отзыв не ушёл
    }
  }

  const errorBox = errorMsg && (
    <div role="alert" className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-base text-rose-900">
      {errorMsg}
    </div>
  );

  // ---------- ШАГ 1. Что вас беспокоит ----------
  if (stage === "input") {
    return (
      <div ref={topRef} className="grid gap-6 lg:grid-cols-3 lg:items-start scroll-mt-24">
        <section className="lg:col-span-2 bg-white rounded-3xl border border-slate-200 p-5 sm:p-8 lg:p-10 flex flex-col gap-5">
          <div className="space-y-2">
            <h1
              ref={headingRef}
              tabIndex={-1}
              className="text-3xl sm:text-4xl font-bold text-slate-900 focus:outline-none"
            >
              Что вас беспокоит?
            </h1>
            <p className="text-base sm:text-lg text-slate-600 leading-relaxed">
              Опишите своими словами. Подскажем, насколько это срочно, что делать сейчас и к какому врачу идти.
            </p>
          </div>
          {pendingDraft && (
            <div role="status" className="rounded-2xl border-2 border-teal-200 bg-teal-50 p-4 flex flex-col gap-3">
              <div>
                <p className="text-base font-bold text-slate-900">
                  У вас есть незаконченное обращение
                  {pendingDraft.subject === "other" ? " (для другого человека)" : ""}
                </p>
                {pendingDraft.complaints.trim() && (
                  <p className="text-sm text-slate-700 mt-1 line-clamp-2 break-words">«{pendingDraft.complaints.trim()}»</p>
                )}
                {pendingDraft.stage === "interview" && pendingDraft.questions.length > 0 && (
                  <p className="text-sm text-slate-600 mt-0.5">
                    Остановились на вопросе {Math.min(pendingDraft.qIndex + 1, pendingDraft.questions.length)} из{" "}
                    {pendingDraft.questions.length}
                  </p>
                )}
                {pendingDraft.stage === "review" && (
                  <p className="text-sm text-slate-600 mt-0.5">Вы ответили на вопросы, осталось проверить ответы</p>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={continueDraft}
                  className="min-h-[44px] px-5 rounded-xl bg-teal-700 text-white text-base font-semibold hover:bg-teal-800"
                >
                  Продолжить
                </button>
                <button
                  type="button"
                  onClick={discardDraft}
                  className="min-h-[44px] px-5 rounded-xl border border-slate-300 bg-white text-base font-semibold text-slate-800 hover:bg-slate-50"
                >
                  Начать заново
                </button>
              </div>
            </div>
          )}
          <label htmlFor="complaints" className="sr-only">
            Опишите симптомы
          </label>
          <div
            onDragOver={(e) => {
              if (!e.dataTransfer.types.includes("Files")) return;
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              if (!e.dataTransfer.files.length) return;
              e.preventDefault();
              setDragOver(false);
              void att.addFiles(e.dataTransfer.files);
            }}
            className={`w-full rounded-2xl border-2 bg-white transition focus-within:border-teal-600 focus-within:ring-2 focus-within:ring-teal-600/30 ${
              dragOver ? "border-teal-600 bg-teal-50/40" : "border-slate-300"
            }`}
          >
            <textarea
              id="complaints"
              rows={4}
              value={complaints}
              onChange={(e) => setComplaints(e.target.value)}
              onPaste={(e) => {
                // Скриншот из буфера обмена (на компьютере): прикладываем как фото
                const files = Array.from(e.clipboardData.files || []);
                if (files.length) {
                  e.preventDefault();
                  void att.addFiles(files);
                }
              }}
              placeholder="Например: со вчерашнего вечера болит голова, давит на виски…"
              className="block w-full resize-none rounded-2xl bg-transparent px-4 pt-3.5 pb-2 text-lg text-slate-900 placeholder:text-slate-500 focus:outline-none"
            />
            <AttachmentBar
              att={att}
              disabled={busy}
              trailing={
                <VoiceInputButton
                  disabled={busy}
                  onError={att.setError}
                  onText={(text) => setComplaints((prev) => (prev.trim() ? `${prev.trimEnd()} ${text}` : text))}
                />
              }
            />
          </div>
          {att.error && (
            <p role="alert" className="-mt-2 text-base text-rose-700">
              {att.error}
            </p>
          )}
          <div className="flex flex-wrap gap-2" aria-label="Частые жалобы">
            {SYMPTOM_CHIPS.map((chip) => (
              <button
                key={chip}
                type="button"
                onClick={() => addChip(chip)}
                className="min-h-[44px] px-4 rounded-full border border-slate-300 bg-white text-base text-slate-800 hover:border-teal-600 hover:bg-teal-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-600"
              >
                {chip}
              </button>
            ))}
          </div>
          <fieldset className="flex flex-col gap-2">
            <legend className="text-base font-semibold text-slate-800 mb-2">Для кого разбор?</legend>
            <div className="grid grid-cols-2 w-full sm:w-auto sm:self-start rounded-2xl bg-slate-100 p-1" role="radiogroup" aria-label="Для кого разбор">
              {(
                [
                  ["self", "Для меня"],
                  ["other", "Для другого"],
                ] as [Subject, string][]
              ).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={subject === value}
                  onClick={() => setSubject(value)}
                  className={`min-h-[44px] px-4 rounded-xl text-base font-semibold whitespace-nowrap transition focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-600 ${
                    subject === value ? "bg-white text-teal-800 shadow-sm" : "text-slate-700 hover:text-slate-900"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <p className="text-sm text-slate-600">
              {subject === "self"
                ? "Учтём ваши анализы и профиль. Разбор сохранится в «Мои разборы»."
                : "Ваши анализы и профиль не учитываем. Разбор будет в «Мои разборы» с пометкой «для другого», в вашу медкарту он не попадёт."}
            </p>
          </fieldset>
          {errorBox}
          <div className="flex flex-col sm:flex-row sm:items-center gap-4">
            <button
              type="button"
              disabled={busy || att.busy || !complaints.trim()}
              onClick={handleStart}
              className="min-h-[56px] px-8 rounded-2xl bg-teal-700 text-white text-lg font-bold hover:bg-teal-800 disabled:opacity-50 focus:outline-none focus-visible:ring-4 focus-visible:ring-teal-300"
            >
              {busy ? "Проверяем…" : att.busy ? "Готовим вложения…" : "Проверить симптомы"}
            </button>
            <span className="inline-flex items-center gap-2 text-sm text-slate-600">
              <ShieldCheckIcon className="w-5 h-5 text-teal-700" />
              Без ФИО и паспорта. Данные обезличены.
            </span>
          </div>
        </section>

        <aside className="flex flex-col gap-4">
          <div className="hidden lg:flex bg-white rounded-3xl border border-slate-200 p-6 flex-col gap-3">
            <h2 className="text-lg font-bold text-slate-900">Как это работает</h2>
            <p className="text-base text-slate-700">
              <b>1.</b> Опишите, что беспокоит, и ответьте на несколько коротких вопросов.
            </p>
            <p className="text-base text-slate-700">
              <b>2.</b> Узнайте, насколько срочно, вероятную причину и что можно сделать сейчас.
            </p>
            <p className="text-base text-slate-700">
              <b>3.</b> Покажите врачу готовый лист: жалобы, лекарства, анализы.
            </p>
          </div>
          {!hasDocuments && subject === "self" && (
            <button
              type="button"
              onClick={onGoToRecords}
              className="text-left rounded-3xl bg-teal-50 border border-teal-100 px-5 py-4 flex items-center justify-between gap-3 hover:bg-teal-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-600"
            >
              <span>
                <span className="block text-base font-bold text-slate-900">Есть свежие анализы?</span>
                <span className="block text-sm text-slate-700">Добавьте их, и разбор будет точнее</span>
              </span>
              <span aria-hidden="true" className="text-2xl text-teal-700">›</span>
            </button>
          )}
          <div className="rounded-3xl border-2 border-red-200 bg-white px-5 py-4">
            <p className="text-base font-bold text-red-700">Боль в груди, онемение, трудно дышать?</p>
            <button
              type="button"
              onClick={onSos}
              className="mt-1 min-h-[44px] text-base font-bold text-red-700 underline underline-offset-4"
            >
              Не ждите разбора, звоните 103
            </button>
          </div>
          {installCard}
        </aside>

        {history.length > 0 && (
          <div className="lg:col-span-2">
            <ConsiliumHistory items={history} openingId={openingId} onOpen={openPast} onDelete={deletePast} />
          </div>
        )}
      </div>
    );
  }

  // ---------- ШАГ 2. Уточняющие вопросы по одному ----------
  if (stage === "interview") {
    const q = questions[qIndex];
    const quick = isYesNoQuestion(q) ? QUICK_ANSWERS : ["Не знаю"];
    const progress = Math.round(((qIndex + 1) / Math.max(1, questions.length)) * 100);
    return (
      <div ref={topRef} className="max-w-2xl mx-auto scroll-mt-24">
        <section className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-8 flex flex-col gap-5">
          <div className="flex items-center justify-between gap-3">
            <button
              type="button"
              onClick={goBack}
              className="min-h-[44px] -ml-2 px-2 inline-flex items-center gap-1 text-base font-semibold text-teal-700 hover:text-teal-900"
            >
              <ChevronLeftIcon className="w-5 h-5" />
              {editingAnswer ? "К ответам" : "Назад"}
            </button>
            <span className="text-sm font-semibold text-slate-600">
              Вопрос {qIndex + 1} из {questions.length}
            </span>
          </div>
          {subject === "other" && <OtherPersonBadge />}
          <div
            className="h-2 rounded-full bg-slate-200 overflow-hidden"
            role="progressbar"
            aria-valuenow={progress}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Прогресс опроса"
          >
            <div className="h-full bg-teal-700 rounded-full transition-all" style={{ width: `${progress}%` }} />
          </div>
          <h1
            ref={headingRef}
            tabIndex={-1}
            className="text-2xl sm:text-3xl font-bold leading-snug text-slate-900 focus:outline-none"
          >
            {q}
          </h1>
          <div className={`grid gap-3 ${quick.length === 3 ? "grid-cols-3" : "grid-cols-1 sm:max-w-[200px]"}`}>
            {quick.map((a) => (
              <button
                key={a}
                type="button"
                disabled={voiceBusy}
                onClick={() => goNext(a)}
                className={`min-h-[56px] rounded-2xl border-2 text-lg font-semibold disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-600 ${
                  answers[q] === a
                    ? "border-teal-700 bg-teal-50 text-teal-900"
                    : "border-slate-300 bg-white text-slate-900 hover:border-teal-600"
                }`}
              >
                {a}
              </button>
            ))}
          </div>
          <div>
            <label htmlFor="answer" className="block text-sm font-semibold text-slate-700 mb-1.5">
              {quick.length === 3 ? "Или ответьте своими словами" : "Ваш ответ"}
            </label>
            {/* key: у каждого вопроса своё поле, незаконченная запись не попадёт в чужой ответ */}
            <AnswerField
              key={qIndex}
              id="answer"
              value={answers[q] || ""}
              onChange={(text) => setAnswers((prev) => ({ ...prev, [q]: text }))}
              onAppend={(text) =>
                setAnswers((prev) => ({ ...prev, [q]: prev[q]?.trim() ? `${prev[q].trimEnd()} ${text}` : text }))
              }
              onVoiceBusyChange={setVoiceBusy}
              placeholder="Например: со вчерашнего вечера"
            />
          </div>
          {errorBox}
          <div className="flex flex-col sm:flex-row gap-3">
            <button
              type="button"
              disabled={voiceBusy}
              onClick={() => goNext()}
              className="min-h-[56px] px-8 rounded-2xl bg-teal-700 text-white text-lg font-bold hover:bg-teal-800 disabled:opacity-50 focus:outline-none focus-visible:ring-4 focus-visible:ring-teal-300"
            >
              {editingAnswer ? "Сохранить ответ" : qIndex + 1 < questions.length ? "Далее" : "Проверить ответы"}
            </button>
            <button
              type="button"
              disabled={voiceBusy}
              onClick={() => goNext("")}
              className="min-h-[48px] px-5 rounded-2xl text-base font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"
            >
              {editingAnswer ? "Оставить без ответа" : "Пропустить вопрос"}
            </button>
          </div>
          <button
            type="button"
            onClick={onSos}
            className="self-start min-h-[44px] text-base font-semibold text-red-700 underline underline-offset-4"
          >
            Стало резко хуже? Позвонить 103
          </button>
        </section>
      </div>
    );
  }

  // ---------- ШАГ 3. Проверка ответов перед разбором ----------
  if (stage === "review") {
    return (
      <div ref={topRef} className="max-w-2xl mx-auto scroll-mt-24">
        <section className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-8 flex flex-col gap-5">
          <button
            type="button"
            onClick={() => {
              setQIndex(questions.length - 1);
              setErrorMsg(null);
              setStage("interview");
            }}
            className="self-start min-h-[44px] -ml-2 px-2 inline-flex items-center gap-1 text-base font-semibold text-teal-700 hover:text-teal-900"
          >
            <ChevronLeftIcon className="w-5 h-5" />
            Назад
          </button>
          {subject === "other" && <OtherPersonBadge />}
          <div className="space-y-2">
            <h1
              ref={headingRef}
              tabIndex={-1}
              className="text-2xl sm:text-3xl font-bold leading-snug text-slate-900 focus:outline-none"
            >
              Ваши ответы
            </h1>
            <p className="text-base text-slate-600">Проверьте, всё ли верно. Любой ответ можно изменить.</p>
          </div>
          <ol className="divide-y divide-slate-200 border-y border-slate-200">
            {questions.map((question, i) => {
              const answer = (answers[question] || "").trim();
              return (
                <li key={i} className="py-4 flex flex-col gap-1.5">
                  <p className="text-base font-semibold text-slate-700">{question}</p>
                  {answer ? (
                    <p className="text-lg text-slate-900 whitespace-pre-line break-words">{answer}</p>
                  ) : (
                    <p className="text-lg text-slate-500">Без ответа</p>
                  )}
                  <button
                    type="button"
                    onClick={() => editAnswer(i)}
                    aria-label={`${answer ? "Изменить ответ" : "Ответить"}: ${question}`}
                    className="self-start min-h-[44px] -ml-2 px-2 rounded-xl text-base font-semibold text-teal-700 hover:text-teal-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-600"
                  >
                    {answer ? "Изменить" : "Ответить"}
                  </button>
                </li>
              );
            })}
          </ol>
          {errorBox}
          <button
            type="button"
            onClick={() => void runConsilium(answers)}
            className="sm:self-start min-h-[56px] px-8 rounded-2xl bg-teal-700 text-white text-lg font-bold hover:bg-teal-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-teal-300"
          >
            Получить разбор
          </button>
          <button
            type="button"
            onClick={onSos}
            className="self-start min-h-[44px] text-base font-semibold text-red-700 underline underline-offset-4"
          >
            Стало резко хуже? Позвонить 103
          </button>
        </section>
      </div>
    );
  }

  // ---------- Ожидание разбора ----------
  if (stage === "loading") {
    const steps = LOADING_STEPS[subject];
    const activeStep = Math.min(steps.length - 1, Math.floor(elapsedSec / 6));
    return (
      <div ref={topRef} className="max-w-2xl mx-auto scroll-mt-24">
        <section
          className="bg-white rounded-3xl border border-slate-200 p-6 sm:p-8 flex flex-col gap-5"
          aria-live="polite"
          aria-busy="true"
        >
          <h1 ref={headingRef} tabIndex={-1} className="text-2xl font-bold text-slate-900 focus:outline-none">
            {subject === "other" ? "Разбираем ситуацию" : "Разбираем вашу ситуацию"}
          </h1>
          {subject === "other" && <OtherPersonBadge />}
          <p className="text-base text-slate-600">Обычно это занимает 20–40 секунд. Прошло {elapsedSec} сек.</p>
          <ol className="space-y-3">
            {steps.map((step, i) => (
              <li key={step} className="flex items-center gap-3 text-base">
                {i < activeStep ? (
                  <span className="w-6 h-6 shrink-0 rounded-full bg-teal-700 text-white text-sm flex items-center justify-center" aria-hidden="true">
                    ✓
                  </span>
                ) : i === activeStep ? (
                  <span className="w-6 h-6 shrink-0 rounded-full border-[3px] border-teal-700 border-t-transparent animate-spin" aria-hidden="true" />
                ) : (
                  <span className="w-6 h-6 shrink-0 rounded-full border-2 border-slate-300" aria-hidden="true" />
                )}
                <span className={i <= activeStep ? "text-slate-900 font-medium" : "text-slate-500"}>{step}</span>
              </li>
            ))}
          </ol>
          <p className="text-sm text-slate-600">
            Если за это время стало резко хуже, не ждите:{" "}
            <button type="button" onClick={onSos} className="font-semibold text-red-700 underline">
              позвоните 103
            </button>
            .
          </p>
        </section>
      </div>
    );
  }

  // ---------- ШАГ 3. Результат ----------
  const synth = result?.synthesis || {};
  const urgency = URGENCY_META[synth.urgency_level] || URGENCY_META.undetermined;
  const isEmergency = synth.urgency_level === "emergency_103";
  const hyps: any[] = synth.differential_hypotheses || [];
  const top = hyps[0];
  const others = hyps.slice(1, 4);
  const selfCare: string[] = synth.self_care_now || [];
  const doNot: string[] = synth.do_not_do || [];
  const callIf: string[] = synth.call_emergency_if || [];
  const doctorQuestions: string[] = synth.questions_for_doctor || [];
  // Старые разборы без пометки считаем разборами «для себя»
  const resultForOther = (result?.subject ?? (viewingPast ? null : subject)) === "other";

  return (
    <div ref={topRef} className="flex flex-col gap-5 scroll-mt-24">
      {viewingPast && (
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 rounded-2xl bg-slate-100 px-4 py-3">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-slate-700">
              Разбор от {formatHistoryDate(result?.created_at)}
            </p>
            {result?.complaints && <p className="text-base text-slate-900 break-words line-clamp-2">{result.complaints}</p>}
          </div>
          <button
            type="button"
            onClick={resetAll}
            className="shrink-0 self-start sm:self-center min-h-[44px] inline-flex items-center gap-1 text-base font-semibold text-teal-700 hover:text-teal-900"
          >
            <ChevronLeftIcon className="w-5 h-5" />
            К моим разборам
          </button>
        </div>
      )}
      {resultForOther && <OtherPersonBadge />}
      <section className={`rounded-3xl border-2 p-5 sm:p-7 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4 ${urgency.box}`}>
        <div className="flex flex-col gap-2">
          <span className={`inline-flex items-center gap-2 text-sm font-bold uppercase tracking-wide ${urgency.textColor}`}>
            <span aria-hidden="true" className={`w-3 h-3 shrink-0 rounded-full ${urgency.dot}`} />
            {urgency.tag}
          </span>
          <h1
            ref={headingRef}
            tabIndex={-1}
            className={`text-2xl sm:text-3xl font-bold leading-tight focus:outline-none ${urgency.titleColor}`}
          >
            {urgency.title}
          </h1>
          {urgency === URGENCY_META.undetermined ? (
            <p className={`text-base leading-relaxed ${urgency.textColor}`}>
              Разбор не дал надёжной оценки срочности. Если сомневаетесь, покажитесь врачу в ближайшие дни. Если
              стало хуже или появились признаки из списка «Сразу звоните 103», не ждите.
            </p>
          ) : (
            synth.urgency_explanation && (
              <p className={`text-base leading-relaxed ${urgency.textColor}`}>{synth.urgency_explanation}</p>
            )
          )}
          {synth.recommended_specialist && !isEmergency && (
            <p className={`text-base font-semibold ${urgency.textColor}`}>К кому идти: {synth.recommended_specialist}</p>
          )}
        </div>
        {isEmergency ? (
          <a
            href="tel:103"
            className="shrink-0 min-h-[56px] px-7 rounded-2xl bg-red-700 text-white text-lg font-bold inline-flex items-center justify-center gap-2"
          >
            <PhoneIcon className="w-6 h-6" />
            Позвонить 103
          </a>
        ) : resultForOther ? (
          <button
            type="button"
            onClick={handleCopyResult}
            className="shrink-0 min-h-[56px] px-7 rounded-2xl bg-teal-700 text-white text-lg font-bold hover:bg-teal-800 inline-flex items-center justify-center gap-2"
          >
            <CopyIcon className="w-5 h-5" />
            {copiedResult ? "Скопировано" : "Скопировать разбор"}
          </button>
        ) : (
          <button
            type="button"
            onClick={onGoToDoctorView}
            className="shrink-0 min-h-[56px] px-7 rounded-2xl bg-teal-700 text-white text-lg font-bold hover:bg-teal-800"
          >
            Собрать лист для врача
          </button>
        )}
      </section>

      <div className="grid gap-5 lg:grid-cols-3 lg:items-start">
        <div className="lg:col-span-2 flex flex-col gap-5">
          {top && (
            <section className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-6 flex flex-col gap-3">
              <h2 className="text-lg font-bold text-slate-900">Вероятный диагноз</h2>
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-xl font-bold text-slate-900">{top.condition}</span>
                <span className="text-2xl font-bold text-teal-800">{top.probability_percent}%</span>
              </div>
              <div className="h-2.5 rounded-full bg-slate-200 overflow-hidden" aria-hidden="true">
                <div
                  className="h-full rounded-full bg-teal-700"
                  style={{ width: `${Math.min(100, Math.max(4, top.probability_percent || 0))}%` }}
                />
              </div>
              {top.rationale && <p className="text-base text-slate-700 leading-relaxed">{top.rationale}</p>}
              {others.length > 0 && (
                <div className="pt-1">
                  <p className="text-base text-slate-700">
                    <span className="font-semibold">Также возможно: </span>
                    {others.map((h) => `${h.condition} (${h.probability_percent}%)`).join(", ")}.
                  </p>
                </div>
              )}
              <p className="text-sm text-slate-600">Окончательный диагноз ставит врач на очном приёме.</p>
            </section>
          )}

          <div className="grid gap-5 sm:grid-cols-2">
            {selfCare.length > 0 && (
              <section className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-6">
                <h2 className="text-lg font-bold text-slate-900 mb-2">Чем помочь себе сейчас</h2>
                <ul className="space-y-2 list-disc pl-5 text-base text-slate-800 leading-relaxed">
                  {selfCare.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </section>
            )}
            {doNot.length > 0 && (
              <section className="rounded-3xl border border-rose-200 bg-rose-50 p-5 sm:p-6">
                <h2 className="text-lg font-bold text-rose-950 mb-2">Чего не делать</h2>
                <ul className="space-y-2 list-disc pl-5 text-base text-rose-950 leading-relaxed">
                  {doNot.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </section>
            )}
          </div>

          <details className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-6 text-base">
            <summary className="cursor-pointer font-semibold text-slate-800 min-h-[28px]">
              Как ИИ пришёл к выводу
            </summary>
            <div className="mt-4 space-y-4 text-slate-700">
              {hyps.length > 1 && (
                <div>
                  <h3 className="font-semibold text-slate-900 mb-1">Все рассмотренные варианты</h3>
                  <ul className="space-y-1">
                    {hyps.map((h, i) => (
                      <li key={i}>
                        {h.condition} — {h.probability_percent}%
                        {h.models_agreement ? ` (${h.models_agreement})` : ""}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {synth.consensus_points?.length > 0 && (
                <div>
                  <h3 className="font-semibold text-slate-900 mb-1">В чём эксперты согласны</h3>
                  <ul className="list-disc pl-5 space-y-1">
                    {synth.consensus_points.map((pt: string) => (
                      <li key={pt}>{pt}</li>
                    ))}
                  </ul>
                </div>
              )}
              {synth.divergence_points?.length > 0 && (
                <div>
                  <h3 className="font-semibold text-slate-900 mb-1">Где мнения разошлись</h3>
                  <ul className="list-disc pl-5 space-y-1">
                    {synth.divergence_points.map((pt: string) => (
                      <li key={pt}>{pt}</li>
                    ))}
                  </ul>
                </div>
              )}
              {result?.expert_opinions?.length > 0 && (
                <p className="text-sm text-slate-600">
                  Разбор независимо выполнили {result.expert_opinions.length} ИИ-эксперта, итог свела модель-председатель.
                  {synth.demo_mode ? " Сейчас включён демонстрационный режим: ответ составлен по шаблону." : ""}
                </p>
              )}
            </div>
          </details>
        </div>

        <aside className="flex flex-col gap-5">
          {callIf.length > 0 && (
            <section className="bg-white rounded-3xl border-2 border-red-300 p-5 sm:p-6">
              <h2 className="text-lg font-bold text-red-700 mb-2">Сразу звоните 103, если</h2>
              <ul className="space-y-2 list-disc pl-5 text-base text-slate-800 leading-relaxed">
                {callIf.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          )}

          <section className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-6 flex flex-col gap-3">
            <h2 className="text-lg font-bold text-slate-900">Подготовка к врачу</h2>
            {doctorQuestions.length > 0 && (
              <>
                <p className="text-sm text-slate-600">Вопросы, которые стоит задать на приёме:</p>
                <div className="space-y-2">
                  {doctorQuestions.map((q, idx) => (
                    <label
                      key={q}
                      className="flex items-start gap-3 p-3 rounded-2xl border border-slate-200 cursor-pointer hover:border-teal-400"
                    >
                      <input
                        type="checkbox"
                        checked={!!checkedQuestions[idx]}
                        onChange={() => setCheckedQuestions((prev) => ({ ...prev, [idx]: !prev[idx] }))}
                        className="mt-1 w-5 h-5 accent-teal-700"
                      />
                      <span className={`text-base ${checkedQuestions[idx] ? "line-through text-slate-500" : "text-slate-800"}`}>
                        {q}
                      </span>
                    </label>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={handleCopyQuestions}
                  className="min-h-[44px] inline-flex items-center justify-center gap-2 rounded-2xl border border-slate-300 bg-white text-base font-semibold text-slate-800 hover:bg-slate-50"
                >
                  <CopyIcon className="w-4 h-4" />
                  {copiedQuestions ? "Скопировано" : "Скопировать вопросы"}
                </button>
              </>
            )}
            {resultForOther ? (
              <div className="flex flex-col sm:flex-row gap-2">
                <a
                  href={`/doctor/preview?session=${encodeURIComponent(result?.session_id || "")}`}
                  className="flex-1 min-h-[48px] inline-flex items-center justify-center gap-2 rounded-2xl bg-teal-700 text-white text-base font-bold hover:bg-teal-800"
                >
                  <FileMedicalIcon className="w-5 h-5" />
                  Лист для врача: жалобы и ответы
                </a>
                <button
                  type="button"
                  onClick={handleCopyResult}
                  className="flex-1 min-h-[48px] inline-flex items-center justify-center gap-2 rounded-2xl border border-slate-300 bg-white text-base font-semibold text-slate-800 hover:bg-slate-50"
                >
                  <CopyIcon className="w-5 h-5" />
                  {copiedResult ? "Скопировано" : "Скопировать разбор"}
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={onGoToDoctorView}
                className="min-h-[48px] inline-flex items-center justify-center gap-2 rounded-2xl bg-teal-700 text-white text-base font-bold hover:bg-teal-800"
              >
                <FileMedicalIcon className="w-5 h-5" />
                Собрать лист для врача
              </button>
            )}
          </section>

          {resultForOther ? (
            <p className="rounded-2xl bg-slate-100 px-4 py-3 text-sm text-slate-700">
              Этот разбор не попадёт в вашу медкарту. На листе для врача будут только жалобы и ответы на вопросы,
              без вашего профиля и анализов.
            </p>
          ) : (
          <section
            aria-labelledby="outcome-heading"
            className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-6 flex flex-col gap-3"
          >
            <h2 id="outcome-heading" className="text-lg font-bold text-slate-900">
              Чем закончилось?
            </h2>
            {outcomeSaved && !outcomeEditing ? (
              <>
                <p className="text-base text-slate-800 whitespace-pre-line break-words">{outcomeSaved}</p>
                <div className="flex gap-4">
                  <button
                    type="button"
                    onClick={() => {
                      setOutcomeDraft(outcomeSaved);
                      setOutcomeEditing(true);
                      setOutcomeMsg(null);
                    }}
                    className="min-h-[44px] text-base font-semibold text-teal-700 hover:text-teal-900"
                  >
                    Изменить
                  </button>
                  <button
                    type="button"
                    disabled={outcomeBusy}
                    onClick={() => void saveOutcome("")}
                    className="min-h-[44px] text-base font-semibold text-slate-600 hover:text-rose-700"
                  >
                    Удалить запись
                  </button>
                </div>
              </>
            ) : (
              <>
                <p className="text-sm text-slate-600">
                  Когда сходите к врачу или станет лучше, запишите, что сказали. Это сохранится в «Мои разборы» и поможет
                  в следующий раз. Имена врачей, телефоны и адреса мы скроем.
                </p>
                <label htmlFor="outcome-note" className="sr-only">
                  Чем закончилось
                </label>
                <textarea
                  id="outcome-note"
                  rows={3}
                  maxLength={2000}
                  value={outcomeDraft}
                  onChange={(e) => setOutcomeDraft(e.target.value)}
                  placeholder="Например: была у терапевта, сказали — мигрень, назначили…"
                  className="rounded-xl border border-slate-300 px-3 py-2.5 text-base resize-none focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-600/30"
                />
                <div className="flex gap-3">
                  <button
                    type="button"
                    disabled={outcomeBusy || !outcomeDraft.trim()}
                    onClick={() => void saveOutcome(outcomeDraft)}
                    className="min-h-[44px] px-5 rounded-xl bg-slate-900 text-white text-base font-semibold disabled:opacity-50"
                  >
                    {outcomeBusy ? "Сохраняем…" : "Сохранить"}
                  </button>
                  {outcomeEditing && (
                    <button
                      type="button"
                      onClick={() => setOutcomeEditing(false)}
                      className="min-h-[44px] px-4 rounded-xl text-base font-semibold text-slate-700 hover:bg-slate-100"
                    >
                      Отмена
                    </button>
                  )}
                </div>
              </>
            )}
            {outcomeMsg && (
              <p
                role={outcomeMsg.type === "err" ? "alert" : "status"}
                className={`text-sm ${outcomeMsg.type === "err" ? "text-rose-700" : "text-emerald-800"}`}
              >
                {outcomeMsg.text}
              </p>
            )}
          </section>
          )}

          <section className="bg-white rounded-3xl border border-slate-200 p-5 sm:p-6 flex flex-col gap-3">
            {feedbackSaved ? (
              <p role="status" className="text-base text-emerald-800">Спасибо за оценку!</p>
            ) : (
              <>
                <p className="text-base font-semibold text-slate-800">Разбор помог?</p>
                <div className="flex gap-2" role="group" aria-label="Оценка от 1 до 5">
                  {[1, 2, 3, 4, 5].map((star) => (
                    <button
                      key={star}
                      type="button"
                      onClick={() => setRating(star)}
                      aria-pressed={rating === star}
                      aria-label={`Оценка ${star} из 5`}
                      className={`w-11 h-11 rounded-xl text-base font-bold ${
                        rating >= star ? "bg-amber-400 text-slate-900" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                      }`}
                    >
                      {star}
                    </button>
                  ))}
                </div>
                {rating > 0 && (
                  <div className="flex flex-col gap-2">
                    <label htmlFor="feedback-note" className="sr-only">
                      Комментарий
                    </label>
                    <input
                      id="feedback-note"
                      type="text"
                      value={feedbackNote}
                      onChange={(e) => setFeedbackNote(e.target.value)}
                      placeholder="Комментарий (необязательно)"
                      className="min-h-[44px] rounded-xl border border-slate-300 px-3 text-base"
                    />
                    <button
                      type="button"
                      onClick={handleSubmitFeedback}
                      className="min-h-[44px] rounded-xl bg-slate-900 text-white text-base font-semibold"
                    >
                      Отправить
                    </button>
                  </div>
                )}
              </>
            )}
          </section>
        </aside>
      </div>

      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <button
          type="button"
          onClick={resetAll}
          className="self-start min-h-[44px] text-base font-semibold text-teal-700 hover:text-teal-900"
        >
          {viewingPast ? "Новый разбор" : "Описать другую жалобу"}
        </button>
        {synth.disclaimer && <p className="text-sm text-slate-600 max-w-2xl">{synth.disclaimer}</p>}
      </div>
    </div>
  );
}
