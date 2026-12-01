import threading
import time
from datetime import date, datetime, timedelta, timezone

from app.calc.indicators import compute
from app.calc.quarters import to_quarters
from app.models import PriceBar, RawPeriod, Security, ShareCount
from app.providers.base import ProviderError
from app.service import StockService, UNKNOWN_ERROR
from app.store import Store

SS = Security("KR", "005930", "삼성전자", "KRW", "1")
AAPL = Security("US", "AAPL", "Apple Inc.", "USD", "2")
T0 = datetime(2024, 6, 1, tzinfo=timezone.utc)


def bars(start=date(2023, 1, 2), n=500):
    return [PriceBar(start + timedelta(days=i), 100.0 + i, 100.0 + i) for i in range(n)]


def periods():
    out = []
    for i, (y, k, pe) in enumerate(
        [(2022, "Q1", date(2022, 3, 31)), (2022, "Q2", date(2022, 6, 30)),
         (2022, "Q3", date(2022, 9, 30)), (2022, "Q4", date(2022, 12, 31))]
    ):
        kind = "FY" if k == "Q4" else k
        out.append(RawPeriod(y, kind, pe, pe + timedelta(days=40), 100.0 * (i + 1), 10.0, 5.0, 50.0, 60.0, 30.0))
    # FY must be cumulative: make it the sum of year so Q4 standalone is valid
    return out


class FakeFund:
    def __init__(self, error=None, raw=None, shares=None, delay=0.0, kind="KR"):
        self.error, self.delay, self.kind = error, delay, kind
        self.raw = periods() if raw is None else raw
        self.shares = [ShareCount(date(2022, 1, 3), 1000.0)] if shares is None else shares
        self.calls = []
        self.listed = 0
        self.list_error = None

    def list_securities(self):
        self.listed += 1
        if self.list_error:
            raise self.list_error
        return [SS] if self.kind == "KR" else [AAPL]

    def raw_periods(self, sec, since_year=None):
        self.calls.append(("raw", since_year))
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return self.raw

    def share_counts(self, sec, since_year=None):
        self.calls.append(("shares", since_year))
        if self.error:
            raise self.error
        return self.shares


class FakePrices:
    """PriceProvider fake: prices() -> (bars, full); full is the constructor flag."""

    def __init__(self, data=None, error=None, full=True, delay=0.0):
        self.data = bars() if data is None else data
        self.error, self.full, self.delay = error, full, delay
        self.calls = []

    def prices(self, sec, since):
        self.calls.append(since)
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return [b for b in self.data if since is None or b.day >= since], self.full


def make(fund=None, prices=None, now=lambda: T0):
    store = Store(":memory:")
    fund = fund or FakeFund()
    prices = prices or FakePrices()
    svc = StockService(store, {"KR": fund, "US": FakeFund(kind="US")}, prices, now=now)
    return svc, store, fund, prices


def test_first_load_stores_everything_and_series_matches_compute():
    svc, store, fund, prices = make()
    svc.ensure_loaded(SS)
    assert len(store.load_prices(SS)) == 500
    assert store.load_raw_periods(SS) and store.load_shares(SS)
    assert prices.calls == [None] and fund.calls == [("raw", None), ("shares", None)]
    st = svc.status(SS)
    assert st.loaded and not st.refreshing and st.error is None and st.updated_at == T0
    res = svc.series(SS, ["price", "revenue"], None)
    d, s = compute(["price", "revenue"], to_quarters(store.load_raw_periods(SS)),
                   store.load_prices(SS), store.load_shares(SS))
    assert res.dates == d and res.series == s


def test_loaded_security_makes_no_provider_calls_for_series():
    svc, _, fund, prices = make()
    svc.ensure_loaded(SS)
    n_p, n_f = len(prices.calls), len(fund.calls)
    svc.ensure_loaded(SS)
    svc.series(SS, ["price", "per"], date(2023, 6, 1))
    svc.indicators(SS)
    svc.status(SS)
    assert len(prices.calls) == n_p and len(fund.calls) == n_f


