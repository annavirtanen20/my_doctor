from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import get_current_session, get_optional_session
from app.db.database import get_db
from app.db.models import Account, AuthIdentity, AuthSession, OAuthState
from app.services import messaging, oauth_providers
from app.services.auth_service import (
    _aware,
    complete_login,
    create_challenge,
    email_hint,
    is_anonymous,
    normalize_email,
    normalize_ru_phone,
    phone_hint,
    start_anonymous,
    subject_hash,
    utcnow,
    verify_challenge,
)

router = APIRouter(prefix="/auth", tags=["auth"])

PROVIDER_TITLES = {
    "yandex": "Яндекс ID",
    "vk": "VK ID",
    "google": "Google",
    "email": "Почта",
    "phone": "Телефон",
}


# ------------------------------ схемы ------------------------------


class AnonymousRequest(BaseModel):
    legacy_account_id: str | None = Field(default=None, max_length=64)


class OtpStartRequest(BaseModel):
    channel: Literal["email", "phone"]
    target: str = Field(..., min_length=3, max_length=254)
    mode: Literal["login", "link"] = "login"


class OtpVerifyRequest(BaseModel):
    challenge_id: str = Field(..., max_length=64)
    code: str = Field(..., min_length=4, max_length=12)


class OAuthStartRequest(BaseModel):
    mode: Literal["login", "link"] = "login"


class OAuthFinishRequest(BaseModel):
    state: str = Field(..., max_length=128)
    code: str = Field(..., max_length=2048)
    device_id: str | None = Field(default=None, max_length=256)


def _client_ip(request: Request) -> str:
    # За обратным прокси (nginx) берём первый адрес из X-Forwarded-For
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _me(account: Account, session: AuthSession, token: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "account_id": account.id,
        "is_anonymous": is_anonymous(account),
        "session_expires_at": _aware(session.expires_at).isoformat(),
        "methods": [
            {
                "id": i.id,
                "provider": i.provider,
                "title": PROVIDER_TITLES.get(i.provider, i.provider),
                "hint": i.hint,
                "created_at": _aware(i.created_at).isoformat(),
            }
            for i in sorted(account.auth_identities, key=lambda x: _aware(x.created_at))
        ],
    }
    if token is not None:
        out["token"] = token
    return out


# ------------------------------ эндпоинты ------------------------------


@router.get("/providers")
def list_providers() -> dict[str, Any]:
    dev = messaging.dev_mode()
    return {
        "oauth": oauth_providers.enabled_oauth_providers(),
        "email": messaging.email_configured() or dev,
        "phone": messaging.sms_configured() or dev,
        "dev_codes": dev and not (messaging.email_configured() and messaging.sms_configured()),
    }


