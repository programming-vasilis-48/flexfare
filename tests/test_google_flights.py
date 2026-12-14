from datetime import date
from typing import ClassVar

import pytest
from conftest import load

from flexfare.sources.base import SourceError
from flexfare.sources.google_flights import GoogleFlightsSource
from flexfare.store.rate_limit import RateLimiter


class FakeSearch:
    """Stands in for fli.search.SearchFlights; returns the saved real response."""

    instances: ClassVar[list] = []

    def __init__(self, results=None, exc=None):
        from fli.models import FlightResult

        raw = load("fli_one_way_ATH_BKK.json")
        self.results = (
            results if results is not None else [FlightResult.model_validate(r) for r in raw]
        )
        self.exc = exc
        self.filters = None
        FakeSearch.instances.append(self)

    def search(self, filters, top_n=5, currency=None, **kw):
        self.filters = filters
        if self.exc:
            raise self.exc
        return self.results

    def build_flight_booking_url(self, flight, currency=None, **kw):
        return "https://www.google.com/travel/flights/booking?tfs=x"


class CountingLimiter(RateLimiter):
    def __init__(self):
        super().__init__(0, 0)
        self.n = 0

    def wait(self):
        self.n += 1
        return 0.0


def test_one_way_converts_real_fli_results():
    lim = CountingLimiter()
    src = GoogleFlightsSource("EUR", lim, search_factory=FakeSearch)
    offers = src.one_way("ATH", "BKK", date(2027, 7, 15))
    assert lim.n == 1
    assert [o.price for o in offers] == sorted(o.price for o in offers)
    o = offers[0]
    assert (o.price, o.carrier, o.stops, o.depart_time) == (445.0, "GF", 1, "07:25")
    assert o.is_live and o.found_at == o.fetched_at
    assert o.depart_date == date(2027, 7, 15)
    assert o.booking_url.startswith("https://www.google.com/travel/flights/booking")


def test_city_codes_expand_to_airports():
    src = GoogleFlightsSource(
        "EUR",
        CountingLimiter(),
        expand_city=lambda c: ["HND", "NRT"],
        search_factory=lambda: FakeSearch(results=[]),
    )
    assert src.one_way("ATH", "TYO", date(2027, 7, 15)) == []
    seg = FakeSearch.instances[-1].filters.flight_segments[0]
    assert {a[0].name for a in seg.arrival_airport} == {"HND", "NRT"}


def test_unknown_code_and_failures_are_plain_errors():
    src = GoogleFlightsSource("EUR", CountingLimiter(), search_factory=FakeSearch)
    with pytest.raises(SourceError, match="lookup_place"):
        src.one_way("ATH", "XXQ", date(2027, 7, 15))
    bad = GoogleFlightsSource(
        "EUR", CountingLimiter(), search_factory=lambda: FakeSearch(exc=TimeoutError("slow"))
    )
    with pytest.raises(SourceError, match="TimeoutError"):
        bad.one_way("ATH", "BKK", date(2027, 7, 15))


def test_month_calendar_samples_given_days():
    lim = CountingLimiter()
    src = GoogleFlightsSource("EUR", lim, search_factory=FakeSearch)
    days = [date(2027, 7, 15), date(2027, 7, 18)]
    cal = src.month_calendar("ATH", "BKK", "2027-07", days=days)
    assert lim.n == 2 and len(cal) == 1  # the fixture's flights all depart on the 15th
