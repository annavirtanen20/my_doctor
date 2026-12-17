"use client";

import React, { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import {
  AuthProviders,
  Me,
  authPost,
  errorText,
  saveSession,
} from "@/lib/auth";

interface Props {
  open: boolean;
  mode: "login" | "link";
  onClose: () => void;
  onDone: (me: Me) => void;
}

type Channel = "phone" | "email";

const OAUTH_STYLE: Record<string, { label: string; className: string; badge: string; badgeClass: string }> = {
  yandex: {
    label: "Войти с Яндекс ID",
    className: "bg-slate-900 text-white hover:bg-black",
    badge: "Я",
    badgeClass: "bg-[#FC3F1D] text-white",
  },
  vk: {
    label: "Войти с VK ID",
    className: "bg-[#0077FF] text-white hover:bg-[#0068e0]",
    badge: "VK",
    badgeClass: "bg-white text-[#0077FF]",
  },
  google: {
    label: "Войти через Google",
    className: "bg-white text-slate-800 border border-slate-300 hover:bg-slate-50",
    badge: "G",
    badgeClass: "bg-slate-100 text-slate-700",
  },
};

export function LoginSheet({ open, mode, onClose, onDone }: Props) {
  const [providers, setProviders] = useState<AuthProviders | null>(null);
  const [channel, setChannel] = useState<Channel>("phone");
  const [target, setTarget] = useState("");
  const [step, setStep] = useState<"choose" | "code">("choose");
  const [challenge, setChallenge] = useState<{ id: string; hint: string; devCode?: string } | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resendIn, setResendIn] = useState(0);
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setStep("choose");
    setError(null);
    setCode("");
    apiFetch<AuthProviders>("/auth/providers")
      .then((p) => {
        setProviders(p);
        if (!p.phone && p.email) setChannel("email");
      })
      .catch(() => setProviders({ oauth: [], email: false, phone: false, dev_codes: false }));
  }, [open]);

  useEffect(() => {
    if (resendIn <= 0) return;
    const t = setTimeout(() => setResendIn((s) => s - 1), 1000);
    return () => clearTimeout(t);
  }, [resendIn]);

  useEffect(() => {
    if (step === "code") codeRef.current?.focus();
  }, [step]);

  if (!open) return null;

  async function startOAuth(provider: string) {
    setBusy(true);
    setError(null);
    try {
      const res = await authPost<{ authorize_url: string }>(`/auth/oauth/${provider}/start`, { mode });
      window.location.href = res.authorize_url;
    } catch (err) {
      setError(errorText(err, "Не получилось открыть вход. Попробуйте ещё раз."));
      setBusy(false);
    }
  }

  async function sendCode(e?: React.FormEvent) {
    e?.preventDefault();
    if (!target.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await authPost<{ challenge_id: string; hint: string; resend_in: number; dev_code?: string }>(
        "/auth/otp/start",
        { channel, target, mode }
      );
      setChallenge({ id: res.challenge_id, hint: res.hint, devCode: res.dev_code });
      setResendIn(res.resend_in);
      setCode("");
      setStep("code");
    } catch (err) {
      setError(errorText(err, "Не получилось отправить код. Проверьте данные и попробуйте ещё раз."));
    } finally {
      setBusy(false);
    }
  }

  async function verifyCode(e: React.FormEvent) {
    e.preventDefault();
    if (!challenge || code.replace(/\D/g, "").length < 6) return;
    setBusy(true);
    setError(null);
    try {
      const me = await authPost<Me>("/auth/otp/verify", { challenge_id: challenge.id, code });
      saveSession(me);
      onDone(me);
    } catch (err) {
      setError(errorText(err, "Код не подошёл. Попробуйте ещё раз."));
    } finally {
      setBusy(false);
    }
  }

  const oauth = providers?.oauth ?? [];
  const otpAvailable = providers ? providers.phone || providers.email : false;
  const nothingConfigured = providers !== null && oauth.length === 0 && !otpAvailable;

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/50 flex items-end sm:items-center justify-center"
      role="dialog"
      aria-modal="true"
      aria-labelledby="login-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full sm:max-w-md bg-white rounded-t-3xl sm:rounded-3xl p-5 sm:p-7 pb-[max(1.25rem,env(safe-area-inset-bottom))] space-y-5 max-h-[92vh] overflow-y-auto">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="login-title" className="text-xl font-extrabold text-slate-900">
              {mode === "link" ? "Добавить способ входа" : "Вход"}
            </h2>
            <p className="text-sm text-slate-600 mt-1">
              {mode === "link"
                ? "Чтобы войти, даже если один способ станет недоступен."
                : "Чтобы данные не пропали при смене телефона или очистке браузера. Всё, что уже есть на этом устройстве, останется с вами."}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Закрыть"
            className="min-w-[44px] min-h-[44px] rounded-full text-slate-500 hover:bg-slate-100 text-2xl leading-none"
          >
            ×
          </button>
        </div>

        {step === "choose" && (
          <>
            {oauth.length > 0 && (
              <div className="space-y-2.5">
                {oauth.map((p) => {
                  const st = OAUTH_STYLE[p];
                  return (
                    <button
                      key={p}
                      type="button"
                      disabled={busy}
                      onClick={() => startOAuth(p)}
                      className={`w-full min-h-[52px] rounded-2xl px-4 inline-flex items-center justify-center gap-3 text-base font-semibold transition disabled:opacity-60 ${st.className}`}
                    >
                      <span
                        aria-hidden="true"
                        className={`w-7 h-7 rounded-full inline-flex items-center justify-center text-xs font-extrabold ${st.badgeClass}`}
                      >
                        {st.badge}
                      </span>
                      {mode === "link" ? st.label.replace(/^Войти (с|через)/, "Привязать") : st.label}
                    </button>
                  );
                })}
              </div>
            )}

            {oauth.length > 0 && otpAvailable && (
              <div className="flex items-center gap-3 text-xs text-slate-500">
                <span className="flex-1 h-px bg-slate-200" />
                или по коду
                <span className="flex-1 h-px bg-slate-200" />
              </div>
            )}

            {otpAvailable && (
              <form onSubmit={sendCode} className="space-y-3">
                {providers?.phone && providers?.email && (
                  <div className="grid grid-cols-2 gap-1 p-1 bg-slate-100 rounded-xl" role="tablist">
                    {(["phone", "email"] as Channel[]).map((c) => (
                      <button
                        key={c}
                        type="button"
                        role="tab"
                        aria-selected={channel === c}
                        onClick={() => {
                          setChannel(c);
                          setTarget("");
                          setError(null);
                        }}
                        className={`min-h-[44px] rounded-lg text-sm font-semibold ${
                          channel === c ? "bg-white shadow-sm text-slate-900" : "text-slate-600"
                        }`}
                      >
                        {c === "phone" ? "Телефон" : "Почта"}
                      </button>
                    ))}
                  </div>
                )}
                <label className="block">
                  <span className="block text-sm font-semibold text-slate-700 mb-1.5">
                    {channel === "phone" ? "Номер телефона" : "Электронная почта"}
                  </span>
                  <input
                    type={channel === "phone" ? "tel" : "email"}
                    inputMode={channel === "phone" ? "tel" : "email"}
                    autoComplete={channel === "phone" ? "tel" : "email"}
                    placeholder={channel === "phone" ? "+7 912 345-67-89" : "you@example.ru"}
                    value={target}
                    onChange={(e) => setTarget(e.target.value)}
                    className="w-full min-h-[48px] rounded-xl border border-slate-300 px-3.5 text-base"
                  />
                </label>
                <button
                  type="submit"
                  disabled={busy || !target.trim()}
                  className="w-full min-h-[52px] rounded-2xl bg-teal-700 text-white text-base font-semibold hover:bg-teal-800 disabled:opacity-50"
                >
                  {channel === "phone" ? "Получить код по SMS" : "Получить код на почту"}
                </button>
              </form>
            )}

            {nothingConfigured && (
              <p className="text-sm text-slate-600 bg-slate-50 rounded-xl p-3">
                Вход пока не подключён. Ваши данные сохраняются на этом устройстве.
              </p>
            )}
          </>
        )}

        {step === "code" && challenge && (
          <form onSubmit={verifyCode} className="space-y-3">
            <p className="text-sm text-slate-700">
              Отправили код на <span className="font-semibold">{challenge.hint}</span>.{" "}
              <button
                type="button"
                className="text-teal-800 font-semibold underline underline-offset-2"
                onClick={() => setStep("choose")}
              >
                Изменить
              </button>
            </p>
            {challenge.devCode && (
              <p className="text-xs text-amber-900 bg-amber-50 border border-amber-200 rounded-xl p-2.5">
                Режим разработки, SMS и письма не отправляются. Код: <b className="font-mono">{challenge.devCode}</b>
              </p>
            )}
            <input
              ref={codeRef}
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              placeholder="••••••"
              aria-label="Код из сообщения"
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
              className="w-full min-h-[56px] rounded-xl border border-slate-300 px-3.5 text-center text-2xl font-mono tracking-[0.5em]"
            />
            <button
              type="submit"
              disabled={busy || code.length < 6}
              className="w-full min-h-[52px] rounded-2xl bg-teal-700 text-white text-base font-semibold hover:bg-teal-800 disabled:opacity-50"
            >
              {mode === "link" ? "Привязать" : "Войти"}
            </button>
            <button
              type="button"
              disabled={busy || resendIn > 0}
              onClick={() => sendCode()}
              className="w-full min-h-[44px] text-sm font-semibold text-teal-800 disabled:text-slate-400"
            >
              {resendIn > 0 ? `Отправить ещё раз через ${resendIn} с` : "Отправить код ещё раз"}
            </button>
          </form>
        )}

        {error && (
          <p role="alert" className="text-sm text-rose-800 bg-rose-50 border border-rose-200 rounded-xl p-3">
            {error}
          </p>
        )}

        <p className="text-xs text-slate-500">
          Мы не храним ваше имя, почту и номер телефона: только зашифрованный отпечаток, по которому узнаём вас при
          следующем входе.
        </p>
      </div>
    </div>
  );
}
