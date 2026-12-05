"""Fill the database: real parts from the desktop app's catalogue (desktop/catalog.json)
plus dummy parts so the website has something to show. Missing parts are added on
every start; parts already in the database are left alone."""

import json
from pathlib import Path

from sqlmodel import Session, select

from app.db import engine
from app.dummy_parts import DUMMY_PARTS, DUMMY_REVIEWS
from app.modelcheck import check_model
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
# Links are specific product pages (checked by hand), so their pictures can be fetched.
VENDORS = {
    "hc-sr04": [
        {"name": "SparkFun", "url": "https://www.sparkfun.com/ultrasonic-distance-sensor-hc-sr04.html"},
        {"name": "Amazon AU", "url": "https://www.amazon.com.au/dp/B07RGB4W8V"},
    ],
    "uno-r3": [{"name": "SparkFun", "url": "https://www.sparkfun.com/products/11021"}],
}

# Extra product-page links for the dummy parts, next to their example store searches.
EXTRA_VENDORS = {
    "tt-motor": [{"name": "Adafruit", "url": "https://www.adafruit.com/product/3777"}],
    "wheel-65mm": [{"name": "Adafruit", "url": "https://www.adafruit.com/product/3766"}],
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
            wanted_vendors = data.get("vendors", []) + EXTRA_VENDORS.get(data["id"], [])
            existing = session.get(Part, data["id"])
            if existing:
                changed = False
                if not existing.images and data["id"] in IMAGES:  # older databases had no pictures
                    existing.images, changed = IMAGES[data["id"]], True
                known = {v["url"] for v in existing.vendors}
                new = [v for v in wanted_vendors if v["url"] not in known]
                old_urls = {"https://www.sparkfun.com/products/15569"}  # replaced by the product page above
                kept = [v for v in existing.vendors if v["url"] not in old_urls]
                if new or len(kept) != len(existing.vendors):
                    existing.vendors, changed = kept + new, True
                if not existing.model_check:
                    existing.model_check, changed = check_model(existing.model_file, existing.model_content), True
                if changed:
                    session.add(existing)
                continue
            fields = {k: v for k, v in data.items() if k in Part.model_fields}
            fields["vendors"] = wanted_vendors
            fields.setdefault("images", IMAGES.get(data["id"], []))
            fields["model_check"] = check_model(fields.get("model_file"), fields.get("model_content"))
            session.add(Part(**fields, approved=True))
        session.commit()
        reviewed = set(session.exec(select(Review.part_id)).all())
        new_reviews = [r for r in DUMMY_REVIEWS if r["part_id"] not in reviewed and session.get(Part, r["part_id"])]
        session.add_all(Review(**r) for r in new_reviews)
        session.commit()
