"""
Вход через Яндекс ID, VK ID и Google (OAuth 2.0 / 2.1 с PKCE).

Схема: фронтенд просит у бэкенда ссылку (start) → пользователь входит у провайдера →
провайдер возвращает его на {PUBLIC_APP_URL}/auth/callback/<provider> → фронтенд отдаёт код
бэкенду (finish) → бэкенд меняет код на токен и узнаёт ТОЛЬКО постоянный id пользователя.
Имя, почту, телефон, аватар не запрашиваем и не храним.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

from app.core.config import settings


def redirect_uri(provider: str) -> str:
    return f"{settings.public_app_url.rstrip('/')}/auth/callback/{provider}"


def enabled_oauth_providers() -> list[str]:
    out: list[str] = []
    if settings.yandex_client_id.strip() and settings.yandex_client_secret.strip():
        out.append("yandex")
    if settings.vk_client_id.strip():
        out.append("vk")
    if (
        settings.google_login_enabled
        and settings.google_client_id.strip()
        and settings.google_client_secret.strip()
    ):
        out.append("google")
    return out


def new_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def build_authorize_url(provider: str, state: str, code_challenge: str) -> str:
    common = {
        "response_type": "code",
        "redirect_uri": redirect_uri(provider),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if provider == "yandex":
        return "https://oauth.yandex.ru/authorize?" + urlencode(
            {**common, "client_id": settings.yandex_client_id, "force_confirm": "no"}
        )
    if provider == "vk":
        return "https://id.vk.ru/authorize?" + urlencode(
            {**common, "client_id": settings.vk_client_id, "scope": "vkid.personal_info"}
        )
    if provider == "google":
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            {**common, "client_id": settings.google_client_id, "scope": "openid", "prompt": "select_account"}
        )
    raise HTTPException(status_code=400, detail="Неизвестный провайдер.")


def _b64url_json(part: str) -> dict:
    padded = part + "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(padded))


async def exchange_code_for_subject(
    provider: str, code: str, code_verifier: str, state: str, device_id: str | None = None
) -> str:
    """Меняет код на токен и возвращает постоянный id пользователя у провайдера."""
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            if provider == "yandex":
                tok = await client.post(
                    "https://oauth.yandex.ru/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "code_verifier": code_verifier,
                        "client_id": settings.yandex_client_id,
                        "client_secret": settings.yandex_client_secret,
                    },
                )
                access = tok.json().get("access_token")
                if not access:
                    raise ValueError("no access_token")
                info = await client.get(
                    "https://login.yandex.ru/info",
                    params={"format": "json"},
                    headers={"Authorization": f"OAuth {access}"},
                )
                subject = info.json().get("id")

            elif provider == "vk":
                if not device_id:
                    raise HTTPException(status_code=400, detail="VK ID не вернул device_id.")
                tok = await client.post(
                    "https://id.vk.ru/oauth2/auth",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "code_verifier": code_verifier,
                        "client_id": settings.vk_client_id,
                        "device_id": device_id,
                        "redirect_uri": redirect_uri("vk"),
                        "state": state,
                    },
                )
                subject = tok.json().get("user_id")

            elif provider == "google":
                tok = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "code_verifier": code_verifier,
                        "client_id": settings.google_client_id,
                        "client_secret": settings.google_client_secret,
                        "redirect_uri": redirect_uri("google"),
                    },
                )
                id_token = tok.json().get("id_token", "")
                # Токен получен напрямую от Google по TLS с client_secret — по OpenID Connect
                # Core 3.1.3.7 подпись можно не проверять, но aud/iss проверяем.
                claims = _b64url_json(id_token.split(".")[1])
                if claims.get("aud") != settings.google_client_id or claims.get("iss") not in (
                    "https://accounts.google.com",
                    "accounts.google.com",
                ):
                    raise ValueError("bad id_token")
                subject = claims.get("sub")
            else:
                raise HTTPException(status_code=400, detail="Неизвестный провайдер.")
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="Не удалось завершить вход. Попробуйте ещё раз.") from exc

    if not subject:
        raise HTTPException(status_code=502, detail="Провайдер не вернул идентификатор пользователя.")
    return str(subject)
