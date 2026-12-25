from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import secrets
from typing import Any, Callable

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.auth import ensure_owner, get_current_account, get_optional_session
from app.core.config import mask_api_key, save_runtime_llm_config, settings
from app.core.security import require_admin
from app.db.database import get_db
from app.db.models import (
    Account,
    AuthSession,
    BiomarkerObservation,
    ConsiliumSession,
    DoctorShareLink,
    MedicalDocument,
)
from app.schemas.api import (
    BiomarkerOut,
    ConsiliumAttachment,
    ConsiliumRunRequest,
    DoctorShareCreateRequest,
    DoctorShareOut,
    DocumentConfirmRequest,
    DocumentOut,
    FeedbackRequest,
    InterviewRequest,
    InterviewResponse,
    OutcomeRequest,
    ProfileResponse,
    ProfileUpsertRequest,
    TextDocumentIngestRequest,
)
from app.services.attachments import (
    MAX_ATTACHMENTS,
    IMAGE_EXTENSIONS,
    MAX_DOC_TEXT_CHARS,
    AttachmentError,
    prepare_attachment,
    resanitize_image_base64,
)
from app.services.clinical_knowledge import filter_meaningful_items
from app.services.consilium import generate_interview_questions, run_blind_consilium
from app.services.red_flags import check_consult_red_flags, check_red_flags
from app.services import speech
from app.services.document_kind import (
    DOC_TYPES,
    auto_title,
    looks_like_filename,
    IMAGING,
    LAB_REPORT,
    classify_document,
    detect_study_label,
    display_title,
    extract_conclusion,
    study_title,
)
from app.services.lab_parser import (
    build_patient_snapshot,
    compute_age_range,
    compute_bmi,
    detect_document_date,
    detect_lab_name,
    parse_lab_biomarkers,
    qualitative_status,
    status_for_value,
)
from app.services.lab_extractor import extract_lab_results, reconcile_ocr_readings
from app.services.ocr import OcrBusy, ocr_available
from app.services.pii_ner import PiiServiceUnavailable
from app.services.profile_fields import (
    ANSWER_STATUS_FIELDS,
    answer_statuses,
    normalize_blood_type,
    normalize_sex,
    resolve_answer_status,
)
from app.services.pii_scrubber import (
    scrub_document_text,
    PageNotRecognized,
    scrub_image_document_in_memory,
    scrub_pdf_bytes_in_memory,
    scrub_text_pii,
)

router = APIRouter()

# Загрузки ждут очереди на распознавание в своих потоках. В общих потоках сервера они заняли бы
# все места, и консилиум с голосовым вводом стояли бы вместе с ними.
_ocr_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="ocr")


async def _in_ocr_pool(func: Callable[..., Any], *args: Any) -> Any:
    return await asyncio.get_running_loop().run_in_executor(_ocr_pool, func, *args)


def _refresh_account_snapshot(db: Session, account: Account) -> Account:
    docs = db.query(MedicalDocument).filter(MedicalDocument.account_id == account.id).all()
    bios = db.query(BiomarkerObservation).filter(BiomarkerObservation.account_id == account.id).all()
    account.snapshot_json = build_patient_snapshot(account, bios, docs)
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def _account_to_profile_response(account: Account) -> ProfileResponse:
    return ProfileResponse(
        account_id=account.id,
        birth_year=account.birth_year,
        age_range=compute_age_range(account.birth_year),
        sex=normalize_sex(account.sex),
        blood_type=normalize_blood_type(account.blood_type),
        height_cm=account.height_cm,
        weight_kg=account.weight_kg,
        bmi=compute_bmi(account.height_cm, account.weight_kg),
        chronic_conditions=account.chronic_conditions or [],
        allergies=account.allergies or [],
        surgeries=account.surgeries or [],
        current_medications=account.current_medications or [],
        family_history=account.family_history or [],
        emergency_contact_note=account.emergency_contact_note,
        **answer_statuses(account, filter_meaningful_items),
        snapshot_json=account.snapshot_json or {},
    )


def _doc_to_out(doc: MedicalDocument) -> DocumentOut:
    bios = [
        BiomarkerOut(
            id=b.id,
            canonical_code=b.canonical_code,
            display_name=b.display_name,
            raw_name=b.raw_name,
            raw_value=b.raw_value,
            raw_unit=b.raw_unit,
            normalized_value=b.normalized_value,
            normalized_unit=b.normalized_unit,
            ref_low=b.ref_low,
            ref_high=b.ref_high,
            value_text=b.value_text,
            status_flag=b.status_flag,
            needs_confirmation=b.needs_confirmation,
            confirmed_by_user=b.confirmed_by_user,
            observed_date=b.observed_date,
        )
        for b in doc.biomarkers
    ]
    study_label = detect_study_label(doc.scrubbed_text, doc.title) if doc.doc_type == IMAGING else None
    # Старые документы: заголовок был именем файла (в нём бывает фамилия) или голым «МРТ»
    title = display_title(
        doc.doc_type, doc.title, doc.scrubbed_text or "", [b.display_name for b in doc.biomarkers]
    )
    return DocumentOut(
        id=doc.id,
        title=title,
        doc_type=doc.doc_type,
        lab_name=doc.lab_name,
        doc_date=doc.doc_date,
        study_label=study_label,
        scrubbed_text_preview=doc.scrubbed_text[:1200],
        clinical_summary=doc.clinical_summary,
        pii_redacted_count=doc.pii_redacted_count,
        pii_redacted_types=doc.pii_redacted_types or [],
        user_verified=doc.user_verified,
        biomarkers=bios,
    )


