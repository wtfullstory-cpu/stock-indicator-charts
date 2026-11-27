"""Live smoke check of the real data sources (OpenDART, SEC EDGAR, yfinance, pykrx).

Run: cd backend && uv run python scripts/smoke_data.py
Prints one OK/FAIL line per check and saves trimmed response samples into
tests/fixtures/. Always exits 0 (it is a report, not a gate). Never prints the
API key or the contact e-mail.
"""
import io
import json
import sys
import time
import traceback
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings  # noqa: E402

FIX = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
SETTINGS = get_settings()
KEY = SETTINGS.dart_api_key or ""
EMAIL = SETTINGS.sec_contact_email or ""

DART = "https://opendart.fss.or.kr/api"
SAMSUNG = "00126380"
SEC_UA = f"stock-indicator-charts {EMAIL}"
TIMEOUT = 60

ACCOUNT_IDS = [
    "ifrs-full_Revenue",
    "dart_OperatingIncomeLoss",
    "ifrs-full_ProfitLossAttributableToOwnersOfParent",
    "ifrs-full_EquityAttributableToOwnersOfParent",
    "ifrs-full_Equity",
    "ifrs-full_Liabilities",
]
EDGAR_CONCEPTS = {
    "us-gaap": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "OperatingIncomeLoss",
        "NetIncomeLoss",
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "Liabilities",
        "LiabilitiesAndStockholdersEquity",
        "WeightedAverageNumberOfSharesOutstandingBasic",
    ],
    "dei": ["EntityCommonStockSharesOutstanding"],
}

dart_calls = 0
last_sec = 0.0


def redact(text: str) -> str:
    text = str(text)
    if KEY:
        text = text.replace(KEY, "***")
    if EMAIL:
        text = text.replace(EMAIL, "<email>")
    return text


