"""Command line interface (mostly for testing and data collection)."""

from __future__ import annotations

import json
import re
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from flexfare.config import Settings

app = typer.Typer(
    help="FlexFare: flexible flight trip planner for AI assistants.", no_args_is_help=True
)
# Wide enough for the probe table when output goes to a file or pipe (Rich would use 80).
console = Console(width=None if sys.stdout.isatty() else 140)

DbOpt = Annotated[str | None, typer.Option("--db", help="SQLite file (default from settings).")]


def _months(spec: list[str]) -> list[str]:
    out: list[str] = []
    for s in spec:
        if ".." in s:
            a, b = s.split("..")
            y, m = (int(x) for x in a.split("-"))
            while f"{y:04d}-{m:02d}" <= b:
                out.append(f"{y:04d}-{m:02d}")
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        else:
            out.append(s)
    for m in out:
        if not re.fullmatch(r"\d{4}-\d{2}", m):
            raise typer.BadParameter(f"month must look like 2027-08, got {m!r}")
    return out


def _fmt(v: float | None, suffix: str = "") -> str:
    return "-" if v is None else f"{v:,.0f}{suffix}"


@app.command()
def probe(
    origin: str,
    dest: str,
    months: Annotated[list[str], typer.Argument(help="YYYY-MM, several, or 2027-07..2027-09")],
    live_step: Annotated[int, typer.Option(help="Check every Nth day live (1 = every day).")] = 3,
    no_live: Annotated[bool, typer.Option("--no-live", help="Skip Google Flights.")] = False,
    json_out: Annotated[Path | None, typer.Option(help="Also write the report as JSON.")] = None,
    db: DbOpt = None,
) -> None:
    """Compare stored (Travelpayouts) and live (Google Flights) prices for a route."""
    from flexfare.probe import probe as run_probe
    from flexfare.runtime import live_source, open_store, stored_source

    settings = Settings.load()
    store = open_store(settings, db)
    stored, s_err = stored_source(settings, store)
    live, l_err = (None, "skipped (--no-live)") if no_live else live_source(settings, store)
    if s_err:
        console.print(f"[yellow]Stored data: {s_err}[/yellow]")
    reports = []
    for month in _months(months):
        rep = run_probe(
            origin,
            dest,
            month,
            stored=stored,
            live=live,
            live_step=live_step,
            stored_error=s_err,
            live_error=l_err,
            currency=settings.currency,
        )
        reports.append(rep)
        _print_probe(rep)
    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps([r.model_dump(mode="json") for r in reports], indent=1))
        console.print(f"report written to {json_out}")


def _print_probe(rep) -> None:
    t = Table(title=f"{rep.origin} -> {rep.dest}  {rep.month}  ({rep.currency})")
    for col in (
        "source",
        "days with price",
        "cheapest",
        "on",
        "median day",
        "req",
        "cache",
        "avg s",
        "age d",
        "note",
    ):
        t.add_column(col)
    for s in rep.sources:
        t.add_row(
            s.source,
            f"{s.days_with_price}/{s.days_checked}" if s.days_checked else "-",
            _fmt(s.cheapest_price),
            str(s.cheapest_date or "-"),
            _fmt(s.median_day_price),
            str(s.requests),
            str(s.cache_hits),
            "-" if s.avg_response_s is None else f"{s.avg_response_s:.1f}",
            "-" if s.median_price_age_days is None else f"{s.median_price_age_days:.0f}",
            (s.error or "")[:70],
        )
    console.print(t)
    for g in rep.gaps:
        if not g.days_compared:
            console.print(f"  {g.stored_source} vs live: no common days to compare")
            continue
        console.print(
            f"  {g.stored_source} vs live on {g.days_compared} days: median |gap| "
            f"{g.median_abs_gap_pct}%, mean gap {g.mean_gap_pct:+}% (negative = stored looks "
            f"cheaper than reality), within 10%: {g.within_10pct:.0%}, "
            f"same cheapest day: {'yes' if g.same_cheapest_day else 'no'}"
        )


