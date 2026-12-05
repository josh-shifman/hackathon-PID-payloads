"""Parts catalogue API.

Run from webapp/backend:  uv run uvicorn app.main:app --reload
Website: http://localhost:8000   API docs: http://localhost:8000/docs
"""

import io
from contextlib import asynccontextmanager
from pathlib import Path

import mujoco
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_
from sqlmodel import Session, col, select

from app.db import get_session, init_db
from app.images import MEDIA_DIR, ImageFetchError, image_from_vendor
from app.models import Part, PartIn, PartOut, Review, ReviewIn, ReviewOut
from app.seed import seed

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed()
    yield


app = FastAPI(title="PID Payloads parts catalogue", version="0.1.0", lifespan=lifespan)
# Lets any local frontend (React, plain HTML, ...) call the API during development.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def rating_stats(session: Session, part_id: str | None = None) -> dict[str, tuple[float, int]]:
    """Average rating and number of reviews, per part."""
    query = select(Review.part_id, func.avg(Review.rating), func.count()).group_by(Review.part_id)
    if part_id:
        query = query.where(Review.part_id == part_id)
    return {pid: (round(float(avg), 1), count) for pid, avg, count in session.exec(query)}


def to_out(part: Part, stats: dict[str, tuple[float, int]]) -> PartOut:
    prices = [v["price"] for v in part.vendors if isinstance(v.get("price"), (int, float))]
    currency = next((v.get("currency") for v in part.vendors if v.get("currency")), None)
    rating, count = stats.get(part.id, (None, 0))
    return PartOut(
        **part.model_dump(exclude={"model_content", "created_at"}),
        model_url=f"/api/parts/{part.id}/model" if part.model_content else None,
        price_min=min(prices) if prices else None,
        price_max=max(prices) if prices else None,
        currency=currency,
        rating=rating,
        review_count=count,
    )


def get_part_or_404(session: Session, part_id: str) -> Part:
    part = session.get(Part, part_id)
    if not part:
        raise HTTPException(404, f"No part called '{part_id}'")
    return part


@app.get("/api/health")
def health():
    return {"status": "ok", "mujoco_version": mujoco.__version__}


@app.get("/api/parts", response_model=list[PartOut])
def list_parts(kind: str | None = None, q: str | None = None, session: Session = Depends(get_session)):
    """Approved parts only. Filter by kind ("board", "sensor") or search by text."""
    query = select(Part).where(Part.approved).order_by(Part.name)
    if kind:
        query = query.where(Part.kind == kind)
    if q:
        like = f"%{q}%"
        query = query.where(or_(col(Part.name).ilike(like), col(Part.subtitle).ilike(like), col(Part.id).ilike(like)))
    stats = rating_stats(session)
    return [to_out(p, stats) for p in session.exec(query)]


@app.get("/api/parts/{part_id}", response_model=PartOut)
def get_part(part_id: str, session: Session = Depends(get_session)):
    return to_out(get_part_or_404(session, part_id), rating_stats(session, part_id))


@app.get("/api/parts/{part_id}/model")
def download_model(part_id: str, session: Session = Depends(get_session)):
    """The part's simulation model file (MJCF .xml for sensors, .json for boards)."""
    part = get_part_or_404(session, part_id)
    if not part.model_content:
        raise HTTPException(404, "This part has no model file yet")
    media = "application/json" if (part.model_file or "").endswith(".json") else "application/xml"
    filename = part.model_file or f"{part.id}.xml"
    return Response(part.model_content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.post("/api/parts", response_model=PartOut, status_code=201)
def upload_part(item: PartIn, session: Session = Depends(get_session)):
    """New parts start unapproved and appear in the catalogue after review."""
    if session.get(Part, item.id):
        raise HTTPException(409, f"A part called '{item.id}' already exists")
    part = Part.model_validate({**item.model_dump(mode="json"), "approved": False})
    session.add(part)
    session.commit()
    session.refresh(part)
    return to_out(part, {})


@app.get("/api/review", response_model=list[PartOut])
def pending_review(session: Session = Depends(get_session)):
    """Uploads waiting for approval. (No login yet: anyone can see and approve.)"""
    return [to_out(p, {}) for p in session.exec(select(Part).where(col(Part.approved).is_(False)))]


@app.post("/api/parts/{part_id}/approve", response_model=PartOut)
def approve_part(part_id: str, session: Session = Depends(get_session)):
    part = get_part_or_404(session, part_id)
    part.approved = True
    session.add(part)
    session.commit()
    session.refresh(part)
    return to_out(part, rating_stats(session, part_id))


@app.get("/api/parts/{part_id}/reviews", response_model=list[ReviewOut])
def list_reviews(part_id: str, session: Session = Depends(get_session)):
    get_part_or_404(session, part_id)
    query = select(Review).where(Review.part_id == part_id).order_by(col(Review.created_at).desc())
    return session.exec(query).all()


@app.post("/api/parts/{part_id}/reviews", response_model=ReviewOut, status_code=201)
def add_review(part_id: str, item: ReviewIn, session: Session = Depends(get_session)):
    """Rate a part 1–5 and leave a comment. (No logins yet, so anyone can post.)"""
    get_part_or_404(session, part_id)
    review = Review(part_id=part_id, **item.model_dump())
    session.add(review)
    session.commit()
    session.refresh(review)
    return review


@app.post("/api/parts/{part_id}/images/from-vendors")
def images_from_vendors(part_id: str, session: Session = Depends(get_session)):
    """Download the product picture from each vendor link (product pages only, not searches)."""
    part = get_part_or_404(session, part_id)
    added, failed = [], []
    for vendor in part.vendors:
        try:
            url = image_from_vendor(vendor["url"], f"{part.id}-{vendor['name']}")
        except ImageFetchError as exc:
            failed.append({"vendor": vendor["name"], "reason": str(exc)})
            continue
        if url not in part.images and url not in added:
            added.append(url)
    if added:
        # Shop pictures first: they show the real product. Our renders stay as extras.
        part.images = added + [u for u in part.images if u not in added]
        session.add(part)
        session.commit()
    return {"added": added, "failed": failed, "images": part.images}


def local_image_path(url: str) -> Path | None:
    """Map an image URL we serve ourselves to its file on disk."""
    for prefix, folder in (("/media/", MEDIA_DIR), ("/img/", FRONTEND_DIR / "img")):
        if url.startswith(prefix):
            path = (folder / url.removeprefix(prefix)).resolve()
            if path.is_relative_to(folder.resolve()) and path.is_file():
                return path
    return None


@app.get("/api/parts/{part_id}/image")
def part_image(part_id: str, index: int = 0, w: int = Query(320, ge=32, le=900), session: Session = Depends(get_session)):
    """One of the part's pictures as a PNG of width `w`. Used by the desktop app,
    which can only show PNGs."""
    from PIL import Image

    part = get_part_or_404(session, part_id)
    path = local_image_path(part.images[index]) if 0 <= index < len(part.images) else None
    if not path:
        raise HTTPException(404, "No picture for this part")
    with Image.open(path) as picture:
        picture = picture.convert("RGBA")
        picture.thumbnail((w, w * 2))
        out = io.BytesIO()
        picture.save(out, "PNG")
    return Response(out.getvalue(), media_type="image/png")


# Pictures downloaded from vendor pages.
MEDIA_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=MEDIA_DIR), name="media")

# The website. Mounted last so the /api routes above take priority.
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
