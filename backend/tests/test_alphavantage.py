import json
import threading
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from app.calc.quarters import to_quarters
from app.models import Security
from app.providers.alphavantage import AlphaVantageProvider
from app.providers.base import ProviderError

FIX = Path(__file__).parent / "fixtures"
KEY = "SECRETKEY123"
IBM = Security("US", "IBM", "International Business Machines Corp", "USD", "IBM")

LIMIT_MSG = "Alpha Vantage 무료 요청 한도(하루 25회)를 넘었습니다. 내일 다시 시도해 주세요."
KEY_MSG = "Alpha Vantage 키를 확인해 주세요."
NO_KEY_MSG = "미국 종목을 보려면 설정에서 Alpha Vantage 키를 넣어 주세요. alphavantage.co에서 무료로 발급받을 수 있습니다."
FAIL_MSG = "Alpha Vantage에서 데이터를 받지 못했습니다."


def load(name):
    return json.loads((FIX / name).read_text())


class Server:
    """MockTransport handler: serves a body per function and counts requests."""

    def __init__(self, bodies=None, status=200):
        self.bodies = bodies if bodies is not None else {
            "INCOME_STATEMENT": load("av_ibm_income.json"),
            "BALANCE_SHEET": load("av_ibm_balance.json"),
            "EARNINGS": load("av_ibm_earnings.json"),
            "CASH_FLOW": load("av_ibm_cashflow.json"),
        }
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        fn = request.url.params["function"]
        body = self.bodies[fn]
        if isinstance(body, str):
            return httpx.Response(self.status, text=body)
        return httpx.Response(self.status, json=body)

    @property
    def functions(self):
        return [r.url.params["function"] for r in self.requests]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(server=None, key=KEY, clock=None, sleeps=None):
    server = server or Server()
    clock = clock or Clock()
    sleeps = sleeps if sleeps is not None else []
    client = httpx.Client(transport=httpx.MockTransport(server))
    return AlphaVantageProvider(key, client=client, sleep=sleeps.append, now=clock), server


def synth(income_quarters, balance_quarters=None, annual_end="2023-12-31", currency="USD", earnings=None, cashflow=None):
    """Synthetic responses. income_quarters: {date: (rev, op, net)}; balance_quarters: {date: (liab, equity, shares)}."""
    balance_quarters = balance_quarters if balance_quarters is not None else {}
    inc = {
        "annualReports": [{"fiscalDateEnding": annual_end}],
        "quarterlyReports": [
            {"fiscalDateEnding": d, "reportedCurrency": currency, "totalRevenue": str(v[0]),
             "operatingIncome": str(v[1]), "netIncome": str(v[2])}
            for d, v in sorted(income_quarters.items(), reverse=True)
        ],
    }
    bal = {
        "annualReports": [{"fiscalDateEnding": annual_end}],
        "quarterlyReports": [
            {"fiscalDateEnding": d, "reportedCurrency": currency, "totalLiabilities": str(v[0]),
             "totalShareholderEquity": str(v[1]), "commonStockSharesOutstanding": str(v[2])}
            for d, v in sorted(balance_quarters.items(), reverse=True)
        ],
    }
    earn = {"quarterlyEarnings": [{"fiscalDateEnding": d, "reportedDate": r} for d, r in (earnings or {}).items()]}
    return Server({"INCOME_STATEMENT": inc, "BALANCE_SHEET": bal, "EARNINGS": earn, "CASH_FLOW": cashflow if cashflow is not None else {}})


def by_key(prov, sec=IBM):
    return {(p.fiscal_year, p.kind): p for p in prov.raw_periods(sec)}


# ---- listing ---------------------------------------------------------------

def test_list_securities_filters_active_stocks():
    prov, server = make(Server({"LISTING_STATUS": (FIX / "av_listing_sample.csv").read_text()}))
    secs = prov.list_securities()
    assert Security("US", "IBM", "International Business Machines Corp", "USD", "IBM") in secs
    symbols = {s.code for s in secs}
    assert {"IBM", "AAPL"} <= symbols
    assert not symbols & {"ZZDEL", "ZZINA"}  # not Active
    all_rows = (FIX / "av_listing_sample.csv").read_text().splitlines()[1:]
    expected = [r.split(",")[0] for r in all_rows if r.split(",")[3] == "Stock" and r.split(",")[6] == "Active"]
    assert [s.code for s in secs] == expected  # ETFs excluded, order kept
    assert all(s.market == "US" and s.currency == "USD" and s.provider_id == s.code for s in secs)
    assert all(s.name == s.name.strip() for s in secs)
    assert "symbol" not in server.requests[0].url.params


