"""
Вход пользователей без хранения ПДн в открытом виде.

- Сессия устройства: случайный токен (Bearer), в базе только SHA-256 от него.
- Способы входа (Яндекс ID, VK ID, Google, почта, телефон): в базе HMAC-SHA256(AUTH_PEPPER, provider:id).
- Анонимный пользователь (гость) тоже получает сессию. Первая регистрация: гостевые данные остаются
  с ним в новом аккаунте. Вход в уже существующий аккаунт: ничего не переносится, это могут быть
  чужие анализы. Гостевая сессия остаётся живой, и после выхода браузер возвращается к ней.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import is_local_dev, settings
from app.db.models import (
    Account,
    AuthChallenge,
    AuthIdentity,
    AuthSession,
)

PROVIDERS = ("yandex", "vk", "google", "email", "phone")
OTP_TTL = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_SECONDS = 60
OTP_MAX_PER_TARGET_PER_HOUR = 5
OTP_MAX_PER_IP_PER_HOUR = 20


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _pepper() -> bytes:
    pepper = settings.auth_pepper.strip()
    if len(pepper) < 32:
        if not is_local_dev():
            raise HTTPException(
                status_code=503,
                detail="Вход не настроен: задайте AUTH_PEPPER (не короче 32 символов) в .env.",
            )
        pepper = pepper or settings.secret_key
    return pepper.encode()


def keyed_hash(value: str) -> str:
    return hmac.new(_pepper(), value.encode(), hashlib.sha256).hexdigest()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def subject_hash(provider: str, subject: str) -> str:
    return keyed_hash(f"{provider}:{subject}")


# ------------------------------ нормализация ------------------------------

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


def normalize_email(raw: str) -> str:
    email = raw.strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="Проверьте адрес почты.")
    return email


def normalize_ru_phone(raw: str) -> str:
    """Принимает +7 9xx…, 8 9xx…, 9xx… — возвращает +79XXXXXXXXX. Только мобильные номера РФ."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits[0] in "78":
        digits = digits[1:]
    if len(digits) != 10 or digits[0] != "9":
        raise HTTPException(status_code=422, detail="Нужен российский мобильный номер, например +7 912 345-67-89.")
    return "+7" + digits


def email_hint(email: str) -> str:
    return "•••@" + email.split("@", 1)[1][:27]


def phone_hint(phone: str) -> str:
    return f"+7 ••• •••-••-{phone[-2:]}"


# ------------------------------ сессии ------------------------------


@dataclass
class IssuedSession:
    token: str
    row: AuthSession


def issue_session(db: Session, account: Account) -> IssuedSession:
    token = secrets.token_urlsafe(32)
    row = AuthSession(
        token_hash=token_hash(token),
        account_id=account.id,
        expires_at=utcnow() + timedelta(days=settings.session_ttl_days),
    )
    db.add(row)
    db.flush()
    return IssuedSession(token=token, row=row)


def resolve_session(db: Session, token: str) -> AuthSession | None:
    row = db.query(AuthSession).filter(AuthSession.token_hash == token_hash(token)).first()
    if not row or row.revoked:
        return None
    now = utcnow()
    if _aware(row.expires_at) < now:
        return None
    # Скользящий срок: активное устройство не выкидывает из аккаунта
    ttl = timedelta(days=settings.session_ttl_days)
    changed = False
    if _aware(row.expires_at) - now < ttl / 2:
        row.expires_at = now + ttl
        changed = True
    if now - _aware(row.last_seen_at) > timedelta(hours=1):
        row.last_seen_at = now
        changed = True
    if changed:
        db.commit()
    return row


def revoke_session(db: Session, row: AuthSession) -> None:
    row.revoked = True
    db.commit()


# ------------------------------ анонимный вход ------------------------------


def start_anonymous(db: Session, legacy_account_id: str | None) -> tuple[Account, IssuedSession]:
    """
    Новая сессия без входа. Если браузер принёс старый анонимный номер (до появления входа)
    и этот аккаунт ещё никем не «занят» — забираем его вместе с данными. Занять можно один раз.
    """
    account: Account | None = None
    if legacy_account_id:
        candidate = db.query(Account).filter(Account.id == legacy_account_id).first()
        if candidate is not None and not candidate.auth_identities and not candidate.auth_sessions:
            account = candidate
    if account is None:
        account = Account()
        db.add(account)
        db.flush()
    issued = issue_session(db, account)
    db.commit()
    return account, issued


# ------------------------------ вход по способу ------------------------------


def is_anonymous(account: Account) -> bool:
    return not account.auth_identities


def has_guest_data(account: Account) -> bool:
    """Есть ли в гостевом профиле хоть что-то: анализы, разборы, ссылки врачу или ответы анкеты."""
    if account.documents or account.biomarkers or account.consilium_sessions or account.share_links:
        return True
    fields = (
        "birth_year", "sex", "blood_type", "height_cm", "weight_kg", "emergency_contact_note",
        "chronic_conditions", "allergies", "surgeries", "current_medications", "family_history",
    )
    if any(getattr(account, f) for f in fields):
        return True
    statuses = (account.allergies_status, account.chronic_status, account.medications_status)
    return any(st not in (None, "", "unknown") for st in statuses)


@dataclass
class LoginResult:
    account: Account
    session: IssuedSession
    created_identity: bool
    # Вошли в существующий аккаунт: гостевая сессия жива, браузер должен её сохранить
    guest_session_kept: bool
    # ...и в ней что-то было: человеку надо сказать, что это в медкарту не попало
    guest_data_left: bool


