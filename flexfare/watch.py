"""Price watches: "tell me when ATH -> BKK, 6-8 nights in spring, drops under EUR 450".

Watches live in the local SQLite store. `flexfare watch run` (daily, after collect) re-runs
each watch with a small live budget and reports new lows and prices under the target.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from flexfare.store.sqlite import Store

SCHEMA = """
CREATE TABLE IF NOT EXISTS watches (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    origin TEXT NOT NULL,
    dest TEXT NOT NULL,
    window TEXT NOT NULL DEFAULT '',
    nights TEXT NOT NULL DEFAULT '',
    target_price REAL,
    best_price REAL,
    best_depart TEXT,
    best_return TEXT,
    best_verified INTEGER,
    best_link TEXT,
    last_price REAL,
    last_checked TEXT,
    active INTEGER NOT NULL DEFAULT 1
);
"""


class Watch(BaseModel):
    id: int
    origin: str
    dest: str
    window: str = Field(description="As given, e.g. '2027-03..2027-05' or 'next 3 months'")
    nights: str
    target_price: float | None = None
    best_price: float | None = Field(default=None, description="Lowest price seen so far")
    best_depart: str | None = None
    best_return: str | None = None
    best_verified: bool | None = None
    best_link: str | None = None
    last_price: float | None = Field(default=None, description="Cheapest at the last check")
    last_checked: str | None = None
    created_at: str


class WatchAlert(BaseModel):
    watch_id: int
    kind: str = Field(description="'under target' or 'new low'")
    message: str


def _db(store: Store):
    store.conn.executescript(SCHEMA)
    return store.conn


def _row(r) -> Watch:
    d = dict(r)
    d["best_verified"] = None if d["best_verified"] is None else bool(d["best_verified"])
    d.pop("active", None)
    return Watch(**d)


def add_watch(
    store: Store,
    origin: str,
    dest: str,
    window: str = "",
    nights: str = "",
    target_price: float | None = None,
) -> Watch:
    conn = _db(store)
    with conn:
        cur = conn.execute(
            "INSERT INTO watches(created_at, origin, dest, window, nights, target_price)"
            " VALUES (?,?,?,?,?,?)",
            (
                datetime.now(UTC).isoformat(),
                origin.upper(),
                dest.upper(),
                window,
                nights,
                target_price,
            ),
        )
    return get_watch(store, int(cur.lastrowid))


def get_watch(store: Store, watch_id: int) -> Watch:
    r = _db(store).execute("SELECT * FROM watches WHERE id=?", (watch_id,)).fetchone()
    if r is None:
        raise KeyError(f"No watch with id {watch_id}.")
    return _row(r)


def list_watches(store: Store) -> list[Watch]:
    rows = _db(store).execute("SELECT * FROM watches WHERE active=1 ORDER BY id").fetchall()
    return [_row(r) for r in rows]


def remove_watch(store: Store, watch_id: int) -> bool:
    conn = _db(store)
    with conn:
        cur = conn.execute("UPDATE watches SET active=0 WHERE id=? AND active=1", (watch_id,))
    return cur.rowcount > 0


def record_result(
    store: Store,
    w: Watch,
    price: float | None,
    depart: str | None,
    ret: str | None,
    verified: bool,
    link: str | None,
    currency: str,
) -> list[WatchAlert]:
    """Save a check result and return the alerts it triggers."""
    alerts = []
    now = datetime.now(UTC).isoformat()
    route = f"{w.origin}->{w.dest} {depart}..{ret}"
    if price is not None:
        if w.target_price is not None and price <= w.target_price:
            alerts.append(
                WatchAlert(
                    watch_id=w.id,
                    kind="under target",
                    message=f"{route}: {currency} {price:.0f} is at or under your target "
                    f"{w.target_price:.0f}{'' if verified else ' (not checked live yet)'}.",
                )
            )
        elif w.best_price is not None and price < w.best_price * 0.97:
            alerts.append(
                WatchAlert(
                    watch_id=w.id,
                    kind="new low",
                    message=f"{route}: {currency} {price:.0f}, down from the previous low "
                    f"{w.best_price:.0f}.",
                )
            )
    new_best = price is not None and (w.best_price is None or price < w.best_price)
    conn = _db(store)
    with conn:
        conn.execute(
            "UPDATE watches SET last_price=?, last_checked=? WHERE id=?", (price, now, w.id)
        )
        if new_best:
            conn.execute(
                "UPDATE watches SET best_price=?, best_depart=?, best_return=?,"
                " best_verified=?, best_link=? WHERE id=?",
                (price, depart, ret, int(verified), link, w.id),
            )
    return alerts


def run_watches(
    store: Store,
    search: Callable[[Watch], object],
    currency: str = "EUR",
    log: Callable[[str], None] | None = None,
) -> list[WatchAlert]:
    """Re-check every active watch. `search(watch)` returns a FindDatesResult."""
    log = log or (lambda _m: None)
    alerts: list[WatchAlert] = []
    for w in list_watches(store):
        try:
            res = search(w)
        except Exception as e:  # one bad watch must not stop the others
            log(f"watch {w.id} {w.origin}-{w.dest}: failed ({e})")
            continue
        best = res.options[0] if res.options else None
        a = record_result(
            store,
            w,
            best.total_price if best else None,
            best.depart_date.isoformat() if best else None,
            best.return_date.isoformat() if best else None,
            bool(best and best.verified),
            best.links.get("google_flights") if best else None,
            currency,
        )
        log(
            f"watch {w.id} {w.origin}-{w.dest}: "
            + (f"{currency} {best.total_price:.0f}" if best else "no prices")
        )
        alerts += a
    return alerts
