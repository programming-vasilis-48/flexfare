from datetime import date

from flexfare.search.dates import FindDatesResult, TripOption
from flexfare.watch import add_watch, list_watches, remove_watch, run_watches


def result(price):
    opt = TripOption(
        rank=1,
        depart_date=date(2027, 3, 5),
        return_date=date(2027, 3, 12),
        nights=7,
        total_price=price,
        currency="EUR",
        ticket="round trip",
        verified=True,
        legs=[],
        links={"google_flights": "https://g"},
    )
    return FindDatesResult(
        origin="ATH",
        dest="BKK",
        window=(date(2027, 3, 1), date(2027, 5, 31)),
        nights=(6, 8),
        currency="EUR",
        options=[opt],
        months=[],
    )


def test_watch_lifecycle_and_alerts(store):
    w = add_watch(store, "ath", "bkk", "2027-03..2027-05", "6-8", target_price=450)
    assert w.origin == "ATH" and list_watches(store)[0].id == w.id

    prices = iter([520, 480, 440])
    alerts = run_watches(store, lambda _w: result(next(prices)))
    assert alerts == []  # first price only sets the baseline
    assert list_watches(store)[0].best_price == 520

    alerts = run_watches(store, lambda _w: result(next(prices)))
    assert [a.kind for a in alerts] == ["new low"]

    alerts = run_watches(store, lambda _w: result(next(prices)))
    assert [a.kind for a in alerts] == ["under target"] and "440" in alerts[0].message
    got = list_watches(store)[0]
    assert got.best_price == 440 and got.best_depart == "2027-03-05" and got.best_verified

    assert remove_watch(store, w.id) and list_watches(store) == []
    assert not remove_watch(store, w.id)


def test_one_failing_watch_does_not_stop_others(store):
    add_watch(store, "ATH", "BKK")
    add_watch(store, "ATH", "HAN")

    def search(w):
        if w.dest == "BKK":
            raise RuntimeError("boom")
        return result(300)

    run_watches(store, search)
    by_dest = {w.dest: w for w in list_watches(store)}
    assert by_dest["HAN"].last_price == 300 and by_dest["BKK"].last_price is None
