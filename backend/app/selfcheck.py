"""Offline self-check of a built bundle (SIC_SELFCHECK=1). No server, network or keychain items."""
import logging
from pathlib import Path
from typing import Callable

log = logging.getLogger("app.selfcheck")


def check_yfinance() -> str:
    import yfinance  # noqa: F401

    return ""


def check_curl_cffi() -> str:
    import curl_cffi  # noqa: F401

    return ""


def check_keyring() -> str:
    import keyring
    from keyring.backends import fail, null

    backend = keyring.get_keyring()
    name = type(backend).__name__
    if isinstance(backend, (fail.Keyring, null.Keyring)):
        raise RuntimeError(f"no usable credential backend ({name})")
    inner = getattr(backend, "backends", None)
    if inner is not None and len(list(inner)) == 0:
        raise RuntimeError(f"no viable credential backend ({name})")
    return name


def check_zoneinfo() -> str:
    from zoneinfo import ZoneInfo

    ZoneInfo("Asia/Seoul")
    ZoneInfo("America/New_York")
    return ""


def check_certifi() -> str:
    import certifi

    if not Path(certifi.where()).is_file():
        raise RuntimeError("CA bundle missing")
    return ""


def check_providers() -> str:
    import app.providers.alphavantage  # noqa: F401
    import app.providers.dart  # noqa: F401
    import app.providers.prices  # noqa: F401

    return ""


def _check_web(web_dir: Path) -> Callable[[], str]:
    def check() -> str:
        if not (Path(web_dir) / "index.html").is_file():
            raise RuntimeError("index.html not found in web folder")
        return ""

    return check


def run_checks(web_dir: Path | None = None, overrides: dict[str, Callable[[], str]] | None = None):
    """Return [(name, ok, detail)]. `overrides` replaces checks by name (tests)."""
    if web_dir is None:
        from app.launcher import web_dir as default_web_dir

        web_dir = default_web_dir()
    checks: dict[str, Callable[[], str]] = {
        "yfinance": check_yfinance,
        "curl_cffi": check_curl_cffi,
        "keyring": check_keyring,
        "zoneinfo": check_zoneinfo,
        "certifi": check_certifi,
        "web": _check_web(web_dir),
        "providers": check_providers,
    }
    checks.update(overrides or {})
    results = []
    for name, fn in checks.items():
        try:
            results.append((name, True, fn() or ""))
        except Exception as e:  # noqa: BLE001
            results.append((name, False, str(e) or type(e).__name__))
    return results


def format_lines(results) -> list[str]:
    out = []
    for name, ok, detail in results:
        if ok:
            out.append(f"OK {name}" + (f": {detail}" if detail else ""))
        else:
            out.append(f"FAIL {name}: {detail}")
    return out


def run(data_dir: Path, web_dir: Path | None = None) -> int:
    results = run_checks(web_dir)
    lines = format_lines(results)
    Path(data_dir, "selfcheck.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for line in lines:
        log.info("selfcheck %s", line)
    return 0 if all(ok for _, ok, _ in results) else 1
