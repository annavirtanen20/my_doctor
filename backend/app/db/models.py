from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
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
    # Ответ пациента по трём полям: пустой список сам по себе не значит «нет».
    # unknown — не заполнено, none — «нет», dont_know — «не знаю». «listed» вычисляется по списку.
    allergies_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    chronic_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    medications_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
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
    auth_identities: Mapped[list[AuthIdentity]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    auth_sessions: Mapped[list[AuthSession]] = relationship(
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
    # Качественный результат («отрицательный») или значение-не-число; тогда raw/normalized_value = 0
    value_text: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status_flag: Mapped[str] = mapped_column(String(24), default="normal")  # low | normal | high | critical | abnormal | unknown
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
    # Текущее обращение на листе (жалоба и ответы пациента, без выводов ИИ) и скрытые разделы
    consilium_session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    hidden_sections: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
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
    # Для кого разбор: "self" — для владельца аккаунта, "other" — для другого человека
    # (такой разбор не входит в историю владельца). NULL — разборы, сделанные до появления вопроса.
    subject: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # «Чем закончилось?» со слов пользователя, только обезличенная версия
    outcome_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    account: Mapped[Account] = relationship(back_populates="consilium_sessions")


# ============================ Вход пользователей ============================
# Zero-PII: ни почта, ни телефон, ни id во внешнем сервисе не хранятся в открытом виде.
# В базе только HMAC-SHA256 с секретом AUTH_PEPPER, который лежит вне базы.


class AuthIdentity(Base):
    """Способ входа, привязанный к аккаунту: Яндекс ID, VK ID, Google, почта или телефон."""

    __tablename__ = "auth_identities"
    __table_args__ = (UniqueConstraint("provider", "subject_hash", name="uq_identity_provider_subject"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(16))  # yandex | vk | google | email | phone
    subject_hash: Mapped[str] = mapped_column(String(64), index=True)
    # Подсказка для интерфейса без ПДн: «•••• 34» для телефона, «a•••@ya.ru» не храним — только домен
    hint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    account: Mapped[Account] = relationship(back_populates="auth_identities")


class AuthSession(Base):
    """Сессия устройства. В базе хранится только SHA-256 от токена."""

    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)

    account: Mapped[Account] = relationship(back_populates="auth_sessions")


class AuthChallenge(Base):
    """Одноразовый код, отправленный на почту или по SMS."""

    __tablename__ = "auth_challenges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    channel: Mapped[str] = mapped_column(String(16))  # email | phone
    target_hash: Mapped[str] = mapped_column(String(64), index=True)
    ip_hash: Mapped[str] = mapped_column(String(64), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    hint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    mode: Mapped[str] = mapped_column(String(8), default="login")  # login | link
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OAuthState(Base):
    """Состояние входа через Яндекс/VK/Google между уходом на сайт провайдера и возвратом."""

    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(16))
    code_verifier: Mapped[str] = mapped_column(String(128))
    # Сессия устройства, начавшего вход: защита от подброса чужого входа (login CSRF)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    mode: Mapped[str] = mapped_column(String(8), default="login")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
