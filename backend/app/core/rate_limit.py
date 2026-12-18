"""
Лимиты запросов: защищают баланс OpenRouter, SMS и админку от ботов.

Счётчики хранятся в Redis (общие для всех воркеров и переживают перезапуск).
Если Redis недоступен, временно считаем в памяти процесса, чтобы сервис не падал.
"""
from __future__ import annotations

import logging
import threading
import time

from fastapi import HTTPException, Request

from app.core.client_ip import client_ip
from app.core.config import settings

log = logging.getLogger(__name__)

HOUR = 3600
DAY = 86400

# (кого считаем, сколько можно, за сколько секунд)
LIMITS: dict[str, list[tuple[str, int, int]]] = {
    "anonymous": [("ip", 30, HOUR), ("ip", 200, DAY)],
    "consilium_run": [("account", 10, HOUR), ("account", 40, DAY), ("ip", 20, HOUR), ("ip", 80, DAY)],
    "interview": [("account", 30, HOUR), ("ip", 60, HOUR)],
    "upload": [("account", 40, HOUR), ("ip", 80, HOUR)],
    "speech": [("account", 60, HOUR), ("ip", 120, HOUR)],
}

_lock = threading.Lock()
_memory: dict[str, tuple[float, int]] = {}
_redis = None
_redis_retry_at = 0.0


def _redis_client():
    global _redis, _redis_retry_at
    if _redis is not None:
        return _redis
    if not settings.redis_url or time.monotonic() < _redis_retry_at:
        return None
    try:
        import redis

        client = redis.Redis.from_url(settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)
        client.ping()
        _redis = client
        return client
    except Exception as exc:  # нет пакета, сервера или неверный пароль
        _redis_retry_at = time.monotonic() + 60
        log.warning("Redis недоступен, лимиты считаются в памяти процесса: %s", exc)
        return None


def _drop_redis() -> None:
    global _redis, _redis_retry_at
    _redis = None
    _redis_retry_at = time.monotonic() + 60


def _memory_get(key: str, window: int, now: float) -> int:
    start, count = _memory.get(key, (now, 0))
    if now - start >= window:
        _memory.pop(key, None)
        return 0
    return count


def incr(key: str, window: int) -> int:
    """Увеличивает счётчик в окне window секунд и возвращает новое значение."""
    rkey = f"rl:{key}"
    client = _redis_client()
    if client is not None:
        try:
            count = int(client.incr(rkey))
            if count == 1:
                client.expire(rkey, window)
            return count
        except Exception:
            _drop_redis()
    now = time.monotonic()
    with _lock:
        if len(_memory) > 50_000:
            for k in [k for k, (start, _) in _memory.items() if now - start >= DAY]:
                _memory.pop(k, None)
        start, count = _memory.get(rkey, (now, 0))
        if now - start >= window:
            start, count = now, 0
        count += 1
        _memory[rkey] = (start, count)
        return count


def current(key: str, window: int) -> int:
    rkey = f"rl:{key}"
    client = _redis_client()
    if client is not None:
        try:
            value = client.get(rkey)
            return int(value) if value else 0
        except Exception:
            _drop_redis()
    with _lock:
        return _memory_get(rkey, window, time.monotonic())


def clear(key: str) -> None:
    rkey = f"rl:{key}"
    client = _redis_client()
    if client is not None:
        try:
            client.delete(rkey)
        except Exception:
            _drop_redis()
    with _lock:
        _memory.pop(rkey, None)


def enforce(action: str, request: Request, account_id: str | None = None) -> None:
    """Пропускает запрос или отвечает 429, если превышен любой лимит действия."""
    ip = client_ip(request)
    over = False
    for who, limit, window in LIMITS[action]:
        subject = ip if who == "ip" else account_id
        if not subject:
            continue
        if incr(f"{action}:{who}:{window}:{subject}", window) > limit:
            over = True
    if action == "consilium_run" and settings.consilium_daily_cap > 0:
        if incr("consilium_run:global:day", DAY) > settings.consilium_daily_cap:
            raise HTTPException(
                status_code=429,
                detail="Сервис сегодня перегружен. Попробуйте завтра, а при ухудшении звоните 103.",
            )
    if over:
        raise HTTPException(
            status_code=429,
            detail="Слишком много запросов подряд. Подождите немного и попробуйте снова.",
        )


def reset_for_tests() -> None:
    with _lock:
        _memory.clear()
