from __future__ import annotations

import os

os.environ["OPENROUTER_API_KEY"] = ""

import pytest
from fastapi.testclient import TestClient

from app.db.database import Base, engine
from app.main import app
from app.services.document_kind import (
    DISCHARGE,
    IMAGING,
    LAB_REPORT,
    classify_document,
    detect_study_label,
    display_title,
    extract_conclusion,
    study_title,
)
from app.services.lab_parser import parse_lab_biomarkers

ULTRASOUND = """Протокол ультразвукового исследования
УЗИ щитовидной железы
Описание:
Правая доля 16 х 18 х 45 мм, объём 6,2 мл. Левая доля 15 х 17 х 44 мм, объём 5,4 мл.
Эхогенность снижена, структура неоднородная.
Заключение: Эхопризнаки диффузных изменений щитовидной железы.
Рекомендации: консультация эндокринолога, ТТГ, АТ-ТПО.
Врач УЗД [ФИО скрыто]
"""

MRI = """МРТ пояснично-крестцового отдела позвоночника
Протокол исследования
На серии МР-томограмм определяется снижение высоты диска L4-L5.
ЗАКЛЮЧЕНИЕ
МР-картина остеохондроза. Протрузия диска L4-L5 до 3 мм.
"""

DISCHARGE_TEXT = """Выписной эпикриз
Находился на лечении в терапевтическом отделении.
Клинический диагноз: Внебольничная пневмония нижней доли справа, среднетяжёлое течение.
Результаты анализов:
Гемоглобин 128 г/л
Лейкоциты 11.2 10^9/л
СРБ 24 мг/л
Проведено лечение: цефтриаксон.
Рекомендации: контроль рентгенографии через 4 недели, наблюдение терапевта.
"""

LAB_TEXT = """ИНВИТРО
Общий анализ крови
Гемоглобин 128 г/л 120 - 160
Лейкоциты 6.1 10^9/л 4.0 - 9.0
Ферритин 18 мкг/л 20 - 250
"""


def _kind(text: str, title: str = "") -> str:
    return classify_document(text, title, biomarkers_found=len(parse_lab_biomarkers(text)))


def test_classifies_imaging_discharge_and_lab():
    assert _kind(ULTRASOUND) == IMAGING
    assert _kind(MRI) == IMAGING
    assert _kind(DISCHARGE_TEXT) == DISCHARGE
    assert _kind(LAB_TEXT) == LAB_REPORT


def test_study_label():
    assert detect_study_label(ULTRASOUND) == "УЗИ"
    assert detect_study_label(MRI) == "МРТ"
    assert detect_study_label("ЭКГ: ритм синусовый, ЧСС 72") == "ЭКГ"
    assert detect_study_label(LAB_TEXT) is None


def test_extract_conclusion_keeps_conclusion_and_recommendations_only():
    c = extract_conclusion(ULTRASOUND)
    assert "диффузных изменений" in c
    assert "консультация эндокринолога" in c
    assert "Правая доля" not in c
    assert "Врач" not in c

    m = extract_conclusion(MRI)
    assert m.startswith("Заключение:")
    assert "остеохондроза" in m
    assert "серии МР-томограмм" not in m

    d = extract_conclusion(DISCHARGE_TEXT)
    assert "пневмония" in d
    assert "контроль рентгенографии" in d
    assert "цефтриаксон" not in d


def test_extract_conclusion_falls_back_to_text_and_is_capped():
    text = "Ритм синусовый, ЧСС 72 в минуту. " * 100
    out = extract_conclusion(text, max_chars=200)
    assert out.startswith("Ритм синусовый")
    assert len(out) <= 201


@pytest.fixture()
def api_client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    client = TestClient(app)
    r = client.post("/api/v1/auth/anonymous", json={})
    data = r.json()
    return client, {"Authorization": f"Bearer {data['token']}"}, data["account_id"]


