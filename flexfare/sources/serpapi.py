"""SerpAPI Google Flights: optional fallback when fli breaks (250 free searches/month).

Stub for F0. Planned use: fallback live source, and backfill of
`price_insights.price_history` for key routes (see PLAN.md "Getting history data").
"""

from __future__ import annotations

from datetime import date

from flexfare.models import Offer
from flexfare.sources.base import SourceUnavailable


class SerpApiSource:
    name = "serpapi"
    is_live = True

    def __init__(self, api_key: str | None, currency: str = "EUR") -> None:
        if not api_key:
            raise SourceUnavailable("SERPAPI_KEY is not set (optional fallback source).")
        self.api_key = api_key
        self.currency = currency

    def one_way(self, origin: str, dest: str, depart: date) -> list[Offer]:
        raise NotImplementedError("SerpAPI source is planned after F1.")

    def round_trip(self, origin: str, dest: str, depart: date, back: date) -> list[Offer]:
        raise NotImplementedError("SerpAPI source is planned after F1.")

    def month_calendar(self, origin: str, dest: str, month: str) -> dict[date, Offer]:
        raise NotImplementedError("SerpAPI source is planned after F1.")