def test_needs_refresh_after_24h():
    clock = [T0]
    svc, *_ = make(now=lambda: clock[0])
    assert svc.needs_refresh(SS)  # never fetched
    svc.ensure_loaded(SS)
    assert not svc.needs_refresh(SS)
    clock[0] = T0 + timedelta(hours=23)
    assert not svc.needs_refresh(SS)
    clock[0] = T0 + timedelta(hours=25)
    assert svc.needs_refresh(SS)


def test_refresh_requests_prices_since_last_stored_day():
    svc, store, fund, prices = make(prices=FakePrices(full=False))
    svc.ensure_loaded(SS)
    last = store.load_prices(SS)[-1].day
    prices.data = prices.data + [PriceBar(last + timedelta(days=1), 1.0, 1.0)]
    svc.refresh(SS)
    assert prices.calls[-1] == last  # the last stored day is fetched again (F3)
    assert len(store.load_prices(SS)) == 501
    # KR since_year: periods from the latest stored fiscal year, shares from the latest stored share year
    assert fund.calls[-2:] == [("raw", 2022), ("shares", 2022)]


def test_intraday_bar_is_overwritten_on_next_refresh():
    svc, store, _, prices = make(prices=FakePrices(full=False))
    svc.ensure_loaded(SS)
    last = store.load_prices(SS)[-1]
    final = PriceBar(last.day, last.close_adj + 7.0, last.close_raw + 7.0)  # the day's closing value
    prices.data = prices.data[:-1] + [final]
    svc.refresh(SS)
    assert store.load_prices(SS)[-1] == final and len(store.load_prices(SS)) == 500


def test_refresh_with_no_new_days_is_success():
    svc, store, _, prices = make(prices=FakePrices(full=False))
    svc.ensure_loaded(SS)
    svc.refresh(SS)
    assert svc.status(SS).error is None and len(store.load_prices(SS)) == 500


def test_refresh_replaces_prices_when_provider_refetched_all():
    class Refetch(FakePrices):
        def prices(self, sec, since):
            self.calls.append(since)
            return self.data, True

    svc, store, _, _ = make(prices=Refetch())
    svc.ensure_loaded(SS)
    new = [PriceBar(date(2023, 1, 2), 5.0, 10.0), PriceBar(date(2023, 1, 3), 6.0, 12.0)]
    svc._prices.data = new
    svc.refresh(SS)
    assert svc._prices.calls[-1] is not None  # asked incrementally, got everything
    assert store.load_prices(SS) == new  # replaced, old rows gone


def test_fundamentals_failure_keeps_prices_and_sets_error():
    fund = FakeFund(error=ProviderError("DART_API_KEY 가 없습니다"))
    svc, store, _, _ = make(fund=fund)
    svc.ensure_loaded(SS)
    st = svc.status(SS)
    assert st.loaded and "DART_API_KEY" in st.error and st.updated_at is None
    usable = {m.id for m, ok in svc.indicators(SS) if ok}
    assert usable == {"price"}


def test_price_failure_on_first_load_is_not_loaded():
    svc, store, fund, _ = make(prices=FakePrices(error=ProviderError("가격 서버 오류")))
    svc.ensure_loaded(SS)
    st = svc.status(SS)
    assert not st.loaded and st.error == "가격 서버 오류"
    assert fund.calls == []


def test_unexpected_exception_is_recorded_not_raised():
    svc, *_ = make(prices=FakePrices(error=RuntimeError("boom")))
    svc.ensure_loaded(SS)
    assert svc.status(SS).error == UNKNOWN_ERROR


def test_refresh_failure_keeps_cached_series_and_updated_at():
    svc, store, _, prices = make()
    svc.ensure_loaded(SS)
    before = svc.series(SS, ["price"], None)
    prices.error = ProviderError("일시 오류")
    svc.refresh(SS)
    st = svc.status(SS)
    assert st.error == "일시 오류" and st.updated_at == T0 and st.loaded
    assert svc.series(SS, ["price"], None) == before


