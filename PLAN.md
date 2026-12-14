# FlexFare — Project Plan

A flight **trip planner for AI assistants**: a Python library + MCP server that Claude (or any
MCP client) can install and call to find the cheapest **dates**, **city orders** and **extra stops**
for flexible trips. It runs on the user's own computer, uses free data sources, and returns
booking links to Google Flights / Skyscanner / Aviasales. No booking, no server, no budget.

**Why it exists:** many MCP servers already *check prices* (Kiwi.com's official `mcp.kiwi.com`,
`fli`, `trvl`, `aviasales-mcp`, ITA Matrix MCP…). They answer one search per call, so for a flexible
trip the AI has to call them dozens of times and combine results itself, which is slow, uses lots of
tokens, and AI models are bad at this kind of combination search. **FlexFare does the planning
inside one tool call** and returns a few ranked, explained trips.

> "FlexFare" is a working name. Change it whenever you like.

---

## Status and changes (2026-12-14)

**Focus:** people who want to fly cheaply and **don't have a tight schedule**. Flexible dates
and flexible destination come first; exact dates stay possible (window "2027-07-15").

**Built:** F0; F1 `find_dates` with the F2 smart live budget; `explore` (flexible destination,
not in the original plan); `check_trip`; price watches (not in the original plan); MCP tools for
all of them; holiday warnings (`holidays` library).

**What the data showed (probe, F0):**
- Stored Travelpayouts prices are accurate where they exist (median gap to live ~4%) but only
  cover routes other travellers searched recently: from Athens to Asia, roughly 1-2 months
  ahead; summer 2027 had nothing. So live checks carry far-ahead searches, and F2 is core.
- fli has no cheap date grid any more (`SearchDates` costs one page per date). Calendars are
  built from our own rate-limited one-way searches.
- Prices far ahead sit in flat fare buckets, so sparse sampling + checking around cheap days works.
- Google shows a "Verifying..." bot check after roughly 150 requests in a day. FlexFare pauses
  live checks for an hour when it sees one, and the collector stops.

