import logging
import re
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import is_frozen

QUIET_LOGGERS = ("httpx", "httpcore", "yfinance", "urllib3", "peewee")

# API keys travel in request URLs; scrub anything that looks like one from every record,
# including formatted tracebacks.
_KEY_PARAM = re.compile(r"(?i)((?:api_?key|crtfc_key|token|key)(?:=|%3d))[^&\s'\"]+")


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return _KEY_PARAM.sub(r"\1***", super().format(record))


class _Stream:
    """File-like object that feeds a logger; replaces a missing sys.stdout/sys.stderr."""

    def __init__(self, logger: logging.Logger, level: int) -> None:
        self._logger, self._level = logger, level
        self._busy = threading.local()

    def write(self, text: str) -> int:
        if getattr(self._busy, "on", False):
            return len(text)  # the logging handler itself is failing: drop, never recurse
        self._busy.on = True
        try:
            text = text.rstrip()
            if text:
                self._logger.log(self._level, text)
        finally:
            self._busy.on = False
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def configure(log_file: Path) -> None:
    log_file = Path(log_file)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(_RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    if is_frozen():
        logging.raiseExceptions = False
    if sys.stdout is None:
        sys.stdout = _Stream(logging.getLogger("stdout"), logging.INFO)
    if sys.stderr is None:
        sys.stderr = _Stream(logging.getLogger("stderr"), logging.WARNING)
