"""The interface every price source implements."""

from __future__ import annotations

from datetime import date
from typing import Protocol, runtime_checkable

from flexfare.models import Offer


class SourceError(RuntimeError):
    """A source failed. The message is plain language and says what to try next."""


class SourceUnavailable(SourceError):
    """The source cannot be used at all (e.g. missing API key)."""


class SourceBlocked(SourceError):
    """The site is refusing automated requests (bot check / rate limit). Back off."""


@runtime_checkable
class PriceSource(Protocol):
    name: str
    is_live: bool  # False for stored/old data
    currency: str

    def one_way(self, origin: str, dest: str, depart: date) -> list[Offer]: ...

    def round_trip(self, origin: str, dest: str, depart: date, back: date) -> list[Offer]: ...

    def month_calendar(self, origin: str, dest: str, month: str) -> dict[date, Offer]:
        """Cheapest one-way offer per departure day in `month` ("YYYY-MM")."""
        ...


def cheapest_per_day(offers: list[Offer]) -> dict[date, Offer]:
    best: dict[date, Offer] = {}
    for o in offers:
        if o.depart_date not in best or o.price < best[o.depart_date].price:
            best[o.depart_date] = o
    return dict(sorted(best.items()))


def month_days(month: str) -> list[date]:
    """All days of "YYYY-MM"."""
    year, mon = (int(x) for x in month.split("-"))
    d = date(year, mon, 1)
    days = []
    while d.month == mon:
        days.append(d)
        d = date.fromordinal(d.toordinal() + 1)
    return days
