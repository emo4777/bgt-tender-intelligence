from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from config.settings import get_setting

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "bgt_tenders.db"
DATABASE_URL = get_setting("BGT_DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH}")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    from models.tender import Base
    import models.document  # noqa: F401
    import models.intelligence  # noqa: F401

    DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    _migrate_intelligence_metadata()


def _migrate_intelligence_metadata() -> None:
    """Apply the additive Phase 4 SQLite migration for existing installations."""
    if engine.dialect.name != "sqlite":
        return
    inspector = inspect(engine)
    if "tender_intelligence" not in inspector.get_table_names():
        return
    existing = {
        column["name"] for column in inspector.get_columns("tender_intelligence")
    }
    additions = {
        "requested_provider": "VARCHAR(30) NOT NULL DEFAULT 'rule_based'",
        "response_time_seconds": "FLOAT NOT NULL DEFAULT 0",
        "input_tokens": "INTEGER NOT NULL DEFAULT 0",
        "output_tokens": "INTEGER NOT NULL DEFAULT 0",
        "total_tokens": "INTEGER NOT NULL DEFAULT 0",
        "fallback_used": "BOOLEAN NOT NULL DEFAULT 0",
        "fallback_reason": "TEXT NOT NULL DEFAULT ''",
    }
    with engine.begin() as connection:
        for column_name, definition in additions.items():
            if column_name not in existing:
                connection.execute(
                    text(
                        f"ALTER TABLE tender_intelligence "
                        f"ADD COLUMN {column_name} {definition}"
                    )
                )


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
