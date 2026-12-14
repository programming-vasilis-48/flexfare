# FlexFare

Cheap flights for people with **flexible plans**, as a Python library + MCP server that Claude
(or any MCP client) calls. Ask "a week somewhere cheap this spring" or "Bangkok, sometime this
summer, about a week" and get a few ranked, checked trips with booking links to Google Flights,
Skyscanner and Aviasales. It runs on your own computer, uses free data sources, and never books.

**What it does that single-search flight tools don't:** one call searches a whole window of
dates (weeks to months), spends a small budget of live checks where a cheaper trip is still
possible, and stops when nothing can beat the best checked trip. Results say which prices were
checked live, which are stored or estimated, and warn about holidays and separate tickets.

Status: **F1 + smart live budget (F2), explore, check, watches.** Roadmap in [PLAN.md](PLAN.md).

```text
$ flexfare explore ATH --window 2027-01..2027-02 --nights 5-9 --exclude GR
Bratislava 42 (8-15 Jan) · Budapest 51 · Venice 53 · Tirana 58 · Warsaw 58 · Malta 73 ...

$ flexfare dates Athens Bangkok --window 2027-01-10..2027-02-28 --nights 6-8
1  Thu 21 Jan -> Thu 28 Jan  7 nights  EUR 541  checked live
2027-01 is the cheapest month: 16% cheaper than 2027-02 (EUR 541 vs 646).
live checks: 16/16   (51 s; stopped early once nothing unchecked could be cheaper)
```

## Install (development)

```bash
pip install uv            # if you don't have it
uv sync                   # creates .venv with everything
cp .env.example .env      # then add your TRAVELPAYOUTS_TOKEN
uv run pytest
```

## Setting up for Claude

```bash
# from a clone of this repo
claude mcp add flexfare -- uv run --directory /path/to/flexfare flexfare-mcp
# once published to PyPI
claude mcp add flexfare -- uvx flexfare-mcp
```

Claude Desktop / Cursor config:

```json
{ "mcpServers": { "flexfare": { "command": "uvx", "args": ["flexfare-mcp"] } } }
```

MCP tools: `explore_destinations`, `find_dates`, `check_trip`, `manage_watches`, `lookup_place`.
Check it works without Claude: `uv run python scripts/mcp_smoke.py`.
The skill in `skills/flexfare/SKILL.md` tells Claude when and how to use the tools.

## Commands

| Command | Does |
|---|---|
| `flexfare explore ATH --window 2027-03..2027-05 --nights 5-9` | Cheapest destinations (flexible destination) |
| `flexfare dates Athens Bangkok --window "next 6 months" --nights 6-8` | Cheapest dates for one destination |
| `flexfare check ATH-BKK-2027-07-15 BKK-ATH-2027-07-22` | Live prices for specific flights |
| `flexfare watch add ATH BKK --window 2027-03..2027-05 --target 450` | Watch a trip; `watch run` daily for alerts |
| `flexfare place Tokyo` | City/airport codes (offline) |
| `flexfare probe ATH BKK 2027-07..2027-09` | Stored vs live: days covered, cheapest, price gap, response times |
| `flexfare collect --watchlist watchlist.yaml` | Fetch a watchlist and store every price (run daily) |
| `flexfare import-history FILES` | Load history exported by the GitHub Action |
| `flexfare stats` | What's in the price database |
| `flexfare serve` | Run the MCP server (same as `flexfare-mcp`) |

Prices are stored in `~/.flexfare/flexfare.db` (set `FLEXFARE_DB` to change).

## Data sources

| Source | Role | Key |
|---|---|---|
| Travelpayouts / Aviasales Data API | Stored prices (2-7 days old) for screening | `TRAVELPAYOUTS_TOKEN` (free) |
| Google Flights via [fli](https://github.com/punitarani/fli) (pinned 0.11.1) | Live prices | none |
| SerpAPI | Optional fallback (stub) | `SERPAPI_KEY` |

Live requests are slow on purpose: one every 2-4 s with random jitter, one at a time.
fli uses Google's internal web interface: personal, low-volume use only.
Airport/city data comes from Travelpayouts' public data files (`scripts/build_airports.py`).

## Collecting price history

- **Daily on GitHub Actions** (Travelpayouts only): `.github/workflows/collect.yml`. Add the
  `TRAVELPAYOUTS_TOKEN` repository secret (`.\scripts\set_github_secrets.ps1` copies it from
  `.env` with the GitHub CLI). Each run commits
  `history/travelpayouts/YYYY-MM-DD.jsonl.gz` to the `price-history` branch.
- **Live, on your own computer only:** schedule `flexfare collect --sources google` daily
  (Windows Task Scheduler or cron). Its size is capped by `live.max_requests` in the watchlist.

## Layout

```
flexfare/
  cli.py  mcp_server.py  models.py  places.py  links.py  probe.py  collect.py  runtime.py
  sources/    travelpayouts.py, google_flights.py, serpapi.py, base.py
  store/      sqlite.py, cache.py, rate_limit.py, history.py
  optimizer/  pure planning code, no I/O (Rust-portable)   [F1+]
  predict/    price prediction                              [F2]
  data/       airports.csv
skills/flexfare/SKILL.md   notebooks/   tests/   scripts/
```

## License

MIT
