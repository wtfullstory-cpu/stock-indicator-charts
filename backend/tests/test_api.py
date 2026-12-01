import math
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import PriceBar
from app.providers.base import ProviderError
from app.service import StockService
from app.store import Store
from test_service import AAPL, SS, T0, FakeFund, FakePrices, bars


def client_for(fund=None, prices=None, now=lambda: T0, with_us=True):
    store = Store(":memory:")
    fund = fund or FakeFund()
    prices = prices or FakePrices()
    svc = StockService(store, {"KR": fund, "US": FakeFund(kind="US")}, prices, now=now)
    return TestClient(create_app(svc)), svc, store, fund, prices


def test_search_shape():
    c, *_ = client_for()
    body = c.get("/api/search", params={"q": "삼성"}).json()
    assert body == {
        "results": [{"market": "KR", "code": "005930", "name": "삼성전자", "currency": "KRW"}],
        "notice": None,
    }


def test_detail_loads_and_lists_all_13_indicators_with_availability():
    c, *_ = client_for()
    r = c.get("/api/securities/KR/005930")
    assert r.status_code == 200
    body = r.json()
    assert body["security"]["name"] == "삼성전자"
    assert len(body["indicators"]) == 13
    by_id = {i["id"]: i for i in body["indicators"]}
    assert set(by_id["price"]) == {"id", "label", "unit", "available"}
    assert by_id["price"]["available"] is True
    assert body["status"]["loaded"] is True and body["status"]["error"] is None
    assert body["status"]["updated_at"] == T0.isoformat()
    # US code is upper-cased
    assert c.get("/api/securities/US/aapl").status_code == 200


def test_detail_schedules_refresh_when_stale():
    now = [T0]
    c, svc, store, fund, prices = client_for(now=lambda: now[0])
    c.get("/api/securities/KR/005930")
    n = len(prices.calls)
    now[0] = T0 + timedelta(hours=25)
    body = c.get("/api/securities/KR/005930").json()
    assert body["status"]["refreshing"] is True
    assert len(prices.calls) == n + 1  # background task ran (TestClient waits for it)
    assert svc.status(SS).updated_at == now[0]


def test_detail_fresh_does_not_refresh():
    c, svc, store, fund, prices = client_for()
    c.get("/api/securities/KR/005930")
    n = len(prices.calls)
    body = c.get("/api/securities/KR/005930").json()
    assert body["status"]["refreshing"] is False and len(prices.calls) == n


def test_series_shape_and_null_for_none():
    c, *_ = client_for()
    c.get("/api/securities/KR/005930")
    body = c.get("/api/securities/KR/005930/series", params={"ids": "price,per", "start": "2023-01-02"}).json()
    assert set(body) == {"dates", "series"} and set(body["series"]) == {"price", "per"}
    n = len(body["dates"])
    assert n > 0 and body["dates"][0] == "2023-01-02"
    assert all(len(v) == n for v in body["series"].values())
    assert all(isinstance(p, float) for p in body["series"]["price"])
    assert None in body["series"]["per"]  # no earnings reported yet on early dates


def test_series_nan_becomes_null():
    data = bars()
    data[3] = PriceBar(data[3].day, float("nan"), float("nan"))
    c, *_ = client_for(prices=FakePrices(data=data))
    c.get("/api/securities/KR/005930")
    body = c.get("/api/securities/KR/005930/series", params={"ids": "price"})
    assert body.status_code == 200
    assert all(v is None or math.isfinite(v) for v in body.json()["series"]["price"])


def test_unknown_security_404():
    c, *_ = client_for()
    r = c.get("/api/securities/KR/999999")
    assert r.status_code == 404 and r.json() == {"detail": "종목을 찾을 수 없습니다."}
    assert c.get("/api/securities/KR/999999/status").status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/api/securities/JP/005930",
        "/api/securities/JP/005930/status",
        "/api/securities/KR/005930/series?ids=nope",
        "/api/securities/KR/005930/series?ids=price&start=2023-13-01",
        "/api/securities/KR/005930/series?ids=",
        "/api/securities/KR/005930/series",
    ],
)
def test_bad_market_bad_id_bad_date_422(path):
    c, *_ = client_for()
    r = c.get(path)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_provider_down_returns_200_with_error_and_cached_series():
    now = [T0]
    c, svc, store, fund, prices = client_for(prices=FakePrices(full=False), now=lambda: now[0])
    c.get("/api/securities/KR/005930")
    fund.error = ProviderError("DART 서버에 연결할 수 없습니다.")
    now[0] = T0 + timedelta(hours=25)
    r = c.get("/api/securities/KR/005930")
    assert r.status_code == 200
    assert c.get("/api/securities/KR/005930/status").json()["error"] == "DART 서버에 연결할 수 없습니다."
    s = c.get("/api/securities/KR/005930/series", params={"ids": "price"})
    assert s.status_code == 200 and len(s.json()["dates"]) == 500


