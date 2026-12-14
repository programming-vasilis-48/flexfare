"""MCP server (thin wrapper over the library). Run with `flexfare-mcp` (stdio).

    claude mcp add flexfare -- uvx flexfare-mcp

Tools: lookup_place, find_dates, explore_destinations, check_trip, manage_watches.
Each does a whole search inside one call with a live-lookup budget.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from flexfare import __version__, api
from flexfare.places import lookup_place as _lookup_place
from flexfare.search.check import CheckResult, LegRequest
from flexfare.search.dates import FindDatesResult
from flexfare.search.explore import ExploreResult

INSTRUCTIONS = (
    "FlexFare finds cheap flights for people with flexible plans. It never books; results "
    "carry booking links (Google Flights, Skyscanner, Aviasales). "
    "Flexible destination ('somewhere cheap'): explore_destinations. "
    "Known destination, flexible dates: find_dates (one call does the whole date search). "
    "Specific flights: check_trip. Wants to wait for a deal: manage_watches. "
    "Places can be names or IATA codes. "
    "Always tell the user whether prices were checked live or are stored/estimated, "
    "and never claim a price is the cheapest on the market."
)

server = MCPServer(name="flexfare", version=__version__, instructions=INSTRUCTIONS)


class PlaceResult(BaseModel):
    kind: str
    code: str
    name: str
    city_code: str
    country: str
    airports: list[str]


class LookupPlaceResult(BaseModel):
    query: str
    matches: list[PlaceResult]
    hint: str | None = None


@server.tool(
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False, idempotentHint=True)
)
def lookup_place(text: str, limit: int = 5) -> LookupPlaceResult:
    """Find IATA codes for a city or airport name, e.g. "Tokyo" -> city TYO with airports
    HND and NRT. A city code searches all of its airports. Works offline.

    Args:
        text: City name, airport name or IATA code (e.g. "Tokyo", "Heathrow", "BKK").
        limit: Maximum number of matches (1-20).
    """
    limit = max(1, min(limit, 20))
    matches = [
        PlaceResult(
            kind=p.kind,
            code=p.code,
            name=p.name,
            city_code=p.city_code,
            country=f"{p.country_name} ({p.country_code})",
            airports=p.airports if p.kind == "city" else [p.code],
        )
        for p in _lookup_place(text, limit)
    ]
    hint = None
    if not matches:
        hint = (
            f"No city or airport matches {text!r}. Try the English city name or a 3-letter "
            "IATA code. Countries and regions are not supported: name a city."
        )
    return LookupPlaceResult(query=text, matches=matches, hint=hint)


@contextmanager
def _plain_errors() -> Iterator[None]:
    """Input mistakes reach the AI as a readable message it can act on."""
    try:
        yield
    except api.InputError as e:
        raise ToolError(str(e)) from e


_READ_ONLY_WEB = ToolAnnotations(readOnlyHint=True, openWorldHint=True, idempotentHint=False)


@server.tool(annotations=_READ_ONLY_WEB)
def find_dates(
    origin: str,
    dest: str,
    window: str = "",
    nights: str = "6-8",
    max_live_checks: int = 24,
    top: int = 5,
    depart_weekdays: str = "",
) -> FindDatesResult:
    """Cheapest dates for a return trip to one destination when the dates are flexible.

    Screens stored prices for every day of the window, then checks the most promising
    dates live on Google Flights (each live check takes ~3 s, so 24 checks is about a
    minute). Returns the top trips with total price, per-flight prices and whether each
    was checked live, a month comparison ("September is 30% cheaper than August"),
    holiday warnings and booking links.

    Args:
        origin: Departure city or airport, name or IATA code ("Athens", "ATH").
        dest: Destination city or airport ("Bangkok", "BKK", "TYO" for all Tokyo airports).
        window: Departure dates to consider: "2027-07..2027-09", "2027-08",
            "2027-07-01..2027-07-20", "next 3 months". Empty = 2 weeks to 6 months ahead.
        nights: Trip length in nights: "7" or a range "6-8".
        max_live_checks: Live lookups to spend (0-60). 0 = stored prices only (instant).
        top: Number of trips to return (1-10).
        depart_weekdays: Only depart on these days, e.g. "fri,sat". Empty = any day.
    """
    with _plain_errors():
        return api.find_dates(
            origin,
            dest,
            window or None,
            nights or None,
            max_live_checks=max_live_checks,
            top=top,
            depart_weekdays=depart_weekdays or None,
        )


@server.tool(annotations=_READ_ONLY_WEB)
def explore_destinations(
    origin: str,
    window: str = "",
    nights: str = "",
    max_price: float | None = None,
    countries: list[str] | None = None,
    exclude_countries: list[str] | None = None,
    one_way: bool = False,
    limit: int = 15,
    verify_top: int = 0,
) -> ExploreResult:
    """Where can I fly cheaply? Cheapest destinations from an origin over a flexible window.

    Uses stored fares other travellers saw in the last few days (instant, free), one per
    destination city, cheapest first, with dates and booking links. Follow up with
    find_dates on a chosen destination for checked prices and other dates.

    Args:
        origin: Departure city or airport ("Athens", "ATH").
        window: Departure dates: "2027-03", "2027-03..2027-05", "next 2 months".
            Empty = 2 weeks to 6 months ahead. Stored data is densest 1-3 months ahead.
        nights: Round-trip length, "7" or "5-9". Empty = any length.
        max_price: Only fares up to this price (in the configured currency, default EUR).
        countries: Only these destination countries (ISO codes, e.g. ["TH", "VN"]).
        exclude_countries: Skip these countries (e.g. ["GR"] to skip domestic flights).
        one_way: Search one-way fares instead of round trips.
        limit: Number of destinations (1-50).
        verify_top: Live-check the outbound flight of the first N results (0-10).
    """
    with _plain_errors():
        return api.explore(
            origin,
            window or None,
            nights or None,
            max_price=max_price,
            countries=countries,
            exclude_countries=exclude_countries,
            one_way=one_way,
            limit=limit,
            verify_top=verify_top,
        )


@server.tool(annotations=_READ_ONLY_WEB)
def check_trip(legs: list[LegRequest]) -> CheckResult:
    """Live prices for specific flights, e.g. to confirm a trip before booking.

    Each leg is {origin, dest, date} for a one-way flight, or add return_date for a
    round-trip ticket. Legs are checked in order (up to 8); each takes ~3 s. Returns the
    cheapest live price per leg, the total, booking links and warnings (holidays,
    tight connections between separate tickets).
    """
    with _plain_errors():
        return api.check_trip(legs)


@server.tool(
    annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=True, idempotentHint=False)
)
def manage_watches(
    action: str = "list",
    origin: str = "",
    dest: str = "",
    window: str = "",
    nights: str = "",
    target_price: float | None = None,
    watch_id: int | None = None,
    live_checks: int = 0,
) -> dict:
    """Price watches for flexible trips: get told when a trip gets cheap.

    action="add": save a watch (origin, dest, optional window/nights/target_price).
        Window text is kept as given, so "next 3 months" keeps rolling forward.
    action="list": show watches with their last and lowest prices.
    action="remove": stop the watch `watch_id`.
    action="run": re-check every watch now and return alerts ("under target", "new low").
        Uses stored prices and earlier checks; set live_checks (0-60) per watch for live ones.
    Watches are saved on the user's computer; `flexfare watch run` can run them daily.
    """
    with _plain_errors():
        return api.watches(
            action,
            origin=origin or None,
            dest=dest or None,
            window=window or None,
            nights=nights or None,
            target_price=target_price,
            watch_id=watch_id,
            live_checks=live_checks,
        )


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
