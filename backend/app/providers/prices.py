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


def _yf_download(symbol: str, start: date | None):
    import yfinance as yf

    ticker = yf.Ticker(symbol)
    if start is None:
        df = ticker.history(period="max", auto_adjust=False, actions=True)
    else:
        df = ticker.history(start=start.isoformat(), auto_adjust=False, actions=True)
    days = [ts.date() for ts in df.index]
    closes = [(d, float(c)) for d, c in zip(days, df["Close"])]
    splits = [
        (d, float(s)) for d, s in zip(days, df["Stock Splits"]) if s and s != 0
    ]
    return closes, splits


class YFinancePriceProvider:
    def __init__(self, download: Download | None = None):
        self._download = download or _yf_download
        self.last_was_full = False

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

    def prices(self, sec: Security, since: date | None) -> list[PriceBar]:
        symbol, closes, splits = None, [], []
        for symbol in self._symbols(sec):
            closes, splits = self._call(symbol, since)
            if closes:
                break
        if not closes:
            if since is not None:
                # 증분 요청에서 새 데이터가 없는 것은 정상이다.
                self.last_was_full = False
                return []
            raise ProviderError(_MESSAGE)

        self.last_was_full = since is None
        if since is not None and any(d >= since for d, _ in splits):
            closes, splits = self._call(symbol, None)
            self.last_was_full = True
            if not closes:
                raise ProviderError(_MESSAGE)

        clean = sorted(
            (d, float(c)) for d, c in closes if c is not None and not math.isnan(c)
        )
        if not clean:
            if since is not None and not self.last_was_full:
                return []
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
        return bars
