"use client";

import React, { useEffect, useState } from "react";
import { APP_NAME, apiFetch } from "@/lib/api";
import { ApiKeyModal, LlmSettingsState } from "@/components/ApiKeyModal";
import { ShieldCheckIcon } from "@/components/Icons";

// Пароль хранится только до закрытия вкладки (sessionStorage), на диск не пишется.
const STORAGE_KEY = "myanamnez_admin_token";

type FeedbackSummary = {
  total_ratings: number;
  sessions_total: number;
  average: number | null;
  distribution: Record<string, number>;
  comments: { rating: number; date: string | null; note: string }[];
};

function formatDate(iso: string | null): string {
  if (!iso) return "";
  const [y, m, d] = iso.split("-");
  return `${d}.${m}.${y}`;
}

function FeedbackSection({ token }: { token: string }) {
  const [data, setData] = useState<FeedbackSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setError(null);
    try {
      setData(
        await apiFetch<FeedbackSummary>("/admin/feedback", {
          headers: { "X-Admin-Token": token },
        })
      );
    } catch (err: any) {
      setError(explainError(String(err?.message || err)));
    }
  }

  useEffect(() => {
    void load();
  }, [token]);

  const max = data ? Math.max(1, ...Object.values(data.distribution)) : 1;

  return (
    <section className="bg-white rounded-3xl border border-slate-200 p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-bold text-slate-900">Отзывы «Разбор помог?»</h2>
        <button
          type="button"
          onClick={() => void load()}
          className="px-4 py-2 rounded-xl bg-slate-100 text-slate-700 text-sm font-semibold hover:bg-slate-200"
        >
          Обновить
        </button>
      </div>
      <p className="text-sm text-slate-600">
        Без привязки к аккаунтам: только оценка, дата разбора и комментарий, из которого
        при сохранении убраны персональные данные.
      </p>

      {error && (
        <div role="alert" className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-sm text-rose-900">
          {error}
        </div>
      )}

      {data && data.total_ratings === 0 && (
        <p className="text-sm text-slate-700">Оценок пока нет.</p>
      )}

      {data && data.total_ratings > 0 && (
        <>
          <div className="flex flex-wrap gap-6">
            <div>
              <div className="text-3xl font-bold text-slate-900">
                {data.average?.toFixed(1).replace(".", ",")}
                <span className="text-base font-semibold text-slate-500"> из 5</span>
              </div>
              <div className="text-sm text-slate-600">средняя оценка</div>
            </div>
            <div>
              <div className="text-3xl font-bold text-slate-900">{data.total_ratings}</div>
              <div className="text-sm text-slate-600">
                оценок на {data.sessions_total} разборов
              </div>
            </div>
          </div>

          <div className="space-y-1.5" aria-label="Распределение оценок">
            {["5", "4", "3", "2", "1"].map((star) => {
              const n = data.distribution[star] ?? 0;
              return (
                <div key={star} className="flex items-center gap-3 text-sm">
                  <span className="w-4 font-semibold text-slate-700">{star}</span>
                  <div className="flex-1 h-3 rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-amber-400"
                      style={{ width: `${(n / max) * 100}%` }}
                    />
                  </div>
                  <span className="w-8 text-right tabular-nums text-slate-700">{n}</span>
                </div>
              );
            })}
          </div>

          <div>
            <h3 className="text-sm font-bold text-slate-900 mb-2">Последние комментарии</h3>
            {data.comments.length === 0 ? (
              <p className="text-sm text-slate-600">Комментариев пока нет.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {data.comments.map((c, i) => (
                  <li key={i} className="py-2.5 flex gap-3 text-sm">
                    <span className="shrink-0 w-8 h-8 rounded-lg bg-amber-100 text-amber-900 font-bold flex items-center justify-center">
                      {c.rating}
                    </span>
                    <div className="min-w-0">
                      <p className="text-slate-800 break-words">{c.note}</p>
                      <p className="text-xs text-slate-500">{formatDate(c.date)}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  );
}

function explainError(message: string): string {
  if (message.includes("Админка выключена")) {
    return "Админка выключена на сервере: задайте ADMIN_TOKEN (не короче 24 символов) в .env и перезапустите backend.";
  }
  if (message.includes("Слишком много")) {
    return "Слишком много неверных попыток. Попробуйте через 15 минут.";
  }
  if (message.includes("Неверный пароль")) {
    return "Неверный пароль администратора.";
  }
  return `Не удалось связаться с сервером: ${message}`;
}

export default function AdminPage() {
  const [tokenInput, setTokenInput] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [settings, setSettings] = useState<LlmSettingsState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  async function tryLogin(candidate: string) {
    setChecking(true);
    setError(null);
    try {
      const s = await apiFetch<LlmSettingsState>("/settings/llm", {
        headers: { "X-Admin-Token": candidate },
      });
      window.sessionStorage.setItem(STORAGE_KEY, candidate);
      setToken(candidate);
      setSettings(s);
    } catch (err: any) {
      window.sessionStorage.removeItem(STORAGE_KEY);
      setToken(null);
      setSettings(null);
      setError(explainError(String(err?.message || err)));
    } finally {
      setChecking(false);
    }
  }

  useEffect(() => {
    const saved = window.sessionStorage.getItem(STORAGE_KEY);
    if (saved) void tryLogin(saved);
  }, []);

  function handleLogout() {
    window.sessionStorage.removeItem(STORAGE_KEY);
    setToken(null);
    setSettings(null);
    setTokenInput("");
    setNotice(null);
  }

  if (!token || !settings) {
    return (
      <main className="min-h-screen flex items-center justify-center p-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (tokenInput.trim()) void tryLogin(tokenInput.trim());
          }}
          className="w-full max-w-sm bg-white rounded-3xl border border-slate-200 shadow-sm p-6 space-y-4"
        >
          <div className="flex items-center gap-2.5">
            <ShieldCheckIcon className="w-6 h-6 text-teal-700" />
            <h1 className="text-lg font-bold text-slate-900">Админка · {APP_NAME}</h1>
          </div>
          <div>
            <label htmlFor="admin-token" className="block text-sm font-semibold text-slate-700 mb-1.5">
              Пароль администратора
            </label>
            <input
              id="admin-token"
              type="password"
              autoComplete="current-password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
            />
          </div>
          {error && (
            <div role="alert" className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-sm text-rose-900">
              {error}
            </div>
          )}
          <button
            type="submit"
            disabled={checking || !tokenInput.trim()}
            className="w-full px-5 py-2.5 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 disabled:opacity-50"
          >
            {checking ? "Проверяем..." : "Войти"}
          </button>
        </form>
      </main>
    );
  }

  const roles: { label: string; value: string }[] = [
    { label: "Интервьюер", value: settings.model_interviewer },
    { label: "Эксперт 1", value: settings.model_expert_1 },
    { label: "Эксперт 2", value: settings.model_expert_2 },
    { label: "Эксперт 3", value: settings.model_expert_3 },
    { label: "Резервный эксперт", value: settings.model_expert_fallback },
    { label: "Председатель", value: settings.model_synthesizer },
  ];

  return (
    <main className="max-w-3xl mx-auto p-4 sm:p-8 space-y-5">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-slate-900">Админка · {APP_NAME}</h1>
        <button
          type="button"
          onClick={handleLogout}
          className="px-4 py-2 rounded-xl bg-slate-100 text-slate-700 text-sm font-semibold hover:bg-slate-200"
        >
          Выйти
        </button>
      </div>

      {notice && (
        <div role="status" className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-900">
          {notice}
        </div>
      )}

      <section className="bg-white rounded-3xl border border-slate-200 p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-bold text-slate-900">Ключ OpenRouter</h2>
          <span
            className={`text-sm font-semibold px-3 py-1 rounded-full ${
              settings.openrouter_configured
                ? "bg-emerald-50 text-emerald-800"
                : "bg-amber-50 text-amber-900"
            }`}
          >
            {settings.openrouter_configured
              ? `Подключён: ${settings.key_masked}`
              : "Не задан — работает демо-режим"}
          </span>
        </div>
        <table className="w-full text-sm">
          <tbody>
            {roles.map((r) => (
              <tr key={r.label} className="border-t border-slate-100">
                <th scope="row" className="py-2 pr-4 text-left font-semibold text-slate-700">
                  {r.label}
                </th>
                <td className="py-2 font-mono text-slate-800 break-all">{r.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <button
          type="button"
          onClick={() => setModalOpen(true)}
          className="px-5 py-2.5 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800"
        >
          Изменить ключ и модели
        </button>
      </section>

      <FeedbackSection token={token} />

      <ApiKeyModal
        open={modalOpen}
        adminToken={token}
        onClose={() => setModalOpen(false)}
        onUpdated={(next) => {
          setSettings(next);
          setNotice(
            next.openrouter_configured
              ? `Сохранено. Ключ ${next.key_masked} активен.`
              : "Ключ удалён. Включён демо-режим."
          );
        }}
      />
    </main>
  );
}