def test_search_one_market_down_returns_other_market_with_notice():
    svc, store, fund, _ = make()
    fund.list_error = ProviderError("DART 목록을 받지 못했습니다")
    res, notice = svc.search("a")
    assert [s.code for s in res] == ["AAPL"] and notice == "DART 목록을 받지 못했습니다"
    fund.list_error = None
    res, notice = svc.search("삼성")
    assert [s.code for s in res] == ["005930"] and notice is None
    svc.search("삼성")
    assert fund.listed == 2  # loaded markets are not fetched again


def test_new_listing_only_price_available():
    svc, _, _, _ = make(fund=FakeFund(raw=[], shares=[]))
    svc.ensure_loaded(SS)
    st = svc.status(SS)
    assert st.loaded and st.error is None
    assert {m.id for m, ok in svc.indicators(SS) if ok} == {"price"}


def test_concurrent_ensure_loaded_calls_provider_once():
    svc, _, fund, prices = make(prices=FakePrices(delay=0.2))
    seen = []
    t = [threading.Thread(target=svc.ensure_loaded, args=(SS,)) for _ in range(2)]
    t[0].start()
    time.sleep(0.05)
    seen.append(svc.status(SS).refreshing)
    t[1].start()
    for x in t:
        x.join()
    assert seen == [True]
    assert prices.calls == [None]
    assert fund.calls.count(("raw", None)) == 1


def test_get_security_hit_miss_and_lazy_list_load():
    svc, store, fund, _ = make()
    us = svc._fundamentals["US"]
    assert svc.get_security("KR", "005930") == SS  # fresh DB: loads KR list only
    assert fund.listed == 1 and us.listed == 0
    assert svc.get_security("KR", "005930") == SS and fund.listed == 1  # hit
    assert svc.get_security("KR", "999999") is None and fund.listed == 1  # miss, list non-empty


def test_get_security_provider_failure_returns_none():
    fund = FakeFund()
    fund.list_error = ProviderError("목록 오류")
    svc, *_ = make(fund=fund)
    assert svc.get_security("KR", "005930") is None


def test_incremental_result_never_replaces_stored_prices():
    # The full flag travels with each call's result; there is no shared provider attribute (F4).
    svc, store, _, prices = make(prices=FakePrices(full=False))
    prices.full = True
    svc.ensure_loaded(SS)
    prices.full = False
    last = store.load_prices(SS)[-1].day
    prices.data = [PriceBar(last + timedelta(days=1), 1.0, 1.0)]
    svc.refresh(SS)
    assert len(store.load_prices(SS)) == 501


def test_failed_fetch_is_not_retried_within_10_minutes():
    clock = [T0]
    fund = FakeFund(error=ProviderError("DART 서버에 연결할 수 없습니다."))
    svc, store, _, prices = make(fund=fund, now=lambda: clock[0])
    svc.ensure_loaded(SS)  # prices saved, fundamentals failed: no fetched_at
    assert store.fetch_state(SS).fetched_at is None
    clock[0] = T0 + timedelta(minutes=9)
    assert not svc.needs_refresh(SS)
    clock[0] = T0 + timedelta(minutes=11)
    assert svc.needs_refresh(SS)
    svc.refresh(SS)  # fails again at T0+11m
    clock[0] = T0 + timedelta(minutes=20)
    assert not svc.needs_refresh(SS)
    clock[0] = T0 + timedelta(minutes=22)
    assert svc.needs_refresh(SS)


def test_successful_attempt_also_counts_for_10_minutes():
    clock = [T0]
    svc, *_ = make(now=lambda: clock[0])
    svc.ensure_loaded(SS)
    clock[0] = T0 + timedelta(hours=25)
    assert svc.needs_refresh(SS)
    svc.refresh(SS)
    assert not svc.needs_refresh(SS)


def test_set_fundamentals_clears_retry_memory_and_swaps_provider():
    bad = FakeFund(error=ProviderError("키가 없습니다."))
    svc, store, _, prices = make(fund=bad, now=lambda: T0)
    svc.ensure_loaded(SS)
    assert not svc.needs_refresh(SS)
    good = FakeFund()
    svc.set_fundamentals({"KR": good, "US": FakeFund(kind="US")})
    assert svc.needs_refresh(SS)
    svc.refresh(SS)
    assert good.calls and store.fetch_state(SS).fetched_at is not None


