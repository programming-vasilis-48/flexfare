import json
import socket
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from flexfare.models import Offer
from flexfare.store.sqlite import Store

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Unit tests never touch the network."""

    real_connect = socket.socket.connect

    def guard(sock, address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else address
        if host in ("127.0.0.1", "::1", "localhost"):  # asyncio's internal socketpair on Windows
            return real_connect(sock, address, *args, **kwargs)
        raise RuntimeError(f"network access in tests is not allowed ({address})")

    def no_create(*args, **kwargs):
        raise RuntimeError("network access in tests is not allowed")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", no_create)


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def make_offer(day: date, price: float, source: str = "fake", live: bool = False, **kw) -> Offer:
    now = datetime.now(UTC)
    return Offer(
        source=source,
        origin=kw.pop("origin", "ATH"),
        dest=kw.pop("dest", "BKK"),
        depart_date=day,
        price=price,
        currency="EUR",
        is_live=live,
        fetched_at=now,
        **kw,
    )


class FakeSource:
    """In-memory PriceSource. `prices` maps date -> price."""

    def __init__(self, name="fake", is_live=False, prices=None, fail_on=()):
        self.name, self.is_live, self.currency = name, is_live, "EUR"
        self.prices = prices or {}
        self.fail_on = set(fail_on)
        self.calls = []

    def one_way(self, origin, dest, depart):
        from flexfare.sources.base import SourceError

        self.calls.append(("one_way", origin, dest, depart))
        if depart in self.fail_on:
            raise SourceError("boom")
        p = self.prices.get(depart)
        return [] if p is None else [make_offer(depart, p, self.name, self.is_live)]

    def round_trip(self, origin, dest, depart, back):
        return []

    def prices_for_dates(self, origin, dest, month):
        self.calls.append(("month", origin, dest, month))
        return [
            make_offer(d, p, self.name)
            for d, p in self.prices.items()
            if d.strftime("%Y-%m") == month
        ]

    def month_matrix(self, origin, dest, month):
        self.calls.append(("matrix", origin, dest, month))
        return self.prices_for_dates(origin, dest, month)[:1]

    def month_calendar(self, origin, dest, month):
        from flexfare.sources.base import cheapest_per_day

        return cheapest_per_day(self.prices_for_dates(origin, dest, month))
