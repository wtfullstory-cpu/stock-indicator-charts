from dataclasses import dataclass
from datetime import date
from typing import Literal

Market = Literal["KR", "US"]


@dataclass(frozen=True)
class Security:
    market: Market
    code: str  # KR 6-digit code / US uppercase ticker
    name: str
    currency: str
    provider_id: str  # DART corp_code / SEC CIK (10 digits)


@dataclass(frozen=True)
class RawPeriod:
    fiscal_year: int
    kind: Literal["Q1", "Q2", "Q3", "FY"]
    period_end: date
    filed: date
    revenue: float | None
    operating_income: float | None
    net_income: float | None
    equity: float | None
    total_equity: float | None
    total_liabilities: float | None
    operating_cash_flow: float | None = None
    capex: float | None = None


@dataclass(frozen=True)
class Quarter:
    period_end: date
    filed: date
    revenue: float | None
    operating_income: float | None
    net_income: float | None
    equity: float | None
    total_equity: float | None
    total_liabilities: float | None
    operating_cash_flow: float | None = None
    capex: float | None = None
    operating_cash_flow: float | None = None
    capex: float | None = None


@dataclass(frozen=True)
class PriceBar:
    day: date
    close_adj: float
    close_raw: float


@dataclass(frozen=True)
class ShareCount:
    day: date
    shares: float