def test_listing_json_error_follows_rules():
    prov, _ = make(Server({"LISTING_STATUS": json.dumps({"Information": "rate limit is 25 requests per day"})}))
    with pytest.raises(ProviderError) as e:
        prov.list_securities()
    assert str(e.value) == LIMIT_MSG


# ---- IBM real data ---------------------------------------------------------

def test_ibm_2025_periods():
    prov, _ = make()
    by = by_key(prov)
    assert by[(2025, "Q1")].period_end == date(2025, 3, 31)
    assert by[(2025, "Q1")].revenue == 14_541_000_000 and by[(2025, "Q1")].net_income == 1_055_000_000
    fy = by[(2025, "FY")]
    assert fy.period_end == date(2025, 12, 31) and fy.revenue == 67_536_000_000 and fy.net_income == 10_593_000_000
    q4 = [r for r in load("av_ibm_balance.json")["quarterlyReports"] if r["fiscalDateEnding"] == "2025-12-31"][0]
    assert fy.total_liabilities == float(q4["totalLiabilities"])
    assert fy.equity == fy.total_equity == float(q4["totalShareholderEquity"])
    assert fy.equity == fy.total_equity is not None


def test_to_quarters_restores_q4():
    prov, _ = make()
    qs = {q.period_end: q for q in to_quarters(prov.raw_periods(IBM))}
    assert qs[date(2025, 12, 31)].revenue == 19_687_000_000


def test_filed_is_reported_date():
    prov, _ = make()
    q = [p for p in prov.raw_periods(IBM) if p.period_end == date(2026, 9, 30)]
    assert len(q) == 1 and q[0].filed == date(2026, 10, 21)


def test_incomplete_year_has_no_fy():
    prov, _ = make()
    by = by_key(prov)
    assert {(2026, k) for k in ("Q1", "Q2", "Q3")} <= set(by)
    assert (2026, "FY") not in by


def test_share_counts():
    prov, _ = make()
    shares = prov.share_counts(IBM)
    assert shares[-1].day == date(2026, 9, 30) and shares[-1].shares == 953_523_487
    assert [s.day for s in shares] == sorted(s.day for s in shares)
    assert all(s.shares > 0 for s in shares)


# ---- synthetic -------------------------------------------------------------

def test_filed_fallback_plus_90_days():
    inc = {"2023-03-31": (1, 1, 1), "2023-06-30": (1, 1, 1)}
    server = synth(inc, earnings={"2023-03-31": "2023-05-02"})
    prov, _ = make(server)
    by = by_key(prov)
    assert by[(2023, "Q1")].filed == date(2023, 5, 2)
    assert by[(2023, "Q2")].filed == date(2023, 6, 30) + timedelta(days=90)


def test_filed_falls_back_to_same_month_entry():
    server = synth({"2023-04-01": (1, 1, 1)}, earnings={"2023-03-31": "2023-05-10"})  # 52/53-week date vs. calendar date
    prov, _ = make(server)
    (p,) = prov.raw_periods(IBM)
    assert (p.fiscal_year, p.kind, p.filed) == (2023, "Q1", date(2023, 5, 10))


def test_september_fiscal_year():
    inc = {
        "2022-12-31": (10, 1, 1), "2023-03-31": (20, 2, 2),
        "2023-06-30": (30, 3, 3), "2023-09-30": (40, 4, 4),
    }
    bal = {d: (5, 6, 7) for d in inc}
    prov, _ = make(synth(inc, bal, annual_end="2022-09-30"))
    by = by_key(prov)
    assert set(by) == {(2023, "Q1"), (2023, "Q2"), (2023, "Q3"), (2023, "FY")}
    assert by[(2023, "Q1")].period_end == date(2022, 12, 31)
    fy = by[(2023, "FY")]
    assert fy.period_end == date(2023, 9, 30) and fy.revenue == 100 and fy.net_income == 10
    assert fy.equity == 6 and fy.total_liabilities == 5


