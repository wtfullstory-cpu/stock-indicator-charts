import threading

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import build_router
from app.config import Settings, get_settings
from app.models import Market
from app.providers.alphavantage import AlphaVantageProvider
from app.providers.base import FundamentalsProvider
from app.providers.dart import DartProvider
from app.providers.prices import YFinancePriceProvider
from app.service import StockService
from app.store import Store


def build_fundamentals(settings: Settings) -> dict[Market, FundamentalsProvider]:
    return {
        "KR": DartProvider(settings.dart_api_key),
        "US": AlphaVantageProvider(settings.alphavantage_api_key),
    }


def build_service(settings: Settings) -> StockService:
    return StockService(
        Store(settings.db_path),
        build_fundamentals(settings),
        YFinancePriceProvider(),
    )


def create_app(service: StockService | None = None) -> FastAPI:
    holder = {"service": service}
    lock = threading.Lock()

    def get_service() -> StockService:
        if holder["service"] is None:
            with lock:
                if holder["service"] is None:
                    holder["service"] = build_service(get_settings())
        return holder["service"]

    app = FastAPI(title="stock-indicator-charts")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    app.include_router(build_router(get_service))
    return app


app = create_app()
