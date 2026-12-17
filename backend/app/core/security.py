from __future__ import annotations

import secrets

from fastapi import Header, HTTPException, Request

from app.core import rate_limit
from app.core.client_ip import client_ip
from app.core.config import settings

ADMIN_TOKEN_MIN_LENGTH = 24
_MAX_FAILURES = 5
_WINDOW_SECONDS = 15 * 60


def require_admin(
    request: Request,
    x_admin_token: str | None = Header(default=None),
) -> None:
    """Пускает к настройкам ИИ только с паролем администратора (заголовок X-Admin-Token)."""
    expected = settings.admin_token.strip()
    if len(expected) < ADMIN_TOKEN_MIN_LENGTH:
        raise HTTPException(
            status_code=503,
            detail=(
                "Админка выключена: задайте ADMIN_TOKEN длиной не меньше "
                f"{ADMIN_TOKEN_MIN_LENGTH} символов в .env и перезапустите backend."
            ),
        )

    # Счётчик в Redis по настоящему IP клиента (за nginx), а не по адресу прокси
    key = f"admin_fail:{client_ip(request)}"
    if rate_limit.current(key, _WINDOW_SECONDS) >= _MAX_FAILURES:
        raise HTTPException(
            status_code=429,
            detail="Слишком много неверных попыток. Попробуйте через 15 минут.",
        )

    provided = (x_admin_token or "").strip()
    if not provided or not secrets.compare_digest(provided.encode(), expected.encode()):
        rate_limit.incr(key, _WINDOW_SECONDS)
        raise HTTPException(status_code=401, detail="Неверный пароль администратора.")

    rate_limit.clear(key)


def reset_admin_failures() -> None:
    """Для автотестов."""
    rate_limit.reset_for_tests()
