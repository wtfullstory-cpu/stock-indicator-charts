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
from app.logsetup import configure

PORT = 47600
IDENTITY = "stock-indicator-charts"

log = logging.getLogger("app.launcher")


def probe(port: int) -> str:
    """'ours' if our app answers, 'other' if something else listens, 'free' if refused."""
    url = f"http://127.0.0.1:{port}/api/app"
    try:
        with urllib.request.urlopen(url, timeout=1) as resp:
            data = json.loads(resp.read(65536))
        return "ours" if isinstance(data, dict) and data.get("app") == IDENTITY else "other"
    except urllib.error.HTTPError:
        return "other"
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ConnectionRefusedError) or isinstance(e, ConnectionRefusedError):
            return "free"
        return "other"
    except ValueError:
        return "other"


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


def _open_when_ready(port: int) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if probe(port) == "ours":
            webbrowser.open(f"http://127.0.0.1:{port}/")
            return
        time.sleep(0.25)
    log.warning("server did not become ready within 30 s")


def main() -> None:
    configure(user_data_dir() / "app.log")
    import uvicorn

    from app.guard import local_hosts
    from app.main import create_app

    no_browser = os.environ.get("SIC_NO_BROWSER") == "1"
    preferred = int(os.environ.get("SIC_PORT") or PORT)
    port, running = choose_port(preferred, probe, free_port)
    if running:
        if not no_browser:
            webbrowser.open(f"http://127.0.0.1:{port}/")
        return

    server_ref: dict[str, uvicorn.Server] = {}

    def shutdown() -> None:
        server_ref["server"].should_exit = True

    app = create_app(
        allowed_hosts=local_hosts(port),
        static_dir=web_dir(),
        packaged=True,
        shutdown=shutdown,
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_config=None)
    )
    server_ref["server"] = server
    if not no_browser:
        threading.Thread(target=_open_when_ready, args=(port,), daemon=True).start()
    log.info("starting on port %s", port)
    try:
        server.run()
    except Exception:
        log.exception("server crashed")
        raise
    finally:
        log.info("stopped")


if __name__ == "__main__":
    main()
