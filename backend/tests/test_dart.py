import copy
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.calc.quarters import to_quarters
from app.config import Settings
from app.main import build_fundamentals
from app.models import Security
from app.providers.alphavantage import AlphaVantageProvider
from app.providers.base import ProviderError
from app.providers.dart import DartProvider, parse_amount

FIX = Path(__file__).parent / "fixtures"
KEY = "SECRET-KEY-123"
SAMSUNG = Security("KR", "005930", "삼성전자", "KRW", "00126380")


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


STMT = {r: load(f"dart_samsung_2023_{r}.json") for r in ("11013", "11012", "11014", "11011")}
STOCK = {"11011": load("dart_samsung_2023_stock_11011.json"), "11013": load("dart_samsung_2023_stock_11013.json")}
# No fixtures were saved for these two; derive them from the real ones with the right period date.
STOCK["11012"] = copy.deepcopy(STOCK["11011"])
for _r in STOCK["11012"]["list"]:
    _r["stlm_dt"] = "2023-06-30"
STOCK["11014"] = copy.deepcopy(STOCK["11013"])
for _r in STOCK["11014"]["list"]:
    _r["stlm_dt"] = "2023-09-30"

NO_DATA = {"status": "013", "message": "조회된 데이타가 없습니다."}


class Server:
    """MockTransport handler. Records requests; responses overridable per (path, year, reprt, fs_div)."""

    def __init__(self, stmt=None, stock=None, fixed=None):
        self.stmt = STMT if stmt is None else stmt
        self.stock = STOCK if stock is None else stock
        self.fixed = fixed  # if set: every request answers this JSON
        self.requests: list[httpx.Request] = []
        self.ofs_only = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        q = req.url.params
        if self.fixed is not None:
            return httpx.Response(200, json=self.fixed)
        path = req.url.path.rsplit("/", 1)[-1]
        if q["bsns_year"] != "2023":
            return httpx.Response(200, json=NO_DATA)
        if path == "fnlttSinglAcntAll.json":
            if (q["fs_div"] == "OFS") != self.ofs_only:
                return httpx.Response(200, json=NO_DATA)
            return httpx.Response(200, json=self.stmt.get(q["reprt_code"], NO_DATA))
        if path == "stockTotqySttus.json":
            return httpx.Response(200, json=self.stock.get(q["reprt_code"], NO_DATA))
        raise AssertionError(path)

    def calls(self, path):
        return [r for r in self.requests if r.url.path.endswith(path)]


def make(server=None, key=KEY, **kw):
    server = server or Server()
    kw.setdefault("sleep", lambda s: None)
    return DartProvider(key, client=httpx.Client(transport=httpx.MockTransport(server)), **kw), server


def by_key(periods):
    return {(p.fiscal_year, p.kind): p for p in periods}


def test_list_securities_only_listed():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", (FIX / "dart_corpcode_sample.xml").read_bytes())
    prov = DartProvider(KEY, client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=buf.getvalue()))), sleep=lambda s: None)
    secs = prov.list_securities()
    assert secs and all(s.market == "KR" and s.currency == "KRW" and len(s.code) == 6 for s in secs)
    assert Security("KR", "005930", "삼성전자", "KRW", "00126380") in secs
    xml = (FIX / "dart_corpcode_sample.xml").read_text(encoding="utf-8")
    assert len(secs) < xml.count("<list>")  # unlisted companies are dropped


def test_samsung_2023_periods():
    prov, _ = make()
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert set(by) == {(2023, "Q1"), (2023, "Q2"), (2023, "Q3"), (2023, "FY")}
    fy = by[(2023, "FY")]
    assert fy.period_end == date(2023, 12, 31)
    assert fy.revenue == 258_935_494_000_000
    assert fy.operating_income == 6_566_976_000_000
    assert fy.net_income == 14_473_401_000_000
    assert fy.equity == 353_233_775_000_000
    assert fy.total_equity == 363_677_865_000_000
    assert fy.total_liabilities == 92_228_115_000_000
    assert fy.filed == date(2024, 3, 12)
    assert by[(2023, "Q1")].filed == date(2023, 5, 15)
    assert by[(2023, "Q1")].period_end == date(2023, 3, 31)
    assert by[(2023, "Q2")].period_end == date(2023, 6, 30)
    assert by[(2023, "Q3")].period_end == date(2023, 9, 30)


