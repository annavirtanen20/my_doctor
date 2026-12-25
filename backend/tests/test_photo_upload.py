"""Фото бланков: WebP, мелкий шрифт и тень, несколько фото одним документом, сверка двух прочтений.

Все имена и значения придуманы."""
from __future__ import annotations

import cv2
import numpy as np
import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.db.database import Base, engine
from app.main import app
from app.services import ocr, pii_scrubber
from app.services.attachments import sanitize_image_bytes
from app.services.lab_extractor import reconcile_ocr_readings
from app.services.lab_parser import detect_document_date_or_none, parse_lab_biomarkers

client = TestClient(app)
needs_tesseract = pytest.mark.skipif(not ocr.ocr_available(), reason="Tesseract есть только в Docker-образе")

HEADER = "Пациент: Тестова А Б Год р.: 1950 Пол: Ж Код: 01.12.25 -7"
PAGE_1 = [HEADER, "Гемоглобин (HGB)   131   г/л   115-155", "Тромбоциты (PLT)   247   *10^9/л   135-400", "Дата: 01.12.25"]
PAGE_2 = [HEADER, "Ферритин   23,4   нг/мл   6-159", "Холестерин   4,85   ммоль/л   3,15-5,3", "Дата: 01.12.25"]


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {client.post('/api/v1/auth/anonymous', json={}).json()['token']}"}


def photo(lines: list[str], ext: str = ".webp") -> bytes:
    """Снимок бланка с тенью: текст только в пикселях."""
    with fitz.open() as doc:
        page = doc.new_page(width=595, height=420)
        page.insert_htmlbox(fitz.Rect(40, 40, 570, 400), "".join(f"<p style='font-size:13px'>{x}</p>" for x in lines))
        pix = page.get_pixmap(dpi=170)
        img = ocr._pixmap_to_bgr(pix).astype(np.float32)
    shade = np.linspace(1.0, 0.6, img.shape[1], dtype=np.float32)[None, :, None]
    ok, data = cv2.imencode(ext, (img * shade).astype(np.uint8))
    assert ok
    return data.tobytes()


def fake_ocr(monkeypatch, *texts: str) -> None:
    pages = iter(texts)
    monkeypatch.setattr(routes, "ocr_available", lambda: True)

    def read(_raw: bytes) -> ocr.Recognized:
        text = next(pages)
        return ocr.Recognized(text, text)

    monkeypatch.setattr(pii_scrubber, "ocr_image_bytes", read)


def send(*names: str, headers: dict[str, str] | None = None):
    files = [("file" if i == 0 else "more_pages", (n, b"img", "image/webp")) for i, n in enumerate(names)]
    return client.post("/api/v1/documents/upload", files=files, headers=headers or auth())


def test_webp_and_transparent_png_are_decoded():
    img = ocr.decode_image(photo(PAGE_1))
    assert img.ndim == 3 and img.shape[2] == 3
    assert sanitize_image_bytes(photo(PAGE_1)).width == img.shape[1]
    # Чёрный текст на прозрачном фоне: фон становится белым
    rgba = np.zeros((20, 20, 4), np.uint8)
    rgba[5:10, 5:10, 3] = 255
    out = ocr.decode_image(cv2.imencode(".png", rgba)[1].tobytes())
    assert out[0, 0].tolist() == [255, 255, 255] and out[7, 7].tolist() == [0, 0, 0]
    with pytest.raises(ValueError):
        ocr.decode_image(b"not an image")


def test_several_photos_become_one_document(monkeypatch):
    fake_ocr(monkeypatch, "\n".join(PAGE_1), "\n".join(PAGE_2))
    headers = auth()
    r = send("1.webp", "2.webp", headers=headers)
    assert r.status_code == 200, r.text
    doc = r.json()
    assert {b["canonical_code"] for b in doc["biomarkers"]} == {"HGB", "PLT", "FERRITIN", "CHOL_TOTAL"}
    assert doc["doc_date"] == "2025-12-01"
    account = client.get("/api/v1/auth/me", headers=headers).json()["account_id"]
    assert len(client.get(f"/api/v1/documents/{account}", headers=headers).json()) == 1


def test_unreadable_page_is_named_and_nothing_saved(monkeypatch):
    fake_ocr(monkeypatch, "\n".join(PAGE_1), "")
    r = send("1.webp", "2.webp")
    assert r.status_code == 400
    assert "на фото 2 из 2" in r.json()["detail"]


def test_only_photos_can_be_joined_and_not_too_many():
    headers = auth()
    r = client.post(
        "/api/v1/documents/upload",
        files=[("file", ("a.webp", b"x", "image/webp")), ("more_pages", ("b.pdf", b"x", "application/pdf"))],
        headers=headers,
    )
    assert r.status_code == 400 and "только фото" in r.json()["detail"]
    assert send(*[f"{i}.webp" for i in range(routes.MAX_PHOTO_PAGES + 1)], headers=headers).status_code == 400


@pytest.mark.parametrize(
    "line",
    [HEADER, "Пациент: Тестова А Б", "Пациент: ТЕСТОВА АБ Год р.: 1950", "Пациент: J Tестова BB Год p.: | 950"],
)
def test_surname_with_initials_without_dots_is_hidden_on_photo(line):
    text = pii_scrubber.scrub_ocr_text(line + "\nГемоглобин 131 г/л 115-155").scrubbed_text
    assert "естова" not in text.lower()
    assert "Гемоглобин 131 г/л 115-155" in text


