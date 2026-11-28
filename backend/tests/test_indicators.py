import time
from datetime import date, timedelta

import pytest

from app.calc.indicators import INDICATORS, IndicatorMeta, available, compute
from app.models import PriceBar, Quarter, ShareCount

PERIOD_ENDS = [
    date(2023, 3, 31),
    date(2023, 6, 30),
    date(2023, 9, 30),
    date(2023, 12, 31),
    date(2024, 3, 31),
]


def make_quarter(period_end, ni, **overrides):
    fields = dict(
        period_end=period_end,
        filed=period_end + timedelta(days=45),
        revenue=ni * 10,
        operating_income=ni * 2,
        net_income=ni,
        equity=200,
        total_equity=220,
        total_liabilities=110,
        operating_cash_flow=ni * 3,
        capex=ni,
    )
    fields.update(overrides)
    return Quarter(**fields)


def make_quarters(net_incomes):
    return [make_quarter(pe, ni) for pe, ni in zip(PERIOD_ENDS, net_incomes)]


def weekdays(first, last):
    d = first
    while d <= last:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


Q = make_quarters([10, 11, 12, 13, 14])
P = [PriceBar(d, 50.0, 50.0) for d in weekdays(date(2023, 1, 2), date(2024, 6, 28))]
S = [ShareCount(date(2023, 1, 1), 10)]


def value(id_, day, quarters=Q, prices=P, shares=S):
    dates, series = compute([id_], quarters, prices, shares)
    return series[id_][dates.index(day)]


def test_indicator_table():
    assert all(isinstance(m, IndicatorMeta) for m in INDICATORS)
    assert [(m.id, m.label, m.unit) for m in INDICATORS] == [
        ("price", "주가", "price"),
        ("per", "PER", "ratio"),
        ("pbr", "PBR", "ratio"),
        ("psr", "PSR", "ratio"),
        ("eps", "EPS", "per_share"),
        ("bps", "BPS", "per_share"),
        ("roe", "ROE", "percent"),
        ("revenue", "매출액", "amount"),
        ("operating_income", "영업이익", "amount"),
        ("net_income", "순이익", "amount"),
        ("op_margin", "영업이익률", "percent"),
        ("debt_ratio", "부채비율", "percent"),
        ("fcf", "FCF", "amount"),
    ]


def test_grid_matches_price_days_and_lengths():
    dates, s = compute(["price", "per"], Q, P, S)
    assert dates == [p.day for p in P] and len(s["per"]) == len(dates)
    assert len(s["price"]) == len(dates)


def test_none_until_four_quarters_filed():
    # 4번째 분기 filed = 2024-02-14
    assert value("per", date(2024, 2, 13)) is None
    assert value("per", date(2024, 2, 14)) == pytest.approx(500 / 46)


def test_point_in_time_uses_filing_date():
    # 5번째 분기 period_end 2024-03-31, filed 2024-05-15
    assert value("net_income", date(2024, 5, 14)) == 46
    assert value("net_income", date(2024, 5, 15)) == 50


def test_all_indicator_values():
    d = date(2024, 3, 1)
    assert value("price", d) == 50
    assert value("per", d) == pytest.approx(500 / 46)
    assert value("pbr", d) == 2.5 and value("psr", d) == pytest.approx(500 / 460)
    assert value("eps", d) == 4.6 and value("bps", d) == 20
    assert value("roe", d) == 23.0 and value("op_margin", d) == 20.0
    assert value("debt_ratio", d) == 50.0 and value("revenue", d) == 460
    assert value("operating_income", d) == 92 and value("net_income", d) == 46


def test_split_keeps_per_share_series_continuous():
    # 2024-03-01부터 2:1 분할: 이전 close_raw=100/close_adj=50, 이후 50/50
    prices = [
        PriceBar(p.day, 50.0, 100.0 if p.day < date(2024, 3, 1) else 50.0) for p in P
    ]
    shares = [ShareCount(date(2023, 1, 1), 10), ShareCount(date(2024, 3, 31), 20)]
    for d in (date(2024, 2, 29), date(2024, 3, 1), date(2024, 4, 1)):
        assert value("eps", d, prices=prices, shares=shares) == pytest.approx(2.3)
        assert value("per", d, prices=prices, shares=shares) == pytest.approx(1000 / 46)


def test_loss_gives_none_per_and_negative_eps():  # TTM 순이익 -8
    quarters = make_quarters([-2, -2, -2, -2, -2])
    d = date(2024, 3, 1)
    assert value("net_income", d, quarters=quarters) == -8
    assert value("per", d, quarters=quarters) is None
    assert value("eps", d, quarters=quarters) == -0.8


def test_missing_middle_quarter_gives_none_ttm():  # 3번째 분기 제거
    quarters = Q[:2] + Q[3:]
    assert value("net_income", date(2024, 6, 3), quarters=quarters) is None
    assert value("pbr", date(2024, 6, 3), quarters=quarters) == 2.5


