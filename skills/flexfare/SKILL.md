---
name: flexfare
description: Find cheap flights for people with flexible plans using the FlexFare MCP tools - where to go cheaply, the cheapest dates for a destination over weeks or months, live checks of chosen flights, and price watches. Use when the user is flexible on dates or destination and wants the cheapest trip, rather than a price for one fixed flight.
---

# FlexFare

FlexFare does a whole search inside one tool call and returns a few ranked, explained trips.
Prefer one FlexFare call over many single-price searches. It never books: results carry
booking links (Google Flights, Skyscanner, Aviasales).

## Which tool

| The user says | Call |
|---|---|
| "Somewhere cheap for a week in spring", "where can I fly for under 100?" | `explore_destinations` |
| "Bangkok, sometime this summer, about a week", "cheapest month to go to X?" | `find_dates` |
| "Check these exact flights" / before the user books | `check_trip` |
| "Tell me when it gets cheap", "I can wait for a deal" | `manage_watches` (action="add") |
| "Tokyo" or another place name | any tool accepts names; `lookup_place` lists the airports |

Typical flow for a flexible traveller: `explore_destinations` (instant, stored fares) →
pick 1-2 destinations → `find_dates` (about a minute; checks live) → booking links.
If no price is good enough, offer a watch with a target price.

## Arguments that matter

- `window`: departure dates. "2027-07..2027-09", "2027-08", "next 3 months". Empty = 2 weeks
  to 6 months ahead, which suits "I don't mind when".
- `nights`: "7" or a range "6-8". Wider ranges find cheaper trips.
- `max_live_checks` (find_dates): 24 by default (~1 minute). 0 = stored prices only, instant.
  Use 0 for a quick first look, then the default for the dates the user cares about.
- `depart_weekdays`: only when the user has fixed days off, e.g. "fri,sat".

## Presenting results

- Lead with the best 2-3 options: dates, nights, total price, and the month hint if there is
  one ("September is 30% cheaper than August").
- Say how each price is known. `verified: true` = both flights checked live just now.
  Stored prices are what other travellers saw recently (usually within ~4%); estimates are
  interpolated from nearby days. Unverified options need a live check before booking:
  offer `check_trip`.
- Repeat the warnings: holidays, two separate one-way tickets, stored/estimated prices.
- Give the Google Flights link for the top option; mention the other links exist.
- Never claim a price is "the cheapest on the market". Prices change between search and booking.
- No hidden-city or throwaway ticketing suggestions.
- If a note says live checks are paused (Google bot check), say results use stored prices and
  suggest trying again in an hour. Do not retry in a loop.
