import math
from collections.abc import Callable
from datetime import date

from app.models import PriceBar, Security
from app.providers.base import ProviderError

_MESSAGE = "주가 데이터를 받지 못했습니다."

Download = Callable[
    [str, date | None],
    tuple[list[tuple[date, float]], list[tuple[date, float]]],
]


def _yf_download(symbol: str, start: date | None, ticker=None):
    """(closes, splits) for one Yahoo symbol; ([], []) when Yahoo has no data for it.

    yfinance answers an unknown symbol or a range without bars with an empty frame
    (`utils.empty_df()`, which has no "Stock Splits" column) or, when its exceptions
    are not hidden, with a YFTickerMissingError. Both mean "no data", so the caller
    can try the next suffix. Other exceptions (network, rate limit) propagate.
    """
    import yfinance as yf
    from yfinance.exceptions import YFTickerMissingError

    make = ticker or yf.Ticker
    try:
        t = make(symbol)
        if start is None:
            df = t.history(period="max", auto_adjust=False, actions=True)
        else:
            df = t.history(start=start.isoformat(), auto_adjust=False, actions=True)
    except YFTickerMissingError:
        return [], []
    if df is None or df.empty or "Close" not in df.columns or "Stock Splits" not in df.columns:
        return [], []
    days = [ts.date() for ts in df.index]
    closes = [(d, float(c)) for d, c in zip(days, df["Close"])]
    splits = [
        (d, float(s)) for d, s in zip(days, df["Stock Splits"]) if s and s != 0
    ]
    return closes, splits


class YFinancePriceProvider:
    def __init__(self, download: Download | None = None):
        self._download = download or _yf_download

    def _call(self, symbol: str, start: date | None):
        try:
            return self._download(symbol, start)
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(_MESSAGE) from e

    @staticmethod
    def _symbols(sec: Security) -> list[str]:
        if sec.market == "KR":
            return [sec.code + ".KS", sec.code + ".KQ"]
        return [sec.code.replace(".", "-")]

    def prices(
        self, sec: Security, since: date | None
    ) -> tuple[list[PriceBar], bool]:
        """(bars, full). full=True means bars is the whole history (replace stored rows)."""
        symbol, closes, splits = None, [], []
        for symbol in self._symbols(sec):
            closes, splits = self._call(symbol, since)
            if closes:
                break
        if not closes:
            if since is not None:
                # 증분 요청에서 새 데이터가 없는 것은 정상이다.
                return [], False
            raise ProviderError(_MESSAGE)

        full = since is None
        # since 당일의 분할도 포함한다(since = 마지막 저장일이므로 그날 분할이 나중에 잡힐 수 있다).
        if since is not None and any(d >= since for d, _ in splits):
            closes, splits = self._call(symbol, None)
            full = True
            if not closes:
                raise ProviderError(_MESSAGE)

        clean = sorted(
            (d, float(c)) for d, c in closes if c is not None and not math.isnan(c)
        )
        if not clean:
            if not full:
                return [], False
            raise ProviderError(_MESSAGE)
        split_list = sorted(splits)

        # 뒤에서부터 훑으며 d보다 뒤(엄격히 이후)의 분할 비율 곱을 누적한다.
        bars: list[PriceBar] = []
        factor = 1.0
        i = len(split_list) - 1
        for d, c in reversed(clean):
            while i >= 0 and split_list[i][0] > d:
                factor *= split_list[i][1]
                i -= 1
            bars.append(PriceBar(d, c, c * factor))
        bars.reverse()
        return bars, full
