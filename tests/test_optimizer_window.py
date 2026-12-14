import math
from datetime import date, timedelta

import pytest

from flexfare.calendar_flags import holidays_near, trip_warnings
from flexfare.optimizer.dates import (
    PricePoint,
    best_per_month,
    diverse_top,
    estimate_days,
    make_pairs,
    month_hint,
    next_checks,
    spread_sample,
)
from flexfare.search.window import InputError, months_between, parse_nights, parse_window

D0 = date(2027, 7, 1)


def days(n, start=D0):
    return [start + timedelta(days=i) for i in range(n)]


def test_estimate_uses_neighbours_and_grows_uncertainty_with_distance():
    known = {D0: PricePoint(100, "live"), D0 + timedelta(days=4): PricePoint(200, "live")}
    est = estimate_days(days(10), known)
    assert est[D0].price == 100 and est[D0].known is not None
    mid = est[D0 + timedelta(days=2)]
    assert 100 < mid.price < 200 and mid.known is None
    near, far = est[D0 + timedelta(days=5)], est[D0 + timedelta(days=9)]
    assert far.sigma / far.price > near.sigma / near.price


def test_no_flight_days_are_dropped_and_nothing_known_gives_nothing():
    est = estimate_days(days(3), {D0: PricePoint(math.inf, "live")})
    assert est == {}
    est = estimate_days(
        days(3), {D0: PricePoint(math.inf, "live"), D0 + timedelta(1): PricePoint(50, "live")}
    )
    assert D0 not in est and est[D0 + timedelta(2)].price == 50


def test_pairs_respect_nights_and_weekdays():
    est_out = estimate_days(days(10), {d: PricePoint(100, "stored") for d in days(10)})
    est_back = estimate_days(days(20), {d: PricePoint(50, "stored") for d in days(20)})
    pairs = make_pairs(est_out, est_back, (6, 7))
    assert len(pairs) == 20 and all(6 <= p.nights <= 7 for p in pairs)
    fridays = [d for d in days(10) if d.weekday() == 4]
    pairs = make_pairs(est_out, est_back, (6, 7), fridays)
    assert {p.out.day.weekday() for p in pairs} == {4}


def test_next_checks_goes_for_cheap_unverified_and_stops_when_nothing_can_win():
    out_known = {d: PricePoint(300, "stored") for d in days(10)}
    out_known[D0 + timedelta(3)] = PricePoint(200, "stored")
    back_known = {d: PricePoint(250, "live") for d in days(20)}
    pairs = make_pairs(
        estimate_days(days(10), out_known), estimate_days(days(20), back_known), (7, 7)
    )
    todo = next_checks(pairs, n=1)
    assert todo[0].direction == "out" and todo[0].day == D0 + timedelta(3)
    # verify it live at the same price: every other stored pair is far more expensive
    out_known[D0 + timedelta(3)] = PricePoint(200, "live")
    pairs = make_pairs(
        estimate_days(days(10), out_known), estimate_days(days(20), back_known), (7, 7)
    )
    assert next_checks(pairs) == []


def test_spread_sample_avoids_known_days():
    picks = spread_sample(days(30), [D0 + timedelta(15)], 3)
    assert picks and all(abs((p - (D0 + timedelta(15))).days) > 5 for p in picks)
    assert spread_sample(days(30), [], 0) == []


def test_month_hint_and_diverse_top():
    known_out = {d: PricePoint(100 if d.month == 7 else 60, "live") for d in days(62)}
    known_back = {d: PricePoint(100, "live") for d in days(80)}
    pairs = make_pairs(
        estimate_days(days(62), known_out), estimate_days(days(80), known_back), (7, 7)
    )
    months = best_per_month(pairs)
    assert [m.month for m in months] == ["2027-07", "2027-08"]
    hint = month_hint(months, "EUR")
    assert "2027-08 is the cheapest month: 20% cheaper than 2027-07" in hint
    assert "rough estimate" not in hint  # both months were checked live
    stored = {d: PricePoint(p.price, "stored") for d, p in known_out.items()}
    pairs = make_pairs(estimate_days(days(62), stored), estimate_days(days(80), known_back), (7, 7))
    assert "Not checked live for 2027-08 and 2027-07" in month_hint(best_per_month(pairs), "EUR")
    top = diverse_top(pairs, 3, min_gap_days=3)
    gaps = [abs((a.out.day - b.out.day).days) for a in top for b in top if a is not b]
    assert min(gaps) >= 3


def test_parse_window_and_nights():
    today = date(2026, 12, 14)
    assert parse_window("2027-07..2027-09", today) == (date(2027, 7, 1), date(2027, 9, 30))
    assert parse_window("2027-08", today) == (date(2027, 8, 1), date(2027, 8, 31))
    assert parse_window("next 2 weeks", today) == (date(2026, 12, 15), date(2026, 12, 28))
    assert parse_window(None, today) == (date(2026, 12, 28), date(2027, 6, 15))
    assert parse_window("2026-12", today)[0] == date(2026, 12, 15)  # past days cut off
    with pytest.raises(InputError):
        parse_window("2025-01", today)
    with pytest.raises(InputError):
        parse_window("2027-01..2028-06", today)
    assert parse_nights("6-8") == (6, 8) and parse_nights("7") == (7, 7)
    assert parse_nights(None) == (6, 8) and parse_nights("5 to 9") == (5, 9)
    with pytest.raises(InputError):
        parse_nights("8-6")
    assert months_between(date(2027, 11, 20), date(2028, 1, 5)) == ["2027-11", "2027-12", "2028-01"]


def test_holiday_warnings():
    assert any("Dormition" in n for _, n in holidays_near("GR", date(2027, 8, 15)))
    warn = trip_warnings("ATH", "BKK", date(2027, 8, 14), date(2027, 8, 21))
    assert warn and "GR" in warn[0]
    assert trip_warnings("ATH", "BKK", date(2027, 9, 8), date(2027, 9, 15)) == []
    assert holidays_near(None, date(2027, 1, 1)) == []
