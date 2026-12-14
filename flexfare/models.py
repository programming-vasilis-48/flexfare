"""Shared data models. Prices are always for 1 adult, economy, in `currency`."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class Offer(BaseModel):
    """One priced flight option (one-way, or round trip when `return_date` is set)."""

    source: str
    origin: str
    dest: str
    depart_date: date
    return_date: date | None = None
    price: float
    currency: str
    carrier: str | None = None  # IATA code of the (first) marketing airline
    stops: int | None = None
    duration_min: int | None = None
    depart_time: str | None = None  # "HH:MM" local time, when known
    is_live: bool
    fetched_at: datetime  # when WE fetched it
    found_at: datetime | None = None  # when the source saw this price (stored data is older)
    booking_url: str | None = None
    raw: dict | None = Field(default=None, repr=False)

    @property
    def age_hours(self) -> float:
        seen = self.found_at or self.fetched_at
        ref = self.fetched_at
        return max(0.0, (ref - seen).total_seconds() / 3600)


class Place(BaseModel):
    """A city or airport match for free-text place lookup."""

    kind: str  # "city" or "airport"
    code: str  # IATA code (metro/city code for cities, e.g. TYO)
    name: str
    city_code: str
    city_name: str
    country_code: str
    country_name: str
    airports: list[str] = Field(default_factory=list)  # for cities: its flightable airports
