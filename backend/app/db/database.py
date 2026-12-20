from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(settings.database_url, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    # create_all не добавляет колонки в уже существующие таблицы: дописываем новые сами
    existing = {c["name"] for c in inspect(engine).get_columns("biomarker_observations")}
    if "value_text" not in existing:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE biomarker_observations ADD COLUMN value_text VARCHAR(80)"))
    # История разборов: «для кого» и «Чем закончилось?»
    session_cols = {c["name"] for c in inspect(engine).get_columns("consilium_sessions")}
    new_session_cols = {
        "subject": "VARCHAR(16)",
        "outcome_note": "TEXT",
        "outcome_updated_at": "TIMESTAMP WITH TIME ZONE",
    }
    for name, col_type in new_session_cols.items():
        if name not in session_cols:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE consilium_sessions ADD COLUMN {name} {col_type}"))
    # Статус ответа «нет / не знаю» для аллергий, хронических болезней и лекарств.
    # Старым аккаунтам с пустым списком остаётся NULL = «не заполнено», не «нет».
    account_cols = {c["name"] for c in inspect(engine).get_columns("accounts")}
    for name in ("allergies_status", "chronic_status", "medications_status"):
        if name not in account_cols:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE accounts ADD COLUMN {name} VARCHAR(16)"))
    # Лист врача по ссылке: какое обращение показать и какие разделы скрыть
    link_cols = {c["name"] for c in inspect(engine).get_columns("doctor_share_links")}
    for name, col_type in {"consilium_session_id": "VARCHAR(36)", "hidden_sections": "JSON"}.items():
        if name not in link_cols:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE doctor_share_links ADD COLUMN {name} {col_type}"))
    # Вариант пола «Другой» убран из анкеты: старые записи переводим в «не указан».
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET sex = NULL WHERE sex = 'other'"))
