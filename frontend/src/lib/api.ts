export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8100/api/v1";

export const APP_NAME =
  process.env.NEXT_PUBLIC_APP_NAME || "Что со мной?";

export interface MedicationItem {
  name: string;
  dosage: string;
  schedule: string;
}

export interface ProfileData {
  account_id: string;
  birth_year: number | null;
  age_range: string;
  sex: "female" | "male" | "other" | null;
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
  status_flag: "low" | "normal" | "high" | "critical";
  needs_confirmation: boolean;
  confirmed_by_user: boolean;
  observed_date: string;
}

export interface MedicalDoc {
  id: string;
  title: string;
  doc_type: string;
  lab_name: string | null;
  doc_date: string;
  scrubbed_text_preview: string;
  clinical_summary: string | null;
  pii_redacted_count: number;
  pii_redacted_types: string[];
  user_verified: boolean;
  biomarkers: BiomarkerItem[];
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
    status: string;
  }[];
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}
