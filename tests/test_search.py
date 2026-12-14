from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx
from conftest import load, make_offer

from flexfare.search.check import LegRequest, check_trip
from flexfare.search.dates import find_dates
from flexfare.search.explore import explore
from flexfare.sources.base import SourceBlocked, SourceError
from flexfare.sources.travelpayouts import BASE_URL, TravelpayoutsSource
from flexfare.store.cache import CachedSource

NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)


class RouteFake:
    """Fake source with prices per (origin, dest, day)."""

    def __init__(self, name, is_live, prices, blocked=False):
        self.name, self.is_live, self.currency = name, is_live, "EUR"
        self.prices = prices  # {(o, d): {day: price}}
        self.blocked = blocked
        self.calls = []

    def _offers(self, o, d, days, live):
        table = self.prices.get((o, d), {})
        return [
            make_offer(x, p, self.name, live, origin=o, dest=d)
            for x, p in table.items()
            if x in days
        ]

    def one_way(self, o, d, day):
        self.calls.append((o, d, day))
        if self.blocked:
            raise SourceBlocked("bot check")
        return self._offers(o, d, {day}, True)

    def round_trip(self, o, d, out, back):
        self.calls.append(("rt", o, d, out, back))
        price = self.prices.get((o, d), {}).get(out, 0) + self.prices.get((d, o), {}).get(back, 0)
        return [make_offer(out, price * 0.9, self.name, True, return_date=back)]

    def prices_for_dates(self, o, d, month):
        table = self.prices.get((o, d), {})
        return self._offers(o, d, {x for x in table if f"{x:%Y-%m}" == month}, False)

    def month_matrix(self, o, d, month):
        return []

    def month_calendar(self, o, d, month):
        return {}


def span(start, n, price_fn):
    return {start + timedelta(days=i): price_fn(start + timedelta(days=i)) for i in range(n)}


START = date(2027, 7, 1)


def truth():
    # outbound: one cheap day (Jul 18); return: flat
    out = span(START, 40, lambda d: 200 if d == date(2027, 7, 18) else 400)
    back = span(START, 60, lambda d: 300)
    return {("ATH", "BKK"): out, ("BKK", "ATH"): back}


def test_find_dates_finds_the_cheap_day_from_sparse_stored_data(store):
    t = truth()
    stored_prices = {
        ("ATH", "BKK"): {d: p for d, p in t[("ATH", "BKK")].items() if d.day % 5 == 3},
        ("BKK", "ATH"): {d: p for d, p in t[("BKK", "ATH")].items() if d.day % 5 == 0},
    }
    stored = CachedSource(RouteFake("tp", False, stored_prices), store)
    live_fake = RouteFake("gf", True, t)
    live = CachedSource(live_fake, store)
    res = find_dates(
        "ATH",
        "BKK",
        window=(START, date(2027, 7, 31)),
        nights=(7, 7),
        stored=stored,
        live=live,
        store=store,
        max_live_checks=12,
        now=NOW,
    )
    best = res.options[0]
    assert best.depart_date == date(2027, 7, 18) and best.verified
    assert best.ticket == "round trip" and best.total_price == pytest.approx(450)
    assert res.live_checks_used <= 12 + 2
    assert best.links["google_flights"].startswith("https://www.google.com/travel/flights")
    assert res.days_with_stored_price > 0


def test_find_dates_without_live_uses_stored_and_history(store):
    t = truth()
    stored = CachedSource(RouteFake("tp", False, t), store)
    # an earlier live check, 3 days old, becomes "history"
    old = NOW - timedelta(days=3)
    store.record_query(
        source="google_flights",
        kind="one_way",
        query_key="ATH-BKK-2027-07-10",
        currency="EUR",
        offers=[make_offer(date(2027, 7, 10), 150, "google_flights", True)],
        fetched_at=old,
    )
    res = find_dates(
        "ATH",
        "BKK",
        window=(START, date(2027, 7, 31)),
        nights=(7, 7),
        stored=stored,
        live=None,
        store=store,
        max_live_checks=0,
        now=NOW,
    )
    best = res.options[0]
    assert best.depart_date == date(2027, 7, 10) and best.legs[0].kind == "history"
    assert not best.verified
    assert any("checked live 3 days ago" in w for w in best.warnings)
    assert any("Stored prices only" in n for n in res.notes)


