from __future__ import annotations

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from app.db.database import Base, engine
from app.main import app
from app.services import ocr

client = TestClient(app)

needs_tesseract = pytest.mark.skipif(
    not ocr.ocr_available(), reason="Tesseract не установлен (есть в Docker-образе бэкенда)"
)

SCAN_TEXT = (
    "Пациент: Иванова Мария Сергеевна<br>"
    "Телефон: +7 (916) 555-12-34<br>"
    "Гемоглобин: 114 г/л (референс 117 - 155)<br>"
    "Ферритин: 8.4 нг/мл (референс 15.0 - 150.0)"
)


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def new_user() -> dict[str, str]:
    r = client.post("/api/v1/auth/anonymous", json={})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def render_scan_png() -> bytes:
    """Картинка бланка: текст есть только в пикселях, как у скана или фото."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=300)
    page.insert_htmlbox(fitz.Rect(40, 40, 560, 280), f"<p style='font-size:16px'>{SCAN_TEXT}</p>")
    png = page.get_pixmap(dpi=200).tobytes("png")
    doc.close()
    return png


def make_scanned_pdf() -> bytes:
    png = render_scan_png()
    doc = fitz.open()
    page = doc.new_page(width=595, height=300)
    page.insert_image(page.rect, stream=png)
    assert page.get_text().strip() == ""  # текстового слоя нет
    data = doc.tobytes()
    doc.close()
    return data


@needs_tesseract
def test_scanned_pdf_attachment_is_recognized_and_scrubbed():
    r = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("scan.pdf", make_scanned_pdf(), "application/pdf")},
        headers=new_user(),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ocr_used"] is True
    assert "Гемоглобин" in data["text"]
    assert "Иванова" not in data["text"]
    assert "555-12-34" not in data["text"]


@needs_tesseract
def test_photo_of_lab_form_is_parsed_in_records():
    r = client.post(
        "/api/v1/documents/upload",
        files={"file": ("blank.jpg", render_scan_png(), "image/png")},
        headers=new_user(),
    )
    assert r.status_code == 200, r.text
    doc = r.json()
    codes = {b["canonical_code"] for b in doc["biomarkers"]}
    assert codes & {"HGB", "FERRITIN"}, doc["biomarkers"]
    assert "Иванова" not in doc["scrubbed_text_preview"]


def test_scan_without_ocr_is_rejected_with_hint(monkeypatch):
    monkeypatch.setattr(ocr, "tessdata_dir", lambda: None)
    headers = new_user()
    r = client.post(
        "/api/v1/consilium/attachments",
        files={"file": ("scan.pdf", make_scanned_pdf(), "application/pdf")},
        headers=headers,
    )
    assert r.status_code == 400
    assert "скан" in r.json()["detail"]
    r = client.post(
        "/api/v1/documents/upload",
        files={"file": ("blank.png", render_scan_png(), "image/png")},
        headers=headers,
    )
    assert r.status_code == 400
