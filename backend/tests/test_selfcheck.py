from pathlib import Path

from app import selfcheck


def test_all_pass_in_dev_env(tmp_path):
    (tmp_path / "index.html").write_text("<div id='root'></div>")
    results = selfcheck.run_checks(web_dir=tmp_path)
    assert all(ok for _, ok, _ in results), results
    names = [n for n, _, _ in results]
    assert "keyring" in names and "web" in names and "zoneinfo" in names


def test_injected_failure_reported(tmp_path):
    (tmp_path / "index.html").write_text("x")

    def boom():
        raise RuntimeError("nope")

    results = selfcheck.run_checks(web_dir=tmp_path, overrides={"yfinance": boom})
    bad = [(n, d) for n, ok, d in results if not ok]
    assert bad == [("yfinance", "nope")]
    lines = selfcheck.format_lines(results)
    assert "FAIL yfinance: nope" in lines and any(l.startswith("OK ") for l in lines)


def test_missing_web_index_fails(tmp_path):
    results = dict((n, ok) for n, ok, _ in selfcheck.run_checks(web_dir=tmp_path))
    assert results["web"] is False


def test_fail_keyring_backend_detected(monkeypatch):
    import keyring
    from keyring.backends import fail, null

    for backend in (fail.Keyring(), null.Keyring()):
        monkeypatch.setattr(keyring, "get_keyring", lambda b=backend: b)
        try:
            selfcheck.check_keyring()
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected failure")


def test_run_writes_file(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("x")
    code = selfcheck.run(tmp_path, web_dir=tmp_path / "web")
    text = (tmp_path / "selfcheck.txt").read_text(encoding="utf-8")
    assert code == 0 and "OK keyring" in text
    code = selfcheck.run(tmp_path, web_dir=tmp_path / "nope")
    assert code == 1 and "FAIL web" in (tmp_path / "selfcheck.txt").read_text(encoding="utf-8")
