"""Input rules for business and brand profiles. Every field is optional on update (PATCH):
only the fields sent are changed, so the onboarding wizard can save one step at a time."""

import re
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
)

from app.modules.business.catalog import (
    CHANNELS,
    CURRENCIES,
    INDUSTRIES,
    OBJECTIVES,
    TONE_TRAITS,
)

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean(value: str) -> str:
    """Trim and refuse invisible control characters (keeps newlines and tabs)."""
    if _CONTROL.search(value):
        raise ValueError("contains characters that are not allowed")
    return value.strip()


def Text(max_length: int, min_length: int = 0):  # noqa: N802 - reads like a type
    return Annotated[
        str, Field(min_length=min_length, max_length=max_length), AfterValidator(_clean)
    ]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductService(_Strict):
    name: Text(120, 1)
    description: Text(1000) = ""
    price: Text(60) = ""


class Competitor(_Strict):
    name: Text(120, 1)
    website: HttpUrl | None = None
    notes: Text(500) = ""


AgeRange = Literal["under_18", "18_24", "25_34", "35_44", "45_54", "55_64", "65_plus"]
Gender = Literal["women", "men", "everyone"]
Income = Literal["low", "middle", "high", "business_buyers"]


class Demographics(_Strict):
    age_ranges: list[AgeRange] = Field(default_factory=list, max_length=7)
    genders: list[Gender] = Field(default_factory=list, max_length=3)
    income_levels: list[Income] = Field(default_factory=list, max_length=4)
    notes: Text(1000) = ""


def _codes(allowed: dict | list, label: str):
    def check(values: list[str]) -> list[str]:
        bad = [v for v in values if v not in allowed]
        if bad:
            raise ValueError(f"unknown {label}: {', '.join(bad)}")
        return list(dict.fromkeys(values))  # remove repeats, keep order

    return check


class BusinessProfileUpdate(_Strict):
    business_name: Text(200, 2) | None = None
    industry: str | None = None
    description: Text(4000) | None = None
    website: HttpUrl | None = None
    headquarters: Text(200) | None = None
    operating_markets: list[Text(100, 1)] | None = Field(None, max_length=30)
    products_services: list[ProductService] | None = Field(None, max_length=50)
    target_customers: Text(2000) | None = None
    customer_demographics: Demographics | None = None
    competitors: list[Competitor] | None = Field(None, max_length=20)
    marketing_objectives: list[str] | None = Field(None, max_length=8)
    marketing_channels: list[str] | None = Field(None, max_length=14)
    monthly_budget: Decimal | None = Field(
        None, ge=0, le=Decimal("1000000000000"), decimal_places=2
    )
    budget_currency: str | None = None
    onboarding_step: int | None = Field(None, ge=0, le=10)

    @field_validator("industry")
    @classmethod
    def _industry(cls, v):
        if v is not None and v not in INDUSTRIES:
            raise ValueError("unknown industry")
        return v

    @field_validator("budget_currency")
    @classmethod
    def _currency(cls, v):
        if v is not None and v not in CURRENCIES:
            raise ValueError("unsupported currency")
        return v

    @field_validator("marketing_objectives")
    @classmethod
    def _objectives(cls, v):
        return None if v is None else _codes(OBJECTIVES, "goals")(v)

    @field_validator("marketing_channels")
    @classmethod
    def _channels(cls, v):
        return None if v is None else _codes(CHANNELS, "channels")(v)

    @field_validator("website")
    @classmethod
    def _http_only(cls, v):
        if v is not None and v.scheme not in ("http", "https"):
            raise ValueError("website must start with http:// or https://")
        return v


HEX = r"^#[0-9A-Fa-f]{6}$"


class Colour(_Strict):
    name: Text(40, 1)
    hex: str = Field(pattern=HEX)
    usage: Text(80) = ""


class Font(_Strict):
    name: Text(60, 1)
    usage: Text(80) = ""


class BrandProfileUpdate(_Strict):
    has_guidelines: bool | None = None
    tagline: Text(200) | None = None
    mission: Text(2000) | None = None
    positioning: Text(2000) | None = None
    values: list[Text(80, 1)] | None = Field(None, max_length=12)
    tone_traits: list[str] | None = Field(None, max_length=6)
    tone_do: list[Text(200, 1)] | None = Field(None, max_length=10)
    tone_dont: list[Text(200, 1)] | None = Field(None, max_length=10)
    words_to_avoid: list[Text(60, 1)] | None = Field(None, max_length=30)
    colours: list[Colour] | None = Field(None, max_length=10)
    fonts: list[Font] | None = Field(None, max_length=4)
    logo_asset_id: uuid.UUID | None = None

    @field_validator("tone_traits")
    @classmethod
    def _traits(cls, v):
        return None if v is None else _codes(TONE_TRAITS, "tone words")(v)
