"""Parts catalogue API.

Run from webapp/backend:  uv run uvicorn app.main:app --reload
Website: http://localhost:8000   API docs: http://localhost:8000/docs

Set CATALOGUE_REVIEWER_KEY to require that key (X-Reviewer-Key header) for approving,
rejecting and editing approved parts. Without it, anyone can review (fine for local use).
"""

import io
import json
import os
import re
import shutil
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path

import mujoco
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_
from sqlmodel import Session, col, delete, select

from app.assembly import ROBOT_CAR_PARTS, robot_car
from app.db import get_session, init_db
from app.images import MEDIA_DIR, ImageFetchError, save_image
from app.modelcheck import ModelError, check_model, part_scene, scene_from_spec
from app.models import Part, PartIn, PartOut, PriceRange, Profile, ProfileIn, ProfileOut, Review, ReviewIn, ReviewOut
from app.pictures import add_pictures, fetch_missing_in_background
from app.profiles import default_profile, sliders
from app.seed import seed

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
FILES_DIR = Path(__file__).resolve().parents[1] / "data" / "files"
MAX_MODEL = 2 * 1024 * 1024
MAX_PICTURE = 8 * 1024 * 1024
MAX_STEP = 25 * 1024 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed()
    fetch_missing_in_background()
    yield


app = FastAPI(title="PID Payloads parts catalogue", version="0.2.0", lifespan=lifespan)
# Lets any local frontend (React, plain HTML, ...) call the API during development.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------- helpers ----------

def rating_stats(session: Session, part_id: str | None = None) -> dict[str, tuple[float, int]]:
    """Average rating and number of reviews, per part."""
    query = select(Review.part_id, func.avg(Review.rating), func.count()).group_by(Review.part_id)
    if part_id:
        query = query.where(Review.part_id == part_id)
    return {pid: (round(float(avg), 1), count) for pid, avg, count in session.exec(query)}


def price_ranges(vendors: list[dict]) -> list[PriceRange]:
    """One price range per currency, most common currency first."""
    by_currency: dict[str | None, list[float]] = {}
    for v in vendors:
        if isinstance(v.get("price"), (int, float)):
            by_currency.setdefault(v.get("currency"), []).append(v["price"])
    order = Counter({c: len(p) for c, p in by_currency.items()}).most_common()
    return [PriceRange(currency=c, min=min(by_currency[c]), max=max(by_currency[c])) for c, _ in order]


def to_out(part: Part, stats: dict[str, tuple[float, int]]) -> PartOut:
    ranges = price_ranges(part.vendors)
    main = ranges[0] if ranges else None
    rating, count = stats.get(part.id, (None, 0))
    return PartOut(
        **part.model_dump(exclude={"model_content", "created_at", "step_file"}),
        model_url=f"/api/parts/{part.id}/model" if part.model_content else None,
        step_url=f"/api/parts/{part.id}/step" if part.step_file else None,
        price_min=main.min if main else None,
        price_max=main.max if main else None,
        currency=main.currency if main else None,
        price_ranges=ranges,
        rating=rating,
        review_count=count,
    )


def get_part_or_404(session: Session, part_id: str) -> Part:
    part = session.get(Part, part_id)
    if not part:
        raise HTTPException(404, f"No part called '{part_id}'")
    return part


def is_reviewer(x_reviewer_key: str | None = Header(default=None)) -> bool:
    key = os.environ.get("CATALOGUE_REVIEWER_KEY")
    return not key or x_reviewer_key == key


def require_reviewer(reviewer: bool = Depends(is_reviewer)) -> None:
    if not reviewer:
        raise HTTPException(403, "Only reviewers can do this. Enter the reviewer key.")


# ---------- parts ----------

@app.get("/api/health")
def health():
    return {"status": "ok", "mujoco_version": mujoco.__version__,
            "reviewer_key_required": bool(os.environ.get("CATALOGUE_REVIEWER_KEY"))}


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


@app.post("/api/parts", response_model=PartOut, status_code=201)
def upload_part(item: PartIn, session: Session = Depends(get_session)):
    """Add a part. It waits for review before it appears in the catalogue. Files (picture,
    MuJoCo model, STEP) can be added afterwards with POST /api/parts/{id}/files."""
    if session.get(Part, item.id):
        raise HTTPException(409, f"A part called '{item.id}' already exists")
    part = Part.model_validate({**item.model_dump(mode="json"), "approved": False})
    part.model_check = check_model(part.model_file, part.model_content)
    session.add(part)
    session.commit()
    session.refresh(part)
    return to_out(part, {})


