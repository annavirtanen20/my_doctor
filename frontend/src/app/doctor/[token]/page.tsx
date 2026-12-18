"use client";

import React, { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { apiFetch } from "@/lib/api";
import { DoctorSheet } from "@/components/DoctorSheet";

/** Лист по временной ссылке: только документ для врача, без управления. */
export default function DoctorViewPage() {
  const params = useParams<{ token: string }>();
  const token = params?.token;
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [patientName, setPatientName] = useState("");

  useEffect(() => {
    // ФИО приходит только в #-части ссылки: браузер не отправляет её на сервер.
    if (typeof window !== "undefined" && window.location.hash) {
      setPatientName(new URLSearchParams(window.location.hash.slice(1)).get("name") || "");
    }
  }, []);

  useEffect(() => {
    if (!token) return;
    apiFetch<any>(`/doctor-share/${token}`)
      .then(setData)
      .catch(() => setError("expired"));
  }, [token]);

  if (error) {
    return (
      <div className="max-w-2xl mx-auto p-8 mt-10 bg-white border border-rose-200 rounded-2xl text-center">
        <h1 className="text-lg font-bold text-rose-800">Ссылка больше не работает</h1>
        <p className="text-sm text-slate-600 mt-2">
          Срок действия истёк или пациент отключил ссылку. Попросите пациента прислать новую.
        </p>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="max-w-3xl mx-auto p-8 text-center text-sm text-slate-500">
        Загрузка сводки пациента...
      </div>
    );
  }

  return <DoctorSheet data={data} patientName={patientName} expiresAt={data.expires_at} />;
}