**Market check:** existing MCP servers (fli, CheapDates, Apify flights, Skiplagged) return a list
of dates or prices per call and leave combining to the AI; Skiplagged adds "anywhere" search but
mixes in hidden-city fares (we don't). Gaps FlexFare fills: whole-window search in one call with
live verification and a budget; flexible destination with stay length; watches with targets;
honest price provenance (live / stored / estimated).

**Changes to the plan:**
1. F2 is merged into F1 (done): screen → spread sample → refine where a cheaper trip is
   still possible → stop early.
2. New: `explore_destinations` (Travelpayouts "anywhere" endpoints) and `manage_watches`.
3. Collector: live part samples every 7th day from a rotating start (7 daily runs cover
   every day up to 9 months ahead); daily "anywhere from ATH" snapshot on GitHub Actions.
4. Next: F3 multi-city on the same optimizer; open-jaw and nearby-airport alternatives
   (e.g. SKG vs ATH); seasons table for month hints; pattern lab once history builds up.

## Data plan v2 (agreed 2026-12-15)

**Product promise.** The traveller asks Claude "from London, June to August, where is cheapest?".
FlexFare screens every destination, then checks every date in both directions for the
shortlist, and Claude answers with an exact, verifiable claim:
"We checked all airlines on Google Flights for every departure date 1-28 Feb and every return
date (4-6 nights) at 14:32. Cheapest: Ryanair 18 -> 23 Feb, EUR 62 (EUR 92 with a cabin bag)."
Never "the cheapest on the market". Accuracy is measured and published (see 7).

**Decisions:** affiliate links only for hotels (flight links carry no affiliate code, the
cheapest option is always shown first); destinations are sampled/screened, dates for the
chosen destination are checked exhaustively; prices must be fresh enough for how close the
flight is; bag costs are part of the price.

### 1. One record format for every price (ready for the shared network)
`observation`: origin airport, dest airport, depart date, return date (null = one way),
fare, currency, **fare includes** (personal item / cabin bag / checked bag), carrier(s),
flight numbers, stops, duration, seller (airline or agency), source, `observed_at` (when we
saw it), `source_seen_at` (when the source saw it, if known), **days_before_departure**,
is_live. Stored in SQLite now, exported as Parquet for history and sharing.

### 2. Sources, in layers
| Layer | Source | Gives | Status |
|---|---|---|---|
| L0 destinations | Travelpayouts routes.json + OurAirports | every place with a direct flight from the origin (353 from London); 1-stop via hubs | build now |
| L1 calendars, every date | Ryanair, Wizz Air, easyJet fare calendars (opt-in, on the user's own computer only) | one request = one route x one month x one direction, real airline prices | Ryanair now, others next |
| L1 calendars, official | Travelpayouts prices_for_dates, month-matrix, "anywhere" | other airlines where travellers searched recently | done |
| L2 broad, all airlines | SerpAPI Google Travel Explore (optional, user's own key) | cheapest destinations per origin and month | later |
| L3 verify, all airlines | Google Flights via fli | exact price for one route and date, every airline and seller Google shows | done |
| L4 shared network | opt-in contributions from all FlexFare users | grows coverage with users | after 1-3 work |

### 3. Freshness: how old a price may be (depends on how close the flight is)
| Departure is ... away | Max price age to count as a price |
|---|---|
| 0-7 days | 3 hours |
| 8-30 days | 12 hours |
| 31-90 days | 2 days |
| 91-180 days | 5 days |
| 181+ days | 10 days |
Older prices are never shown as prices; they only help decide which destinations and dates
to check first. Stored prices with unknown age count as 7 days old. The table is a starting
guess: once history builds up, measure how far prices drift by age and days-before-departure
and set each limit where the median drift passes ~5%.

### 4. Bags: compare like with like
- Traveller profile: `personal item only` (default) / `cabin bag` / `checked bag`.
- `data/bag_fees.yaml`: typical cabin and checked-bag fees per airline (start with ~30: Ryanair,
  Wizz, easyJet, Vueling, Transavia, Jet2, Pegasus, Volotea, AirAsia, Scoot, ...), as ranges,
  with the date checked. Full-service fares that include a bag are marked as such.
- Results show both: fare and fare + bags for the profile. Ranking uses the profile's total.
- Bag fees vary by route and date: label them "typical", link to the airline's bag page.

### 5. Query-time pipeline (one Claude request)
1. **Destinations (sample):** all L0 destinations from the origin's airports. Use fresh
   observations (rule 3); for destinations without fresh data fetch L1 calendars within a
   budget. Rank by cheapest round trip incl. bags.
2. **Shortlist (verify):** top 5-10 destinations: live-check their best date pair (L3).
3. **Chosen destination (exhaustive):** every departure date and every return date in the
   window: L1 calendars for budget airlines + L3 Google for each date (all airlines). About
   60 live checks for a one-month window. For longer windows, first pick the best month(s)
   from calendars, then check those exhaustively, and say so in the answer.
4. **Answer** with the exact claim (what was checked, when, by whom), fare and fare + bags,
   booking links (airline / Google Flights, no affiliate), hotel links (affiliate).

### 6. Background collection (keeps answers fast and fresh)
- **GitHub Actions, daily, official sources only:** Travelpayouts calendars and "anywhere" for
  popular origins; published as Parquet in the repo's `price-history` branch.
- **Each user's computer, daily, opt-in:** L1 budget-airline calendars for every route from
  their home airport, refresh rate set by rule 3 (near months daily, far months weekly), about
  ~3 requests per route per day: ~900 requests for London Stansted, ~20 minutes, at human pace.
- **Booking curve panel:** ~2,000 representative routes sampled daily, to learn how prices
  move with days before departure (feeds rule 3, "buy now or wait", deal radar).

### 7. Accuracy, measured and published
Weekly test: take ~50 real-style searches, run the full exhaustive check (every date, every
airline on Google) and compare with FlexFare's answer. Publish "true cheapest found in X% of
searches; when missed, by EUR Y on average" in the README. Every change to sampling or
freshness rules must not lower this number.

### 8. Size (estimate, 2026-12-14)
World: ~36-50k directed nonstop routes x 365 days = ~18M price cells; ~90 samples per cell
over its booking life -> ~1.6B prices/year, ~15-40 GB/year compressed. Feasible to store;
fetching it needs month calendars (~150k requests/day for the world) shared across ~100-500
computers (L4) plus a learned booking-curve model. Google (one date per request) is only
for verification.

### 9. Build order
1. Record format v2 + freshness rules + bag table and profiles.
2. L0 destination universe; Ryanair calendars (opt-in); destination sweep (step 5.1-5.2).
3. Exhaustive date check for the chosen destination (5.3) and the exact-claim answer.
4. Accuracy test harness (7).
5. Wizz Air, easyJet; SerpAPI Explore (optional key); hotel links (affiliate).
6. Local daily collector for the home airport; booking-curve panel.
7. Shared network (L4), deal radar.

## To do (big bets, agreed 2026-12-14)

- [ ] **Deal radar (a free, AI-native Going.com).** Learn the normal price of every route
  from the user's home airport (collect all destinations x 12 months daily from stored data),
  then flag fares far below normal ("ATH -> Tokyo EUR 290, 55% under usual, May dates"),
  score every result as deal / normal / expensive, and answer "buy now or wait?" from price
  history (Hopper-style). Needs: wide daily collection, per-route baselines (percentiles by
  month and days-before-departure), alerts (email/push/Claude), a `deals` MCP tool.
- [ ] **Shared price network + map.** Opt-in: each FlexFare install shares anonymous price
  checks to a common dataset, so coverage grows with users and no central server scrapes
  Google (live checks stay small per computer). Then a public world map of routes and
  typical prices (F7). Aviasales affiliate marker can fund hosting. Needs: privacy design
  (no personal data, only route/date/price/time), a small ingest service, abuse limits.
- [ ] Trip planner (F3/F4 grown up): "3 weeks between March and June, EUR 900" -> best
  multi-city route, any order, open-jaw, free stopovers, safe self-transfer via hubs.
- [ ] Whole-trip cost: flights + bags + daily cost + transfers when ranking destinations.

## 1. Goals and non-goals

**The questions it answers**
1. *"1 week in August to Bangkok — which dates are cheapest? Is July or September much cheaper?"*
2. *"I want Bangkok, Hanoi and Shanghai, 4–5 nights each. Which order and which dates are cheapest?"*
3. *"2 weeks in China, and I'm open to one more stop. What's worth adding (e.g. 3 days in Bangkok first)?"*

**Non-goals**
- No booking or payments. Every result has "Book on Google Flights / Skyscanner / Aviasales" links.
- No hidden-city or throwaway ticketing. It breaks airline rules and can get bookings cancelled.
- No public website for now. Hosting it later, with users entering their own API keys, stays possible.
- No rebuilding price fetchers that already exist: reuse `fli` (Google Flights) and Travelpayouts.

**How it's used**
- `claude mcp add flexfare -- uvx flexfare-mcp` (or the same in Claude Desktop / Cursor config).
- A short `SKILL.md` tells Claude when to use which tool and how to present results.
- The same functions are available as a Python library (`import flexfare`) and a CLI (for testing).

---

## 2. Language decision: Python first, Rust only if measured

**Recommendation: Python for everything to start, with the optimiser written as a clean, isolated
module that can be ported to Rust later if profiling shows it's needed.**

Why:
- **The bottleneck is the network, not the CPU.** A live price lookup takes about 1–3 s and is rate
  limited. The optimiser works on a few thousand cached prices. Even a brute-force search over
  (city order × dates × extra stops) is about 10⁵–10⁶ combinations, which takes well under a second
  in Python with NumPy or a dynamic-programming loop.
- **The best free live source (`fli`, a Google Flights library) is Python, and MCP servers are
  easy to write in Python** (official `mcp` SDK / FastMCP, installable with `uvx`).
- **Finding patterns is data-science work** (notebooks, polars/pandas, plots, simple models).
  Python is the right tool for it.

**When Rust would be worth it:** if the suggested-stops search (Feature 4) grows to many cities ×
wide date windows and takes more than a few seconds. Then port only `optimizer/` to Rust with
PyO3 + maturin and keep the same interface. Design for this from day one: the optimiser takes plain
arrays/dicts of prices and returns ranked candidates. It never does I/O.

---

## 3. Data sources

| Source | Role | Cost | Notes |
|---|---|---|---|
| **Travelpayouts / Aviasales Data API** | **Screening:** cheapest stored price per day/month for a route | Free (sign up and join the Aviasales program for a token) | Stored from other users' searches, 2–7 days old. Coverage varies by route; check yours first. Endpoints: `v3/prices_for_dates`, `v3/grouped_prices`, `v2/prices/month-matrix`. Returns Aviasales booking links (affiliate). |
| **fli** (punitarani/fli, Python, Google Flights) | **Live prices** for the top candidates; its date search (`SearchDates`) also gives cheap-date grids for screening | Free, no key | Uses Google's hidden interface, so it can break. Keep requests slow and few. Pin a version. Fallback: fast-flights. |
| **SerpAPI Google Flights** | Fallback when fli breaks; `price_history` for backfill | 250 searches/month free | Optional key. |
| Kiwi.com MCP (`mcp.kiwi.com`) | Possible optional extra source (budget airlines, combos of airlines) | Free | Check its terms before calling it from code. |
| Duffel / Amadeus / Kiwi / Skyscanner | Not used | — | Booking-focused, closed or commercial-only. |

**Every source sits behind one interface**, so adding or replacing one is easy:

```python
class PriceSource(Protocol):
    name: str
    is_live: bool  # False for stored/old data

    def one_way(origin, dest, date) -> list[Offer]: ...
    def round_trip(origin, dest, out_date, back_date) -> list[Offer]: ...
    def month_calendar(origin, dest, month) -> dict[date, Offer]: ...  # optional
```

**Local cache and price history (SQLite).** Every price fetched is stored, never thrown away:

```
observations(id, source, origin, dest, depart_date, return_date NULL,
             price, currency, carrier, stops, duration_min,
             depart_time, is_live, fetched_at, raw_json)
```

- The cache makes repeat searches free (use a freshness window per source, e.g. live: 6 h, stored: 24 h).
- The history becomes the dataset for finding patterns (section 5).

---

## 4. Features (build in this order)

### F0 — Foundation and data check  *(first chat)*
- Repo setup: `uv` or `poetry`, `ruff`, `pytest`, `.env` for keys, MIT license, README.
- `sources/travelpayouts.py`, `sources/google_flights.py` (fli), `sources/serpapi.py` (stub).
- `store/` SQLite layer + cache lookup + rate limiter (e.g. at most 1 live request every 2–4 s, with random jitter).
- **`flexfare probe` command:** for a list of routes and months, request both sources and print
  coverage (how many days have a price), price gaps between stored and live, and response times.
  **This decides how much we can rely on the free stored data.**
- **`flexfare collect` command:** fetches a fixed watchlist of routes once a day (cron) to start
  building a price history early.

### Getting history data (start in F0, keep running)
1. **Own collector (main source).** Each daily run records prices for *every* future departure date
   on a route (Travelpayouts month calendars), so one route gives ~300 prices per day. Run the
   Travelpayouts part on a free GitHub Actions daily schedule (it's an official API) and the live
   Google part from your own computer only, kept small (e.g. 20 routes × ~30 dates per day).
2. **Backfill from Google's price history.** SerpAPI's Google Flights results include
   `price_insights.price_history` (past prices for that route and date). Spend the 250 free
   searches/month on it to get weeks of history right away for your key routes.
3. **Public datasets, to test the general ideas** (weekday effect, how prices move as departure
   gets closer) before your own data is big enough:
   - Hugging Face `DeusHorizon/flight-fare-history` — ~735k fares, ~24k routes, CC BY 4.0.
   - Kaggle "Flight Prices" (github.com/dilwong/FlightPrices) — Expedia US one-way fares, Apr–Oct 2022, very large.
   - github.com/NMyrsini/Flight-Dataset — Expedia 2018, Europe → Athens/Thessaloniki routes.
   - OpenFlights / OurAirports — airports, airlines and routes (no prices).
4. Paid only if this becomes a business: OAG, Cirium, Sabre Market Intelligence, Infare.

### F1 — Flexible dates, one destination
Input: `origin, dest, window (e.g. 2027-07-01..2027-09-30), nights 6–8, [weekdays allowed]`

1. **Screen:** fetch month calendars (stored data) for outbound and return for every month in the window.
2. **Combine:** build every valid (out, back) pair with nights in range; estimated price = out + back
   (and round-trip stored price where available).
3. **Rank** with a cost function (price + optional penalties: long layovers, bad times, extra stops).
4. **Verify** the top K (≈10) pairs live. Re-rank with live prices.
5. **Month hint:** compare the best price per month → *"September is 31 % cheaper than August."*
6. Output: table + booking links for each option.

### F2 — Smart search budget (the core "work smart" idea)
Live lookups are the scarce resource, so the algorithm decides **which lookups to make**:
- Use stored prices + learned patterns (section 5) to **predict** every date/route price.
- Spend live lookups where the prediction is **cheap or uncertain** (explore vs. exploit, like
  Bayesian optimisation over the date grid).
- Prices on nearby dates are related. Use that: after a live lookup, update the estimate for nearby dates.
- Stop when the next lookup is unlikely to find anything cheaper than the current best.

### F3 — Multi-city, any order (Nomad-style)
Input: `origin, cities [BKK, HAN, PVG], nights per city (ranges), start window, return to origin or open end`

- Legs needed: every ordered pair of (origin + cities) → screen with stored calendars.
- **Search:** for ≤ 6 cities, enumerate orders (6! = 720) × dates with dynamic programming over
  (day, current city, visited set). For more, use a heuristic (beam search).
- Allow **open-jaw**: arrive in one city, fly home from another.
- Compare with "single multi-city ticket" on Google Flights for the best orders.
- Mark **separate tickets** and require a minimum buffer between flights (or a night).
- Verify top K full trips live.

### F4 — Suggested extra stops
Input: as F3 plus `open_to_extra_stops: 0–2, max_extra_days, region/preferences`

- **Candidates:** big hub airports on the way (IST, DOH, DXB, AUH, BKK, KUL, SIN, HKG, ICN…)
  + low-cost-airline bases in the destination region + nearby countries.
- **Score:** `extra_value = price(trip without stop) − price(trip with stop)` and a simple
  "worth visiting" score (season/weather, how many days it needs).
- Flag **free stopover programs** (Turkish via IST, Qatar via DOH, Emirates, Etihad, Icelandair…)
  as "stop for free".
- Output: *"Add 3 days in Bangkok: +€40, or even −€60 vs. flying direct to Shanghai."*

### F7 — Route explorer and world map (after F4; the "big" version of suggested stops)
Example: *London → Tokyo direct £620, or London → Tbilisi → Samarkand → Xi'an → Tokyo for +£90
with 3 extra countries.*

- **Network over time:** points are (airport, day). Connections: flights (typical cheap price for
  that week) and "stay" connections (same city, next day, cost = daily living cost).
- **Rules:** minimum nights per visited city, maximum trip length, arrival deadline, max stops,
  passport/visa rules per country.
- **Search:** resource-constrained shortest path / k-shortest paths (Yen) per number of stops →
  show the **options as steps** (direct, +1 country, +2 countries…) with price per extra country.
- **Full cost per route:** typical cheap fare (e.g. 20th percentile, not the average) + bag fees on
  budget airlines + airport transfers + daily living cost + visa cost; optional train/bus/ferry legs.
- **Data:** a list of existing routes (OpenFlights as a starting list) + weekly typical cheap prices
  per route from the collector, for one corridor at a time (e.g. Europe → Caucasus → Central Asia →
  China → Japan, ~200 airports). Live-check only the top 5–10 routes.
- **Map:** Leaflet or deck.gl; routes drawn with price, click a route to see its timeline and booking links.
- **Performance:** one corridor (~200 airports × 365 days) is fine in Python. A whole-world, whole-year
  search is the first real reason to port the optimiser to Rust.

### F5 — MCP server + Claude skill (ship a first version right after F1)
Tools are **few and high-level**; each does the whole search inside and has a live-lookup budget.

| Tool | Does |
|---|---|
| `find_dates(origin, dest, window, nights, max_live_checks=20)` | F1/F2: best date pairs + "another month is cheaper" hint |
| `plan_multicity(origin, cities, nights, start_window, end="origin"\|"open")` | F3 |
| `suggest_stops(origin, dest, days, extra_stops, region?)` | F4 |
| `explore_routes(origin, dest, window, max_stops, passport?)` | F7 |
| `check_trip(legs)` | Live-check a specific trip the user or AI picked |
| `lookup_place(text)` | "Tokyo" → TYO/HND/NRT |

Rules for AI-friendly results:
- Short structured output: top 3–5 options, each with total price, per-flight prices, **price age
  and source (live vs. stored)**, warnings (separate tickets, short connections, holidays) and booking links.
- Errors in plain language that tell the AI what to try next ("no data for KUT, try TBS").
- Report how many live checks were used and which sources failed; never claim "cheapest on the market".
- `SKILL.md` + README section "Setting up for Claude" with copy-paste install commands.
- Optional later: a local web page with the map (F7) using the same functions.

### F6 — Pattern lab (runs alongside everything from F0)
Jupyter notebooks over the SQLite history to test the hypotheses in section 5. Hypotheses that
are confirmed by the data become features in the price predictor used in F2.

---

## 5. "Smart" ideas to test with data

Treat each as a **hypothesis**: test it in the pattern lab before relying on it.

**Date patterns**
1. **Weekday effect:** Tue/Wed/Sat departures are often cheaper than Fri/Sun. Measure per route.
2. **Prices on nearby dates move together:** you can sample every 2–3 days and estimate the rest,
   then check the predicted cheapest days.
3. **Holiday spikes:** prices jump around holidays at the **origin** (e.g. 15 August in Greece,
   school holidays) and the **destination** (Chinese New Year, Golden Week 1–7 Oct, Songkran).
   Use the `holidays` Python library to flag and avoid these dates automatically.
4. **Shoulder seasons:** destinations are cheaper just before/after their high season or during
   rainy season. Keep a small table of high/shoulder/low months per destination and use it to suggest
   alternative months ("Thailand in late September: cheap but rainy").

**Route and airline patterns**
5. **Your Lufthansa idea, turned into a test:** if the full-service airlines' prices for a date are
   low, demand is low that day, so low-cost airlines are probably cheap too. Test: correlation of
   price by date between airline types on the same route. If true, one search for a mainstream
   airline's price can predict cheap days for the whole route.
6. **Split at a hub:** origin → big hub (long-haul, competitive) + hub → final city (low-cost
   airline) is often cheaper than one ticket. E.g. ATH→BKK + BKK→HAN on AirAsia/VietJet.
7. **Fly from a nearby bigger airport:** a cheap short flight to a big hub (e.g. IST, MXP, FRA)
   + long-haul from there. Only suggest with a big enough saving and a safe gap between flights.
8. **Open-jaw beats backtracking:** fly into the first city and out of the last one.
9. **Round trip vs. two one-ways:** on some routes, round trips are much cheaper; on low-cost
   routes, one-ways are the same. Learn per route which one to check first.
10. **Competition:** routes with more airlines (count from results) have cheaper and more stable prices.

**Timing patterns** (needs weeks of history from `collect`)
11. How prices change with days left before departure, per route type (long-haul vs. short low-cost).
12. How often stored Travelpayouts prices match live prices → how much to trust screening.

---

## 6. Project layout

```
flexfare/
  pyproject.toml
  README.md  PLAN.md  .env.example
  flexfare/
    cli.py                # typer commands: probe, collect, dates, multi, suggest, serve
    models.py             # Offer, Leg, Trip, SearchRequest (pydantic)
    sources/              # travelpayouts.py, google_flights.py, serpapi.py, base.py
    store/                # sqlite.py, cache.py, rate_limit.py
    optimizer/            # NO network calls: dates.py, multicity.py, stops.py, scoring.py
    predict/              # price estimate from stored data + patterns (F2)
    links.py              # Google Flights / Skyscanner / Aviasales booking links
    data/                 # airports.csv, hubs.yaml, seasons.yaml, stopover_programs.yaml
    mcp_server.py         # MCP tools (F5), thin wrapper over the library
  skills/flexfare/SKILL.md  # tells Claude when/how to use the tools
  notebooks/              # pattern lab (F6)
  tests/                  # unit tests use fixed sample data, never the network
```

---

## 7. Milestones

| # | Done when |
|---|---|
| F0 | `flexfare probe ATH BKK 2027-08` prints coverage for both sources; prices are stored in SQLite; `collect` runs daily. |
| F1 | `flexfare dates ATH BKK --window 2027-07-01..2027-09-30 --nights 6-8` returns the top 10 checked options + a month hint, in < 60 s, with ≤ 25 live lookups. |
| F2 | Same quality as F1 with fewer live lookups (target: −50 %). |
| F3 | `flexfare multi ATH --cities BKK,HAN,PVG --nights 4-5 --start 2027-08-01..2027-08-10` returns ranked orders with dates and links. |
| F4 | `flexfare suggest ATH PVG --days 14 --extra-stops 1` suggests stops with their price difference. |
| F5 | `claude mcp add flexfare -- uvx flexfare-mcp` works; Claude answers "1 week in August to Bangkok, cheapest dates?" with one `find_dates` call. |
| F6 | At least 3 hypotheses from section 5 tested and written up in notebooks. |

## 8. Risks
- **fli stops working** → fast-flights / SerpAPI fallback; pin versions; keep live requests slow.
- **Competing MCP servers add planning features** → keep the focus on joint optimisation, full trip
  cost, and price patterns; make it easy for other servers' data to plug in as sources.
- **Little stored data for your routes** → the `probe` command finds this in F0; fall back to more
  live sampling (F2 matters more then).
- **Separate-ticket risk for users** → clear warnings, minimum gaps between flights.
- **Terms of service** → personal, low-volume use only; no public hosting that scrapes Google.
