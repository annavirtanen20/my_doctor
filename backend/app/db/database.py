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
    # Вариант пола «Другой» убран из анкеты: старые записи переводим в «не указан».
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET sex = NULL WHERE sex = 'other'"))
