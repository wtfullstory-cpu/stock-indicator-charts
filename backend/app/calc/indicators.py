"""Daily indicator series from quarterly financials, prices and share counts.

Pure functions: no network, no DB. Quarterly figures take effect on their
filing date (`filed`), never on the period end, so no value looks ahead.
"""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from typing import Callable, Literal, NamedTuple

from app.models import PriceBar, Quarter, ShareCount

Unit = Literal["price", "ratio", "percent", "amount", "per_share"]


@dataclass(frozen=True)
class IndicatorMeta:
    id: str
    label: str
    unit: Unit


INDICATORS: list[IndicatorMeta] = [
    IndicatorMeta("price", "주가", "price"),
    IndicatorMeta("per", "PER", "ratio"),
    IndicatorMeta("pbr", "PBR", "ratio"),
    IndicatorMeta("psr", "PSR", "ratio"),
    IndicatorMeta("eps", "EPS", "per_share"),
    IndicatorMeta("bps", "BPS", "per_share"),
    IndicatorMeta("roe", "ROE", "percent"),
    IndicatorMeta("revenue", "매출액", "amount"),
    IndicatorMeta("operating_income", "영업이익", "amount"),
    IndicatorMeta("net_income", "순이익", "amount"),
    IndicatorMeta("op_margin", "영업이익률", "percent"),
    IndicatorMeta("debt_ratio", "부채비율", "percent"),
    IndicatorMeta("fcf", "FCF", "amount"),
]

_KNOWN_IDS = {m.id for m in INDICATORS}

# Adjacent quarters must be one quarter apart (days between period_end values).
_MIN_GAP_DAYS = 75
_MAX_GAP_DAYS = 105


class _Ttm(NamedTuple):
    revenue: float | None
    operating_income: float | None
    net_income: float | None
    operating_cash_flow: float | None
    capex: float | None
    ready: date  # latest `filed` among the four quarters


class _Ctx(NamedTuple):
    """Everything needed to evaluate one indicator on one day."""

    close_adj: float | None  # None when the bar's price is not positive
    quarter: Quarter | None
    ttm: _Ttm | None
    adj_shares: float | None
    market_cap: float | None


def _div(num: float | None, den: float | None) -> float | None:
    if num is None or den is None or den == 0:
        return None
    return num / den


def _pct(num: float | None, den: float | None) -> float | None:
    if num is None or den is None or den == 0:
        return None
    return num * 100 / den


def _ttm_sum(quarters: list[Quarter], field: str) -> float | None:
    total = 0.0
    for q in quarters:
        v = getattr(q, field)
        if v is None:
            return None
        total += v
    return total


def _build_ttms(quarters: list[Quarter]) -> list[_Ttm | None]:
    """TTM per quarter (index-aligned with `quarters`, sorted by period_end)."""
    out: list[_Ttm | None] = [None] * len(quarters)
    for i in range(3, len(quarters)):
        window = quarters[i - 3 : i + 1]
        contiguous = all(
            _MIN_GAP_DAYS <= (b.period_end - a.period_end).days <= _MAX_GAP_DAYS
            for a, b in zip(window, window[1:])
        )
        if not contiguous:
            continue
        out[i] = _Ttm(
            revenue=_ttm_sum(window, "revenue"),
            operating_income=_ttm_sum(window, "operating_income"),
            net_income=_ttm_sum(window, "net_income"),
            operating_cash_flow=_ttm_sum(window, "operating_cash_flow"),
            capex=_ttm_sum(window, "capex"),
            ready=max(q.filed for q in window),
        )
    return out


def _adjusted_share_counts(
    shares: list[ShareCount], prices: list[PriceBar], already_adjusted: bool = False
) -> list[float | None]:
    """shares x factor(ShareCount.day), factor = close_raw / close_adj of the
    nearest bar on or before that day. A share count dated before the first bar
    uses the first bar (the earliest factor known). With already_adjusted the counts
    are on today's share basis (e.g. Alpha Vantage) and are used as they are."""
    if already_adjusted:
        return [sc.shares for sc in shares]
    price_days = [p.day for p in prices]
    out: list[float | None] = []
    for sc in shares:
        idx = max(bisect_right(price_days, sc.day) - 1, 0)
        bar = prices[idx]
        if bar.close_adj <= 0 or bar.close_raw <= 0:
            out.append(None)
        else:
            out.append(sc.shares * (bar.close_raw / bar.close_adj))
    return out


def _price(c: _Ctx) -> float | None:
    return c.close_adj


def _per(c: _Ctx) -> float | None:
    ni = c.ttm.net_income if c.ttm else None
    if ni is None or ni <= 0:
        return None
    return _div(c.market_cap, ni)


def _pbr(c: _Ctx) -> float | None:
    eq = c.quarter.equity if c.quarter else None
    if eq is None or eq <= 0:
        return None
    return _div(c.market_cap, eq)


