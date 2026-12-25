import type { ConsiliumAttachment } from "@/lib/api";

/**
 * Черновик текущего обращения. Только sessionStorage, не localStorage:
 * медданные не должны оставаться на чужом компьютере после закрытия вкладки.
 * Переживает переключение на лист для врача (/doctor/preview) и перезагрузку страницы.
 */
const KEY = "web_doctor_consult_draft";

export interface SavedAttachment {
  label: string;
  shape: "tile" | "chip";
  data: ConsiliumAttachment;
}

export interface ConsultDraft {
  v: 1;
  accountId: string;
  savedAt: number;
  complaints: string;
  subject: "self" | "other";
  /** «loading» не сохраняем: после перезагрузки запрос уже не идёт, возвращаем к ответам */
  stage: "input" | "interview" | "review" | "result";
  questions: string[];
  answers: Record<string, string>;
  qIndex: number;
  /** Разбор на экране результата: сам результат лежит в «Мои разборы», храним только id */
  sessionId: string | null;
  viewingPast: boolean;
  attachments: SavedAttachment[];
}

export function loadDraft(accountId: string): ConsultDraft | null {
  if (typeof window === "undefined" || !accountId) return null;
  try {
    const raw = window.sessionStorage.getItem(KEY);
    if (!raw) return null;
    const d = JSON.parse(raw) as ConsultDraft;
    if (d?.v !== 1 || d.accountId !== accountId) {
      window.sessionStorage.removeItem(KEY);
      return null;
    }
    return d;
  } catch {
    return null;
  }
}

export function saveDraft(d: ConsultDraft): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(d));
  } catch {
    // Не хватило места (фото): сохраняем без вложений, текст и ответы важнее
    try {
      window.sessionStorage.setItem(KEY, JSON.stringify({ ...d, attachments: [] }));
    } catch {
      // sessionStorage недоступен (приватный режим): черновик живёт только до перезагрузки
    }
  }
}

export function clearDraft(): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(KEY);
  } catch {
    // нет доступа к sessionStorage
  }
}

/** Есть ли в черновике что-то, что жалко потерять. */
export function draftHasContent(d: ConsultDraft | null): boolean {
  if (!d) return false;
  if (d.stage === "result") return !!d.sessionId;
  return !!d.complaints.trim() || d.attachments.length > 0 || Object.values(d.answers).some((a) => a.trim());
}
