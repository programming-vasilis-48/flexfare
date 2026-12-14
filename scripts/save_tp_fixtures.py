"""Replace the hand-written Travelpayouts fixtures with real responses (needs TRAVELPAYOUTS_TOKEN).

uv run python scripts/save_tp_fixtures.py ATH BKK 2027-07
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

from flexfare.config import Settings
from flexfare.sources.travelpayouts import BASE_URL

FIX = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def main(origin: str = "ATH", dest: str = "BKK", month: str = "2027-07") -> None:
    token = Settings.load().travelpayouts_token
    if not token:
        sys.exit("TRAVELPAYOUTS_TOKEN is not set (.env)")
    h = {"X-Access-Token": token}
    calls = {
        f"tp_prices_for_dates_{origin}_{dest}_{month}.json": (
            "/aviasales/v3/prices_for_dates",
            {
                "origin": origin,
                "destination": dest,
                "departure_at": month,
                "one_way": "true",
                "currency": "eur",
                "sorting": "price",
                "unique": "false",
                "limit": 30,
            },
        ),
        f"tp_month_matrix_{origin}_{dest}_{month}.json": (
            "/v2/prices/month-matrix",
            {
                "origin": origin,
                "destination": dest,
                "month": f"{month}-01",
                "currency": "eur",
                "show_to_affiliates": "true",
                "one_way": "true",
            },
        ),
    }
    for name, (path, params) in calls.items():
        r = httpx.get(BASE_URL + path, params=params, headers=h, timeout=30)
        r.raise_for_status()
        (FIX / name).write_text(json.dumps(r.json(), indent=1), encoding="utf-8")
        print(f"saved {name} ({len(r.json().get('data') or [])} rows)")
    print("Now run pytest: tests pin a few values from the old fixture and may need updating.")


if __name__ == "__main__":
    main(*sys.argv[1:])
