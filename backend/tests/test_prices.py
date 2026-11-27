from datetime import date

import pandas as pd
import pytest
from yfinance import utils as yf_utils
from yfinance.exceptions import YFPricesMissingError, YFTzMissingError

from app.models import Security
from app.providers.base import ProviderError
from app.providers.prices import YFinancePriceProvider, _yf_download

D1, D2, D3 = date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3)
US = Security("US", "AAPL", "Apple", "USD", "0000320193")
KR = Security("KR", "005930", "삼성전자", "KRW", "00126380")


def fake(data, calls):
    """data: {symbol: (closes, splits)}; records (symbol, start) calls."""

    def download(symbol, start):
        calls.append((symbol, start))
        closes, splits = data.get(symbol, ([], []))
        if start is not None:
            closes = [c for c in closes if c[0] >= start]
            splits = [s for s in splits if s[0] >= start]
        return closes, splits

    return download


def test_raw_close_undoes_later_splits():
    calls = []
    data = {"AAPL": ([(D1, 50.0), (D2, 50.0), (D3, 50.0)], [(D2, 2.0)])}
    prov = YFinancePriceProvider(download=fake(data, calls))
    bars, full = prov.prices(US, None)
    assert [b.close_raw for b in bars] == [100, 50, 50]
    assert [b.close_adj for b in bars] == [50, 50, 50]
    assert [b.day for b in bars] == [D1, D2, D3]
    assert full is True


def test_kr_falls_back_to_kq():
    calls = []
    data = {"005930.KQ": ([(D1, 10.0)], [])}
    prov = YFinancePriceProvider(download=fake(data, calls))
    bars, full = prov.prices(KR, None)
    assert len(bars) == 1 and full is True
    assert [c[0] for c in calls] == ["005930.KS", "005930.KQ"]


def test_kr_uses_ks_first():
    calls = []
    data = {"005930.KS": ([(D1, 10.0)], [])}
    YFinancePriceProvider(download=fake(data, calls)).prices(KR, None)
    assert [c[0] for c in calls] == ["005930.KS"]


def test_us_dot_ticker_uses_hyphen():
    calls = []
    sec = Security("US", "BRK.B", "Berkshire", "USD", "0001067983")
    data = {"BRK-B": ([(D1, 400.0)], [])}
    YFinancePriceProvider(download=fake(data, calls)).prices(sec, None)
    assert [c[0] for c in calls] == ["BRK-B"]


def test_since_with_new_split_refetches_everything():
    calls = []
    data = {"AAPL": ([(D1, 50.0), (D2, 50.0), (D3, 50.0)], [(D3, 2.0)])}
    prov = YFinancePriceProvider(download=fake(data, calls))
    bars, full = prov.prices(US, D2)
    assert full is True
    assert calls == [("AAPL", D2), ("AAPL", None)]
    assert [b.day for b in bars] == [D1, D2, D3]
    assert [b.close_raw for b in bars] == [100, 100, 50]


def test_since_without_split_is_incremental():
    calls = []
    data = {"AAPL": ([(D1, 50.0), (D2, 51.0), (D3, 52.0)], [])}
    prov = YFinancePriceProvider(download=fake(data, calls))
    bars, full = prov.prices(US, D2)
    assert full is False
    assert calls == [("AAPL", D2)]
    assert [b.day for b in bars] == [D2, D3]
    assert [b.close_raw for b in bars] == [51, 52]


def test_nan_rows_dropped():
    data = {"AAPL": ([(D1, 50.0), (D2, float("nan")), (D3, 52.0)], [])}
    prov = YFinancePriceProvider(download=fake(data, []))
    assert [b.day for b in prov.prices(US, None)[0]] == [D1, D3]


def test_empty_result_raises_provider_error():
    prov = YFinancePriceProvider(download=fake({}, []))
    with pytest.raises(ProviderError, match="주가 데이터를 받지 못했습니다."):
        prov.prices(KR, None)
    with pytest.raises(ProviderError):
        prov.prices(US, None)


def test_download_exception_becomes_provider_error():
    def boom(symbol, start):
        raise RuntimeError("network")

    with pytest.raises(ProviderError, match="주가 데이터를 받지 못했습니다."):
        YFinancePriceProvider(download=boom).prices(US, None)


def test_incremental_with_no_new_data_returns_empty():
    prov = YFinancePriceProvider(download=fake({"AAPL": ([(D1, 50.0)], [])}, []))
    assert prov.prices(US, D3) == ([], False)


def test_incremental_with_only_nan_rows_returns_empty():
    data = {"AAPL": ([(D1, 50.0), (D3, float("nan"))], [])}
    prov = YFinancePriceProvider(download=fake(data, []))
    assert prov.prices(US, D3) == ([], False)


def test_no_shared_last_was_full_state():
    assert not hasattr(YFinancePriceProvider(download=fake({}, [])), "last_was_full")