@router.get("/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "zero_pii_mode": True,
        "ocr_available": ocr_available(),
        "speech_available": speech.speech_installed(),
        "openrouter_configured": bool(settings.openrouter_api_key.strip()),
        "key_masked": mask_api_key(settings.openrouter_api_key),
        "consilium_models": [
            settings.model_expert_1,
            settings.model_expert_2,
            settings.model_expert_3,
        ],
        "synthesizer_model": settings.model_synthesizer,
    }


@router.get("/settings/llm", dependencies=[Depends(require_admin)])
def get_llm_settings() -> dict[str, Any]:
    return {
        "openrouter_configured": bool(settings.openrouter_api_key.strip()),
        "key_masked": mask_api_key(settings.openrouter_api_key),
        "openrouter_base_url": settings.openrouter_base_url,
        "model_interviewer": settings.model_interviewer,
        "model_expert_1": settings.model_expert_1,
        "model_expert_2": settings.model_expert_2,
        "model_expert_3": settings.model_expert_3,
        "model_expert_fallback": settings.model_expert_fallback,
        "model_synthesizer": settings.model_synthesizer,
    }


@router.post("/settings/llm", dependencies=[Depends(require_admin)])
def update_llm_settings(payload: dict[str, Any]) -> dict[str, Any]:
    updates: dict[str, str] = {}
    if payload.get("clear_key") is True:
        updates["openrouter_api_key"] = ""
    elif isinstance(payload.get("openrouter_api_key"), str) and payload["openrouter_api_key"].strip():
        updates["openrouter_api_key"] = payload["openrouter_api_key"].strip()

    for field_name in (
        "openrouter_base_url",
        "model_interviewer",
        "model_expert_1",
        "model_expert_2",
        "model_expert_3",
        "model_expert_fallback",
        "model_synthesizer",
    ):
        val = payload.get(field_name)
        if isinstance(val, str) and val.strip():
            updates[field_name] = val.strip()

    if updates:
        save_runtime_llm_config(updates)

    return get_llm_settings()


