import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from app.models import Market, PriceBar, RawPeriod, Security, ShareCount

_SCHEMA = """
CREATE TABLE IF NOT EXISTS securities (
    market TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
    currency TEXT NOT NULL, provider_id TEXT NOT NULL,
    PRIMARY KEY (market, code)
);
CREATE TABLE IF NOT EXISTS raw_periods (
    market TEXT NOT NULL, code TEXT NOT NULL,
    fiscal_year INTEGER NOT NULL, kind TEXT NOT NULL,
    period_end TEXT NOT NULL, filed TEXT NOT NULL,
    revenue REAL, operating_income REAL, net_income REAL,
    equity REAL, total_equity REAL, total_liabilities REAL,
    operating_cash_flow REAL, capex REAL,
    PRIMARY KEY (market, code, fiscal_year, kind)
);
CREATE TABLE IF NOT EXISTS prices (
    market TEXT NOT NULL, code TEXT NOT NULL, day TEXT NOT NULL,
    close_adj REAL NOT NULL, close_raw REAL NOT NULL,
    PRIMARY KEY (market, code, day)
);
CREATE TABLE IF NOT EXISTS shares (
    market TEXT NOT NULL, code TEXT NOT NULL, day TEXT NOT NULL,
    shares REAL NOT NULL,
    PRIMARY KEY (market, code, day)
);
CREATE TABLE IF NOT EXISTS fetch_state (
    market TEXT NOT NULL, code TEXT NOT NULL,
    fetched_at TEXT, error TEXT,
    cash_flow_checked INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (market, code)
);
"""


@dataclass(frozen=True)
class FetchState:
    fetched_at: datetime | None  # last successful fetch (UTC)
    error: str | None


def _to_utc_text(at: datetime) -> str:
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(timezone.utc).isoformat()


class StoreClosed(Exception):
    """The store was closed (app shutting down); callers drop their work quietly."""


class _ClosedDB:
    def _fail(self, *a, **k):
        raise StoreClosed()

    execute = executemany = executescript = commit = __enter__ = _fail

    def __exit__(self, *a):
        return False

    def close(self) -> None:
        pass


