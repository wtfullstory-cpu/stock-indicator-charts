from datetime import date, datetime, timedelta, timezone

from app.models import PriceBar, RawPeriod, Security, ShareCount
from app.store import FetchState, Store

SS = Security("KR", "005930", "삼성전자", "KRW", "00126380")
SE = Security("KR", "009150", "삼성전기", "KRW", "00126371")
HS = Security("KR", "008770", "호텔신라", "KRW", "00104258")
AAPL = Security("US", "AAPL", "Apple Inc.", "USD", "0000320193")
AAP = Security("US", "AAP", "Advance Auto Parts", "USD", "0001158449")


def make_store() -> Store:
    st = Store(":memory:")
    st.replace_securities("KR", [SS, SE, HS])
    st.replace_securities("US", [AAPL, AAP])
    return st


def test_roundtrip_periods_prices_shares():
    st = make_store()
    periods = [
        RawPeriod(2023, "Q1", date(2023, 3, 31), date(2023, 5, 15), 100.0, 10.0, 5.0, 50.0, 60.0, 70.0),
        RawPeriod(2023, "FY", date(2023, 12, 31), date(2024, 3, 1), None, None, 9.5, None, None, None),
    ]
    prices = [PriceBar(date(2024, 1, 3), 10.5, 21.0), PriceBar(date(2024, 1, 2), 10.0, 20.0)]
    shares = [ShareCount(date(2024, 1, 2), 1000.0), ShareCount(date(2024, 1, 3), 1100.0)]
    st.save_raw_periods(SS, periods)
    st.save_prices(SS, prices, replace=False)
    st.save_shares(SS, shares)
    assert sorted(st.load_raw_periods(SS), key=lambda p: p.kind) == sorted(periods, key=lambda p: p.kind)
    assert st.load_prices(SS) == sorted(prices, key=lambda p: p.day)
    assert st.load_shares(SS) == shares
    # other securities are untouched
    assert st.load_raw_periods(SE) == [] and st.load_prices(AAPL) == [] and st.load_shares(SE) == []


def test_same_code_in_other_market_is_separate():
    st = Store(":memory:")
    a = Security("KR", "X1", "a", "KRW", "1")
    b = Security("US", "X1", "b", "USD", "2")
    st.save_prices(a, [PriceBar(date(2024, 1, 2), 1.0, 1.0)], replace=False)
    assert st.load_prices(b) == []


def test_raw_period_upsert_replaces_values_but_keeps_earlier_filed():
    # An amendment's rcept_no must not move `filed` later (F6); its values replace the old ones.
    st = make_store()
    old = RawPeriod(2023, "Q1", date(2023, 3, 31), date(2023, 5, 15), 100.0, 10.0, 5.0, 50.0, 60.0, 70.0)
    new = RawPeriod(2023, "Q1", date(2023, 3, 31), date(2023, 8, 1), 120.0, None, 6.0, 55.0, 65.0, 75.0)
    st.save_raw_periods(SS, [old])
    st.save_raw_periods(SS, [new])
    assert st.load_raw_periods(SS) == [
        RawPeriod(2023, "Q1", date(2023, 3, 31), date(2023, 5, 15), 120.0, None, 6.0, 55.0, 65.0, 75.0)
    ]


def test_raw_period_upsert_takes_new_filed_when_earlier():
    st = make_store()
    old = RawPeriod(2023, "Q1", date(2023, 3, 31), date(2023, 5, 15), 100.0, 10.0, 5.0, 50.0, 60.0, 70.0)
    new = RawPeriod(2023, "Q1", date(2023, 3, 31), date(2023, 5, 10), 101.0, 10.0, 5.0, 50.0, 60.0, 70.0)
    st.save_raw_periods(SS, [old])
    st.save_raw_periods(SS, [new])
    assert st.load_raw_periods(SS) == [new]
    # other keys and other securities are unaffected
    st.save_raw_periods(SE, [old])
    assert st.load_raw_periods(SE) == [old]


