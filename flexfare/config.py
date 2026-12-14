"""Settings read from the environment (and a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _float(name: str, default: float) -> float:
    value = os.environ.get(name, "").strip()
    return float(value) if value else default


@dataclass(frozen=True)
class Settings:
    travelpayouts_token: str | None
    travelpayouts_marker: str | None
    serpapi_key: str | None
    db_path: Path
    currency: str
    live_min_interval: float
    live_max_interval: float

    @classmethod
    def load(cls, env_file: str | Path | None = None) -> Settings:
        load_dotenv(env_file or Path.cwd() / ".env", override=False)
        db = os.environ.get("FLEXFARE_DB", "").strip()
        return cls(
            travelpayouts_token=os.environ.get("TRAVELPAYOUTS_TOKEN", "").strip() or None,
            travelpayouts_marker=os.environ.get("TRAVELPAYOUTS_MARKER", "").strip() or None,
            serpapi_key=os.environ.get("SERPAPI_KEY", "").strip() or None,
            db_path=Path(db) if db else Path.home() / ".flexfare" / "flexfare.db",
            currency=(os.environ.get("FLEXFARE_CURRENCY", "").strip() or "EUR").upper(),
            live_min_interval=_float("FLEXFARE_LIVE_MIN_INTERVAL", 2.0),
            live_max_interval=_float("FLEXFARE_LIVE_MAX_INTERVAL", 4.0),
        )
