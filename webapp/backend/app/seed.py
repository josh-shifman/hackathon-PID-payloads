"""Fill an empty database from the desktop app's catalogue (desktop/catalog.json)."""

import json
from pathlib import Path

from sqlmodel import Session, select

from app.db import engine
from app.models import Part

DESKTOP = Path(__file__).resolve().parents[3] / "desktop"

# Website-only data. Prices are left empty until someone checks them.
VENDORS = {
    "hc-sr04": [{"name": "SparkFun", "url": "https://www.sparkfun.com/products/15569"}],
}


def seed_if_empty() -> None:
    catalog_path = DESKTOP / "catalog.json"
    if not catalog_path.exists():
        return
    with Session(engine) as session:
        if session.exec(select(Part)).first():
            return
        for entry in json.loads(catalog_path.read_text("utf-8")):
            model_path = DESKTOP / entry["model"] if entry.get("model") else None
            session.add(
                Part(
                    id=entry["id"],
                    kind=entry["kind"],
                    name=entry["name"],
                    subtitle=entry.get("subtitle", ""),
                    version=entry.get("version", "1.0"),
                    description=entry.get("description", ""),
                    source=entry.get("source"),
                    reference=entry.get("reference"),
                    provenance=entry.get("provenance", ""),
                    specs=entry.get("specs", {}),
                    behavior=entry.get("behavior", {}),
                    vendors=VENDORS.get(entry["id"], []),
                    model_file=model_path.name if model_path else None,
                    model_content=model_path.read_text("utf-8") if model_path and model_path.exists() else None,
                    approved=True,
                )
            )
        session.commit()
