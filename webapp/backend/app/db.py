"""Database setup: one SQLite file, created on first run."""

import os
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "catalogue.db"
DATABASE_URL = os.environ.get("CATALOGUE_DB_URL", f"sqlite:///{DEFAULT_DB}")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


def init_db() -> None:
    if DATABASE_URL.startswith("sqlite:///"):
        Path(DATABASE_URL.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