@app.command()
def collect(
    watchlist: Annotated[Path, typer.Option(help="Watchlist YAML.")] = Path("watchlist.yaml"),
    sources: Annotated[str, typer.Option(help="travelpayouts,google")] = "travelpayouts,google",
    export: Annotated[Path | None, typer.Option(help="Write this run's data as .jsonl.gz")] = None,
    db: DbOpt = None,
) -> None:
    """Fetch every route in the watchlist and store the prices (run daily)."""
    from flexfare.collect import Watchlist
    from flexfare.collect import collect as run_collect
    from flexfare.runtime import live_source, open_store, stored_source
    from flexfare.store.history import export_jsonl

    settings = Settings.load()
    store = open_store(settings, db)
    started = datetime.now(UTC).isoformat()
    wanted = {s.strip() for s in sources.split(",")}
    ttl = timedelta(hours=12)  # a second run on the same day reuses data, daily runs refetch
    stored, s_err = (
        stored_source(settings, store, ttl) if "travelpayouts" in wanted else (None, None)
    )
    live, l_err = live_source(settings, store, ttl) if "google" in wanted else (None, None)
    for err in (s_err, l_err):
        if err:
            console.print(f"[yellow]{err}[/yellow]")
    if stored is None and live is None:
        console.print("[red]No usable source; nothing collected.[/red]")
        raise typer.Exit(1)
    res = run_collect(Watchlist.load(watchlist), stored=stored, live=live, log=console.print)
    console.print(
        f"stored: {res.stored_requests} requests, {res.stored_offers} prices | "
        f"live: {res.live_requests} requests, {res.live_offers} prices | errors: {len(res.errors)}"
    )
    for e in res.errors[:20]:
        console.print(f"  [yellow]{e}[/yellow]")
    if export:
        n = export_jsonl(store, export, since=started)
        console.print(f"exported {n} queries to {export}")
    if res.errors and not (res.stored_offers or res.live_offers):
        raise typer.Exit(1)


@app.command("import-history")
def import_history(
    files: Annotated[list[Path], typer.Argument(help=".jsonl.gz files from collect --export")],
    db: DbOpt = None,
) -> None:
    """Load exported history (e.g. from the GitHub Actions price-history branch)."""
    from flexfare.runtime import open_store
    from flexfare.store.history import import_jsonl

    store = open_store(Settings.load(), db)
    for f in files:
        added, skipped = import_jsonl(store, f)
        console.print(f"{f.name}: {added} queries added, {skipped} already present")


@app.command()
def place(text: str) -> None:
    """Look up a city or airport: flexfare place Tokyo"""
    from flexfare.places import lookup_place

    for p in lookup_place(text):
        extra = f" airports: {', '.join(p.airports)}" if p.airports else f" city: {p.city_code}"
        console.print(f"{p.kind:7} {p.code}  {p.name}, {p.country_name}{extra}")


@app.command()
def stats(db: DbOpt = None) -> None:
    """How much price history is stored."""
    from flexfare.runtime import open_store

    store = open_store(Settings.load(), db)
    console.print(f"database: {store.path}")
    rows = store.conn.execute(
        "SELECT source, COUNT(*) n, COUNT(DISTINCT origin||dest) routes, MIN(fetched_at) first,"
        " MAX(fetched_at) last FROM observations GROUP BY source"
    ).fetchall()
    for r in rows:
        console.print(
            f"{r['source']:15} {r['n']:>8} prices  {r['routes']:>4} routes  "
            f"{r['first'][:10]} .. {r['last'][:10]}"
        )