def test_53_week_dates():
    inc = {"2023-07-01": (1, 1, 1), "2023-10-01": (2, 1, 1), "2024-01-01": (3, 1, 1), "2024-03-30": (4, 1, 1)}
    prov, _ = make(synth(inc, annual_end="2023-12-30"))
    by = by_key(prov)
    # 07-01 -> June (Q2), 10-01 -> September (Q3), 03-30 -> March (Q1 of the next year)
    assert by[(2023, "Q2")].period_end == date(2023, 7, 1)
    assert by[(2023, "Q3")].period_end == date(2023, 10, 1)
    assert by[(2024, "Q1")].period_end == date(2024, 3, 30)
    assert (2023, "FY") not in by  # 2024-01-01 is December 2023, but there is no Q1 -> no FY


def test_53_week_full_year_builds_fy():
    inc = {"2023-04-01": (1, 1, 1), "2023-07-01": (2, 1, 1), "2023-10-01": (3, 1, 1), "2024-01-01": (4, 1, 1)}
    prov, _ = make(synth(inc, annual_end="2023-12-30"))
    by = by_key(prov)
    assert by[(2023, "FY")].revenue == 10 and by[(2023, "FY")].period_end == date(2024, 1, 1)


def test_quarter_off_the_fiscal_grid_is_dropped():
    inc = {"2023-03-31": (1, 1, 1), "2023-05-31": (2, 1, 1)}  # May is not a quarter end for December FY
    prov, _ = make(synth(inc))
    assert [p.period_end for p in prov.raw_periods(IBM)] == [date(2023, 3, 31)]


def test_one_sided_quarters_and_fy_sum_with_missing_flow():
    inc = {"2023-03-31": (1, 1, 1), "2023-06-30": (1, 1, 1), "2023-09-30": (1, 1, 1), "2023-12-31": (1, 1, 1)}
    bal = {"2023-03-31": (9, 8, 7), "2022-12-31": (3, 2, 1)}  # Q4 balance missing, 2022-12 only in balance
    server = synth(inc, bal)
    server.bodies["INCOME_STATEMENT"]["quarterlyReports"][0]["netIncome"] = "None"  # Q4 net income
    prov, _ = make(server)
    by = by_key(prov)
    assert by[(2023, "Q1")].equity == 8
    assert by[(2023, "Q2")].equity is None and by[(2023, "Q2")].revenue == 1
    assert by[(2023, "FY")].net_income is None and by[(2023, "FY")].revenue == 4
    assert by[(2023, "FY")].equity is None  # taken from Q4, which has no balance data


def test_none_strings_become_none():
    server = synth({"2023-03-31": (1, 1, 1)}, {"2023-03-31": (5, 6, 7)})
    q = server.bodies["INCOME_STATEMENT"]["quarterlyReports"][0]
    q.update(totalRevenue="None", operatingIncome="", netIncome="abc")
    server.bodies["BALANCE_SHEET"]["quarterlyReports"][0]["totalLiabilities"] = "None"
    prov, _ = make(server)
    (p,) = prov.raw_periods(IBM)
    assert p.revenue is None and p.operating_income is None and p.net_income is None
    assert p.total_liabilities is None and p.equity == 6 and p.total_equity == 6


def test_non_usd_raises():
    prov, _ = make(synth({"2023-03-31": (1, 1, 1)}, {"2023-03-31": (5, 6, 7)}, currency="JPY"))
    with pytest.raises(ProviderError) as e:
        prov.raw_periods(IBM)
    assert str(e.value) == "달러가 아닌 통화로 공시하는 종목은 아직 지원하지 않습니다."


# ---- requests, cache, errors ----------------------------------------------

def test_four_requests_for_periods_then_shares():
    prov, server = make()
    prov.raw_periods(IBM)
    prov.share_counts(IBM)
    assert sorted(server.functions) == ["BALANCE_SHEET", "CASH_FLOW", "EARNINGS", "INCOME_STATEMENT"]
    assert all(r.url.params["symbol"] == "IBM" for r in server.requests)


