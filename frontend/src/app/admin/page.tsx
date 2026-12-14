"use client";

import React, { useEffect, useState } from "react";
import { APP_NAME, apiFetch } from "@/lib/api";
import { ApiKeyModal, LlmSettingsState } from "@/components/ApiKeyModal";
import { ShieldCheckIcon } from "@/components/Icons";

// Пароль хранится только до закрытия вкладки (sessionStorage), на диск не пишется.
const STORAGE_KEY = "myanamnez_admin_token";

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
