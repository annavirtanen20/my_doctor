from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.services.profile_fields import normalize_blood_type, normalize_sex


class MedicationItem(BaseModel):
    name: str = Field(..., description="Название препарата / МНН")
    dosage: str = Field(default="", description="Текущая дозировка со слов пациента")
    schedule: str = Field(default="", description="Режим приёма")


AnswerStatusIn = Literal["unknown", "none", "dont_know"]
AnswerStatus = Literal["unknown", "none", "listed", "dont_know"]


class ProfileUpsertRequest(BaseModel):
    """Частичное обновление анкеты: не присланное поле не меняется, [] или null очищают его."""

    account_id: str | None = None
    birth_year: int | None = Field(default=None, ge=1910, le=2026)
    sex: Literal["female", "male"] | None = None
    blood_type: str | None = Field(default=None, max_length=32)
    height_cm: float | None = Field(default=None, ge=30, le=260)
    weight_kg: float | None = Field(default=None, ge=2, le=400)
    chronic_conditions: list[str] | None = None
    allergies: list[str] | None = None
    surgeries: list[str] | None = None
    current_medications: list[MedicationItem] | None = None
    family_history: list[str] | None = None
    emergency_contact_note: str | None = None
    # «Нет» / «Не знаю» для пустых списков. Не прислано — статус не меняется.
    allergies_status: AnswerStatusIn | None = None
    chronic_status: AnswerStatusIn | None = None
    medications_status: AnswerStatusIn | None = None

    @field_validator("sex", mode="before")
    @classmethod
    def _sex(cls, v: object) -> object:
        # Вариант «Другой» убран из анкеты: старые клиенты, приславшие «other», получают «не указан».
        return None if v in ("other", "") else v

    @field_validator("blood_type", mode="after")
    @classmethod
    def _blood_type(cls, v: str | None) -> str | None:
        return normalize_blood_type(v)


class ProfileResponse(BaseModel):
    account_id: str
    birth_year: int | None
    age_range: str
    sex: str | None
    blood_type: str | None
    height_cm: float | None
    weight_kg: float | None
    bmi: float | None
    chronic_conditions: list[str]
    allergies: list[str]
    surgeries: list[str]
    current_medications: list[dict[str, Any]]
    family_history: list[str]
    emergency_contact_note: str | None
    allergies_status: AnswerStatus = "unknown"
    chronic_status: AnswerStatus = "unknown"
    medications_status: AnswerStatus = "unknown"
    snapshot_json: dict[str, Any]


class BiomarkerOut(BaseModel):
    id: str
    canonical_code: str
    display_name: str
    raw_name: str
    raw_value: float
    raw_unit: str
    normalized_value: float
    normalized_unit: str
    ref_low: float | None
    ref_high: float | None
    value_text: str | None = None
    status_flag: str
    needs_confirmation: bool
    confirmed_by_user: bool
    observed_date: str


class DocumentOut(BaseModel):
    id: str
    title: str
    doc_type: str
    lab_name: str | None
    doc_date: str
    study_label: str | None = None  # «УЗИ», «МРТ», «ЭКГ»… для протоколов исследований
    scrubbed_text_preview: str
    clinical_summary: str | None
    pii_redacted_count: int
    pii_redacted_types: list[str]
    user_verified: bool
    biomarkers: list[BiomarkerOut]


class TextDocumentIngestRequest(BaseModel):
    account_id: str | None = None  # устарело: аккаунт берётся из сессии
    title: str = "Бланк анализа / Выписка"
    # auto: тип определяется по тексту (анализ / исследование / выписка)
    doc_type: Literal["auto", "lab_report", "discharge", "imaging_text"] = "auto"
    doc_date: str | None = None
    raw_text: str


class BiomarkerConfirmItem(BaseModel):
    biomarker_id: str
    corrected_value: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    corrected_text: str | None = Field(default=None, max_length=80)  # для качественных тестов
    # Норма в единицах бланка. Меняется, только если поле прислано; null — нормы на бланке нет
    corrected_ref_low: float | None = Field(default=None, allow_inf_nan=False)
    corrected_ref_high: float | None = Field(default=None, allow_inf_nan=False)
    confirmed: bool = True
    # Показателя нет на бланке: строка распознана по ошибке, убираем её
    remove: bool = False


class DocumentConfirmRequest(BaseModel):
    items: list[BiomarkerConfirmItem]


# Разделы листа для врача, которые пациент может не включать перед печатью или отправкой
SheetSection = Literal["complaint", "answers", "allergies", "medications", "labs"]


class DoctorShareCreateRequest(BaseModel):
    account_id: str | None = None  # устарело: аккаунт берётся из сессии
    mode: Literal["doctor_view", "emergency_ice"] = "doctor_view"
    ttl_minutes: int = Field(default=60, ge=15, le=10080)
    # Текущее обращение для листа: жалоба и ответы пациента (без выводов ИИ)
    consilium_session_id: str | None = Field(default=None, max_length=36)
    hidden_sections: list[SheetSection] = Field(default_factory=list)


class DoctorShareOut(BaseModel):
    token: str
    mode: str
    expires_at: datetime
    share_path: str


class ConsiliumAttachment(BaseModel):
    """Вложение к жалобе, уже обезличенное сервером (POST /consilium/attachments)."""

    kind: Literal["image", "document"]
    name: str = Field(default="", max_length=200)
    # image: JPEG без метаданных в base64 (~1600 px по длинной стороне)
    data_base64: str | None = Field(default=None, max_length=3_000_000)
    # document: текст из PDF/TXT после PII-фильтра
    text: str | None = Field(default=None, max_length=8000)


class InterviewRequest(BaseModel):
    account_id: str | None = None  # устарело: аккаунт берётся из сессии
    complaints: str = Field(..., min_length=3)
    attachments: list[ConsiliumAttachment] = Field(default_factory=list, max_length=5)
    # Для другого человека медкарта владельца аккаунта в опрос не идёт
    subject: Literal["self", "other"] = "self"


class InterviewResponse(BaseModel):
    red_flag_triggered: bool
    red_flag: dict[str, Any] | None = None
    questions: list[str] = Field(default_factory=list)


class ConsiliumRunRequest(BaseModel):
    account_id: str | None = None  # устарело: аккаунт берётся из сессии
    complaints: str = Field(..., min_length=3)
    clarifications: dict[str, str] = Field(default_factory=dict)
    attachments: list[ConsiliumAttachment] = Field(default_factory=list, max_length=5)
    # Для кого разбор: для другого человека — не попадает в историю владельца аккаунта
    subject: Literal["self", "other"] = "self"


class OutcomeRequest(BaseModel):
    """«Чем закончилось?»: пустая строка стирает запись."""

    note: str = Field(default="", max_length=2000)


class FeedbackRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    note: str | None = None