def test_quarter_uses_three_month_amount():
    prov, _ = make()
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert by[(2023, "Q2")].revenue == 60_005_533_000_000  # not the 123.75T cumulative
    assert by[(2023, "Q3")].revenue == 67_404_652_000_000
    assert by[(2023, "Q2")].net_income == 1_547_018_000_000


def test_derived_q4_and_quarters_sum_to_fy():
    prov, _ = make()
    qs = to_quarters(prov.raw_periods(SAMSUNG, since_year=2023))
    assert [q.period_end for q in qs] == [date(2023, 3, 31), date(2023, 6, 30), date(2023, 9, 30), date(2023, 12, 31)]
    assert sum(q.revenue for q in qs) == 258_935_494_000_000
    assert qs[3].revenue == 258_935_494_000_000 - 63_745_371_000_000 - 60_005_533_000_000 - 67_404_652_000_000


def test_sce_equity_rows_are_ignored():
    stmt = copy.deepcopy(STMT)
    rows = stmt["11011"]["list"]
    sce = next(r for r in rows if r["sj_div"] == "SCE" and r["account_id"] == "ifrs-full_Equity")
    sce["thstrm_amount"] = "1"
    rows.insert(0, dict(sce, thstrm_amount="2"))  # SCE row placed before the BS row
    # also an SCE/CF profit row ahead of everything
    rows.insert(0, dict(sce, account_id="ifrs-full_ProfitLossAttributableToOwnersOfParent", thstrm_amount="3"))
    rows.insert(0, dict(sce, sj_div="CF", account_id="ifrs-full_Revenue", thstrm_amount="4"))
    prov, _ = make(Server(stmt=stmt))
    fy = by_key(prov.raw_periods(SAMSUNG, since_year=2023))[(2023, "FY")]
    assert fy.total_equity == 363_677_865_000_000
    assert fy.equity == 353_233_775_000_000
    assert fy.net_income == 14_473_401_000_000
    assert fy.revenue == 258_935_494_000_000


def test_is_preferred_over_cis_and_cis_used_when_no_is():
    stmt = copy.deepcopy(STMT)
    rows = stmt["11011"]["list"]
    rev = next(r for r in rows if r["sj_div"] == "IS" and r["account_id"] == "ifrs-full_Revenue")
    rows.insert(0, dict(rev, sj_div="CIS", thstrm_amount="5"))  # CIS first, must lose to IS
    stmt["11013"]["list"] = [dict(r, sj_div="CIS") if r["sj_div"] == "IS" else r for r in stmt["11013"]["list"]]
    prov, _ = make(Server(stmt=stmt))
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert by[(2023, "FY")].revenue == 258_935_494_000_000
    assert by[(2023, "Q1")].revenue == 63_745_371_000_000  # only CIS available


def test_net_income_and_equity_fallbacks():
    stmt = copy.deepcopy(STMT)
    stmt["11011"]["list"] = [
        r
        for r in stmt["11011"]["list"]
        if r["account_id"] not in ("ifrs-full_ProfitLossAttributableToOwnersOfParent", "ifrs-full_EquityAttributableToOwnersOfParent")
    ]
    prov, _ = make(Server(stmt=stmt))
    fy = by_key(prov.raw_periods(SAMSUNG, since_year=2023))[(2023, "FY")]
    profit_is = next(r for r in STMT["11011"]["list"] if r["sj_div"] == "IS" and r["account_id"] == "ifrs-full_ProfitLoss")
    assert fy.net_income == float(profit_is["thstrm_amount"])
    assert fy.equity == fy.total_equity == 363_677_865_000_000


def test_falls_back_to_ofs_when_cfs_missing():
    server = Server()
    server.ofs_only = True
    prov, _ = make(server)
    periods = prov.raw_periods(SAMSUNG, since_year=2023)
    assert len(periods) == 4
    fs = [r.url.params["fs_div"] for r in server.calls("fnlttSinglAcntAll.json") if r.url.params["bsns_year"] == "2023"]
    assert fs.count("CFS") == 4 and fs.count("OFS") == 4


