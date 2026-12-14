"""Cache wrapper: answers from SQLite when a fresh enough answer exists, else asks the
source and stores everything it returns (including empty answers and failures)."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta

from flexfare.models import Offer
from flexfare.sources.base import (
    PriceSource,
    SourceBlocked,
    SourceError,
    cheapest_per_day,
    month_days,
)
from flexfare.store.sqlite import Store, utcnow

DEFAULT_TTL = {True: timedelta(hours=6), False: timedelta(hours=24)}  # is_live -> ttl
BLOCK_PAUSE = timedelta(hours=1)  # after a bot check, no requests to that source for this long


@dataclass
class CallStats:
    requests: int = 0  # real requests sent to the source
    cache_hits: int = 0
    failures: int = 0
    elapsed: list[float] = field(default_factory=list)  # per real request, seconds


class CachedSource:
    def __init__(self, source: PriceSource, store: Store, ttl: timedelta | None = None) -> None:
        self.source = source
        self.store = store
        self.ttl = ttl if ttl is not None else DEFAULT_TTL[source.is_live]
        self.stats = CallStats()

    @property
    def name(self) -> str:
        return self.source.name

    @property
    def is_live(self) -> bool:
        return self.source.is_live

    @property
    def currency(self) -> str:
        return self.source.currency

    def _cached(self, kind: str, key: str, fetch: Callable[[], list[Offer]]) -> list[Offer]:
        since = utcnow() - self.ttl
        qid = self.store.fresh_query(
            source=self.name, kind=kind, query_key=key, currency=self.currency, since=since
        )
        if qid is not None:
            self.stats.cache_hits += 1
            return self.store.offers_for_query(qid)
        blocked = self.store.fresh_query(
            source=self.name,
            kind="blocked",
            query_key="*",
            currency="",
            since=utcnow() - BLOCK_PAUSE,
        )
        if blocked is not None:
            self.stats.cache_hits += 1  # no request sent
            raise SourceBlocked(
                f"{self.name} asked for a bot check recently; live checks are paused for up to "
                f"{BLOCK_PAUSE.seconds // 60} minutes. Results use stored prices meanwhile."
            )
        t0 = time.perf_counter()
        self.stats.requests += 1
        try:
            offers = fetch()
        except SourceError as e:
            if isinstance(e, SourceBlocked):
                self.store.record_query(
                    source=self.name,
                    kind="blocked",
                    query_key="*",
                    currency="",
                    offers=[],
                    error=str(e)[:500],
                )
            elapsed = time.perf_counter() - t0
            self.stats.failures += 1
            self.stats.elapsed.append(elapsed)
            self.store.record_query(
                source=self.name,
                kind=kind,
                query_key=key,
                currency=self.currency,
                offers=[],
                ok=False,
                elapsed_s=elapsed,
                error=str(e)[:500],
            )
            raise
        elapsed = time.perf_counter() - t0
        self.stats.elapsed.append(elapsed)
        self.store.record_query(
            source=self.name,
            kind=kind,
            query_key=key,
            currency=self.currency,
            offers=offers,
            elapsed_s=elapsed,
        )
        return offers

    def one_way(self, origin: str, dest: str, depart: date) -> list[Offer]:
        key = f"{origin}-{dest}-{depart.isoformat()}"
        return self._cached("one_way", key, lambda: self.source.one_way(origin, dest, depart))

    def round_trip(self, origin: str, dest: str, depart: date, back: date) -> list[Offer]:
        key = f"{origin}-{dest}-{depart.isoformat()}-{back.isoformat()}"
        return self._cached(
            "round_trip", key, lambda: self.source.round_trip(origin, dest, depart, back)
        )

    def month_offers(self, origin: str, dest: str, month: str) -> list[Offer]:
        """All offers of a stored-data month query (one request), cached as a whole."""
        fetch_all = getattr(self.source, "prices_for_dates", None)
        if fetch_all is None:
            raise TypeError(f"{self.name} has no single-request month query")
        key = f"{origin}-{dest}-{month}"
        return self._cached("month_calendar", key, lambda: fetch_all(origin, dest, month))

    def month_matrix(self, origin: str, dest: str, month: str) -> list[Offer]:
        fetch = getattr(self.source, "month_matrix", None)
        if fetch is None:
            raise TypeError(f"{self.name} has no month_matrix")
        key = f"{origin}-{dest}-{month}"
        return self._cached("month_matrix", key, lambda: fetch(origin, dest, month))

    def anywhere(self, origin: str, month: str, round_trip: bool) -> list[Offer]:
        """Cheapest fares from `origin` to any destination in `month` (stored sources)."""
        name = "anywhere_round_trip" if round_trip else "anywhere_one_way"
        fetch = getattr(self.source, name, None)
        if fetch is None:
            raise TypeError(f"{self.name} has no {name}")
        return self._cached(name, f"{origin}-{month}", lambda: fetch(origin, month))

    def month_calendar(
        self, origin: str, dest: str, month: str, days: Iterable[date] | None = None
    ) -> dict[date, Offer]:
        """Stored sources: one cached request per month. Live sources: one cached
        one-way request per day (pass `days` to sample a subset)."""
        if not self.is_live and hasattr(self.source, "prices_for_dates"):
            offers = self.month_offers(origin, dest, month)
            return cheapest_per_day([o for o in offers if o.return_date is None])
        offers: list[Offer] = []
        for d in days if days is not None else month_days(month):
            offers.extend(self.one_way(origin, dest, d))
        return cheapest_per_day(offers)