@app.post("/api/parts/{part_id}/files", response_model=PartOut)
def upload_files(
    part_id: str,
    picture: UploadFile | None = File(None, description="Photo of the part (JPEG/PNG/WebP)"),
    model: UploadFile | None = File(None, description="MuJoCo model (.xml) or board profile (.json)"),
    step: UploadFile | None = File(None, description="CAD model (.step / .stp)"),
    reviewer: bool = Depends(is_reviewer),
    session: Session = Depends(get_session),
):
    """Attach files to a part. Allowed while it's waiting for review; after approval only
    reviewers can change it."""
    part = get_part_or_404(session, part_id)
    if part.approved and not reviewer:
        raise HTTPException(403, "This part is already published. Only reviewers can change its files.")

    if picture and picture.filename:
        data = picture.file.read(MAX_PICTURE + 1)
        if len(data) > MAX_PICTURE:
            raise HTTPException(413, "Pictures must be under 8 MB.")
        try:
            url = save_image(data, f"{part.id}-upload-{len(part.images) + 1}")
        except ImageFetchError as exc:
            raise HTTPException(422, str(exc)) from exc
        part.images = [url] + [u for u in part.images if u != url]

    if model and model.filename:
        name = Path(model.filename).name
        if not name.lower().endswith((".xml", ".json")):
            raise HTTPException(422, "The model must be a MuJoCo .xml file or a board profile .json file.")
        data = model.file.read(MAX_MODEL + 1)
        if len(data) > MAX_MODEL:
            raise HTTPException(413, "Model files must be under 2 MB.")
        try:
            part.model_content = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "The model file must be text (UTF-8).") from exc
        part.model_file = name
        part.model_check = check_model(name, part.model_content)

    if step and step.filename:
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(step.filename).name)
        if not name.lower().endswith((".step", ".stp")):
            raise HTTPException(422, "CAD files must be .step or .stp.")
        data = step.file.read(MAX_STEP + 1)
        if len(data) > MAX_STEP:
            raise HTTPException(413, "STEP files must be under 25 MB.")
        if not data.lstrip().startswith(b"ISO-10303-21"):
            raise HTTPException(422, "That doesn't look like a STEP file (it should start with ISO-10303-21).")
        folder = FILES_DIR / part.id
        folder.mkdir(parents=True, exist_ok=True)
        if part.step_file:
            (folder / part.step_file).unlink(missing_ok=True)
        (folder / name).write_bytes(data)
        part.step_file = name

    session.add(part)
    session.commit()
    session.refresh(part)
    return to_out(part, rating_stats(session, part_id))


