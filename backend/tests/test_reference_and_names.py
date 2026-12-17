from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "sqlite:///./test_medvault.db"
os.environ["OPENROUTER_API_KEY"] = ""

from fastapi.testclient import TestClient

from app.db.database import Base, engine
from app.main import app
from app.services.lab_parser import parse_lab_biomarkers
from app.services.pii_scrubber import scrub_text_pii

# Так Tesseract отдаёт таблицу со скана: каждая ячейка на своей строке
OCR_SPLIT_TABLE = """Исследование
Результат
Ед.
Референс
Гемоглобин
112
г/л
117-155
Ферритин
9.1
Hr/Mn
15-150
Глюкоза
5.2
ммоль/л
4.1 -5.9
С-реактивный белок
0.8
мг/л
0-5
"""


def test_ocr_split_table_keeps_reference_and_flags_low():
    by_code = {b.canonical_code: b for b in parse_lab_biomarkers(OCR_SPLIT_TABLE)}
    hgb = by_code["HGB"]
    assert (hgb.ref_low, hgb.ref_high) == (117.0, 155.0)
    assert hgb.status_flag == "low"
    ferr = by_code["FERRITIN"]
    assert (ferr.ref_low, ferr.ref_high) == (15.0, 150.0)
    assert ferr.status_flag == "low"
    assert by_code["GLUCOSE"].status_flag == "normal"


def test_missing_reference_is_unknown_not_normal():
    bios = parse_lab_biomarkers("Гемоглобин 112 г/л")
    assert bios and bios[0].status_flag == "unknown"


def test_trends_use_other_form_reference_when_scan_lost_it():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    client = TestClient(app)
    data = client.post("/api/v1/auth/anonymous", json={}).json()
    headers = {"Authorization": f"Bearer {data['token']}"}
    acc = data["account_id"]
    client.post(
        "/api/v1/documents/ingest-text",
        headers=headers,
        json={"raw_text": "Дата взятия: 01.11.2026\nГемоглобин 130 г/л 117 - 155", "doc_type": "lab_report"},
    )
    # второй бланк без нормы (как будто она не распозналась)
    client.post(
        "/api/v1/documents/ingest-text",
        headers=headers,
        json={"raw_text": "Дата взятия: 05.12.2026\nГемоглобин 112 г/л", "doc_type": "lab_report"},
    )
    series = client.get(f"/api/v1/biomarkers/{acc}/trends", headers=headers).json()["series"]
    hgb = next(s for s in series if s["code"] == "HGB")
    assert hgb["ref_low"] == 117.0
    assert [p["status"] for p in hgb["points"]] == ["normal", "low"]


def test_doctor_name_with_initials_is_removed():
    cases = [
        "Врач УЗД Иванова А. А.",
        "Врач-рентгенолог Петров В. В.",
        "Исследование провёл: ПЕТРОВ В.В.",
        "Подпись: А.А. Иванова",
        "Лечащий врач Соколова-Белова Е.Н., тел. нет",
    ]
    for raw in cases:
        out = scrub_text_pii(raw).scrubbed_text
        assert "[ФИО СКРЫТО]" in out, (raw, out)
        for surname in ("Иванова", "Петров", "ПЕТРОВ", "Соколова"):
            assert surname not in out, (raw, out)


def test_initials_pattern_leaves_medical_text_alone():
    text = (
        "Заключение: Эхопризнаки жирового гепатоза.\n"
        "ЗАКЛЮЧЕНИЕ\nМР-признаков очаговых изменений не выявлено.\n"
        "Протрузия диска L4-L5 до 3 мм. Витамин D 41 нмоль/л."
    )
    assert scrub_text_pii(text).scrubbed_text == text
