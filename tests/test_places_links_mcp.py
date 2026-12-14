import json
from datetime import date

import anyio

from flexfare import links
from flexfare.places import airports_for, city_of, lookup_place


def test_lookup_city_name_returns_metro_code_first():
    top = lookup_place("Tokyo")[0]
    assert (top.kind, top.code, top.airports) == ("city", "TYO", ["HND", "NRT"])


def test_lookup_by_code_and_accents():
    assert lookup_place("bkk")[0].airports == ["BKK", "DMK"]
    assert any(p.code == "ZRH" for p in lookup_place("Zürich"))


def test_airports_for_and_city_of():
    assert airports_for("TYO") == ["HND", "NRT"]
    assert airports_for("ATH") == ["ATH"]
    assert city_of("PVG") == "SHA"


def test_links():
    d, b = date(2027, 7, 15), date(2027, 7, 22)
    assert links.aviasales("ATH", "BKK", d, b) == "https://www.aviasales.com/search/ATH1507BKK22071"
    assert links.skyscanner("ATH", "BKK", d).startswith(
        "https://www.skyscanner.net/transport/flights/ath/bkk/270715/?"
    )
    assert "one%20way" in links.google_flights("ATH", "BKK", d)


def test_mcp_lookup_place_tool():
    from flexfare.mcp_server import server

    async def run():
        tools = await server.list_tools()
        names = {t.name for t in tools}
        assert names == {
            "lookup_place",
            "find_dates",
            "explore_destinations",
            "check_trip",
            "manage_watches",
        }
        return await server.call_tool("lookup_place", {"text": "Tokyo", "limit": 3})

    result = anyio.run(run)
    text = (
        json.dumps(result, default=str)
        if not hasattr(result, "model_dump_json")
        else result.model_dump_json()
    )
    assert "TYO" in text and "HND" in text
