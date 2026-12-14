"""Date optimisation for one destination (F1 + the smart live budget of F2).

Pure functions on plain data: no network, no database. Ported to Rust later if needed.

Idea:
- Every departure day of each direction has either a *known* price (live check, stored
  Travelpayouts price, or an older price from our own history) or an *estimate* made from
  known prices on nearby days. Each has an uncertainty (sigma, in currency units).
- Trip pairs (out, back) with nights in range get total = out + back and
  sigma = sqrt(sigma_out^2 + sigma_back^2).
- The next live check goes to the leg of the pair with the lowest optimistic total
  (total - z*sigma) that is not yet checked live: cheap OR uncertain dates get checked,
  like Bayesian optimisation over the date grid.
- Stop when no unchecked pair could plausibly beat the best fully checked pair.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

# Relative uncertainty of a known price, by kind. "stored" was measured in F0:
# Travelpayouts vs live, median gap ~4 %.
KIND_SIGMA = {"live": 0.01, "stored": 0.06, "history": 0.05}
HISTORY_SIGMA_PER_DAY = 0.01  # older history = less certain
NEIGHBOUR_RADIUS = 10  # days used to estimate a day without a price
DIST_SIGMA = 0.03  # extra relative uncertainty per day away from the nearest known price
FAR_SIGMA = 0.35  # no known price within the radius: very uncertain


@dataclass(frozen=True)
class PricePoint:
    price: float  # math.inf = checked, no flights that day
    kind: str  # "live" | "stored" | "history"
    age_days: float | None = 0.0  # None = unknown (stored prices without a "seen at" time)

    @property
    def sigma_rel(self) -> float:
        base = KIND_SIGMA.get(self.kind, 0.1)
        if self.kind == "history" and self.age_days:
            base += HISTORY_SIGMA_PER_DAY * self.age_days
        return base


@dataclass(frozen=True)
class DayEstimate:
    day: date
    price: float
    sigma: float
    known: PricePoint | None = None  # set when the price itself is known (not estimated)

    @property
    def is_live(self) -> bool:
        return self.known is not None and self.known.kind == "live"

    @property
    def kind(self) -> str:
        return self.known.kind if self.known else "estimate"


def estimate_days(days: Iterable[date], known: dict[date, PricePoint]) -> dict[date, DayEstimate]:
    """Price estimate for every day. Days known to have no flights are left out."""
    finite = {d: p for d, p in known.items() if math.isfinite(p.price)}
    overall = median(p.price for p in finite.values()) if finite else None
    out: dict[date, DayEstimate] = {}
    for d in days:
        p = known.get(d)
        if p is not None:
            if math.isfinite(p.price):
                out[d] = DayEstimate(d, p.price, p.price * p.sigma_rel, p)
            continue
        if overall is None:
            continue
        num = den = 0.0
        nearest = None
        for k in range(1, NEIGHBOUR_RADIUS + 1):
            for nd in (d - timedelta(days=k), d + timedelta(days=k)):
                q = finite.get(nd)
                if q is None:
                    continue
                nearest = k if nearest is None else nearest
                w = 1.0 / ((1 + k) ** 2 * (1 + q.sigma_rel * 10))
                num += w * q.price
                den += w
        if den:
            price = num / den
            rel = DIST_SIGMA * nearest + 0.03
        else:
            price, rel = overall, FAR_SIGMA
        out[d] = DayEstimate(d, price, price * rel, None)
    return out


@dataclass(frozen=True)
class Pair:
    out: DayEstimate
    back: DayEstimate
    penalty: float = 0.0

    @property
    def nights(self) -> int:
        return (self.back.day - self.out.day).days

    @property
    def total(self) -> float:
        return self.out.price + self.back.price + self.penalty

    @property
    def sigma(self) -> float:
        return math.hypot(self.out.sigma, self.back.sigma)

    @property
    def verified(self) -> bool:
        return self.out.is_live and self.back.is_live

    def optimistic(self, z: float = 1.0) -> float:
        return self.total - z * self.sigma


def make_pairs(
    out_est: dict[date, DayEstimate],
    back_est: dict[date, DayEstimate],
    nights: tuple[int, int],
    out_days: Iterable[date] | None = None,
    penalty: Callable[[date, date], float] | None = None,
) -> list[Pair]:
    """All (out, back) pairs with nights in [min, max], cheapest first."""
    lo, hi = nights
    pairs = []
    for d in out_days if out_days is not None else out_est:
        o = out_est.get(d)
        if o is None:
            continue
        for n in range(lo, hi + 1):
            b = back_est.get(d + timedelta(days=n))
            if b is not None:
                pairs.append(Pair(o, b, penalty(d, b.day) if penalty else 0.0))
    pairs.sort(key=lambda p: (p.total, p.out.day))
    return pairs


@dataclass(frozen=True)
class Check:
    direction: str  # "out" | "back"
    day: date
    reason: str


def next_checks(pairs: list[Pair], n: int = 1, z: float = 1.0) -> list[Check]:
    """The next live checks: legs of the most promising pairs that are not live yet.

    Returns nothing when no unchecked pair can plausibly beat the best verified pair.
    """
    best_verified = min((p.total for p in pairs if p.verified), default=math.inf)
    chosen: list[Check] = []
    seen: set[tuple[str, date]] = set()
    for p in sorted(pairs, key=lambda p: p.optimistic(z)):
        if len(chosen) >= n:
            break
        if p.verified:
            continue
        if p.optimistic(z) >= best_verified:
            break
        # check the leg with more uncertainty first
        legs = sorted([("out", p.out), ("back", p.back)], key=lambda t: t[1].sigma, reverse=True)
        for direction, est in legs:
            if est.is_live or (direction, est.day) in seen:
                continue
            reason = "estimated" if est.known is None else f"{est.kind} price"
            chosen.append(Check(direction, est.day, reason))
            seen.add((direction, est.day))
            break
    return chosen


def spread_sample(days: list[date], known: Iterable[date], k: int) -> list[date]:
    """Up to k days spread evenly over `days`, preferring days far from any known day."""
    if k <= 0 or not days:
        return []
    known = set(known)
    step = max(1, len(days) // k)
    picks = []
    for i in range(step // 2, len(days), step):
        d = days[i]
        if all(abs((d - kd).days) > step // 2 for kd in known):
            picks.append(d)
    return picks[:k]


@dataclass
class MonthBest:
    month: str
    total: float
    pair: Pair


def best_per_month(pairs: list[Pair]) -> list[MonthBest]:
    best: dict[str, Pair] = {}
    for p in pairs:
        m = f"{p.out.day:%Y-%m}"
        if m not in best or p.total < best[m].total:
            best[m] = p
    return [MonthBest(m, p.total, p) for m, p in sorted(best.items())]


def month_hint(months: list[MonthBest], currency: str) -> str | None:
    """'2027-09 is 28% cheaper than 2027-08 (EUR 645 vs 896).' when months differ a lot."""
    if len(months) < 2:
        return None
    ranked = sorted(months, key=lambda m: m.total)
    cheap, dear = ranked[0], ranked[-1]
    if dear.total <= 0 or cheap.total >= dear.total * 0.95:
        return "Prices are similar across the months searched (within 5%)."
    pct = round(100 * (1 - cheap.total / dear.total))
    hint = (
        f"{cheap.month} is the cheapest month: {pct}% cheaper than {dear.month} "
        f"({currency} {cheap.total:.0f} vs {dear.total:.0f})."
    )
    guessed = [m.month for m in (cheap, dear) if not m.pair.verified]
    if guessed:
        hint += f" Not checked live for {' and '.join(guessed)}: treat as a rough estimate."
    return hint


def diverse_top(pairs: list[Pair], k: int, min_gap_days: int = 3) -> list[Pair]:
    """Top k pairs, skipping ones whose outbound is within `min_gap_days` of an
    already chosen one, so results show real alternatives rather than one week shifted
    by a day. Falls back to near-duplicates when there are not enough options."""
    chosen: list[Pair] = []
    for p in pairs:
        if all(abs((p.out.day - c.out.day).days) >= min_gap_days for c in chosen):
            chosen.append(p)
        if len(chosen) == k:
            return chosen
    for p in pairs:
        if len(chosen) == k:
            break
        if p not in chosen:
            chosen.append(p)
    return chosen
