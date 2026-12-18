"""
Разбор бланка в формате Гемотеста: регулярный разбор и чтение таблицы внешней моделью (мок).
Фикстура вымышленная: структура строк как в настоящем PDF, данные и номера придуманы.
"""
from pathlib import Path

import pytest

from app.services import lab_extractor
from app.services.lab_parser import detect_document_date, parse_lab_biomarkers, unit_key

FIXTURE = (Path(__file__).parent / "fixtures" / "gemotest_like_scrubbed.txt").read_text(encoding="utf-8")


def _by_code(items):
    return {b.canonical_code: b for b in items}


def test_document_date_is_study_date_not_license_date():
    assert detect_document_date(FIXTURE) == "2025-02-03"
    # Только лицензия и дата печати — это не дата анализа
    assert detect_document_date(
        'ООО "ЛАБ" Л041-01162-50/1 от 08.12.2020\nПЕЧАТЬ: 10.12.2026\nГлюкоза 5.1 ммоль/л\nВзято 14.03.2025'
    ) == "2025-03-14"


@pytest.mark.parametrize(
    "raw,key",
    [("x10*9/л", "10^9/л"), ("х10^9/л", "10^9/л"), ("10*9/л", "10^9/л"), ("×10⁹/л", "10^9/л"), ("сек.", "сек")],
)
def test_unit_spellings(raw, key):
    assert unit_key(raw) == key


def test_regex_parser_reads_gemotest_layout():
    bios = _by_code(parse_lab_biomarkers(FIXTURE))

    # Единица x10*9/л: норма читается, подтверждение не нужно
    plt = bios["PLT"]
    assert (plt.raw_value, plt.ref_low, plt.ref_high, plt.normalized_unit) == (250, 150, 400, "10^9/л")
    assert plt.status_flag == "normal" and not plt.needs_confirmation
    assert bios["WBC"].ref_high == 9

    # «Приказ МЗ РФ № 804н» на отдельной строке и односторонняя норма «< 33»
    alt = bios["ALT"]
    assert (alt.raw_value, alt.ref_low, alt.ref_high, alt.status_flag) == (18.0, None, 33.0, "normal")
    assert bios["CRP"].ref_high == 5

    # «6.40+» — отметка отклонения, а не часть числа
    glu = bios["GLUCOSE"]
    assert (glu.raw_value, glu.status_flag) == (6.4, "high")

    assert bios["CREATININE"].raw_value == 70.0
    assert bios["TSH"].raw_value == 1.9
    # Абсолютное число и процент одной клетки — разные показатели
    assert bios["EOS"].raw_value == 0.2 and bios["EOS_PCT"].raw_value == 3.8
    # Безразмерные: МНО с пояснением «(Смотри текст)» после нормы
    assert (bios["INR"].raw_value, bios["INR"].ref_high, bios["INR"].needs_confirmation) == (1.02, 1.14, False)
    assert bios["PT"].normalized_unit == "сек"
    assert bios["MCV"].raw_value == 88.1 and bios["RBC"].raw_value == 4.5

    # Качественные тесты не теряются
    assert bios["HIV"].value_text == "отрицательный" and bios["HIV"].status_flag == "normal"
    assert bios["HBSAG"].value_text == "отрицательный"

    # Номера лицензий и ГОСТов — не показатели
    assert all(b.raw_value not in (9001, 15189, 1162) for b in bios.values())


def _model_answer(items, study_date="2025-02-03"):
    return {"study_date": study_date, "items": items}