def test_first_load_failure_returns_200_with_all_unavailable():
    c, *_ = client_for(prices=FakePrices(error=ProviderError("가격 서버 오류")))
    r = c.get("/api/securities/KR/005930")
    assert r.status_code == 200
    body = r.json()
    assert body["status"]["loaded"] is False and body["status"]["error"] == "가격 서버 오류"
    assert len(body["indicators"]) == 13 and not any(i["available"] for i in body["indicators"])
    s = c.get("/api/securities/KR/005930/series", params={"ids": "price,per"}).json()
    assert s == {"dates": [], "series": {"price": [], "per": []}}


def test_new_listing_returns_price_only_available():
    c, *_ = client_for(fund=FakeFund(raw=[], shares=[]))
    body = c.get("/api/securities/KR/005930").json()
    avail = {i["id"] for i in body["indicators"] if i["available"]}
    assert "price" in avail and "per" not in avail and "revenue" not in avail
    s = c.get("/api/securities/KR/005930/series", params={"ids": "price,per"}).json()
    assert all(isinstance(v, float) for v in s["series"]["price"])
    assert all(v is None for v in s["series"]["per"])


def test_cors_allows_only_dev_origin():
    c, *_ = client_for()
    ok = c.get("/api/search", headers={"Origin": "http://localhost:5173"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = c.get("/api/search", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_import_is_lazy_and_default_app_builds_service_on_first_request(monkeypatch):
    import app.main as main
    from app.config import Settings
    from app.keys import MemoryKeyStore

    calls = []

    def fake_fundamentals(keys):
        calls.append(keys)
        return {"KR": FakeFund(), "US": FakeFund(kind="US")}

    cfg = Settings(None, None, None, Path(":memory:"))
    a = main.create_app(
        key_store=MemoryKeyStore(), settings=cfg, make_fundamentals=fake_fundamentals
    )
    assert calls == []
    TestClient(a).get("/api/search")
    TestClient(a).get("/api/search")
    assert calls == [{"dart": None, "alphavantage": None}]


def test_failed_refresh_is_not_rescheduled_on_every_detail_call():
    now = [T0]
    fund = FakeFund(error=ProviderError("DART 서버에 연결할 수 없습니다."))
    c, svc, store, _, prices = client_for(fund=fund, now=lambda: now[0])
    c.get("/api/securities/KR/005930")  # first load: prices ok, fundamentals fail
    n = len(prices.calls)
    for minutes in (0, 1, 5, 9):
        now[0] = T0 + timedelta(minutes=minutes)
        body = c.get("/api/securities/KR/005930").json()
        assert body["status"]["refreshing"] is False
    assert len(prices.calls) == n
    now[0] = T0 + timedelta(minutes=11)
    assert c.get("/api/securities/KR/005930").json()["status"]["refreshing"] is True
    assert len(prices.calls) == n + 1


def test_us_provider_failure_notice_under_search():
    store = Store(":memory:")
    us = FakeFund(kind="US")
    us.list_error = ProviderError(".env에 ALPHAVANTAGE_API_KEY를 설정해 주세요. alphavantage.co에서 무료로 발급받을 수 있습니다.")
    svc = StockService(store, {"KR": FakeFund(), "US": us}, FakePrices(), now=lambda: T0)
    body = TestClient(create_app(svc)).get("/api/search", params={"q": "삼성"}).json()
    assert [r["code"] for r in body["results"]] == ["005930"]
    assert body["notice"] == str(us.list_error)


def test_series_end_bounds_last_date():
    c, *_ = client_for()
    c.get("/api/securities/KR/005930")  # loads the data
    body = c.get(
        "/api/securities/KR/005930/series",
        params={"ids": "price", "start": "2023-02-01", "end": "2023-03-01"},
    ).json()
    assert body["dates"][0] == "2023-02-01" and body["dates"][-1] == "2023-03-01"


def test_series_bad_end_is_422_with_message():
    c, *_ = client_for()
    r = c.get("/api/securities/KR/005930/series?ids=price&end=2024-13-01")
    assert r.status_code == 422 and r.json()["detail"] == "종료일은 YYYY-MM-DD 형식이어야 합니다."


def test_series_start_after_end_is_422_with_message():
    c, *_ = client_for()
    r = c.get("/api/securities/KR/005930/series?ids=price&start=2023-03-01&end=2023-02-01")
    assert r.status_code == 422 and r.json()["detail"] == "시작일이 종료일보다 늦습니다."