def _psr(c: _Ctx) -> float | None:
    return _div(c.market_cap, c.ttm.revenue if c.ttm else None)


def _eps(c: _Ctx) -> float | None:
    return _div(c.ttm.net_income if c.ttm else None, c.adj_shares)


def _bps(c: _Ctx) -> float | None:
    return _div(c.quarter.equity if c.quarter else None, c.adj_shares)


def _roe(c: _Ctx) -> float | None:
    eq = c.quarter.equity if c.quarter else None
    if eq is None or eq <= 0:
        return None
    return _pct(c.ttm.net_income if c.ttm else None, eq)


def _revenue(c: _Ctx) -> float | None:
    return c.ttm.revenue if c.ttm else None


def _operating_income(c: _Ctx) -> float | None:
    return c.ttm.operating_income if c.ttm else None


def _net_income(c: _Ctx) -> float | None:
    return c.ttm.net_income if c.ttm else None


def _op_margin(c: _Ctx) -> float | None:
    if c.ttm is None:
        return None
    return _pct(c.ttm.operating_income, c.ttm.revenue)


def _debt_ratio(c: _Ctx) -> float | None:
    if c.quarter is None:
        return None
    te = c.quarter.total_equity
    if te is None or te <= 0:
        return None
    return _pct(c.quarter.total_liabilities, te)


def _fcf(c: _Ctx) -> float | None:
    if c.ttm is None or c.ttm.operating_cash_flow is None or c.ttm.capex is None:
        return None
    return c.ttm.operating_cash_flow - c.ttm.capex


_FUNCS: dict[str, Callable[[_Ctx], float | None]] = {
    "price": _price,
    "per": _per,
    "pbr": _pbr,
    "psr": _psr,
    "eps": _eps,
    "bps": _bps,
    "roe": _roe,
    "revenue": _revenue,
    "operating_income": _operating_income,
    "net_income": _net_income,
    "op_margin": _op_margin,
    "debt_ratio": _debt_ratio,
    "fcf": _fcf,
}


def compute(
    ids: list[str],
    quarters: list[Quarter],
    prices: list[PriceBar],
    shares: list[ShareCount],
    start: date | None = None,
    shares_adjusted: bool = False,
    end: date | None = None,
) -> tuple[list[date], dict[str, list[float | None]]]:
    ids = list(dict.fromkeys(ids))
    unknown = [i for i in ids if i not in _KNOWN_IDS]
    if unknown:
        raise ValueError(f"unknown indicator id: {unknown[0]}")

    bars = sorted(prices, key=lambda p: p.day)
    series: dict[str, list[float | None]] = {i: [] for i in ids}
    dates: list[date] = []
    if not bars:
        return dates, series

    qs = sorted(quarters, key=lambda q: q.period_end)
    ttms = _build_ttms(qs)
    # Visit quarters in filing order; the applicable one is the filed-so-far
    # quarter with the latest period_end (an older quarter filed late never
    # displaces a newer one).
    by_filed = sorted(range(len(qs)), key=lambda i: qs[i].filed)
    scs = sorted(shares, key=lambda s: s.day)
    adj_scs = _adjusted_share_counts(scs, bars, shares_adjusted)

    funcs = [(i, _FUNCS[i]) for i in ids]
    qi = -1  # index into qs of the applicable quarter
    fp = 0  # pointer into by_filed
    si = -1  # index of the applicable share count

    for bar in bars:
        d = bar.day
        if end is not None and d > end:
            break
        while fp < len(by_filed) and qs[by_filed[fp]].filed <= d:
            qi = max(qi, by_filed[fp])
            fp += 1
        while si + 1 < len(scs) and scs[si + 1].day <= d:
            si += 1
        if start is not None and d < start:
            continue

        quarter = qs[qi] if qi >= 0 else None
        ttm = ttms[qi] if qi >= 0 else None
        if ttm is not None and ttm.ready > d:
            ttm = None  # one of the four quarters was not yet filed
        adj_shares = adj_scs[si] if si >= 0 else None
        if adj_shares is not None and adj_shares <= 0:
            adj_shares = None
        close_adj = bar.close_adj if bar.close_adj > 0 else None
        market_cap = (
            None if adj_shares is None or close_adj is None else close_adj * adj_shares
        )

        ctx = _Ctx(close_adj, quarter, ttm, adj_shares, market_cap)
        dates.append(d)
        for id_, fn in funcs:
            series[id_].append(fn(ctx))

    return dates, series


def available(
    quarters: list[Quarter],
    prices: list[PriceBar],
    shares: list[ShareCount],
    shares_adjusted: bool = False,
) -> set[str]:
    ids = [m.id for m in INDICATORS]
    _, series = compute(ids, quarters, prices, shares, shares_adjusted=shares_adjusted)
    return {i for i, values in series.items() if any(v is not None for v in values)}
