import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    dart_api_key: str | None
    alphavantage_api_key: str | None
    sec_contact_email: str | None
    db_path: Path


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def load_settings(env_file: Path) -> Settings:
    """Read settings from process env, falling back to env_file. Blank means None."""
    file_values = dotenv_values(env_file) if Path(env_file).is_file() else {}

    def get(key: str) -> str | None:
        return _clean(os.environ.get(key)) or _clean(file_values.get(key))

    return Settings(
        dart_api_key=get("DART_API_KEY"),
        alphavantage_api_key=get("ALPHAVANTAGE_API_KEY"),
        sec_contact_email=get("SEC_CONTACT_EMAIL"),
        db_path=REPO_ROOT / "data" / "stocks.db",
    )


def get_settings() -> Settings:
    return load_settings(env_file=REPO_ROOT / ".env")
