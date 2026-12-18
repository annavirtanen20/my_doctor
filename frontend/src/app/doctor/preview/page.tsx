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

  useEffect(() => {
    setPatientName(window.localStorage.getItem(SHEET_NAME_KEY) || "");
    ensureSession()
      .then(() => apiFetch<any>("/doctor-sheet"))
      .then(setData)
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
          <Link href="/?tab=doctor" className="text-sm font-semibold text-teal-800 hover:underline">
            ← Назад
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
