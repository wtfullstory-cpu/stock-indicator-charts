import io
import logging
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import replace
from datetime import date

import httpx

from app.models import RawPeriod, Security, ShareCount
from app.providers.base import ProviderError

BASE = "https://opendart.fss.or.kr/api"
MIN_INTERVAL = 0.05
TIMEOUT = 15.0

# reprt_code -> (kind, month, day of the period end for a December fiscal year)
REPORTS = {
    "11013": ("Q1", 3, 31),
    "11012": ("Q2", 6, 30),
    "11014": ("Q3", 9, 30),
    "11011": ("FY", 12, 31),
}

_MSG_NO_KEY = "한국 종목을 보려면 설정에서 DART 키를 넣어 주세요. opendart.fss.or.kr에서 무료로 발급받을 수 있습니다."
_MSG_LIMIT = "OpenDART 일일 요청 한도를 넘었습니다. 내일 다시 시도해 주세요."
_MSG_FAIL = "OpenDART에서 데이터를 받지 못했습니다."
_MSG_CONNECT = "DART 서버에 연결할 수 없습니다."


def parse_amount(value) -> float | None:
    """'1,234' -> 1234.0; '', '-' and unparseable -> None."""
    if value is None:
        return None
    s = str(value).replace(",", "").strip()
    if s in ("", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_day(value) -> date | None:
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _pick_row(rows: list[dict], account: str, sj_divs: tuple[str, ...]) -> dict | None:
    """First row of an IFRS account with a parsable thstrm_amount, trying sj_divs in order.

    `account` is the bare name (e.g. "Revenue"); reports before 2019 Q3 use the
    prefix "ifrs_", later ones "ifrs-full_". dart_ accounts are given in full.
    """
    ids = {account} if account.startswith("dart_") else {f"ifrs-full_{account}", f"ifrs_{account}"}
    for sj in sj_divs:
        for r in rows:
            if r.get("sj_div") == sj and r.get("account_id") in ids:
                if parse_amount(r.get("thstrm_amount")) is not None:
                    return r
    return None


def _amount(row: dict | None, field: str = "thstrm_amount") -> float | None:
    return None if row is None else parse_amount(row.get(field))


def _pick(rows: list[dict], account: str, sj_divs: tuple[str, ...]) -> float | None:
    return _amount(_pick_row(rows, account, sj_divs))


def _cumulative_ok(quarters: list[float | None], cumulative: float | None) -> bool:
    """Q1+Q2+Q3 must match the Q3 report's year-to-date amount within 1%.

    Skipped (True) when a quarter or the cumulative amount is missing.
    """
    if cumulative is None or any(q is None for q in quarters):
        return True
    return abs(sum(quarters) - cumulative) <= 0.01 * abs(cumulative)


class DartProvider:
    def __init__(
        self,
        api_key: str | None,
        first_year: int = 2016,
        client: httpx.Client | None = None,
        sleep=time.sleep,
    ):
        self._key = api_key
        self._first_year = first_year
        self._client = client or httpx.Client(timeout=TIMEOUT)
        self._sleep = sleep
        self._called = False
        self._req_lock = threading.Lock()  # serialises pacing sleep + request
        # corp_code -> {(bsns_year, reprt_code): stockTotqySttus rows}, handed from
        # raw_periods to the share_counts call that follows; never used twice.
        self._stock_cache: dict[str, dict[tuple[str, str], list[dict] | None]] = {}
        self._cache_lock = threading.Lock()
        # httpx logs full request URLs (including crtfc_key) at INFO level.
        logging.getLogger("httpx").setLevel(logging.WARNING)

    # ---- HTTP -------------------------------------------------------------

    def _require_key(self) -> str:
        if not self._key:
            raise ProviderError(_MSG_NO_KEY)
        return self._key

    def _get(self, path: str, params: dict) -> httpx.Response:
        key = self._require_key()
        with self._req_lock:
            if self._called:
                self._sleep(MIN_INTERVAL)  # pace: at least 0.05s between requests
            self._called = True
            try:
                resp = self._client.get(
                    f"{BASE}/{path}", params={"crtfc_key": key, **params}, timeout=TIMEOUT
                )
            except httpx.HTTPError:
                raise ProviderError(_MSG_CONNECT) from None
        if resp.status_code != 200:
            raise ProviderError(_MSG_FAIL)
        return resp

    @staticmethod
    def _check_status(status: str) -> bool:
        """True when data follows, False for 013 (no data); raises otherwise."""
        if status == "000":
            return True
        if status == "013":
            return False
        if status == "020":
            raise ProviderError(_MSG_LIMIT)
        raise ProviderError(_MSG_FAIL)

    def _json_rows(self, path: str, params: dict) -> list[dict] | None:
        """None means 'no data' (status 013)."""
        try:
            body = self._get(path, params).json()
        except ValueError:
            raise ProviderError(_MSG_FAIL) from None
        if not isinstance(body, dict):
            raise ProviderError(_MSG_FAIL)
        return (body.get("list") or []) if self._check_status(str(body.get("status"))) else None

    def _statements(self, corp: str, year: int, reprt: str) -> list[dict] | None:
        for fs_div in ("CFS", "OFS"):
            rows = self._json_rows(
                "fnlttSinglAcntAll.json",
                {"corp_code": corp, "bsns_year": str(year), "reprt_code": reprt, "fs_div": fs_div},
            )
            if rows:
                return rows
        return None

    def _stock_rows(self, corp: str, year: int, reprt: str, store: dict) -> list[dict]:
        key = (str(year), reprt)
        if key not in store:
            store[key] = self._json_rows(
                "stockTotqySttus.json",
                {"corp_code": corp, "bsns_year": str(year), "reprt_code": reprt},
            )
        return store[key] or []

    def _years(self, since_year: int | None) -> range:
        start = self._first_year if since_year is None else max(self._first_year, since_year)
        return range(start, date.today().year + 1)

    @staticmethod
    def _stlm_dt(stock_rows: list[dict]) -> date | None:
        for r in stock_rows:
            d = _parse_day(r.get("stlm_dt"))
            if d:
                return d
        return None

    # ---- FundamentalsProvider ---------------------------------------------

    def list_securities(self) -> list[Security]:
        resp = self._get("corpCode.xml", {})
        data = None
        try:
            with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                data = z.read(z.namelist()[0])
        except (zipfile.BadZipFile, IndexError):
            pass
        if data is None:
            # an error reply is a small XML document instead of a zip
            status = ""
            try:
                status = (ET.fromstring(resp.content).findtext("status") or "").strip()
            except ET.ParseError:
                pass
            self._check_status(status)
            raise ProviderError(_MSG_FAIL)
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            raise ProviderError(_MSG_FAIL) from None
        out = []
        for item in root.iter("list"):
            code = (item.findtext("stock_code") or "").strip()
            if not code:
                continue
            out.append(
                Security(
                    "KR",
                    code,
                    (item.findtext("corp_name") or "").strip(),
                    "KRW",
                    (item.findtext("corp_code") or "").strip(),
                )
            )
        return out

    def raw_periods(self, sec: Security, since_year: int | None = None) -> list[RawPeriod]:
        self._require_key()
        store: dict = {}
        with self._cache_lock:
            self._stock_cache[sec.provider_id] = store  # replaces any older entry
        out: list[RawPeriod] = []
        seen_ends: set[date] = set()
        seen_keys: set[tuple[int, str]] = set()
        for year in self._years(since_year):
            # Q3 report's year-to-date amounts, from the same rows as the picked values
            q3_cumulative: dict[str, float | None] = {}
            # cash-flow amounts in the Q1/half-year/Q3 reports are year-to-date; keyed by
            # kind so the standalone values do not depend on REPORTS' iteration order
            cf_ytd: dict[str, tuple[float | None, float | None]] = {}
            for reprt, (kind, month, day) in REPORTS.items():
                rows = self._statements(sec.provider_id, year, reprt)
                if not rows:
                    continue
                flow = ("IS", "CIS")
                bs = ("BS",)
                revenue_row = _pick_row(rows, "Revenue", flow)
                net_row = _pick_row(rows, "ProfitLossAttributableToOwnersOfParent", flow)
                if net_row is None:
                    net_row = _pick_row(rows, "ProfitLoss", flow)
                revenue, net = _amount(revenue_row), _amount(net_row)
                op = _pick(rows, "dart_OperatingIncomeLoss", flow)
                total_equity = _pick(rows, "Equity", bs)
                equity = _pick(rows, "EquityAttributableToOwnersOfParent", bs)
                if equity is None:
                    equity = total_equity
                liabilities = _pick(rows, "Liabilities", bs)
                cf_op = _pick(rows, "CashFlowsFromUsedInOperatingActivities", ("CF",))
                cf_capex = _pick(rows, "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", ("CF",))
                if cf_capex is not None:
                    cf_capex = abs(cf_capex)
                cf_ytd[kind] = (cf_op, cf_capex)
                values = (revenue, op, net, equity, total_equity, liabilities)
                if all(v is None for v in values):
                    continue
                rcept = str(next((r["rcept_no"] for r in rows if r.get("rcept_no")), ""))
                filed = _parse_day(f"{rcept[:4]}-{rcept[4:6]}-{rcept[6:8]}")
                if filed is None:
                    continue
                period_end = self._stlm_dt(self._stock_rows(sec.provider_id, year, reprt, store))
                if period_end is None:
                    period_end = date(year, month, day)
                if period_end in seen_ends or (year, kind) in seen_keys:
                    continue
                seen_ends.add(period_end)
                seen_keys.add((year, kind))
                if kind == "Q3":
                    q3_cumulative = {
                        "revenue": _amount(revenue_row, "thstrm_add_amount"),
                        "net_income": _amount(net_row, "thstrm_add_amount"),
                    }
                out.append(
                    RawPeriod(year, kind, period_end, filed, revenue, op, net, equity, total_equity, liabilities)
                )
            out = self._with_cash_flow(out, year, cf_ytd)
            if not self._quarters_consistent(out, year, q3_cumulative):
                # thstrm_amount is not the 3-month value for this filer/year: a wrong Q4
                # and TTM would follow, so the whole fiscal year is left out.
                out = [p for p in out if p.fiscal_year != year]
        return out

    @staticmethod
    def _with_cash_flow(
        out: list[RawPeriod], year: int, ytd: dict[str, tuple[float | None, float | None]]
    ) -> list[RawPeriod]:
        """Fill operating_cash_flow/capex of the year's periods with standalone values:
        Q1 = c1, Q2 = c2 - c1, Q3 = c3 - c2 (None when the previous cumulative is missing),
        FY = the annual amount."""
        prev = {"Q2": "Q1", "Q3": "Q2"}
        result = []
        for p in out:
            if p.fiscal_year != year or p.kind not in ytd:
                result.append(p)
                continue
            vals = []
            for i in (0, 1):
                cur = ytd[p.kind][i]
                if p.kind in prev:
                    before = ytd.get(prev[p.kind], (None, None))[i]
                    cur = None if cur is None or before is None else cur - before
                vals.append(cur)
            result.append(replace(p, operating_cash_flow=vals[0], capex=vals[1]))
        return result

    @staticmethod
    def _quarters_consistent(out: list[RawPeriod], year: int, q3_cumulative: dict) -> bool:
        by_kind = {p.kind: p for p in out if p.fiscal_year == year}
        if not all(k in by_kind for k in ("Q1", "Q2", "Q3")):
            return True
        return all(
            _cumulative_ok([getattr(by_kind[k], field) for k in ("Q1", "Q2", "Q3")], q3_cumulative.get(field))
            for field in ("revenue", "net_income")
        )

    def share_counts(self, sec: Security, since_year: int | None = None) -> list[ShareCount]:
        self._require_key()
        with self._cache_lock:
            store = self._stock_cache.pop(sec.provider_id, {})
        out: list[ShareCount] = []
        seen: set[date] = set()
        for year in self._years(since_year):
            for reprt in REPORTS:
                rows = self._stock_rows(sec.provider_id, year, reprt, store)
                for r in rows:
                    if r.get("se") != "합계":
                        continue
                    shares = parse_amount(r.get("istc_totqy"))
                    day = _parse_day(r.get("stlm_dt"))
                    if shares is None or day is None or day in seen:
                        continue
                    seen.add(day)
                    out.append(ShareCount(day, shares))
        return out
