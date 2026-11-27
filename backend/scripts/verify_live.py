"""Live verification: real sources, real service. Report only; always exits 0.

Run: cd backend && uv run python scripts/verify_live.py
"""
import sys
import traceback
from bisect import bisect_left, bisect_right
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.calc.quarters import to_quarters  # noqa: E402
from app.config import REPO_ROOT, get_settings  # noqa: E402
from app.main import build_service  # noqa: E402
from app.models import Security  # noqa: E402

TARGETS = [
    ("삼성전자", "KR", "005930", None, "2018-05-04"),
    ("AAPL", "US", "AAPL", Security("US", "AAPL", "Apple Inc.", "USD", "0000320193"), "2020-08-31"),
    ("NVDA", "US", "NVDA", Security("US", "NVDA", "NVIDIA Corp", "USD", "0001045810"), "2024-06-10"),
]
SPLIT_IDS = ["price", "eps", "bps", "per"]
TABLE_IDS = ["price", "per", "pbr", "psr", "eps", "bps", "roe", "debt_ratio"]
LINES: list[tuple[str, str, str]] = []  # (security, status, text)


def emit(name: str, status: str, text: str) -> None:
    LINES.append((name, status, text))
    print(f"{status:<5} [{name}] {text}", flush=True)


def fmt(v) -> str:
    if v is None:
        return "–"
    return f"{v:,.2f}" if abs(v) < 1e6 else f"{v:,.0f}"


def at(res, ids, day):
    """Values of ids on the trading day == day (exact) and the previous trading day."""
    i = bisect_left(res.dates, day)
    if i >= len(res.dates) or res.dates[i] != day or i == 0:
        return None
    return res.dates[i - 1], {k: (res.series[k][i - 1], res.series[k][i]) for k in ids}


