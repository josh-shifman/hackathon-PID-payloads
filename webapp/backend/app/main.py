"""Parts catalogue API.

Run from webapp/backend:  uv run uvicorn app.main:app --reload
Website: http://localhost:8000   API docs: http://localhost:8000/docs
"""

from contextlib import asynccontextmanager
from pathlib import Path

import mujoco
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import or_
from sqlmodel import Session, col, select

from app.db import get_session, init_db
from app.models import Part, PartIn, PartOut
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


def to_out(part: Part) -> PartOut:
    return PartOut(
        **part.model_dump(exclude={"model_content", "created_at"}),
        model_url=f"/api/parts/{part.id}/model" if part.model_content else None,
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
    return [to_out(p) for p in session.exec(query)]


@app.get("/api/parts/{part_id}", response_model=PartOut)
def get_part(part_id: str, session: Session = Depends(get_session)):
    return to_out(get_part_or_404(session, part_id))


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
    return to_out(part)


@app.get("/api/review", response_model=list[PartOut])
def pending_review(session: Session = Depends(get_session)):
    """Uploads waiting for approval. (No login yet: anyone can see and approve.)"""
    return [to_out(p) for p in session.exec(select(Part).where(col(Part.approved).is_(False)))]


@app.post("/api/parts/{part_id}/approve", response_model=PartOut)
def approve_part(part_id: str, session: Session = Depends(get_session)):
    part = get_part_or_404(session, part_id)
    part.approved = True
    session.add(part)
    session.commit()
    session.refresh(part)
    return to_out(part)


# The website. Mounted last so the /api routes above take priority.
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