def test_fewer_than_four_quarters():
    assert available(Q[:2], P, S) == {"price", "pbr", "bps", "debt_ratio"}


def test_no_quarters_no_shares():
    assert available([], P, []) == {"price"}


def test_available_with_full_data():
    assert available(Q, P, S) == {m.id for m in INDICATORS}


def test_empty_prices():
    assert compute(["price"], Q, [], S) == ([], {"price": []})


def test_start_filters_grid():
    dates, s = compute(["price", "per"], Q, P, S, start=date(2024, 1, 1))
    assert dates[0] == date(2024, 1, 1)
    assert dates[-1] == P[-1].day
    assert len(s["per"]) == len(dates)
    # 필터링해도 값은 전체 이력 기준으로 같다
    assert s["per"][dates.index(date(2024, 2, 14))] == pytest.approx(500 / 46)


def test_unknown_id_raises():
    with pytest.raises(ValueError):
        compute(["price", "nope"], Q, P, S)
    with pytest.raises(ValueError):
        compute(["nope"], Q, [], S)


def test_field_none_gives_none():
    quarters = list(Q)
    quarters[3] = make_quarter(PERIOD_ENDS[3], 13, operating_income=None)
    d = date(2024, 3, 1)
    assert value("op_margin", d, quarters=quarters) is None
    assert value("operating_income", d, quarters=quarters) is None
    assert value("per", d, quarters=quarters) == pytest.approx(500 / 46)


def test_zero_denominators_give_none():
    d = date(2024, 3, 1)
    zero_equity = [make_quarter(pe, 10, equity=0, total_equity=0) for pe in PERIOD_ENDS]
    assert value("pbr", d, quarters=zero_equity) is None
    assert value("roe", d, quarters=zero_equity) is None
    assert value("debt_ratio", d, quarters=zero_equity) is None
    zero_rev = [make_quarter(pe, 10, revenue=0) for pe in PERIOD_ENDS]
    assert value("psr", d, quarters=zero_rev) is None
    assert value("op_margin", d, quarters=zero_rev) is None
    assert value("eps", d, shares=[ShareCount(date(2023, 1, 1), 0)]) is None


def test_non_positive_equity_pbr_none():
    d = date(2024, 3, 1)
    neg = [make_quarter(pe, 10, equity=-5) for pe in PERIOD_ENDS]
    assert value("pbr", d, quarters=neg) is None


def test_no_shares_before_first_share_count():
    shares = [ShareCount(date(2024, 3, 1), 10)]
    assert value("eps", date(2024, 2, 29), shares=shares) is None
    assert value("per", date(2024, 2, 29), shares=shares) is None
    assert value("net_income", date(2024, 2, 29), shares=shares) == 46
    assert value("eps", date(2024, 3, 1), shares=shares) == 4.6


def test_unsorted_inputs_are_handled():
    d = date(2024, 5, 15)
    assert value("net_income", d, quarters=list(reversed(Q))) == 50
    assert value("per", d, prices=list(reversed(P))) == value("per", d)


def test_late_filed_older_quarter_does_not_replace_newer():
    # 오래된 분기가 더 늦게 공시돼도 period_end가 가장 늦은 분기가 적용된다
    quarters = list(Q)
    quarters[3] = make_quarter(PERIOD_ENDS[3], 13, filed=date(2024, 6, 3))
    assert value("net_income", date(2024, 5, 20), quarters=quarters) is None
    assert value("net_income", date(2024, 6, 3), quarters=quarters) == 50


def test_ttm_never_uses_quarter_filed_after_day():
    # 4개 분기 중 하나가 아직 공시 전이면 look-ahead 없이 None
    quarters = list(Q)
    quarters[1] = make_quarter(PERIOD_ENDS[1], 11, filed=date(2024, 3, 11))
    assert value("net_income", date(2024, 3, 1), quarters=quarters) is None
    assert value("net_income", date(2024, 3, 11), quarters=quarters) == 46


def test_performance_ten_years():
    first = date(2015, 1, 1)
    prices = [PriceBar(d, 100.0, 100.0) for d in weekdays(first, first + timedelta(days=3650 + 800))]
    prices = prices[:2500]
    quarters = []
    for i in range(40):
        month = 3 * (i % 4 + 1)
        year = 2015 + i // 4
        end = date(year, month, 30 if month in (6, 9) else 31)
        quarters.append(make_quarter(end, 10 + i))
    ids = [m.id for m in INDICATORS]
    t0 = time.perf_counter()
    dates, series = compute(ids, quarters, prices, S)
    elapsed = time.perf_counter() - t0
    assert len(dates) == 2500 and all(len(v) == 2500 for v in series.values())
    assert elapsed < 0.2