@router.post("/anonymous")
def create_anonymous_session(payload: AnonymousRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    account, issued = start_anonymous(db, payload.legacy_account_id)
    return _me(account, issued.row, issued.token)


@router.get("/me")
def read_me(session: AuthSession = Depends(get_current_session)) -> dict[str, Any]:
    return _me(session.account, session)


@router.post("/logout")
def logout(session: AuthSession = Depends(get_current_session), db: Session = Depends(get_db)) -> dict[str, Any]:
    session.revoked = True
    db.commit()
    return {"logged_out": True}


@router.post("/logout-all")
def logout_everywhere(
    session: AuthSession = Depends(get_current_session), db: Session = Depends(get_db)
) -> dict[str, Any]:
    db.query(AuthSession).filter(AuthSession.account_id == session.account_id).update(
        {AuthSession.revoked: True}, synchronize_session=False
    )
    db.commit()
    return {"logged_out": True}


@router.delete("/methods/{identity_id}")
def unlink_method(
    identity_id: str, session: AuthSession = Depends(get_current_session), db: Session = Depends(get_db)
) -> dict[str, Any]:
    account = session.account
    identity = (
        db.query(AuthIdentity)
        .filter(AuthIdentity.id == identity_id, AuthIdentity.account_id == account.id)
        .first()
    )
    if identity is None:
        raise HTTPException(status_code=404, detail="Способ входа не найден.")
    if len(account.auth_identities) <= 1:
        raise HTTPException(
            status_code=409,
            detail="Это последний способ входа. Сначала добавьте другой, иначе вы потеряете доступ к данным.",
        )
    db.delete(identity)
    db.commit()
    db.refresh(account)
    return _me(account, session)


# --- почта и SMS ---


@router.post("/otp/start")
def otp_start(
    payload: OtpStartRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if payload.channel == "email":
        target = normalize_email(payload.target)
        hint = email_hint(target)
        configured = messaging.email_configured()
    else:
        target = normalize_ru_phone(payload.target)
        hint = phone_hint(target)
        configured = messaging.sms_configured()
    if not configured and not messaging.dev_mode():
        raise HTTPException(status_code=503, detail="Этот способ входа пока не подключён.")

    challenge, code = create_challenge(db, payload.channel, target, _client_ip(request), payload.mode, hint)
    out: dict[str, Any] = {
        "challenge_id": challenge.id,
        "hint": hint,
        "expires_in": 600,
        "resend_in": 60,
    }
    if configured:
        try:
            if payload.channel == "email":
                messaging.send_email_code(target, code)
            else:
                messaging.send_sms_code(target, code)
        except messaging.DeliveryError as exc:
            challenge.consumed = True
            db.commit()
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    else:
        # Только APP_ENV=development и канал не настроен: код виден в интерфейсе для проверки
        out["dev_code"] = code
    return out


@router.post("/otp/verify")
def otp_verify(
    payload: OtpVerifyRequest,
    db: Session = Depends(get_db),
    current: AuthSession | None = Depends(get_optional_session),
) -> dict[str, Any]:
    challenge = verify_challenge(db, payload.challenge_id, payload.code)
    res = complete_login(
        db,
        provider=challenge.channel,
        s_hash=challenge.target_hash,
        current=current,
        mode=challenge.mode,
        hint=challenge.hint,
    )
    out = _me(res.account, res.session.row, res.session.token)
    out["merged_anonymous_data"] = res.merged_anonymous_data
    return out


# --- Яндекс ID, VK ID, Google ---


@router.post("/oauth/{provider}/start")
def oauth_start(
    provider: str,
    payload: OAuthStartRequest,
    db: Session = Depends(get_db),
    session: AuthSession = Depends(get_current_session),
) -> dict[str, Any]:
    if provider not in oauth_providers.enabled_oauth_providers():
        raise HTTPException(status_code=404, detail="Этот способ входа не подключён.")
    state = secrets.token_urlsafe(32)
    verifier, challenge = oauth_providers.new_pkce()
    db.add(
        OAuthState(
            state=state,
            provider=provider,
            code_verifier=verifier,
            session_id=session.id,
            mode=payload.mode,
            expires_at=utcnow() + timedelta(minutes=10),
        )
    )
    db.commit()
    return {"authorize_url": oauth_providers.build_authorize_url(provider, state, challenge)}


@router.post("/oauth/{provider}/finish")
async def oauth_finish(
    provider: str,
    payload: OAuthFinishRequest,
    db: Session = Depends(get_db),
    current: AuthSession = Depends(get_current_session),
) -> dict[str, Any]:
    st = db.query(OAuthState).filter(OAuthState.state == payload.state).first()
    if (
        st is None
        or st.provider != provider
        or st.session_id != current.id
        or _aware(st.expires_at) < utcnow()
    ):
        raise HTTPException(status_code=400, detail="Ссылка входа устарела. Начните вход заново.")
    verifier, mode = st.code_verifier, st.mode
    db.delete(st)  # одноразово
    db.commit()

    subject = await oauth_providers.exchange_code_for_subject(
        provider, payload.code, verifier, payload.state, payload.device_id
    )
    res = complete_login(
        db,
        provider=provider,
        s_hash=subject_hash(provider, subject),
        current=current,
        mode=mode,
    )
    out = _me(res.account, res.session.row, res.session.token)
    out["merged_anonymous_data"] = res.merged_anonymous_data
    return out
