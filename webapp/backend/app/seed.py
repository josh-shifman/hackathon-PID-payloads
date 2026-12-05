"""Fill the database: real parts from the desktop app's catalogue (desktop/catalog.json)
plus dummy parts so the website has something to show. Missing parts are added on
every start; parts already in the database are left alone."""

import json
from pathlib import Path

from sqlmodel import Session

from app.db import engine
from app.dummy_parts import DUMMY_PARTS
from app.models import Part

DESKTOP = Path(__file__).resolve().parents[3] / "desktop"

# Website-only data for the real parts. Prices left empty until someone checks them.
VENDORS = {
    "hc-sr04": [{"name": "SparkFun", "url": "https://www.sparkfun.com/products/15569"}],
}


def desktop_parts() -> list[dict]:
    catalog_path = DESKTOP / "catalog.json"
    if not catalog_path.exists():
        return []
    parts = []
    for entry in json.loads(catalog_path.read_text("utf-8")):
        model_path = DESKTOP / entry["model"] if entry.get("model") else None
        parts.append(
            {
                **{k: entry[k] for k in entry if k not in ("model",)},
                "vendors": VENDORS.get(entry["id"], []),
                "model_file": model_path.name if model_path else None,
                "model_content": model_path.read_text("utf-8") if model_path and model_path.exists() else None,
            }
        )
    return parts


def seed() -> None:
    with Session(engine) as session:
        for data in desktop_parts() + DUMMY_PARTS:
            if session.get(Part, data["id"]):
                continue
            fields = {k: v for k, v in data.items() if k in Part.model_fields}
            session.add(Part(**fields, approved=True))
        session.commit()
