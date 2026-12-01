from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.guard import DEV_HOSTS, local_hosts
from app.keys import MemoryKeyStore
from app.main import create_app
from test_service import make

HOST = "127.0.0.1:47600"
BAD_HOST = {"detail": "허용되지 않은 주소입니다."}
BAD_TYPE = {"detail": "허용되지 않은 요청 형식입니다."}


def client(allowed_hosts, base=None):
    svc, *_ = make()
    store = MemoryKeyStore()
    app = create_app(
        svc,
        key_store=store,
        settings=Settings(None, None, None, Path("x.db")),
        make_fundamentals=lambda keys: {"KR": object(), "US": object()},
        allowed_hosts=allowed_hosts,
    )
    return TestClient(app, base_url=base or f"http://{HOST}"), store


def put(c, headers=None, **kw):
    h = {"Origin": f"http://{HOST}"}
    h.update(headers or {})
    return c.put("/api/settings", json={"keys": {"dart": "k1"}}, headers=h, **kw)


def test_local_hosts():
    assert local_hosts(47600) == ("127.0.0.1:47600", "localhost:47600")
    assert "localhost:5173" in DEV_HOSTS


def test_get_with_good_host():
    c, _ = client(local_hosts(47600))
    assert c.get("/api/app").status_code == 200


def test_host_case_insensitive():
    c, _ = client(local_hosts(47600))
    assert c.get("/api/app", headers={"Host": "LocalHost:47600"}).status_code == 200


def test_foreign_host_rejected():
    c, _ = client(local_hosts(47600))
    r = c.get("/api/app", headers={"Host": "evil.example"})
    assert r.status_code == 403 and r.json() == BAD_HOST


def test_wrong_port_rejected():
    c, _ = client(local_hosts(47600))
    assert c.get("/api/app", headers={"Host": "127.0.0.1:9999"}).status_code == 403


def test_missing_host_rejected():
    import asyncio

    from app.guard import LocalGuardMiddleware

    sent = []

    async def inner(scope, receive, send):
        sent.append("called")

    async def send(msg):
        sent.append(msg)

    mw = LocalGuardMiddleware(inner, allowed_hosts=local_hosts(47600))
    scope = {"type": "http", "method": "GET", "path": "/", "headers": []}
    asyncio.run(mw(scope, None, send))
    assert "called" not in sent and sent[0]["status"] == 403


def test_put_good_origin_reaches_route():
    c, store = client(local_hosts(47600))
    r = put(c)
    assert r.status_code == 200
    assert store.get("dart") == "k1"


def test_put_without_origin_rejected():
    c, store = client(local_hosts(47600))
    r = c.put("/api/settings", json={"keys": {"dart": "k1"}})
    assert r.status_code == 403 and r.json() == BAD_HOST
    assert store.get("dart") is None


def test_put_null_origin_rejected():
    c, store = client(local_hosts(47600))
    assert put(c, {"Origin": "null"}).status_code == 403
    assert store.get("dart") is None


def test_put_foreign_origin_rejected():
    c, store = client(local_hosts(47600))
    assert put(c, {"Origin": "http://evil.example"}).status_code == 403
    assert store.get("dart") is None


def test_put_text_plain_rejected():
    c, store = client(local_hosts(47600))
    r = c.put(
        "/api/settings",
        content='{"keys": {"dart": "k1"}}',
        headers={"Origin": f"http://{HOST}", "Content-Type": "text/plain"},
    )
    assert r.status_code == 415 and r.json() == BAD_TYPE
    assert store.get("dart") is None


def test_no_guard_by_default():
    c, _ = client(None, base="http://testserver")
    assert c.get("/api/app").status_code == 200
    assert c.put("/api/settings", json={"keys": {"dart": "k1"}}).status_code == 200


def test_dev_hosts_allow_vite_origin():
    c, store = client(DEV_HOSTS, base="http://localhost:5173")
    r = c.put(
        "/api/settings",
        json={"keys": {"dart": "k1"}},
        headers={"Origin": "http://localhost:5173"},
    )
    assert r.status_code == 200 and store.get("dart") == "k1"


def test_jsonx_content_type_rejected():
    c, store = client(local_hosts(47600))
    r = c.put(
        "/api/settings",
        content='{"keys": {"dart": "k1"}}',
        headers={"Origin": f"http://{HOST}", "Content-Type": "application/jsonx"},
    )
    assert r.status_code == 415
    assert store.get("dart") is None


def test_json_with_charset_accepted():
    c, _ = client(local_hosts(47600))
    r = c.put(
        "/api/settings",
        content='{"keys": {"dart": "k1"}}',
        headers={"Origin": f"http://{HOST}", "Content-Type": "Application/JSON; charset=utf-8"},
    )
    assert r.status_code == 200


def test_module_app_guards_by_behavior():
    import app.main as m

    c = TestClient(m.app, base_url="http://localhost:5173")
    assert c.get("/api/app").status_code == 200
    assert c.get("/api/app", headers={"Host": "evil.example"}).status_code == 403
