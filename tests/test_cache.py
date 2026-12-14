from datetime import date, timedelta

import pytest
from conftest import FakeSource

from flexfare.sources.base import SourceError
from flexfare.store.cache import CachedSource

D = date(2027, 7, 3)


def test_second_call_is_served_from_cache(store):
    src = FakeSource(is_live=True, prices={D: 400})
    c = CachedSource(src, store)
    assert c.one_way("ATH", "BKK", D)[0].price == 400
    assert c.one_way("ATH", "BKK", D)[0].price == 400
    assert len(src.calls) == 1
    assert (c.stats.requests, c.stats.cache_hits) == (1, 1)


def test_empty_answers_are_cached_too(store):
    src = FakeSource(is_live=True)
    c = CachedSource(src, store)
    assert c.one_way("ATH", "BKK", D) == [] and c.one_way("ATH", "BKK", D) == []
    assert len(src.calls) == 1


def test_expired_entries_are_refetched(store):
    src = FakeSource(is_live=True, prices={D: 400})
    c = CachedSource(src, store, ttl=timedelta(0))
    c.one_way("ATH", "BKK", D)
    c.one_way("ATH", "BKK", D)
    assert len(src.calls) == 2


def test_failures_are_recorded_and_not_cached(store):
    src = FakeSource(is_live=True, fail_on={D})
    c = CachedSource(src, store)
    for _ in range(2):
        with pytest.raises(SourceError):
            c.one_way("ATH", "BKK", D)
    assert len(src.calls) == 2 and c.stats.failures == 2
    assert store.count("queries") == 2


def test_stored_month_calendar_uses_one_request(store):
    src = FakeSource(prices={D: 400, date(2027, 7, 9): 380, date(2027, 8, 1): 1})
    c = CachedSource(src, store)
    cal = c.month_calendar("ATH", "BKK", "2027-07")
    assert {d: o.price for d, o in cal.items()} == {D: 400, date(2027, 7, 9): 380}
    c.month_calendar("ATH", "BKK", "2027-07")
    assert [k for k, *_ in src.calls] == ["month"]


def test_live_month_calendar_one_request_per_day(store):
    src = FakeSource(is_live=True, prices={D: 400})
    c = CachedSource(src, store)
    cal = c.month_calendar("ATH", "BKK", "2027-07", days=[D, date(2027, 7, 4)])
    assert list(cal) == [D] and len(src.calls) == 2
