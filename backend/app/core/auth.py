"""Проверка, что запрос пришёл от владельца данных (сессия устройства, заголовок Authorization: Bearer)."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import Account, AuthSession
from app.services.auth_service import resolve_session


def _bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def get_optional_session(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> AuthSession | None:
    token = _bearer(authorization)
    if not token:
        return None
    return resolve_session(db, token)


def get_current_session(session: AuthSession | None = Depends(get_optional_session)) -> AuthSession:
    if session is None:
        raise HTTPException(status_code=401, detail="Нужно войти заново.")
    return session


def get_current_account(session: AuthSession = Depends(get_current_session)) -> Account:
    return session.account


def ensure_owner(account_id: str | None, account: Account) -> None:
    """Старые клиенты передают account_id в запросе: он обязан совпадать с аккаунтом сессии."""
    if account_id and account_id != account.id:
        raise HTTPException(status_code=403, detail="Нет доступа к этим данным.")
