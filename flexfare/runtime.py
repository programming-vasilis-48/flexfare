"""Build the store and sources from settings (shared by CLI and MCP server)."""

from __future__ import annotations

from datetime import timedelta

from flexfare.config import Settings
from flexfare.places import airports_for
from flexfare.sources.base import SourceError
from flexfare.store.cache import CachedSource
from flexfare.store.rate_limit import RateLimiter
from flexfare.store.sqlite import Store


def open_store(settings: Settings, db: str | None = None) -> Store:
    return Store(db or settings.db_path)


def stored_source(
    settings: Settings, store: Store, ttl: timedelta | None = None
) -> tuple[CachedSource | None, str | None]:
    from flexfare.sources.travelpayouts import TravelpayoutsSource

    try:
        src = TravelpayoutsSource(
            settings.travelpayouts_token,
            settings.currency,
            None,  # no affiliate code on flights
        )
    except SourceError as e:
        return None, str(e)
    return CachedSource(src, store, ttl), None


def live_source(
    settings: Settings, store: Store, ttl: timedelta | None = None
) -> tuple[CachedSource | None, str | None]:
    try:
        from flexfare.sources.google_flights import GoogleFlightsSource

        src = GoogleFlightsSource(
            settings.currency,
            RateLimiter(settings.live_min_interval, settings.live_max_interval),
            expand_city=airports_for,
        )
    except (ImportError, SourceError) as e:
        return None, f"Google Flights source unavailable: {e}"
    return CachedSource(src, store, ttl), None