def test_refresh_is_noop_while_one_is_running():
    svc, _, fund, prices = make(prices=FakePrices(full=False))
    svc.ensure_loaded(SS)
    prices.delay = 0.3
    n = len(prices.calls)
    t = threading.Thread(target=svc.refresh, args=(SS,))
    t.start()
    time.sleep(0.05)
    started = time.monotonic()
    svc.refresh(SS)  # returns at once instead of waiting and fetching again
    assert time.monotonic() - started < 0.2
    t.join()
    assert len(prices.calls) == n + 1
    assert fund.calls.count(("raw", 2022)) == 1


def test_share_since_year_is_independent_of_periods():
    # periods were saved but share_counts failed on first load (F5)
    class SharesFail(FakeFund):
        def share_counts(self, sec, since_year=None):
            self.calls.append(("shares", since_year))
            raise ProviderError("주식 수 오류")

    fund = SharesFail(raw=_with_cf(periods()))
    svc, store, _, _ = make(fund=fund)
    svc.ensure_loaded(SS)
    assert store.load_raw_periods(SS) and not store.load_shares(SS)
    svc.refresh(SS)
    assert fund.calls[-2:] == [("raw", 2022), ("shares", None)]  # full share history, not from 2022


def test_since_years_follow_each_stored_table():
    fund = FakeFund(shares=[ShareCount(date(2019, 6, 30), 1000.0), ShareCount(date(2020, 12, 31), 1100.0)])
    svc, *_ = make(fund=fund)
    svc.ensure_loaded(SS)
    svc.refresh(SS)
    assert fund.calls[-2:] == [("raw", 2022), ("shares", 2020)]


def test_no_stored_periods_means_full_period_fetch():
    fund = FakeFund(raw=[])
    svc, *_ = make(fund=fund)
    svc.ensure_loaded(SS)
    svc.refresh(SS)
    assert fund.calls[-2:] == [("raw", None), ("shares", 2022)]


# ---- metered provider (Alpha Vantage): fundamentals refresh is skipped to save requests ----

class MeteredFund(FakeFund):
    def __init__(self, probe=None, **kw):
        super().__init__(kind="US", **kw)
        self.probe = probe
        self.probes = 0

    def latest_period_end(self, sec):
        self.probes += 1
        return self.probe


def metered(fund, now_value):
    store = Store(":memory:")
    prices = FakePrices(full=False)
    svc = StockService(store, {"KR": FakeFund(), "US": fund}, prices, now=lambda: now_value)
    svc.ensure_loaded(AAPL)  # first load
    return svc, store, prices


LAST = date(2022, 12, 31)  # the latest period_end in periods()


def test_metered_provider_first_load_fetches():
    fund = MeteredFund(probe=LAST)
    svc, store, _ = metered(fund, datetime(2022, 12, 31, tzinfo=timezone.utc))
    assert fund.calls == [("raw", None), ("shares", None)] and fund.probes == 0
    assert store.load_raw_periods(AAPL) and store.load_shares(AAPL)
    assert svc.status(AAPL).error is None


def test_metered_provider_skipped_within_105_days():
    fund = MeteredFund(probe=date(2023, 3, 31))
    svc, store, prices = metered(fund, datetime(2022, 12, 31, tzinfo=timezone.utc))
    # 104 days after the stored latest period_end (2022-12-31)
    day104 = datetime(2022, 12, 31, tzinfo=timezone.utc) + timedelta(days=104)
    svc._now = lambda: day104
    n_calls = len(fund.calls)
    svc.refresh(AAPL)
    assert len(fund.calls) == n_calls and fund.probes == 0
    assert len(prices.calls) == 2  # prices were still refreshed
    st = svc.status(AAPL)
    assert st.error is None and st.updated_at == day104


