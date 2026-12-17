"use client";

import React, { useState } from "react";
import { apiFetch } from "@/lib/api";
import { Me, errorText } from "@/lib/auth";
import { ShieldCheckIcon } from "@/components/Icons";

interface Props {
  me: Me | null;
  onLogin: () => void;
  onLink: () => void;
  onLogout: (everywhere: boolean) => void;
  onChanged: (me: Me) => void;
}

/** «Вход и безопасность» в профиле: статус, способы входа, выход. */
export function AccountCard({ me, onLogin, onLink, onLogout, onChanged }: Props) {
  const [error, setError] = useState<string | null>(null);

  async function unlink(id: string) {
    setError(null);
    try {
      const updated = await apiFetch<Me>(`/auth/methods/${id}`, { method: "DELETE" });
      onChanged(updated);
    } catch (err) {
      setError(errorText(err, "Не получилось отвязать способ входа."));
    }
  }

  if (!me) return null;

  return (
    <section className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm space-y-4">
      <div className="flex items-center gap-2.5">
        <ShieldCheckIcon className="w-5 h-5 text-teal-700" />
        <h2 className="text-lg font-bold text-slate-900">Вход и безопасность</h2>
      </div>

      {me.is_anonymous ? (
        <div className="space-y-3">
          <p className="text-sm text-slate-700">
            Вы не вошли. Данные хранятся только для этого браузера: если очистить его или сменить телефон, они
            пропадут.
          </p>
          <button
            type="button"
            onClick={onLogin}
            className="w-full sm:w-auto min-h-[48px] px-5 rounded-2xl bg-teal-700 text-white text-base font-semibold hover:bg-teal-800"
          >
            Войти и сохранить данные
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-slate-700">Вы вошли. Способы входа в этот аккаунт:</p>
          <ul className="divide-y divide-slate-100 border border-slate-200 rounded-2xl">
            {me.methods.map((m) => (
              <li key={m.id} className="flex items-center justify-between gap-3 px-4 py-3">
                <div>
                  <p className="text-sm font-semibold text-slate-900">{m.title}</p>
                  {m.hint && <p className="text-xs text-slate-500">{m.hint}</p>}
                </div>
                {me.methods.length > 1 && (
                  <button
                    type="button"
                    onClick={() => unlink(m.id)}
                    className="min-h-[40px] px-3 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100"
                  >
                    Отвязать
                  </button>
                )}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2.5">
            <button
              type="button"
              onClick={onLink}
              className="min-h-[44px] px-4 rounded-xl bg-teal-50 border border-teal-200 text-teal-900 text-sm font-semibold hover:bg-teal-100"
            >
              Добавить способ входа
            </button>
            <button
              type="button"
              onClick={() => onLogout(false)}
              className="min-h-[44px] px-4 rounded-xl bg-slate-100 border border-slate-200 text-slate-800 text-sm font-semibold hover:bg-slate-200"
            >
              Выйти
            </button>
            <button
              type="button"
              onClick={() => onLogout(true)}
              className="min-h-[44px] px-4 rounded-xl bg-white border border-slate-200 text-slate-700 text-sm font-semibold hover:bg-slate-50"
            >
              Выйти на всех устройствах
            </button>
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm text-rose-800">
          {error}
        </p>
      )}
    </section>
  );
}
