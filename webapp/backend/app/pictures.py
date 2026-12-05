"""Collect shop pictures for parts, on request or automatically in the background."""

import os
import threading

from sqlmodel import Session, select

from app.db import engine
from app.images import ImageFetchError, image_from_vendor
from app.models import Part

# Store search pages list many products, so they never have one product picture.
SEARCH_MARKERS = ("/s?k=", "catalogsearch", "/w/wholesale", "/search?")


def is_search_page(url: str) -> bool:
    return any(marker in url for marker in SEARCH_MARKERS)


def collect_pictures(part: Part) -> tuple[list[str], list[dict]]:
    """Download the product picture from each vendor product page. Returns (added URLs, failures)."""
    added, failed = [], []
    for vendor in part.vendors:
        if is_search_page(vendor["url"]):
            failed.append({"vendor": vendor["name"], "reason": "This link is a store search, not a product page."})
            continue
        try:
            url = image_from_vendor(vendor["url"], f"{part.id}-{vendor['name']}")
        except ImageFetchError as exc:
            failed.append({"vendor": vendor["name"], "reason": str(exc)})
            continue
        if url not in part.images and url not in added:
            added.append(url)
    return added, failed


def add_pictures(session: Session, part: Part) -> tuple[list[str], list[dict]]:
    added, failed = collect_pictures(part)
    if added:
        # Shop photos first: they show the real product. Our renders stay as extras.
        part.images = added + [u for u in part.images if u not in added]
        session.add(part)
        session.commit()
    return added, failed


def needs_pictures(part: Part) -> bool:
    has_shop_photo = any(u.startswith("/media/") for u in part.images)
    has_product_link = any(not is_search_page(v["url"]) for v in part.vendors)
    return not has_shop_photo and has_product_link


def fetch_missing_in_background() -> None:
    """On startup, get shop pictures for parts that don't have one yet. Runs once, quietly;
    parts whose shops block us just keep their placeholder. Turn off with
    CATALOGUE_FETCH_PICTURES=0 (the tests do)."""
    if os.environ.get("CATALOGUE_FETCH_PICTURES", "1") == "0":
        return

    def run():
        with Session(engine) as session:
            for part in session.exec(select(Part).where(Part.approved)).all():
                if needs_pictures(part):
                    add_pictures(session, part)

    threading.Thread(target=run, name="fetch-shop-pictures", daemon=True).start()