def test_model_items_are_normalized_and_cross_checked(monkeypatch):
    monkeypatch.setattr(lab_extractor.settings, "openrouter_api_key", "test-key")
    sent = {}

    def fake_gate(text):
        sent["gate"] = True
        return text

    def fake_call(text):
        sent["text"] = text
        return _model_answer(
            [
                {"name": "Тромбоциты", "value": 250, "unit": "x10*9/л", "ref_low": 150, "ref_high": 400},
                # Расходится с бланком: регулярный разбор видит 5.20 — просим проверить
                {"name": "Лейкоциты", "value": 5.8, "unit": "x10*9/л", "ref_low": 4, "ref_high": 9},
                # Числа нет в тексте бланка — выдумано, просим проверить
                {"name": "Гематокрит", "value": 41.3, "unit": "%", "ref_low": 35, "ref_high": 45},
                {"name": "Время свертывания по Сухареву", "value": None, "value_text": "1:10-1:30", "unit": "мин."},
                {"name": "Гепатит В, HBs Ag", "value": None, "value_text": "отрицательный"},
                {"name": "Неизвестный показатель Х", "value": 6.4, "unit": "ед", "ref_low": None, "ref_high": 6.1},
            ]
        )

    import app.services.pii_scrubber as scrubber

    monkeypatch.setattr(scrubber, "assert_outbound_payload_has_no_pii", fake_gate)
    monkeypatch.setattr(lab_extractor, "call_model", fake_call)

    items, doc_date, source = lab_extractor.extract_lab_results(FIXTURE)
    assert source == "model" and sent.get("gate") and doc_date == "2025-02-03"
    bios = _by_code(items)

    assert bios["PLT"].normalized_unit == "10^9/л" and not bios["PLT"].needs_confirmation
    assert bios["WBC"].needs_confirmation
    assert bios["HCT"].needs_confirmation
    assert bios["HBSAG"].value_text == "отрицательный"
    # Чего модель не вернула, добавляет регулярный разбор
    assert "ALT" in bios and "GLUCOSE" in bios
    others = [b for b in items if b.canonical_code.startswith("X_")]
    names = {b.display_name: b for b in others}
    assert names["Время свертывания по Сухареву"].value_text == "1:10-1:30"
    assert names["Неизвестный показатель Х"].status_flag == "high"


def test_model_failure_falls_back_to_regex(monkeypatch):
    monkeypatch.setattr(lab_extractor.settings, "openrouter_api_key", "test-key")

    def boom(_text):
        raise RuntimeError("network down")

    import app.services.pii_scrubber as scrubber

    monkeypatch.setattr(scrubber, "assert_outbound_payload_has_no_pii", lambda t: t)
    monkeypatch.setattr(lab_extractor, "call_model", boom)
    items, doc_date, source = lab_extractor.extract_lab_results(FIXTURE)
    assert source == "regex" and doc_date == "2025-02-03"
    assert "PLT" in _by_code(items)


def test_no_key_means_no_outbound_call(monkeypatch):
    def must_not_call(_text):
        raise AssertionError("без ключа текст наружу не уходит")

    monkeypatch.setattr(lab_extractor, "call_model", must_not_call)
    _items, _date, source = lab_extractor.extract_lab_results(FIXTURE)
    assert source == "regex"


def test_upload_shows_qualitative_and_one_sided():
    from fastapi.testclient import TestClient

    from app.db.database import Base, engine
    from app.main import app

    Base.metadata.create_all(bind=engine)
    client = TestClient(app)
    token = client.post("/api/v1/auth/anonymous", json={}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    r = client.post(
        "/api/v1/documents/upload",
        files={"file": ("blank.txt", FIXTURE.encode("utf-8"), "text/plain")},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["doc_date"] == "2025-02-03"
    codes = {b["canonical_code"]: b for b in doc["biomarkers"]}
    assert codes["HIV"]["value_text"] == "отрицательный"
    assert codes["PLT"]["needs_confirmation"] is False

    me = client.get("/api/v1/auth/me", headers=headers).json()
    trends = client.get(f"/api/v1/biomarkers/{me['account_id']}/trends", headers=headers).json()["series"]
    by = {s["code"]: s for s in trends}
    assert by["ALT"]["ref_high"] == 33 and by["ALT"]["ref_low"] is None
    assert by["HIV"]["points"][-1]["status"] == "normal"
    assert by["GLUCOSE"]["points"][-1]["status"] == "high"


def test_delete_document_removes_biomarkers_and_only_own():
    from fastapi.testclient import TestClient

    from app.db.database import Base, engine
    from app.main import app

    Base.metadata.create_all(bind=engine)
    client = TestClient(app)

    def user():
        return {"Authorization": f"Bearer {client.post('/api/v1/auth/anonymous', json={}).json()['token']}"}

    owner, stranger = user(), user()
    doc = client.post(
        "/api/v1/documents/upload",
        files={"file": ("blank.txt", FIXTURE.encode("utf-8"), "text/plain")},
        headers=owner,
    ).json()
    acc = client.get("/api/v1/auth/me", headers=owner).json()["account_id"]

    # Чужой документ удалить нельзя
    assert client.delete(f"/api/v1/documents/{doc['id']}", headers=stranger).status_code == 404

    r = client.delete(f"/api/v1/documents/{doc['id']}", headers=owner)
    assert r.status_code == 200 and r.json()["biomarkers_removed"] == len(doc["biomarkers"])
    assert client.get(f"/api/v1/documents/{acc}", headers=owner).json() == []
    assert client.get(f"/api/v1/biomarkers/{acc}/trends", headers=owner).json()["series"] == []
    assert client.delete(f"/api/v1/documents/{doc['id']}", headers=owner).status_code == 404
