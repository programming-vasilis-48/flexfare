from datetime import date, timedelta

from conftest import make_offer

from flexfare.store.history import export_jsonl, import_jsonl
from flexfare.store.sqlite import Store, utcnow


def test_record_and_read_back(store):
    offers = [
        make_offer(date(2027, 7, 3), 431, carrier="GF", stops=1, raw={"a": 1}),
        make_offer(date(2027, 7, 3), 400),
    ]
    qid = store.record_query(
        source="fake", kind="one_way", query_key="k", currency="EUR", offers=offers
    )
    back = store.offers_for_query(qid)
    assert [o.price for o in back] == [400, 431]
    assert back[1].carrier == "GF" and back[1].raw == {"a": 1}
    assert store.count() == 2 and store.count("queries") == 1


def test_fresh_query_respects_window(store):
    old = utcnow() - timedelta(hours=30)
    store.record_query(
        source="s", kind="k", query_key="x", currency="EUR", offers=[], fetched_at=old
    )
    assert (
        store.fresh_query(
            source="s",
            kind="k",
            query_key="x",
            currency="EUR",
            since=utcnow() - timedelta(hours=24),
        )
        is None
    )
    assert (
        store.fresh_query(
            source="s",
            kind="k",
            query_key="x",
            currency="EUR",
            since=utcnow() - timedelta(hours=48),
        )
        is not None
    )


def test_failed_queries_are_not_fresh(store):
    store.record_query(source="s", kind="k", query_key="x", currency="EUR", offers=[], ok=False)
    assert (
        store.fresh_query(
            source="s", kind="k", query_key="x", currency="EUR", since=utcnow() - timedelta(hours=1)
        )
        is None
    )


def test_history_roundtrip(store, tmp_path):
    store.record_query(
        source="s",
        kind="one_way",
        query_key="x",
        currency="EUR",
        offers=[make_offer(date(2027, 8, 1), 300)],
    )
    path = tmp_path / "h.jsonl.gz"
    assert export_jsonl(store, path) == 1
    other = Store(":memory:")
    assert import_jsonl(other, path) == (1, 0)
    assert import_jsonl(other, path) == (0, 1)  # idempotent
    assert other.count() == 1
