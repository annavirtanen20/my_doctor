export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8100/api/v1";

export const APP_NAME =
  process.env.NEXT_PUBLIC_APP_NAME || "web-doctor";

export interface MedicationItem {
  name: string;
  dosage: string;
  schedule: string;
}

/** Ответ пациента по полю анкеты. unknown — не заполнено (пустой список ещё не значит «нет»). */
export type AnswerStatus = "unknown" | "none" | "listed" | "dont_know";
export type AnswerStatusInput = Exclude<AnswerStatus, "listed">;

export interface ProfileData {
  account_id: string;
  birth_year: number | null;
  age_range: string;
  sex: "female" | "male" | null;
  blood_type: string | null;
  height_cm: number | null;
  weight_kg: number | null;
  bmi: number | null;
  chronic_conditions: string[];
  allergies: string[];
  surgeries: string[];
  current_medications: MedicationItem[];
  family_history: string[];
  emergency_contact_note: string | null;
  allergies_status?: AnswerStatus;
  chronic_status?: AnswerStatus;
  medications_status?: AnswerStatus;
}

export interface BiomarkerItem {
  id: string;
  canonical_code: string;
  display_name: string;
  raw_name: string;
  raw_value: number;
  raw_unit: string;
  normalized_value: number;
  normalized_unit: string;
  ref_low: number | null;
  ref_high: number | null;
  /** Качественный тест («отрицательный») — тогда числа в raw_value нет */
  value_text?: string | null;
  status_flag: "low" | "normal" | "high" | "critical" | "abnormal" | "unknown";
  needs_confirmation: boolean;
  confirmed_by_user: boolean;
  observed_date: string;
}

export interface MedicalDoc {
  id: string;
  title: string;
  /** lab_report — анализы; imaging_text — УЗИ, МРТ, КТ, ЭКГ…; discharge — выписка, консультация */
  doc_type: "lab_report" | "imaging_text" | "discharge" | string;
  lab_name: string | null;
  doc_date: string;
  /** «УЗИ», «МРТ», «ЭКГ»… для протоколов исследований */
  study_label?: string | null;
  scrubbed_text_preview: string;
  clinical_summary: string | null;
  pii_redacted_count: number;
  pii_redacted_types: string[];
  user_verified: boolean;
  biomarkers: BiomarkerItem[];
}

/** Подпись типа документа для карточки */
export function docKindLabel(doc: MedicalDoc): string {
  if (doc.doc_type === "imaging_text") return doc.study_label || "Исследование";
  if (doc.doc_type === "discharge") return "Выписка / заключение врача";
  return "Анализы";
}

export function isConclusionDoc(doc: MedicalDoc): boolean {
  return doc.doc_type === "imaging_text" || doc.doc_type === "discharge";
}

export interface TrendSeries {
  code: string;
  name: string;
  unit: string;
  ref_low: number | null;
  ref_high: number | null;
  points: {
    id: string;
    date: string;
    value: number;
    raw_value: number;
    raw_unit: string;
    value_text?: string | null;
    status: string;
  }[];
}

/** Время свёртывания хранится в секундах, а показывается как на бланке: 75 → «1:15». */
export const TIME_UNIT = "мин:сек";

export function formatTime(seconds: number): string {
  const total = Math.round(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function sessionHeader(): Record<string, string> {
  if (typeof window === "undefined") return {};
  const token = window.localStorage.getItem("chtosomnoy_session_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
  retried = false
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...sessionHeader(),
      ...(init?.headers || {}),
    },
  });
  // Сессия истекла или вышли на другом устройстве: заводим новую и повторяем запрос один раз.
  // Админка (/settings) и сами запросы входа (/auth) не повторяются.
  if (
    res.status === 401 &&
    !retried &&
    !path.startsWith("/settings") &&
    !path.startsWith("/auth")
  ) {
    const { ensureSession } = await import("./auth");
    window.localStorage.removeItem("chtosomnoy_session_token");
    await ensureSession();
    window.dispatchEvent(new Event("chtosomnoy:session-changed"));
    return apiFetch<T>(path, init, true);
  }
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

/** Вложение к жалобе, уже обезличенное сервером (POST /consilium/attachments). */
export type ConsiliumAttachment =
  | {
      kind: "image";
      name: string;
      mime: string;
      data_base64: string;
      width: number;
      height: number;
    }
  | {
      kind: "document";
      name: string;
      text: string;
      truncated: boolean;
      pii_redacted_count: number;
    };

/** Достаёт понятное пользователю сообщение из ошибки apiFetch ({"detail": "..."}). */
export function apiErrorMessage(err: unknown, fallback: string): string {
  const raw = err instanceof Error ? err.message : "";
  try {
    const parsed = JSON.parse(raw);
    if (typeof parsed?.detail === "string") return parsed.detail;
  } catch {
    // не JSON
  }
  return fallback;
}