def test_split_on_since_day_refetches_everything():
    # since = last stored day (F3); a split dated exactly on it must still trigger a full refetch.
    calls = []
    data = {"AAPL": ([(D1, 50.0), (D2, 50.0), (D3, 50.0)], [(D3, 2.0)])}
    bars, full = YFinancePriceProvider(download=fake(data, calls)).prices(US, D3)
    assert full is True
    assert calls == [("AAPL", D3), ("AAPL", None)]
    assert [b.close_raw for b in bars] == [100, 100, 50]


# ---- _yf_download against fake yfinance tickers (F1) -------------------------------


def frame(rows, splits_col=True):
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz="Asia/Seoul") for d, _, _ in rows], name="Date")
    cols = {"Close": [c for _, c, _ in rows]}
    if splits_col:
        cols["Stock Splits"] = [s for _, _, s in rows]
    return pd.DataFrame(cols, index=idx)


class FakeTicker:
    """yf.Ticker stand-in: answers[symbol] is a DataFrame or an exception to raise."""

    def __init__(self, answers, calls):
        self.answers, self.calls = answers, calls

    def __call__(self, symbol):
        outer = self

        class T:
            def history(self, **kw):
                outer.calls.append((symbol, kw.get("start")))
                ans = outer.answers.get(symbol, yf_utils.empty_df())
                if isinstance(ans, Exception):
                    raise ans
                return ans

        return T()


def test_yf_download_empty_frame_without_split_column_is_empty():
    # yfinance's utils.empty_df() has no "Stock Splits" column (an unknown symbol or no new bar).
    fake_t = FakeTicker({}, [])
    assert _yf_download("247540.KS", None, ticker=fake_t) == ([], [])
    assert _yf_download("005930.KS", D3, ticker=fake_t) == ([], [])


def test_yf_download_frame_missing_columns_is_empty():
    fake_t = FakeTicker({"X": frame([(D1, 10.0, 0.0)], splits_col=False)}, [])
    assert _yf_download("X", None, ticker=fake_t) == ([], [])


def test_yf_download_reads_closes_and_splits():
    fake_t = FakeTicker({"X": frame([(D1, 10.0, 0.0), (D2, 5.0, 2.0)])}, [])
    assert _yf_download("X", None, ticker=fake_t) == ([(D1, 10.0), (D2, 5.0)], [(D2, 2.0)])


@pytest.mark.parametrize("exc", [YFTzMissingError("247540.KS"), YFPricesMissingError("247540.KS", " (1d)")])
def test_yf_download_symbol_missing_errors_are_empty(exc):
    assert _yf_download("247540.KS", None, ticker=FakeTicker({"247540.KS": exc}, [])) == ([], [])


def test_yf_download_network_error_propagates():
    fake_t = FakeTicker({"X": ConnectionError("down")}, [])
    with pytest.raises(ConnectionError):
        _yf_download("X", None, ticker=fake_t)


def real_download_with(answers, calls):
    fake_t = FakeTicker(answers, calls)
    return lambda symbol, start: _yf_download(symbol, start, ticker=fake_t)


def test_kosdaq_falls_back_to_kq_when_ks_is_empty_frame():
    calls = []
    sec = Security("KR", "247540", "에코프로비엠", "KRW", "x")
    download = real_download_with({"247540.KQ": frame([(D1, 10.0, 0.0), (D2, 11.0, 0.0)])}, calls)
    bars, full = YFinancePriceProvider(download=download).prices(sec, None)
    assert [b.day for b in bars] == [D1, D2] and full is True
    assert [c[0] for c in calls] == ["247540.KS", "247540.KQ"]


def test_kosdaq_falls_back_to_kq_when_ks_symbol_missing_raises():
    calls = []
    sec = Security("KR", "247540", "에코프로비엠", "KRW", "x")
    download = real_download_with(
        {"247540.KS": YFTzMissingError("247540.KS"), "247540.KQ": frame([(D1, 10.0, 0.0)])}, calls
    )
    bars, _ = YFinancePriceProvider(download=download).prices(sec, None)
    assert len(bars) == 1
    assert [c[0] for c in calls] == ["247540.KS", "247540.KQ"]


def test_incremental_with_no_new_bar_from_yfinance_is_empty_not_error():
    download = real_download_with({}, [])  # every call answers utils.empty_df()
    assert YFinancePriceProvider(download=download).prices(US, D3) == ([], False)


def test_network_error_is_provider_error_and_kq_not_tried():
    calls = []
    download = real_download_with({"005930.KS": ConnectionError("down")}, calls)
    with pytest.raises(ProviderError, match="주가 데이터를 받지 못했습니다."):
        YFinancePriceProvider(download=download).prices(KR, None)
    assert [c[0] for c in calls] == ["005930.KS"]