def test_repeated_surname_is_hidden_on_photo():
    text = pii_scrubber.scrub_ocr_text("Пациент: ТЕСТОВА А Б Год р.: 1950\nРезультат выдан Тестова").scrubbed_text
    assert "тестова" not in text.lower()


def test_garbled_unit_is_replaced_but_still_checked():
    bad = "Холестерин 4,85 umonb/n 3,15-5,3"
    chol = reconcile_ocr_readings(parse_lab_biomarkers(bad), bad)[0]
    assert chol.raw_unit == chol.normalized_unit == "ммоль/л" and chol.needs_confirmation


def test_surname_with_initials_without_dots_is_hidden_in_plain_text():
    text = pii_scrubber.scrub_document_text(HEADER).scrubbed_text
    assert "Тестова" not in text and "Год р.: 1950" in text
    # Обычная жалоба с этим словом не страдает
    phrase = "Пациент: жалоб нет, Гемоглобин 131"
    assert pii_scrubber.scrub_document_text(phrase).scrubbed_text == phrase


def test_different_second_reading_asks_to_check():
    main = parse_lab_biomarkers("Холестерин 315 ммоль/л 3,15-5,3\nФерритин 23,4 нг/мл 6-159")
    items = {b.canonical_code: b for b in reconcile_ocr_readings(main, "Холестерин 3,15 ммоль/л 3,15-5,3\nФерритин 23,4 нг/мл 6-159")}
    assert items["CHOL_TOTAL"].needs_confirmation
    assert not items["FERRITIN"].needs_confirmation


def test_different_reference_asks_to_check_and_missing_unit_is_filled():
    main = parse_lab_biomarkers("Ферритин 5,4 нг/мл 6-159\nХолестерин 4,85 muonb/n 3,15-5,3")
    items = {b.canonical_code: b for b in reconcile_ocr_readings(main, "Ферритин 5,4 нг/мл 5-159\nХолестерин 4,85 ммоль/л 3,15-5,3")}
    assert items["FERRITIN"].needs_confirmation
    chol = items["CHOL_TOTAL"]
    assert chol.raw_unit == "ммоль/л" and not chol.needs_confirmation


def test_ocr_units_and_scale_marks_are_tidied():
    row = ocr._tidy("Лейкоциты (WBC) 5,04 (*--)*10°9/n = 3,1-9\nТромбоциты (PLT) 250 (-*-) *1049/n 135-400\nГемоглобин 126 *--) г/п 115-155")
    got = {b.canonical_code: b for b in parse_lab_biomarkers(row)}
    assert (got["WBC"].raw_value, got["WBC"].ref_low, got["WBC"].ref_high) == (5.04, 3.1, 9.0)
    assert (got["PLT"].raw_value, got["PLT"].ref_high) == (250.0, 400.0)
    assert (got["HGB"].raw_value, got["HGB"].ref_low) == (126.0, 115.0)
    assert not any(b.needs_confirmation for b in got.values())


def test_platelet_indices_and_atherogenic_index_without_model():
    rows = (
        "Тромбоциты (PLT) 247 10^9/л 135-400\nТромбокрит (PCT) 0,22 % 0,1-0,35\nСр.объем тромбоцита (MPV) 10,1 фл 5-12\n"
        "Распред.тромбоцитов (PDW) 12,3 % 10,5-19\nКоэф. атерогенности 2,40 0-3"
    )
    got = {b.canonical_code: b for b in parse_lab_biomarkers(rows)}
    values = {code: b.raw_value for code, b in got.items()}
    assert values == {"PLT": 247.0, "PLATELETCRIT": 0.22, "MPV": 10.1, "PDW_PCT": 12.3, "ATHEROGENIC_INDEX": 2.4}
    assert not any(b.needs_confirmation for b in got.values())
    assert all(b.status_flag == "normal" for b in got.values())


def test_pdw_in_femtoliters_is_separate_and_procalcitonin_is_not_plateletcrit():
    got = {b.canonical_code for b in parse_lab_biomarkers("PDW 12,3 фл 9-17\nПрокальцитонин (PCT) 0,05 нг/мл 0-0,5")}
    assert got == {"PDW"}


def test_two_digit_year_date():
    assert detect_document_date_or_none("Дата: 01.12.25 Врач:") == "2025-12-01"
    assert detect_document_date_or_none("Дата: 01:12.25") == "2025-12-01"
    assert detect_document_date_or_none("Дата: 01.12.99") is None  # будущее
    assert detect_document_date_or_none("Дата рождения: 01.12.25") is None


@needs_tesseract
def test_real_ocr_of_two_shaded_webp_photos():
    r = client.post(
        "/api/v1/documents/upload",
        files=[
            ("file", ("1.webp", photo(PAGE_1), "image/webp")),
            ("more_pages", ("2.webp", photo(PAGE_2), "image/webp")),
        ],
        headers=auth(),
    )
    assert r.status_code == 200, r.text
    doc = r.json()
    values = {b["canonical_code"]: b["raw_value"] for b in doc["biomarkers"]}
    assert values == {"HGB": 131.0, "PLT": 247.0, "FERRITIN": 23.4, "CHOL_TOTAL": 4.85}
    assert "Тестова" not in doc["scrubbed_text_preview"]
