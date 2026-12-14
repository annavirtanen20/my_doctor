"use client";

import React, { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { ShieldCheckIcon } from "@/components/Icons";

export interface LlmSettingsState {
  openrouter_configured: boolean;
  key_masked: string | null;
  openrouter_base_url: string;
  model_interviewer: string;
  model_expert_1: string;
  model_expert_2: string;
  model_expert_3: string;
  model_expert_fallback: string;
  model_synthesizer: string;
}

interface Props {
  open: boolean;
  adminToken: string;
  onClose: () => void;
  onUpdated: (next: LlmSettingsState) => void;
}

export function ApiKeyModal({ open, adminToken, onClose, onUpdated }: Props) {
  const adminHeaders = { "X-Admin-Token": adminToken };
  const [apiKey, setApiKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [baseUrl, setBaseUrl] = useState("https://openrouter.ai/api/v1");
  const [expert1, setExpert1] = useState("openai/gpt-6.2-sol");
  const [expert2, setExpert2] = useState("google/gemini-4-neon");
  const [expert3, setExpert3] = useState("deepseek/deepseek-v4-pro");
  const [synthesizer, setSynthesizer] = useState("anthropic/claude-opus-5.5");
  const [currentMasked, setCurrentMasked] = useState<string | null>(null);
  const [configured, setConfigured] = useState(false);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setErr(null);
    setApiKey("");
    apiFetch<LlmSettingsState>("/settings/llm", { headers: adminHeaders })
      .then((s) => {
        setConfigured(s.openrouter_configured);
        setCurrentMasked(s.key_masked);
        setBaseUrl(s.openrouter_base_url);
        setExpert1(s.model_expert_1);
        setExpert2(s.model_expert_2);
        setExpert3(s.model_expert_3);
        setSynthesizer(s.model_synthesizer);
      })
      .catch(() => {
        setErr("Не удалось загрузить текущие настройки бэкенда.");
      });
  }, [open, adminToken]);

  if (!open) return null;

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setErr(null);
    try {
      const updated = await apiFetch<LlmSettingsState>("/settings/llm", {
        method: "POST",
        headers: adminHeaders,
        body: JSON.stringify({
          openrouter_api_key: apiKey.trim() || undefined,
          openrouter_base_url: baseUrl.trim(),
          model_expert_1: expert1.trim(),
          model_expert_2: expert2.trim(),
          model_expert_3: expert3.trim(),
          model_synthesizer: synthesizer.trim(),
        }),
      });
      onUpdated(updated);
      onClose();
    } catch (e: any) {
      setErr(`Ошибка сохранения: ${e.message}`);
    } finally {
      setSaving(false);
    }
  }

  async function handleClearKey() {
    setSaving(true);
    setErr(null);
    try {
      const updated = await apiFetch<LlmSettingsState>("/settings/llm", {
        method: "POST",
        headers: adminHeaders,
        body: JSON.stringify({ clear_key: true }),
      });
      onUpdated(updated);
      onClose();
    } catch (e: any) {
      setErr(`Ошибка сброса ключа: ${e.message}`);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-sm p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg bg-white rounded-3xl border border-slate-200 shadow-2xl p-6 space-y-5"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-slate-900">
              Подключение API-ключа OpenRouter
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Ключ применяется мгновенно, без перезапуска сервера.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-slate-400 hover:text-slate-700 text-lg leading-none px-2 py-1"
          >
            ✕
          </button>
        </div>

        {configured && currentMasked && (
          <div className="flex items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900">
            <span className="inline-flex items-center gap-1.5 font-semibold">
              <ShieldCheckIcon className="w-4 h-4 text-emerald-600" />
              Активный ключ: <code className="font-mono">{currentMasked}</code>
            </span>
            <button
              type="button"
              onClick={handleClearKey}
              disabled={saving}
              className="text-rose-700 hover:underline font-semibold"
            >
              Удалить ключ
            </button>
          </div>
        )}

        {err && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
            {err}
          </div>
        )}

        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1.5">
              OPENROUTER_API_KEY
            </label>
            <div className="relative">
              <input
                type={showKey ? "text" : "password"}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={
                  configured
                    ? "Вставьте новый ключ, чтобы заменить текущий..."
                    : "sk-or-v1-..."
                }
                autoFocus
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 pr-20 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-teal-600"
              />
              <button
                type="button"
                onClick={() => setShowKey((v) => !v)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs font-medium text-slate-500 hover:text-slate-800 px-2 py-1"
              >
                {showKey ? "Скрыть" : "Показать"}
              </button>
            </div>
            <p className="text-[11px] text-slate-400 mt-1.5">
              Получить ключ: openrouter.ai/settings/keys (также поддерживаются VseGPT / ProxyAPI через Base URL ниже).
            </p>
          </div>

          <details className="rounded-2xl border border-slate-200 p-3.5 text-xs">
            <summary className="cursor-pointer font-semibold text-slate-700 select-none">
              Настройки моделей консилиума и Base URL (необязательно)
            </summary>
            <div className="mt-3 space-y-2.5">
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  API Base URL
                </label>
                <input
                  type="text"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    Эксперт 1
                  </label>
                  <input
                    type="text"
                    value={expert1}
                    onChange={(e) => setExpert1(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    Эксперт 2
                  </label>
                  <input
                    type="text"
                    value={expert2}
                    onChange={(e) => setExpert2(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    Эксперт 3
                  </label>
                  <input
                    type="text"
                    value={expert3}
                    onChange={(e) => setExpert3(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    Председатель (Синтезатор)
                  </label>
                  <input
                    type="text"
                    value={synthesizer}
                    onChange={(e) => setSynthesizer(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
              </div>
            </div>
          </details>

          <div className="flex items-center justify-end gap-2.5 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2.5 rounded-xl bg-slate-100 text-slate-700 text-sm font-medium hover:bg-slate-200"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={saving || (!apiKey.trim() && !configured)}
              className="px-5 py-2.5 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 disabled:opacity-50 shadow-sm"
            >
              {saving ? "Сохраняем..." : "Сохранить и включить ИИ"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
