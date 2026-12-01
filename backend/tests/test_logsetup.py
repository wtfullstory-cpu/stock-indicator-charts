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