@app.get("/api/parts/{part_id}/model")
def download_model(part_id: str, session: Session = Depends(get_session)):
    """The part's simulation model file (MJCF .xml for sensors, .json for boards)."""
    part = get_part_or_404(session, part_id)
    if not part.model_content:
        raise HTTPException(404, "This part has no model file yet")
    media = "application/json" if (part.model_file or "").endswith(".json") else "application/xml"
    filename = part.model_file or f"{part.id}.xml"
    return Response(part.model_content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/parts/{part_id}/step")
def download_step(part_id: str, session: Session = Depends(get_session)):
    """The part's CAD model, to place it in your own 3D design."""
    part = get_part_or_404(session, part_id)
    path = FILES_DIR / part.id / (part.step_file or "")
    if not part.step_file or not path.is_file():
        raise HTTPException(404, "This part has no STEP file yet")
    return Response(path.read_bytes(), media_type="application/step",
                    headers={"Content-Disposition": f'attachment; filename="{part.step_file}"'})


@app.get("/api/parts/{part_id}/check")
def recheck_model(part_id: str, session: Session = Depends(get_session)):
    """Run the MuJoCo check again on the part's model and save the result."""
    part = get_part_or_404(session, part_id)
    part.model_check = check_model(part.model_file, part.model_content)
    session.add(part)
    session.commit()
    return part.model_check


@app.get("/api/parts/{part_id}/bundle")
def part_bundle(part_id: str, profile_id: int | None = None, session: Session = Depends(get_session)):
    """Everything a simulator needs to use this part, in one file: its MuJoCo model,
    behaviour numbers and a profile (the newest saved one unless `profile_id` is given)."""
    part = get_part_or_404(session, part_id)
    profiles = list_profiles(part_id, session)
    chosen = next((p for p in profiles if p.id == profile_id), None) if profile_id else profiles[-1]
    return {
        "format": "pid-part/1",
        "id": part.id, "name": part.name, "kind": part.kind, "version": part.version,
        "model_file": part.model_file, "model_content": part.model_content, "model_check": part.model_check,
        "behavior": part.behavior, "specs": part.specs,
        "profile": {"name": chosen.name, "author": chosen.author, "params": chosen.params} if chosen else None,
        "step_url": f"/api/parts/{part.id}/step" if part.step_file else None,
        "source": part.source,
    }


# ---------- review ----------

@app.get("/api/review", response_model=list[PartOut])
def pending_review(session: Session = Depends(get_session)):
    """Uploads waiting for approval, with their MuJoCo check results."""
    return [to_out(p, {}) for p in session.exec(select(Part).where(col(Part.approved).is_(False)))]


@app.post("/api/parts/{part_id}/approve", response_model=PartOut, dependencies=[Depends(require_reviewer)])
def approve_part(part_id: str, session: Session = Depends(get_session)):
    """Publish a part. Refused if its MuJoCo model doesn't pass the check."""
    part = get_part_or_404(session, part_id)
    part.model_check = check_model(part.model_file, part.model_content)
    if not part.model_check.get("ok"):
        session.add(part)
        session.commit()
        raise HTTPException(409, f"Can't approve: {part.model_check.get('message')}")
    part.approved = True
    session.add(part)
    session.commit()
    session.refresh(part)
    return to_out(part, rating_stats(session, part_id))


@app.delete("/api/parts/{part_id}", status_code=204, dependencies=[Depends(require_reviewer)])
def reject_part(part_id: str, session: Session = Depends(get_session)):
    """Remove a part (e.g. reject an upload) along with its reviews, profiles and files."""
    part = get_part_or_404(session, part_id)
    session.exec(delete(Review).where(Review.part_id == part_id))
    session.exec(delete(Profile).where(Profile.part_id == part_id))
    session.delete(part)
    session.commit()
    shutil.rmtree(FILES_DIR / part_id, ignore_errors=True)
    return Response(status_code=204)


# ---------- reviews ----------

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


# ---------- sensor profiles ----------

@app.get("/api/parts/{part_id}/profiles", response_model=list[ProfileOut])
def list_profiles(part_id: str, session: Session = Depends(get_session)):
    """The default profile (generated from the part's behaviour) followed by saved ones, oldest first."""
    part = get_part_or_404(session, part_id)
    base = default_profile(part.kind, part.behavior)
    profiles = [ProfileOut(id=None, name="Default (from part data)", author="catalogue", params=base,
                           sliders=sliders(base), created_at=None)]
    saved = session.exec(select(Profile).where(Profile.part_id == part_id).order_by(col(Profile.created_at)))
    for p in saved:
        profiles.append(ProfileOut(id=p.id, name=p.name, author=p.author, params=p.params,
                                   sliders=sliders({**base, **p.params}), created_at=p.created_at))
    return profiles


@app.post("/api/parts/{part_id}/profiles", response_model=ProfileOut, status_code=201)
def save_profile(part_id: str, item: ProfileIn, session: Session = Depends(get_session)):
    """Save a tuned copy of a part's profile under a new name."""
    get_part_or_404(session, part_id)
    profile = Profile(part_id=part_id, **item.model_dump())
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return ProfileOut(id=profile.id, name=profile.name, author=profile.author, params=profile.params,
                      sliders=sliders(profile.params), created_at=profile.created_at)


# ---------- 3D inspector ----------

def parse_qpos(qpos: str | None) -> dict[str, float]:
    if not qpos:
        return {}
    try:
        values = json.loads(qpos)
        return {str(k): float(v) for k, v in values.items()}
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(422, 'qpos must be JSON like {"joint_name": 0.5}') from exc


@app.get("/api/parts/{part_id}/inspect")
def inspect_part(part_id: str, qpos: str | None = None, session: Session = Depends(get_session)):
    """The part mounted on a test robot, as computed by MuJoCo: geoms, sensors (with
    where each reading comes from), joints and actuators. `qpos` sets joint positions."""
    part = get_part_or_404(session, part_id)
    if not part.model_content:
        raise HTTPException(404, "This part has no MuJoCo model to inspect")
    try:
        return part_scene(part.model_file, part.model_content, part.behavior, parse_qpos(qpos))
    except ModelError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/assemblies/robot-car/inspect")
def inspect_robot_car(qpos: str | None = None, session: Session = Depends(get_session)):
    """A robot car assembled from catalogue parts (TT motors, wheels, IR sensors, HC-SR04, Uno)."""
    try:
        spec, beams = robot_car(session)
        scene = scene_from_spec(spec, parse_qpos(qpos), beams)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**scene, "parts": ROBOT_CAR_PARTS}


# ---------- shop pictures and prices ----------

@app.post("/api/parts/{part_id}/images/from-vendors")
def images_from_vendors(part_id: str, session: Session = Depends(get_session)):
    """Download the product picture and real price from each vendor product page."""
    part = get_part_or_404(session, part_id)
    added, failed = add_pictures(session, part)
    return {"added": added, "failed": failed, "images": part.images, "vendors": part.vendors}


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


# Pictures downloaded from vendor pages or uploaded.
MEDIA_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=MEDIA_DIR), name="media")

# The website. Mounted last so the /api routes above take priority.
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
