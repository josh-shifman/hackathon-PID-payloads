"""What a part is. Field names follow desktop/catalog.json so the desktop app and the
website share one format; `vendors` and `approved` are the website's additions."""

from datetime import datetime, timezone
from typing import Annotated, Any

from pydantic import HttpUrl, StringConstraints
from sqlalchemy import JSON
from sqlmodel import Field, SQLModel

PartId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64)]


class Vendor(SQLModel):
    name: str  # e.g. "SparkFun", "AliExpress"
    url: HttpUrl
    price: float | None = None
    currency: str | None = None  # e.g. "AUD"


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
    model_content: str | None = None
    approved: bool = False  # new uploads wait for review before they are listed
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PartIn(PartFields):
    """What you send to upload a part."""

    id: PartId
    specs: dict[str, Any] = {}
    behavior: dict[str, Any] = {}
    vendors: list[Vendor] = []
    model_content: str | None = None


class PartOut(PartFields):
    """What the API returns for one part."""

    id: str
    specs: dict[str, Any]
    behavior: dict[str, Any]
    vendors: list[Vendor]
    approved: bool
    model_url: str | None
