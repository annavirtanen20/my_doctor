"use client";

import React, { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { APP_NAME } from "@/lib/api";
import { Me, PROVIDER_LABEL, authPost, errorText, saveSession } from "@/lib/auth";

/** Сюда Яндекс ID / VK ID / Google возвращают пользователя после входа. */
export default function OAuthCallbackPage() {
  const params = useParams<{ provider: string }>();
  const provider = params?.provider ?? "";
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    let code = q.get("code");
    let state = q.get("state");
    let deviceId = q.get("device_id");
    // VK ID может вернуть всё одним JSON в параметре payload
    const payload = q.get("payload");
    if (payload) {
      try {
        const p = JSON.parse(payload);
        code = code ?? p.code;
        state = state ?? p.state;
        deviceId = deviceId ?? p.device_id;
      } catch {
        // не JSON — используем обычные параметры
      }
    }
    if (q.get("error") || !code || !state) {
      setError("Вход отменён или не завершён. Попробуйте ещё раз.");
      return;
    }
    // убираем код из адресной строки и истории
    window.history.replaceState(null, "", window.location.pathname);

    authPost<Me>(`/auth/oauth/${provider}/finish`, { code, state, device_id: deviceId })
      .then((me) => {
        saveSession(me);
        window.sessionStorage.setItem(
          "chtosomnoy_login_notice",
          me.merged_anonymous_data
            ? "Вы вошли. Данные с этого устройства добавлены в ваш аккаунт."
            : "Вы вошли. Теперь данные не потеряются при смене телефона."
        );
        window.location.replace("/");
      })
      .catch((err) => setError(errorText(err, "Не получилось завершить вход. Попробуйте ещё раз.")));
  }, [provider]);

  return (
    <main className="min-h-screen flex items-center justify-center p-6 bg-slate-50">
      <div className="max-w-sm w-full bg-white border border-slate-200 rounded-3xl p-6 text-center space-y-4">
        <p className="text-lg font-extrabold text-slate-900">{APP_NAME}</p>
        {error ? (
          <>
            <p role="alert" className="text-sm text-rose-800">{error}</p>
            <a
              href="/"
              className="inline-flex min-h-[48px] items-center justify-center px-5 rounded-2xl bg-teal-700 text-white font-semibold"
            >
              Вернуться
            </a>
          </>
        ) : (
          <p className="text-sm text-slate-600" role="status">
            Завершаем вход через {PROVIDER_LABEL[provider] ?? provider}…
          </p>
        )}
      </div>
    </main>
  );
}
