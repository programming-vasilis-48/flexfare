"""Offline place lookup: "Tokyo" -> TYO (city) with airports HND, NRT.

Data: flexfare/data/airports.csv, built from Travelpayouts' public data files
by scripts/build_airports.py.
"""

from __future__ import annotations

import csv
import unicodedata
from functools import lru_cache
from importlib import resources

from flexfare.models import Place


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).casefold().strip()


@lru_cache(maxsize=1)
def _rows() -> tuple[dict[str, str], ...]:
    path = resources.files("flexfare.data").joinpath("airports.csv")
    with path.open(encoding="utf-8", newline="") as f:
        return tuple(csv.DictReader(f))


def _to_place(r: dict[str, str]) -> Place:
    return Place(
        kind=r["kind"],
        code=r["code"],
        name=r["name"],
        city_code=r["city_code"],
        city_name=r["city_name"],
        country_code=r["country_code"],
        country_name=r["country_name"],
        airports=r["airports"].split() if r["airports"] else [],
    )


def lookup_place(text: str, limit: int = 8) -> list[Place]:
    """Find cities and airports matching a name or IATA code, best matches first."""
    q = _norm(text)
    if not q:
        return []
    scored: list[tuple[int, int, str, dict[str, str]]] = []
    for r in _rows():
        city, name, code = _norm(r["city_name"]), _norm(r["name"]), r["code"].casefold()
        is_city = r["kind"] == "city"
        if q == code:
            score = 100 if is_city else 95
        elif q == city:
            score = 90 if is_city else 70
        elif city.startswith(q):
            score = 60 if is_city else 45
        elif q in name or (len(q) >= 4 and q in city):
            score = 40 if is_city else 35
        else:
            continue
        n_airports = len(r["airports"].split())
        scored.append((-score, -n_airports, r["code"], r))
    scored.sort(key=lambda t: t[:3])
    return [_to_place(r) for *_, r in scored[:limit]]


def airports_for(code: str) -> list[str]:
    """Airports of a city/metro code (TYO -> [HND, NRT]); an airport code returns itself."""
    code = code.upper()
    for r in _rows():
        if r["kind"] == "city" and r["code"] == code and r["airports"]:
            return r["airports"].split()
    return [code]


def city_of(code: str) -> str:
    """City code of an airport (HND -> TYO). Unknown codes are returned unchanged."""
    code = code.upper()
    for r in _rows():
        if r["kind"] == "airport" and r["code"] == code:
            return r["city_code"]
    return code


@lru_cache(maxsize=4096)
def place_info(code: str) -> dict[str, str] | None:
    """The airports.csv row for a city or airport code (cities first), or None."""
    code = code.upper()
    airport = None
    for r in _rows():
        if r["code"] == code:
            if r["kind"] == "city":
                return r
            airport = airport or r
    return airport


def country_of(code: str) -> str | None:
    """ISO country code of a city or airport code (BKK -> TH)."""
    r = place_info(code)
    return r["country_code"] if r else None


def city_name(code: str) -> str:
    r = place_info(code)
    return r["city_name"] if r else code.upper()
