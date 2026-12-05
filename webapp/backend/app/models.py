"""What a part is. Field names follow desktop/catalog.json so the desktop app and the
website share one format; vendors, pictures, files, reviews and profiles are the
website's additions."""

import math
from datetime import datetime, timezone
from typing import Annotated, Any

from pydantic import HttpUrl, StringConstraints, field_validator
from sqlalchemy import JSON
from sqlmodel import Field, SQLModel

PartId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class Vendor(SQLModel):
    name: str  # e.g. "SparkFun", "AliExpress"
    url: HttpUrl
    price: float | None = None
    currency: str | None = None  # e.g. "AUD"
    price_source: str | None = None  # "shop" = read from the product page; otherwise entered by hand / example


class PartFields(SQLModel):
    kind: str  # "board", "sensor", ... (same values as catalog.json)
    name: str
    subtitle: str = ""
    version: str = "1.0"
    description: str = ""
    source: str | None = None  # reference link, as in catalog.json
    reference: str | None = None
    provenance: str = ""
    model_file: str | None = None  # file name, e.g. "rangefinder.xml" or "uno.json"


class Part(PartFields, table=True):
    """A part as stored in the database."""

    id: str = Field(primary_key=True)
    specs: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
    behavior: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
    vendors: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSON)
    images: list[str] = Field(default_factory=list, sa_type=JSON)  # image URLs, first one is the main picture
    model_content: str | None = None
    model_check: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)  # result of the MuJoCo check
    step_file: str | None = None  # name of the uploaded STEP file (stored under data/files/<id>/)
    approved: bool = False  # new uploads wait for review before they are listed
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PartIn(PartFields):
    """What you send to upload a part."""

    id: PartId
    specs: dict[str, Any] = {}
    behavior: dict[str, Any] = {}
    vendors: list[Vendor] = []
    images: list[str] = []
    model_content: str | None = None


class PriceRange(SQLModel):
    currency: str | None
    min: float
    max: float


class PartOut(PartFields):
    """What the API returns for one part."""

    id: str
    specs: dict[str, Any]
    behavior: dict[str, Any]
    vendors: list[Vendor]
    images: list[str]
    approved: bool
    model_url: str | None
    model_check: dict[str, Any]
    step_url: str | None
    price_min: float | None  # range in the most common currency among the vendors
    price_max: float | None
    currency: str | None
    price_ranges: list[PriceRange]  # one range per currency
    rating: float | None  # average of reviews, 1–5
    review_count: int


class Review(SQLModel, table=True):
    """A rating and comment someone left on a part. (No logins yet: the author is just a name.)"""

    id: int | None = Field(default=None, primary_key=True)
    part_id: str = Field(foreign_key="part.id", index=True)
    author: str
    rating: int
    comment: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ReviewIn(SQLModel):
    author: ShortText
    rating: int = Field(ge=1, le=5)
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


class ReviewOut(SQLModel):
    id: int
    author: str
    rating: int
    comment: str
    created_at: datetime


class Profile(SQLModel, table=True):
    """A tuned set of behaviour numbers for a part (noise, range, delay...)."""

    id: int | None = Field(default=None, primary_key=True)
    part_id: str = Field(foreign_key="part.id", index=True)
    name: str
    author: str
    params: dict[str, float] = Field(default_factory=dict, sa_type=JSON)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProfileIn(SQLModel):
    name: ShortText
    author: ShortText
    params: dict[str, float]

    @field_validator("params")
    @classmethod
    def finite_numbers(cls, params: dict[str, float]) -> dict[str, float]:
        if not params or len(params) > 50:
            raise ValueError("A profile needs between 1 and 50 values.")
        if not all(math.isfinite(v) for v in params.values()):
            raise ValueError("Profile values must be real numbers.")
        return params


class ProfileOut(SQLModel):
    id: int | None  # None for the default profile generated from the part
    name: str
    author: str
    params: dict[str, float]
    sliders: dict[str, dict]
    created_at: datetime | None