def dart_get(path: str, **params):
    global dart_calls
    dart_calls += 1
    params["crtfc_key"] = KEY
    r = httpx.get(f"{DART}/{path}", params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r


def dart_json(path: str, **params) -> dict:
    return dart_get(path, **params).json()


def sec_get(url: str) -> httpx.Response:
    global last_sec
    wait = 0.15 - (time.monotonic() - last_sec)
    if wait > 0:
        time.sleep(wait)
    r = httpx.get(
        url, headers={"User-Agent": SEC_UA, "Accept-Encoding": "gzip"}, timeout=TIMEOUT
    )
    last_sec = time.monotonic()
    if r.status_code >= 400:
        import re

        m = re.search(r"<title>(.*?)</title>", r.text, re.S)
        title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
        raise RuntimeError(f"HTTP {r.status_code} from {url.split('/')[2]}: {title}")
    return r


def save_json(name: str, obj) -> None:
    text = json.dumps(obj, ensure_ascii=False, indent=1)
    assert not (KEY and KEY in text) and not (EMAIL and EMAIL in text), name
    (FIX / name).write_text(text, encoding="utf-8")


def save_raw_json(name: str, response: httpx.Response) -> None:
    """Save a response body unmodified (after verifying it holds no secrets)."""
    text = response.text
    assert not (KEY and KEY in text) and not (EMAIL and EMAIL in text), name
    (FIX / name).write_text(text, encoding="utf-8")


def report(n: int, title: str, fn) -> None:
    try:
        ok, detail = fn()
        print(f"[{n}] {'OK  ' if ok else 'FAIL'} {title}: {redact(detail)}")
    except Exception as e:  # a failing check must not stop the others
        print(f"[{n}] FAIL {title}: {type(e).__name__}: {redact(e)[:300]}")
        if "--trace" in sys.argv:
            print(redact(traceback.format_exc()))


def num(s):
    s = (s or "").replace(",", "").strip()
    return None if s in ("", "-") else float(s)


# ---------------------------------------------------------------- 1. DART
def check_dart_statements():
    notes = []
    all_ok = True
    for code in ("11013", "11012", "11014", "11011"):
        resp = dart_get(
            "fnlttSinglAcntAll.json",
            corp_code=SAMSUNG, bsns_year="2023", reprt_code=code, fs_div="CFS",
        )
        save_raw_json(f"dart_samsung_2023_{code}.json", resp)
        d = resp.json()
        if d.get("status") != "000":
            all_ok = False
            notes.append(f"{code}:status={d.get('status')}")
            continue
        rows = d["list"]
        found = {a: sorted({r["sj_div"] for r in rows if r["account_id"] == a}) for a in ACCOUNT_IDS}
        missing = [a for a, v in found.items() if not v]
        if missing:
            all_ok = False
        rcepts = {r["rcept_no"][:8] for r in rows}
        notes.append(f"{code}:rows={len(rows)},missing={len(missing)},rcept8={sorted(rcepts)}")
    return all_ok, "; ".join(notes) + " (details in docs/data-notes.md)"


# ---------------------------------------------------------------- 2. DART start year
def check_dart_start_year():
    out = {}
    for year in (2014, 2015, 2016):
        for code in ("11013", "11012", "11014", "11011"):
            d = dart_json(
                "fnlttSinglAcntAll.json",
                corp_code=SAMSUNG, bsns_year=str(year), reprt_code=code, fs_div="CFS",
            )
            out[f"{year}/{code}"] = d.get("status")
    ok = any(v == "000" for k, v in out.items() if not k.endswith("/11011"))
    return ok, ", ".join(f"{k}={v}" for k, v in out.items())


# ---------------------------------------------------------------- 3. stockTotqySttus
def check_stock_total():
    parts = []
    ok = True
    for code in ("11011", "11013", "11012", "11014"):
        resp = dart_get(
            "stockTotqySttus.json", corp_code=SAMSUNG, bsns_year="2023", reprt_code=code
        )
        if code in ("11011", "11013"):
            save_raw_json(f"dart_samsung_2023_stock_{code}.json", resp)
        d = resp.json()
        if d.get("status") != "000":
            ok = False
            parts.append(f"{code}:status={d.get('status')}")
            continue
        rows = [(r.get("se"), r.get("istc_totqy")) for r in d["list"]]
        stlm = {r.get("stlm_dt") for r in d["list"]}
        parts.append(f"{code}:{rows} stlm_dt={sorted(stlm)}")
        if code == "11011":
            sums = [n for se, n in rows if n and num(n) == 5969782550 + 822886700]
            ok = ok and bool(sums)
    return ok, " | ".join(parts)[:600]


# ---------------------------------------------------------------- 4. corpCode.xml
def check_corpcode():
    r = dart_get("corpCode.xml")
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    name = zf.namelist()[0]
    root = ET.fromstring(zf.read(name))
    lst = root.findall("list")
    listed = [e for e in lst if (e.findtext("stock_code") or "").strip()]
    empty = [e for e in lst if not (e.findtext("stock_code") or "").strip()]

    def pick(pred, n):
        return [e for e in listed if pred(e)][:n]

    chosen = [e for e in listed if e.findtext("corp_code") == SAMSUNG]
    chosen += pick(lambda e: e.findtext("corp_code") != SAMSUNG, 9)
    chosen += empty[:10]
    out = ET.Element("result")
    for tag in ("status", "message"):
        el = ET.SubElement(out, tag)
        el.text = root.findtext(tag) or ("000" if tag == "status" else "정상")
    for e in chosen:
        out.append(e)
    ET.indent(out)
    xml = ET.tostring(out, encoding="unicode")
    (FIX / "dart_corpcode_sample.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n' + xml + "\n", encoding="utf-8"
    )
    sam = chosen[0].findtext("stock_code") if chosen else None
    return len(listed) > 1000 and sam == "005930", (
        f"file={name}, entries={len(lst)}, with stock_code={len(listed)}, "
        f"samsung stock_code={sam}, sample entries saved={len(chosen)}"
    )


# ---------------------------------------------------------------- 5. EDGAR companyfacts
def check_edgar_facts():
    r = sec_get("https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json")
    full = r.json()
    facts = full["facts"]
    present = {}
    for ns, concepts in EDGAR_CONCEPTS.items():
        for c in concepts:
            present[f"{ns}:{c}"] = c in facts.get(ns, {})
    trimmed = {k: v for k, v in full.items() if k != "facts"}
    trimmed["facts"] = {
        ns: {c: facts[ns][c] for c in concepts if c in facts.get(ns, {})}
        for ns, concepts in EDGAR_CONCEPTS.items()
    }
    text = json.dumps(trimmed, separators=(",", ":"))
    note = "full history"
    if len(text) > 300_000:
        for ns in trimmed["facts"].values():
            for c in ns.values():
                for unit, arr in c["units"].items():
                    c["units"][unit] = [f for f in arr if f["end"] >= "2019-01-01"]
        note = "trimmed to end>=2019-01-01"
    save_json("edgar_aapl_companyfacts.json", trimmed)
    size = (FIX / "edgar_aapl_companyfacts.json").stat().st_size
    core = [k for k in present if k.split(":")[1] in (
        "RevenueFromContractWithCustomerExcludingAssessedTax", "OperatingIncomeLoss",
        "NetIncomeLoss", "StockholdersEquity", "Liabilities", "EntityCommonStockSharesOutstanding")]
    missing = [k for k in core if not present[k]]
    fields = set()
    n = facts["us-gaap"]["NetIncomeLoss"]["units"]["USD"]
    for f in n:
        fields |= set(f)
    return not missing, (
        f"missing core={missing}; fact fields={sorted(fields)}; "
        f"fixture={size // 1024}KB ({note}); fallbacks present="
        f"{[k.split(':')[1] for k, v in present.items() if v]}"
    )


# ---------------------------------------------------------------- 6. EDGAR tickers
def check_edgar_tickers():
    r = sec_get("https://www.sec.gov/files/company_tickers.json")
    d = r.json()
    keys = list(d.keys())
    first = {k: d[k] for k in keys[:30]}
    by_ticker = {v["ticker"]: (k, v) for k, v in d.items()}
    for t in ("AAPL", "NVDA", "GOOGL", "BRK-B"):
        if t in by_ticker and by_ticker[t][0] not in first:
            first[by_ticker[t][0]] = by_ticker[t][1]
    save_json("edgar_company_tickers.json", first)
    have = [t for t in ("AAPL", "NVDA", "GOOGL", "BRK-B") if t in by_ticker]
    sample = next(iter(d.values()))
    return len(d) > 1000 and len(have) == 4, (
        f"entries={len(d)}, entry fields={sorted(sample)}, found={have}, "
        f"BRK-B ticker spelling={[t for t in by_ticker if t.startswith('BRK')]}, "
        f"AAPL cik_str type={type(by_ticker['AAPL'][1]['cik_str']).__name__}, "
        f"saved={len(first)} entries"
    )


# ---------------------------------------------------------------- 7. yfinance
def check_yfinance():
    import yfinance as yf

    parts = []
    ok = True
    for sym in ("AAPL", "005930.KS"):
        df = yf.Ticker(sym).history(period="max", auto_adjust=False, actions=True)
        if df.empty:
            ok = False
            parts.append(f"{sym}: empty")
            continue
        splits = df["Stock Splits"] if "Stock Splits" in df else None
        n_split = int((splits != 0).sum()) if splits is not None else None
        parts.append(
            f"{sym}: rows={len(df)}, first={df.index[0].date()}, last={df.index[-1].date()}, "
            f"cols={list(df.columns)}, tz={df.index.tz}, splits={n_split}"
        )
        if df.index[0].year >= 2014:
            parts.append(f"{sym}: nothing before 2014")
    return ok, " | ".join(parts)


# ---------------------------------------------------------------- 8. pykrx
def check_pykrx():
    from pykrx import stock

    df = stock.get_market_fundamental("20240102", "20240131", "005930")
    if df is None or df.empty:
        return False, "returned empty DataFrame"
    return True, f"rows={len(df)}, cols={list(df.columns)}"


def main() -> None:
    if not KEY or not EMAIL:
        print("DART_API_KEY or SEC_CONTACT_EMAIL is not set in .env")
    FIX.mkdir(parents=True, exist_ok=True)
    report(1, "DART fnlttSinglAcntAll 2023 x4 (Samsung CFS)", check_dart_statements)
    report(2, "DART start year (2014/2015/2016)", check_dart_start_year)
    report(3, "DART stockTotqySttus", check_stock_total)
    report(4, "DART corpCode.xml", check_corpcode)
    report(5, "EDGAR companyfacts AAPL", check_edgar_facts)
    report(6, "EDGAR company_tickers.json", check_edgar_tickers)
    report(7, "yfinance AAPL / 005930.KS", check_yfinance)
    report(8, "pykrx get_market_fundamental", check_pykrx)
    print(f"(DART calls made: {dart_calls})")


if __name__ == "__main__":
    main()
