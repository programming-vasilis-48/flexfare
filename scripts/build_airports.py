"""Build flexfare/data/airports.csv from Travelpayouts' public data files (no token needed).

    python scripts/build_airports.py

Keeps flightable airports and cities that have one. Cities carry their metro
code (TYO, LON, ...) and the list of their airports.
"""

from __future__ import annotations

import csv
import json
import urllib.request
from collections import defaultdict
from pathlib import Path

BASE = "https://api.travelpayouts.com/data/en/"
OUT = Path(__file__).resolve().parents[1] / "flexfare" / "data" / "airports.csv"


def fetch(name: str) -> list[dict]:
    with urllib.request.urlopen(BASE + name, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> None:
    airports = [
        a for a in fetch("airports.json") if a.get("iata_type") == "airport" and a.get("flightable")
    ]
    cities = {c["code"]: c for c in fetch("cities.json")}
    countries = {c["code"]: c["name"] for c in fetch("countries.json")}

    by_city: dict[str, list[str]] = defaultdict(list)
    for a in airports:
        by_city[a["city_code"]].append(a["code"])

    rows = []
    for code, codes in sorted(by_city.items()):
        c = cities.get(code)
        if not c:
            continue
        rows.append(
            {
                "kind": "city",
                "code": code,
                "name": c["name"] or code,
                "city_code": code,
                "city_name": c["name"] or code,
                "country_code": c["country_code"],
                "country_name": countries.get(c["country_code"], ""),
                "lat": (c.get("coordinates") or {}).get("lat"),
                "lon": (c.get("coordinates") or {}).get("lon"),
                "airports": " ".join(sorted(codes)),
            }
        )
    for a in sorted(airports, key=lambda a: a["code"]):
        city = cities.get(a["city_code"], {})
        rows.append(
            {
                "kind": "airport",
                "code": a["code"],
                "name": a["name"] or a["code"],
                "city_code": a["city_code"],
                "city_name": city.get("name") or a["city_code"],
                "country_code": a["country_code"],
                "country_name": countries.get(a["country_code"], ""),
                "lat": (a.get("coordinates") or {}).get("lat"),
                "lon": (a.get("coordinates") or {}).get("lon"),
                "airports": "",
            }
        )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {OUT}")


if __name__ == "__main__":
    main()
