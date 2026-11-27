import threading

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import build_router
from app.config import Settings, get_settings
from app.models import Market, RawPeriod, Security, ShareCount
from app.providers.base import FundamentalsProvider, ProviderError
from app.providers.dart import DartProvider
from app.providers.prices import YFinancePriceProvider
from app.service import StockService
from app.store import Store


class UnavailableFundamentals:
    """Placeholder until the DART / EDGAR providers are wired in."""

    def _fail(self):
        raise ProviderError("이 시장의 재무 데이터 제공자가 아직 연결되지 않았습니다.")

    def list_securities(self) -> list[Security]:
        self._fail()

    def raw_periods(self, sec: Security, since_year: int | None = None) -> list[RawPeriod]:
        self._fail()

    def share_counts(self, sec: Security, since_year: int | None = None) -> list[ShareCount]:
        self._fail()


def build_fundamentals(settings: Settings) -> dict[Market, FundamentalsProvider]:
    # The EDGAR task replaces the "US" placeholder.
    return {"KR": DartProvider(settings.dart_api_key), "US": UnavailableFundamentals()}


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