class Store:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        with self._lock:
            self._db.executescript(_SCHEMA)
            have = {r[1] for r in self._db.execute("PRAGMA table_info(raw_periods)")}
            for col in ("operating_cash_flow", "capex"):
                if col not in have:
                    self._db.execute(f"ALTER TABLE raw_periods ADD COLUMN {col} REAL")
            have = {r[1] for r in self._db.execute("PRAGMA table_info(fetch_state)")}
            if "cash_flow_checked" not in have:
                self._db.execute(
                    "ALTER TABLE fetch_state ADD COLUMN cash_flow_checked INTEGER NOT NULL DEFAULT 0"
                )
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()
            self._db = _ClosedDB()

    # --- securities ---
    def replace_securities(self, market: Market, items: list[Security]) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM securities WHERE market = ?", (market,))
            self._db.executemany(
                "INSERT OR REPLACE INTO securities VALUES (?, ?, ?, ?, ?)",
                [(s.market, s.code, s.name, s.currency, s.provider_id) for s in items],
            )

    def securities_count(self, market: Market) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM securities WHERE market = ?", (market,)
            ).fetchone()
        return row[0]

    def search(self, q: str, limit: int = 20) -> list[Security]:
        q = q.strip().lower()
        if not q:
            return []
        # instr() matches literally, so '%' and '_' need no escaping.
        sql = """
            SELECT market, code, name, currency, provider_id FROM securities
            WHERE instr(lower(code), :q) > 0 OR instr(lower(name), :q) > 0
            ORDER BY CASE
                WHEN lower(code) = :q THEN 0
                WHEN instr(lower(code), :q) = 1 THEN 1
                WHEN instr(lower(name), :q) = 1 THEN 2
                ELSE 3 END,
                name, market, code
            LIMIT :limit
        """
        with self._lock:
            rows = self._db.execute(sql, {"q": q, "limit": limit}).fetchall()
        return [Security(*r) for r in rows]

    def get_security(self, market: Market, code: str) -> Security | None:
        with self._lock:
            row = self._db.execute(
                "SELECT market, code, name, currency, provider_id FROM securities "
                "WHERE market = ? AND code = ?",
                (market, code),
            ).fetchone()
        return Security(*row) if row else None

    # --- raw periods ---
    def save_raw_periods(self, sec: Security, items: list[RawPeriod]) -> None:
        rows = [
            (sec.market, sec.code, p.fiscal_year, p.kind, p.period_end.isoformat(),
             p.filed.isoformat(), p.revenue, p.operating_income, p.net_income,
             p.equity, p.total_equity, p.total_liabilities, p.operating_cash_flow, p.capex)
            for p in items
        ]
        # Values are replaced, but `filed` keeps the earlier date: an amended report's
        # rcept_no must not move the original disclosure date (ISO text compares as dates).
        with self._lock, self._db:
            self._db.executemany(
                "INSERT INTO raw_periods (market, code, fiscal_year, kind, period_end, filed, "
                "revenue, operating_income, net_income, equity, total_equity, total_liabilities, "
                "operating_cash_flow, capex) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(market, code, fiscal_year, kind) DO UPDATE SET "
                "period_end = excluded.period_end, "
                "filed = MIN(raw_periods.filed, excluded.filed), "
                "revenue = excluded.revenue, operating_income = excluded.operating_income, "
                "net_income = excluded.net_income, equity = excluded.equity, "
                "total_equity = excluded.total_equity, total_liabilities = excluded.total_liabilities, "
                "operating_cash_flow = excluded.operating_cash_flow, capex = excluded.capex",
                rows,
            )

    def load_raw_periods(self, sec: Security) -> list[RawPeriod]:
        with self._lock:
            rows = self._db.execute(
                "SELECT fiscal_year, kind, period_end, filed, revenue, operating_income, "
                "net_income, equity, total_equity, total_liabilities, operating_cash_flow, capex "
                "FROM raw_periods "
                "WHERE market = ? AND code = ? ORDER BY period_end, fiscal_year, kind",
                (sec.market, sec.code),
            ).fetchall()
        return [
            RawPeriod(r[0], r[1], date.fromisoformat(r[2]), date.fromisoformat(r[3]), *r[4:])
            for r in rows
        ]

    # --- prices ---
    def save_prices(self, sec: Security, items: list[PriceBar], replace: bool) -> None:
        rows = [(sec.market, sec.code, b.day.isoformat(), b.close_adj, b.close_raw) for b in items]
        with self._lock, self._db:
            if replace:
                self._db.execute(
                    "DELETE FROM prices WHERE market = ? AND code = ?", (sec.market, sec.code)
                )
            self._db.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?)", rows)

    def load_prices(self, sec: Security) -> list[PriceBar]:
        with self._lock:
            rows = self._db.execute(
                "SELECT day, close_adj, close_raw FROM prices "
                "WHERE market = ? AND code = ? ORDER BY day",
                (sec.market, sec.code),
            ).fetchall()
        return [PriceBar(date.fromisoformat(d), a, r) for d, a, r in rows]

    # --- shares ---
    def save_shares(self, sec: Security, items: list[ShareCount]) -> None:
        rows = [(sec.market, sec.code, s.day.isoformat(), s.shares) for s in items]
        with self._lock, self._db:
            self._db.executemany("INSERT OR REPLACE INTO shares VALUES (?,?,?,?)", rows)

    def load_shares(self, sec: Security) -> list[ShareCount]:
        with self._lock:
            rows = self._db.execute(
                "SELECT day, shares FROM shares WHERE market = ? AND code = ? ORDER BY day",
                (sec.market, sec.code),
            ).fetchall()
        return [ShareCount(date.fromisoformat(d), s) for d, s in rows]

    # --- fetch state ---
    def set_fetch_ok(self, sec: Security, at: datetime) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO fetch_state (market, code, fetched_at, error) VALUES (?,?,?,NULL) "
                "ON CONFLICT(market, code) DO UPDATE SET fetched_at = excluded.fetched_at, error = NULL",
                (sec.market, sec.code, _to_utc_text(at)),
            )

    def set_fetch_error(self, sec: Security, message: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO fetch_state (market, code, fetched_at, error) VALUES (?,?,NULL,?) "
                "ON CONFLICT(market, code) DO UPDATE SET error = excluded.error",
                (sec.market, sec.code, message),
            )

    def cash_flow_checked(self, sec: Security) -> bool:
        """True once a fetch with fundamentals succeeded after cash flow was introduced."""
        with self._lock:
            row = self._db.execute(
                "SELECT cash_flow_checked FROM fetch_state WHERE market = ? AND code = ?",
                (sec.market, sec.code),
            ).fetchone()
        return bool(row and row[0])

    def set_cash_flow_checked(self, sec: Security) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO fetch_state (market, code, fetched_at, error, cash_flow_checked) "
                "VALUES (?,?,NULL,NULL,1) ON CONFLICT(market, code) DO UPDATE SET cash_flow_checked = 1",
                (sec.market, sec.code),
            )

    def fetch_state(self, sec: Security) -> FetchState:
        with self._lock:
            row = self._db.execute(
                "SELECT fetched_at, error FROM fetch_state WHERE market = ? AND code = ?",
                (sec.market, sec.code),
            ).fetchone()
        if row is None:
            return FetchState(None, None)
        at = datetime.fromisoformat(row[0]) if row[0] else None
        return FetchState(at, row[1])
