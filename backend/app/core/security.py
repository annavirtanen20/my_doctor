from __future__ import annotations

import secrets
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request

from app.core.config import settings

ADMIN_TOKEN_MIN_LENGTH = 24
_MAX_FAILURES = 5
_WINDOW_SECONDS = 15 * 60
_failures: dict[str, deque[float]] = defaultdict(deque)


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _recent_failures(key: str, now: float) -> deque[float]:
    attempts = _failures[key]
    while attempts and now - attempts[0] > _WINDOW_SECONDS:
        attempts.popleft()
    return attempts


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

    key = _client_key(request)
    now = time.monotonic()
    attempts = _recent_failures(key, now)
    if len(attempts) >= _MAX_FAILURES:
        raise HTTPException(
            status_code=429,
            detail="Слишком много неверных попыток. Попробуйте через 15 минут.",
        )

    provided = (x_admin_token or "").strip()
    if not provided or not secrets.compare_digest(provided.encode(), expected.encode()):
        attempts.append(now)
        raise HTTPException(status_code=401, detail="Неверный пароль администратора.")

    attempts.clear()


def reset_admin_failures() -> None:
    """Для автотестов."""
    _failures.clear()
