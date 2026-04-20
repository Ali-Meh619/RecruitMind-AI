from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()

connect_args = {"check_same_thread": False} if settings.resolved_database_url.startswith("sqlite") else {}
engine = create_engine(settings.resolved_database_url, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    ensure_runtime_schema()


def ensure_runtime_schema() -> None:
    inspector = inspect(engine)
    if not inspector.has_table("resumes"):
        return

    resume_columns = {column["name"] for column in inspector.get_columns("resumes")}
    evaluation_columns = {column["name"] for column in inspector.get_columns("evaluations")} if inspector.has_table("evaluations") else set()
    statements: list[str] = []

    if "parse_error" not in resume_columns:
        statements.append("ALTER TABLE resumes ADD COLUMN parse_error TEXT")
    if "dimension_scores" not in evaluation_columns:
        statements.append("ALTER TABLE evaluations ADD COLUMN dimension_scores JSON")
    if "evidence_claims" not in evaluation_columns:
        statements.append("ALTER TABLE evaluations ADD COLUMN evidence_claims JSON")
    if "job_snapshot" not in evaluation_columns:
        statements.append("ALTER TABLE evaluations ADD COLUMN job_snapshot JSON")

    if not statements:
        return

    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