@router.get("/admin/feedback", dependencies=[Depends(require_admin)])
def get_admin_feedback(limit: int = 50, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Сводка оценок «Разбор помог?» для админки.

    Только оценка, обезличенный комментарий и дата разбора: без id сессии,
    аккаунта, жалоб и прочего, по чему можно узнать человека.
    """
    limit = max(1, min(limit, 200))
    rated = ConsiliumSession.user_rating.isnot(None)

    distribution = {str(star): 0 for star in range(1, 6)}
    for rating, count in (
        db.query(ConsiliumSession.user_rating, func.count())
        .filter(rated)
        .group_by(ConsiliumSession.user_rating)
        .all()
    ):
        if 1 <= int(rating) <= 5:
            distribution[str(int(rating))] = int(count)
    total = sum(distribution.values())
    average = (
        round(sum(int(star) * n for star, n in distribution.items()) / total, 2) if total else None
    )
    sessions_total = db.query(func.count(ConsiliumSession.id)).scalar() or 0

    comment_rows = (
        db.query(ConsiliumSession.user_rating, ConsiliumSession.user_feedback_note, ConsiliumSession.created_at)
        .filter(rated, ConsiliumSession.user_feedback_note.isnot(None), ConsiliumSession.user_feedback_note != "")
        .order_by(ConsiliumSession.created_at.desc())
        .limit(limit)
        .all()
    )
    comments = [
        {
            "rating": int(rating),
            # Дата без времени: точное время помогает сопоставить отзыв с человеком
            "date": created_at.date().isoformat() if created_at else None,
            "note": note,
        }
        for rating, note, created_at in comment_rows
    ]
    return {
        "total_ratings": total,
        "sessions_total": int(sessions_total),
        "average": average,
        "distribution": distribution,
        "comments": comments,
    }


@router.post("/profile", response_model=ProfileResponse)
def upsert_profile(
    payload: ProfileUpsertRequest,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> ProfileResponse:
    ensure_owner(payload.account_id, account)
    # Частичное обновление: меняем только присланные поля. Иначе форма, которая не знает
    # про операции или семейный анамнез, молча стирала бы их пустыми списками.
    sent = payload.model_fields_set

    # Скаляры: присланное значение (в том числе null) записываем, пропущенное не трогаем.
    for field in ("birth_year", "sex", "blood_type", "height_cm", "weight_kg"):
        if field in sent:
            setattr(account, field, getattr(payload, field))
    if "emergency_contact_note" in sent:
        note = payload.emergency_contact_note
        account.emergency_contact_note = note[:255] if note else None

    def clean_list(items: list[str] | None) -> list[str]:
        return filter_meaningful_items([scrub_text_pii(x).scrubbed_text for x in (items or []) if x.strip()])

    for field in ("chronic_conditions", "allergies", "surgeries", "family_history"):
        if field in sent:
            setattr(account, field, clean_list(getattr(payload, field)))
    if "current_medications" in sent:
        account.current_medications = [
            m.model_dump() for m in (payload.current_medications or []) if m.name.strip()
        ]
    # Сырые строки до отсева заглушек («нет», «не знаю») — только для присланных списков
    raw_by_field = {
        "allergies": payload.allergies if "allergies" in sent else None,
        "chronic_conditions": payload.chronic_conditions if "chronic_conditions" in sent else None,
        "current_medications": (
            [m.name for m in (payload.current_medications or [])] if "current_medications" in sent else None
        ),
    }
    for list_field, status_field in ANSWER_STATUS_FIELDS.items():
        setattr(
            account,
            status_field,
            resolve_answer_status(
                getattr(account, list_field),
                getattr(payload, status_field) if status_field in payload.model_fields_set else None,
                getattr(account, status_field),
                raw_by_field[list_field],
            ),
        )
    db.commit()
    account = _refresh_account_snapshot(db, account)
    return _account_to_profile_response(account)


@router.get("/profile/{account_id}", response_model=ProfileResponse)
def get_profile(account_id: str, account: Account = Depends(get_current_account)) -> ProfileResponse:
    ensure_owner(account_id, account)
    return _account_to_profile_response(account)


def _ingest_scrubbed_document(
    db: Session,
    account: Account,
    title: str,
    doc_type: str,
    scrub_text: str,
    redacted_count: int,
    redacted_types: list[str],
    detected_birth_year: int | None,
    explicit_date: str | None = None,
    keep_title: bool = True,
    ocr_check_text: str | None = None,
) -> MedicalDocument:
    if account.birth_year is None and detected_birth_year is not None:
        account.birth_year = detected_birth_year

    lab_name = detect_lab_name(scrub_text)
    parsed_bios = parse_lab_biomarkers(scrub_text)
    study_date: str | None = None

    if doc_type not in DOC_TYPES:
        # Имя файла помогает понять тип («УЗИ_щитовидки.pdf»), но заголовком не становится
        doc_type = classify_document(scrub_text, title, biomarkers_found=len(parsed_bios))

    if doc_type == LAB_REPORT:
        # Таблицу бланка читает внешняя модель (по обезличенному тексту), регулярный разбор — сверка и запас
        parsed_bios, study_date, _source = extract_lab_results(scrub_text)
        if ocr_check_text is not None:
            parsed_bios = reconcile_ocr_readings(parsed_bios, ocr_check_text)
        summary = (
            f"Извлечено показателей: {len(parsed_bios)}"
            if parsed_bios
            else scrub_text[:240].replace("\n", " ").strip()
        )
    else:
        # УЗИ, МРТ, выписки: храним заключение врача, показатели не выделяем
        parsed_bios = []
        summary = extract_conclusion(scrub_text)

    doc_date = explicit_date or study_date or detect_document_date(scrub_text)

    if (
        not keep_title
        or looks_like_filename(title)
        or not title.strip()
        or title.strip() == "Бланк анализа / Выписка"
    ):
        title = auto_title(
            doc_type,
            [b.display_name for b in sorted(parsed_bios, key=lambda x: x.value_text is not None)],
            detect_study_label(scrub_text, title) if doc_type == IMAGING else None,
        )
        if doc_type == IMAGING:
            # «МРТ пояснично-крестцового отдела позвоночника», а не просто «МРТ»
            title = study_title(scrub_text) or title

    doc = MedicalDocument(
        account_id=account.id,
        title=title[:200],
        doc_type=doc_type,
        lab_name=lab_name,
        doc_date=doc_date,
        scrubbed_text=scrub_text,
        clinical_summary=summary,
        pii_redacted_count=redacted_count,
        pii_redacted_types=redacted_types,
        user_verified=all(not b.needs_confirmation for b in parsed_bios) if parsed_bios else True,
    )
    db.add(doc)
    db.flush()

    for pb in parsed_bios:
        obs = BiomarkerObservation(
            account_id=account.id,
            document_id=doc.id,
            canonical_code=pb.canonical_code,
            display_name=pb.display_name,
            raw_name=pb.raw_name,
            raw_value=pb.raw_value,
            raw_unit=pb.raw_unit,
            normalized_value=pb.normalized_value,
            normalized_unit=pb.normalized_unit,
            ref_low=pb.ref_low,
            ref_high=pb.ref_high,
            value_text=pb.value_text,
            status_flag=pb.status_flag,
            needs_confirmation=pb.needs_confirmation,
            confirmed_by_user=not pb.needs_confirmation,
            observed_date=doc_date,
        )
        db.add(obs)

    db.commit()
    _refresh_account_snapshot(db, account)
    db.refresh(doc)
    return doc


@router.post("/documents/ingest-text", response_model=DocumentOut)
def ingest_text_document(
    payload: TextDocumentIngestRequest,
    request: Request,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> DocumentOut:
    ensure_owner(payload.account_id, account)
    rate_limit.enforce("upload", request, account.id)

    scrub = scrub_document_text(payload.raw_text)
    doc = _ingest_scrubbed_document(
        db=db,
        account=account,
        title=scrub_text_pii(payload.title).scrubbed_text,
        doc_type=payload.doc_type,
        scrub_text=scrub.scrubbed_text,
        redacted_count=scrub.redacted_count,
        redacted_types=scrub.redacted_types,
        detected_birth_year=scrub.detected_birth_year,
        explicit_date=payload.doc_date,
    )
    return _doc_to_out(doc)


MAX_PHOTO_PAGES = 6


def _is_image_upload(file: UploadFile) -> bool:
    return (file.content_type or "").lower().startswith("image/") or (file.filename or "").lower().endswith(
        (*IMAGE_EXTENSIONS, ".heic", ".heif")
    )


@router.post("/documents/upload", response_model=DocumentOut)
async def upload_document_file(
    request: Request,
    account_id: str | None = Form(None),
    doc_type: str = Form("auto"),
    doc_date: str | None = Form(None),
    file: UploadFile = File(...),
    # Остальные страницы того же документа, если его сняли несколькими фото
    more_pages: list[UploadFile] = File([]),
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> DocumentOut:
    ensure_owner(account_id, account)
    rate_limit.enforce("upload", request, account.id)

    if len(more_pages) >= MAX_PHOTO_PAGES:
        raise HTTPException(status_code=400, detail=f"В одном документе может быть не больше {MAX_PHOTO_PAGES} фото")
    if more_pages and not all(_is_image_upload(f) for f in (file, *more_pages)):
        raise HTTPException(status_code=400, detail="Объединить в один документ можно только фото")

    pages: list[bytes] = []
    for upload in (file, *more_pages):
        page = await upload.read()
        if len(page) > 15 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Файл превышает лимит 15 МБ")
        pages.append(page)
    raw_bytes = pages[0]

    filename = file.filename or "Бланк анализа"
    safe_title = scrub_text_pii(filename).scrubbed_text

    ctype = (file.content_type or "").lower()
    if filename.lower().endswith(".pdf") or "pdf" in ctype:
        try:
            # OCR и разбор PDF занимают секунды: в отдельном потоке, чтобы сервер отвечал остальным
            _clean_pdf_bytes, scrub = await _in_ocr_pool(scrub_pdf_bytes_in_memory, raw_bytes)
        except (PiiServiceUnavailable, OcrBusy):
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Не удалось прочитать PDF-файл: {exc}") from exc
    elif _is_image_upload(file):
        # Фото бланка: распознаём текст у себя, сама картинка нигде не сохраняется
        if not ocr_available():
            raise HTTPException(
                status_code=400,
                detail="Распознавание фото на этом сервере не настроено. Загрузите PDF или вставьте текст.",
            )
        if any((f.filename or "").lower().endswith((".heic", ".heif")) for f in (file, *more_pages)):
            raise HTTPException(
                status_code=400,
                detail="Формат HEIC пока не поддерживается. Выберите фото из галереи телефона или сохраните его как JPEG.",
            )
        try:
            scrub = await _in_ocr_pool(scrub_image_document_in_memory, *pages)
        except PageNotRecognized as exc:
            which = f" на фото {exc.page} из {len(pages)}" if len(pages) > 1 else ""
            raise HTTPException(
                status_code=400,
                detail=f"Не получилось распознать текст{which}. Переснимите бланк ровно, при хорошем свете, или загрузите PDF.",
            ) from exc
    else:
        try:
            decoded_text = raw_bytes.decode("utf-8", errors="replace")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Неподдерживаемый формат файла: {exc}") from exc
        scrub = await asyncio.to_thread(scrub_document_text, decoded_text)

    if not scrub.scrubbed_text.strip():
        raise HTTPException(
            status_code=400,
            detail="Не получилось распознать текст. Сфотографируйте бланк ровно, при хорошем свете, или загрузите PDF.",
        )

    # Разбор бланка внешней моделью занимает секунды: в отдельном потоке
    doc = await asyncio.to_thread(
        _ingest_scrubbed_document,
        db=db,
        account=account,
        title=safe_title,
        doc_type=doc_type,
        scrub_text=scrub.scrubbed_text,
        redacted_count=scrub.redacted_count,
        redacted_types=scrub.redacted_types,
        detected_birth_year=scrub.detected_birth_year,
        explicit_date=doc_date,
        keep_title=False,
        ocr_check_text=scrub.ocr_check_text,
    )
    return _doc_to_out(doc)


@router.get("/documents/{account_id}", response_model=list[DocumentOut])
def list_documents(
    account_id: str,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> list[DocumentOut]:
    ensure_owner(account_id, account)
    docs = (
        db.query(MedicalDocument)
        .filter(MedicalDocument.account_id == account_id)
        .order_by(MedicalDocument.doc_date.desc(), MedicalDocument.created_at.desc())
        .all()
    )
    return [_doc_to_out(d) for d in docs]


@router.delete("/documents/{document_id}")
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    """Удаляет документ вместе с его показателями (только свой)."""
    doc = (
        db.query(MedicalDocument)
        .filter(MedicalDocument.id == document_id, MedicalDocument.account_id == account.id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Документ не найден")
    removed = len(doc.biomarkers)
    db.delete(doc)  # показатели удаляются каскадом (cascade="all, delete-orphan")
    db.commit()
    # Срез для консилиума и листа врача пересобираем без удалённого документа
    _refresh_account_snapshot(db, account)
    return {"deleted": True, "biomarkers_removed": removed}


@router.post("/documents/{document_id}/confirm", response_model=DocumentOut)
def confirm_document_biomarkers(
    document_id: str,
    payload: DocumentConfirmRequest,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> DocumentOut:
    doc = (
        db.query(MedicalDocument)
        .filter(MedicalDocument.id == document_id, MedicalDocument.account_id == account.id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Документ не найден")

    by_id = {b.id: b for b in doc.biomarkers}
    for item in payload.items:
        obs = by_id.get(item.biomarker_id)
        if not obs:
            continue
        if item.remove:
            doc.biomarkers.remove(obs)  # удаляется каскадом (delete-orphan)
            continue
        if obs.value_text is not None:
            fixed = scrub_text_pii((item.corrected_text or "").strip()).scrubbed_text[:80]
            if fixed:
                obs.value_text = fixed
                obs.status_flag = qualitative_status(fixed)
        else:
            mult = obs.normalized_value / obs.raw_value if obs.raw_value != 0 else 1.0
            sent = item.model_fields_set
            low = item.corrected_ref_low if "corrected_ref_low" in sent else None
            high = item.corrected_ref_high if "corrected_ref_high" in sent else None
            if low is not None and high is not None and low > high:
                raise HTTPException(status_code=400, detail="Нижняя граница нормы больше верхней")
            if "corrected_ref_low" in sent:
                obs.ref_low = round(low * mult, 3) if low is not None else None
            if "corrected_ref_high" in sent:
                obs.ref_high = round(high * mult, 3) if high is not None else None
            if item.corrected_value is not None:
                obs.raw_value = item.corrected_value
                obs.normalized_value = round(item.corrected_value * mult, 3)
            obs.status_flag = status_for_value(obs.normalized_value, obs.ref_low, obs.ref_high)
        obs.confirmed_by_user = item.confirmed
        obs.needs_confirmation = not item.confirmed

    doc.user_verified = all(not b.needs_confirmation for b in doc.biomarkers)
    db.commit()
    _refresh_account_snapshot(db, account)
    db.refresh(doc)
    return _doc_to_out(doc)


@router.get("/biomarkers/{account_id}/trends")
def get_biomarker_trends(
    account_id: str,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    ensure_owner(account_id, account)
    bios = (
        db.query(BiomarkerObservation)
        .filter(BiomarkerObservation.account_id == account_id)
        .order_by(BiomarkerObservation.observed_date.asc())
        .all()
    )
    series_map: dict[str, dict[str, Any]] = {}
    for b in bios:
        entry = series_map.setdefault(
            b.canonical_code,
            {
                "code": b.canonical_code,
                "name": b.display_name,
                "unit": b.normalized_unit,
                "ref_low": None,
                "ref_high": None,
                "points": [],
            },
        )
        # Норма серии — из последнего бланка, где она указана
        if b.ref_low is not None or b.ref_high is not None:
            entry["ref_low"], entry["ref_high"] = b.ref_low, b.ref_high
        entry["points"].append((b, b.ref_low is not None or b.ref_high is not None))

    for entry in series_map.values():
        points = []
        for b, has_own_ref in entry["points"]:
            if b.value_text is not None:
                status = b.status_flag
            elif has_own_ref:
                status = status_for_value(b.normalized_value, b.ref_low, b.ref_high)
            else:
                # Со скана норма могла не распознаться: сравниваем с нормой других бланков,
                # а если её нет нигде — честно говорим, что норма неизвестна
                status = status_for_value(b.normalized_value, entry["ref_low"], entry["ref_high"])
            points.append(
                {
                    "id": b.id,
                    "date": b.observed_date,
                    "value": b.normalized_value,
                    "raw_value": b.raw_value,
                    "raw_unit": b.raw_unit,
                    "value_text": b.value_text,
                    "status": status,
                }
            )
        entry["points"] = points
    # Качественные тесты («отрицательный») — после числовых показателей
    series = sorted(series_map.values(), key=lambda e: e["points"][-1]["value_text"] is not None)
    return {"series": series}


@router.post("/doctor-share", response_model=DoctorShareOut)
def create_doctor_share_link(
    payload: DoctorShareCreateRequest,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> DoctorShareOut:
    ensure_owner(payload.account_id, account)

    if payload.consilium_session_id:
        row = _own_session(db, account, payload.consilium_session_id)
        if row.subject == "other":
            # Ссылка открывает лист владельца: чужую жалобу к нему не пристёгиваем
            raise HTTPException(status_code=400, detail="Для разбора другого человека ссылка не создаётся, используйте печать")
    token = secrets.token_urlsafe(24)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=payload.ttl_minutes)
    link = DoctorShareLink(
        token=token,
        account_id=account.id,
        mode=payload.mode,
        expires_at=expires_at,
        consilium_session_id=payload.consilium_session_id,
        hidden_sections=sorted(set(payload.hidden_sections)) or None,
    )
    db.add(link)
    db.commit()
    return DoctorShareOut(
        token=token,
        mode=payload.mode,
        expires_at=expires_at,
        share_path=f"/doctor/{token}",
    )


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


SHEET_SECTIONS = ("complaint", "answers", "allergies", "medications", "labs")


def _parse_hidden_sections(raw: str | list[str] | None) -> set[str]:
    items = raw.split(",") if isinstance(raw, str) else (raw or [])
    return {x.strip() for x in items if x.strip() in SHEET_SECTIONS}


def _current_complaint(row: ConsiliumSession, hidden: set[str]) -> dict[str, Any]:
    """Жалоба и ответы на уточняющие вопросы со слов пациента. Выводов ИИ здесь нет."""
    answers = [
        {"question": str(q), "answer": str(a).strip()}
        for q, a in (row.clarifications or {}).items()
        if str(a).strip()
    ]
    return {
        "date": row.created_at.isoformat() if row.created_at else None,
        "subject": row.subject or "self",
        "complaints": None if "complaint" in hidden else row.complaints,
        "answers": [] if "answers" in hidden else answers,
    }


def _doctor_sheet_payload(
    db: Session,
    account: Account,
    session_id: str | None = None,
    hidden: set[str] | None = None,
) -> dict[str, Any]:
    """
    Одностраничная клиническая выжимка для очного врача / бригады скорой.
    СТРОГОЕ ЮРИДИЧЕСКОЕ ТРЕБОВАНИЕ (Письмо Росздравнадзора № 02И-297/20):
    здесь НИКОГДА не выводятся гипотезы или советы ИИ-консилиума — только объективные
    факты из личного архива пациента (хроника, аллергии, лекарства, динамика анализов).
    """
    hidden = set(hidden or ())
    current = None
    if session_id:
        row = (
            db.query(ConsiliumSession)
            .filter(ConsiliumSession.id == session_id, ConsiliumSession.account_id == account.id)
            .first()
        )
        if row is not None:
            current = _current_complaint(row, hidden)
    if current and current["subject"] == "other":
        # Лист для другого человека: только его жалоба и ответы, ничего из медкарты владельца
        return {
            "legal_notice": (
                "Жалобы и ответы на уточняющие вопросы со слов обратившегося. "
                "Не содержит автоматических диагностических заключений ИИ."
            ),
            "for_other": True,
            "hidden_sections": sorted(hidden),
            "current_complaint": current,
            "patient_facts": {},
            "abnormal_biomarker_trends": [],
            "all_latest_biomarkers": [],
            "recent_clinical_notes": [],
        }
    payload = _owner_sheet_payload(db, account)
    payload["current_complaint"] = current
    payload["hidden_sections"] = sorted(hidden)
    pf = payload["patient_facts"]
    # Скрытые разделы убираем из данных, а не только со страницы: ссылка не должна их отдавать
    if "allergies" in hidden:
        pf["allergies"], pf["allergies_status"] = [], "hidden"
    if "medications" in hidden:
        pf["current_medications"], pf["medications_status"] = [], "hidden"
    if "labs" in hidden:
        payload["abnormal_biomarker_trends"] = []
        payload["all_latest_biomarkers"] = []
        payload["recent_clinical_notes"] = []
    return payload


def _owner_sheet_payload(db: Session, account: Account) -> dict[str, Any]:
    # Пересобираем сводку при открытии: врач видит актуальные анализы в текущем формате чисел
    account = _refresh_account_snapshot(db, account)
    snapshot = account.snapshot_json or {}
    return {
        "legal_notice": (
            "Структурированная выписка из личного архива документов пациента (со слов и бланков пациента). "
            "Не содержит автоматических диагностических заключений ИИ."
        ),
        "patient_facts": {
            "sex": normalize_sex(account.sex) or "не указан",
            "birth_year": account.birth_year,
            "age_range": compute_age_range(account.birth_year),
            "blood_type": normalize_blood_type(account.blood_type),
            "height_cm": account.height_cm,
            "weight_kg": account.weight_kg,
            "bmi": compute_bmi(account.height_cm, account.weight_kg),
            "allergies": filter_meaningful_items(account.allergies),
            "chronic_conditions": filter_meaningful_items(account.chronic_conditions),
            "surgeries": filter_meaningful_items(account.surgeries),
            "current_medications": account.current_medications or [],
            "family_history": account.family_history or [],
            "emergency_contact_note": account.emergency_contact_note,
            # unknown — не заполнено, none — «нет» со слов пациента, dont_know — пациент не знает
            **answer_statuses(account, filter_meaningful_items),
        },
        "abnormal_biomarker_trends": snapshot.get("abnormal_biomarker_trends", []),
        "all_latest_biomarkers": snapshot.get("all_latest_biomarkers", []),
        # Исследования и выписки: до 15 самых свежих по дате исследования
        "recent_clinical_notes": snapshot.get("doctor_sheet_notes", snapshot.get("recent_clinical_notes", [])),
    }


@router.get("/doctor-share")
def list_doctor_share_links(
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> list[dict[str, Any]]:
    """Действующие ссылки владельца: чтобы их было видно и можно было отключить после перезагрузки."""
    now = datetime.now(timezone.utc)
    links = (
        db.query(DoctorShareLink)
        .filter(DoctorShareLink.account_id == account.id, DoctorShareLink.revoked.is_(False))
        .order_by(DoctorShareLink.created_at.desc())
        .all()
    )
    return [
        {
            "token": link.token,
            "mode": link.mode,
            "expires_at": _aware(link.expires_at).isoformat(),
            "views_count": link.views_count,
            "share_path": f"/doctor/{link.token}",
        }
        for link in links
        if _aware(link.expires_at) > now
    ]


@router.get("/doctor-sheet")
def read_own_doctor_sheet(
    session_id: str | None = None,
    hide: str | None = None,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    """Лист для врача самому владельцу: показать с экрана или распечатать без публичной ссылки.

    session_id — добавить жалобу и ответы из разбора; hide — разделы через запятую, которые не включать.
    """
    if session_id:
        _own_session(db, account, session_id)  # 404 для чужого или удалённого разбора
    return _doctor_sheet_payload(db, account, session_id, _parse_hidden_sections(hide))


@router.get("/doctor-share/{token}")
def read_doctor_view(
    token: str,
    db: Session = Depends(get_db),
    session: AuthSession | None = Depends(get_optional_session),
) -> dict[str, Any]:
    """Лист для врача по временной ссылке (без входа)."""
    link = db.query(DoctorShareLink).filter(DoctorShareLink.token == token).first()
    if not link or link.revoked:
        raise HTTPException(status_code=404, detail="Ссылка недействительна или отозвана пациентом")

    exp = _aware(link.expires_at)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="Срок действия временной ссылки истёк")

    account = db.query(Account).filter(Account.id == link.account_id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Профиль не найден")

    # Просмотры самого владельца не считаются просмотрами врача.
    if session is None or session.account_id != link.account_id:
        link.views_count += 1
        db.commit()

    return {
        "mode": link.mode,
        "expires_at": exp.isoformat(),
        "views_count": link.views_count,
        **_doctor_sheet_payload(
            db, account, link.consilium_session_id, _parse_hidden_sections(link.hidden_sections)
        ),
    }


@router.delete("/doctor-share/{token}")
def revoke_doctor_share_link(
    token: str,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    link = (
        db.query(DoctorShareLink)
        .filter(DoctorShareLink.token == token, DoctorShareLink.account_id == account.id)
        .first()
    )
    if not link:
        raise HTTPException(status_code=404, detail="Ссылка не найдена")
    link.revoked = True
    db.commit()
    return {"revoked": True, "token": token}


@router.post("/speech/transcribe")
async def transcribe_speech(
    request: Request,
    audio: UploadFile = File(...),
    account: Account = Depends(get_current_account),
) -> dict[str, str]:
    """Голос → текст жалобы. Запись распознаётся в памяти нашего сервера и сразу удаляется."""
    rate_limit.enforce("speech", request, account.id)
    raw = await audio.read(speech.MAX_AUDIO_BYTES + 1)
    try:
        text = await asyncio.to_thread(speech.transcribe, raw)
    except speech.SpeechUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except speech.SpeechError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        del raw
    return {"text": text}


@router.post("/consilium/attachments")
async def prepare_consilium_attachment(
    request: Request,
    file: UploadFile = File(...),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    """
    Обезличивает одно вложение к жалобе и возвращает его клиенту. Ничего не сохраняет:
    фото перекодируется без EXIF/геометок, из PDF и TXT остаётся только текст после PII-фильтра.
    """
    rate_limit.enforce("upload", request, account.id)
    raw = await file.read()
    try:
        # OCR фото и PDF в отдельном потоке: главный цикл сервера не блокируется
        return await _in_ocr_pool(prepare_attachment, file.filename or "", file.content_type, raw)
    except AttachmentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _split_attachments(
    items: list[ConsiliumAttachment],
) -> tuple[list[dict[str, str]], list[str]]:
    """Делит вложения на тексты и фото, заново проверяя всё, что пришло от клиента."""
    if len(items) > MAX_ATTACHMENTS:
        raise HTTPException(status_code=400, detail=f"Не больше {MAX_ATTACHMENTS} вложений")
    documents: list[dict[str, str]] = []
    images: list[str] = []
    for item in items:
        # Имя файла моделям не нужно и может содержать фамилию
        name = f"Документ {len(documents) + 1}"
        if item.kind == "image":
            if not item.data_base64:
                continue
            try:
                images.append(resanitize_image_base64(item.data_base64).data_base64)
            except AttachmentError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif item.text and item.text.strip():
            documents.append(
                {
                    "name": name,
                    "text": scrub_document_text(item.text).scrubbed_text[:MAX_DOC_TEXT_CHARS],
                }
            )
    return documents, images


def _snapshot_for_subject(account: Account, subject: str) -> dict[str, Any]:
    """
    Разбор «для другого человека»: профиль, лекарства, аллергии и анализы владельца аккаунта
    к чужим жалобам не относятся и только сбили бы консилиум. Модели видят одни жалобы.
    """
    if subject == "other":
        return {}
    return account.snapshot_json or {}


@router.post("/consilium/interview", response_model=InterviewResponse)
async def consilium_interview(
    payload: InterviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> InterviewResponse:
    ensure_owner(payload.account_id, account)
    # Экран скорой не ограничиваем: он не обращается к моделям
    if not check_red_flags(payload.complaints):
        rate_limit.enforce("interview", request, account.id)
    if payload.subject == "self":
        account = _refresh_account_snapshot(db, account)
    snapshot = _snapshot_for_subject(account, payload.subject)
    documents, images = await asyncio.to_thread(_split_attachments, payload.attachments)
    res = await generate_interview_questions(
        payload.complaints, snapshot, documents=documents, images_base64=images
    )
    return InterviewResponse(**res)


@router.post("/consilium/run")
async def consilium_execute(
    payload: ConsiliumRunRequest,
    request: Request,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    ensure_owner(payload.account_id, account)
    # Экран скорой не ограничиваем: при красном флаге модели не вызываются (те же слова, что в run_blind_consilium)
    if not check_consult_red_flags(payload.complaints, payload.clarifications):
        rate_limit.enforce("consilium_run", request, account.id)
    # Пересобираем: в сохранённой раньше сводке нет пометок о непроверенных показателях
    if payload.subject == "self":
        account = _refresh_account_snapshot(db, account)

    snapshot = _snapshot_for_subject(account, payload.subject)
    documents, images = await asyncio.to_thread(_split_attachments, payload.attachments)
    try:
        result = await run_blind_consilium(
            complaints=payload.complaints,
            clarifications=payload.clarifications,
            snapshot=snapshot,
            documents=documents,
            images_base64=images,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    session_row = ConsiliumSession(
        account_id=account.id,
        request_uuid=result["request_uuid"],
        complaints=scrub_text_pii(payload.complaints).scrubbed_text,
        clarifications={
            k: scrub_text_pii(v).scrubbed_text for k, v in payload.clarifications.items()
        },
        red_flag_triggered=result["red_flag_triggered"],
        red_flag_payload=result["red_flag_payload"],
        anonymized_case_json=result["anonymized_case"],
        expert_opinions_json=result["expert_opinions"],
        synthesis_json=result["synthesis"],
        models_used=result["models_used"],
        post_filter_modified=result["post_filter_modified"],
        subject=payload.subject,
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)

    return _session_to_result(session_row)


def _session_to_result(row: ConsiliumSession) -> dict[str, Any]:
    """Полный результат разбора: тот же вид, что отдаёт /consilium/run, плюс поля истории."""
    return {
        "session_id": row.id,
        "request_uuid": row.request_uuid,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "complaints": row.complaints,
        "subject": row.subject,
        "red_flag_triggered": row.red_flag_triggered,
        "red_flag": row.red_flag_payload,
        "expert_opinions": row.expert_opinions_json,
        "synthesis": row.synthesis_json,
        "models_used": row.models_used,
        "user_rating": row.user_rating,
        "outcome_note": row.outcome_note,
        "outcome_updated_at": row.outcome_updated_at.isoformat() if row.outcome_updated_at else None,
    }


def _own_session(db: Session, account: Account, session_id: str) -> ConsiliumSession:
    row = (
        db.query(ConsiliumSession)
        .filter(ConsiliumSession.id == session_id, ConsiliumSession.account_id == account.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Разбор не найден")
    return row


HISTORY_COMPLAINT_PREVIEW = 160


@router.get("/consilium/history")
def list_consilium_history(
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> list[dict[str, Any]]:
    """«Мои разборы»: краткий список, новые сверху. Полный разбор — GET /consilium/history/{id}."""
    rows = (
        db.query(ConsiliumSession)
        .filter(ConsiliumSession.account_id == account.id)
        .order_by(ConsiliumSession.created_at.desc())
        .limit(200)
        .all()
    )
    items: list[dict[str, Any]] = []
    for r in rows:
        synth = r.synthesis_json or {}
        complaint = " ".join((r.complaints or "").split())
        if len(complaint) > HISTORY_COMPLAINT_PREVIEW:
            complaint = complaint[: HISTORY_COMPLAINT_PREVIEW - 1].rstrip() + "…"
        items.append(
            {
                "session_id": r.id,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "complaints_preview": complaint,
                "subject": r.subject,
                "red_flag_triggered": r.red_flag_triggered,
                "urgency_level": synth.get("urgency_level"),
                "recommended_specialist": synth.get("recommended_specialist"),
                "has_outcome": bool(r.outcome_note),
            }
        )
    return items


@router.get("/consilium/history/{session_id}")
def get_consilium_history_item(
    session_id: str,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    return _session_to_result(_own_session(db, account, session_id))


@router.delete("/consilium/history/{session_id}")
def delete_consilium_history_item(
    session_id: str,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    row = _own_session(db, account, session_id)
    db.delete(row)
    db.commit()
    return {"deleted": True, "session_id": session_id}


@router.put("/consilium/history/{session_id}/outcome")
async def save_consilium_outcome(
    session_id: str,
    payload: OutcomeRequest,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    """
    «Чем закончилось?» со слов пользователя. Сюда часто пишут фамилии врачей и названия клиник,
    поэтому текст проходит полную очистку (локальная модель ПДн + правила) до сохранения.
    Если модель ПДн недоступна, текст не сохраняется (обработчик PiiServiceUnavailable вернёт 503).
    """
    row = _own_session(db, account, session_id)
    raw = payload.note.strip()
    if raw:
        scrub = await asyncio.to_thread(scrub_document_text, raw)
        row.outcome_note = scrub.scrubbed_text.strip() or None
        redacted = scrub.redacted_count
    else:
        row.outcome_note = None
        redacted = 0
    row.outcome_updated_at = datetime.now(timezone.utc) if row.outcome_note else None
    db.commit()
    return {
        "saved": True,
        "session_id": session_id,
        "outcome_note": row.outcome_note,
        "outcome_updated_at": row.outcome_updated_at.isoformat() if row.outcome_updated_at else None,
        "redacted_count": redacted,
    }


@router.post("/consilium/{session_id}/feedback")
def submit_consilium_feedback(
    session_id: str,
    payload: FeedbackRequest,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    row = (
        db.query(ConsiliumSession)
        .filter(ConsiliumSession.id == session_id, ConsiliumSession.account_id == account.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Сессия консилиума не найдена")
    row.user_rating = payload.rating
    row.user_feedback_note = scrub_text_pii(payload.note).scrubbed_text if payload.note else None
    db.commit()
    return {"saved": True, "session_id": session_id}


@router.get("/account/{account_id}/export")
def export_account_data(
    account_id: str,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    ensure_owner(account_id, account)
    docs = db.query(MedicalDocument).filter(MedicalDocument.account_id == account_id).all()
    sessions = db.query(ConsiliumSession).filter(ConsiliumSession.account_id == account_id).all()
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": _account_to_profile_response(account).model_dump(),
        "documents": [_doc_to_out(d).model_dump() for d in docs],
        "consilium_history": [
            {
                "id": s.id,
                "created_at": s.created_at.isoformat(),
                "complaints": s.complaints,
                "red_flag_triggered": s.red_flag_triggered,
                "synthesis": s.synthesis_json,
                "models_used": s.models_used,
                "subject": s.subject,
                "outcome_note": s.outcome_note,
            }
            for s in sessions
        ],
    }


@router.delete("/account/{account_id}")
def delete_account_permanently(
    account_id: str,
    db: Session = Depends(get_db),
    account: Account = Depends(get_current_account),
) -> dict[str, Any]:
    ensure_owner(account_id, account)
    db.delete(account)
    db.commit()
    return {"deleted": True, "account_id": account_id}
