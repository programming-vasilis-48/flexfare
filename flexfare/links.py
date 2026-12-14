"""Booking links. FlexFare never books: every result points to these sites."""

from __future__ import annotations

from datetime import date
from urllib.parse import quote, urlencode


def google_flights(
    origin: str, dest: str, depart: date, back: date | None = None, currency: str = "EUR"
) -> str:
    q = f"Flights from {origin} to {dest} on {depart.isoformat()}"
    q += f" through {back.isoformat()}" if back else " one way"
    return f"https://www.google.com/travel/flights?q={quote(q)}&curr={currency.upper()}&hl=en"


def skyscanner(
    origin: str, dest: str, depart: date, back: date | None = None, currency: str = "EUR"
) -> str:
    path = f"{origin.lower()}/{dest.lower()}/{depart:%y%m%d}/"
    if back:
        path += f"{back:%y%m%d}/"
    return f"https://www.skyscanner.net/transport/flights/{path}?adultsv2=1&currency={currency}"


def aviasales(
    origin: str, dest: str, depart: date, back: date | None = None, marker: str | None = None
) -> str:
    """Aviasales search link, e.g. /search/ATH1507BKK22071 (1 = one adult)."""
    code = f"{origin.upper()}{depart:%d%m}{dest.upper()}{f'{back:%d%m}' if back else ''}1"
    url = f"https://www.aviasales.com/search/{code}"
    return f"{url}?{urlencode({'marker': marker})}" if marker else url


def all_links(
    origin: str,
    dest: str,
    depart: date,
    back: date | None = None,
    currency: str = "EUR",
    marker: str | None = None,
) -> dict[str, str]:
    return {
        "google_flights": google_flights(origin, dest, depart, back, currency),
        "skyscanner": skyscanner(origin, dest, depart, back, currency),
        "aviasales": aviasales(origin, dest, depart, back, marker),
    }
