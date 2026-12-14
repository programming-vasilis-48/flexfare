from datetime import date

from conftest import FakeSource

from flexfare.collect import LiveConfig, Route, Watchlist, collect, months_from
from flexfare.probe import live_sample_days, probe
from flexfare.store.cache import CachedSource
from flexfare.store.rate_limit import RateLimiter

TODAY = date(2026, 12, 14)


def test_probe_reports_coverage_and_gap(store):
    stored = FakeSource("travelpayouts", prices={date(2027, 7, d): 400 for d in (1, 4, 7)})
    live = FakeSource(
        "google_flights",
        is_live=True,
        prices={date(2027, 7, 1): 440, date(2027, 7, 4): 400, date(2027, 7, 7): 380},
    )
    rep = probe(
        "ath",
        "bkk",
        "2027-07",
        stored=CachedSource(stored, store),
        live=CachedSource(live, store),
        live_step=3,
        today=TODAY,
    )
    v3, v2, g = rep.sources
    assert (v3.days_with_price, v3.days_checked, v3.requests) == (3, 31, 1)
    assert v2.days_with_price == 1
    assert (g.days_checked, g.days_with_price, g.requests) == (11, 3, 11)
    assert g.cheapest_price == 380 and g.cheapest_date == date(2027, 7, 7)
    gap = rep.gaps[0]
    assert gap.days_compared == 3 and gap.within_10pct == 1.0
    assert gap.same_cheapest_day is False


def test_probe_without_stored_source(store):
    live = FakeSource("google_flights", is_live=True, prices={date(2027, 7, 1): 440})
    rep = probe(
        "ATH",
        "BKK",
        "2027-07",
        stored=None,
        live=CachedSource(live, store),
        stored_error="TRAVELPAYOUTS_TOKEN is not set",
        today=TODAY,
    )
    assert rep.sources[0].error.startswith("TRAVELPAYOUTS_TOKEN") and rep.gaps == []


def test_live_sample_days_skip_past():
    assert live_sample_days("2026-12", 3, today=TODAY) == [
        date(2026, 12, d) for d in (16, 19, 22, 25, 28, 31)
    ]


def test_months_from_wraps_year():
    assert months_from(TODAY, 3) == ["2026-12", "2027-01", "2027-02"]


def test_collect_stored_and_live_budget(store):
    wl = Watchlist(
        months_ahead=2,
        routes=[Route(origin="ATH", dest="BKK")],
        live=LiveConfig(max_requests=3, days_ahead=[10, 20, 30, 40]),
    )
    stored = FakeSource("travelpayouts")
    live = FakeSource("google_flights", is_live=True)
    res = collect(
        wl,
        stored=CachedSource(stored, store),
        live=CachedSource(live, store),
        today=TODAY,
        stored_pause=RateLimiter(0, 0),
        log=lambda *_: None,
    )
    # 2 directions x 2 months x 2 endpoints
    assert res.stored_requests == 8
    assert res.live_requests == 3 and len(live.calls) == 3


def test_live_days_rotate_and_cover_every_day_over_a_week():
    from datetime import date, timedelta

    from flexfare.collect import LiveConfig, live_days

    cfg = LiveConfig(step_days=7, min_days_ahead=7, max_days_ahead=60)
    start = date(2027, 1, 1)
    covered = set()
    for k in range(7):
        today = start + timedelta(days=k)
        covered |= {(d - start).days for d in live_days(cfg, today)}
    assert set(range(14, 61)) <= covered  # once the rotation has run a full week
    assert live_days(LiveConfig(days_ahead=[14]), start) == [start + timedelta(days=14)]


def test_collect_explore_origins_and_bot_check_stop(store):
    from datetime import date

    from conftest import FakeSource

    from flexfare.collect import LiveConfig, Watchlist, collect
    from flexfare.sources.base import SourceBlocked
    from flexfare.store.cache import CachedSource

    class Anywhere(FakeSource):
        def anywhere_one_way(self, origin, month):
            return []

        def anywhere_round_trip(self, origin, month):
            return []

    class Blocked(FakeSource):
        def one_way(self, origin, dest, depart):
            self.calls.append(depart)
            raise SourceBlocked("bot check")

    class NoPause:
        def wait(self):
            return 0.0

    stored = CachedSource(Anywhere(), store)
    blocked = Blocked(name="gf", is_live=True)
    wl = Watchlist(
        months_ahead=2,
        routes=[{"origin": "ATH", "dest": "BKK"}],
        explore_origins=["ATH"],
        live=LiveConfig(max_requests=10, step_days=30),
    )
    res = collect(
        wl,
        stored=stored,
        live=CachedSource(blocked, store),
        today=date(2027, 1, 1),
        stored_pause=NoPause(),
        log=lambda *_: None,
    )
    assert res.stored_requests == 2 * 2 * 2 + 2 * 2  # route v3+v2, both ways + anywhere rt/ow
    assert len(blocked.calls) == 1 and any("bot check" in e for e in res.errors)
