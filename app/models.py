"""The collector's observation contract, without the car-specific fields."""

from typing import Any

from pydantic import BaseModel


class RawObservation(BaseModel):
    source_listing_id: str
    url: str
    raw_title: str
    raw_payload: dict[str, Any]
    original_price: int | None = None
    original_currency: str | None = None
    raw_location: str | None = None
    country_code: str | None = None
    status: str = "active"
