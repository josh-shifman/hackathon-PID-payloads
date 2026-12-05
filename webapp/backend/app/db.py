"""Database setup: one SQLite file, created on first run."""

import os
from pathlib import Path

from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel, create_engine

DATA_DIR = Path(
    os.environ.get("CATALOGUE_DATA_DIR", Path(__file__).resolve().parents[1] / "data")
).expanduser().resolve()
DEFAULT_DB = DATA_DIR / "catalogue.db"
DATABASE_URL = os.environ.get("CATALOGUE_DB_URL", f"sqlite:///{DEFAULT_DB}")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


def init_db() -> None:
    if DATABASE_URL.startswith("sqlite:///"):
        Path(DATABASE_URL.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    SQLModel.metadata.create_all(engine)
    add_missing_columns()


OBJECT_JSON = {"specs", "behavior", "model_check", "params"}


def add_missing_columns() -> None:
    """Keep older database files working when we add new fields to a table.
    (A stand-in for proper migrations while the format is still changing.)"""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in existing:
                    kind = column.type.compile(engine.dialect)
                    default = ""
                    if kind == "JSON":  # object-shaped JSON fields start as {}, list-shaped as []
                        default = " DEFAULT '{}'" if column.name in OBJECT_JSON else " DEFAULT '[]'"
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {kind}{default}'))


def get_session():
    with Session(engine) as session:
        yield session