def test_upload_of_discharge_stores_conclusion_without_biomarkers(api_client):
    client, headers, account_id = api_client
    r = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        data={"account_id": account_id},
        files={"file": ("vypiska.txt", DISCHARGE_TEXT.encode(), "text/plain")},
    )
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["doc_type"] == DISCHARGE
    assert doc["biomarkers"] == []
    assert "пневмония" in doc["clinical_summary"]
    assert doc["user_verified"] is True

    trends = client.get(f"/api/v1/biomarkers/{account_id}/trends", headers=headers).json()
    assert trends["series"] == []


def test_ingest_text_auto_detects_imaging_and_lab(api_client):
    client, headers, account_id = api_client
    r = client.post(
        "/api/v1/documents/ingest-text",
        headers=headers,
        json={"title": "Текст", "raw_text": ULTRASOUND},
    )
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["doc_type"] == IMAGING
    assert doc["study_label"] == "УЗИ"
    assert doc["biomarkers"] == []
    assert "диффузных изменений" in doc["clinical_summary"]

    r = client.post(
        "/api/v1/documents/ingest-text",
        headers=headers,
        json={"title": "Бланк", "raw_text": LAB_TEXT},
    )
    lab = r.json()
    assert lab["doc_type"] == LAB_REPORT
    assert lab["study_label"] is None
    assert len(lab["biomarkers"]) >= 2


MRI_LUMBAR = """Европейский диагностический центр
МРТ пояснично-крестцового отдела позвоночника
Дата исследования: 30.09.2026
Описание: на серии МР-томограмм поясничный лордоз сглажен.
Заключение: МР-картина дегенеративно-дистрофических изменений, протрузия диска L4-L5.
Рекомендована консультация невролога.
"""


def test_study_title_adds_body_area():
    assert study_title(MRI_LUMBAR) == "МРТ пояснично-крестцового отдела позвоночника"
    assert study_title("Ультразвуковое исследование органов брюшной полости от 12.03.2026") == (
        "УЗИ органов брюшной полости"
    )
    assert study_title("Компьютерная томография органов грудной клетки на аппарате X") == (
        "КТ органов грудной клетки"
    )
    assert study_title("Область исследования: коленный сустав (правый)\nМРТ") == "МРТ: коленный сустав"
    # области нет — остаётся короткая подпись, без мусора
    assert study_title("МРТ: заключение без патологии") == "МРТ"
    assert study_title("ЭКГ: ритм синусовый") == "ЭКГ"


def test_display_title_upgrades_bare_label_but_keeps_user_title():
    assert display_title(IMAGING, "МРТ", MRI_LUMBAR) == "МРТ пояснично-крестцового отдела позвоночника"
    assert display_title(IMAGING, "Моё МРТ спины", MRI_LUMBAR) == "Моё МРТ спины"
    assert display_title(DISCHARGE, "scan.pdf", "текст") == "Выписка"


def test_doctor_sheet_shows_studies_newest_first(api_client):
    client, headers, _ = api_client
    client.post("/api/v1/documents/ingest-text", headers=headers, json={"raw_text": MRI_LUMBAR})
    client.post(
        "/api/v1/documents/ingest-text",
        headers=headers,
        json={"raw_text": ULTRASOUND, "doc_date": "2026-11-01"},
    )
    for i in range(16):
        client.post(
            "/api/v1/documents/ingest-text",
            headers=headers,
            json={"raw_text": ULTRASOUND, "doc_date": f"2020-01-{i + 1:02d}"},
        )
    sheet = client.get("/api/v1/doctor-sheet", headers=headers).json()
    notes = sheet["recent_clinical_notes"]
    assert len(notes) == 15
    dates = [n["date"] for n in notes]
    assert dates == sorted(dates, reverse=True)
    mri = next(n for n in notes if n["title"].startswith("МРТ"))
    assert mri["title"] == "МРТ пояснично-крестцового отдела позвоночника"
    assert "протрузия диска" in mri["summary"]
