"""The shape of the data we extract and send to the browser."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Box(BaseModel):
    """Position on the cleaned image, as fractions from 0 to 1."""

    x: float
    y: float
    w: float
    h: float


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(default="", max_length=300)
    quantity: Decimal | None = Field(default=None, ge=0, le=10**9)
    rate: Decimal | None = Field(default=None, ge=0, le=10**12)
    amount: Decimal | None = Field(default=None, ge=0, le=10**12)


class Bill(BaseModel):
    """One VAT bill. Every field may be empty: we never guess a value we did not read."""

    model_config = ConfigDict(extra="forbid")

    seller_name: str | None = Field(default=None, max_length=300)
    seller_pan: str | None = Field(default=None, max_length=30)
    buyer_name: str | None = Field(default=None, max_length=300)
    buyer_pan: str | None = Field(default=None, max_length=30)
    bill_number: str | None = Field(default=None, max_length=60)
    date_bs: str | None = Field(default=None, max_length=30)
    items: list[Item] = Field(default_factory=list, max_length=200)
    subtotal: Decimal | None = Field(default=None, ge=0, le=10**12)
    discount: Decimal | None = Field(default=None, ge=0, le=10**12)
    taxable: Decimal | None = Field(default=None, ge=0, le=10**12)
    vat: Decimal | None = Field(default=None, ge=0, le=10**12)
    total: Decimal | None = Field(default=None, ge=0, le=10**12)


class Evidence(BaseModel):
    """Where a value was found and how sure the text reader was."""

    confidence: float
    box: Box


class Extraction(BaseModel):
    bill: Bill
    evidence: dict[str, Evidence] = Field(default_factory=dict)
    text: str = ""
    readable: bool = True  # False: probably handwritten or badly blurred


class Check(BaseModel):
    name: str
    status: Literal["pass", "fail", "skipped"]
    message: str
    fields: list[str] = Field(default_factory=list)


Status = Literal["needs_review", "looks_good", "approved"]


class Summary(BaseModel):
    """One line in the list of bills."""

    id: str
    filename: str
    created_at: str
    status: Status
    seller_name: str | None
    total: Decimal | None


class Document(BaseModel):
    id: str
    filename: str
    created_at: str
    status: Status
    extraction: Extraction
    bill: Bill


class DocumentView(Document):
    """A document together with facts calculated when it is asked for."""

    checks: list[Check]
    unsure: list[str]


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bill: Bill
    approve: bool = False
