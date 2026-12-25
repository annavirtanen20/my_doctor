"use client";

import React, { useEffect, useState } from "react";

const CURRENT = process.env.NEXT_PUBLIC_BUILD_ID;
const CHECK_EVERY_MS = 10 * 60 * 1000;

/**
 * Установленное приложение живёт в памяти телефона днями, а кнопки «Обновить» в нём нет.
 * При возврате в приложение сверяем версию и предлагаем обновиться. Сами страницу не перезагружаем:
 * человек может быть посреди разбора.
 */
export function AppUpdate() {
  const [outdated, setOutdated] = useState(false);

  useEffect(() => {
    if (process.env.NODE_ENV !== "production") return;
    // Без интернета показывает страницу с номерами 103 и 112. Ничего другого не кэширует (public/sw.js)
    navigator.serviceWorker?.register("/sw.js", { updateViaCache: "none" }).catch(() => {});

    let last = Date.now();
    async function check() {
      if (document.visibilityState !== "visible" || Date.now() - last < CHECK_EVERY_MS) return;
      last = Date.now();
      try {
        const res = await fetch("/app-version", { cache: "no-store" });
        if (!res.ok) return;
        const { version } = (await res.json()) as { version?: string };
        if (version && version !== CURRENT) setOutdated(true);
      } catch {
        // нет сети: проверим в следующий раз
      }
    }
    const onVisible = () => void check();
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, []);

  if (!outdated) return null;
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 rounded-2xl border border-teal-200 bg-teal-50 text-base text-slate-900"
    >
      <span>Вышла новая версия приложения</span>
      <button
        type="button"
        onClick={() => window.location.reload()}
        className="min-h-[44px] px-4 rounded-xl bg-teal-700 text-white font-semibold hover:bg-teal-800"
      >
        Обновить
      </button>
    </div>
  );
}
