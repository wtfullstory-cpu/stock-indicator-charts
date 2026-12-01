from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.keys import KeyStoreError, MemoryKeyStore
from app.main import create_app
from test_service import make

SAVE_FAIL = "이 컴퓨터의 보안 저장소를 사용할 수 없어 키를 저장하지 못했습니다."
SECRET = "super-secret-value-123"


def setup(store=None, settings=None, packaged=False):
    svc, *_ = make()
    store = store if store is not None else MemoryKeyStore()
    settings = settings or Settings(None, None, None, Path("x.db"))
    calls = []

    def fake(keys):
        calls.append(dict(keys))
        return {"KR": object(), "US": object()}

    app = create_app(svc, key_store=store, settings=settings, make_fundamentals=fake, packaged=packaged)
    return TestClient(app), svc, store, calls


NOTHING = {"keys": {"dart": {"set": False}, "alphavantage": {"set": False}}}


def test_get_with_nothing_set():
    c, *_ = setup()
    assert c.get("/api/settings").json() == NOTHING


def test_put_saves_and_never_echoes_value():
    c, svc, store, calls = setup()
    r = c.put("/api/settings", json={"keys": {"dart": f"  {SECRET}  "}})
    assert r.status_code == 200
    assert r.json() == {"keys": {"dart": {"set": True}, "alphavantage": {"set": False}}}
    assert SECRET not in r.text and SECRET not in repr(r.json()) and SECRET not in repr(r.headers)
    assert store.get("dart") == SECRET
    assert calls == [{"dart": SECRET, "alphavantage": None}]
    assert SECRET not in c.get("/api/settings").text


def test_put_null_deletes_and_omitted_is_kept():
    c, svc, store, calls = setup()
    c.put("/api/settings", json={"keys": {"dart": "d1", "alphavantage": "a1"}})
    r = c.put("/api/settings", json={"keys": {"dart": None}})
    assert r.json() == {"keys": {"dart": {"set": False}, "alphavantage": {"set": True}}}
    assert store.get("dart") is None and store.get("alphavantage") == "a1"
    assert calls[-1] == {"dart": None, "alphavantage": "a1"}


def test_unknown_name_422():
    c, _, store, calls = setup()
    r = c.put("/api/settings", json={"keys": {"bogus": "x"}})
    assert r.status_code == 422
    assert r.json()["detail"] == "알 수 없는 키입니다: bogus"
    assert calls == []


def test_blank_or_wrong_type_422():
    c, _, store, calls = setup()
    for bad in ("", "   ", 5, True, ["x"]):
        r = c.put("/api/settings", json={"keys": {"dart": bad}})
        assert r.status_code == 422
        assert r.json()["detail"] == "키 값이 비어 있습니다."
    assert store.get("dart") is None and calls == []


def test_failing_store_503_and_unchanged():
    c, _, store, calls = setup(store=MemoryKeyStore(fail=True))
    r = c.put("/api/settings", json={"keys": {"dart": SECRET}})
    assert r.status_code == 503
    assert r.json()["detail"] == SAVE_FAIL
    assert SECRET not in r.text
    assert c.get("/api/settings").json() == NOTHING
    assert calls == []


def test_settings_env_value_counts_as_set():
    c, *_ = setup(settings=Settings("envkey", None, None, Path("x.db")))
    assert c.get("/api/settings").json() == {
        "keys": {"dart": {"set": True}, "alphavantage": {"set": False}}
    }


def test_app_info():
    for packaged in (False, True):
        c, *_ = setup(packaged=packaged)
        from app import __version__

        assert c.get("/api/app").json() == {
            "app": "stock-indicator-charts",
            "version": __version__,
            "packaged": packaged,
        }


def test_malformed_bodies_get_generic_422_without_echo():
    c, _, store, calls = setup()
    bodies = [
        {"keys": "LEAK-1"},
        {"keys": ["LEAK-2"]},
        {"keys": {}},
        {"other": "LEAK-3"},
        ["LEAK-4"],
        "LEAK-5",
    ]
    for body in bodies:
        r = c.put("/api/settings", json=body)
        assert r.status_code == 422
        assert r.json() == {"detail": "요청 형식이 올바르지 않습니다."}
        assert "LEAK" not in r.text
    r = c.put("/api/settings", content=b"LEAK-6 not json", headers={"content-type": "application/json"})
    assert r.status_code == 422 and "LEAK" not in r.text
    assert r.json() == {"detail": "요청 형식이 올바르지 않습니다."}
    assert calls == []


class FailsSecond(MemoryKeyStore):
    def __init__(self):
        super().__init__()
        self.sets = 0

    def set(self, name, value):
        self.sets += 1
        if self.sets == 2:
            raise KeyStoreError(SAVE_FAIL)
        super().set(name, value)


def test_partial_failure_still_applies_what_was_saved():
    store = FailsSecond()
    c, _, _, calls = setup(store=store)
    r = c.put("/api/settings", json={"keys": {"dart": "d1", "alphavantage": "a1"}})
    assert r.status_code == 503
    assert store.get("dart") == "d1" and store.get("alphavantage") is None
    assert calls == [{"dart": "d1", "alphavantage": None}]
