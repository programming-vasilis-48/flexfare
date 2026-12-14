"""Travelpayouts / Aviasales Data API: stored prices from other users' searches.

Prices are cached by Aviasales from real searches, usually 2-7 days old, and
coverage depends on how popular a route is. Use for screening, never as a final
price. Official API, so it is fine to call from a scheduled job.

Endpoints
- GET /aviasales/v3/prices_for_dates  (departure_at=YYYY-MM or YYYY-MM-DD)
- GET /v2/prices/month-matrix         (month=YYYY-MM-01; has `found_at` = price age)

The parsers accept missing fields, because the v3 response format could not be
checked against current public docs while this was written. Fixtures in
tests/fixtures/tp_*.json follow the documented format; refresh them from a real
response with `python scripts/save_tp_fixtures.py` once a token is set.
"""

from __future__ import annotations

import time
from datetime import UTC, date, datetime
from typing import Any

import httpx

from flexfare import links
from flexfare.models import Offer
from flexfare.sources.base import SourceError, SourceUnavailable, cheapest_per_day

BASE_URL = "https://api.travelpayouts.com"
AVIASALES_URL = "https://www.aviasales.com"


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


class TravelpayoutsSource:
    name = "travelpayouts"
    is_live = False

    def __init__(
        self,
        token: str | None,
        currency: str = "EUR",
        marker: str | None = None,
        client: httpx.Client | None = None,
        timeout: float = 20.0,
    ) -> None:
        if not token:
            raise SourceUnavailable(
                "TRAVELPAYOUTS_TOKEN is not set. Get a free token at travelpayouts.com "
                "(join the Aviasales program) and put it in .env."
            )
        self.token = token
        self.currency = currency.upper()
        self.marker = marker
        self.client = client or httpx.Client(timeout=timeout)
        self.last_elapsed: float = 0.0

    # --- HTTP --------------------------------------------------------------
    def _get(self, path: str, params: dict[str, Any]) -> dict:
        t0 = time.perf_counter()
        try:
            r = self.client.get(
                BASE_URL + path,
                params=params,
                headers={"X-Access-Token": self.token, "Accept-Encoding": "gzip, deflate"},
            )
        except httpx.HTTPError as e:
            raise SourceError(f"Travelpayouts request failed ({e}). Try again later.") from e
        finally:
            self.last_elapsed = time.perf_counter() - t0
        if r.status_code == 401:
            raise SourceUnavailable(
                "Travelpayouts rejected the token (401). Check TRAVELPAYOUTS_TOKEN in .env."
            )
        if r.status_code == 429:
            raise SourceError("Travelpayouts rate limit hit (429). Wait a minute and retry.")
        if r.status_code >= 400:
            raise SourceError(f"Travelpayouts error {r.status_code}: {r.text[:200]}")
        body = r.json()
        if isinstance(body, dict) and body.get("success") is False:
            raise SourceError(f"Travelpayouts error: {body.get('error') or body}")
        return body

    # --- v3/prices_for_dates -------------------------------------------------
    def prices_for_dates(
        self,
        origin: str,
        dest: str,
        departure_at: str,
        return_at: str | None = None,
        *,
        direct: bool = False,
        limit: int = 1000,
    ) -> list[Offer]:
        params: dict[str, Any] = {
            "origin": origin.upper(),
            "destination": dest.upper(),
            "departure_at": departure_at,
            "one_way": "false" if return_at else "true",
            "direct": str(direct).lower(),
            "currency": self.currency.lower(),
            "sorting": "price",
            "unique": "false",
            "limit": limit,
            "page": 1,
        }
        if return_at:
            params["return_at"] = return_at
        body = self._get("/aviasales/v3/prices_for_dates", params)
        currency = (body.get("currency") or self.currency).upper()
        fetched = datetime.now(UTC)
        return [
            o
            for item in body.get("data") or []
            if (o := self._offer_v3(item, origin, dest, currency, fetched))
        ]

    def _offer_v3(
        self, item: dict, origin: str, dest: str, currency: str, fetched: datetime
    ) -> Offer | None:
        dep = _parse_dt(item.get("departure_at"))
        price = item.get("price")
        if dep is None or price is None:
            return None
        ret = _parse_dt(item.get("return_at"))
        o = (item.get("origin") or origin).upper()
        d = (item.get("destination") or dest).upper()
        link = item.get("link")
        if link:
            url = AVIASALES_URL + link if link.startswith("/") else link
            if self.marker:
                url += ("&" if "?" in url else "?") + f"marker={self.marker}"
        else:
            url = links.aviasales(o, d, dep.date(), ret.date() if ret else None, self.marker)
        airline = item.get("airline")
        return Offer(
            source=self.name,
            origin=o,
            dest=d,
            depart_date=dep.date(),
            return_date=ret.date() if ret else None,
            price=float(price),
            currency=currency,
            carrier=airline or None,
            stops=item.get("transfers"),
            duration_min=item.get("duration_to") or item.get("duration"),
            depart_time=dep.strftime("%H:%M"),
            is_live=False,
            fetched_at=fetched,
            found_at=None,  # v3 gives no price age
            booking_url=url,
            raw=item,
        )

    # --- v2/prices/month-matrix ----------------------------------------------
    def month_matrix(self, origin: str, dest: str, month: str) -> list[Offer]:
        body = self._get(
            "/v2/prices/month-matrix",
            {
                "origin": origin.upper(),
                "destination": dest.upper(),
                "month": f"{month}-01",
                "currency": self.currency.lower(),
                "show_to_affiliates": "true",
                "one_way": "true",
            },
        )
        fetched = datetime.now(UTC)
        offers = []
        for item in body.get("data") or []:
            dep = _parse_date(item.get("depart_date"))
            if dep is None or item.get("value") is None:
                continue
            o = (item.get("origin") or origin).upper()
            d = (item.get("destination") or dest).upper()
            ret = _parse_date(item.get("return_date"))
            offers.append(
                Offer(
                    source=self.name,
                    origin=o,
                    dest=d,
                    depart_date=dep,
                    return_date=ret,
                    price=float(item["value"]),
                    currency=self.currency,
                    carrier=None,
                    stops=item.get("number_of_changes"),
                    duration_min=item.get("duration"),
                    is_live=False,
                    fetched_at=fetched,
                    found_at=_parse_dt(item.get("found_at")),
                    booking_url=links.aviasales(o, d, dep, ret, self.marker),
                    raw=item,
                )
            )
        return offers

    # --- "anywhere": cheapest destinations from an origin -------------------
    def anywhere_one_way(self, origin: str, month: str) -> list[Offer]:
        """Cheapest one-way fares from `origin` to any destination departing in `month`
        (v3/prices_for_dates without a destination: about one fare per destination)."""
        body = self._get(
            "/aviasales/v3/prices_for_dates",
            {
                "origin": origin.upper(),
                "departure_at": month,
                "one_way": "true",
                "currency": self.currency.lower(),
                "sorting": "price",
                "limit": 1000,
            },
        )
        currency = (body.get("currency") or self.currency).upper()
        fetched = datetime.now(UTC)
        return [
            o
            for item in body.get("data") or []
            if item.get("destination")
            and (o := self._offer_v3(item, origin, "", currency, fetched))
        ]

    def anywhere_round_trip(self, origin: str, month: str) -> list[Offer]:
        """Cheapest round trips from `origin` to every destination, departing in `month`
        (v1/prices/cheap with destination "-"; up to one fare per number of stops)."""
        body = self._get(
            "/v1/prices/cheap",
            {
                "origin": origin.upper(),
                "destination": "-",
                "depart_date": month,
                "currency": self.currency.lower(),
            },
        )
        fetched = datetime.now(UTC)
        offers = []
        for dest, by_stops in (body.get("data") or {}).items():
            if not isinstance(by_stops, dict):
                continue
            for stops, item in by_stops.items():
                dep = _parse_dt(item.get("departure_at"))
                ret = _parse_dt(item.get("return_at"))
                if dep is None or item.get("price") is None:
                    continue
                d = dest.upper()
                offers.append(
                    Offer(
                        source=self.name,
                        origin=origin.upper(),
                        dest=d,
                        depart_date=dep.date(),
                        return_date=ret.date() if ret else None,
                        price=float(item["price"]),
                        currency=self.currency,
                        carrier=item.get("airline") or None,
                        stops=int(stops) if str(stops).isdigit() else None,
                        duration_min=item.get("duration_to"),
                        depart_time=dep.strftime("%H:%M"),
                        is_live=False,
                        fetched_at=fetched,
                        found_at=None,
                        booking_url=links.aviasales(
                            origin, d, dep.date(), ret.date() if ret else None, self.marker
                        ),
                        raw=item,
                    )
                )
        return offers

    # --- PriceSource interface -------------------------------------------------
    def one_way(self, origin: str, dest: str, depart: date) -> list[Offer]:
        return self.prices_for_dates(origin, dest, depart.isoformat())

    def round_trip(self, origin: str, dest: str, depart: date, back: date) -> list[Offer]:
        return self.prices_for_dates(origin, dest, depart.isoformat(), back.isoformat())

    def month_calendar(self, origin: str, dest: str, month: str) -> dict[date, Offer]:
        return cheapest_per_day(self.prices_for_dates(origin, dest, month))
