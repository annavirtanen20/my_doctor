"""«Исправить» у показателя на проверку: значение, норма, текст результата, лишняя строка."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.db.database import Base, SessionLocal, engine
from app.db.models import BiomarkerObservation
from app.main import app

client = TestClient(app)


@pytest.fixture
def doc():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    headers = {"Authorization": f"Bearer {client.post('/api/v1/auth/anonymous', json={}).json()['token']}"}
    text = "Глюкоза 90 мг/дл 70-100\nФерритин 23,4 нг/мл 6-159\nВИЧ: отрицательный\nДата: 01.12.25"
    r = client.post(
        "/api/v1/documents/ingest-text", json={"raw_text": text, "doc_type": "lab_report"}, headers=headers
    )
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        db.query(BiomarkerObservation).update({"needs_confirmation": True})
        db.commit()
    return headers, r.json()


def fix(doc, pick, **item):
    headers, data = doc
    bio = next(b for b in data["biomarkers"] if pick(b))
    r = client.post(
        f"/api/v1/documents/{data['id']}/confirm",
        json={"items": [{"biomarker_id": bio["id"], **item}]},
        headers=headers,
    )
    after = next((b for b in r.json().get("biomarkers", []) if b["id"] == bio["id"]), None)
    return r, after


def test_value_and_reference_are_fixed_in_form_units(doc):
    r, bio = fix(doc, lambda b: b["canonical_code"] == "GLUCOSE", corrected_value=99, corrected_ref_low=70, corrected_ref_high=95)
    assert r.status_code == 200, r.text
    assert bio["raw_value"] == 99 and bio["status_flag"] == "high" and not bio["needs_confirmation"]
    assert bio["normalized_value"] == pytest.approx(5.49, abs=0.03)
    assert bio["ref_high"] == pytest.approx(5.27, abs=0.03)


def test_plain_confirmation_changes_nothing(doc):
    before = next(b for b in doc[1]["biomarkers"] if b["canonical_code"] == "FERRITIN")
    _r, bio = fix(doc, lambda b: b["canonical_code"] == "FERRITIN")
    for key in ("raw_value", "normalized_value", "ref_low", "ref_high", "status_flag"):
        assert bio[key] == before[key]
    assert bio["confirmed_by_user"]


def test_text_result_is_fixed(doc):
    _r, bio = fix(doc, lambda b: b["value_text"], corrected_text="положительный")
    assert bio["value_text"] == "положительный" and bio["status_flag"] == "abnormal"


def test_wrong_row_is_removed(doc):
    r, bio = fix(doc, lambda b: b["canonical_code"] == "FERRITIN", remove=True)
    assert r.status_code == 200 and bio is None
    assert len(r.json()["biomarkers"]) == len(doc[1]["biomarkers"]) - 1


def test_bad_numbers_are_refused(doc):
    ferritin = lambda b: b["canonical_code"] == "FERRITIN"  # noqa: E731
    assert fix(doc, ferritin, corrected_ref_low=9, corrected_ref_high=5)[0].status_code == 400
    assert fix(doc, ferritin, corrected_value=-1)[0].status_code == 422


def test_unverified_result_is_marked_for_doctor_and_ai(doc):
    headers, data = doc

    def sheet():
        return client.get("/api/v1/doctor-sheet", headers=headers).json()

    before = sheet()
    assert before["all_latest_biomarkers"] and all(b["unverified"] for b in before["all_latest_biomarkers"])
    assert all("не проверено" in b["trend"] for b in before["all_latest_biomarkers"])
    assert before["abnormal_biomarker_trends"] == []

    _r, bio = fix(doc, lambda b: b["canonical_code"] == "GLUCOSE", corrected_value=180)
    assert not bio["needs_confirmation"]
    after = {b["code"]: b for b in sheet()["all_latest_biomarkers"]}
    assert "unverified" not in after["GLUCOSE"] and "не проверено" not in after["GLUCOSE"]["trend"]
    assert after["FERRITIN"]["unverified"]
    assert [b["code"] for b in sheet()["abnormal_biomarker_trends"]] == ["GLUCOSE"]


def test_every_ai_role_knows_about_unverified_results():
    from app.services import consilium

    assert consilium.UNVERIFIED_LABS_RULE in consilium.EXPERT_SYSTEM_PROMPT
    assert consilium.UNVERIFIED_LABS_RULE in consilium.SYNTHESIZER_SYSTEM_PROMPT
