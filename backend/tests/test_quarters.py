from datetime import date

from app.calc.quarters import to_quarters
from app.models import RawPeriod


def rp(fy, kind, end, filed, rev, ni, eq=200.0):
    return RawPeriod(fy, kind, end, filed, rev, rev / 10, ni, eq, eq + 20, 100.0)


def _full_year():
    return [rp(2023, "Q1", date(2023, 3, 31), date(2023, 5, 15), 100, 10),
            rp(2023, "Q2", date(2023, 6, 30), date(2023, 8, 14), 110, 11),
            rp(2023, "Q3", date(2023, 9, 30), date(2023, 11, 14), 120, 12),
            rp(2023, "FY", date(2023, 12, 31), date(2024, 3, 12), 460, 46, eq=250.0)]


def test_q4_is_fy_minus_three_quarters():
    q = to_quarters(_full_year())
    assert len(q) == 4
    assert (q[3].revenue, q[3].net_income) == (130, 13)
    assert q[3].operating_income == 13.0
    assert (q[3].period_end, q[3].filed, q[3].equity) == (date(2023, 12, 31), date(2024, 3, 12), 250.0)
    assert (q[3].total_equity, q[3].total_liabilities) == (270.0, 100.0)


def test_fy_dropped_when_a_quarter_is_missing():
    raw = [r for r in _full_year() if r.kind != "Q2"]
    q = to_quarters(raw)
    assert [x.period_end for x in q] == [date(2023, 3, 31), date(2023, 9, 30)]


def test_q4_field_none_when_any_quarter_field_none():
    raw = _full_year()
    raw[1] = RawPeriod(2023, "Q2", date(2023, 6, 30), date(2023, 8, 14),
                       None, 11.0, 11, 200.0, 220.0, 100.0)
    q = to_quarters(raw)
    assert q[3].revenue is None
    assert q[3].net_income == 13


def test_non_december_fiscal_year_sorted_by_period_end():
    raw = [rp(2023, "FY", date(2023, 9, 30), date(2023, 12, 1), 460, 46),
           rp(2023, "Q3", date(2023, 7, 1), date(2023, 8, 10), 120, 12),
           rp(2023, "Q1", date(2022, 12, 31), date(2023, 2, 10), 100, 10),
           rp(2023, "Q2", date(2023, 4, 1), date(2023, 5, 10), 110, 11)]
    q = to_quarters(raw)
    ends = [x.period_end for x in q]
    assert ends == [date(2022, 12, 31), date(2023, 4, 1), date(2023, 7, 1), date(2023, 9, 30)]
    assert q[3].revenue == 130


def test_duplicate_period_keeps_earliest_filed():
    raw = _full_year() + [
        rp(2023, "Q1", date(2023, 3, 31), date(2023, 9, 1), 999, 99),
        rp(2023, "Q1", date(2023, 3, 31), date(2023, 4, 30), 101, 10),
    ]
    q = to_quarters(raw)
    assert len(q) == 4
    assert (q[0].filed, q[0].revenue) == (date(2023, 4, 30), 101)


def test_empty_input_returns_empty():
    assert to_quarters([]) == []


def test_q4_cash_flow_by_subtraction():
    def p(kind, end, filed, ocf, capex):
        return RawPeriod(2023, kind, end, filed, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, ocf, capex)

    def raw(q3=(30, 10)):
        return [
            p("Q1", date(2023, 3, 31), date(2023, 5, 15), 10, 5),
            p("Q2", date(2023, 6, 30), date(2023, 8, 14), 20, 5),
            p("Q3", date(2023, 9, 30), date(2023, 11, 14), *q3),
            p("FY", date(2023, 12, 31), date(2024, 3, 1), 100, 40),
        ]

    q4 = to_quarters(raw())[-1]
    assert (q4.operating_cash_flow, q4.capex) == (40, 20)
    q4 = to_quarters(raw((None, 10)))[-1]
    assert q4.operating_cash_flow is None and q4.capex == 20
    q4 = to_quarters(raw((30, None)))[-1]
    assert q4.operating_cash_flow == 40 and q4.capex is None
