"use client";

import React, { useEffect, useState } from "react";
import { APP_NAME } from "@/lib/api";
import { markInstalled, promptInstall, useInstallState } from "@/lib/install";
import { ShareIcon } from "@/components/Icons";

const DISMISSED_KEY = "chtosomnoy_install_dismissed";

interface Props {
  /** home — подсказка на главной, её можно убрать навсегда; profile — постоянная карточка */
  place: "home" | "profile";
  isAnonymous: boolean;
  onLogin: () => void;
}

/** «Установите приложение»: кнопка на Android, шаги через «Поделиться» на айфоне. */
export function InstallCard({ place, isAnonymous, onLogin }: Props) {
  const state = useInstallState();
  const [dismissed, setDismissed] = useState(true);
  const [showSteps, setShowSteps] = useState(false);

  useEffect(() => {
    try {
      setDismissed(window.localStorage.getItem(DISMISSED_KEY) === "1");
    } catch {
      setDismissed(false);
    }
  }, []);

  if (!state) return null;
  if (place === "home" && (dismissed || state.platform === "desktop")) return null;

  const { platform, canPrompt } = state;

  function dismiss() {
    setDismissed(true);
    try {
      window.localStorage.setItem(DISMISSED_KEY, "1");
    } catch {
      // нет доступа к localStorage: подсказка вернётся при следующем открытии
    }
  }

  return (
    <section
      aria-labelledby={`install-title-${place}`}
      className="bg-white border border-slate-200 rounded-3xl px-5 py-4 flex flex-col gap-3"
    >
      <div className="flex items-start gap-3">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/web-doctor-mark.svg" alt="" aria-hidden="true" width={40} height={40} className="w-10 h-10 shrink-0" />
        <div>
          <h2 id={`install-title-${place}`} className="text-base font-bold text-slate-900">
            Установите {APP_NAME} {platform === "desktop" ? "на компьютер" : "на телефон"}
          </h2>
          <p className="text-sm text-slate-700 mt-0.5">
            Иконка на экране, открывается сразу, без адресной строки.
          </p>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {canPrompt ? (
          <button
            type="button"
            onClick={() => void promptInstall()}
            className="min-h-[44px] px-5 rounded-xl bg-teal-700 text-white text-base font-semibold hover:bg-teal-800"
          >
            Установить
          </button>
        ) : (
          <button
            type="button"
            aria-expanded={showSteps}
            onClick={() => setShowSteps((v) => !v)}
            className="min-h-[44px] px-5 rounded-xl bg-teal-50 border border-teal-200 text-teal-900 text-base font-semibold hover:bg-teal-100"
          >
            {showSteps ? "Скрыть" : "Как установить"}
          </button>
        )}
        {!canPrompt && (
          <button
            type="button"
            onClick={markInstalled}
            className="min-h-[44px] px-4 rounded-xl text-base font-medium text-slate-600 hover:bg-slate-100"
          >
            Уже установлено
          </button>
        )}
        {place === "home" && (
          <button
            type="button"
            onClick={dismiss}
            className="min-h-[44px] px-4 rounded-xl text-base font-medium text-slate-600 hover:bg-slate-100"
          >
            Не сейчас
          </button>
        )}
      </div>

      {!canPrompt && showSteps && platform === "ios" && (
        <div className="flex flex-col gap-3 text-base text-slate-800">
          <ol className="list-decimal pl-5 space-y-2">
            <li>
              Нажмите «Поделиться» <ShareIcon className="inline w-5 h-5 align-text-bottom text-teal-700" />. Если такой
              кнопки не видно, сначала нажмите «•••» рядом с адресом сайта.
            </li>
            <li>Прокрутите список вниз и выберите «На экран “Домой”».</li>
            <li>Нажмите «Добавить» справа вверху.</li>
          </ol>
          <p className="text-sm text-slate-600">Нет такого пункта? Откройте этот сайт в Safari.</p>
          <div className="rounded-2xl bg-amber-50 border border-amber-200 p-3 text-sm text-amber-950">
            {isAnonymous ? (
              <>
                <p>
                  Приложение на айфоне не видит то, что вы уже сохранили в браузере. Чтобы анализы и разборы не остались
                  только здесь, сначала войдите на сайте, а потом так же войдите в приложении.
                </p>
                <button
                  type="button"
                  onClick={onLogin}
                  className="mt-1 min-h-[44px] text-base font-semibold text-teal-800 underline underline-offset-4"
                >
                  Войти
                </button>
              </>
            ) : (
              <p>После установки войдите в приложении тем же способом, что и здесь: ваши данные появятся там.</p>
            )}
          </div>
        </div>
      )}

      {!canPrompt && showSteps && platform === "android" && (
        <div className="flex flex-col gap-2 text-base text-slate-800">
          <ol className="list-decimal pl-5 space-y-2">
            <li>Откройте меню браузера: обычно это три точки или три полоски в углу экрана.</li>
            <li>Выберите «Установить приложение» или «Добавить на главный экран».</li>
          </ol>
          <p className="text-sm text-slate-600">Нет такого пункта? Откройте этот сайт в Chrome.</p>
        </div>
      )}
    </section>
  );
}
