from datetime import date
from typing import Protocol

from app.models import PriceBar, RawPeriod, Security, ShareCount


class ProviderError(Exception):
    """메시지는 사용자에게 보여줄 한국어 문장."""


class FundamentalsProvider(Protocol):
    def list_securities(self) -> list[Security]: ...

    def raw_periods(
        self, sec: Security, since_year: int | None = None
    ) -> list[RawPeriod]: ...

    def share_counts(
        self, sec: Security, since_year: int | None = None
    ) -> list[ShareCount]: ...

    # since_year: 그 회계연도부터만 받는다. Alpha Vantage는 한 번에 전체를 받으므로 이 인자를 무시한다.
    # 요청 한도가 있는 제공자는 latest_period_end(sec) -> date | None도 제공한다(service가 getattr로 확인).


class PriceProvider(Protocol):
    def prices(
        self, sec: Security, since: date | None
    ) -> tuple[list[PriceBar], bool]: ...

    # 반환값 (bars, full): full이면 bars가 전체 이력이므로 저장된 주가를 모두 바꿔야 한다.
    # False면 since부터의 증분이다.
