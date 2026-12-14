"""`flexfare collect`: fetch a fixed watchlist of routes and store every price.

Run it daily. Stored data (Travelpayouts) is cheap: one request per route and
month gives prices for every departure day. Live data (Google Flights via fli)
is kept small and is meant to run on your own computer only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from flexfare.sources.base import SourceError
from flexfare.store.cache import CachedSource
from flexfare.store.rate_limit import RateLimiter


class Route(BaseModel):
    origin: str
    dest: str
    both_ways: bool = True

    def directions(self) -> list[tuple[str, str]]:
        o, d = self.origin.upper(), self.dest.upper()
        return [(o, d), (d, o)] if self.both_ways else [(o, d)]


class LiveConfig(BaseModel):
    max_requests: int = 40  # hard cap per run
    days_ahead: list[int] = Field(default_factory=lambda: [14, 30, 60, 90, 120, 180, 240])
    routes: list[str] | None = None  # e.g. ["ATH-BKK"]; default: every direction


class Watchlist(BaseModel):
    months_ahead: int = 12
    routes: list[Route]
    live: LiveConfig = Field(default_factory=LiveConfig)

    @classmethod
    def load(cls, path: str | Path) -> Watchlist:
        return cls.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def months_from(today: date, n: int) -> list[str]:
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


@dataclass
class CollectResult:
    stored_requests: int = 0
    stored_offers: int = 0
    live_requests: int = 0
    live_offers: int = 0
    errors: list[str] = field(default_factory=list)


def collect(
    watchlist: Watchlist,
    *,
    stored: CachedSource | None,
    live: CachedSource | None,
    today: date | None = None,
    stored_pause: RateLimiter | None = None,
    log=print,
) -> CollectResult:
    today = today or date.today()
    res = CollectResult()
    months = months_from(today, watchlist.months_ahead)
    pause = stored_pause or RateLimiter(0.3, 0.8)
    directions = [d for r in watchlist.routes for d in r.directions()]

    if stored is not None:
        for o, d in directions:
            for month in months:
                for kind, fetch in (("v3", stored.month_offers), ("v2", stored.month_matrix)):
                    pause.wait()
                    try:
                        offers = fetch(o, d, month)
                        res.stored_requests += 1
                        res.stored_offers += len(offers)
                    except SourceError as e:
                        res.errors.append(f"travelpayouts {kind} {o}-{d} {month}: {e}")
            log(f"stored {o}-{d}: done ({len(months)} months)")

    if live is not None:
        wanted = {r.upper() for r in watchlist.live.routes} if watchlist.live.routes else None
        budget = watchlist.live.max_requests
        for o, d in directions:
            if wanted and f"{o}-{d}" not in wanted:
                continue
            for ahead in watchlist.live.days_ahead:
                if res.live_requests >= budget:
                    log(f"live budget of {budget} requests used up")
                    return res
                day = today + timedelta(days=ahead)
                try:
                    before = live.stats.requests
                    offers = live.one_way(o, d, day)
                    res.live_requests += live.stats.requests - before
                    res.live_offers += len(offers)
                except SourceError as e:
                    res.live_requests += 1
                    res.errors.append(f"google_flights {o}-{d} {day}: {e}")
            log(f"live {o}-{d}: done")
    return res
