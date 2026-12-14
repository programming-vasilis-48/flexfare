"""`flexfare probe`: how good is the free stored data for a route and month?

For one route and month it compares
- Travelpayouts v3 prices_for_dates (stored, one request per month)
- Travelpayouts v2 month-matrix     (stored, one request per month, has price age)
- Google Flights via fli            (live, one request per sampled day)
and reports coverage, cheapest price, the stored-vs-live gap and response times.
"""

from __future__ import annotations

import statistics
from datetime import date

from pydantic import BaseModel

from flexfare.models import Offer
from flexfare.sources.base import SourceError, month_days
from flexfare.store.cache import CachedSource


class SourceReport(BaseModel):
    source: str
    is_live: bool
    days_in_month: int
    days_checked: int  # days we asked about (stored: the whole month in 1 request)
    days_with_price: int
    cheapest_price: float | None = None
    cheapest_date: date | None = None
    median_day_price: float | None = None
    requests: int = 0
    cache_hits: int = 0
    failures: int = 0
    avg_response_s: float | None = None
    median_price_age_days: float | None = None  # only when the source reports price age
    error: str | None = None
    prices: dict[date, float] = {}

    @property
    def coverage(self) -> float:
        return self.days_with_price / self.days_checked if self.days_checked else 0.0


class GapReport(BaseModel):
    stored_source: str
    days_compared: int
    median_abs_gap_pct: float | None = None
    mean_gap_pct: float | None = None  # (stored - live) / live; negative = stored too optimistic
    within_10pct: float | None = None  # share of compared days
    same_cheapest_day: bool | None = None  # among compared days
    per_day: dict[date, tuple[float, float]] = {}  # date -> (stored, live)


class ProbeReport(BaseModel):
    origin: str
    dest: str
    month: str
    currency: str
    sources: list[SourceReport]
    gaps: list[GapReport]


def _report(
    name: str,
    is_live: bool,
    month: str,
    checked: int,
    cal: dict[date, Offer],
    src: CachedSource | None,
    req0: tuple[int, int, int, int],
    error: str | None = None,
) -> SourceReport:
    prices = {d: o.price for d, o in cal.items()}
    rep = SourceReport(
        source=name,
        is_live=is_live,
        days_in_month=len(month_days(month)),
        days_checked=checked,
        days_with_price=len(prices),
        error=error,
        prices=prices,
    )
    if prices:
        d_min = min(prices, key=lambda d: prices[d])
        rep.cheapest_price, rep.cheapest_date = prices[d_min], d_min
        rep.median_day_price = statistics.median(prices.values())
    ages = [(o.fetched_at - o.found_at).total_seconds() / 86400 for o in cal.values() if o.found_at]
    if ages and not is_live:
        rep.median_price_age_days = round(statistics.median(ages), 1)
    if src is not None:
        s = src.stats
        rep.requests = s.requests - req0[0]
        rep.cache_hits = s.cache_hits - req0[1]
        rep.failures = s.failures - req0[2]
        new = s.elapsed[req0[3] :]
        rep.avg_response_s = round(sum(new) / len(new), 2) if new else None
    return rep


def _snap(src: CachedSource | None) -> tuple[int, int, int, int]:
    if src is None:
        return (0, 0, 0, 0)
    return (src.stats.requests, src.stats.cache_hits, src.stats.failures, len(src.stats.elapsed))


def compare(stored: SourceReport, live: SourceReport) -> GapReport:
    common = sorted(set(stored.prices) & set(live.prices))
    gap = GapReport(stored_source=stored.source, days_compared=len(common))
    if not common:
        return gap
    pct = [(stored.prices[d] - live.prices[d]) / live.prices[d] * 100 for d in common]
    gap.median_abs_gap_pct = round(statistics.median(abs(p) for p in pct), 1)
    gap.mean_gap_pct = round(statistics.mean(pct), 1)
    gap.within_10pct = round(sum(abs(p) <= 10 for p in pct) / len(pct), 2)
    gap.same_cheapest_day = min(common, key=lambda d: stored.prices[d]) == min(
        common, key=lambda d: live.prices[d]
    )
    gap.per_day = {d: (stored.prices[d], live.prices[d]) for d in common}
    return gap


def live_sample_days(month: str, step: int, today: date | None = None) -> list[date]:
    today = today or date.today()
    return [d for d in month_days(month)[::step] if d > today]


def probe(
    origin: str,
    dest: str,
    month: str,
    *,
    stored: CachedSource | None,
    live: CachedSource | None,
    live_step: int = 3,
    stored_error: str | None = None,
    live_error: str | None = None,
    today: date | None = None,
    currency: str = "EUR",
) -> ProbeReport:
    origin, dest = origin.upper(), dest.upper()
    n_days = len(month_days(month))
    reports: list[SourceReport] = []

    if stored is not None:
        for name, fetch in (
            ("travelpayouts:v3", stored.month_offers),
            ("travelpayouts:v2-month-matrix", stored.month_matrix),
        ):
            snap, err, cal = _snap(stored), None, {}
            try:
                from flexfare.sources.base import cheapest_per_day

                cal = cheapest_per_day(
                    [o for o in fetch(origin, dest, month) if o.return_date is None]
                )
            except SourceError as e:
                err = str(e)
            reports.append(_report(name, False, month, n_days, cal, stored, snap, err))
    else:
        reports.append(
            SourceReport(
                source="travelpayouts",
                is_live=False,
                days_in_month=n_days,
                days_checked=0,
                days_with_price=0,
                error=stored_error or "not configured",
            )
        )

    if live is not None:
        days = live_sample_days(month, live_step, today)
        snap, cal, errors = _snap(live), {}, []
        for d in days:
            try:
                cal.update(live.month_calendar(origin, dest, month, days=[d]))
            except SourceError as e:
                errors.append(str(e))
        err = f"{len(errors)} of {len(days)} days failed: {errors[0]}" if errors else None
        reports.append(_report("google_flights", True, month, len(days), cal, live, snap, err))
    else:
        reports.append(
            SourceReport(
                source="google_flights",
                is_live=True,
                days_in_month=n_days,
                days_checked=0,
                days_with_price=0,
                error=live_error or "not configured",
            )
        )

    live_rep = next((r for r in reports if r.is_live and r.prices), None)
    gaps = [compare(r, live_rep) for r in reports if not r.is_live and r.prices] if live_rep else []
    return ProbeReport(
        origin=origin, dest=dest, month=month, currency=currency, sources=reports, gaps=gaps
    )
