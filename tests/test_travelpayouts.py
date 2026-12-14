from datetime import date

import httpx
import pytest
import respx
from conftest import load

from flexfare.sources.base import SourceError, SourceUnavailable
from flexfare.sources.travelpayouts import BASE_URL, TravelpayoutsSource


def make(marker=None):
    return TravelpayoutsSource("tok", "EUR", marker=marker, client=httpx.Client())


def test_missing_token_is_a_clear_error():
    with pytest.raises(SourceUnavailable, match="TRAVELPAYOUTS_TOKEN"):
        TravelpayoutsSource(None)


@respx.mock
def test_prices_for_dates_parses_and_sends_params():
    route = respx.get(f"{BASE_URL}/aviasales/v3/prices_for_dates").mock(
        return_value=httpx.Response(200, json=load("tp_prices_for_dates_ATH_BKK_2027-07.json"))
    )
    offers = make(marker="12345").prices_for_dates("ath", "bkk", "2027-07")
    req = route.calls.last.request
    assert req.headers["X-Access-Token"] == "tok"
    assert req.url.params["one_way"] == "true" and req.url.params["departure_at"] == "2027-07"
    assert len(offers) == 4  # the malformed row is skipped
    o = offers[0]
    assert (o.price, o.carrier, o.stops, o.depart_time) == (431, "GF", 1, "07:25")
    assert o.depart_date == date(2027, 7, 3) and o.currency == "EUR" and not o.is_live
    assert o.booking_url.startswith("https://www.aviasales.com/search/ATH0307BKK1?t=")
    assert o.booking_url.endswith("&marker=12345")


@respx.mock
def test_month_calendar_keeps_cheapest_per_day():
    respx.get(f"{BASE_URL}/aviasales/v3/prices_for_dates").mock(
        return_value=httpx.Response(200, json=load("tp_prices_for_dates_ATH_BKK_2027-07.json"))
    )
    cal = make().month_calendar("ATH", "BKK", "2027-07")
    assert {d.day: o.price for d, o in cal.items()} == {3: 431, 8: 468, 21: 512}


@respx.mock
def test_month_matrix_has_price_age_and_round_trips():
    respx.get(f"{BASE_URL}/v2/prices/month-matrix").mock(
        return_value=httpx.Response(200, json=load("tp_month_matrix_ATH_BKK_2027-07.json"))
    )
    offers = make().month_matrix("ATH", "BKK", "2027-07")
    assert len(offers) == 3
    assert offers[0].found_at is not None and offers[0].found_at.year == 2026
    assert offers[2].return_date == date(2027, 7, 22)
    assert offers[0].booking_url == "https://www.aviasales.com/search/ATH0307BKK1"


@respx.mock
def test_http_errors_become_plain_messages():
    url = f"{BASE_URL}/aviasales/v3/prices_for_dates"
    respx.get(url).mock(return_value=httpx.Response(401, text="Unauthorized"))
    with pytest.raises(SourceUnavailable, match="401"):
        make().prices_for_dates("ATH", "BKK", "2027-07")
    respx.get(url).mock(return_value=httpx.Response(200, json={"success": False, "error": "x"}))
    with pytest.raises(SourceError, match="x"):
        make().prices_for_dates("ATH", "BKK", "2027-07")


@respx.mock
def test_real_responses_parse():
    """Real replies saved 2026-12-14 (scripts/save_tp_fixtures.py ATH BKK 2027-01)."""
    respx.get(f"{BASE_URL}/aviasales/v3/prices_for_dates").mock(
        return_value=httpx.Response(200, json=load("tp_prices_for_dates_ATH_BKK_2027-01.json"))
    )
    respx.get(f"{BASE_URL}/v2/prices/month-matrix").mock(
        return_value=httpx.Response(200, json=load("tp_month_matrix_ATH_BKK_2027-01.json"))
    )
    v3 = make().prices_for_dates("ATH", "BKK", "2027-01")
    v2 = make().month_matrix("ATH", "BKK", "2027-01")
    assert len(v3) == 13 and len(v2) == 13
    assert min(o.price for o in v3) == min(o.price for o in v2) == 286
    assert all(o.depart_date.month == 1 and o.carrier and o.booking_url for o in v3)
    assert all(o.found_at is not None and o.return_date is None for o in v2)