def test_latest_period_end_then_periods_four_requests():
    prov, server = make()
    assert prov.latest_period_end(IBM) == date(2026, 9, 30)
    prov.raw_periods(IBM)
    assert len(server.requests) == 4  # EARNINGS is cached; INCOME, BALANCE, CASH_FLOW are new


def test_cache_expires_after_ten_minutes():
    clock = Clock()
    prov, server = make(clock=clock)
    prov.latest_period_end(IBM)
    clock.t += 599
    prov.latest_period_end(IBM)
    assert len(server.requests) == 1
    clock.t += 2
    prov.latest_period_end(IBM)
    assert len(server.requests) == 2


def test_requests_are_paced():
    sleeps = []
    prov, _ = make(sleeps=sleeps)
    prov.raw_periods(IBM)
    assert len(sleeps) == 3 and all(s >= 1.2 for s in sleeps)  # nothing before the first request


def test_rate_limit_message_and_cooldown():
    clock = Clock()
    server = Server({"EARNINGS": {"Note": "Our standard API rate limit is 25 requests per day."}})
    prov, _ = make(server, clock=clock)
    with pytest.raises(ProviderError) as e:
        prov.latest_period_end(IBM)
    assert str(e.value) == LIMIT_MSG
    assert len(server.requests) == 1
    with pytest.raises(ProviderError) as e:
        prov.latest_period_end(IBM)
    assert str(e.value) == LIMIT_MSG and len(server.requests) == 1
    clock.t += 3601
    with pytest.raises(ProviderError):
        prov.latest_period_end(IBM)
    assert len(server.requests) == 2


@pytest.mark.parametrize("text", ["Thank you. Please slow down: call frequency is 1 call per second", "RATE LIMIT hit"])
def test_other_limit_phrases(text):
    prov, _ = make(Server({"EARNINGS": {"Information": text}}))
    with pytest.raises(ProviderError) as e:
        prov.latest_period_end(IBM)
    assert str(e.value) == LIMIT_MSG


def test_information_without_limit_is_key_error():
    bad = json.loads(
        "{\"Information\": \"The **demo** API key is for demo purposes only. Please claim your free API key at "
        "(https://www.alphavantage.co/support/#api-key) to explore our full API offerings. It takes fewer than 20 seconds.\"}"
    )
    clock = Clock()
    server = Server({"EARNINGS": bad})
    prov, _ = make(server, clock=clock)
    with pytest.raises(ProviderError) as e:
        prov.latest_period_end(IBM)
    assert str(e.value) == KEY_MSG
    with pytest.raises(ProviderError):
        prov.latest_period_end(IBM)
    assert len(server.requests) == 2  # a key error starts no cooldown


@pytest.mark.parametrize("body", [{}, {"Error Message": "Invalid API call."}])
def test_empty_object_means_no_fundamentals(body):
    server = Server({"INCOME_STATEMENT": body, "BALANCE_SHEET": body, "EARNINGS": body, "CASH_FLOW": body})
    prov, _ = make(server)
    assert prov.raw_periods(IBM) == []
    assert prov.share_counts(IBM) == []
    assert prov.latest_period_end(IBM) is None


def test_missing_key_raises_without_request():
    for key in (None, ""):
        prov, server = make(key=key)
        for call in (prov.list_securities, lambda: prov.raw_periods(IBM),
                     lambda: prov.share_counts(IBM), lambda: prov.latest_period_end(IBM)):
            with pytest.raises(ProviderError) as e:
                call()
            assert str(e.value) == NO_KEY_MSG
        assert server.requests == []


def test_http_500_raises_provider_error():
    prov, _ = make(Server({"EARNINGS": {}}, status=500))
    with pytest.raises(ProviderError) as e:
        prov.latest_period_end(IBM)
    assert str(e.value) == FAIL_MSG


def test_not_json_and_connection_failure_raise_provider_error():
    prov, _ = make(Server({"EARNINGS": "<html>oops</html>"}))
    with pytest.raises(ProviderError) as e:
        prov.latest_period_end(IBM)
    assert str(e.value) == FAIL_MSG

    def boom(request):
        raise httpx.ConnectError("no route", request=request)

    prov = AlphaVantageProvider(KEY, client=httpx.Client(transport=httpx.MockTransport(boom)), sleep=lambda s: None)
    with pytest.raises(ProviderError) as e:
        prov.latest_period_end(IBM)
    assert str(e.value) == FAIL_MSG


