// Сессия устройства. Токен хранится в localStorage этого браузера; на сервере лежит только его хэш.
import { API_BASE } from "./api";

const TOKEN_KEY = "chtosomnoy_session_token";
const LEGACY_ACCOUNT_KEY = "zeropii_account_id"; // анонимный номер до появления входа

export interface LoginMethod {
  id: string;
  provider: "yandex" | "vk" | "google" | "email" | "phone";
  title: string;
  hint: string | null;
  created_at: string;
}

export interface Me {
  account_id: string;
  is_anonymous: boolean;
  session_expires_at: string;
  methods: LoginMethod[];
  token?: string;
  merged_anonymous_data?: boolean;
}

export interface AuthProviders {
  oauth: ("yandex" | "vk" | "google")[];
  email: boolean;
  phone: boolean;
  dev_codes: boolean;
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function saveSession(me: Me): void {
  if (me.token) window.localStorage.setItem(TOKEN_KEY, me.token);
  window.localStorage.setItem(LEGACY_ACCOUNT_KEY, me.account_id);
}

export function clearSession(): void {
  window.localStorage.removeItem(TOKEN_KEY);
  // старый номер больше не нужен: следующий анонимный вход начнётся с чистого листа
  window.localStorage.removeItem(LEGACY_ACCOUNT_KEY);
}

async function rawPost<T>(path: string, body: unknown, token?: string | null): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body ?? {}),
  });
  if (!res.ok) throw new Error((await res.text()) || `HTTP ${res.status}`);
  return res.json() as Promise<T>;
}

let pending: Promise<Me> | null = null;

/** Возвращает текущую сессию; если её нет — создаёт анонимную (и забирает старые данные этого браузера). */
export function ensureSession(): Promise<Me> {
  if (pending) return pending;
  pending = (async () => {
    const token = getToken();
    if (token) {
      const res = await fetch(`${API_BASE}/auth/me`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) return (await res.json()) as Me;
      if (res.status !== 401) throw new Error(`HTTP ${res.status}`);
      window.localStorage.removeItem(TOKEN_KEY);
    }
    const legacy = window.localStorage.getItem(LEGACY_ACCOUNT_KEY);
    const me = await rawPost<Me>("/auth/anonymous", { legacy_account_id: legacy });
    saveSession(me);
    return me;
  })().finally(() => {
    pending = null;
  });
  return pending;
}

export function authPost<T>(path: string, body?: unknown): Promise<T> {
  return rawPost<T>(path, body, getToken());
}

/** Понятный текст ошибки из ответа FastAPI ({"detail": "..."}). */
export function errorText(err: unknown, fallback: string): string {
  const msg = err instanceof Error ? err.message : "";
  try {
    const parsed = JSON.parse(msg);
    if (typeof parsed.detail === "string") return parsed.detail;
  } catch {
    // не JSON
  }
  return fallback;
}

export const PROVIDER_LABEL: Record<string, string> = {
  yandex: "Яндекс ID",
  vk: "VK ID",
  google: "Google",
  email: "Почта",
  phone: "Телефон",
};
