"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { ensureSession } from "@/lib/auth";
import { DoctorSheet, SHEET_NAME_KEY } from "@/components/DoctorSheet";

/**
 * Лист для врача самому владельцу: «Показать с экрана» и «Распечатать / PDF»
 * без создания публичной ссылки. ?print=1 сразу открывает печать.
 */
export default function DoctorSheetPreviewPage() {
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [patientName, setPatientName] = useState("");
  const [backHref, setBackHref] = useState("/?tab=doctor");

  useEffect(() => {
    // ?session=<id> — добавить жалобу и ответы из разбора; ?hide=allergies,labs — не включать разделы
    const params = new URLSearchParams(window.location.search);
    const q = new URLSearchParams();
    const session = params.get("session");
    const hide = params.get("hide");
    if (session) q.set("session_id", session);
    if (hide) q.set("hide", hide);
    const qs = q.toString();
    ensureSession()
      .then(() => apiFetch<any>(`/doctor-sheet${qs ? `?${qs}` : ""}`))
      .then((d) => {
        // Лист для другого человека: ФИО владельца на него не ставим, назад — к разбору
        if (d?.for_other) setBackHref("/");
        else setPatientName(window.localStorage.getItem(SHEET_NAME_KEY) || "");
        setData(d);
      })
      .catch((err) => setError(apiErrorMessage(err, "Не получилось загрузить лист. Обновите страницу.")));
  }, []);

  useEffect(() => {
    if (!data) return;
    if (new URLSearchParams(window.location.search).get("print") === "1") {
      // Даём браузеру дорисовать лист перед диалогом печати.
      const t = setTimeout(() => window.print(), 300);
      return () => clearTimeout(t);
    }
  }, [data]);

  return (
    <>
      <div className="no-print sticky top-0 z-10 bg-white/95 backdrop-blur border-b border-slate-200">
        <div className="max-w-4xl mx-auto px-4 sm:px-8 py-2.5">
          <Link href={backHref} className="text-sm font-semibold text-teal-800 hover:underline">
            {backHref === "/" ? "← К разбору" : "← Назад"}
          </Link>
        </div>
      </div>
      {error ? (
        <div className="max-w-2xl mx-auto p-8 text-center text-sm text-rose-700">{error}</div>
      ) : !data ? (
        <div className="max-w-3xl mx-auto p-8 text-center text-sm text-slate-500">Загрузка листа...</div>
      ) : (
        <DoctorSheet data={data} patientName={patientName} />
      )}
    </>
  );
}
