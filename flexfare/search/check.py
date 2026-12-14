"""check_trip: live prices for specific flights the user or the AI picked."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from flexfare import links
from flexfare.calendar_flags import trip_warnings
from flexfare.sources.base import SourceError
from flexfare.store.cache import CachedSource


class LegRequest(BaseModel):
    origin: str
    dest: str
    date: date
    return_date: date | None = Field(default=None, description="Set for a round-trip ticket")


class LegResult(BaseModel):
    origin: str
    dest: str
    date: date
    return_date: date | None
    price: float | None = Field(description="Cheapest live price; None = no flights found")
    currency: str
    carrier: str | None = None
    stops: int | None = None
    duration_min: int | None = None
    depart_time: str | None = None
    booking_url: str | None = None
    links: dict[str, str]
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class CheckResult(BaseModel):
    legs: list[LegResult]
    total_price: float | None
    currency: str
    live_checks_used: int
    notes: list[str] = Field(default_factory=list)


MAX_LEGS = 8


def check_trip(
    legs: list[LegRequest],
    *,
    live: CachedSource | None,
    currency: str = "EUR",
    marker: str | None = None,
) -> CheckResult:
    notes = []
    if live is None:
        return CheckResult(
            legs=[],
            total_price=None,
            currency=currency,
            live_checks_used=0,
            notes=["Live checks unavailable (Google Flights source failed to load)."],
        )
    if len(legs) > MAX_LEGS:
        notes.append(f"Only the first {MAX_LEGS} flights were checked.")
        legs = legs[:MAX_LEGS]
    used = 0
    results = []
    for i, req in enumerate(legs):
        o, d = req.origin.upper(), req.dest.upper()
        before = live.stats.requests
        err = None
        best = None
        try:
            if req.return_date:
                offers = live.round_trip(o, d, req.date, req.return_date)
            else:
                offers = live.one_way(o, d, req.date)
            best = min(offers, key=lambda x: x.price) if offers else None
        except SourceError as e:
            err = str(e)
        used += live.stats.requests - before
        warn = trip_warnings(o, d, req.date, req.return_date)
        if i > 0 and req.date <= legs[i - 1].date:
            warn.append("This flight is on or before the previous one: check the order.")
        if i > 0 and (req.date - legs[i - 1].date).days < 1:
            warn.append(
                "Separate tickets on the same day: leave several hours (ideally a night) "
                "between flights; a missed connection is not covered."
            )
        results.append(
            LegResult(
                origin=o,
                dest=d,
                date=req.date,
                return_date=req.return_date,
                price=best.price if best else None,
                currency=currency,
                carrier=best.carrier if best else None,
                stops=best.stops if best else None,
                duration_min=best.duration_min if best else None,
                depart_time=best.depart_time if best else None,
                booking_url=best.booking_url if best else None,
                links=links.all_links(o, d, req.date, req.return_date, currency, marker),
                warnings=warn,
                error=err,
            )
        )
    prices = [r.price for r in results]
    total = sum(prices) if prices and all(p is not None for p in prices) else None
    if total is None:
        notes.append("Some flights have no price (none found or the check failed), so no total.")
    return CheckResult(
        legs=results, total_price=total, currency=currency, live_checks_used=used, notes=notes
    )