def test_error_message_has_no_key():
    cases = [
        Server({"EARNINGS": {"Information": "rate limit"}}),
        Server({"EARNINGS": {"Information": "bad key"}}),
        Server({"EARNINGS": {}}, status=500),
        Server({"EARNINGS": "garbage"}),
    ]
    for server in cases:
        prov, _ = make(server)
        with pytest.raises(ProviderError) as e:
            prov.latest_period_end(IBM)
        assert KEY not in str(e.value) and "alphavantage.co/query" not in str(e.value)
        assert KEY not in repr(e.value.__cause__) and KEY not in repr(e.value.__context__)


def test_listing_is_cached_for_ten_minutes():
    clock = Clock()
    prov, server = make(Server({"LISTING_STATUS": (FIX / "av_listing_sample.csv").read_text()}), clock=clock)
    first = prov.list_securities()
    assert prov.list_securities() == first and len(server.requests) == 1
    clock.t += 601
    prov.list_securities()
    assert len(server.requests) == 2


def test_unknown_symbol_costs_one_request_for_periods_and_shares():
    prov, server = make(Server({"INCOME_STATEMENT": {}, "BALANCE_SHEET": {}, "EARNINGS": {}}))
    assert prov.raw_periods(IBM) == [] and prov.share_counts(IBM) == []
    assert server.functions == ["INCOME_STATEMENT"]


def test_pacing_sleeps_only_the_remaining_interval():
    clock = Clock()
    sleeps = []
    prov, _ = make(clock=clock, sleeps=sleeps)
    prov.latest_period_end(IBM)
    clock.t += 0.5
    prov.raw_periods(IBM)  # INCOME 0.5 s after the first request: sleeps the remaining 0.7 s
    assert sleeps[0] == pytest.approx(0.7)
    sleeps.clear()
    clock.t += 3600
    prov2, _ = make(clock=clock, sleeps=sleeps)
    prov2.latest_period_end(IBM)
    clock.t += 3600
    prov2.raw_periods(IBM)
    # INCOME hours later: no sleep; BALANCE, the expired EARNINGS and CASH_FLOW follow at once: full wait each
    assert sleeps == [pytest.approx(1.2)] * 3


@pytest.mark.parametrize("bad", ["NaN", "inf", "-Infinity"])
def test_non_finite_numbers_become_none(bad):
    server = synth({"2023-03-31": (1, 1, 1)}, {"2023-03-31": (5, 6, 7)})
    server.bodies["INCOME_STATEMENT"]["quarterlyReports"][0]["totalRevenue"] = bad
    server.bodies["BALANCE_SHEET"]["quarterlyReports"][0]["commonStockSharesOutstanding"] = bad
    prov, _ = make(server)
    assert prov.raw_periods(IBM)[0].revenue is None
    assert prov.share_counts(IBM) == []


def test_concurrent_listing_calls_send_one_request():
    csv_text = (FIX / "av_listing_sample.csv").read_text()
    started = threading.Event()
    release = threading.Event()
    count = []

    def handler(request):
        count.append(request)
        started.set()
        release.wait(5)  # the first request is in flight while the second thread queues on the lock
        return httpx.Response(200, text=csv_text)

    prov = AlphaVantageProvider(KEY, client=httpx.Client(transport=httpx.MockTransport(handler)),
                                sleep=lambda s: None, now=Clock())
    results = []
    t1 = threading.Thread(target=lambda: results.append(prov.list_securities()))
    t2 = threading.Thread(target=lambda: results.append(prov.list_securities()))
    t1.start()
    assert started.wait(5)
    t2.start()
    release.set()
    t1.join(5)
    t2.join(5)
    assert len(count) == 1 and len(results) == 2 and results[0] == results[1] and results[0]


