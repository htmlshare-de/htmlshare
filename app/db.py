"""SQLAlchemy-Engine, Session-Factory und ``Base`` mit Naming-Convention."""
from __future__ import annotations

from typing import Iterator

from sqlalchemy import MetaData, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

# Stabile Constraint-Namen, damit spätere Alembic-Migrationen
# keine ueberraschungen wegen Auto-Naming bekommen.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Gemeinsame Basis für alle ORM-Modelle mit Naming-Convention."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_settings = get_settings()

# pool_pre_ping prüft die Connection vor Wiederverwendung — verhindert
# das "MySQL server has gone away"-Equivalent nach Postgres-Restarts.
engine = create_engine(
    _settings.database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Iterator[Session]:
    """FastAPI-Dependency: liefert eine Session pro Request, schließt sie sauber."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
