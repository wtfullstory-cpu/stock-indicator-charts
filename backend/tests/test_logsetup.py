import logging
import sys

import pytest

from app import logsetup


@pytest.fixture(autouse=True)
def _restore():
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    levels = {n: logging.getLogger(n).level for n in logsetup.QUIET_LOGGERS}
    out, err = sys.stdout, sys.stderr
    yield
    for h in list(root.handlers):
        if h not in handlers:
            root.removeHandler(h)
            h.close()
    root.setLevel(level)
    for n, lv in levels.items():
        logging.getLogger(n).setLevel(lv)
    sys.stdout, sys.stderr = out, err


def _flush():
    for h in logging.getLogger().handlers:
        h.flush()


def test_url_loggers_quiet_and_app_warning_logged(tmp_path):
    f = tmp_path / "app.log"
    logsetup.configure(f)
    logging.getLogger("httpx").info("GET https://x/?apikey=SECRETVALUE123")
    logging.getLogger("app").warning("hello-warning")
    _flush()
    text = f.read_text(encoding="utf-8")
    assert "SECRETVALUE123" not in text
    assert "hello-warning" in text


def test_print_with_no_stdout(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    logsetup.configure(tmp_path / "app.log")
    print("x")
    sys.stderr.write("y")


def test_url_encoded_key_redacted(tmp_path):
    f = tmp_path / "app.log"
    logsetup.configure(f)
    logging.getLogger("app").warning("failed https://x/?foo=1&apikey%3DSECRETVALUE123&z=2 and apikey%3dOTHERSECRET99")
    _flush()
    text = f.read_text(encoding="utf-8")
    assert "SECRETVALUE123" not in text and "OTHERSECRET99" not in text


def test_no_recursion_when_handler_fails_with_redirected_stderr(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(logging, "raiseExceptions", True)
    logsetup.configure(tmp_path / "app.log")
    handler = next(
        h for h in logging.getLogger().handlers if getattr(h, "baseFilename", "").endswith("app.log")
    )

    def boom(data):
        raise OSError("disk full")

    monkeypatch.setattr(handler.stream, "write", boom)
    logging.getLogger("app").warning("trigger")  # must terminate, not recurse
    sys.stderr.write("direct")


def test_raise_exceptions_disabled_when_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(logging, "raiseExceptions", True)
    monkeypatch.setattr(logsetup, "is_frozen", lambda: True)
    logsetup.configure(tmp_path / "app.log")
    assert logging.raiseExceptions is False
