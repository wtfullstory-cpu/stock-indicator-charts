import threading
from dataclasses import replace

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import build_router, build_settings_router
from app.config import Settings, get_settings
from app.keys import KeyringStore, KeyStore, resolve_keys
from app.models import Market
from app.providers.alphavantage import AlphaVantageProvider
from app.providers.base import FundamentalsProvider
from app.providers.dart import DartProvider
from app.providers.prices import YFinancePriceProvider
from app.service import StockService
from app.store import Store


def build_fundamentals(keys: dict[str, str | None]) -> dict[Market, FundamentalsProvider]:
    return {
        "KR": DartProvider(keys.get("dart")),
        "US": AlphaVantageProvider(keys.get("alphavantage")),
    }


def build_service(settings: Settings, make_fundamentals=build_fundamentals) -> StockService:
    """Providers are built from the key fields of `settings` (already resolved by the caller)."""
    keys = {"dart": settings.dart_api_key, "alphavantage": settings.alphavantage_api_key}
    return StockService(
        Store(settings.db_path),
        make_fundamentals(keys),
        YFinancePriceProvider(),
    )


def create_app(
    service: StockService | None = None,
    *,
    key_store: KeyStore | None = None,
    settings: Settings | None = None,
    make_fundamentals=build_fundamentals,
    packaged: bool = False,
) -> FastAPI:
    holder = {"service": service, "store": key_store, "settings": settings}
    lock = threading.RLock()

    def get_store() -> KeyStore:
        if holder["store"] is None:
            with lock:
                if holder["store"] is None:
                    holder["store"] = KeyringStore()
        return holder["store"]

    def current_settings() -> Settings:
        if holder["settings"] is None:
            with lock:
                if holder["settings"] is None:
                    holder["settings"] = get_settings()
        return holder["settings"]

    def get_service() -> StockService:
        if holder["service"] is None:
            with lock:
                if holder["service"] is None:
                    cfg = current_settings()
                    keys = resolve_keys(cfg, get_store())
                    resolved = replace(
                        cfg, dart_api_key=keys["dart"], alphavantage_api_key=keys["alphavantage"]
                    )
                    if make_fundamentals is build_fundamentals:
                        holder["service"] = build_service(resolved)
                    else:
                        holder["service"] = build_service(resolved, make_fundamentals)
        return holder["service"]

    app = FastAPI(title="stock-indicator-charts")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    app.include_router(build_router(get_service))
    app.include_router(
        build_settings_router(get_service, get_store, current_settings, make_fundamentals, packaged)
    )
    return app


app = create_app()