def complete_login(
    db: Session,
    provider: str,
    s_hash: str,
    current: AuthSession | None,
    mode: str = "login",
    hint: str | None = None,
) -> LoginResult:
    """
    Общая логика для всех способов входа.

    login: если способ уже привязан — входим в тот аккаунт, гостевые данные этого устройства
           остаются в гостевом профиле и в аккаунт не попадают; если нет — это первая
           регистрация, гостевой профиль становится аккаунтом (или создаём новый, если сессии нет).
    link:  только добавить способ к текущему аккаунту; если способ занят другим — 409.
    """
    if provider not in PROVIDERS:
        raise HTTPException(status_code=400, detail="Неизвестный способ входа.")
    identity = (
        db.query(AuthIdentity)
        .filter(AuthIdentity.provider == provider, AuthIdentity.subject_hash == s_hash)
        .first()
    )
    current_account = current.account if current else None
    guest_kept = False
    guest_data_left = False
    created = False

    if mode == "link":
        if current_account is None or is_anonymous(current_account):
            raise HTTPException(status_code=401, detail="Сначала войдите, затем добавляйте способы входа.")
        if identity and identity.account_id != current_account.id:
            raise HTTPException(
                status_code=409,
                detail="Этот способ входа уже привязан к другому аккаунту. Войдите через него и удалите там.",
            )

    if identity:
        target = identity.account
        if current_account is not None and current_account.id != target.id and is_anonymous(current_account):
            guest_kept = True
            guest_data_left = has_guest_data(current_account)
            # полный срок с этого момента: гость вернётся к данным после выхода
            current.expires_at = utcnow() + timedelta(days=settings.session_ttl_days)
        identity.last_login_at = utcnow()
        if hint:
            identity.hint = hint
    else:
        if current_account is not None and (mode == "link" or is_anonymous(current_account)):
            target = current_account
        else:
            target = Account()
            db.add(target)
            db.flush()
        identity = AuthIdentity(account_id=target.id, provider=provider, subject_hash=s_hash, hint=hint)
        db.add(identity)
        created = True

    if current is not None and mode == "login" and not guest_kept:
        # старая сессия больше не нужна: устройство получает новую
        current.revoked = True

    issued = issue_session(db, target)
    db.commit()
    db.refresh(target)
    return LoginResult(
        account=target,
        session=issued,
        created_identity=created,
        guest_session_kept=guest_kept,
        guest_data_left=guest_data_left,
    )


# ------------------------------ одноразовые коды ------------------------------


def _count_since(db: Session, column, value: str, since: datetime) -> int:
    return db.query(AuthChallenge).filter(column == value, AuthChallenge.created_at >= since).count()


def create_challenge(db: Session, channel: str, target: str, client_ip: str, mode: str, hint: str) -> tuple[AuthChallenge, str]:
    now = utcnow()
    # Совпадает с subject_hash(channel, target): после проверки кода так находим способ входа,
    # не храня саму почту или телефон.
    t_hash = subject_hash(channel, target)
    ip_hash = keyed_hash(f"ip:{client_ip}")

    last = (
        db.query(AuthChallenge)
        .filter(AuthChallenge.target_hash == t_hash)
        .order_by(AuthChallenge.created_at.desc())
        .first()
    )
    if last is not None:
        wait = OTP_RESEND_SECONDS - int((now - _aware(last.created_at)).total_seconds())
        if wait > 0:
            raise HTTPException(status_code=429, detail=f"Код уже отправлен. Повторить можно через {wait} с.")
    hour_ago = now - timedelta(hours=1)
    if _count_since(db, AuthChallenge.target_hash, t_hash, hour_ago) >= OTP_MAX_PER_TARGET_PER_HOUR:
        raise HTTPException(status_code=429, detail="Слишком много кодов на этот адрес. Попробуйте через час.")
    if _count_since(db, AuthChallenge.ip_hash, ip_hash, hour_ago) >= OTP_MAX_PER_IP_PER_HOUR:
        raise HTTPException(status_code=429, detail="Слишком много попыток. Попробуйте через час.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    ch = AuthChallenge(
        channel=channel,
        target_hash=t_hash,
        ip_hash=ip_hash,
        code_hash="",
        hint=hint,
        mode=mode,
        expires_at=now + OTP_TTL,
    )
    db.add(ch)
    db.flush()
    ch.code_hash = keyed_hash(f"otp:{ch.id}:{code}")
    db.commit()
    return ch, code


def verify_challenge(db: Session, challenge_id: str, code: str) -> AuthChallenge:
    ch = db.query(AuthChallenge).filter(AuthChallenge.id == challenge_id).first()
    if ch is None or ch.consumed:
        raise HTTPException(status_code=400, detail="Код устарел. Запросите новый.")
    if _aware(ch.expires_at) < utcnow():
        raise HTTPException(status_code=400, detail="Срок действия кода истёк. Запросите новый.")
    if ch.attempts >= OTP_MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Слишком много неверных попыток. Запросите новый код.")
    expected = ch.code_hash
    digits = re.sub(r"\D", "", code)
    provided = keyed_hash(f"otp:{ch.id}:{digits}")
    if not hmac.compare_digest(expected, provided):
        ch.attempts += 1
        db.commit()
        left = OTP_MAX_ATTEMPTS - ch.attempts
        raise HTTPException(status_code=400, detail=f"Неверный код. Осталось попыток: {left}.")
    ch.consumed = True
    db.flush()
    return ch