@app.command()
def dates(
    origin: str,
    dest: str,
    window: Annotated[
        str | None, typer.Option(help="2027-07..2027-09, 2027-08, 'next 3 months'.")
    ] = None,
    nights: Annotated[str, typer.Option(help="7 or 6-8.")] = "6-8",
    live: Annotated[int, typer.Option(help="Live checks to spend (0 = stored only).")] = 24,
    top: Annotated[int, typer.Option(help="Trips to show.")] = 5,
    weekdays: Annotated[str | None, typer.Option(help="Depart only on e.g. fri,sat.")] = None,
    json_out: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
) -> None:
    """Cheapest dates for a return trip with flexible dates."""
    from flexfare.api import InputError, find_dates

    try:
        res = find_dates(
            origin,
            dest,
            window,
            nights,
            max_live_checks=live,
            top=top,
            depart_weekdays=weekdays,
            log=None if json_out else (lambda m: console.print(f"[dim]{m}[/dim]")),
        )
    except InputError as e:
        raise typer.BadParameter(str(e)) from e
    if json_out:
        print(res.model_dump_json(indent=1))
        return
    t = Table(
        title=f"{res.origin} -> {res.dest}  {res.window[0]}..{res.window[1]}  "
        f"{res.nights[0]}-{res.nights[1]} nights ({res.currency})"
    )
    for c in ("#", "out", "back", "nights", "total", "ticket", "out leg", "back leg", "checked"):
        t.add_column(c)
    for o in res.options:
        legs = [f"{_fmt(q.price)} {q.kind}{' ' + q.carrier if q.carrier else ''}" for q in o.legs]
        t.add_row(
            str(o.rank),
            f"{o.depart_date:%a %d %b}",
            f"{o.return_date:%a %d %b}",
            str(o.nights),
            _fmt(o.total_price),
            o.ticket,
            *legs,
            "live" if o.verified else "no",
        )
    console.print(t)
    for m in res.months:
        flag = "" if m.verified else " (estimate)"
        console.print(f"  {m.month}: from {_fmt(m.cheapest_total)}{flag}")
    if res.month_hint:
        console.print(f"[bold]{res.month_hint}[/bold]")
    console.print(f"live checks: {res.live_checks_used}/{res.live_checks_budget}")
    if res.options:
        console.print(f"book: {res.options[0].links['google_flights']}")
        for w in res.options[0].warnings:
            console.print(f"[yellow]! {w}[/yellow]")
    for n in res.notes:
        console.print(f"[dim]{n}[/dim]")


@app.command()
def explore(
    origin: str,
    window: Annotated[str | None, typer.Option(help="2027-03, 2027-03..2027-05.")] = None,
    nights: Annotated[str | None, typer.Option(help="7 or 5-9 (round trips).")] = None,
    max_price: Annotated[float | None, typer.Option(help="Only fares up to this.")] = None,
    country: Annotated[list[str] | None, typer.Option(help="Only these countries (TH).")] = None,
    exclude: Annotated[list[str] | None, typer.Option(help="Skip these countries.")] = None,
    one_way: Annotated[bool, typer.Option("--one-way", help="One-way fares.")] = False,
    limit: Annotated[int, typer.Option(help="Destinations to show.")] = 20,
    verify: Annotated[int, typer.Option(help="Live-check the first N.")] = 0,
    json_out: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
) -> None:
    """Cheapest destinations from ORIGIN (stored fares; flexible destination)."""
    from flexfare.api import InputError
    from flexfare.api import explore as run

    try:
        res = run(
            origin,
            window,
            nights,
            max_price=max_price,
            countries=country,
            exclude_countries=exclude,
            one_way=one_way,
            limit=limit,
            verify_top=verify,
        )
    except InputError as e:
        raise typer.BadParameter(str(e)) from e
    if json_out:
        print(res.model_dump_json(indent=1))
        return
    t = Table(
        title=f"Cheapest from {res.origin}  {res.window[0]}..{res.window[1]} ({res.currency})"
    )
    for c in ("city", "country", "price", "ticket", "dates", "nights", "stops", "live"):
        t.add_column(c)
    for d in res.destinations:
        when = f"{d.depart_date:%d %b}" + (f"-{d.return_date:%d %b}" if d.return_date else "")
        t.add_row(
            f"{d.city} ({d.code})",
            d.country or "",
            _fmt(d.price),
            d.ticket,
            when,
            str(d.nights or ""),
            "" if d.stops is None else str(d.stops),
            _fmt(d.live_price),
        )
    console.print(t)
    for n in res.notes:
        console.print(f"[dim]{n}[/dim]")