def test_metered_provider_probe_no_new_quarter_skips():
    fund = MeteredFund(probe=LAST)
    svc, store, prices = metered(fund, datetime(2022, 12, 31, tzinfo=timezone.utc))
    later = datetime(2023, 4, 15, tzinfo=timezone.utc)  # 105 days after 2022-12-31
    svc._now = lambda: later
    n_calls = len(fund.calls)
    svc.refresh(AAPL)
    assert fund.probes == 1 and len(fund.calls) == n_calls
    assert svc.status(AAPL).updated_at == later and svc.status(AAPL).error is None
    fund.probe = None  # unknown / no data
    svc.refresh(AAPL)
    assert fund.probes == 2 and len(fund.calls) == n_calls


def test_metered_provider_probe_new_quarter_fetches():
    fund = MeteredFund(probe=date(2023, 3, 31))
    svc, store, _ = metered(fund, datetime(2022, 12, 31, tzinfo=timezone.utc))
    later = datetime(2023, 4, 15, tzinfo=timezone.utc)
    svc._now = lambda: later
    svc.refresh(AAPL)
    assert fund.probes == 1
    assert fund.calls[-2:] == [("raw", None), ("shares", None)]  # US always asks for the full history


def test_metered_probe_error_is_recorded():
    fund = MeteredFund(probe=date(2023, 3, 31))
    svc, store, _ = metered(fund, datetime(2022, 12, 31, tzinfo=timezone.utc))
    svc._now = lambda: datetime(2023, 6, 1, tzinfo=timezone.utc)

    def boom(sec):
        raise ProviderError("한도")

    fund.latest_period_end = boom
    svc.refresh(AAPL)
    assert svc.status(AAPL).error == "한도"


def test_kr_provider_unaffected():
    # KR (no latest_period_end) is fetched incrementally on every refresh, however recent the stored data is
    svc, store, fund, _ = make(prices=FakePrices(full=False), now=lambda: datetime(2023, 1, 5, tzinfo=timezone.utc))
    svc.ensure_loaded(SS)
    n = len(fund.calls)
    svc.refresh(SS)  # only 5 days after the stored period_end
    assert fund.calls[n:] == [("raw", 2022), ("shares", 2022)]


def test_metered_probe_date_that_never_gets_stored_does_not_refetch_daily():
    fund = MeteredFund(probe=date(2023, 4, 1))  # raw_periods() never returns a period ending then
    svc, store, prices = metered(fund, datetime(2022, 12, 31, tzinfo=timezone.utc))
    svc._now = lambda: datetime(2023, 5, 1, tzinfo=timezone.utc)
    svc.refresh(AAPL)
    assert fund.probes == 1 and len(fund.calls) == 4  # first load (2) + fetch (2)
    svc._now = lambda: datetime(2023, 5, 2, 1, tzinfo=timezone.utc)
    svc.refresh(AAPL)
    assert fund.probes == 2 and len(fund.calls) == 4
    assert svc.status(AAPL).error is None and svc.status(AAPL).updated_at == svc._now()
    fund.probe = date(2023, 7, 1)  # a later date fetches again
    svc.refresh(AAPL)
    assert len(fund.calls) == 6


def test_shares_adjusted_flag_follows_provider_attribute(monkeypatch):
    import app.service as service_mod

    seen = []
    real_compute, real_available = service_mod.compute, service_mod.available

    def spy_compute(*a, **kw):
        seen.append(("compute", kw.get("shares_adjusted")))
        return real_compute(*a, **kw)

    def spy_available(*a, **kw):
        seen.append(("available", kw.get("shares_adjusted")))
        return real_available(*a, **kw)

    monkeypatch.setattr(service_mod, "compute", spy_compute)
    monkeypatch.setattr(service_mod, "available", spy_available)
    us = FakeFund(kind="US")
    us.shares_split_adjusted = True
    store = Store(":memory:")
    svc = StockService(store, {"KR": FakeFund(), "US": us}, FakePrices(), now=lambda: T0)
    svc.ensure_loaded(SS)
    svc.ensure_loaded(AAPL)
    svc.series(AAPL, ["eps"], None)
    svc.indicators(AAPL)
    svc.series(SS, ["eps"], None)
    svc.indicators(SS)
    assert seen == [("compute", True), ("available", True), ("compute", False), ("available", False)]


