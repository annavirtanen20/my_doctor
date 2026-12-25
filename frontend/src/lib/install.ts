// Установка приложения с сайта. Android/Chrome присылает событие beforeinstallprompt,
// на айфоне события нет: там только «Поделиться» → «На экран “Домой”».
import { useEffect, useState } from "react";

interface InstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

export type InstallPlatform = "ios" | "android" | "desktop";

export interface InstallState {
  platform: InstallPlatform;
  /** Можно показать системное окно установки по нажатию кнопки */
  canPrompt: boolean;
}

let deferred: InstallPromptEvent | null = null;
let installed = false;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((fn) => fn());

// Подписываемся при загрузке модуля: событие может прийти раньше, чем отрисуется карточка
if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (e) => {
    // Своя кнопка вместо всплывающей плашки браузера: она не должна перекрывать срочный сценарий
    e.preventDefault();
    deferred = e as InstallPromptEvent;
    notify();
  });
  window.addEventListener("appinstalled", () => {
    deferred = null;
    installed = true;
    notify();
  });
}

function detect(): InstallState | null {
  const nav = window.navigator as Navigator & { standalone?: boolean };
  if (installed || nav.standalone || window.matchMedia("(display-mode: standalone)").matches) return null;
  const ua = nav.userAgent;
  // Встроенный браузер внутри Telegram и других приложений: установить оттуда нельзя
  if ("TelegramWebviewProxy" in window || /; wv\)/.test(ua)) return null;
  const canPrompt = deferred !== null;
  // iPad представляется компьютером Mac, но у него есть тачскрин
  if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && nav.maxTouchPoints > 1)) {
    return { platform: "ios", canPrompt: false };
  }
  if (/Android/.test(ua)) return { platform: "android", canPrompt };
  return canPrompt ? { platform: "desktop", canPrompt } : null;
}

/** null — уже установлено или установить отсюда нельзя (и до первой отрисовки в браузере). */
export function useInstallState(): InstallState | null {
  const [state, setState] = useState<InstallState | null>(null);
  useEffect(() => {
    const update = () => setState(detect());
    update();
    listeners.add(update);
    return () => {
      listeners.delete(update);
    };
  }, []);
  return state;
}

/** Открывает системное окно установки. Одно событие браузер разрешает использовать один раз. */
export async function promptInstall(): Promise<void> {
  const event = deferred;
  if (!event) return;
  deferred = null;
  try {
    await event.prompt();
    await event.userChoice;
  } finally {
    notify();
  }
}
