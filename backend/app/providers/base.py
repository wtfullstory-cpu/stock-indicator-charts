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

    # since_year: 그 회계연도부터만 받는다. EDGAR는 한 번에 전체를 받으므로 이 인자를 무시한다.


class PriceProvider(Protocol):
    last_was_full: bool

    def prices(self, sec: Security, since: date | None) -> list[PriceBar]: ...
