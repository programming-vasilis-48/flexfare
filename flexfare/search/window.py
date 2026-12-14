"""Parse flexible date windows and night ranges given by people or AI assistants."""

from __future__ import annotations

import re
from datetime import date, timedelta

from flexfare.sources.base import month_days


class InputError(ValueError):
    """Bad user input; the message says how to write it."""


def _month_end(month: str) -> date:
    return month_days(month)[-1]


def _one(text: str, end: bool) -> date:
    text = text.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return date.fromisoformat(text)
    if re.fullmatch(r"\d{4}-\d{2}", text):
        return _month_end(text) if end else date.fromisoformat(text + "-01")
    raise InputError(f"Cannot read date {text!r}: use YYYY-MM-DD or YYYY-MM.")


def parse_window(text: str | None, today: date | None = None) -> tuple[date, date]:
    """Departure window.

    Accepts "2027-07-01..2027-09-30", "2027-07..2027-09", "2027-08", "next 6 months",
    "next 90 days" or nothing (= from 2 weeks ahead to 6 months ahead).
    Past days are cut off; the window starts tomorrow at the earliest.
    """
    today = today or date.today()
    earliest = today + timedelta(days=1)
    t = (text or "").strip().lower()
    if not t or t in {"anytime", "any", "flexible"}:
        start, end = today + timedelta(days=14), today + timedelta(days=183)
    elif m := re.fullmatch(r"next\s+(\d+)\s+(day|days|week|weeks|month|months)", t):
        n, unit = int(m.group(1)), m.group(2)
        days = n * {"d": 1, "w": 7, "m": 30}[unit[0]]
        start, end = earliest, today + timedelta(days=days)
    elif ".." in t:
        a, b = t.split("..", 1)
        start, end = _one(a, end=False), _one(b, end=True)
    else:
        start, end = _one(t, end=False), _one(t, end=True)
    start = max(start, earliest)
    if end < start:
        raise InputError(f"The window {text!r} is in the past or empty.")
    if (end - start).days > 366:
        raise InputError("The window is longer than a year; use a shorter one.")
    return start, end


def parse_nights(text: str | int | None, default: tuple[int, int] = (6, 8)) -> tuple[int, int]:
    """ "7" -> (7, 7); "6-8" -> (6, 8); None -> default."""
    if text is None or text == "":
        return default
    if isinstance(text, int):
        return text, text
    m = re.fullmatch(r"\s*(\d+)\s*(?:[-\u2013]|\.\.|to)?\s*(\d+)?\s*", str(text))
    if not m:
        raise InputError(f"Cannot read nights {text!r}: use 7 or 6-8.")
    lo = int(m.group(1))
    hi = int(m.group(2) or lo)
    if lo < 1 or hi < lo or hi > 60:
        raise InputError("Nights must be between 1 and 60, e.g. 6-8.")
    return lo, hi


def months_between(start: date, end: date) -> list[str]:
    months, d = [], date(start.year, start.month, 1)
    while d <= end:
        months.append(f"{d:%Y-%m}")
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return months


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]
