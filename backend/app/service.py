import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from app.calc.indicators import INDICATORS, IndicatorMeta, available, compute
from app.calc.quarters import to_quarters
from app.models import Market, Security
from app.providers.base import FundamentalsProvider, PriceProvider, ProviderError
from app.store import Store, StoreClosed

UNKNOWN_ERROR = "데이터를 받는 중 알 수 없는 오류가 발생했습니다."
_REFRESH_AFTER = timedelta(hours=24)
# 마지막 시도(성공·실패 무관) 후 이 시간 안에는 다시 갱신하지 않는다.
_RETRY_AFTER = timedelta(minutes=10)
# 가장 최근 분기 결산일로부터 이 기간 안에는 요청 한도가 있는 제공자에게 새 분기를 묻지 않는다.
_PROBE_AFTER = timedelta(days=105)
_MARKETS: tuple[Market, ...] = ("KR", "US")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Status:
    loaded: bool
    refreshing: bool
    updated_at: datetime | None
    error: str | None


@dataclass(frozen=True)
class SeriesResult:
    dates: list[date]
    series: dict[str, list[float | None]]


def _message(exc: Exception) -> str:
    return str(exc) if isinstance(exc, ProviderError) else UNKNOWN_ERROR


class StockService:
    def __init__(
        self,
        store: Store,
        fundamentals: dict[Market, FundamentalsProvider],
        prices: PriceProvider,
        now: Callable[[], datetime] = utcnow,
    ):
        self._store = store
        self._fundamentals = fundamentals
        self._prices = prices
        self._now = now
        self._guard = threading.Lock()
        self._locks: dict[tuple[str, str], threading.Lock] = {}
        self._running: set[tuple[str, str]] = set()
        self._attempts: dict[tuple[str, str], datetime] = {}  # last fetch attempt (memory only)
        # probe date that last triggered a fundamentals fetch (memory only)
        self._probed: dict[tuple[str, str], date] = {}

    def set_fundamentals(self, fundamentals: dict[Market, FundamentalsProvider]) -> None:
        """Swap providers (e.g. after the user changed an API key) and forget failed attempts."""
        with self._guard:
            self._fundamentals = fundamentals
            self._attempts.clear()

    # --- search ---
    def _load_list(self, market: Market) -> str | None:
        """Fill an empty security list for `market`; return a notice on failure."""
        if self._store.securities_count(market) > 0:
            return None
        provider = self._fundamentals.get(market)
        if provider is None:
            return None
        try:
            self._store.replace_securities(market, provider.list_securities())
        except Exception as exc:  # noqa: BLE001 - never propagate provider failures
            return _message(exc)
        return None

    def search(self, q: str) -> tuple[list[Security], str | None]:
        notices: list[str] = []
        for market in _MARKETS:
            msg = self._load_list(market)
            if msg and msg not in notices:
                notices.append(msg)
        return self._store.search(q), (" ".join(notices) if notices else None)

    def get_security(self, market: Market, code: str) -> Security | None:
        sec = self._store.get_security(market, code)
        if sec is None and self._store.securities_count(market) == 0:
            self._load_list(market)
            sec = self._store.get_security(market, code)
        return sec

    # --- load / refresh ---
    def _lock_for(self, sec: Security) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault((sec.market, sec.code), threading.Lock())

    def _has_prices(self, sec: Security) -> bool:
        return bool(self._store.load_prices(sec))

    def ensure_loaded(self, sec: Security) -> None:
        if self._has_prices(sec):
            return
        with self._lock_for(sec):
            if self._has_prices(sec):
                return
            self._run_fetch(sec)

    def _needs_backfill(self, sec: Security) -> bool:
        """Periods stored by a build without cash flow: all operating_cash_flow are None."""
        if self._store.cash_flow_checked(sec):
            return False
        stored = self._store.load_raw_periods(sec)
        return bool(stored) and all(p.operating_cash_flow is None for p in stored)

    def needs_refresh(self, sec: Security) -> bool:
        now = self._now()
        with self._guard:
            tried = self._attempts.get((sec.market, sec.code))
        if tried is not None and now - tried < _RETRY_AFTER:
            return False
        at = self._store.fetch_state(sec).fetched_at
        return at is None or now - at > _REFRESH_AFTER or self._needs_backfill(sec)

    def refresh(self, sec: Security) -> None:
        lock = self._lock_for(sec)
        if not lock.acquire(blocking=False):
            return  # a load or refresh of this security is already running
        try:
            self._run_fetch(sec)
        finally:
            lock.release()

    def _run_fetch(self, sec: Security) -> None:
        key = (sec.market, sec.code)
        with self._guard:
            self._running.add(key)
            self._attempts[key] = self._now()
        try:
            self._fetch(sec)
        except StoreClosed:
            pass  # shutting down: drop the work without noise
        finally:
            with self._guard:
                self._running.discard(key)

    def _fundamentals_current(
        self, sec: Security, provider: FundamentalsProvider
    ) -> tuple[bool, date | None]:
        """True when a metered provider (one with `latest_period_end`) has nothing new to fetch.

        Saves its request quota: no fundamentals request within _PROBE_AFTER of the latest stored
        period_end; after that one cheap probe decides whether a new quarter exists. A probe date
        that already triggered a fetch (and still is not stored, e.g. an unemitted Q4) does not
        trigger another. Returns (skip, probe date to remember after a successful fetch).
        """
        probe = getattr(provider, "latest_period_end", None)
        if probe is None:
            return False, None
        stored = self._store.load_raw_periods(sec)
        if not stored:
            return False, None
        latest = max(p.period_end for p in stored)
        if self._now().date() - latest < _PROBE_AFTER:
            return True, None
        newest = probe(sec)
        if newest is None or newest <= latest or self._probed.get((sec.market, sec.code)) == newest:
            return True, None
        return False, newest

    def _fetch(self, sec: Security) -> None:
        store = self._store
        try:
            stored = store.load_prices(sec)
            # 마지막 저장일부터 다시 받는다: 장중에 받은 그날 값은 upsert로 덮어쓴다.
            since = stored[-1].day if stored else None
            bars, full = self._prices.prices(sec, since)
            store.save_prices(sec, bars, replace=full)

            provider = self._fundamentals[sec.market]
            backfill = self._needs_backfill(sec)
            if backfill:
                skip, probed = False, None  # full history, no probe, whatever the provider's quota rule
            else:
                skip, probed = self._fundamentals_current(sec, provider)
            if skip:
                store.set_fetch_ok(sec, self._now())
                return

            period_since = share_since = None
            if sec.market == "KR" and not backfill:
                years = [p.fiscal_year for p in store.load_raw_periods(sec)]
                period_since = max(years) if years else None
                share_years = [s.day.year for s in store.load_shares(sec)]
                share_since = max(share_years) if share_years else None
            store.save_raw_periods(sec, provider.raw_periods(sec, period_since))
            store.save_shares(sec, provider.share_counts(sec, share_since))
            with self._guard:
                if probed is not None:
                    self._probed[(sec.market, sec.code)] = probed
            store.set_cash_flow_checked(sec)
        except Exception as exc:  # noqa: BLE001 - recorded, never propagated
            store.set_fetch_error(sec, _message(exc))
            return
        store.set_fetch_ok(sec, self._now())

    # --- read side (store only) ---
    def status(self, sec: Security) -> Status:
        state = self._store.fetch_state(sec)
        with self._guard:
            refreshing = (sec.market, sec.code) in self._running
        return Status(
            loaded=self._has_prices(sec),
            refreshing=refreshing,
            updated_at=state.fetched_at,
            error=state.error,
        )

    def _shares_adjusted(self, sec: Security) -> bool:
        """True when the provider's share counts are already on today's (split-adjusted) basis."""
        return bool(getattr(self._fundamentals[sec.market], "shares_split_adjusted", False))

    def _inputs(self, sec: Security):
        quarters = to_quarters(self._store.load_raw_periods(sec))
        return quarters, self._store.load_prices(sec), self._store.load_shares(sec)

    def indicators(self, sec: Security) -> list[tuple[IndicatorMeta, bool]]:
        ok = available(*self._inputs(sec), shares_adjusted=self._shares_adjusted(sec))
        return [(m, m.id in ok) for m in INDICATORS]

    def series(
        self, sec: Security, ids: list[str], start: date | None, end: date | None = None
    ) -> SeriesResult:
        quarters, prices, shares = self._inputs(sec)
        dates, series = compute(
            ids, quarters, prices, shares, start, shares_adjusted=self._shares_adjusted(sec), end=end
        )
        return SeriesResult(dates, series)
