"""Адрес клиента для лимитов: заголовкам прокси верим, только если запрос пришёл от доверенного прокси."""
from __future__ import annotations

import ipaddress
from functools import lru_cache

from fastapi import Request

from app.core.config import settings

_IP = ipaddress.IPv4Address | ipaddress.IPv6Address


@lru_cache(maxsize=8)
def _networks(spec: tuple[str, ...]) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    nets = []
    for item in spec:
        try:
            nets.append(ipaddress.ip_network(item.strip(), strict=False))
        except ValueError:
            continue
    return tuple(nets)


def _parse(value: str) -> _IP | None:
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def _trusted(ip: _IP) -> bool:
    return any(ip in net for net in _networks(tuple(settings.trusted_proxies)))


def client_ip(request: Request) -> str:
    peer_raw = request.client.host if request.client else ""
    peer = _parse(peer_raw)
    if peer is None:
        return peer_raw or "unknown"
    if not _trusted(peer):
        # Прямое подключение из интернета: заголовки X-Forwarded-For пишет сам клиент, им не верим
        return str(peer)

    chain = [hop for hop in request.headers.get("x-forwarded-for", "").split(",") if hop.strip()]
    if not chain:
        real = _parse(request.headers.get("x-real-ip", ""))
        return str(real) if real else str(peer)
    # Идём справа налево: правые адреса дописали наши прокси, первый недоверенный и есть клиент
    for hop in reversed(chain):
        ip = _parse(hop)
        if ip is None:
            return str(peer)
        if not _trusted(ip):
            return str(ip)
    return str(_parse(chain[0]) or peer)
