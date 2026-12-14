"""High-level library API used by the CLI and the MCP server.

    from flexfare.api import find_dates, explore, check_trip
    find_dates("Athens", "Bangkok", window="2027-07..2027-09", nights="6-8")

Places may be IATA codes or names ("Bangkok" -> BKK). Windows accept
"2027-07..2027-09", "2027-08", "next 6 months" or nothing (2 weeks to 6 months ahead).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from flexfare.config import Settings
from flexfare.places import lookup_place, place_info
from flexfare.search.check import CheckResult, LegRequest
from flexfare.search.check import check_trip as _check_trip
from flexfare.search.dates import FindDatesResult
from flexfare.search.dates import find_dates as _find_dates
from flexfare.search.explore import ExploreResult
from flexfare.search.explore import explore as _explore
from flexfare.search.window import InputError, parse_nights, parse_window

MAX_LIVE_CHECKS = 60  # hard cap per call: keep live traffic personal-scale

__all__ = ["InputError", "check_trip", "explore", "find_dates", "resolve_place", "watches"]


def resolve_place(text: str) -> str:
    """IATA code for a code or a place name. Raises InputError with suggestions."""
    t = text.strip()
    if len(t) == 3 and t.isalpha() and place_info(t):
        return t.upper()
    matches = lookup_place(t, limit=3)
    if not matches:
        raise InputError(f"Unknown place {text!r}. Use a city name or a 3-letter IATA code.")
    return matches[0].code


def _parse_weekdays(text: str | list[int] | None) -> set[int] | None:
    if not text:
        return None
    if isinstance(text, list):
        return {int(x) % 7 for x in text}
    names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    out = set()
    for part in str(text).lower().replace(" ", "").split(","):
        if part[:3] in names:
            out.add(names.index(part[:3]))
        elif part.isdigit():
            out.add(int(part) % 7)
        else:
            raise InputError(f"Cannot read weekday {part!r}: use e.g. 'fri,sat' or 'tue'.")
    return out


def _sources(settings: Settings, live_needed: bool = True):
    from flexfare.runtime import live_source, open_store, stored_source

    store = open_store(settings)
    stored, stored_err = stored_source(settings, store)
    live, live_err = live_source(settings, store) if live_needed else (None, None)
    notes = [e for e in (stored_err, live_err) if e]
    return store, stored, live, notes


def find_dates(
    origin: str,
    dest: str,
    window: str | None = None,
    nights: str | int | None = None,
    *,
    max_live_checks: int = 24,
    top: int = 5,
    depart_weekdays: str | list[int] | None = None,
    settings: Settings | None = None,
    today: date | None = None,
    log: Callable[[str], None] | None = None,
) -> FindDatesResult:
    settings = settings or Settings.load()
    o, d = resolve_place(origin), resolve_place(dest)
    if o == d:
        raise InputError("Origin and destination are the same place.")
    win = parse_window(window, today)
    n = parse_nights(nights)
    budget = max(0, min(int(max_live_checks), MAX_LIVE_CHECKS))
    store, stored, live, notes = _sources(settings, live_needed=budget > 0)
    try:
        res = _find_dates(
            o,
            d,
            window=win,
            nights=n,
            stored=stored,
            live=live,
            store=store,
            max_live_checks=budget,
            top=max(1, min(top, 10)),
            depart_weekdays=_parse_weekdays(depart_weekdays),
            currency=settings.currency,
            marker=None,  # no affiliate code on flight links (hotels only)
            log=log,
        )
    finally:
        store.close()
    res.notes = notes + res.notes
    return res


def explore(
    origin: str,
    window: str | None = None,
    nights: str | int | None = None,
    *,
    max_price: float | None = None,
    countries: list[str] | None = None,
    exclude_countries: list[str] | None = None,
    one_way: bool = False,
    limit: int = 15,
    verify_top: int = 0,
    settings: Settings | None = None,
    today: date | None = None,
    log: Callable[[str], None] | None = None,
) -> ExploreResult:
    settings = settings or Settings.load()
    o = resolve_place(origin)
    win = parse_window(window, today)
    n = parse_nights(nights) if nights not in (None, "") else None
    store, stored, live, notes = _sources(settings, live_needed=verify_top > 0)
    try:
        res = _explore(
            o,
            window=win,
            stored=stored,
            live=live,
            nights=n,
            max_price=max_price,
            countries=set(countries) if countries else None,
            exclude_countries=set(exclude_countries) if exclude_countries else None,
            one_way=one_way,
            limit=max(1, min(limit, 50)),
            verify_top=max(0, min(verify_top, 10)),
            currency=settings.currency,
            marker=None,  # no affiliate code on flight links (hotels only)
            log=log,
        )
    finally:
        store.close()
    res.notes = notes + res.notes
    return res


def check_trip(
    legs: list[dict] | list[LegRequest], *, settings: Settings | None = None
) -> CheckResult:
    settings = settings or Settings.load()
    reqs = []
    for leg in legs:
        r = leg if isinstance(leg, LegRequest) else LegRequest(**leg)
        reqs.append(
            r.model_copy(update={"origin": resolve_place(r.origin), "dest": resolve_place(r.dest)})
        )
    store, _stored, live, notes = _sources(settings)
    try:
        res = _check_trip(reqs, live=live, currency=settings.currency, marker=None)
    finally:
        store.close()
    res.notes = notes + res.notes
    return res


def watches(
    action: str = "list",
    *,
    origin: str | None = None,
    dest: str | None = None,
    window: str | None = None,
    nights: str | None = None,
    target_price: float | None = None,
    watch_id: int | None = None,
    live_checks: int = 0,
    settings: Settings | None = None,
    log: Callable[[str], None] | None = None,
) -> dict:
    """Manage price watches: action = add | list | remove | run."""
    from flexfare import watch as w
    from flexfare.runtime import open_store

    settings = settings or Settings.load()
    store = open_store(settings)
    try:
        if action == "add":
            if not origin or not dest:
                raise InputError("To add a watch give origin and dest.")
            o, d = resolve_place(origin), resolve_place(dest)
            parse_window(window or None)  # validate now, store the text (rolling windows)
            if nights:
                parse_nights(nights)
            added = w.add_watch(store, o, d, window or "", nights or "", target_price)
            return {
                "added": added.model_dump(),
                "watches": [x.model_dump() for x in w.list_watches(store)],
            }
        if action == "remove":
            if watch_id is None:
                raise InputError("To remove a watch give watch_id (see action='list').")
            if not w.remove_watch(store, watch_id):
                raise InputError(f"No active watch with id {watch_id}.")
            return {"removed": watch_id, "watches": [x.model_dump() for x in w.list_watches(store)]}
        if action == "run":

            def search(x):
                return find_dates(
                    x.origin,
                    x.dest,
                    x.window or None,
                    x.nights or None,
                    max_live_checks=live_checks,
                    top=1,
                    settings=settings,
                )

            alerts = w.run_watches(store, search, settings.currency, log)
            return {
                "alerts": [a.model_dump() for a in alerts],
                "watches": [x.model_dump() for x in w.list_watches(store)],
            }
        if action == "list":
            return {"watches": [x.model_dump() for x in w.list_watches(store)]}
        raise InputError("action must be add, list, remove or run.")
    finally:
        store.close()
