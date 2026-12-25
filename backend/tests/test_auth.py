"""Вход, сессии, отдельное хранение гостевых данных и проверка владельца данных."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import settings
from app.db.database import Base, SessionLocal, engine
from app.db.models import Account, AuthChallenge, ConsiliumSession, MedicalDocument
from app.main import app
from app.services import oauth_providers

client = TestClient(app)
LAB = "Ферритин: 7.5 нг/мл (15 - 150)\nТТГ: 5.9 мЕд/л (0.4 - 4.0)"


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def anon(legacy: str | None = None) -> tuple[dict[str, str], dict]:
    r = client.post("/api/v1/auth/anonymous", json={"legacy_account_id": legacy})
    assert r.status_code == 200, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['token']}"}, data


def bearer(data: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {data['token']}"}


def add_doc(h: dict[str, str]) -> dict:
    r = client.post("/api/v1/documents/ingest-text", headers=h, json={"raw_text": LAB})
    assert r.status_code == 200, r.text
    return r.json()


def _forget_resend_timer() -> None:
    """Сдвигаем время прошлых кодов, чтобы не ждать 60 секунд в тесте."""
    with SessionLocal() as db:
        db.execute(text("UPDATE auth_challenges SET created_at = '2000-01-01 00:00:00'"))
        db.commit()


def otp_login(h: dict[str, str] | None, channel: str, target: str, mode: str = "login") -> dict:
    _forget_resend_timer()
    start = client.post("/api/v1/auth/otp/start", headers=h or {}, json={"channel": channel, "target": target, "mode": mode})
    assert start.status_code == 200, start.text
    body = start.json()
    assert body["dev_code"] and len(body["dev_code"]) == 6
    r = client.post(
        "/api/v1/auth/otp/verify",
        headers=h or {},
        json={"challenge_id": body["challenge_id"], "code": body["dev_code"]},
    )
    return r


# ------------------------------ доступ ------------------------------


def test_account_routes_require_session():
    assert client.get("/api/v1/profile/whatever").status_code == 401
    assert client.post("/api/v1/documents/ingest-text", json={"raw_text": LAB}).status_code == 401
    assert client.post("/api/v1/consilium/interview", json={"complaints": "болит голова"}).status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert client.get("/api/v1/auth/me", headers=bad).status_code == 401


def test_cannot_read_or_change_someone_elses_data():
    h_a, a = anon()
    h_b, b = anon()
    doc = add_doc(h_a)
    share = client.post("/api/v1/doctor-share", headers=h_a, json={"ttl_minutes": 30}).json()

    acc_a = a["account_id"]
    assert client.get(f"/api/v1/profile/{acc_a}", headers=h_b).status_code == 403
    assert client.get(f"/api/v1/documents/{acc_a}", headers=h_b).status_code == 403
    assert client.get(f"/api/v1/biomarkers/{acc_a}/trends", headers=h_b).status_code == 403
    assert client.get(f"/api/v1/account/{acc_a}/export", headers=h_b).status_code == 403
    assert client.delete(f"/api/v1/account/{acc_a}", headers=h_b).status_code == 403
    assert client.post(
        "/api/v1/documents/ingest-text", headers=h_b, json={"account_id": acc_a, "raw_text": LAB}
    ).status_code == 403
    assert client.post(
        f"/api/v1/documents/{doc['id']}/confirm", headers=h_b, json={"items": []}
    ).status_code == 404
    assert client.delete(f"/api/v1/doctor-share/{share['token']}", headers=h_b).status_code == 404
    # врач по ссылке по-прежнему открывает лист без входа
    assert client.get(f"/api/v1/doctor-share/{share['token']}").status_code == 200
    # просмотры владельца не считаются просмотрами врача
    client.get(f"/api/v1/doctor-share/{share['token']}", headers=h_b)
    own = client.get(f"/api/v1/doctor-share/{share['token']}", headers=h_a).json()
    assert own["views_count"] == 2
    # список ссылок и лист без ссылки — только свои
    links = client.get("/api/v1/doctor-share", headers=h_a).json()
    assert [l["token"] for l in links] == [share["token"]]
    assert links[0]["views_count"] == 2
    assert client.get("/api/v1/doctor-share", headers=h_b).json() == []
    assert client.get("/api/v1/doctor-share").status_code == 401
    assert client.get("/api/v1/doctor-sheet").status_code == 401
    assert "all_latest_biomarkers" in client.get("/api/v1/doctor-sheet", headers=h_a).json()
    # отключённая ссылка пропадает из списка
    client.delete(f"/api/v1/doctor-share/{share['token']}", headers=h_a)
    assert client.get("/api/v1/doctor-share", headers=h_a).json() == []
    # владелец видит своё
    assert len(client.get(f"/api/v1/documents/{acc_a}", headers=h_a).json()) == 1


# ------------------------------ старые анонимные данные ------------------------------


def test_legacy_anonymous_account_is_claimed_once():
    with SessionLocal() as db:
        db.add(Account(id="legacy-uuid-1", birth_year=1980))
        db.add(
            MedicalDocument(
                account_id="legacy-uuid-1", title="t", doc_date="2026-12-01", scrubbed_text=LAB
            )
        )
        db.commit()

    h, me = anon("legacy-uuid-1")
    assert me["account_id"] == "legacy-uuid-1"
    assert me["is_anonymous"] is True
    assert len(client.get("/api/v1/documents/legacy-uuid-1", headers=h).json()) == 1

    # второй раз этот номер не отдаётся никому
    _, other = anon("legacy-uuid-1")
    assert other["account_id"] != "legacy-uuid-1"


# ------------------------------ почта и телефон ------------------------------


def test_email_login_keeps_anonymous_data_and_stores_no_email():
    h, me = anon()
    add_doc(h)
    r = otp_login(h, "email", "  Anna.Test@Example.RU ")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["account_id"] == me["account_id"]
    assert data["is_anonymous"] is False
    assert data["methods"][0]["provider"] == "email"
    assert data["methods"][0]["hint"] == "•••@example.ru"

    # старая анонимная сессия закрыта, новая работает
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401
    h2 = bearer(data)
    assert len(client.get(f"/api/v1/documents/{me['account_id']}", headers=h2).json()) == 1

    # Zero-PII: адреса нет ни в одной таблице
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            for row in db.execute(table.select()).fetchall():
                assert "anna.test" not in str(row).lower()


def _login_to_existing(method: str, h: dict[str, str] | None, monkeypatch) -> dict:
    """Вход одним и тем же способом: почта, телефон, Яндекс или VK."""
    if method in ("email", "phone"):
        r = otp_login(h, method, "same@example.ru" if method == "email" else "+79123456789")
    else:
        monkeypatch.setattr(settings, "yandex_client_id", "yid")
        monkeypatch.setattr(settings, "yandex_client_secret", "ysecret")
        monkeypatch.setattr(settings, "vk_client_id", "vkid")

        async def fake_exchange(provider, code, verifier, state, device_id=None):
            return "same-user"

        monkeypatch.setattr(oauth_providers, "exchange_code_for_subject", fake_exchange)
        start = client.post(f"/api/v1/auth/oauth/{method}/start", headers=h, json={})
        assert start.status_code == 200, start.text
        state = parse_qs(urlparse(start.json()["authorize_url"]).query)["state"][0]
        r = client.post(f"/api/v1/auth/oauth/{method}/finish", headers=h, json={"state": state, "code": "c"})
    assert r.status_code == 200, r.text
    return r.json()


def _snapshot(h: dict[str, str], account_id: str) -> dict:
    """Всё содержимое аккаунта: документы, анкета, разборы, показатели, ссылки врачу."""
    return {
        "docs": client.get(f"/api/v1/documents/{account_id}", headers=h).json(),
        "profile": client.get(f"/api/v1/profile/{account_id}", headers=h).json(),
        "trends": client.get(f"/api/v1/biomarkers/{account_id}/trends", headers=h).json(),
        "history": client.get("/api/v1/consilium/history", headers=h).json(),
        "links": client.get("/api/v1/doctor-share", headers=h).json(),
    }


@pytest.mark.parametrize("method", ["email", "phone", "yandex", "vk"])
def test_login_to_existing_account_never_mixes_guest_data(method, monkeypatch):
    # первая регистрация: гостевое остаётся с человеком
    h1, first = anon()
    add_doc(h1)
    client.post("/api/v1/profile", headers=h1, json={"allergies": ["Пенициллин"]})
    reg = _login_to_existing(method, h1, monkeypatch)
    assert reg["account_id"] == first["account_id"]
    assert reg["guest_session_kept"] is False and reg["guest_data_left"] is False
    before = _snapshot(bearer(reg), first["account_id"])
    assert len(before["docs"]) == 1

    # другой браузер: гость загрузил чужое и вошёл в тот же аккаунт
    h2, guest = anon()
    add_doc(h2)
    client.post(
        "/api/v1/profile", headers=h2,
        json={"birth_year": 1990, "allergies": ["Латекс"], "medications_status": "none"},
    )
    client.post("/api/v1/doctor-share", headers=h2, json={"ttl_minutes": 30})
    with SessionLocal() as db:
        db.add(ConsiliumSession(account_id=guest["account_id"], complaints="чужая жалоба"))
        db.commit()
    guest_before = _snapshot(h2, guest["account_id"])
    assert len(guest_before["history"]) == 1 and len(guest_before["links"]) == 1

    data = _login_to_existing(method, h2, monkeypatch)
    assert data["account_id"] == first["account_id"]
    assert data["guest_session_kept"] is True and data["guest_data_left"] is True

    h3 = bearer(data)
    assert _snapshot(h3, first["account_id"]) == before
    # сессия аккаунта не открывает гостевое
    assert client.get(f"/api/v1/documents/{guest['account_id']}", headers=h3).status_code == 403

    # выход (и «выйти на всех устройствах»): гостевое на месте и доступно прежней гостевой сессии
    assert client.post("/api/v1/auth/logout-all", headers=h3).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h2).json()["is_anonymous"] is True
    assert _snapshot(h2, guest["account_id"]) == guest_before


def test_login_with_empty_guest_reports_nothing_left():
    h1, _ = anon()
    otp_login(h1, "email", "empty@example.ru")
    h2, _ = anon()
    data = otp_login(h2, "email", "empty@example.ru").json()
    assert data["guest_session_kept"] is True
    assert data["guest_data_left"] is False


def test_link_second_method_and_conflicts():
    h, _ = anon()
    data = otp_login(h, "email", "a@example.ru").json()
    h = bearer(data)
    linked = otp_login(h, "phone", "+79123456780", mode="link")
    assert linked.status_code == 200
    assert {m["provider"] for m in linked.json()["methods"]} == {"email", "phone"}
    h = bearer(linked.json())

    # телефон другого человека привязать нельзя
    h_other, _ = anon()
    other = otp_login(h_other, "phone", "+79990000000").json()
    assert other["is_anonymous"] is False
    conflict = otp_login(h, "phone", "+79990000000", mode="link")
    assert conflict.status_code == 409

    # отвязать можно, но не последний способ
    methods = client.get("/api/v1/auth/me", headers=h).json()["methods"]
    phone_id = next(m["id"] for m in methods if m["provider"] == "phone")
    assert client.delete(f"/api/v1/auth/methods/{phone_id}", headers=h).status_code == 200
    email_id = next(m["id"] for m in methods if m["provider"] == "email")
    assert client.delete(f"/api/v1/auth/methods/{email_id}", headers=h).status_code == 409


def test_otp_wrong_code_limits_and_resend_timer():
    start = client.post("/api/v1/auth/otp/start", json={"channel": "email", "target": "b@example.ru"}).json()
    again = client.post("/api/v1/auth/otp/start", json={"channel": "email", "target": "b@example.ru"})
    assert again.status_code == 429
    for _ in range(5):
        r = client.post("/api/v1/auth/otp/verify", json={"challenge_id": start["challenge_id"], "code": "000000" if start["dev_code"] != "000000" else "111111"})
        assert r.status_code == 400
    r = client.post("/api/v1/auth/otp/verify", json={"challenge_id": start["challenge_id"], "code": start["dev_code"]})
    assert r.status_code == 429
    with SessionLocal() as db:
        ch = db.get(AuthChallenge, start["challenge_id"])
        assert ch.code_hash != start["dev_code"]


def test_phone_validation():
    bad = client.post("/api/v1/auth/otp/start", json={"channel": "phone", "target": "+1 212 555 0100"})
    assert bad.status_code == 422


def test_logout_everywhere():
    h, _ = anon()
    data = otp_login(h, "email", "c@example.ru").json()
    h1 = bearer(data)
    h2 = bearer(otp_login(None, "email", "c@example.ru").json())
    assert client.get("/api/v1/auth/me", headers=h2).status_code == 200
    assert client.post("/api/v1/auth/logout-all", headers=h1).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h1).status_code == 401
    assert client.get("/api/v1/auth/me", headers=h2).status_code == 401


# ------------------------------ Яндекс / VK / Google ------------------------------


def test_oauth_flow_with_state_bound_to_device(monkeypatch):
    monkeypatch.setattr(settings, "yandex_client_id", "yid")
    monkeypatch.setattr(settings, "yandex_client_secret", "ysecret")
    monkeypatch.setattr(settings, "google_login_enabled", False)
    monkeypatch.setattr(settings, "google_client_id", "gid")
    monkeypatch.setattr(settings, "google_client_secret", "gsecret")

    providers = client.get("/api/v1/auth/providers").json()
    assert providers["oauth"] == ["yandex"]  # Google выключен, пока не включён явно
    assert client.post("/api/v1/auth/oauth/google/start", headers=anon()[0], json={}).status_code == 404

    captured = {}

    async def fake_exchange(provider, code, verifier, state, device_id=None):
        captured.update(provider=provider, code=code, verifier=verifier)
        return "yandex-user-42"

    monkeypatch.setattr(oauth_providers, "exchange_code_for_subject", fake_exchange)

    h, me = anon()
    add_doc(h)
    start = client.post("/api/v1/auth/oauth/yandex/start", headers=h, json={}).json()
    url = urlparse(start["authorize_url"])
    q = parse_qs(url.query)
    assert url.netloc == "oauth.yandex.ru"
    assert q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://localhost:3000/auth/callback/yandex"]
    state = q["state"][0]

    # чужое устройство не может завершить вход по этой ссылке (login CSRF)
    h_attacker, _ = anon()
    assert client.post(
        "/api/v1/auth/oauth/yandex/finish", headers=h_attacker, json={"state": state, "code": "c"}
    ).status_code == 400

    # владелец устройства завершает вход
    start = client.post("/api/v1/auth/oauth/yandex/start", headers=h, json={}).json()
    state = parse_qs(urlparse(start["authorize_url"]).query)["state"][0]
    r = client.post("/api/v1/auth/oauth/yandex/finish", headers=h, json={"state": state, "code": "the-code"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["account_id"] == me["account_id"]
    assert data["methods"][0]["provider"] == "yandex"
    assert captured["code"] == "the-code" and len(captured["verifier"]) >= 43
    assert client.post(
        "/api/v1/auth/oauth/yandex/finish", headers=bearer(data), json={"state": state, "code": "the-code"}
    ).status_code == 400


def test_google_needs_explicit_enable(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "gid")
    monkeypatch.setattr(settings, "google_client_secret", "gsecret")
    monkeypatch.setattr(settings, "google_login_enabled", True)
    assert "google" in client.get("/api/v1/auth/providers").json()["oauth"]


def test_production_refuses_login_without_pepper(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "auth_pepper", "")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.ru")
    monkeypatch.setattr(settings, "smtp_from", "no-reply@example.ru")
    r = client.post("/api/v1/auth/otp/start", json={"channel": "email", "target": "d@example.ru"})
    assert r.status_code == 503
    # анонимная работа при этом не ломается
    assert client.post("/api/v1/auth/anonymous", json={}).status_code == 200


def test_production_never_returns_dev_code(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    r = client.post("/api/v1/auth/otp/start", json={"channel": "email", "target": "e@example.ru"})
    assert r.status_code == 503  # почта не настроена — канал выключен, код не показывается
    assert "dev_code" not in r.text
