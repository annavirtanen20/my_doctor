"""Регрессии по аудиту 17.12.2026 (блокеры К1–К6)."""
import asyncio
import json

import httpx

from app.services import consilium


def test_zdr_kept_when_retrying_after_400():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(400, json={"error": "reasoning not supported"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "{\"ok\": true}"}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await consilium._call_openrouter_json(client, "m/x", "sys", "{}", timeout_sec=5)

    consilium.settings.openrouter_enforce_zdr = True
    assert asyncio.run(run()) == {"ok": True}
    assert len(bodies) == 2
    assert all(b.get("provider") == {"data_collection": "deny"} for b in bodies)


def test_dev_login_codes_only_on_localhost(monkeypatch):
    from app.core import config
    from app.services import messaging

    monkeypatch.setattr(config.settings, "app_env", "development")
    monkeypatch.setattr(config.settings, "public_app_url", "http://localhost:3000")
    assert messaging.dev_mode() is True
    # Забыли поменять APP_ENV на сервере в интернете: коды всё равно не показываются
    monkeypatch.setattr(config.settings, "public_app_url", "https://chtosomnoy.ru")
    assert messaging.dev_mode() is False
    monkeypatch.setattr(config.settings, "app_env", "production")
    monkeypatch.setattr(config.settings, "public_app_url", "http://localhost:3000")
    assert messaging.dev_mode() is False


def test_cors_allows_only_own_frontend(monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "cors_origins", ["*", "http://localhost:3000"])
    monkeypatch.setattr(config.settings, "public_app_url", "https://chtosomnoy.ru/")
    assert config.allowed_cors_origins() == ["http://localhost:3000", "https://chtosomnoy.ru"]


def test_cors_header_not_reflected_for_foreign_origin():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        r = c.get("/api/v1/health", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in {k.lower() for k in r.headers}
        r = c.get("/api/v1/health", headers={"Origin": "http://localhost:3000"})
        assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def _codes(text):
    from app.services.lab_parser import parse_lab_biomarkers

    return {b.canonical_code: (b.raw_value, b.raw_unit, b.ref_low, b.ref_high) for b in parse_lab_biomarkers(text)}


def test_vitamin_d_value_not_taken_from_25_oh_in_name():
    assert _codes("Витамин D, 25-ОН 28,5 нг/мл 30-100")["VIT_D"] == (28.5, "нг/мл", 30.0, 100.0)
    assert _codes("Витамин D 25-OH 71 нмоль/л 75-250")["VIT_D"][0] == 71.0


def test_unit_before_value_keeps_unit_and_reference():
    assert _codes("ТТГ, мкМЕ/мл 2,31 0,4-4,0")["TSH"] == (2.31, "мкМЕ/мл", 0.4, 4.0)


def test_ocr_confusions_on_photo_of_lab_form():
    # Так Tesseract прочитал фото бланка Инвитро: «ТТГ» → «TIT», «Витамин D» → «Витамин О»
    ocr = "Исследование\nРезультат\nTIT\n2,31\nмкМЕ/мл\n0,4 - 4,0\nВитамин О, 25-ОН\n28,5\nнг/мл\n30 - 100\n"
    codes = _codes(ocr)
    assert codes["TSH"] == (2.31, "мкМЕ/мл", 0.4, 4.0)
    assert codes["VIT_D"] == (28.5, "нг/мл", 30.0, 100.0)