def test_negative_equity_gives_none_roe_and_pbr():
    d = date(2024, 3, 1)
    neg = [make_quarter(pe, 10, equity=-5) for pe in PERIOD_ENDS]
    assert value("roe", d, quarters=neg) is None
    assert value("pbr", d, quarters=neg) is None


def test_negative_total_equity_gives_none_debt_ratio():
    d = date(2024, 3, 1)
    neg = [make_quarter(pe, 10, total_equity=-5) for pe in PERIOD_ENDS]
    assert value("debt_ratio", d, quarters=neg) is None


def test_zero_shares_gives_none_valuation_ratios():
    d = date(2024, 3, 1)
    shares = [ShareCount(date(2023, 1, 1), 0)]
    for id_ in ("per", "pbr", "psr", "eps", "bps"):
        assert value(id_, d, shares=shares) is None


def test_zero_close_raw_gives_none_valuation_ratios():
    d = date(2024, 3, 1)
    prices = [PriceBar(p.day, 50.0, 0.0) for p in P]
    for id_ in ("per", "pbr", "psr", "eps", "bps"):
        assert value(id_, d, prices=prices) is None
    assert value("net_income", d, prices=prices) == 46


def test_non_positive_close_adj_gives_none_price_and_market_cap_ratios():
    d = date(2024, 3, 1)
    prices = [PriceBar(p.day, 0.0 if p.day == d else 50.0, 50.0) for p in P]
    for id_ in ("price", "per", "pbr", "psr"):
        assert value(id_, d, prices=prices) is None
    assert value("price", date(2024, 3, 4), prices=prices) == 50
    assert value("per", date(2024, 3, 4), prices=prices) == pytest.approx(500 / 46)


def test_duplicate_ids_keep_grid_length():
    dates, s = compute(["price", "price", "per"], Q, P, S)
    assert list(s) == ["price", "per"]
    assert len(s["price"]) == len(dates) == len(P)


def test_split_adjusted_share_counts_are_not_adjusted_again():
    # 4:1 split on 2024-03-01 (close_raw/close_adj = 4 before it). Share counts are already on today's basis.
    prices = [PriceBar(p.day, 50.0, 200.0 if p.day < date(2024, 3, 1) else 50.0) for p in P]
    shares = [ShareCount(date(2023, 1, 1), 40), ShareCount(date(2024, 3, 31), 40)]
    for d in (date(2024, 2, 29), date(2024, 3, 1), date(2024, 4, 1)):
        dates, s = compute(["eps", "per"], Q, prices, shares, shares_adjusted=True)
        assert s["eps"][dates.index(d)] == pytest.approx(46 / 40)
        assert s["per"][dates.index(d)] == pytest.approx(50 * 40 / 46)
    # default (Korean, as-reported counts) still multiplies by the factor
    dates, s = compute(["eps"], Q, prices, shares)
    assert s["eps"][dates.index(date(2024, 2, 29))] == pytest.approx(46 / (40 * 4))
    assert "eps" in available(Q, prices, shares, shares_adjusted=True)


def _fcf_quarters(ocf, capex):
    return [
        make_quarter(pe, 10, operating_cash_flow=o, capex=c)
        for pe, o, c in zip(PERIOD_ENDS, ocf, capex)
    ]


def _fcf_on(qs):
    _, s = compute(["fcf"], qs, P, S)
    return dict(zip([p.day for p in P], s["fcf"]))


def test_fcf_is_ttm_ocf_minus_capex_from_fourth_filing():
    qs = _fcf_quarters([10, 20, 30, 40, 50], [5, 5, 10, 20, 5])
    by_day = _fcf_on(qs)
    ready = qs[3].filed
    assert all(v is None for d, v in by_day.items() if d < ready)
    assert by_day[max(d for d in by_day if d >= ready and d < qs[4].filed)] == 60
    assert [m.id for m in INDICATORS][-1] == "fcf"


def test_fcf_none_when_a_capex_is_missing():
    qs = _fcf_quarters([10, 20, 30, 40, 50], [5, None, 10, 20, 5])
    assert set(_fcf_on(qs).values()) == {None}


def test_fcf_can_be_negative():
    qs = _fcf_quarters([1, 1, 1, 1, 1], [5, 5, 5, 5, 5])
    assert min(v for v in _fcf_on(qs).values() if v is not None) == -16


def test_end_excludes_later_days_and_includes_end_day():
    dates, s = compute(["price"], Q, P, S, end=date(2024, 1, 5))
    assert dates[0] == P[0].day and dates[-1] == date(2024, 1, 5)
    assert len(s["price"]) == len(dates)


def test_start_and_end_together():
    dates, s = compute(["price", "per"], Q, P, S, start=date(2024, 1, 1), end=date(2024, 2, 14))
    assert dates[0] == date(2024, 1, 1) and dates[-1] == date(2024, 2, 14)
    assert s["per"][dates.index(date(2024, 2, 14))] == pytest.approx(500 / 46)
