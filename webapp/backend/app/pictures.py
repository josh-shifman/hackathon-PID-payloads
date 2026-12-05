"""Collect shop pictures for parts, on request or automatically in the background."""

import os
import threading

from sqlmodel import Session, select

from app.db import engine
from app.images import ImageFetchError, shop_info
from app.models import Part

# Store search pages list many products, so they never have one product picture.
SEARCH_MARKERS = ("/s?k=", "catalogsearch", "/w/wholesale", "/search?")


def is_search_page(url: str) -> bool:
    return any(marker in url for marker in SEARCH_MARKERS)


def collect_shop_info(part: Part) -> tuple[list[str], list[dict], list[dict]]:
    """Visit each vendor product page once for its picture and real price.
    Returns (added picture URLs, failures, updated vendor list)."""
    added, failed, vendors = [], [], []
    for vendor in part.vendors:
        vendor = dict(vendor)
        vendors.append(vendor)
        if is_search_page(vendor["url"]):
            failed.append({"vendor": vendor["name"], "reason": "This link is a store search, not a product page."})
            continue
        try:
            info = shop_info(vendor["url"], f"{part.id}-{vendor['name']}")
        except ImageFetchError as exc:
            failed.append({"vendor": vendor["name"], "reason": str(exc)})
            continue
        if info["price"] is not None:
            vendor.update(price=info["price"], currency=info["currency"] or vendor.get("currency"), price_source="shop")
        if info["image"]:
            if info["image"] not in part.images and info["image"] not in added:
                added.append(info["image"])
        else:
            failed.append({"vendor": vendor["name"], "reason": info["image_error"]})
    return added, failed, vendors


def add_pictures(session: Session, part: Part) -> tuple[list[str], list[dict]]:
    """Fetch pictures and real prices from the vendor product pages and save them."""
    added, failed, vendors = collect_shop_info(part)
    changed = vendors != part.vendors
    if added:
        # Shop photos first: they show the real product. Our renders stay as extras.
        part.images = added + [u for u in part.images if u not in added]
        changed = True
    if changed:
        part.vendors = vendors
        session.add(part)
        session.commit()
    return added, failed


def needs_pictures(part: Part) -> bool:
    """True if a product link hasn't given us a picture or real price yet."""
    product_links = [v for v in part.vendors if not is_search_page(v["url"])]
    has_shop_photo = any(u.startswith("/media/") for u in part.images)
    missing_price = any(v.get("price_source") != "shop" and v.get("price") is None for v in product_links)
    return bool(product_links) and (not has_shop_photo or missing_price)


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