# ---- one-time cash-flow backfill for securities stored before cash flow existed ----

def _with_cf(periods_, value=1.0):
    from dataclasses import replace
    return [replace(p, operating_cash_flow=value, capex=value) for p in periods_]


def _restarted(store, fund, now_value, sec_fund=None):
    """A fresh service over the same store: the in-memory state (attempts, probes) is gone."""
    prices = FakePrices(full=False)
    funds = {"KR": fund, "US": sec_fund or FakeFund(kind="US")}
    return StockService(store, funds, prices, now=lambda: now_value), prices


def _stored_without_cash_flow(sec=SS, fund_cls=FakeFund, **kw):
    """Store loaded by an old build: periods exist, all operating_cash_flow None."""
    store = Store(":memory:")
    old = fund_cls(**kw) if fund_cls is not FakeFund else FakeFund(kind=sec.market, **kw)
    svc = StockService(
        store, {"KR": old if sec.market == "KR" else FakeFund(), "US": old if sec.market == "US" else FakeFund(kind="US")},
        FakePrices(full=False), now=lambda: T0,
    )
    svc.ensure_loaded(sec)
    assert all(p.operating_cash_flow is None for p in store.load_raw_periods(sec))
    with store._db:  # an old build never stored the marker
        store._db.execute("UPDATE fetch_state SET cash_flow_checked = 0")
    assert not store.cash_flow_checked(sec)
    return store


def test_backfill_needed_makes_needs_refresh_true_within_24h_and_keeps_retry_rule():
    store = _stored_without_cash_flow()
    now = T0 + timedelta(hours=1)
    svc, _ = _restarted(store, FakeFund(raw=_with_cf(periods())), now)
    assert svc.needs_refresh(SS)  # 24h not over, but backfill is due
    svc.refresh(SS)
    svc._now = lambda: now + timedelta(minutes=5)
    assert not svc.needs_refresh(SS)  # retry window / already backfilled


def test_backfill_not_needed_when_any_period_has_cash_flow():
    store = Store(":memory:")
    fund = FakeFund(raw=_with_cf(periods()[:1]) + periods()[1:])
    svc = StockService(store, {"KR": fund, "US": FakeFund(kind="US")}, FakePrices(full=False), now=lambda: T0)
    svc.ensure_loaded(SS)
    svc2, _ = _restarted(store, fund, T0 + timedelta(hours=1))
    assert not svc2.needs_refresh(SS)
    n = len(fund.calls)
    svc2.refresh(SS)
    assert fund.calls[n:] == [("raw", 2022), ("shares", 2022)]  # usual incremental rule


def test_backfill_not_needed_without_stored_periods():
    store = Store(":memory:")
    fund = FakeFund(raw=[])
    svc = StockService(store, {"KR": fund, "US": FakeFund(kind="US")}, FakePrices(full=False), now=lambda: T0)
    svc.ensure_loaded(SS)
    svc2, _ = _restarted(store, fund, T0 + timedelta(hours=1))
    assert not svc2.needs_refresh(SS)


def test_backfill_kr_refetches_full_history():
    store = _stored_without_cash_flow()
    fund = FakeFund(raw=_with_cf(periods()))
    svc, _ = _restarted(store, fund, T0 + timedelta(hours=1))
    svc.refresh(SS)
    assert fund.calls == [("raw", None), ("shares", None)]
    assert all(p.operating_cash_flow == 1.0 for p in store.load_raw_periods(SS))


def test_backfill_overrides_metered_skip_and_does_not_probe():
    store = _stored_without_cash_flow(AAPL, MeteredFund)
    fund = MeteredFund(probe=LAST, raw=_with_cf(periods()))
    svc, _ = _restarted(store, FakeFund(), datetime(2023, 1, 5, tzinfo=timezone.utc), sec_fund=fund)
    assert svc.needs_refresh(AAPL)
    svc.refresh(AAPL)  # 5 days after the latest period_end: normally skipped
    assert fund.calls == [("raw", None), ("shares", None)] and fund.probes == 0
    assert all(p.operating_cash_flow == 1.0 for p in store.load_raw_periods(AAPL))


