from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.guard import local_hosts
from app.keys import MemoryKeyStore
from app.main import create_app
from test_service import make


def build(tmp_path, with_static=True, shutdown=None, hosts=None):
    root = tmp_path / "web"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html>INDEX</html>")
    (root / "assets" / "a.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("TOP-SECRET")
    svc, *_ = make()
    app = create_app(
        svc,
        key_store=MemoryKeyStore(),
        settings=Settings(None, None, None, Path("x.db")),
        static_dir=root if with_static else None,
        shutdown=shutdown,
        allowed_hosts=hosts,
    )
    return TestClient(app)


def test_index_and_assets_and_spa_fallback(tmp_path):
    c = build(tmp_path)
    assert "INDEX" in c.get("/").text
    r = c.get("/assets/a.js")
    assert r.status_code == 200 and "console.log" in r.text
    assert "INDEX" in c.get("/some/route").text
    assert c.head("/assets/a.js").status_code == 200


def test_api_never_falls_back(tmp_path):
    c = build(tmp_path)
    r = c.get("/api/nope")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
    assert "INDEX" not in r.text
    assert c.get("/api").status_code == 404


def test_traversal_never_leaks(tmp_path):
    c = build(tmp_path)
    for path in ("/..%2f..%2fsecret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt", "/%252e%252e/secret.txt"):
        r = c.get(path)
        assert "TOP-SECRET" not in r.text, path


def test_no_static_dir_root_404(tmp_path):
    assert build(tmp_path, with_static=False).get("/").status_code == 404


def test_shutdown_runs_after_response(tmp_path):
    calls = []
    c = build(tmp_path, shutdown=lambda: calls.append(1))
    r = c.post("/api/shutdown")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert calls == [1]


def test_shutdown_error_does_not_break_response(tmp_path):
    def boom():
        raise RuntimeError("x")

    c = build(tmp_path, shutdown=boom)
    r = c.post("/api/shutdown")
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_shutdown_absent_is_404(tmp_path):
    c = build(tmp_path, with_static=False)
    assert c.post("/api/shutdown").status_code == 404


def test_shutdown_guarded(tmp_path):
    calls = []
    c = build(tmp_path, shutdown=lambda: calls.append(1), hosts=local_hosts(47600))
    c.base_url = "http://127.0.0.1:47600"
    r = c.post("/api/shutdown", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and calls == []
    r = c.post("/api/shutdown", headers={"Origin": "http://127.0.0.1:47600", "Content-Type": "application/json"})
    assert r.status_code == 200 and calls == [1]


def test_static_on_unknown_api_any_method_is_json_404(tmp_path):
    c = build(tmp_path)
    for r in (c.post("/api/shutdown"), c.delete("/api/nope"), c.put("/api/nope"), c.patch("/api/x/y")):
        assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
    assert c.post("/").status_code == 405


def test_shutdown_called_at_most_once(tmp_path):
    calls = []
    c = build(tmp_path, shutdown=lambda: calls.append(1))
    for _ in range(3):
        assert c.post("/api/shutdown").json() == {"ok": True}
    assert calls == [1]


def _docs_statuses(packaged):
    svc, *_ = make()
    app = create_app(
        svc, key_store=MemoryKeyStore(), settings=Settings(None, None, None, Path("x.db")),
        packaged=packaged,
    )
    c = TestClient(app)
    return [c.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")]


def test_api_docs_off_when_packaged_on_in_dev():
    assert _docs_statuses(True) == [404, 404, 404]
    assert _docs_statuses(False) == [200, 200, 200]