def test_report_without_data_in_cfs_and_ofs_is_skipped():
    stmt = {k: v for k, v in STMT.items() if k != "11012"}
    prov, server = make(Server(stmt=stmt))
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert set(k for _, k in by) == {"Q1", "Q3", "FY"}
    # no period date lookup for a report that has no statements
    stock_reports = [r.url.params["reprt_code"] for r in server.calls("stockTotqySttus.json") if r.url.params["bsns_year"] == "2023"]
    assert "11012" not in stock_reports


def test_report_with_rows_but_no_known_accounts_is_skipped():
    stmt = copy.deepcopy(STMT)
    stmt["11013"]["list"] = [r for r in stmt["11013"]["list"] if r["account_id"] == "ifrs-full_Assets"]
    assert stmt["11013"]["list"]
    prov, _ = make(Server(stmt=stmt))
    assert (2023, "Q1") not in by_key(prov.raw_periods(SAMSUNG, since_year=2023))


def test_period_end_comes_from_stock_stlm_dt():
    stock = copy.deepcopy(STOCK)
    for r in stock["11013"]["list"]:
        r["stlm_dt"] = "2023-04-30"  # e.g. a non-December fiscal year
    prov, _ = make(Server(stock=stock))
    assert by_key(prov.raw_periods(SAMSUNG, since_year=2023))[(2023, "Q1")].period_end == date(2023, 4, 30)


@pytest.mark.parametrize("missing", ["no_field", "no_data"])
def test_period_end_fallback_is_calendar_quarter_end(missing):
    stock = copy.deepcopy(STOCK)
    for rep in ("11013", "11012", "11014", "11011"):
        if missing == "no_data":
            stock[rep] = NO_DATA
        else:
            for r in stock[rep]["list"]:
                del r["stlm_dt"]
    prov, _ = make(Server(stock=stock))
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert [by[(2023, k)].period_end for k in ("Q1", "Q2", "Q3", "FY")] == [
        date(2023, 3, 31), date(2023, 6, 30), date(2023, 9, 30), date(2023, 12, 31)
    ]


def test_no_duplicate_period_end_or_fiscal_kind():
    stock = copy.deepcopy(STOCK)
    for r in stock["11012"]["list"]:
        r["stlm_dt"] = "2023-03-31"  # collides with Q1
    prov, _ = make(Server(stock=stock))
    periods = prov.raw_periods(SAMSUNG, since_year=2023)
    assert len({p.period_end for p in periods}) == len(periods)
    assert len({(p.fiscal_year, p.kind) for p in periods}) == len(periods)
    assert (2023, "Q2") not in by_key(periods)


def test_share_counts_include_preferred_and_skip_dashes():
    prov, _ = make()
    counts = prov.share_counts(SAMSUNG, since_year=2023)
    assert {(c.day, c.shares) for c in counts} == {
        (date(2023, 6, 30), 6_792_669_250),  # 반기 (derived from the 사업보고서 fixture)
        (date(2023, 12, 31), 6_792_669_250),
    }
    fy = next(c for c in counts if c.day == date(2023, 12, 31))
    assert fy.shares == 5_969_782_550 + 822_886_700


def test_stock_endpoint_called_once_per_report_for_both_methods():
    prov, server = make()
    prov.raw_periods(SAMSUNG, since_year=2023)
    prov.share_counts(SAMSUNG, since_year=2023)
    reqs = [(r.url.params["bsns_year"], r.url.params["reprt_code"]) for r in server.calls("stockTotqySttus.json")]
    assert len(reqs) == len(set(reqs))
    assert ("2023", "11011") in reqs


def test_share_counts_alone_works():
    prov, server = make()
    assert len(prov.share_counts(SAMSUNG, since_year=2023)) == 2
    assert server.calls("stockTotqySttus.json") and not server.calls("fnlttSinglAcntAll.json")


def test_share_counts_consumes_the_cache():
    prov, server = make()
    prov.raw_periods(SAMSUNG, since_year=2023)
    prov.share_counts(SAMSUNG, since_year=2023)
    n = len(server.calls("stockTotqySttus.json"))
    prov.share_counts(SAMSUNG, since_year=2023)  # entry was popped: fetched again
    assert len(server.calls("stockTotqySttus.json")) == 2 * n


