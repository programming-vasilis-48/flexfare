"""SQLite store: every fetched price is kept (cache + price history).

Tables
- observations: one row per priced offer (schema from PLAN.md section 3).
- queries: one row per request made to a source, including ones that returned
  nothing. The cache needs this: "we asked 3 hours ago and there was no price"
  is also a fresh answer.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import UTC, date, datetime
from pathlib import Path

from flexfare.models import Offer

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    origin TEXT NOT NULL,
    dest TEXT NOT NULL,
    depart_date TEXT NOT NULL,
    return_date TEXT,
    price REAL NOT NULL,
    currency TEXT NOT NULL,
    carrier TEXT,
    stops INTEGER,
    duration_min INTEGER,
    depart_time TEXT,
    is_live INTEGER NOT NULL,
    fetched_at TEXT NOT NULL,
    found_at TEXT,
    booking_url TEXT,
    query_id INTEGER REFERENCES queries(id),
    raw_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_obs_route
    ON observations(origin, dest, depart_date, return_date, source);
CREATE INDEX IF NOT EXISTS ix_obs_query ON observations(query_id);

CREATE TABLE IF NOT EXISTS queries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    kind TEXT NOT NULL,          -- one_way | round_trip | month_calendar
    query_key TEXT NOT NULL,     -- e.g. "ATH-BKK-2027-07-15" or "ATH-BKK-2027-07"
    currency TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    ok INTEGER NOT NULL,         -- 0 when the request failed
    n_results INTEGER NOT NULL,
    elapsed_s REAL,
    error TEXT
);
CREATE INDEX IF NOT EXISTS ix_q_key ON queries(source, kind, query_key, currency, fetched_at);
"""


def utcnow() -> datetime:
    return datetime.now(UTC)


def _iso(d: date | datetime | None) -> str | None:
    return d.isoformat() if d is not None else None


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # --- writing -----------------------------------------------------------
    def record_query(
        self,
        *,
        source: str,
        kind: str,
        query_key: str,
        currency: str,
        offers: Iterable[Offer],
        ok: bool = True,
        elapsed_s: float | None = None,
        error: str | None = None,
        fetched_at: datetime | None = None,
    ) -> int:
        offers = list(offers)
        fetched = fetched_at or utcnow()
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO queries(source, kind, query_key, currency, fetched_at, ok,"
                " n_results, elapsed_s, error) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    source,
                    kind,
                    query_key,
                    currency,
                    fetched.isoformat(),
                    int(ok),
                    len(offers),
                    elapsed_s,
                    error,
                ),
            )
            qid = cur.lastrowid
            self.conn.executemany(
                "INSERT INTO observations(source, origin, dest, depart_date, return_date, price,"
                " currency, carrier, stops, duration_min, depart_time, is_live, fetched_at,"
                " found_at, booking_url, query_id, raw_json)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        o.source,
                        o.origin,
                        o.dest,
                        _iso(o.depart_date),
                        _iso(o.return_date),
                        o.price,
                        o.currency,
                        o.carrier,
                        o.stops,
                        o.duration_min,
                        o.depart_time,
                        int(o.is_live),
                        _iso(o.fetched_at),
                        _iso(o.found_at),
                        o.booking_url,
                        qid,
                        json.dumps(o.raw, default=str) if o.raw is not None else None,
                    )
                    for o in offers
                ],
            )
        return int(qid)

    # --- reading -----------------------------------------------------------
    def fresh_query(
        self, *, source: str, kind: str, query_key: str, currency: str, since: datetime
    ) -> int | None:
        """Id of the newest successful matching query fetched at/after `since`, if any."""
        row = self.conn.execute(
            "SELECT id FROM queries WHERE source=? AND kind=? AND query_key=? AND currency=?"
            " AND ok=1 AND fetched_at >= ? ORDER BY fetched_at DESC LIMIT 1",
            (source, kind, query_key, currency, since.isoformat()),
        ).fetchone()
        return int(row["id"]) if row else None

    def offers_for_query(self, query_id: int) -> list[Offer]:
        rows = self.conn.execute(
            "SELECT * FROM observations WHERE query_id=? ORDER BY price", (query_id,)
        ).fetchall()
        return [_row_to_offer(r) for r in rows]

    def latest_one_way(
        self, *, source: str, origin: str, dest: str, currency: str, since: datetime
    ) -> dict[date, tuple[float, datetime]]:
        """Newest one-way answer per departure day for a route from `source`, fetched at or
        after `since`: {day: (cheapest price, fetched_at)}; price is inf when that search
        found no flights. Used to reuse older live checks as (less certain) history."""
        rows = self.conn.execute(
            "SELECT q.query_key, q.fetched_at, q.n_results, MIN(o.price) AS price"
            " FROM queries q LEFT JOIN observations o ON o.query_id = q.id"
            " WHERE q.source=? AND q.kind='one_way' AND q.ok=1 AND q.currency=?"
            " AND q.query_key LIKE ? AND q.fetched_at >= ?"
            " GROUP BY q.id ORDER BY q.fetched_at",
            (source, currency, f"{origin}-{dest}-%", since.isoformat()),
        ).fetchall()
        out: dict[date, tuple[float, datetime]] = {}
        prefix = len(f"{origin}-{dest}-")
        for r in rows:
            day = date.fromisoformat(r["query_key"][prefix:])
            price = float(r["price"]) if r["price"] is not None else float("inf")
            out[day] = (price, datetime.fromisoformat(r["fetched_at"]))  # newest wins
        return out

    def count(self, table: str = "observations") -> int:
        if table not in {"observations", "queries"}:
            raise ValueError(table)
        return int(self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _row_to_offer(r: sqlite3.Row) -> Offer:
    return Offer(
        source=r["source"],
        origin=r["origin"],
        dest=r["dest"],
        depart_date=date.fromisoformat(r["depart_date"]),
        return_date=date.fromisoformat(r["return_date"]) if r["return_date"] else None,
        price=r["price"],
        currency=r["currency"],
        carrier=r["carrier"],
        stops=r["stops"],
        duration_min=r["duration_min"],
        depart_time=r["depart_time"],
        is_live=bool(r["is_live"]),
        fetched_at=datetime.fromisoformat(r["fetched_at"]),
        found_at=datetime.fromisoformat(r["found_at"]) if r["found_at"] else None,
        booking_url=r["booking_url"],
        raw=json.loads(r["raw_json"]) if r["raw_json"] else None,
    )
