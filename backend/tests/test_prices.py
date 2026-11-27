from datetime import date

import pytest

from app.models import Security
from app.providers.base import ProviderError
from app.providers.prices import YFinancePriceProvider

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
    bars = prov.prices(US, None)
    assert [b.close_raw for b in bars] == [100, 50, 50]
    assert [b.close_adj for b in bars] == [50, 50, 50]
    assert [b.day for b in bars] == [D1, D2, D3]
    assert prov.last_was_full is True


def test_kr_falls_back_to_kq():
    calls = []
    data = {"005930.KQ": ([(D1, 10.0)], [])}
    prov = YFinancePriceProvider(download=fake(data, calls))
    bars = prov.prices(KR, None)
    assert len(bars) == 1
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
    bars = prov.prices(US, D2)
    assert prov.last_was_full is True
    assert calls == [("AAPL", D2), ("AAPL", None)]
    assert [b.day for b in bars] == [D1, D2, D3]
    assert [b.close_raw for b in bars] == [100, 100, 50]


def test_since_without_split_is_incremental():
    calls = []
    data = {"AAPL": ([(D1, 50.0), (D2, 51.0), (D3, 52.0)], [])}
    prov = YFinancePriceProvider(download=fake(data, calls))
    bars = prov.prices(US, D2)
    assert prov.last_was_full is False
    assert calls == [("AAPL", D2)]
    assert [b.day for b in bars] == [D2, D3]
    assert [b.close_raw for b in bars] == [51, 52]


def test_nan_rows_dropped():
    data = {"AAPL": ([(D1, 50.0), (D2, float("nan")), (D3, 52.0)], [])}
    prov = YFinancePriceProvider(download=fake(data, []))
    assert [b.day for b in prov.prices(US, None)] == [D1, D3]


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
    assert prov.prices(US, D3) == []
    assert prov.last_was_full is False


def test_incremental_with_only_nan_rows_returns_empty():
    data = {"AAPL": ([(D1, 50.0), (D3, float("nan"))], [])}
    prov = YFinancePriceProvider(download=fake(data, []))
    assert prov.prices(US, D3) == []
    assert prov.last_was_full is False
