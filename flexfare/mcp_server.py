"""MCP server (thin wrapper over the library). Run with `flexfare-mcp` (stdio).

    claude mcp add flexfare -- uvx flexfare-mcp

F0 ships one tool, lookup_place, so the install path is tested from day one.
The planning tools (find_dates, plan_multicity, ...) arrive with F1+.
"""

from __future__ import annotations

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from flexfare import __version__
from flexfare.places import lookup_place as _lookup_place

INSTRUCTIONS = (
    "FlexFare plans cheap flexible flight trips (flexible dates, multi-city in any order, "
    "suggested extra stops). It never books; results carry booking links. "
    "Use lookup_place to turn city names into IATA codes before other tools."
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


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
