import csv
import io
import json
import logging
import math
import threading
import time
from datetime import date, timedelta

import httpx

from app.models import RawPeriod, Security, ShareCount
from app.providers.base import ProviderError

BASE = "https://www.alphavantage.co/query"
TIMEOUT = 15.0
MIN_INTERVAL = 1.2  # seconds between requests
CACHE_TTL = 600.0  # same symbol + function is reused for 10 minutes
COOLDOWN = 3600.0  # after a limit reply no request is sent for an hour

_MSG_NO_KEY = "미국 종목을 보려면 설정에서 Alpha Vantage 키를 넣어 주세요. alphavantage.co에서 무료로 발급받을 수 있습니다."
_MSG_LIMIT = "Alpha Vantage 무료 요청 한도(하루 25회)를 넘었습니다. 내일 다시 시도해 주세요."
_MSG_KEY = "Alpha Vantage 키를 확인해 주세요."
_MSG_FAIL = "Alpha Vantage에서 데이터를 받지 못했습니다."
_MSG_CURRENCY = "달러가 아닌 통화로 공시하는 종목은 아직 지원하지 않습니다."
_LIMIT_WORDS = ("rate limit", "requests per day", "call frequency")

_FLOW = ("revenue", "operating_income", "net_income", "operating_cash_flow", "capex")


def _num(value) -> float | None:
    """'123' -> 123.0; 'None', '' and non-numbers -> None."""
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _month(d: date) -> tuple[int, int]:
    """(year, month); a date on day 7 or earlier belongs to the previous month (52/53-week years)."""
    return (d.year, d.month) if d.day > 7 else ((d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12))


