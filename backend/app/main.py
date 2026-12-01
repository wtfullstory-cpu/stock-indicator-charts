import logging
import threading
from pathlib import Path
from typing import Callable, Iterable

from fastapi import BackgroundTasks, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import build_router, build_settings_router
from app.config import Settings, get_settings
from app.guard import DEV_HOSTS, LocalGuardMiddleware
from app.keys import KeyringStore, KeyStore, resolve_keys
from app.models import Market
from app.providers.alphavantage import AlphaVantageProvider
from app.providers.base import FundamentalsProvider
from app.providers.dart import DartProvider
from app.providers.prices import YFinancePriceProvider
from app.service import StockService
from app.store import Store
from app.web import mount_web

log = logging.getLogger(__name__)


def build_fundamentals(keys: dict[str, str | None]) -> dict[Market, FundamentalsProvider]:
    return {
        "KR": DartProvider(keys.get("dart")),
        "US": AlphaVantageProvider(keys.get("alphavantage")),
    }


def create_app(
    service: StockService | None = None,
    *,
    key_store: KeyStore | None = None,
    settings: Settings | None = None,
    make_fundamentals=build_fundamentals,
    packaged: bool = False,
    allowed_hosts: Iterable[str] | None = None,
    static_dir: Path | None = None,
    shutdown: Callable[[], None] | None = None,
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
                    holder["service"] = StockService(
                        Store(cfg.db_path),
                        make_fundamentals(resolve_keys(cfg, get_store())),
                        YFinancePriceProvider(),
                    )
        return holder["service"]

    docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if packaged else {}
    app = FastAPI(title="stock-indicator-charts", **docs)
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
    if shutdown is not None:

        fired = threading.Event()

        def run_shutdown() -> None:
            if fired.is_set():
                return
            fired.set()
            try:
                shutdown()
            except Exception:
                log.exception("shutdown callback failed")

        @app.post("/api/shutdown")
        def shutdown_route(background: BackgroundTasks):
            background.add_task(run_shutdown)
            return {"ok": True}

    def close_store() -> None:
        svc = holder["service"]
        store = getattr(svc, "store", None) or getattr(svc, "_store", None)
        if store is not None and hasattr(store, "close"):
            store.close()

    app.router.on_shutdown.append(close_store)

    if static_dir is not None:
        mount_web(app, static_dir)
    if allowed_hosts is not None:
        app.add_middleware(LocalGuardMiddleware, allowed_hosts=tuple(allowed_hosts))
    return app


app = create_app(allowed_hosts=DEV_HOSTS)
