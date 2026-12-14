from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Account(Base):
    """
    Zero-PII Account:
    Хранит ТОЛЬКО псевдонимный UUID, опциональный хэш логина/почты, год рождения и биологический пол.
    ФИО, паспорт, СНИЛС, ОМС, точная дата рождения и адрес НЕ собираются и НЕ хранятся.
    """

    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    login_hash: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True, index=True)
    birth_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sex: Mapped[str | None] = mapped_column(String(16), nullable=True)  # "female" | "male" | "other"
    blood_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    height_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)

    chronic_conditions: Mapped[list[str]] = mapped_column(JSON, default=list)
    allergies: Mapped[list[str]] = mapped_column(JSON, default=list)
    surgeries: Mapped[list[str]] = mapped_column(JSON, default=list)
    current_medications: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    family_history: Mapped[list[str]] = mapped_column(JSON, default=list)
    emergency_contact_note: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Сжатый клинический срез пациента (Patient State Snapshot) для экономии токенов консилиума
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    documents: Mapped[list[MedicalDocument]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    biomarkers: Mapped[list[BiomarkerObservation]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    share_links: Mapped[list[DoctorShareLink]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    consilium_sessions: Mapped[list[ConsiliumSession]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class MedicalDocument(Base):
    """Очищенный от ФИО и прямых ПДн медицинский документ (лабораторный бланк или выписка)."""

    __tablename__ = "medical_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    doc_type: Mapped[str] = mapped_column(String(50), default="lab_report")  # lab_report | discharge | imaging_text
    lab_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    doc_date: Mapped[str] = mapped_column(String(32))  # YYYY-MM-DD
    scrubbed_text: Mapped[str] = mapped_column(Text)
    clinical_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    pii_redacted_count: Mapped[int] = mapped_column(Integer, default=0)
    pii_redacted_types: Mapped[list[str]] = mapped_column(JSON, default=list)
    user_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    account: Mapped[Account] = relationship(back_populates="documents")
    biomarkers: Mapped[list[BiomarkerObservation]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class BiomarkerObservation(Base):
    """Нормализованный показатель лабораторного анализа с сохранением оригинальных единиц и референсов."""

    __tablename__ = "biomarker_observations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("medical_documents.id", ondelete="CASCADE"), index=True)

    canonical_code: Mapped[str] = mapped_column(String(64), index=True)  # e.g. FERRITIN, TSH, VIT_D
    display_name: Mapped[str] = mapped_column(String(160))
    raw_name: Mapped[str] = mapped_column(String(200))

    raw_value: Mapped[float] = mapped_column(Float)
    raw_unit: Mapped[str] = mapped_column(String(48))
    normalized_value: Mapped[float] = mapped_column(Float)
    normalized_unit: Mapped[str] = mapped_column(String(48))

    ref_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    ref_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    status_flag: Mapped[str] = mapped_column(String(24), default="normal")  # low | normal | high | critical
    needs_confirmation: Mapped[bool] = mapped_column(Boolean, default=False)
    confirmed_by_user: Mapped[bool] = mapped_column(Boolean, default=False)
    observed_date: Mapped[str] = mapped_column(String(32), index=True)

    account: Mapped[Account] = relationship(back_populates="biomarkers")
    document: Mapped[MedicalDocument] = relationship(back_populates="biomarkers")


class DoctorShareLink(Base):
    """
    Временная ссылка / QR для врача (Doctor View / ICE).
    ВАЖНО (Письмо Росздравнадзора № 02И-297/20): не передаёт врачу выводы ИИ-консилиума,
    показывает только структурированные объективные факты из архива пациента.
    """

    __tablename__ = "doctor_share_links"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(24), default="doctor_view")  # doctor_view | emergency_ice
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    views_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    account: Mapped[Account] = relationship(back_populates="share_links")


class ConsiliumSession(Base):
    """Журнал сессий ИИ-консилиума и клинического аудита (Clinical QA)."""

    __tablename__ = "consilium_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    request_uuid: Mapped[str] = mapped_column(String(36), default=new_uuid, index=True)

    complaints: Mapped[str] = mapped_column(Text)
    clarifications: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    red_flag_triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    red_flag_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    anonymized_case_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    expert_opinions_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    synthesis_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    models_used: Mapped[list[str]] = mapped_column(JSON, default=list)
    post_filter_modified: Mapped[bool] = mapped_column(Boolean, default=False)

    user_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_feedback_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    account: Mapped[Account] = relationship(back_populates="consilium_sessions")
