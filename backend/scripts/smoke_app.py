"""Start a built app headlessly and exercise it. Usage: smoke_app.py <executable>"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

_SECRET_ENV = {"DART_API_KEY", "ALPHAVANTAGE_API_KEY", "SEC_CONTACT_EMAIL"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url: str, timeout: float = 5.0) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: smoke_app.py <executable>")
        return 2
    exe, port = argv[1], free_port()
    base = f"http://127.0.0.1:{port}"
    failures = 0

    def report(ok: bool, label: str, detail: str = "") -> None:
        nonlocal failures
        failures += 0 if ok else 1
        print(f"{'OK  ' if ok else 'FAIL'} {label}{(' - ' + detail) if detail else ''}", flush=True)

    with tempfile.TemporaryDirectory() as sc_data:
        sc_env = {k: v for k, v in os.environ.items() if k not in _SECRET_ENV}
        sc_env.update({"SIC_SELFCHECK": "1", "SIC_NO_BROWSER": "1", "SIC_DATA_DIR": sc_data})
        try:
            code = subprocess.run(
                [exe], env=sc_env, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ).returncode
        except subprocess.TimeoutExpired:
            code = -1
        sc_file = Path(sc_data) / "selfcheck.txt"
        lines = sc_file.read_text(encoding="utf-8").splitlines() if sc_file.is_file() else []
        for line in lines:
            print("     selfcheck:", line)
        report(code == 0 and bool(lines) and not any(l.startswith("FAIL") for l in lines),
               "self-check", f"exit code {code}")
        if failures:
            _dump_log(sc_data)
            return 1

    with tempfile.TemporaryDirectory() as data:
        env = {k: v for k, v in os.environ.items() if k not in _SECRET_ENV}
        env.update({"SIC_NO_BROWSER": "1", "SIC_PORT": str(port), "SIC_DATA_DIR": data})
        proc = subprocess.Popen([exe], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline, ident = time.monotonic() + 60, None
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    ident = json.loads(get(f"{base}/api/app", 1)[1])
                    break
                except (OSError, ValueError):
                    time.sleep(0.5)
            ok = bool(ident) and ident.get("app") == "stock-indicator-charts" and ident.get("packaged") is True
            report(ok, "GET /api/app identity", str(ident) if not ok else "")
            if not ok:
                _dump_log(data)
                return 1
            try:
                s = json.loads(get(f"{base}/api/settings")[1])
                shape = set(s.get("keys", {})) == {"dart", "alphavantage"} and all(
                    isinstance(v.get("set"), bool) for v in s["keys"].values()
                )
                report(shape, "GET /api/settings shape")
            except Exception as e:
                report(False, "GET /api/settings shape", type(e).__name__)
            try:
                status, body = get(f"{base}/")
                report(status == 200 and '<div id="root"' in body, "GET / serves the web app")
            except Exception as e:
                report(False, "GET / serves the web app", type(e).__name__)
            try:
                req = urllib.request.Request(
                    f"{base}/api/shutdown", data=b"{}", method="POST",
                    headers={"Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}",
                             "Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    report(r.status == 200, "POST /api/shutdown")
            except Exception as e:
                report(False, "POST /api/shutdown", type(e).__name__)
            try:
                code = proc.wait(timeout=15)
                report(code == 0, "process exited", f"code {code}")
            except subprocess.TimeoutExpired:
                report(False, "process exited", "still running after 15 s")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if failures:
            _dump_log(data)
    print("smoke test passed" if not failures else f"smoke test FAILED ({failures})")
    return 1 if failures else 0


def _dump_log(data: str) -> None:
    log = Path(data) / "app.log"
    if log.is_file():
        print("--- app.log (tail) ---")
        print("\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
