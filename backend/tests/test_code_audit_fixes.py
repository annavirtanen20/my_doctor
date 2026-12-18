"""Регрессия по CODE_AUDIT.md: лимиты, IP за прокси, OCR вне главного потока, фото без OCR."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.db.database import Base, engine
from app.main import app


@pytest.fixture(autouse=True, scope="module")
def _tables():
    Base.metadata.create_all(bind=engine)


def _req(peer: str, headers: dict[str, str] | None = None):
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers={k.lower(): v for k, v in (headers or {}).items()})


def test_forwarded_for_ignored_from_untrusted_peer():
    from app.core.client_ip import client_ip

    assert client_ip(_req("203.0.113.7", {"X-Forwarded-For": "1.2.3.4"})) == "203.0.113.7"
    assert client_ip(_req("203.0.113.7", {"X-Real-IP": "1.2.3.4"})) == "203.0.113.7"


def test_forwarded_for_from_proxy_takes_rightmost_untrusted_hop():
    from app.core.client_ip import client_ip

    # Клиент подставил 1.1.1.1, nginx дописал настоящий адрес 198.51.100.9
    assert client_ip(_req("172.18.0.1", {"X-Forwarded-For": "1.1.1.1, 198.51.100.9"})) == "198.51.100.9"
    assert client_ip(_req("127.0.0.1", {"X-Real-IP": "198.51.100.9"})) == "198.51.100.9"
    assert client_ip(_req("127.0.0.1")) == "127.0.0.1"


def test_anonymous_sessions_are_limited():
    from app.core import rate_limit

    client = TestClient(app)
    limit = rate_limit.LIMITS["anonymous"][0][1]
    codes = [client.post("/api/v1/auth/anonymous", json={}).status_code for _ in range(limit + 1)]
    assert codes[:limit] == [200] * limit
    assert codes[-1] == 429


def _session(client: TestClient) -> dict[str, str]:
    token = client.post("/api/v1/auth/anonymous", json={}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_consilium_run_is_limited_but_emergency_is_not(monkeypatch):
    from app.core import rate_limit

    monkeypatch.setitem(rate_limit.LIMITS, "consilium_run", [("account", 2, 3600)])
    client = TestClient(app)
    h = _session(client)
    body = {"complaints": "насморк и чихаю третий день"}
    assert client.post("/api/v1/consilium/run", headers=h, json=body).status_code == 200
    assert client.post("/api/v1/consilium/run", headers=h, json=body).status_code == 200
    assert client.post("/api/v1/consilium/run", headers=h, json=body).status_code == 429
    # Экран скорой открывается даже после исчерпания лимита
    r = client.post("/api/v1/consilium/run", headers=h, json={"complaints": "не могу дышать"})
    assert r.status_code == 200 and r.json()["red_flag_triggered"] is True


def test_consilium_daily_cap_for_whole_service(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "consilium_daily_cap", 1)
    client = TestClient(app)
    body = {"complaints": "насморк и чихаю третий день"}
    assert client.post("/api/v1/consilium/run", headers=_session(client), json=body).status_code == 200
    assert client.post("/api/v1/consilium/run", headers=_session(client), json=body).status_code == 429


def test_admin_lockout_counts_real_client_not_proxy(monkeypatch):
    from app.core import security
    from app.core.config import settings

    monkeypatch.setattr(settings, "admin_token", "test-admin-token-0123456789abcdef")
    req_a = _req("172.18.0.1", {"X-Forwarded-For": "198.51.100.1"})
    req_b = _req("172.18.0.1", {"X-Forwarded-For": "198.51.100.2"})
    for _ in range(security._MAX_FAILURES):
        with pytest.raises(Exception) as exc:
            security.require_admin(req_a, x_admin_token="wrong")
        assert exc.value.status_code == 401
    with pytest.raises(Exception) as exc:
        security.require_admin(req_a, x_admin_token="wrong")
    assert exc.value.status_code == 429
    # Другой пользователь за тем же nginx не заблокирован
    security.require_admin(req_b, x_admin_token="test-admin-token-0123456789abcdef")


def test_photo_refused_without_ocr_outside_local_dev(monkeypatch):
    import pymupdf as fitz

    from app.services import attachments

    monkeypatch.setattr(attachments, "ocr_available", lambda: False)
    monkeypatch.setattr(attachments, "is_local_dev", lambda: False)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 100), False)
    pix.set_rect(pix.irect, (200, 80, 80))
    with pytest.raises(attachments.AttachmentError):
        attachments.prepare_attachment("photo.png", "image/png", pix.tobytes("png"))


def test_heavy_file_work_runs_off_the_event_loop(monkeypatch):
    import asyncio

    from app.api import routes

    seen: list[bool] = []

    def fake_prepare(name, ctype, raw):
        # В рабочем потоке нет запущенного event loop; в главном цикле сервера он есть
        try:
            asyncio.get_running_loop()
            seen.append(False)
        except RuntimeError:
            seen.append(True)
        return {"kind": "document", "name": "Текстовый файл", "text": "ok"}

    monkeypatch.setattr(routes, "prepare_attachment", fake_prepare)
    client = TestClient(app)
    r = client.post(
        "/api/v1/consilium/attachments",
        headers=_session(client),
        files={"file": ("a.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 200
    assert seen == [True]


def test_speech_transcribe_returns_text_and_keeps_nothing(monkeypatch):
    from app.services import speech

    seen: list[int] = []

    def fake_transcribe(audio: bytes) -> str:
        seen.append(len(audio))
        return "третий день болит голова"

    monkeypatch.setattr(speech, "transcribe", fake_transcribe)
    client = TestClient(app)
    r = client.post(
        "/api/v1/speech/transcribe",
        headers=_session(client),
        files={"audio": ("voice.webm", b"\x1aE\xdf\xa3fake", "audio/webm")},
    )
    assert r.status_code == 200 and r.json() == {"text": "третий день болит голова"}
    assert seen == [8]


def test_speech_unavailable_gives_clear_error():
    client = TestClient(app)
    r = client.post(
        "/api/v1/speech/transcribe",
        headers=_session(client),
        files={"audio": ("voice.webm", b"abc", "audio/webm")},
    )
    assert r.status_code == 503
    assert "Голосовой ввод" in r.json()["detail"]


def test_speech_needs_session():
    client = TestClient(app)
    r = client.post("/api/v1/speech/transcribe", files={"audio": ("v.webm", b"abc", "audio/webm")})
    assert r.status_code == 401
