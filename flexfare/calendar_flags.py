"""Public-holiday warnings: prices often jump around holidays at either end of a trip."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

from flexfare.places import country_of

NEAR_DAYS = 2  # warn when travelling within this many days of a holiday


@lru_cache(maxsize=256)
def _holidays(country: str, year: int) -> dict[date, str]:
    try:
        import holidays
    except ImportError:
        return {}
    try:
        h = holidays.country_holidays(country, years=year, language="en_US")
    except (NotImplementedError, KeyError):
        return {}
    except Exception:
        try:
            h = holidays.country_holidays(country, years=year)
        except Exception:
            return {}
    return dict(h.items())


def holidays_near(country: str | None, day: date, near: int = NEAR_DAYS) -> list[tuple[date, str]]:
    if not country:
        return []
    found = []
    for k in range(-near, near + 1):
        d = day + timedelta(days=k)
        name = _holidays(country.upper(), d.year).get(d)
        if name:
            found.append((d, name))
    return found


def trip_warnings(origin: str, dest: str, out: date, back: date | None) -> list[str]:
    """Plain-language holiday warnings for a trip (origin and destination countries)."""
    warnings = []
    places = [(out, origin, "departure"), (out, dest, "arrival")]
    if back:
        places += [(back, dest, "return"), (back, origin, "return home")]
    seen = set()
    for day, code, label in places:
        country = country_of(code)
        for d, name in holidays_near(country, day):
            key = (country, d)
            if key in seen:
                continue
            seen.add(key)
            warnings.append(
                f"{label} {day:%d %b} is near {name} ({country}, {d:%d %b}): "
                "busy travel, prices often higher"
            )
    return warnings