def test_save_prices_replace_false_upserts_by_day():
    st = make_store()
    st.save_prices(SS, [PriceBar(date(2024, 1, 2), 1.0, 2.0), PriceBar(date(2024, 1, 3), 3.0, 4.0)], replace=False)
    st.save_prices(SS, [PriceBar(date(2024, 1, 3), 9.0, 9.5), PriceBar(date(2024, 1, 4), 5.0, 6.0)], replace=False)
    assert st.load_prices(SS) == [
        PriceBar(date(2024, 1, 2), 1.0, 2.0),
        PriceBar(date(2024, 1, 3), 9.0, 9.5),
        PriceBar(date(2024, 1, 4), 5.0, 6.0),
    ]


def test_save_prices_replace_true_discards_old():
    st = make_store()
    st.save_prices(SS, [PriceBar(date(2024, 1, 2), 1.0, 2.0)], replace=False)
    st.save_prices(SE, [PriceBar(date(2024, 1, 2), 7.0, 7.0)], replace=False)
    st.save_prices(SS, [PriceBar(date(2024, 2, 1), 3.0, 4.0)], replace=True)
    assert st.load_prices(SS) == [PriceBar(date(2024, 2, 1), 3.0, 4.0)]
    assert st.load_prices(SE) == [PriceBar(date(2024, 1, 2), 7.0, 7.0)]


def test_save_shares_upserts_by_day():
    st = make_store()
    st.save_shares(SS, [ShareCount(date(2024, 1, 2), 1.0)])
    st.save_shares(SS, [ShareCount(date(2024, 1, 2), 2.0), ShareCount(date(2024, 1, 3), 3.0)])
    assert st.load_shares(SS) == [ShareCount(date(2024, 1, 2), 2.0), ShareCount(date(2024, 1, 3), 3.0)]


def test_replace_securities_only_touches_that_market():
    st = make_store()
    st.save_prices(SS, [PriceBar(date(2024, 1, 2), 1.0, 1.0)], replace=False)
    st.replace_securities("KR", [SE])
    assert st.securities_count("KR") == 1
    assert st.securities_count("US") == 2
    assert st.get_security("KR", "005930") is None
    assert st.get_security("KR", "009150") == SE
    assert st.get_security("US", "AAPL") == AAPL
    assert len(st.load_prices(SS)) == 1


def test_search_ranking():
    st = make_store()
    assert [s.code for s in st.search("삼성")] == ["009150", "005930"]
    assert [s.code for s in st.search("aap")] == ["AAP", "AAPL"]
    assert [s.code for s in st.search("005930")] == ["005930"]
    assert [s.code for s in st.search("신라")] == ["008770"]


def test_search_rank_tiers_and_limit():
    st = Store(":memory:")
    items = [
        Security("US", "ZZ", "xx abc", "USD", "1"),   # name substring
        Security("US", "ABC", "Zeta", "USD", "2"),    # code exact
        Security("US", "ABCD", "Yota", "USD", "3"),   # code prefix
        Security("US", "Q", "Abc Corp", "USD", "4"),  # name prefix
    ]
    st.replace_securities("US", items)
    assert [s.code for s in st.search("ABC")] == ["ABC", "ABCD", "Q", "ZZ"]
    assert [s.code for s in st.search("abc", limit=2)] == ["ABC", "ABCD"]
    assert [s.code for s in st.search("  abc  ")] == ["ABC", "ABCD", "Q", "ZZ"]


def test_search_blank_and_wildcards():
    st = make_store()
    assert st.search("  ") == [] and st.search("%") == [] and st.search("'; --") == []
    assert st.search("_") == []
    st.replace_securities("US", [Security("US", "A_B", "50% Off", "USD", "1"), AAP])
    assert [s.code for s in st.search("%")] == ["A_B"]
    assert [s.code for s in st.search("_")] == ["A_B"]


def test_fetch_state_default():
    assert make_store().fetch_state(SS) == FetchState(fetched_at=None, error=None)


def test_fetch_ok_roundtrips_aware_utc():
    st = make_store()
    at = datetime(2024, 5, 1, 12, 30, tzinfo=timezone.utc)
    st.set_fetch_ok(SS, at)
    state = st.fetch_state(SS)
    assert state == FetchState(fetched_at=at, error=None)
    assert state.fetched_at.utcoffset() == timedelta(0)


def test_fetch_error_keeps_last_success_time():
    st = make_store()
    at = datetime(2024, 5, 1, 12, 30, tzinfo=timezone.utc)
    st.set_fetch_ok(SS, at)
    st.set_fetch_error(SS, "boom")
    assert st.fetch_state(SS) == FetchState(fetched_at=at, error="boom")
    st.set_fetch_ok(SS, at + timedelta(hours=1))
    assert st.fetch_state(SS) == FetchState(fetched_at=at + timedelta(hours=1), error=None)


