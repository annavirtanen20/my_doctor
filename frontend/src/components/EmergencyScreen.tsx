"use client";

import React, { useEffect, useRef } from "react";
import { AlertTriangleIcon, PhoneIcon } from "@/components/Icons";

export interface RedFlagInfo {
  title?: string;
  immediate_message?: string;
  strictly_do_not?: string[];
  while_waiting?: string[];
}

const GENERIC_WHILE_WAITING = [
  "Не оставайтесь одни: позовите кого-то рядом или позвоните близким.",
  "Откройте входную дверь, чтобы бригада быстро вошла.",
  "Подготовьте список ваших лекарств и аллергий для бригады.",
  "Запомните время, когда начались симптомы.",
];

interface Props {
  redFlag: RedFlagInfo | null;
  onClose: () => void;
  onShowDoctorSheet: () => void;
}

/**
 * Полноэкранный экстренный экран. Открывается при «красном флаге» или по кнопке SOS.
 * Перекрывает всё приложение, фокус сразу на кнопке «Позвонить 103».
 */
export function EmergencyScreen({ redFlag, onClose, onShowDoctorSheet }: Props) {
  const callRef = useRef<HTMLAnchorElement>(null);
  const isManual = !redFlag?.title;

  useEffect(() => {
    callRef.current?.focus();
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prevOverflow;
    };
  }, []);

  const title = isManual ? "Экстренная помощь" : "Вызовите скорую прямо сейчас";
  const message = isManual
    ? "Если вам или человеку рядом угрожает опасность, звоните 103 или 112. Звонок бесплатный, даже без денег на счёте."
    : redFlag?.immediate_message;
  const whileWaiting = redFlag?.while_waiting?.length ? redFlag.while_waiting : GENERIC_WHILE_WAITING;
  const doNot = redFlag?.strictly_do_not || [];

  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="emergency-title"
      aria-describedby="emergency-message"
      className="fixed inset-0 z-[60] overflow-y-auto bg-red-700 text-white"
    >
      <div className="max-w-5xl mx-auto px-5 sm:px-8 pt-[max(1.75rem,env(safe-area-inset-top))] pb-[max(1.5rem,env(safe-area-inset-bottom))] lg:py-12 grid gap-6 lg:grid-cols-[1.4fr_1fr] lg:gap-10">
        <div className="flex flex-col gap-5">
          <div className="inline-flex items-center gap-2 text-sm font-bold uppercase tracking-wide text-red-100">
            <AlertTriangleIcon className="w-5 h-5" />
            {isManual ? "SOS" : redFlag?.title || "Опасные признаки"}
          </div>
          <h1 id="emergency-title" className="text-3xl sm:text-4xl lg:text-5xl font-extrabold leading-tight">
            {title}
          </h1>
          {message && (
            <p id="emergency-message" className="text-lg leading-relaxed text-red-50">
              {message}
            </p>
          )}
          <div className="flex flex-col sm:flex-row gap-3">
            <a
              ref={callRef}
              href="tel:103"
              className="min-h-[64px] px-8 rounded-2xl bg-white text-red-700 inline-flex items-center justify-center gap-3 text-2xl font-extrabold shadow-lg focus:outline-none focus-visible:ring-4 focus-visible:ring-red-200"
            >
              <PhoneIcon className="w-7 h-7" />
              Позвонить 103
            </a>
            <a
              href="tel:112"
              className="min-h-[56px] sm:min-h-[64px] px-7 rounded-2xl border-2 border-red-200 text-white inline-flex items-center justify-center text-xl font-bold focus:outline-none focus-visible:ring-4 focus-visible:ring-red-200"
            >
              Позвонить 112
            </a>
          </div>
          <p className="hidden lg:block text-base text-red-100">
            С компьютера не позвонить? Наберите 103 с любого телефона.
          </p>
          <button
            type="button"
            onClick={onClose}
            className="self-start min-h-[44px] text-base text-red-100 underline underline-offset-4 hover:text-white"
          >
            {isManual ? "Закрыть" : "Я описал(а) не то — вернуться"}
          </button>
        </div>

        <div className="flex flex-col gap-4">
          <section className="rounded-3xl bg-red-800/80 p-5">
            <h2 className="text-lg font-bold mb-2">Пока ждёте скорую</h2>
            <ul className="space-y-2 text-base leading-relaxed list-disc pl-5">
              {whileWaiting.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </section>
          {doNot.length > 0 && (
            <section className="rounded-3xl bg-red-800/80 p-5">
              <h2 className="text-lg font-bold mb-2">Не делайте</h2>
              <ul className="space-y-2 text-base leading-relaxed list-disc pl-5">
                {doNot.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          )}
          <button
            type="button"
            onClick={onShowDoctorSheet}
            className="min-h-[52px] rounded-2xl bg-red-900 text-white text-base font-semibold hover:bg-red-950"
          >
            Показать бригаде мои аллергии и лекарства
          </button>
        </div>
      </div>
    </div>
  );
}
