import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from app import launcher


def test_choose_port_ours():
    assert launcher.choose_port(47600, lambda p: "ours", lambda: 1234) == (47600, True)


def test_choose_port_free():
    assert launcher.choose_port(47600, lambda p: "free", lambda: 1234) == (47600, False)


def test_choose_port_other():
    assert launcher.choose_port(47600, lambda p: "other", lambda: 1234) == (1234, False)


def _serve(body: bytes, ctype: str):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.mark.parametrize(
    "body,ctype,expected",
    [
        (json.dumps({"app": "stock-indicator-charts"}).encode(), "application/json", "ours"),
        (json.dumps({"app": "something-else"}).encode(), "application/json", "other"),
        (b"<html></html>", "text/html", "other"),
    ],
)
def test_probe_http(body, ctype, expected):
    srv = _serve(body, ctype)
    try:
        assert launcher.probe(srv.server_address[1]) == expected
    finally:
        srv.shutdown()
        srv.server_close()


def test_probe_closed_port_is_free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert launcher.probe(port) == "free"


def test_free_port_is_bindable():
    port = launcher.free_port()
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))


def test_web_dir_not_frozen():
    assert launcher.web_dir() == launcher.REPO_ROOT / "frontend" / "dist"


def test_web_dir_frozen(monkeypatch):
    monkeypatch.setattr(launcher, "is_frozen", lambda: True)
    monkeypatch.setattr(launcher.sys, "_MEIPASS", "/x/y", raising=False)
    assert launcher.web_dir() == Path("/x/y") / "web"


def test_probe_connects_but_never_answers_is_other(monkeypatch):
    import time

    monkeypatch.setattr(launcher, "HTTP_TIMEOUT", 0.5)
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    try:
        t = time.monotonic()
        assert launcher.probe(srv.getsockname()[1]) == "other"
        assert time.monotonic() - t < 5
    finally:
        srv.close()


def test_parse_port(caplog):
    assert launcher.parse_port(None) == launcher.PORT
    assert launcher.parse_port("") == launcher.PORT
    assert launcher.parse_port("50123") == 50123
    for bad in ("abc", "0", "70000", "-5"):
        assert launcher.parse_port(bad) == launcher.PORT


def test_run_server_retries_on_free_port_when_port_taken():
    from fastapi import FastAPI

    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    taken = holder.getsockname()[1]
    servers = []
    try:
        def on_server(s):
            servers.append(s)
            threading.Timer(1.0, lambda: setattr(s, "should_exit", True)).start()

        port = launcher.run_server(lambda p: FastAPI(), taken, on_server=on_server)
        assert port != taken
        assert len(servers) == 2
    finally:
        holder.close()


def test_run_server_gives_up_if_retry_also_fails(monkeypatch):
    from fastapi import FastAPI

    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    taken = holder.getsockname()[1]
    monkeypatch.setattr(launcher, "free_port", lambda: taken)
    try:
        assert launcher.run_server(lambda p: FastAPI(), taken, on_server=lambda s: None) is None
    finally:
        holder.close()


def _identity_server(port=0):
    body = json.dumps({"app": "stock-indicator-charts"}).encode()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_double_launch_race_opens_one_tab_and_starts_no_server(tmp_path, monkeypatch):
    import logging

    srv = _identity_server()
    port = srv.server_address[1]
    real_probe = launcher.probe
    calls = {"n": 0}

    def racy_probe(p):
        calls["n"] += 1
        return "free" if calls["n"] == 1 else real_probe(p)

    opened = []
    monkeypatch.setattr(launcher, "probe", racy_probe)
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: opened.append(url))
    monkeypatch.setenv("SIC_PORT", str(port))
    monkeypatch.setenv("SIC_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("SIC_NO_BROWSER", raising=False)
    monkeypatch.delenv("SIC_SELFCHECK", raising=False)
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        launcher.main()  # returns normally (exit 0), no server
        import time

        time.sleep(0.6)  # a stray opener thread would fire by now
    finally:
        for h in list(root.handlers):
            if h not in before:
                root.removeHandler(h)
                h.close()
        srv.shutdown()
        srv.server_close()
    assert opened == [f"http://127.0.0.1:{port}/"]


def test_run_server_bind_failure_with_other_listener_falls_back():
    from fastapi import FastAPI

    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    taken = holder.getsockname()[1]
    try:
        def on_server(s):
            threading.Timer(1.0, lambda: setattr(s, "should_exit", True)).start()

        port = launcher.run_server(lambda p: FastAPI(), taken, on_server, probe_fn=lambda p: "other")
        assert port != taken
    finally:
        holder.close()


def test_run_server_bind_failure_with_our_app_raises():
    from fastapi import FastAPI

    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    taken = holder.getsockname()[1]
    try:
        with pytest.raises(launcher.AlreadyRunning):
            launcher.run_server(lambda p: FastAPI(), taken, lambda s: None, probe_fn=lambda p: "ours")
    finally:
        holder.close()


def test_selfcheck_env_runs_checks_and_exits(tmp_path, monkeypatch):
    import logging

    monkeypatch.setenv("SIC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIC_SELFCHECK", "1")
    monkeypatch.setattr(launcher.selfcheck, "run", lambda d: 7)
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        with pytest.raises(SystemExit) as e:
            launcher.main()
    finally:
        for h in list(root.handlers):
            if h not in before:
                root.removeHandler(h)
                h.close()
    assert e.value.code == 7