def test_second_raw_periods_rerequests_everything():
    stmt = {k: v for k, v in STMT.items() if k != "11014"}
    server = Server(stmt=stmt)
    prov, _ = make(server)
    assert (2023, "Q3") not in by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    server.stmt = STMT  # the Q3 filing appears
    server.requests.clear()
    assert (2023, "Q3") in by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert server.calls("fnlttSinglAcntAll.json") and server.calls("stockTotqySttus.json")


def corp_server(only_corp_marker):
    """Serves fixture data whose revenue/share counts are scaled per corp_code."""
    scale = {"00126380": 1, "00164779": 2}

    def handler(req):
        q = req.url.params
        corp = q["corp_code"]
        if q["bsns_year"] != "2023":
            return httpx.Response(200, json=NO_DATA)
        path = req.url.path.rsplit("/", 1)[-1]
        if path == "fnlttSinglAcntAll.json":
            body = copy.deepcopy(STMT[q["reprt_code"]])
            for r in body["list"]:
                for f in ("thstrm_amount", "thstrm_add_amount"):
                    if r.get(f) not in (None, "", "-"):
                        r[f] = str(int(r[f]) * scale[corp])
        else:
            body = copy.deepcopy(STOCK[q["reprt_code"]])
            for r in body["list"]:
                if r["istc_totqy"] != "-":
                    r["istc_totqy"] = f"{int(r['istc_totqy'].replace(',', '')) * scale[corp]:,}"
        return httpx.Response(200, json=body)

    return handler


HYNIX = Security("KR", "000660", "SK하이닉스", "KRW", "00164779")


def test_two_corps_interleaved_do_not_mix():
    prov = DartProvider(KEY, client=httpx.Client(transport=httpx.MockTransport(corp_server(None))), sleep=lambda s: None)
    a = prov.raw_periods(SAMSUNG, since_year=2023)
    b = prov.raw_periods(HYNIX, since_year=2023)
    sa = prov.share_counts(SAMSUNG, since_year=2023)  # Samsung's cache entry must not be Hynix's
    sb = prov.share_counts(HYNIX, since_year=2023)
    assert by_key(a)[(2023, "FY")].revenue == 258_935_494_000_000
    assert by_key(b)[(2023, "FY")].revenue == 2 * 258_935_494_000_000
    assert {c.shares for c in sa} == {6_792_669_250}
    assert {c.shares for c in sb} == {2 * 6_792_669_250}