@app.command()
def check(
    legs: Annotated[
        list[str],
        typer.Argument(help="ORIGIN-DEST-YYYY-MM-DD[-YYYY-MM-DD return], e.g. ATH-BKK-2027-07-15"),
    ],
    json_out: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
) -> None:
    """Live-check specific flights."""
    from flexfare.api import InputError, check_trip

    reqs = []
    for spec in legs:
        m = re.fullmatch(r"(\w{3})-(\w{3})-(\d{4}-\d{2}-\d{2})(?:-(\d{4}-\d{2}-\d{2}))?", spec)
        if not m:
            raise typer.BadParameter(f"cannot read {spec!r}: use ATH-BKK-2027-07-15")
        reqs.append({"origin": m[1], "dest": m[2], "date": m[3], "return_date": m[4] or None})
    try:
        res = check_trip(reqs)
    except InputError as e:
        raise typer.BadParameter(str(e)) from e
    if json_out:
        print(res.model_dump_json(indent=1))
        return
    for r in res.legs:
        back = f" back {r.return_date}" if r.return_date else ""
        console.print(
            f"{r.origin}-{r.dest} {r.date}{back}: {_fmt(r.price)} {res.currency} "
            f"{r.carrier or ''} {r.depart_time or ''} {r.error or ''}"
        )
        for w in r.warnings:
            console.print(f"  [yellow]! {w}[/yellow]")
    console.print(f"total: {_fmt(res.total_price)} {res.currency}")
    for n in res.notes:
        console.print(f"[dim]{n}[/dim]")


watch_app = typer.Typer(help="Price watches: get told when a flexible trip gets cheap.")
app.add_typer(watch_app, name="watch")


def _print_watches(rows: list[dict]) -> None:
    t = Table(title="Price watches")
    for c in ("id", "route", "window", "nights", "target", "last", "lowest", "lowest dates"):
        t.add_column(c)
    for w in rows:
        dates = f"{w['best_depart']}..{w['best_return']}" if w["best_depart"] else ""
        t.add_row(
            str(w["id"]),
            f"{w['origin']}-{w['dest']}",
            w["window"] or "next 6 months",
            w["nights"] or "6-8",
            _fmt(w["target_price"]),
            _fmt(w["last_price"]),
            _fmt(w["best_price"]),
            dates,
        )
    console.print(t)


@watch_app.command("add")
def watch_add(
    origin: str,
    dest: str,
    window: Annotated[str | None, typer.Option(help="2027-03..2027-05, 'next 3 months'.")] = None,
    nights: Annotated[str | None, typer.Option(help="7 or 6-8.")] = None,
    target: Annotated[float | None, typer.Option(help="Alert at or under this price.")] = None,
) -> None:
    """Watch a flexible trip."""
    from flexfare.api import InputError, watches

    try:
        res = watches(
            "add", origin=origin, dest=dest, window=window, nights=nights, target_price=target
        )
    except InputError as e:
        raise typer.BadParameter(str(e)) from e
    _print_watches(res["watches"])


@watch_app.command("list")
def watch_list() -> None:
    """Show watches and their latest prices."""
    from flexfare.api import watches

    _print_watches(watches("list")["watches"])


@watch_app.command("remove")
def watch_remove(watch_id: int) -> None:
    """Stop a watch."""
    from flexfare.api import InputError, watches

    try:
        _print_watches(watches("remove", watch_id=watch_id)["watches"])
    except InputError as e:
        raise typer.BadParameter(str(e)) from e


@watch_app.command("run")
def watch_run(
    live: Annotated[int, typer.Option(help="Live checks per watch (0 = stored + history).")] = 0,
) -> None:
    """Re-check every watch; prints alerts (exit code 3 when there is an alert)."""
    from flexfare.api import watches

    res = watches("run", live_checks=live, log=lambda m: console.print(f"[dim]{m}[/dim]"))
    for a in res["alerts"]:
        console.print(f"[bold green]{a['kind'].upper()}[/bold green] {a['message']}")
    _print_watches(res["watches"])
    if res["alerts"]:
        raise typer.Exit(3)


@app.command()
def serve() -> None:
    """Run the MCP server on stdio (same as `flexfare-mcp`)."""
    from flexfare.mcp_server import main

    main()


def _today() -> date:  # pragma: no cover
    return date.today()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(app())
