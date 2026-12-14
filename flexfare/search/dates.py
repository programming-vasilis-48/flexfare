"""find_dates: cheapest dates for a trip to one destination over a flexible window.

Flow (PLAN F1 + F2):
1. Screen: stored Travelpayouts prices for every day of the window, both directions
   (free, ~1 request per month and direction), plus our own earlier live checks.
2. Sample: a few spread-out live checks where nothing is known.
3. Refine: spend the rest of the live budget on the legs of the trips that could still
   be cheapest (cheap or uncertain), and stop early when nothing can beat the best checked trip.
4. Optionally price the best trips as one round-trip ticket (sometimes cheaper).
5. Rank, add a month hint, holiday warnings and booking links.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from pydantic import BaseModel, Field

from flexfare import links
from flexfare.calendar_flags import trip_warnings
from flexfare.models import Offer
from flexfare.optimizer.dates import (
    DayEstimate,
    Pair,
    PricePoint,
    best_per_month,
    diverse_top,
    estimate_days,
    make_pairs,
    month_hint,
    next_checks,
    spread_sample,
)
from flexfare.search.window import days_between, months_between
from flexfare.sources.base import SourceBlocked, SourceError, cheapest_per_day
from flexfare.store.cache import CachedSource
from flexfare.store.sqlite import Store

HISTORY_DAYS = 14  # reuse our own live checks up to this old, as less certain history
LIVE_FRESH = timedelta(hours=6)
MAX_FAILURES_IN_ROW = 3


class LegQuote(BaseModel):
    origin: str
    dest: str
    date: date
    price: float | None
    kind: str = Field(description="live | stored | history | estimate")
    age_hours: float | None = None
    carrier: str | None = None
    stops: int | None = None
    duration_min: int | None = None
    depart_time: str | None = None
    booking_url: str | None = None


class TripOption(BaseModel):
    rank: int
    depart_date: date
    return_date: date
    nights: int
    total_price: float
    currency: str
    ticket: str = Field(description="'round trip' or 'two one-way tickets'")
    verified: bool = Field(description="True when both flights were checked live just now")
    legs: list[LegQuote]
    round_trip_price: float | None = None
    links: dict[str, str]
    warnings: list[str] = Field(default_factory=list)


class MonthBestOut(BaseModel):
    month: str
    cheapest_total: float
    depart_date: date
    return_date: date
    verified: bool


class FindDatesResult(BaseModel):
    origin: str
    dest: str
    window: tuple[date, date]
    nights: tuple[int, int]
    currency: str
    options: list[TripOption]
    months: list[MonthBestOut]
    month_hint: str | None = None
    live_checks_used: int = 0
    live_checks_budget: int = 0
    days_with_stored_price: int = 0
    notes: list[str] = Field(default_factory=list)


def _age_days(o: Offer, now: datetime) -> float | None:
    seen = o.found_at
    if seen is None:
        return None
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=UTC)
    return max(0.0, (now - seen).total_seconds() / 86400)


class _Leg:
    """Known prices and offers for one direction."""

    def __init__(self, origin: str, dest: str, days: list[date]) -> None:
        self.origin, self.dest, self.days = origin, dest, days
        self.dayset = set(days)
        self.known: dict[date, PricePoint] = {}
        self.offers: dict[date, Offer] = {}

    def put(self, day: date, point: PricePoint, offer: Offer | None, override: bool) -> None:
        if day not in self.dayset:
            return
        old = self.known.get(day)
        if old is None or override or point.price < old.price:
            self.known[day] = point
            if offer is not None:
                self.offers[day] = offer
            elif override:
                self.offers.pop(day, None)


def find_dates(
    origin: str,
    dest: str,
    *,
    window: tuple[date, date],
    nights: tuple[int, int],
    stored: CachedSource | None,
    live: CachedSource | None,
    store: Store | None = None,
    max_live_checks: int = 24,
    top: int = 5,
    depart_weekdays: set[int] | None = None,
    check_round_trip: bool = True,
    history_source: str = "google_flights",
    currency: str = "EUR",
    marker: str | None = None,
    now: datetime | None = None,
    log: Callable[[str], None] | None = None,
) -> FindDatesResult:
    origin, dest = origin.upper(), dest.upper()
    now = now or datetime.now(UTC)
    log = log or (lambda _msg: None)
    start, end = window
    lo, hi = nights
    notes: list[str] = []
    out = _Leg(origin, dest, days_between(start, end))
    back = _Leg(dest, origin, days_between(start + timedelta(days=lo), end + timedelta(days=hi)))
    legs = {"out": out, "back": back}

    # 1. screen with stored prices --------------------------------------------------
    if stored is not None:
        for leg in legs.values():
            for month in months_between(leg.days[0], leg.days[-1]):
                found: list[Offer] = []
                for fetch in (stored.month_offers, stored.month_matrix):
                    try:
                        found += [
                            o for o in fetch(leg.origin, leg.dest, month) if not o.return_date
                        ]
                    except SourceError as e:
                        notes.append(f"stored prices {leg.origin}-{leg.dest} {month}: {e}")
                        break
                for day, o in cheapest_per_day(found).items():
                    leg.put(day, PricePoint(o.price, "stored", _age_days(o, now)), o, False)
    else:
        notes.append(
            "No stored prices (TRAVELPAYOUTS_TOKEN missing): screening used live checks only."
        )
    n_stored = sum(1 for leg in legs.values() for p in leg.known.values() if p.kind == "stored")

    # 2. our own earlier live checks -------------------------------------------------
    if store is not None:
        for leg in legs.values():
            hist = store.latest_one_way(
                source=live.name if live is not None else history_source,
                origin=leg.origin,
                dest=leg.dest,
                currency=currency,
                since=now - timedelta(days=HISTORY_DAYS),
            )
            for day, (price, fetched) in hist.items():
                if fetched.tzinfo is None:
                    fetched = fetched.replace(tzinfo=UTC)
                age = now - fetched
                kind = "live" if age <= LIVE_FRESH else "history"
                leg.put(day, PricePoint(price, kind, age.total_seconds() / 86400), None, True)

    # 3. live checks ---------------------------------------------------------------------
    used = 0
    failures_in_row = 0

    def check(direction: str, day: date) -> bool:
        nonlocal used, failures_in_row
        leg = legs[direction]
        before = live.stats.requests
        try:
            offers = live.one_way(leg.origin, leg.dest, day)
            failures_in_row = 0
        except SourceBlocked as e:
            used += live.stats.requests - before
            notes.append(str(e))
            return False
        except SourceError as e:
            used += live.stats.requests - before
            failures_in_row += 1
            notes.append(f"live check {leg.origin}-{leg.dest} {day} failed: {e}")
            return failures_in_row < MAX_FAILURES_IN_ROW
        used += live.stats.requests - before
        best = min(offers, key=lambda o: o.price) if offers else None
        price = best.price if best else math.inf
        leg.put(day, PricePoint(price, "live"), best, True)
        log(f"live {leg.origin}-{leg.dest} {day}: {price if best else 'no flights'}")
        return True

    def estimates() -> tuple[dict[date, DayEstimate], dict[date, DayEstimate]]:
        return estimate_days(out.days, out.known), estimate_days(back.days, back.known)

    def out_days() -> list[date]:
        if not depart_weekdays:
            return out.days
        return [d for d in out.days if d.weekday() in depart_weekdays]

    if live is not None and max_live_checks > 0:
        # 3a. coarse sample where nothing reliable is known (about 40% of the budget)
        per_leg = max(1, int(max_live_checks * 0.4) // 2)
        sample = []
        for direction, leg in legs.items():
            reliable = [d for d, p in leg.known.items() if p.kind in ("live", "stored")]
            sample += [(direction, d) for d in spread_sample(leg.days, reliable, per_leg)]
        sample.sort(key=lambda t: (t[1], t[0]))
        ok = True
        for direction, day in sample:
            if used >= max_live_checks or not ok:
                break
            ok = check(direction, day)
        # 3b. refine where the cheapest trips could be
        steps = 0
        while ok and used < max_live_checks and steps < max_live_checks * 3:
            steps += 1
            est_out, est_back = estimates()
            pairs = make_pairs(est_out, est_back, nights, out_days())
            todo = next_checks(pairs, n=1)
            if not todo:
                log("stopping early: no unchecked dates can beat the best checked trip")
                break
            ok = check(todo[0].direction, todo[0].day)
        if not ok:
            notes.append(
                "Live checks stopped after repeated failures; results lean on stored data."
            )
    elif live is None and max_live_checks > 0:
        notes.append(
            "Live checks unavailable: prices are stored or estimated, check before booking."
        )
    else:
        notes.append("Stored prices only (no live checks requested): check before booking.")

    # 4. rank ------------------------------------------------------------------------------
    est_out, est_back = estimates()
    pairs = make_pairs(est_out, est_back, nights, out_days())
    if not pairs:
        notes.append(
            "No prices found for this route and window. Check the codes with lookup_place, "
            "try a nearby bigger airport, or a later window."
        )
    verified = [p for p in pairs if p.verified]
    chosen = diverse_top(verified, top)
    if len(chosen) < top:
        rest = [p for p in pairs if not p.verified]
        chosen += diverse_top(rest, top - len(chosen))

    options = []
    for i, p in enumerate(chosen, 1):
        rt_price = None
        if (
            check_round_trip
            and live is not None
            and p.verified
            and i <= 2
            and used < max_live_checks + 2  # a round-trip check may use up to 2 extra
        ):
            before = live.stats.requests
            try:
                rts = live.round_trip(origin, dest, p.out.day, p.back.day)
                rt_price = min((o.price for o in rts), default=None)
            except SourceError as e:
                notes.append(f"round-trip check failed: {e}")
            used += live.stats.requests - before
        options.append(_option(i, p, out, back, rt_price, currency, marker, now))
    options.sort(key=lambda o: (not o.verified, o.total_price))
    for i, o in enumerate(options, 1):
        o.rank = i

    months = [
        MonthBestOut(
            month=m.month,
            cheapest_total=round(m.total, 2),
            depart_date=m.pair.out.day,
            return_date=m.pair.back.day,
            verified=m.pair.verified,
        )
        for m in best_per_month(pairs)
    ]
    return FindDatesResult(
        origin=origin,
        dest=dest,
        window=(start, end),
        nights=(lo, hi),
        currency=currency,
        options=options,
        months=months,
        month_hint=month_hint(best_per_month(pairs), currency),
        live_checks_used=used,
        live_checks_budget=max_live_checks,
        days_with_stored_price=n_stored,
        notes=notes,
    )


def _quote(leg: _Leg, est: DayEstimate, now: datetime) -> LegQuote:
    o = leg.offers.get(est.day)
    kind = est.kind
    age = None
    if est.known is not None and est.known.age_days is not None:
        age = round(est.known.age_days * 24, 1)
    return LegQuote(
        origin=leg.origin,
        dest=leg.dest,
        date=est.day,
        price=round(est.price, 2),
        kind=kind,
        age_hours=age,
        carrier=o.carrier if o else None,
        stops=o.stops if o else None,
        duration_min=o.duration_min if o else None,
        depart_time=o.depart_time if o else None,
        booking_url=o.booking_url if o else None,
    )


def _option(
    rank: int,
    p: Pair,
    out: _Leg,
    back: _Leg,
    rt_price: float | None,
    currency: str,
    marker: str | None,
    now: datetime,
) -> TripOption:
    legs = [_quote(out, p.out, now), _quote(back, p.back, now)]
    one_ways = p.out.price + p.back.price
    use_rt = rt_price is not None and rt_price < one_ways * 0.99
    total = rt_price if use_rt else one_ways
    warnings = trip_warnings(out.origin, out.dest, p.out.day, p.back.day)
    for q in legs:
        if q.kind == "estimate":
            warnings.append(
                f"{q.origin}-{q.dest} {q.date:%d %b} price is estimated from nearby days."
            )
        elif q.kind == "stored":
            if q.age_hours is None:
                seen = "seen by other travellers in the last few days"
            elif q.age_hours < 24:
                seen = "seen by other travellers today"
            else:
                seen = f"seen by other travellers {q.age_hours / 24:.0f} days ago"
            warnings.append(f"{q.origin}-{q.dest} {q.date:%d %b} is a stored price, {seen}.")
        elif q.kind == "history":
            days = (q.age_hours or 0) / 24
            when = "earlier today" if days < 1 else f"{days:.0f} days ago"
            warnings.append(f"{q.origin}-{q.dest} {q.date:%d %b} was checked live {when}.")
    if not use_rt:
        warnings.append(
            "Priced as two one-way tickets: if one flight is cancelled the other is not "
            "protected. Also compare the round-trip price on the booking site."
        )
    return TripOption(
        rank=rank,
        depart_date=p.out.day,
        return_date=p.back.day,
        nights=p.nights,
        total_price=round(total, 2),
        currency=currency,
        ticket="round trip" if use_rt else "two one-way tickets",
        verified=p.verified,
        legs=legs,
        round_trip_price=round(rt_price, 2) if rt_price is not None else None,
        links=links.all_links(out.origin, out.dest, p.out.day, p.back.day, currency, marker),
        warnings=warnings,
    )