def test_listing_error_body_is_not_cached():
    server = Server({"LISTING_STATUS": json.dumps({"Information": "rate limit is 25 requests per day"})})
    prov, _ = make(server, clock=Clock())
    for _ in range(2):
        with pytest.raises(ProviderError):
            prov.list_securities()
    assert len(server.requests) == 1  # second call is blocked by the cooldown, not served from a cache
    bad = Server({"LISTING_STATUS": "garbage,no,header\n"})
    prov2, _ = make(bad, clock=Clock())
    for _ in range(2):
        with pytest.raises(ProviderError):
            prov2.list_securities()
    assert len(bad.requests) == 2  # a malformed body is not cached either


def _with_currencies(newest, older):
    server = synth({"2023-03-31": (1, 1, 1), "2023-06-30": (2, 1, 1)}, {"2023-03-31": (5, 6, 7), "2023-06-30": (5, 6, 7)})
    for body in (server.bodies["INCOME_STATEMENT"], server.bodies["BALANCE_SHEET"]):
        body["quarterlyReports"][0]["reportedCurrency"] = newest  # newest first
        body["quarterlyReports"][1]["reportedCurrency"] = older
    return server


def test_unknown_newest_currency_falls_back_to_older_known_one():
    prov, _ = make(_with_currencies("None", "USD"))
    assert len(prov.raw_periods(IBM)) == 2
    prov, _ = make(_with_currencies("", "USD"))
    assert len(prov.raw_periods(IBM)) == 2


def test_unknown_newest_currency_with_older_non_usd_raises():
    prov, _ = make(_with_currencies("None", "TWD"))
    with pytest.raises(ProviderError) as e:
        prov.raw_periods(IBM)
    assert str(e.value) == "달러가 아닌 통화로 공시하는 종목은 아직 지원하지 않습니다."


def test_all_currencies_unknown_assumes_usd():
    prov, _ = make(_with_currencies("None", "None"))
    assert len(prov.raw_periods(IBM)) == 2


def test_provider_declares_shares_split_adjusted():
    assert AlphaVantageProvider.shares_split_adjusted is True


# ---- cash flow --------------------------------------------------------------

def test_cash_flow_quarter_and_fy_sum():
    prov, server = make()
    by = by_key(prov)
    q = by[(2025, "Q1")]
    assert q.period_end == date(2025, 3, 31)
    assert q.operating_cash_flow == 4370000000 and q.capex == 395000000
    assert by[(2025, "FY")].operating_cash_flow == 4370000000 + 1701000000 + 3082000000 + 4040000000 == 13193000000
    assert server.functions.count("CASH_FLOW") == 1


def test_unknown_symbol_does_not_request_cash_flow():
    prov, server = make(Server({"INCOME_STATEMENT": {}, "BALANCE_SHEET": {}, "EARNINGS": {}, "CASH_FLOW": {}}))
    assert prov.raw_periods(IBM) == []
    assert "CASH_FLOW" not in server.functions


def test_cash_flow_without_quarterly_reports_only_nulls_the_two_values():
    server = Server({
        "INCOME_STATEMENT": load("av_ibm_income.json"), "BALANCE_SHEET": load("av_ibm_balance.json"),
        "EARNINGS": load("av_ibm_earnings.json"), "CASH_FLOW": {},
    })
    prov, _ = make(server)
    by = by_key(prov)
    ref = by_key(make()[0])
    assert all(p.operating_cash_flow is None and p.capex is None for p in by.values())
    assert by[(2025, "Q1")].revenue == ref[(2025, "Q1")].revenue is not None
    assert by[(2025, "FY")].net_income == ref[(2025, "FY")].net_income


def test_capex_none_string_and_negative_value():
    cf = {"quarterlyReports": [
        {"fiscalDateEnding": "2023-03-31", "operatingCashflow": "10", "capitalExpenditures": "None"},
        {"fiscalDateEnding": "2023-06-30", "operatingCashflow": "20", "capitalExpenditures": "-7"},
    ]}
    prov, _ = make(synth({"2023-03-31": (1, 1, 1), "2023-06-30": (1, 1, 1)}, cashflow=cf))
    by = by_key(prov)
    assert by[(2023, "Q1")].capex is None and by[(2023, "Q1")].operating_cash_flow == 10
    assert by[(2023, "Q2")].capex == 7
