"""Export/import price history as gzipped JSON Lines (one line per query, with its
observations). Used to move history collected by GitHub Actions into a local DB."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

from flexfare.store.sqlite import Store

OBS_FIELDS = (
    "source",
    "origin",
    "dest",
    "depart_date",
    "return_date",
    "price",
    "currency",
    "carrier",
    "stops",
    "duration_min",
    "depart_time",
    "is_live",
    "fetched_at",
    "found_at",
    "booking_url",
)
Q_FIELDS = (
    "source",
    "kind",
    "query_key",
    "currency",
    "fetched_at",
    "ok",
    "n_results",
    "elapsed_s",
    "error",
)


def export_jsonl(store: Store, path: str | Path, since: str | None = None) -> int:
    """Write queries fetched at/after `since` (ISO time) to `path`. Returns lines written.
    Raw source JSON is left out to keep the files small."""
    where, args = ("WHERE fetched_at >= ?", (since,)) if since else ("", ())
    queries = store.conn.execute(
        f"SELECT id, {', '.join(Q_FIELDS)} FROM queries {where} ORDER BY id", args
    ).fetchall()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for q in queries:
            obs = store.conn.execute(
                f"SELECT {', '.join(OBS_FIELDS)} FROM observations WHERE query_id=?", (q["id"],)
            ).fetchall()
            line = {k: q[k] for k in Q_FIELDS}
            line["observations"] = [dict(o) for o in obs]
            f.write(json.dumps(line) + "\n")
    return len(queries)


def import_jsonl(store: Store, path: str | Path) -> tuple[int, int]:
    """Load an exported file. Skips queries already present. Returns (queries, skipped)."""
    added = skipped = 0
    with gzip.open(path, "rt", encoding="utf-8") as f, store.conn:
        for raw in f:
            if not raw.strip():
                continue
            q = json.loads(raw)
            exists = store.conn.execute(
                "SELECT 1 FROM queries WHERE source=? AND kind=? AND query_key=? AND currency=?"
                " AND fetched_at=?",
                (q["source"], q["kind"], q["query_key"], q["currency"], q["fetched_at"]),
            ).fetchone()
            if exists:
                skipped += 1
                continue
            cols, marks = ", ".join(Q_FIELDS), ", ".join("?" * len(Q_FIELDS))
            cur = store.conn.execute(
                f"INSERT INTO queries({cols}) VALUES ({marks})",
                tuple(q.get(k) for k in Q_FIELDS),
            )
            qid = cur.lastrowid
            store.conn.executemany(
                f"INSERT INTO observations({', '.join(OBS_FIELDS)}, query_id)"
                f" VALUES ({', '.join('?' * (len(OBS_FIELDS) + 1))})",
                [(*(o.get(k) for k in OBS_FIELDS), qid) for o in q["observations"]],
            )
            added += 1
    return added, skipped
