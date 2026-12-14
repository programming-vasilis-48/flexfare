"""Live Google Flights prices via fli (punitarani/fli, PyPI package `flights`, pinned).

fli uses Google's internal web interface, so it can break and must be used
gently: every request goes through our RateLimiter (one request per 2-4 s with
jitter) and fli's own thread pool is reduced to a single worker.

Note on date grids: since fli 0.10 `SearchDates` no longer uses Google's calendar
endpoint (it was closed); it fetches one full search page (~2 MB) per date, in
parallel. So a "date grid" costs the same as one search per day. We therefore
build month calendars from our own rate-limited one-way searches, which also
keeps every offer (carrier, stops, times) instead of only the minimum.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from typing import Any

from flexfare.models import Offer
from flexfare.sources.base import SourceBlocked, SourceError, cheapest_per_day, month_days
from flexfare.store.rate_limit import RateLimiter


def _airline_code(airline: Any) -> str | None:
    name = getattr(airline, "name", None)
    return name.lstrip("_") if name else None


def _resolve(code: str, expand_city: Callable[[str], list[str]] | None) -> list[Any]:
    from fli.models import Airport

    code = code.upper()
    if code in Airport.__members__:
        return [Airport[code]]
    if expand_city:
        found = [Airport[c] for c in expand_city(code) if c in Airport.__members__]
        if found:
            return found
    raise SourceError(
        f"Google Flights source does not know the code {code!r}. "
        "Use an airport code (e.g. HND or NRT instead of TYO); lookup_place can find them."
    )


class GoogleFlightsSource:
    name = "google_flights"
    is_live = True

    def __init__(
        self,
        currency: str = "EUR",
        rate_limiter: RateLimiter | None = None,
        expand_city: Callable[[str], list[str]] | None = None,
        search_factory: Callable[[], Any] | None = None,
    ) -> None:
        from fli.search._concurrency import configure_concurrency

        configure_concurrency(1)  # no parallel bursts towards Google
        self.currency = currency.upper()
        self.rate_limiter = rate_limiter or RateLimiter(2.0, 4.0)
        self.expand_city = expand_city
        self._search_factory = search_factory
        self.last_elapsed: float = 0.0

    def _searcher(self) -> Any:
        if self._search_factory:
            return self._search_factory()
        from fli.search import SearchFlights

        return SearchFlights()  # fresh instance per request (not thread-safe)

    def _filters(self, origin: str, dest: str, depart: date, back: date | None) -> Any:
        from fli.models import (
            FlightSearchFilters,
            FlightSegment,
            MaxStops,
            PassengerInfo,
            SeatType,
            SortBy,
            TripType,
        )

        o = _resolve(origin, self.expand_city)
        d = _resolve(dest, self.expand_city)
        segments = [
            FlightSegment(
                departure_airport=[[a, 0] for a in o],
                arrival_airport=[[a, 0] for a in d],
                travel_date=depart.isoformat(),
            )
        ]
        if back:
            segments.append(
                FlightSegment(
                    departure_airport=[[a, 0] for a in d],
                    arrival_airport=[[a, 0] for a in o],
                    travel_date=back.isoformat(),
                )
            )
        return FlightSearchFilters(
            trip_type=TripType.ROUND_TRIP if back else TripType.ONE_WAY,
            passenger_info=PassengerInfo(adults=1),
            flight_segments=segments,
            stops=MaxStops.ANY,
            seat_type=SeatType.ECONOMY,
            sort_by=SortBy.CHEAPEST,
        )

    def _search(self, filters: Any, top_n: int = 3) -> tuple[Any, list[Any]]:
        searcher = self._searcher()
        self.rate_limiter.wait()
        t0 = time.perf_counter()
        try:
            results = searcher.search(filters, top_n=top_n, currency=self.currency)
        except Exception as e:  # fli raises its own SearchClientError family and others
            msg = str(e)
            if any(
                k in msg
                for k in (
                    "Verifying",
                    "bot check",
                    "429",
                    "unusual traffic",
                    "ds:1",
                    "blocked page",
                )
            ):
                raise SourceBlocked(
                    "Google Flights is asking for a bot check (too many requests). Live checks "
                    "are paused for a while; results use stored prices."
                ) from e
            raise SourceError(
                f"Google Flights (fli) request failed: {type(e).__name__}: {str(e)[:200]}. "
                "If this keeps happening fli may be broken; try again later or update fli."
            ) from e
        finally:
            self.last_elapsed = time.perf_counter() - t0
        return searcher, list(results or [])

    def _booking_url(self, searcher: Any, flight: Any) -> str | None:
        try:
            return searcher.build_flight_booking_url(flight, currency=self.currency)
        except Exception:
            return None

    def to_offer(
        self,
        flight: Any,
        origin: str,
        dest: str,
        fetched: datetime,
        back_flight: Any = None,
        booking_url: str | None = None,
    ) -> Offer | None:
        if flight.price is None or not flight.legs:
            return None
        first = flight.legs[0]
        last = flight.legs[-1]
        raw = flight.model_dump(mode="json")
        if back_flight is not None:
            raw = {"outbound": raw, "return": back_flight.model_dump(mode="json")}
        return Offer(
            source=self.name,
            origin=origin.upper(),
            dest=dest.upper(),
            depart_date=first.departure_datetime.date(),
            return_date=back_flight.legs[0].departure_datetime.date() if back_flight else None,
            price=float(flight.price),
            currency=(flight.currency or self.currency).upper(),
            carrier=_airline_code(first.airline),
            stops=flight.stops,
            duration_min=flight.duration,
            depart_time=first.departure_datetime.strftime("%H:%M"),
            is_live=True,
            fetched_at=fetched,
            found_at=fetched,
            booking_url=booking_url,
            raw=raw | {"arrival_airport": last.arrival_airport.name},
        )

    # --- PriceSource interface -------------------------------------------------
    def one_way(self, origin: str, dest: str, depart: date) -> list[Offer]:
        searcher, results = self._search(self._filters(origin, dest, depart, None))
        fetched = datetime.now(UTC)
        offers = []
        for f in results:
            o = self.to_offer(f, origin, dest, fetched, booking_url=self._booking_url(searcher, f))
            if o:
                offers.append(o)
        return sorted(offers, key=lambda o: o.price)

    def round_trip(self, origin: str, dest: str, depart: date, back: date) -> list[Offer]:
        """Costs 1 + 3 page fetches (outbound search + 3 cheapest expanded)."""
        searcher, results = self._search(self._filters(origin, dest, depart, back), top_n=3)
        fetched = datetime.now(UTC)
        offers = []
        for combo in results:
            if not isinstance(combo, tuple) or len(combo) != 2:
                continue
            out, ret = combo
            o = self.to_offer(
                out,
                origin,
                dest,
                fetched,
                back_flight=ret,
                booking_url=self._booking_url(searcher, combo),
            )
            if o:
                offers.append(o)
        return sorted(offers, key=lambda o: o.price)

    def month_calendar(
        self, origin: str, dest: str, month: str, days: Iterable[date] | None = None
    ) -> dict[date, Offer]:
        """Cheapest offer per day; one rate-limited request per day (pass `days` to sample)."""
        offers: list[Offer] = []
        for d in days if days is not None else month_days(month):
            offers.extend(self.one_way(origin, dest, d))
        return cheapest_per_day(offers)
