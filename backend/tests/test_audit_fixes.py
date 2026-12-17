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


def test_red_flags_cover_cases_missed_in_audit():
    from app.services.red_flags import check_red_flags

    must_flag = {
        "не могу дышать": "ANAPHYLAXIS_DYSPNEA",
        "трудно дышать, не хватает воздуха": "ANAPHYLAXIS_DYSPNEA",
        "у ребенка температура 40 и сыпь не бледнеет": "MENINGITIS_SIGNS",
        "сыпь на ногах, не исчезает при нажатии стаканом": "MENINGITIS_SIGNS",
        "сильнейшая головная боль внезапно, как удар": "THUNDERCLAP_HEADACHE",
        "кровь в стуле черный стул": "GI_OR_SEVERE_BLEEDING",
        "стул черный уже второй день": "GI_OR_SEVERE_BLEEDING",
        "чёрный стул и слабость": "GI_OR_SEVERE_BLEEDING",
        "дёгтеобразный стул": "GI_OR_SEVERE_BLEEDING",
        "Чёрный кал с утра": "GI_OR_SEVERE_BLEEDING",
    }
    for text, code in must_flag.items():
        res = check_red_flags(text)
        assert res is not None and res["code"] == code, text

    for text in (
        "насморк, трудно дышать носом",
        "одышки нет",
        "сыпь бледнеет при нажатии",
        "сыпь не сходит уже месяц",
        "головная боль сильная к вечеру",
        "трудно дышать нет, просто слабость",
    ):
        assert check_red_flags(text) is None, text


def test_pii_in_free_text_complaint_is_removed():
    from app.services.pii_scrubber import scrub_text_pii

    cases = {
        "Меня зовут Мария Соколова, тел 912 345 67 89. Болит голова": ("Соколова", "912"),
        "Пациентка Иванова Мария, 34 года": ("Иванова",),
        "Анна Виртанен, болит живот": ("Виртанен",),
        "Анне Ивановне плохо": ("Ивановне",),
        "живу на ул. Ленина 5 кв 3": ("Ленина",),
        "родилась 5 марта 1990": ("марта",),
        "СНИЛС 12345678901": ("12345678901",),
        "Полис 1234 5678 9012 3456": ("9012",),
    }
    for text, leaks in cases.items():
        out = scrub_text_pii(text).scrubbed_text
        for leak in leaks:
            assert leak not in out, (text, out)


def test_medical_text_is_not_mangled_by_pii_filter():
    from app.services.pii_scrubber import scrub_text_pii

    for text in (
        "Ферритин 12,4 мкг/л 10-120",
        "Лейкоциты 9,12 *10^9/л",
        "давление 120/80, пульс 90",
        "Синдром Иценко-Кушинга",
        "Анализ мочи по Нечипоренко",
        "КР Минздрава РФ",
        "гулял на улице холодно",
    ):
        assert scrub_text_pii(text).scrubbed_text == text


def test_complaint_with_name_is_stored_and_sent_without_it():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        token = c.post("/api/v1/auth/anonymous", json={}).json()["token"]
        h = {"Authorization": f"Bearer {token}"}
        r = c.post(
            "/api/v1/consilium/run",
            headers=h,
            json={"complaints": "Меня зовут Мария Соколова, тел 912 345 67 89. Третий день болит голова", "clarifications": {}},
        )
        assert r.status_code == 200
        exported = c.get(f"/api/v1/account/{c.get('/api/v1/auth/me', headers=h).json()['account_id']}/export", headers=h).json()
        complaints = exported["consilium_history"][0]["complaints"]
        assert "Соколова" not in complaints and "912" not in complaints


def test_upload_title_is_not_the_filename():
    from fastapi.testclient import TestClient

    from app.main import app

    text = "ИНВИТРО\nПациент: Соколова Мария Ивановна\nДата взятия: 10.12.2026\nТТГ 2,31 мкМЕ/мл 0,4-4,0\nФерритин 12,4 мкг/л 10-120\n"
    with TestClient(app) as c:
        token = c.post("/api/v1/auth/anonymous", json={}).json()["token"]
        h = {"Authorization": f"Bearer {token}"}
        r = c.post(
            "/api/v1/documents/upload",
            headers=h,
            files={"file": ("Анализы_Соколова_М.txt", text.encode(), "text/plain")},
        )
        assert r.status_code == 200, r.text
        assert r.json()["title"] == "Анализы: ТТГ, Ферритин"


def test_auto_title_for_old_filename_titles():
    from app.services.document_kind import auto_title, looks_like_filename

    assert looks_like_filename("Анализы_Соколова_М.pdf")
    assert not looks_like_filename("Анализы: ТТГ")
    assert auto_title("discharge") == "Выписка"
    assert auto_title("imaging_text", study_label="УЗИ") == "УЗИ"


def test_attachment_names_do_not_reach_models():
    from app.api.routes import _split_attachments
    from app.schemas.api import ConsiliumAttachment

    docs, _ = _split_attachments([ConsiliumAttachment(kind="document", name="Иванова_выписка.pdf", text="Диагноз: ОРВИ")])
    assert docs == [{"name": "Документ 1", "text": "Диагноз: ОРВИ"}]


def test_photo_of_document_goes_as_text_not_image():
    import pathlib

    import pytest

    from app.services.attachments import prepare_attachment
    from app.services.ocr import ocr_available

    if not ocr_available():
        pytest.skip("Tesseract есть только в Docker-образе")
    raw = (pathlib.Path(__file__).parent / "fixtures" / "lab_form_photo.png").read_bytes()
    res = prepare_attachment("IMG_0001.png", "image/png", raw)
    assert res["kind"] == "document"
    assert "data_base64" not in res
    assert "Соколова" not in res["text"]
    assert "Ферритин" in res["text"]


def test_photo_without_text_stays_image():
    import pymupdf as fitz

    from app.services.attachments import prepare_attachment

    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 400, 300), False)
    pix.set_rect(pix.irect, (200, 80, 80))
    res = prepare_attachment("rash.png", "image/png", pix.tobytes("png"))
    assert res["kind"] == "image" and res["name"] == "Фото"


def test_converted_values_are_rounded_for_display():
    from app.services.lab_parser import _display_num, _num_str

    assert _display_num(14.984) == 15.0
    assert _num_str(30.048) == "30"
    # значения с бланка с двумя знаками остаются как есть
    assert _num_str(10.05) == "10.05"
    assert _num_str(100.16) == "100.16"
    assert _num_str(0.4) == "0.4"
