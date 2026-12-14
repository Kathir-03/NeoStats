"""Centralized configuration, constants, and path resolution for RideWise Assist."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

UTC_TZ = timezone.utc
IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")

# Policy v2 applies to bookings made on or after 1 July 2026, 00:00 IST (2026-06-30 18:30:00 UTC)
POLICY_V2_CUTOFF_IST = datetime(2026, 7, 1, 0, 0, 0, tzinfo=IST_TZ)
POLICY_V2_CUTOFF_UTC = POLICY_V2_CUTOFF_IST.astimezone(UTC_TZ)

GST_RATE = 0.18
LOW_BATTERY_THRESHOLD_PCT = 10
LOW_BATTERY_FEE_INR = 150.0
GOLD_GRACE_MINUTES = 30
LATE_FEE_MULTIPLIER = 1.5
SQL_MAX_ROWS = 200


def resolve_db_path() -> Path:
    """Resolve ridewise.db from DB_PATH env var or standard project locations."""
    env_path = os.getenv("DB_PATH", "").strip()
    candidates = []
    if env_path:
        p = Path(env_path)
        candidates.append(p if p.is_absolute() else PROJECT_ROOT / p)

    candidates.extend([
        PROJECT_ROOT / "ridewise.db",
        PROJECT_ROOT / "src" / "ridewise.db",
        PROJECT_ROOT / "data" / "ridewise.db",
        PROJECT_ROOT / "Neostats Hackathon AI Usecase 6" / "Neostats Hackathon AI Usecase" / "ridewise.db",
    ])

    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()

    raise FileNotFoundError(
        "Could not locate ridewise.db. Place it in the project root or set DB_PATH in .env."
    )


@dataclass(frozen=True)
class Settings:
    """Application runtime settings loaded from environment variables."""

    openai_api_key: str
    openai_base_url: str | None
    openai_model: str
    db_path: Path


def get_settings(require_api_key: bool = True) -> Settings:
    """Load and validate runtime settings."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if require_api_key and not api_key:
        raise ValueError(
            "OPENAI_API_KEY is missing. Copy .env.example to .env and set your NeoStats API key."
        )

    base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
    model = os.getenv("OPENAI_MODEL", "gpt-6-luna").strip() or "gpt-6-luna"
    return Settings(
        openai_api_key=api_key,
        openai_base_url=base_url,
        openai_model=model,
        db_path=resolve_db_path(),
    )
