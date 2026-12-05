"""Fill the database: real parts from the desktop app's catalogue (desktop/catalog.json)
plus dummy parts so the website has something to show. Missing parts are added on
every start; parts already in the database are left alone."""

import json
from pathlib import Path

from sqlmodel import Session, select

from app.db import engine
from app.dummy_parts import DUMMY_PARTS, DUMMY_REVIEWS
from app.models import Part, Review

DESKTOP = Path(__file__).resolve().parents[3] / "desktop"

# Preview pictures rendered with MuJoCo (webapp/scripts/render_previews.py).
IMAGES = {
    "uno-r3": ["/img/board.png"],
    "esp32-devkit": ["/img/board.png"],
    "hc-sr04": ["/img/sensor.png"],
    "tt-motor": ["/img/motor.png"],
    "wheel-65mm": ["/img/wheel.png"],
}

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
            existing = session.get(Part, data["id"])
            if existing:
                if not existing.images and data["id"] in IMAGES:  # older databases had no pictures
                    existing.images = IMAGES[data["id"]]
                    session.add(existing)
                continue
            fields = {k: v for k, v in data.items() if k in Part.model_fields}
            fields.setdefault("images", IMAGES.get(data["id"], []))
            session.add(Part(**fields, approved=True))
        session.commit()
        if not session.exec(select(Review)).first():
            session.add_all(Review(**r) for r in DUMMY_REVIEWS if session.get(Part, r["part_id"]))
            session.commit()
