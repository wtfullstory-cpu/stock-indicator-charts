import json
import logging
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

from app.config import REPO_ROOT, is_frozen, user_data_dir
from app import selfcheck
from app.logsetup import configure

PORT = 47600
IDENTITY = "stock-indicator-charts"

log = logging.getLogger("app.launcher")


HTTP_TIMEOUT = 1.0


def probe(port: int) -> str:
    """'ours' if our app answers, 'other' if something else listens, 'free' if refused."""
    try:
        sock = socket.create_connection(("127.0.0.1", port), timeout=3)
    except ConnectionRefusedError:
        return "free"
    except OSError:
        return "other"
    sock.close()
    url = f"http://127.0.0.1:{port}/api/app"
    try:
        with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read(65536))
    except (OSError, ValueError):  # includes URLError, HTTPError, timeouts
        return "other"
    return "ours" if isinstance(data, dict) and data.get("app") == IDENTITY else "other"


def parse_port(raw: str | None) -> int:
    raw = (raw or "").strip()
    if not raw:
        return PORT
    try:
        port = int(raw)
        if 1 <= port <= 65535:
            return port
    except ValueError:
        pass
    log.warning("ignoring invalid SIC_PORT; using %s", PORT)
    return PORT


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def choose_port(
    preferred: int, probe_fn: Callable[[int], str], free_port_fn: Callable[[], int]
) -> tuple[int | None, bool]:
    state = probe_fn(preferred)
    if state == "ours":
        return preferred, True
    if state == "free":
        return preferred, False
    return free_port_fn(), False


def web_dir() -> Path:
    if is_frozen():
        return Path(sys._MEIPASS) / "web"
    return REPO_ROOT / "frontend" / "dist"


class AlreadyRunning(Exception):
    """Another instance of this app owns the port."""

    def __init__(self, port: int) -> None:
        super().__init__(port)
        self.port = port


def _open_when_ready(server) -> None:
    """Open the browser once THIS server has started; a server that failed to bind never opens."""
    port = server.config.port
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not server.should_exit:
        if server.started and probe(port) == "ours":
            webbrowser.open(f"http://127.0.0.1:{port}/")
            return
        time.sleep(0.25)
    log.warning("server did not become ready within 30 s")


def run_server(
    make_app: Callable[[int], object],
    port: int,
    on_server: Callable[[object], None],
    probe_fn: Callable[[int], str] | None = None,
) -> int | None:
    """Run uvicorn on port; if binding fails retry once on a free port.

    make_app(port) builds the app (its allowed hosts depend on the port). Returns the
    port that was served, or None if the server could not start.
    """
    import uvicorn

    for attempt in (1, 2):
        server = uvicorn.Server(
            uvicorn.Config(
                make_app(port), host="127.0.0.1", port=port, access_log=False,
                log_config=None, timeout_graceful_shutdown=5,
            )
        )
        on_server(server)
        log.info("starting on port %s", port)
        try:
            server.run()
        except SystemExit:
            pass
        except Exception:
            log.exception("server crashed")
            return None
        if server.started:
            return port
        server.should_exit = True  # stops this attempt's opener thread
        if attempt == 1:
            if (probe_fn or probe)(port) == "ours":
                raise AlreadyRunning(port)
            port = free_port()
            log.warning("could not bind; retrying on port %s", port)
    return None


def main() -> None:
    data_dir = user_data_dir()
    configure(data_dir / "app.log")
    if os.environ.get("SIC_SELFCHECK") == "1":
        sys.exit(selfcheck.run(data_dir))

    from app.guard import local_hosts
    from app.main import create_app

    no_browser = os.environ.get("SIC_NO_BROWSER") == "1"
    preferred = parse_port(os.environ.get("SIC_PORT"))
    port, running = choose_port(preferred, probe, free_port)
    if running:
        if not no_browser:
            webbrowser.open(f"http://127.0.0.1:{port}/")
        return

    servers: list = []

    def shutdown() -> None:
        servers[-1].should_exit = True

    def make_app(p: int):
        return create_app(
            allowed_hosts=local_hosts(p), static_dir=web_dir(), packaged=True, shutdown=shutdown
        )

    def on_server(server) -> None:
        servers.append(server)
        if not no_browser:
            threading.Thread(target=_open_when_ready, args=(server,), daemon=True).start()

    try:
        used = run_server(make_app, port, on_server)
    except AlreadyRunning as e:
        log.info("another instance won the race on port %s; opening it", e.port)
        if not no_browser:
            webbrowser.open(f"http://127.0.0.1:{e.port}/")
        return
    if used is None:
        log.error("server failed to start")
        sys.exit(1)
    log.info("stopped")


if __name__ == "__main__":
    main()