def test_fetch_error_without_prior_success():
    st = make_store()
    st.set_fetch_error(SS, "x")
    assert st.fetch_state(SS) == FetchState(fetched_at=None, error="x")


def test_persists_and_creates_parent_directory(tmp_path):
    path = tmp_path / "a" / "b.db"
    st = Store(path)
    st.replace_securities("KR", [SS])
    st2 = Store(path)
    assert st2.get_security("KR", "005930") == SS


def test_cash_flow_roundtrip():
    st = make_store()
    p = RawPeriod(2023, "Q1", date(2023, 3, 31), date(2023, 5, 15), 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.5, 8.5)
    st.save_raw_periods(SS, [p])
    assert st.load_raw_periods(SS) == [p]
    st.save_raw_periods(SS, [RawPeriod(2023, "Q1", date(2023, 3, 31), date(2023, 5, 15), 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 9.0, None)])
    got = st.load_raw_periods(SS)[0]
    assert got.operating_cash_flow == 9.0 and got.capex is None


def test_old_schema_file_is_migrated(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE raw_periods (market TEXT NOT NULL, code TEXT NOT NULL, fiscal_year INTEGER NOT NULL, "
        "kind TEXT NOT NULL, period_end TEXT NOT NULL, filed TEXT NOT NULL, revenue REAL, operating_income REAL, "
        "net_income REAL, equity REAL, total_equity REAL, total_liabilities REAL, "
        "PRIMARY KEY (market, code, fiscal_year, kind))"
    )
    db.execute("INSERT INTO raw_periods VALUES ('KR','005930',2023,'Q1','2023-03-31','2023-05-15',1,2,3,4,5,6)")
    db.commit()
    db.close()
    for _ in range(2):  # reopening is fine
        st = Store(path)
        old = st.load_raw_periods(SS)[0]
        assert old.revenue == 1.0 and old.operating_cash_flow is None and old.capex is None
    st.save_raw_periods(SS, [RawPeriod(2023, "Q2", date(2023, 6, 30), date(2023, 8, 14), 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0)])
    q2 = [p for p in st.load_raw_periods(SS) if p.kind == "Q2"][0]
    assert (q2.operating_cash_flow, q2.capex) == (7.0, 8.0)


# ---- persisted cash-flow backfill marker ----

def test_cash_flow_checked_defaults_false_and_set_without_row():
    st = make_store()
    assert st.cash_flow_checked(SS) is False
    st.set_cash_flow_checked(SS)  # no fetch_state row yet
    assert st.cash_flow_checked(SS) is True
    assert st.cash_flow_checked(SE) is False
    assert st.fetch_state(SS) == FetchState(None, None)


def test_cash_flow_checked_survives_reopen_and_fetch_updates(tmp_path):
    path = tmp_path / "m.db"
    st = Store(path)
    at = datetime(2023, 5, 1, tzinfo=timezone.utc)
    st.set_fetch_ok(SS, at)
    st.set_cash_flow_checked(SS)
    assert st.fetch_state(SS).fetched_at == at  # untouched
    assert Store(path).cash_flow_checked(SS) is True
    st.set_fetch_ok(SS, at + timedelta(days=1))
    st.set_fetch_error(SS, "boom")
    assert st.cash_flow_checked(SS) is True


def test_old_fetch_state_table_is_migrated(tmp_path):
    import sqlite3

    path = tmp_path / "oldfs.db"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE fetch_state (market TEXT NOT NULL, code TEXT NOT NULL, fetched_at TEXT, error TEXT, "
        "PRIMARY KEY (market, code))"
    )
    db.execute("INSERT INTO fetch_state VALUES ('KR','005930','2023-05-01T00:00:00+00:00',NULL)")
    db.commit()
    db.close()
    for _ in range(2):
        st = Store(path)
        assert st.cash_flow_checked(SS) is False
        assert st.fetch_state(SS).fetched_at == datetime(2023, 5, 1, tzinfo=timezone.utc)
    st.set_cash_flow_checked(SS)
    assert st.cash_flow_checked(SS) is True
