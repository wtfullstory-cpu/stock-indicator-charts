import os
import sys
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


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def user_data_dir() -> Path:
    override = _clean(os.environ.get("SIC_DATA_DIR"))
    if override:
        path = Path(override)
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "StockIndicatorCharts"
    elif sys.platform == "win32":
        appdata = _clean(os.environ.get("APPDATA"))
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        path = base / "StockIndicatorCharts"
    else:
        path = Path.home() / ".local" / "share" / "StockIndicatorCharts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_settings(env_file: Path | None, db_path: Path | None = None) -> Settings:
    """Read settings from process env, falling back to env_file. Blank means None."""
    file_values = dotenv_values(env_file) if env_file is not None and Path(env_file).is_file() else {}

    def get(key: str) -> str | None:
        return _clean(os.environ.get(key)) or _clean(file_values.get(key))

    return Settings(
        dart_api_key=get("DART_API_KEY"),
        alphavantage_api_key=get("ALPHAVANTAGE_API_KEY"),
        sec_contact_email=get("SEC_CONTACT_EMAIL"),
        db_path=db_path or REPO_ROOT / "data" / "stocks.db",
    )


def get_settings() -> Settings:
    if is_frozen():
        return load_settings(env_file=None, db_path=user_data_dir() / "stocks.db")
    return load_settings(env_file=REPO_ROOT / ".env")