def test_backfill_only_once_when_values_stay_none():
    store = _stored_without_cash_flow()
    fund = FakeFund()  # still returns periods without cash flow
    now = T0 + timedelta(hours=1)
    svc, _ = _restarted(store, fund, now)
    svc.refresh(SS)
    assert fund.calls[:2] == [("raw", None), ("shares", None)]
    svc._now = lambda: now + timedelta(minutes=11)  # past the retry window, within 24h
    assert not svc.needs_refresh(SS)
    n = len(fund.calls)
    svc.refresh(SS)
    assert fund.calls[n:] == [("raw", 2022), ("shares", 2022)]  # usual rule, not a full refetch


def test_backfill_provider_error_is_not_counted_as_done():
    store = _stored_without_cash_flow()
    now = T0 + timedelta(hours=1)
    fund = FakeFund(error=ProviderError("일시 오류"))
    svc, _ = _restarted(store, fund, now)
    svc.refresh(SS)
    assert svc.status(SS).error == "일시 오류"
    svc._now = lambda: now + timedelta(minutes=5)
    assert not svc.needs_refresh(SS)  # retry window
    svc._now = lambda: now + timedelta(minutes=11)
    assert svc.needs_refresh(SS)  # can try again after 10 min
    fund.error = None
    fund.raw = _with_cf(periods())
    svc.refresh(SS)
    assert fund.calls[-2:] == [("raw", None), ("shares", None)]


def test_series_end_is_passed_to_compute():
    svc, store, *_ = make()
    svc.ensure_loaded(SS)
    res = svc.series(SS, ["price"], date(2023, 2, 1), date(2023, 3, 1))
    assert res.dates[0] == date(2023, 2, 1) and res.dates[-1] == date(2023, 3, 1)


def test_backfill_marker_survives_restart_when_values_stay_none():
    store = _stored_without_cash_flow()
    fund = FakeFund()  # still no cash flow
    now = T0 + timedelta(hours=1)
    svc, _ = _restarted(store, fund, now)
    svc.refresh(SS)
    assert fund.calls[:2] == [("raw", None), ("shares", None)]
    n = len(fund.calls)
    svc2, _ = _restarted(store, fund, now + timedelta(minutes=30))  # "server restart"
    assert not svc2.needs_refresh(SS)
    svc2.ensure_loaded(SS)
    assert len(fund.calls) == n


def test_backfill_marker_not_set_after_provider_error():
    store = _stored_without_cash_flow()
    now = T0 + timedelta(hours=1)
    svc, _ = _restarted(store, FakeFund(error=ProviderError("x")), now)
    svc.refresh(SS)
    assert store.cash_flow_checked(SS) is False
    svc2, _ = _restarted(store, FakeFund(), now + timedelta(minutes=11))
    assert svc2.needs_refresh(SS)


def test_backfill_marker_not_set_when_fundamentals_skipped():
    store = Store(":memory:")
    store.save_raw_periods(AAPL, _with_cf(periods()))
    store.save_prices(AAPL, bars(), replace=True)
    store.set_fetch_ok(AAPL, datetime(2023, 1, 1, tzinfo=timezone.utc))
    fund = MeteredFund(probe=LAST, raw=_with_cf(periods()))
    now = datetime(2023, 1, 5, tzinfo=timezone.utc)  # within 105 days of the latest period_end: skipped
    svc = StockService(store, {"KR": FakeFund(), "US": fund}, FakePrices(full=False), now=lambda: now)
    svc._fetch(AAPL)
    assert fund.calls == [] and store.cash_flow_checked(AAPL) is False


def test_refresh_after_store_close_is_quiet(caplog):
    import logging

    store = Store(":memory:")
    svc = StockService(store, {"KR": FakeFund()}, FakePrices())
    store.close()
    with caplog.at_level(logging.ERROR):
        svc.refresh(SS)
    assert not [r for r in caplog.records if r.exc_info]