def check_security(svc, label, market, code, sec, split_day):
    from datetime import date

    is_us = market == "US"
    if sec is None:
        sec = svc.get_security(market, code)
    if sec is None:
        emit(label, "FAIL", f"종목을 찾지 못했다: {market} {code}")
        return None
    split = date.fromisoformat(split_day)

    # 1. load
    svc.ensure_loaded(sec)
    st = svc.status(sec)
    err = f" / 오류: {st.error}" if st.error else ""
    if st.loaded and not st.error:
        emit(label, "PASS", f"로드 성공{err}")
    elif st.loaded and is_us:
        emit(label, "PASS", f"주가 로드 성공, 재무는 실패(예상됨){err}")
    else:
        emit(label, "FAIL", f"로드 실패 (loaded={st.loaded}){err}")
    if not st.loaded:
        return sec

    res = svc.series(sec, SPLIT_IDS + ["net_income"], None)
    store = svc._store
    quarters = to_quarters(store.load_raw_periods(sec))
    has_fund = bool(quarters)

    # 2. split price continuity
    try:
        got = at(res, SPLIT_IDS, split)
        if got is None:
            emit(label, "FAIL", f"분할 주가 연속성: {split_day} 거래일 데이터 없음")
        else:
            prev, vals = got
            p0, p1 = vals["price"]
            chg = p1 / p0 - 1
            ok = abs(chg) < 0.15
            emit(label, "PASS" if ok else "FAIL",
                 f"분할 주가 연속성 {prev}→{split_day}: {p0:,.2f}→{p1:,.2f} ({chg:+.2%}, 기준 15% 미만)")
    except Exception as exc:  # noqa: BLE001
        emit(label, "FAIL", f"분할 주가 연속성 오류: {exc!r}")

    # 3. split per-share continuity
    if not has_fund:
        if is_us:
            emit(label, "SKIP", "분할 주당 지표 연속성 (미국 재무 데이터 미연결)")
        else:
            emit(label, "FAIL", "분할 주당 지표 연속성: 재무 데이터 없음")
    else:
        try:
            got = at(res, SPLIT_IDS, split)
            if got is None:
                emit(label, "FAIL", "분할 주당 지표 연속성: 거래일 데이터 없음")
            else:
                prev, vals = got
                for k, tol in (("eps", 0.01), ("bps", 0.01), ("per", 0.15)):
                    a, b = vals[k]
                    if a is None or b is None:
                        emit(label, "FAIL", f"분할 {k} 연속성: 값 없음 ({prev}={a}, {split_day}={b}) — 해당 시점 재무 데이터 없음")
                        continue
                    chg = b / a - 1
                    emit(label, "PASS" if abs(chg) < tol else "FAIL",
                         f"분할 {k} 연속성 {prev}→{split_day}: {a:,.4g}→{b:,.4g} ({chg:+.2%}, 기준 {tol:.0%} 미만)")
        except Exception as exc:  # noqa: BLE001
            emit(label, "FAIL", f"분할 주당 지표 연속성 오류: {exc!r}")

    # 4. no look-ahead
    if not has_fund:
        emit(label, "SKIP" if is_us else "FAIL",
             "발표 전 값 미반영 (미국 재무 데이터 미연결)" if is_us else "발표 전 값 미반영: 재무 데이터 없음")
    else:
        try:
            dates = res.dates
            ni = res.series["net_income"]
            idxs = [i for i in range(4, len(quarters))]
            for i in idxs[-3:]:
                q = quarters[i]
                prev_ttm = sum(x.net_income for x in quarters[i - 4 : i])
                new_ttm = sum(x.net_income for x in quarters[i - 3 : i + 1])
                j = bisect_left(dates, q.filed)  # first trading day on/after filed
                if j == 0 or j >= len(dates):
                    emit(label, "FAIL", f"발표 전 값 미반영 {q.period_end}: filed {q.filed} 주변 거래일 없음")
                    continue
                before, after = ni[j - 1], ni[j]
                ok = (before is not None and after is not None
                      and abs(before - prev_ttm) <= 0.5 and abs(after - new_ttm) <= 0.5)
                emit(label, "PASS" if ok else "FAIL",
                     f"발표 전 값 미반영 {q.period_end} (filed {q.filed}): 전일 {fmt(before)} vs 직전 TTM {fmt(prev_ttm)}, "
                     f"{dates[j]} {fmt(after)} vs 새 TTM {fmt(new_ttm)}")
        except Exception as exc:  # noqa: BLE001
            emit(label, "FAIL", f"발표 전 값 미반영 오류: {exc!r}")

    # 5. depth
    try:
        full = svc.series(sec, ["per"], None)
        first = next((d for d, v in zip(full.dates, full.series["per"]) if v is not None), None)
        if is_us and not has_fund:
            emit(label, "SKIP", f"이력 깊이: 재무 분기 0개 (미국 재무 데이터 미연결), 주가 시작 {full.dates[0]}")
        else:
            emit(label, "PASS" if first else "FAIL", f"이력 깊이: PER 첫 날짜 {first}, 저장된 분기 {len(quarters)}개")
    except Exception as exc:  # noqa: BLE001
        emit(label, "FAIL", f"이력 깊이 오류: {exc!r}")
    return sec


def main() -> int:
    settings = get_settings()
    db = REPO_ROOT / "data" / "verify_live.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        Path(str(db) + suffix).unlink(missing_ok=True)
    svc = build_service(replace(settings, db_path=db))

    secs = {}
    for label, market, code, sec, split_day in TARGETS:
        print(f"\n=== {label} ({market} {code}) ===", flush=True)
        try:
            secs[label] = check_security(svc, label, market, code, sec, split_day)
        except Exception:  # noqa: BLE001
            emit(label, "FAIL", "예상치 못한 오류: " + traceback.format_exc().splitlines()[-1])
            secs[label] = None

    print("\n=== 최신 값 ===")
    header = ["종목", "날짜"] + ["주가", "PER", "PBR", "PSR", "EPS", "BPS", "ROE", "부채비율"]
    rows = [header]
    for label, *_ in TARGETS:
        sec = secs.get(label)
        try:
            if sec is None:
                raise ValueError("no security")
            r = svc.series(sec, TABLE_IDS, None)
            if not r.dates:
                raise ValueError("no data")
            rows.append([label, str(r.dates[-1])] + [fmt(r.series[k][-1]) for k in TABLE_IDS])
        except Exception as exc:  # noqa: BLE001
            rows.append([label, f"오류: {exc}"] + ["–"] * len(TABLE_IDS))
    widths = [max(len(r[i]) for r in rows) for i in range(len(header))]
    for r in rows:
        print("  ".join(c.ljust(w) for c, w in zip(r, widths)))
    return 0


if __name__ == "__main__":
    main()
    sys.exit(0)
