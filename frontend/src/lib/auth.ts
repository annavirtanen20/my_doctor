// Сессия устройства. Токен хранится в localStorage этого браузера; на сервере лежит только его хэш.
import { API_BASE } from "./api";

const TOKEN_KEY = "chtosomnoy_session_token";
const LEGACY_ACCOUNT_KEY = "zeropii_account_id"; // анонимный номер до появления входа
// Гостевая сессия этого браузера, пока человек вошёл в свой аккаунт. После выхода возвращаемся к ней.
const GUEST_TOKEN_KEY = "web_doctor_guest_token";
const GUEST_SHEET_NAME_KEY = "web_doctor_guest_sheet_name";

/** ФИО на листе врача хранится только в этом браузере (и в #-части ссылки), на сервер не уходит. */
export const SHEET_NAME_KEY = "web_doctor_sheet_patient_name";
/** Какие разделы скрыты на листе врача: только до закрытия вкладки. */
export const SHEET_HIDDEN_KEY = "web_doctor_sheet_hidden";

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
  /** Вошли в существующий аккаунт: гостевая сессия осталась отдельно */
  guest_session_kept?: boolean;
  /** ...и в ней есть данные, которые в аккаунт не добавлены */
  guest_data_left?: boolean;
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

/** Одна и та же строка для всех способов входа (почта, SMS, Яндекс, VK). */
export function loginNotice(me: Me): string {
  return me.guest_data_left
    ? "Вы вошли. Загруженное без входа в медкарту не добавлено."
    : "Вы вошли. Теперь данные не потеряются при смене телефона.";
}

function setOrRemove(key: string, value: string | null): void {
  if (value) window.localStorage.setItem(key, value);
  else window.localStorage.removeItem(key);
}

// Скрытые гостем разделы (например, аллергии) не должны молча пропасть с листа владельца аккаунта
function forgetHiddenSections(): void {
  try {
    window.sessionStorage.removeItem(SHEET_HIDDEN_KEY);
  } catch {
    // нет доступа к sessionStorage
  }
}

/** Откладывает гостевую сессию и ФИО с гостевого листа: в аккаунте их быть не должно. */
function stashGuest(): void {
  const token = getToken();
  if (!token) return;
  window.localStorage.setItem(GUEST_TOKEN_KEY, token);
  setOrRemove(GUEST_SHEET_NAME_KEY, window.localStorage.getItem(SHEET_NAME_KEY));
  window.localStorage.removeItem(SHEET_NAME_KEY);
  forgetHiddenSections();
}

/** Возвращает отложенную гостевую сессию или null, если её нет или она истекла. */
async function restoreGuest(): Promise<Me | null> {
  const token = window.localStorage.getItem(GUEST_TOKEN_KEY);
  if (!token) return null;
  const res = await fetch(`${API_BASE}/auth/me`, { headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok && res.status !== 401) throw new Error(`HTTP ${res.status}`);
  const me = res.ok ? ((await res.json()) as Me) : null;
  if (me) {
    saveSession({ ...me, token });
    setOrRemove(SHEET_NAME_KEY, window.localStorage.getItem(GUEST_SHEET_NAME_KEY));
    forgetHiddenSections();
  }
  window.localStorage.removeItem(GUEST_TOKEN_KEY);
  window.localStorage.removeItem(GUEST_SHEET_NAME_KEY);
  return me;
}

export function saveSession(me: Me): void {
  if (me.guest_session_kept) stashGuest();
  if (me.token) window.localStorage.setItem(TOKEN_KEY, me.token);
  window.localStorage.setItem(LEGACY_ACCOUNT_KEY, me.account_id);
}

export function clearSession(): void {
  window.localStorage.removeItem(TOKEN_KEY);
  // старый номер больше не нужен: дальше либо отложенная гостевая сессия, либо чистый лист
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

/** Текущая сессия; если её нет — отложенная гостевая; если нет и её — новая анонимная. */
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
    const guest = await restoreGuest();
    if (guest) return guest;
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
