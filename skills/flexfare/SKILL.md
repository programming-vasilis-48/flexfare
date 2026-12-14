---
name: flexfare
description: Plan cheap flexible flight trips with the FlexFare MCP tools - cheapest dates for a destination, best order for multi-city trips, and worthwhile extra stops. Use when the user is flexible on dates, city order or stops and wants the cheapest trip, rather than a price for one fixed flight.
---

# FlexFare

FlexFare does the whole search inside one tool call and returns a few ranked, explained trips.
Prefer one FlexFare call over many single-price searches.

## Tools (F0: only lookup_place is available yet)

- `lookup_place(text)`: turn "Tokyo" into codes. A city code (TYO) covers all its airports
  (HND, NRT). Call it first when the user gives city names.
- Coming next: `find_dates`, `plan_multicity`, `suggest_stops`, `explore_routes`, `check_trip`.

## Presenting results

- Show the top 3-5 options: total price, per-flight prices, dates, and booking links.
- Always say where each price came from and how old it is (live vs stored).
- Repeat warnings (separate tickets, short connections, holidays).
- Never claim a price is "the cheapest on the market". Prices change; FlexFare does not book.
- No hidden-city or throwaway ticketing suggestions.
