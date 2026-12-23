"""Settings from the environment. Demo mode needs none of them."""

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

from backend.errors import ConfigError

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    live: bool
    gemini_api_key: str
    gemini_model: str
    embedding_model: str
    pinecone_api_key: str
    pinecone_index: str
    pinecone_dimensions: int
    smtp_server: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    timezone: str
    max_threads: int
    meeting_minutes: int
    days_ahead: int
    target_language: str
    memory_path: Path


def _int(env, name, default, low, high):
    raw = env.get(name) or str(default)
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}.") from None
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}, got {value}.")
    return value


def load_settings(env=None) -> Settings:
    """Build settings from `env`, or from `.env` plus the process environment."""
    if env is None:
        load_dotenv(ROOT / ".env")
        env = os.environ

    mode = (env.get("APP_MODE") or "demo").strip().lower()
    if mode not in ("demo", "live"):
        raise ConfigError(f"APP_MODE must be 'demo' or 'live', got {mode!r}.")
    live = mode == "live"

    key = env.get("GEMINI_API_KEY", "")
    if live and not key:
        raise ConfigError("APP_MODE=live needs GEMINI_API_KEY. Add it to .env, or use APP_MODE=demo.")

    timezone = env.get("TIMEZONE") or "UTC"
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"TIMEZONE {timezone!r} is not an IANA name such as 'Asia/Kolkata'.") from None

    return Settings(
        live=live,
        gemini_api_key=key,
        gemini_model=env.get("GEMINI_MODEL") or "gemini-3.8-flash",
        embedding_model=env.get("EMBEDDING_MODEL") or "gemini-embedding-2",
        pinecone_api_key=env.get("PINECONE_API_KEY", ""),
        pinecone_index=env.get("PINECONE_INDEX", ""),
        pinecone_dimensions=_int(env, "PINECONE_DIMENSIONS", 1024, 128, 3072),
        smtp_server=env.get("SMTP_SERVER") or "smtp.gmail.com",
        smtp_port=_int(env, "SMTP_PORT", 587, 1, 65535),
        smtp_username=env.get("SMTP_USERNAME", ""),
        smtp_password=env.get("SMTP_PASSWORD", ""),
        timezone=timezone,
        max_threads=_int(env, "MAX_THREADS_TO_FETCH", 10, 1, 100),
        meeting_minutes=_int(env, "MEETING_DURATION_MINUTES", 30, 15, 480),
        days_ahead=_int(env, "DAYS_AHEAD_FOR_SCHEDULING", 7, 1, 30),
        target_language=(env.get("DEFAULT_TARGET_LANGUAGE") or "en").lower(),
        memory_path=ROOT / "data" / "style_memory.json",
    )