def test_two_threads_do_not_mix():
    """Two securities fetched from two threads each get their own statements and share counts."""
    import threading

    prov = DartProvider(KEY, client=httpx.Client(transport=httpx.MockTransport(corp_server(None))), sleep=lambda s: None)
    out = {}

    def run(sec):
        out[sec.code] = (prov.raw_periods(sec, since_year=2023), prov.share_counts(sec, since_year=2023))

    ts = [threading.Thread(target=run, args=(s,)) for s in (SAMSUNG, HYNIX)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    for sec, k in ((SAMSUNG, 1), (HYNIX, 2)):
        raw, shares = out[sec.code]
        assert by_key(raw)[(2023, "FY")].revenue == k * 258_935_494_000_000
        assert {c.shares for c in shares} == {k * 6_792_669_250}


def _legacy(stmt):
    out = copy.deepcopy(stmt)
    for rep in out.values():
        for r in rep["list"]:
            r["account_id"] = r["account_id"].replace("ifrs-full_", "ifrs_")
    return out


def test_legacy_ifrs_prefix_accounts_are_matched():
    prov, _ = make(Server(stmt=_legacy(STMT)))
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    fy = by[(2023, "FY")]
    assert fy.revenue == 258_935_494_000_000
    assert fy.operating_income == 6_566_976_000_000
    assert fy.net_income == 14_473_401_000_000
    assert fy.equity == 353_233_775_000_000
    assert fy.total_equity == 363_677_865_000_000
    assert fy.total_liabilities == 92_228_115_000_000
    assert by[(2023, "Q2")].revenue == 60_005_533_000_000


def test_legacy_prefix_keeps_sj_div_rules_and_fallbacks():
    stmt = _legacy(STMT)
    rows = stmt["11011"]["list"]
    sce = next(r for r in rows if r["sj_div"] == "SCE" and r["account_id"] == "ifrs_Equity")
    rows.insert(0, dict(sce, thstrm_amount="2"))
    rows.insert(0, dict(sce, sj_div="CF", account_id="ifrs_Revenue", thstrm_amount="4"))
    stmt["11011"]["list"] = [r for r in rows if r["account_id"] not in ("ifrs_ProfitLossAttributableToOwnersOfParent", "ifrs_EquityAttributableToOwnersOfParent")]
    prov, _ = make(Server(stmt=stmt))
    fy = by_key(prov.raw_periods(SAMSUNG, since_year=2023))[(2023, "FY")]
    profit_is = next(r for r in STMT["11011"]["list"] if r["sj_div"] == "IS" and r["account_id"] == "ifrs-full_ProfitLoss")
    assert fy.revenue == 258_935_494_000_000
    assert fy.total_equity == 363_677_865_000_000 and fy.equity == fy.total_equity
    assert fy.net_income == float(profit_is["thstrm_amount"])


def test_httpx_logger_does_not_log_requests():
    import logging

    logging.getLogger("httpx").setLevel(logging.INFO)
    make()
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


def test_since_year_limits_requested_years():
    prov, server = make()
    prov.raw_periods(SAMSUNG, since_year=2025)
    years = {r.url.params["bsns_year"] for r in server.requests}
    assert years == {str(y) for y in range(2025, date.today().year + 1)}


def test_default_first_year_is_2016_and_since_year_cannot_go_below():
    prov, server = make()
    prov.raw_periods(SAMSUNG)
    assert min(r.url.params["bsns_year"] for r in server.requests) == "2016"
    prov, server = make()
    prov.raw_periods(SAMSUNG, since_year=2000)
    assert min(r.url.params["bsns_year"] for r in server.requests) == "2016"


def test_amount_parsing():
    assert parse_amount("1,234") == 1234.0
    assert parse_amount("-1,234") == -1234.0
    assert parse_amount("") is None
    assert parse_amount("-") is None
    assert parse_amount(None) is None
    assert parse_amount("abc") is None


def test_missing_key_message_and_no_request():
    server = Server()
    prov, _ = make(server, key=None)
    for call in (prov.list_securities, lambda: prov.raw_periods(SAMSUNG), lambda: prov.share_counts(SAMSUNG)):
        with pytest.raises(ProviderError) as e:
            call()
        assert str(e.value) == ".env에 DART_API_KEY를 설정해 주세요. opendart.fss.or.kr에서 무료로 발급받을 수 있습니다."
    assert server.requests == []


def test_status_020_is_limit_error():
    prov, _ = make(Server(fixed={"status": "020", "message": "limit"}))
    with pytest.raises(ProviderError) as e:
        prov.raw_periods(SAMSUNG, since_year=2023)
    assert str(e.value) == "OpenDART 일일 요청 한도를 넘었습니다. 내일 다시 시도해 주세요."


def test_status_013_is_empty_not_error():
    prov, _ = make(Server(fixed=NO_DATA))
    assert prov.raw_periods(SAMSUNG, since_year=2023) == []
    assert prov.share_counts(SAMSUNG, since_year=2023) == []


def test_other_status_is_generic_error():
    prov, _ = make(Server(fixed={"status": "800", "message": "x"}))
    with pytest.raises(ProviderError, match="OpenDART에서 데이터를 받지 못했습니다."):
        prov.raw_periods(SAMSUNG, since_year=2023)


def test_key_sent_as_crtfc_key_and_never_in_error_messages():
    prov, server = make()
    prov.raw_periods(SAMSUNG, since_year=2023)
    assert all(r.url.params["crtfc_key"] == KEY for r in server.requests)

    def boom(req):
        raise httpx.ConnectError(f"cannot connect {req.url}", request=req)

    cases = [
        boom,
        lambda r: httpx.Response(500, text="oops"),
        lambda r: httpx.Response(200, text="not json"),
        lambda r: httpx.Response(200, json={"status": "020"}),
        lambda r: httpx.Response(200, json={"status": "800"}),
    ]
    for handler in cases:
        p = DartProvider(KEY, client=httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)
        for call in (lambda: p.raw_periods(SAMSUNG, since_year=2023), lambda: p.share_counts(SAMSUNG, since_year=2023), p.list_securities):
            with pytest.raises(ProviderError) as e:
                call()
            assert KEY not in str(e.value) and "crtfc_key" not in str(e.value)
            assert e.value.__cause__ is None and (e.value.__context__ is None or e.value.__suppress_context__)


def test_requests_are_paced():
    events = []
    server = Server()

    def handler(req):
        events.append("req")
        return server(req)

    prov = DartProvider(
        KEY,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda s: events.append(("sleep", s)),
    )
    prov.raw_periods(SAMSUNG, since_year=date.today().year)
    reqs = events.count("req")
    sleeps = [e[1] for e in events if e != "req"]
    assert reqs >= 4 and len(sleeps) == reqs - 1
    assert all(d >= 0.05 for d in sleeps)
    assert events[0] == "req" and all(a == "req" or b == "req" for a, b in zip(events, events[1:]))


def test_build_fundamentals_wires_dart_for_kr():
    fund = build_fundamentals(
        Settings(dart_api_key="k", alphavantage_api_key="a", sec_contact_email=None, db_path=Path("x.db"))
    )
    assert isinstance(fund["KR"], DartProvider)
    assert isinstance(fund["US"], AlphaVantageProvider)


def test_share_counts_fetches_years_missing_from_the_raw_periods_cache():
    # F5: periods are fetched from 2023, shares from 2022; 2022 stock rows are not in the cache.
    prov, server = make()
    prov.raw_periods(SAMSUNG, since_year=2023)
    before = [(r.url.params["bsns_year"], r.url.params["reprt_code"]) for r in server.calls("stockTotqySttus.json")]
    counts = prov.share_counts(SAMSUNG, since_year=2022)
    after = [(r.url.params["bsns_year"], r.url.params["reprt_code"]) for r in server.calls("stockTotqySttus.json")]
    new = after[len(before):]
    assert {(y, rep) for y, rep in new if y == "2022"} == {("2022", rep) for rep in ("11013", "11012", "11014", "11011")}
    assert not [x for x in new if x[0] == "2023"]  # 2023 came from the cache
    assert {c.day for c in counts} == {date(2023, 6, 30), date(2023, 12, 31)}


# ---- F7: Q1+Q2+Q3 vs Q3 cumulative cross-check -------------------------------------


def test_cumulative_cross_check_passes_for_real_samsung_data():
    prov, _ = make()
    assert set(by_key(prov.raw_periods(SAMSUNG, since_year=2023))) == {
        (2023, "Q1"), (2023, "Q2"), (2023, "Q3"), (2023, "FY")
    }


def _cumulative_in_thstrm(stmt, accounts):
    """Doctor Q2/Q3 so that thstrm_amount holds the cumulative value (a filer reporting YTD there)."""
    out = copy.deepcopy(stmt)
    for rep in ("11012", "11014"):
        for r in out[rep]["list"]:
            if r["sj_div"] in ("IS", "CIS") and r["account_id"] in accounts and r.get("thstrm_add_amount"):
                r["thstrm_amount"] = r["thstrm_add_amount"]
    return out


def test_year_dropped_when_quarters_are_cumulative_revenue_and_net():
    stmt = _cumulative_in_thstrm(STMT, {"ifrs-full_Revenue", "ifrs-full_ProfitLossAttributableToOwnersOfParent"})
    prov, _ = make(Server(stmt=stmt))
    assert [p for p in prov.raw_periods(SAMSUNG, since_year=2023) if p.fiscal_year == 2023] == []


def test_year_dropped_when_only_net_income_is_cumulative():
    stmt = _cumulative_in_thstrm(STMT, {"ifrs-full_ProfitLossAttributableToOwnersOfParent"})
    prov, _ = make(Server(stmt=stmt))
    assert prov.raw_periods(SAMSUNG, since_year=2023) == []


def test_cross_check_uses_the_picked_revenue_row():
    # A CIS revenue row with a wrong cumulative must not be compared when the IS row was picked.
    stmt = copy.deepcopy(STMT)
    rows = stmt["11014"]["list"]
    rev = next(r for r in rows if r["sj_div"] == "IS" and r["account_id"] == "ifrs-full_Revenue")
    rows.append(dict(rev, sj_div="CIS", thstrm_add_amount="1"))
    prov, _ = make(Server(stmt=stmt))
    assert len(prov.raw_periods(SAMSUNG, since_year=2023)) == 4


@pytest.mark.parametrize("factor,kept", [(1.009, 4), (1.02, 0)])
def test_cross_check_tolerance_is_one_percent(factor, kept):
    stmt = copy.deepcopy(STMT)
    rev = next(r for r in stmt["11014"]["list"] if r["sj_div"] == "IS" and r["account_id"] == "ifrs-full_Revenue")
    rev["thstrm_add_amount"] = str(round(int(rev["thstrm_add_amount"]) * factor))
    prov, _ = make(Server(stmt=stmt))
    assert len(prov.raw_periods(SAMSUNG, since_year=2023)) == kept


def test_cross_check_skipped_without_cumulative_amount():
    stmt = _cumulative_in_thstrm(STMT, {"ifrs-full_Revenue", "ifrs-full_ProfitLossAttributableToOwnersOfParent"})
    for r in stmt["11014"]["list"]:
        r.pop("thstrm_add_amount", None)
    prov, _ = make(Server(stmt=stmt))
    assert len(prov.raw_periods(SAMSUNG, since_year=2023)) == 4  # nothing to compare against


def test_cross_check_skipped_when_a_quarter_is_missing():
    stmt = _cumulative_in_thstrm({k: v for k, v in STMT.items() if k != "11013"}, {"ifrs-full_Revenue"})
    prov, _ = make(Server(stmt=stmt))
    assert set(k for _, k in by_key(prov.raw_periods(SAMSUNG, since_year=2023))) == {"Q2", "Q3", "FY"}


# ---- cash flow ----------------------------------------------------------------

M = 1_000_000


def test_cash_flow_standalone_values():
    prov, _ = make()
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    got = {k: (p.operating_cash_flow, p.capex) for k, p in by.items()}
    assert got[(2023, "Q1")] == (6291774 * M, 13243589 * M)
    assert got[(2023, "Q2")] == ((14461689 - 6291774) * M, (29373990 - 13243589) * M)
    assert got[(2023, "Q3")] == ((24192198 - 14461689) * M, (42398379 - 29373990) * M)
    assert got[(2023, "FY")] == (44137427 * M, 57611292 * M)


def test_cash_flow_without_q1_report():
    stmt = dict(STMT)
    stmt["11013"] = NO_DATA
    prov, _ = make(Server(stmt=stmt))
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert (2023, "Q1") not in by
    q2, q3 = by[(2023, "Q2")], by[(2023, "Q3")]
    assert q2.operating_cash_flow is None and q2.capex is None
    assert q3.operating_cash_flow == (24192198 - 14461689) * M
    assert q3.capex == (42398379 - 29373990) * M


def test_negative_capex_is_stored_positive():
    stmt = copy.deepcopy(STMT)
    for rep in stmt.values():
        for r in rep["list"]:
            if r["account_id"] == "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities":
                r["thstrm_amount"] = "-" + r["thstrm_amount"].lstrip("-")
    prov, _ = make(Server(stmt=stmt))
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert by[(2023, "FY")].capex == 57611292 * M
    assert by[(2023, "Q1")].capex == 13243589 * M


def test_cash_flow_without_half_year_report_leaves_q3_none():
    stmt = dict(STMT)
    stmt["11012"] = NO_DATA
    prov, _ = make(Server(stmt=stmt))
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert (2023, "Q2") not in by
    assert by[(2023, "Q1")].operating_cash_flow == 6291774 * M
    q3 = by[(2023, "Q3")]
    assert q3.operating_cash_flow is None and q3.capex is None


def test_report_with_only_cash_flow_rows_creates_no_period():
    stmt = copy.deepcopy(STMT)
    stmt["11013"]["list"] = [r for r in stmt["11013"]["list"] if r["sj_div"] == "CF"]
    prov, _ = make(Server(stmt=stmt))
    by = by_key(prov.raw_periods(SAMSUNG, since_year=2023))
    assert (2023, "Q1") not in by
