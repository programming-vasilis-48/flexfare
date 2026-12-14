"""explore: "where can I go cheaply?" - cheapest destinations from an origin over a
flexible window, from stored prices (free), optionally confirmed live for the top few."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from pydantic import BaseModel, Field

from flexfare import links
from flexfare.models import Offer
from flexfare.places import city_name, city_of, country_of, place_info
from flexfare.search.window import months_between
from flexfare.sources.base import SourceError
from flexfare.store.cache import CachedSource


class Destination(BaseModel):
    code: str
    city: str
    country: str | None
    price: float = Field(description="Round-trip price when ticket='round trip', else one way")
    currency: str
    ticket: str = Field(description="'round trip' or 'one way'")
    depart_date: date
    return_date: date | None
    nights: int | None
    stops: int | None
    carrier: str | None
    kind: str = Field(description="stored (seen by others in the last days) or live")
    live_price: float | None = Field(default=None, description="Live one-way check, if done")
    links: dict[str, str]


class ExploreResult(BaseModel):
    origin: str
    window: tuple[date, date]
    nights: tuple[int, int] | None
    currency: str
    destinations: list[Destination]
    live_checks_used: int = 0
    notes: list[str] = Field(default_factory=list)


def _same_city(a: str, b: str) -> bool:
    return city_of(a) == city_of(b)


def explore(
    origin: str,
    *,
    window: tuple[date, date],
    stored: CachedSource | None,
    live: CachedSource | None = None,
    nights: tuple[int, int] | None = None,
    max_price: float | None = None,
    countries: set[str] | None = None,
    exclude_countries: set[str] | None = None,
    one_way: bool = False,
    limit: int = 15,
    verify_top: int = 0,
    currency: str = "EUR",
    marker: str | None = None,
    log: Callable[[str], None] | None = None,
) -> ExploreResult:
    origin = origin.upper()
    log = log or (lambda _m: None)
    start, end = window
    notes: list[str] = []
    if stored is None:
        return ExploreResult(
            origin=origin,
            window=window,
            nights=nights,
            currency=currency,
            destinations=[],
            notes=[
                "explore needs stored prices: set TRAVELPAYOUTS_TOKEN in .env "
                "(free at travelpayouts.com)."
            ],
        )
    home = country_of(origin)
    countries = {c.upper() for c in countries} if countries else None
    exclude = {c.upper() for c in exclude_countries} if exclude_countries else set()

    offers: list[Offer] = []
    for month in months_between(start, end):
        try:
            offers += stored.anywhere(origin, month, round_trip=not one_way)
        except SourceError as e:
            notes.append(f"stored prices {origin} {month}: {e}")

    best: dict[str, Offer] = {}
    for o in offers:
        if not (start <= o.depart_date <= end):
            continue
        if one_way != (o.return_date is None):
            continue
        if not one_way and nights:
            n = (o.return_date - o.depart_date).days
            if not (nights[0] <= n <= nights[1]):
                continue
        if max_price is not None and o.price > max_price:
            continue
        if _same_city(o.dest, origin) or place_info(o.dest) is None:
            continue
        c = country_of(o.dest)
        if (countries and c not in countries) or c in exclude:
            continue
        key = city_of(o.dest)
        if key not in best or o.price < best[key].price:
            best[key] = o

    ranked = sorted(best.values(), key=lambda o: o.price)[:limit]
    if not ranked:
        notes.append(
            "No stored fares match. Widen the window or nights, raise max_price, or drop "
            "the country filter. Stored data only covers routes other travellers searched "
            "recently, mostly the next 1-3 months."
        )
    dests = []
    for o in ranked:
        n = (o.return_date - o.depart_date).days if o.return_date else None
        c = country_of(o.dest)
        dests.append(
            Destination(
                code=o.dest,
                city=city_name(o.dest),
                country=c,
                price=o.price,
                currency=currency,
                ticket="one way" if o.return_date is None else "round trip",
                depart_date=o.depart_date,
                return_date=o.return_date,
                nights=n,
                stops=o.stops,
                carrier=o.carrier,
                kind="stored",
                links=links.all_links(
                    origin, o.dest, o.depart_date, o.return_date, currency, marker
                ),
            )
        )

    used = 0
    if live is not None and verify_top > 0:
        for d in dests[:verify_top]:
            before = live.stats.requests
            try:
                res = live.one_way(origin, d.code, d.depart_date)
                d.live_price = min((o.price for o in res), default=None)
            except SourceError as e:
                notes.append(f"live check {origin}-{d.code} failed: {e}")
            used += live.stats.requests - before
            log(f"live {origin}-{d.code} {d.depart_date}: {d.live_price}")
    if home and not countries and home not in exclude:
        notes.append(
            f"Includes domestic destinations ({home}); use exclude_countries to drop them."
        )
    notes.append(
        "Prices are stored fares other travellers saw in the last few days, for the exact "
        "dates shown. Use find_dates on a destination to get checked prices and other dates."
    )
    return ExploreResult(
        origin=origin,
        window=window,
        nights=nights,
        currency=currency,
        destinations=dests,
        live_checks_used=used,
        notes=notes,
    )