class AlphaVantageProvider:
    # commonStockSharesOutstanding is restated onto today's share basis (verified live), so the
    # indicator code must not apply the price-based split factor again.
    shares_split_adjusted = True

    def __init__(
        self,
        api_key: str | None,
        client: httpx.Client | None = None,
        sleep=time.sleep,
        now=time.monotonic,
    ):
        self._key = api_key
        self._client = client or httpx.Client(timeout=TIMEOUT)
        self._sleep = sleep
        self._now = now
        self._last_request: float | None = None
        self._limited_until: float | None = None
        self._cache: dict[tuple[str, str], tuple[float, dict | str]] = {}
        # one lock serialises pacing, requests and cache access
        self._lock = threading.Lock()
        # httpx logs full request URLs (including apikey) at INFO level.
        logging.getLogger("httpx").setLevel(logging.WARNING)

    # ---- HTTP -------------------------------------------------------------

    def _require_key(self) -> str:
        if not self._key:
            raise ProviderError(_MSG_NO_KEY)
        return self._key

    def _request(self, function: str, symbol: str | None) -> httpx.Response:
        """Called with the lock held."""
        key = self._require_key()
        if self._limited_until is not None:
            if self._now() < self._limited_until:
                raise ProviderError(_MSG_LIMIT)
            self._limited_until = None
        if self._last_request is not None:
            wait = MIN_INTERVAL - (self._now() - self._last_request)
            if wait > 0:
                self._sleep(wait)  # only the remainder of the minimum interval
        self._last_request = self._now()
        params = {"function": function, "apikey": key}
        if symbol is not None:
            params["symbol"] = symbol
        try:
            resp = self._client.get(BASE, params=params, timeout=TIMEOUT)
        except httpx.HTTPError:
            raise ProviderError(_MSG_FAIL) from None
        if resp.status_code != 200:
            raise ProviderError(_MSG_FAIL)
        return resp

    def _check_notice(self, body: dict) -> None:
        text = body.get("Note") or body.get("Information")
        if text is None:
            return
        if any(w in str(text).lower() for w in _LIMIT_WORDS):
            self._limited_until = self._now() + COOLDOWN
            raise ProviderError(_MSG_LIMIT)
        raise ProviderError(_MSG_KEY)

    def _cached(self, function: str, symbol: str):
        """Called with the lock held; None when absent or older than CACHE_TTL."""
        hit = self._cache.get((function, symbol))
        return hit[1] if hit is not None and self._now() - hit[0] < CACHE_TTL else None

    def _json(self, function: str, symbol: str) -> dict:
        with self._lock:
            self._require_key()
            cached = self._cached(function, symbol)
            if cached is not None:
                return cached
            try:
                body = self._request(function, symbol).json()
            except ValueError:
                raise ProviderError(_MSG_FAIL) from None
            if not isinstance(body, dict):
                raise ProviderError(_MSG_FAIL)
            self._check_notice(body)
            self._cache[(function, symbol)] = (self._now(), body)
            return body

    @staticmethod
    def _quarterly(body: dict, name: str) -> list[dict]:
        rows = body.get(name)
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    # ---- FundamentalsProvider ---------------------------------------------

    def list_securities(self) -> list[Security]:
        # cache check, request, error checks and cache store happen in one lock hold, so
        # concurrent callers never send a second LISTING_STATUS request.
        with self._lock:
            self._require_key()
            text = self._cached("LISTING_STATUS", "")
            if text is None:
                text = self._request("LISTING_STATUS", None).text
                if text.lstrip().startswith("{"):
                    try:
                        body = json.loads(text)
                    except ValueError:
                        raise ProviderError(_MSG_FAIL) from None
                    if isinstance(body, dict):
                        self._check_notice(body)
                    raise ProviderError(_MSG_FAIL)
                header = text.split("\n", 1)[0]
                if "symbol" not in next(csv.reader([header]), []):
                    raise ProviderError(_MSG_FAIL)
                self._cache[("LISTING_STATUS", "")] = (self._now(), text)
        out = []
        for row in csv.DictReader(io.StringIO(text)):
            symbol = (row.get("symbol") or "").strip()
            if symbol and row.get("assetType") == "Stock" and row.get("status") == "Active":
                out.append(Security("US", symbol, (row.get("name") or "").strip(), "USD", symbol))
        return out

    def latest_period_end(self, sec: Security) -> date | None:
        body = self._json("EARNINGS", sec.provider_id)
        days = [_day(r.get("fiscalDateEnding")) for r in self._quarterly(body, "quarterlyEarnings")]
        days = [d for d in days if d is not None]
        return max(days) if days else None

    def raw_periods(self, sec: Security, since_year: int | None = None) -> list[RawPeriod]:
        self._require_key()
        income = self._json("INCOME_STATEMENT", sec.provider_id)
        if "quarterlyReports" not in income:
            return []
        balance = self._json("BALANCE_SHEET", sec.provider_id)
        earnings = self._json("EARNINGS", sec.provider_id)
        cashflow = self._json("CASH_FLOW", sec.provider_id)

        inc_q = self._quarterly(income, "quarterlyReports")
        bal_q = self._quarterly(balance, "quarterlyReports")
        # newest quarter with a known currency (INCOME first, then BALANCE); "None"/empty means unknown
        known = None
        for rows in (inc_q, bal_q):
            for r in sorted(rows, key=lambda r: _day(r.get("fiscalDateEnding")) or date.min, reverse=True):
                cur = str(r.get("reportedCurrency") or "").strip()
                if cur and cur != "None":
                    known = cur
                    break
            if known:
                break
        if known is not None and known != "USD":
            raise ProviderError(_MSG_CURRENCY)

        by_end: dict[date, dict] = {}
        for r in inc_q:
            if (d := _day(r.get("fiscalDateEnding"))) is not None:
                by_end.setdefault(d, {})["inc"] = r
        for r in bal_q:
            if (d := _day(r.get("fiscalDateEnding"))) is not None:
                by_end.setdefault(d, {})["bal"] = r

        cf_by_end: dict[date, dict] = {}
        for r in self._quarterly(cashflow, "quarterlyReports"):
            if (d := _day(r.get("fiscalDateEnding"))) is not None:
                cf_by_end.setdefault(d, r)

        annual = self._quarterly(income, "annualReports") or self._quarterly(balance, "annualReports")
        annual_days = [d for r in annual if (d := _day(r.get("fiscalDateEnding"))) is not None]
        fy_month = _month(max(annual_days))[1] if annual_days else 12

        reported: dict[date, date] = {}
        reported_by_month: dict[tuple[int, int], date] = {}
        for r in self._quarterly(earnings, "quarterlyEarnings"):
            end, rep = _day(r.get("fiscalDateEnding")), _day(r.get("reportedDate"))
            if end is not None and rep is not None:
                reported.setdefault(end, rep)
                reported_by_month.setdefault(_month(end), rep)

        def filed_for(end: date) -> date:
            return reported.get(end) or reported_by_month.get(_month(end)) or end + timedelta(days=90)

        # (fiscal_year, k) -> period; k = 0 is the fiscal year's last quarter
        slots: dict[tuple[int, int], RawPeriod] = {}
        for end in sorted(by_end, reverse=True):  # newest first, so the first one in a slot wins
            year, month = _month(end)
            offset = (month - fy_month) % 12
            if offset % 3:
                continue
            k = offset // 3
            fiscal_year = (year * 12 + month - 1 + (4 - k) * 3) // 12 if k else year
            if (fiscal_year, k) in slots:
                continue
            inc, bal = by_end[end].get("inc", {}), by_end[end].get("bal", {})
            equity = _num(bal.get("totalShareholderEquity"))
            cf = cf_by_end.get(end, {})
            capex = _num(cf.get("capitalExpenditures"))
            slots[(fiscal_year, k)] = RawPeriod(
                fiscal_year,
                "FY" if k == 0 else f"Q{k}",  # type: ignore[arg-type]
                end,
                filed_for(end),
                _num(inc.get("totalRevenue")),
                _num(inc.get("operatingIncome")),
                _num(inc.get("netIncome")),
                equity,
                equity,
                _num(bal.get("totalLiabilities")),
                _num(cf.get("operatingCashflow")),
                None if capex is None else abs(capex),
            )

        out: list[RawPeriod] = []
        for fiscal_year in sorted({fy for fy, _ in slots}):
            quarters = [slots.get((fiscal_year, k)) for k in (1, 2, 3, 0)]
            out.extend(q for q in quarters[:3] if q is not None)
            if all(q is not None for q in quarters):
                q4 = quarters[3]
                sums = {}
                for f in _FLOW:
                    parts = [getattr(q, f) for q in quarters]
                    sums[f] = None if any(v is None for v in parts) else sum(parts)
                out.append(
                    RawPeriod(
                        fiscal_year, "FY", q4.period_end, q4.filed,
                        sums["revenue"], sums["operating_income"], sums["net_income"],
                        q4.equity, q4.total_equity, q4.total_liabilities,
                        sums["operating_cash_flow"], sums["capex"],
                    )
                )
        out.sort(key=lambda p: (p.period_end, p.kind == "FY"))
        return out

    def share_counts(self, sec: Security, since_year: int | None = None) -> list[ShareCount]:
        self._require_key()
        with self._lock:
            income = self._cached("INCOME_STATEMENT", sec.provider_id)
        if income is not None and "quarterlyReports" not in income:
            return []  # unknown symbol: nothing to ask BALANCE_SHEET for
        body = self._json("BALANCE_SHEET", sec.provider_id)
        out = []
        for r in self._quarterly(body, "quarterlyReports"):
            day, shares = _day(r.get("fiscalDateEnding")), _num(r.get("commonStockSharesOutstanding"))
            if day is not None and shares is not None and shares > 0:
                out.append(ShareCount(day, shares))
        return sorted(out, key=lambda s: s.day)