def test_find_dates_stops_on_bot_check_and_pauses(store):
    t = truth()
    stored = CachedSource(RouteFake("tp", False, t), store)
    blocked = RouteFake("gf", True, t, blocked=True)
    live = CachedSource(blocked, store)
    res = find_dates(
        "ATH",
        "BKK",
        window=(START, date(2027, 7, 31)),
        nights=(7, 7),
        stored=stored,
        live=live,
        store=store,
        max_live_checks=10,
        now=NOW,
    )
    assert len(blocked.calls) == 1  # stopped after the first block
    assert res.options and not res.options[0].verified
    # a new search right after does not send any request
    live2 = CachedSource(blocked, store)
    with pytest.raises(SourceBlocked):
        live2.one_way("ATH", "BKK", date(2027, 7, 5))
    assert len(blocked.calls) == 1


def test_find_dates_reports_no_data(store):
    res = find_dates(
        "ATH",
        "XXX",
        window=(START, date(2027, 7, 10)),
        nights=(3, 3),
        stored=None,
        live=None,
        store=store,
        max_live_checks=0,
        now=NOW,
    )
    assert res.options == [] and any("No prices found" in n for n in res.notes)


@respx.mock
def test_explore_ranks_destinations_and_filters(store):
    respx.get(f"{BASE_URL}/v1/prices/cheap").mock(
        return_value=httpx.Response(200, json=load("tp_anywhere_round_trip_ATH_2027-01.json"))
    )
    stored = CachedSource(TravelpayoutsSource("tok", "EUR", client=httpx.Client()), store)
    res = explore("ATH", window=(date(2027, 1, 1), date(2027, 1, 31)), stored=stored, nights=(7, 8))
    codes = [d.code for d in res.destinations]
    assert codes[:2] == ["BTS", "BUD"]
    assert all(d.nights in (7, 8) and d.ticket == "round trip" for d in res.destinations)
    assert res.destinations[0].price == 42 and res.destinations[0].city == "Bratislava"
    only = explore(
        "ATH", window=(date(2027, 1, 1), date(2027, 1, 31)), stored=stored, countries={"TH"}
    )
    assert [d.code for d in only.destinations] == ["BKK"]
    cheap = explore(
        "ATH", window=(date(2027, 1, 1), date(2027, 1, 31)), stored=stored, max_price=60
    )
    assert {d.code for d in cheap.destinations} == {"BTS", "BUD"}


@respx.mock
def test_explore_one_way(store):
    respx.get(f"{BASE_URL}/aviasales/v3/prices_for_dates").mock(
        return_value=httpx.Response(200, json=load("tp_anywhere_one_way_ATH_2027-01.json"))
    )
    stored = CachedSource(TravelpayoutsSource("tok", "EUR", client=httpx.Client()), store)
    res = explore("ATH", window=(date(2027, 1, 1), date(2027, 1, 31)), stored=stored, one_way=True)
    assert res.destinations[0].code == "BTS" and res.destinations[0].price == 22
    assert len({d.code for d in res.destinations}) == len(res.destinations)  # one per city


def test_explore_without_token_says_what_to_do():
    res = explore("ATH", window=(date(2027, 1, 1), date(2027, 1, 31)), stored=None)
    assert res.destinations == [] and "TRAVELPAYOUTS_TOKEN" in res.notes[0]


def test_check_trip(store):
    t = truth()
    live = CachedSource(RouteFake("gf", True, t), store)
    res = check_trip(
        [
            LegRequest(origin="ATH", dest="BKK", date=date(2027, 7, 18)),
            LegRequest(origin="BKK", dest="ATH", date=date(2027, 7, 25)),
        ],
        live=live,
    )
    assert [r.price for r in res.legs] == [200, 300] and res.total_price == 500
    res = check_trip([LegRequest(origin="ATH", dest="BKK", date=date(2027, 9, 1))], live=live)
    assert res.legs[0].price is None and res.total_price is None


def test_source_errors_are_plain(store):
    class Broken(RouteFake):
        def one_way(self, o, d, day):
            raise SourceError("boom")

    live = CachedSource(Broken("gf", True, {}), store)
    res = check_trip([LegRequest(origin="ATH", dest="BKK", date=date(2027, 7, 18))], live=live)
    assert res.legs[0].error == "boom"
