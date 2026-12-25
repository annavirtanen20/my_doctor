"""Нормы, записанные текстом под строкой. Цифры результатов придуманы."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.services.pii_scrubber as scrubber
from app.db.database import Base, SessionLocal, engine, init_db
from app.db.models import BiomarkerObservation
from app.main import app
from app.services import lab_extractor
from app.services.lab_parser import parse_lab_biomarkers
from app.services.text_norms import format_time, parse_duration, parse_duration_range, parse_number_range

TEXT = (
    "Время свертывания по Сухареву  A12.05.016 (Приказ МЗ РФ № 804н)\n1:10-1:30\nмин.\nСмотри текст\n"
    "Дата исследования: 03.02.2025; \nначало 30 сек-2 мин\nконец 3-5 мин.\nРезультат не является диагнозом."
)
START, END = "CLOT_SUKHAREV_START", "CLOT_SUKHAREV_END"


def by_code(items):
    return {b.canonical_code: b for b in items}


@pytest.mark.parametrize(
    "raw,seconds",
    [("1:15", 75), ("2 мин", 120), ("30 сек.", 30), ("1 мин 15 сек", 75), ("1,5 мин", 90), ("5", None), ("много", None)],
)
def test_duration(raw, seconds):
    assert parse_duration(raw) == seconds


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("30 сек-2 мин", (30, 120)),
        ("3-5 мин.", (180, 300)),
        ("от 3 до 5 мин", (180, 300)),
        ("0:30 – 2:00", (30, 120)),
        ("до 5 мин", (None, 300)),
        ("5-3 мин", None),
        ("3-5", None),
        ("смотри текст", None),
    ],
)
def test_duration_range(raw, expected):
    assert parse_duration_range(raw) == expected


def test_number_range_and_time_format():
    assert parse_number_range("0-3") == (0, 3) and parse_number_range("до 41") == (None, 41)
    assert parse_number_range("отрицательный") is None
    assert (format_time(75), format_time(180)) == ("1:15", "3:00")


def test_built_in_rule_without_model():
    got = by_code(parse_lab_biomarkers(TEXT))
    assert (got[START].raw_value, got[START].ref_low, got[START].ref_high, got[START].status_flag) == (70, 30, 120, "normal")
    assert (got[END].raw_value, got[END].ref_low, got[END].ref_high, got[END].status_flag) == (90, 180, 300, "low")
    assert not got[START].needs_confirmation and not got[END].needs_confirmation


def test_built_in_rule_when_everything_is_on_one_line():
    got = by_code(parse_lab_biomarkers("Время свёртывания крови по Сухареву 1:10-3:30 мин. начало 30 сек-2 мин конец 3-5 мин"))
    assert got[START].status_flag == "normal" and got[END].status_flag == "normal"


def extract(monkeypatch, item, text=TEXT):
    monkeypatch.setattr(lab_extractor.settings, "openrouter_api_key", "test-key")
    monkeypatch.setattr(scrubber, "assert_outbound_payload_has_no_pii", lambda t: t)
    monkeypatch.setattr(lab_extractor, "call_model", lambda _t: {"study_date": None, "items": [item]})
    return lab_extractor.extract_lab_results(text)[0]


def model_item(name="Время свертывания по Сухареву", end_ref="3-5 мин.", end="1:30"):
    return {
        "name": name, "value": None, "value_text": f"1:10-{end}", "unit": "мин.",
        "parts": [
            {"label": "начало", "value": "1:10", "ref_text": "30 сек-2 мин"},
            {"label": "конец", "value": end, "ref_text": end_ref},
        ],
    }


def test_model_parts_are_compared_by_program(monkeypatch):
    items = extract(monkeypatch, model_item())
    got = by_code(items)
    assert set(got) == {START, END}
    assert got[END].status_flag == "low" and not any(b.needs_confirmation for b in items)


def test_invented_norm_or_value_asks_to_check(monkeypatch):
    assert by_code(extract(monkeypatch, model_item(end_ref="1-2 мин")))[END].needs_confirmation
    assert by_code(extract(monkeypatch, model_item(end="1:45")))[END].needs_confirmation


def test_other_composite_result_is_split_by_model(monkeypatch):
    text = "Проба Х\n1:10-1:30\nСмотри текст\nначало 30 сек-2 мин\nконец 3-5 мин."
    items = extract(monkeypatch, model_item(name="Проба Х"), text)
    assert [(b.display_name, b.status_flag, b.needs_confirmation) for b in items] == [
        ("Проба Х, начало", "normal", False),
        ("Проба Х, конец", "low", False),
    ]


def test_whole_row_from_model_does_not_duplicate_built_in_parts(monkeypatch):
    whole = {"name": "Время свертывания по Сухареву", "value": None, "value_text": "1:10-1:30", "unit": "мин."}
    assert set(by_code(extract(monkeypatch, whole))) == {START, END}


def test_unparsable_parts_stay_as_text(monkeypatch):
    item = model_item(name="Проба Х")
    item["parts"][0]["value"] = "быстро"
    items = extract(monkeypatch, item, "Проба Х 1:10-1:30")
    assert len(items) == 1 and items[0].value_text == "1:10-1:30" and items[0].status_flag == "unknown"


def test_saved_rows_are_split_once_and_shown_as_time():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {client.post('/api/v1/auth/anonymous', json={}).json()['token']}"}
    r = client.post("/api/v1/documents/ingest-text", json={"raw_text": TEXT, "doc_type": "lab_report"}, headers=headers)
    assert r.status_code == 200, r.text
    # Возвращаем строку к старому виду
    with SessionLocal() as db:
        old = db.query(BiomarkerObservation).filter_by(canonical_code=START).one()
        old.canonical_code, old.value_text, old.raw_value, old.normalized_value = "X_ABC", "1:10-1:30", 0, 0
        old.raw_name, old.status_flag, old.ref_low, old.ref_high = "Время свертывания по Сухареву", "unknown", None, None
        db.query(BiomarkerObservation).filter_by(canonical_code=END).delete()
        db.commit()
    init_db()
    init_db()
    with SessionLocal() as db:
        rows = {b.canonical_code: b.status_flag for b in db.query(BiomarkerObservation)}
        assert rows == {START: "normal", END: "low"} and db.query(BiomarkerObservation).count() == 2



def test_snapshot_shows_time_like_on_the_form():
    from types import SimpleNamespace

    from app.services.lab_parser import build_patient_snapshot

    account = SimpleNamespace(**{k: None for k in (
        "sex", "birth_year", "height_cm", "weight_kg", "blood_type", "chronic_conditions", "allergies", "surgeries",
        "current_medications", "family_history", "allergies_status", "chronic_status", "medications_status",
    )})
    rows = [SimpleNamespace(**vars(b), observed_date="2025-02-03") for b in parse_lab_biomarkers(TEXT)]
    entry = build_patient_snapshot(account, rows, [])["abnormal_biomarker_trends"][0]
    assert (entry["latest_value"], entry["ref_range"], entry["trend"]) == ("1:30", "3:00-5:00", "1:30 (2025-02-03)")
