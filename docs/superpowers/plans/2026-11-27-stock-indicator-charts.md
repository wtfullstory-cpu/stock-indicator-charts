# 주식 지표 과거 추이 차트 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 한국·미국 종목의 PER·PBR·EPS 등 지표의 과거 추이를 겹쳐 볼 수 있는, 본인 컴퓨터에서 실행하는 웹사이트를 만든다.

**Architecture:** Python FastAPI 서버가 재무제표·주가·주식 수 원본을 교체 가능한 제공자에서 받아 SQLite에 저장하고, 요청 시 순수 함수로 지표를 계산해 JSON으로 준다. React 화면은 ECharts로 그래프 창 여러 개를 그리고, 100 기준 변화율 환산은 화면에서 한다.

**Tech Stack:** Python 3.12, uv, FastAPI, httpx, sqlite3(표준 라이브러리), yfinance, pykrx(검증용), pytest / Node 20+, Vite, React 18, TypeScript, ECharts 5, Vitest

**Spec:** `docs/superpowers/specs/2026-11-27-stock-indicator-charts-design.md`

## Global Constraints

- 개인용, localhost 전용. 로그인·호스팅·배포 없음.
- 무료 데이터만 사용: OpenDART, SEC EDGAR, yfinance, pykrx.
- 지표는 한국거래소 제공 값을 쓰지 않고 재무제표·주가·주식 수에서 직접 계산한다.
- 흐름 항목(매출·영업이익·순이익)은 최근 4개 분기 합(TTM). 4개 분기가 연속으로 없으면 값은 `None`.
- 분기 실적은 결산일이 아니라 공시 제출일(`filed`)부터 반영한다.
- 주가는 분할만 반영하고 배당은 반영하지 않는다.
- 주식 수는 모든 종류(보통주+우선주)를 합한 발행주식 수. 자기주식은 빼지 않는다. 기본 EPS(희석 미반영).
- 순이익·자본은 지배주주 기준. 한국은 연결재무제표(CFS), 없으면 별도(OFS).
- 적자 구간(TTM 순이익 ≤ 0)의 PER은 `None`.
- 통화 환산 없음. KR은 KRW, US는 USD.
- 계산 코드(`app/calc/`)는 네트워크·DB를 import하지 않는다.
- SEC 요청에는 `User-Agent: stock-indicator-charts <SEC_CONTACT_EMAIL>` 헤더, 초당 10회 이하.
- `.env`는 git에 올리지 않는다. 키와 이메일 값을 로그·응답·문서에 출력하지 않는다.
- 화면 문구는 한국어.
- 대상 제외: 우선주 종목, 20-F 제출 기업, ETF, 상장폐지 종목.

### 설계서와 달라진 구현 방식 (의미는 같음)

- 설계서의 "주식 수 변동 사건 이력" 요청은 **일별 주가의 원주가(`close_raw`)와 분할 반영 주가(`close_adj`) 한 쌍**으로 받는다. 환산 배수는 `close_raw / close_adj`다. 사건 목록을 따로 다루지 않는다.
- PER·PBR·PSR은 `시가총액(일) ÷ TTM 순이익(또는 자본, 매출)`으로 계산한다. 주식 수가 같으면 `주가 ÷ EPS`와 같은 값이다.
- 서버는 모든 지표를 그 종목의 거래일 격자에 맞춰 앞값 채움으로 돌려준다. 분기 지표는 값이 공시일에만 바뀌므로 자연히 계단 모양이 된다.

## Review Focus

1. **결산월이 12월이 아닌 기업**(애플은 9월 결산): 분기가 달력 순서대로 정렬되고 TTM이 맞아야 한다. → Task 2
2. **분기가 중간에 빠진 기업**: 빠진 분기를 건너뛴 4개를 더하면 안 되고 `None`이어야 한다. → Task 3
3. **상장한 지 1년이 안 된 기업**(분기 4개 미만): 오류 없이 주가만 그려지고 나머지 지표는 사용 불가로 표시된다. → Task 3, Task 9
4. **데이터 출처 장애 또는 DART 키 미설정**: 저장된 데이터로 그리고 화면에 실패 사실과 마지막 갱신 시각을 보여준다. 키가 없으면 무엇을 해야 하는지 알려준다. → Task 8, Task 9
5. **선택한 기간의 첫 값이 없거나 0 이하인 지표**(적자 기업의 EPS, 기간 시작이 상장 전): 처음 양수인 지점이 100이 되고, 양수가 없으면 변화율에서 빠지고 안내가 뜬다. → Task 10, Task 11

---

## File Structure

```
.gitignore  .env.example  README.md  dev.sh
backend/
  pyproject.toml
  app/
    config.py            설정(.env) 읽기
    models.py            공용 데이터 형태
    calc/quarters.py     공시 단위 → 3개월 단위 분기 (4분기 역산)
    calc/indicators.py   지표 계산 (순수 함수)
    providers/base.py    제공자 인터페이스(Protocol)
    providers/edgar.py   미국 재무제표·주식 수·종목 목록
    providers/dart.py    한국 재무제표·주식 수·종목 목록
    providers/prices.py  주가 (yfinance)
    store.py             SQLite 저장소
    service.py           불러오기·갱신·계산 조립
    api.py               FastAPI 라우트
    main.py              앱 생성
  tests/                 위 파일별 test_*.py, fixtures/
  scripts/smoke_data.py  실제 출처 호출 확인
frontend/
  src/
    api.ts               서버 호출
    rebase.ts            100 기준 환산
    format.ts            숫자 표기
    chartOption.ts       ECharts 옵션 생성
    panels.ts            창 목록 상태와 localStorage
    components/SearchBox.tsx  ChartPanel.tsx
    App.tsx
docs/data-notes.md       출처 확인 결과 기록
```

---

### Task 1: 프로젝트 뼈대와 데이터 출처 확인

실제 출처가 계획대로 동작하는지 먼저 확인한다. 이후 Task의 가정이 여기서 검증된다.

**사용자 준비 필요:** `.env`에 `DART_API_KEY`(opendart.fss.or.kr에서 무료 발급)와 `SEC_CONTACT_EMAIL`을 사용자가 직접 넣는다. 값이 없으면 이 Task의 Step 4에서 멈추고 사용자에게 요청한다.

**Files:**
- Create: `.gitignore`, `.env.example`, `backend/pyproject.toml`, `backend/app/__init__.py`, `backend/app/config.py`, `backend/scripts/smoke_data.py`, `docs/data-notes.md`
- Test: `backend/tests/test_config.py`

**Interfaces:**
- Produces: `app.config.Settings(dart_api_key: str | None, sec_contact_email: str | None, db_path: Path)`, `app.config.get_settings() -> Settings`. `.env`는 저장소 최상위에서 읽는다. `db_path` 기본값은 `<저장소 최상위>/data/stocks.db`.

- [ ] **Step 1:** `git init`. `.gitignore`에 `.env`, `data/`, `node_modules/`, `.venv/`, `__pycache__/`, `dist/`. `.env.example`에 `DART_API_KEY=`, `SEC_CONTACT_EMAIL=` 두 줄(값 없이). `uv`와 `node --version`(20 이상) 확인. `uv init`으로 `backend/` 구성, 의존성 `fastapi uvicorn httpx python-dotenv yfinance pykrx`, 개발 의존성 `pytest`.
- [ ] **Step 2: 실패하는 테스트 작성** — `test_config.py`

```python
def test_missing_values_are_none(tmp_path, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    monkeypatch.delenv("SEC_CONTACT_EMAIL", raising=False)
    s = load_settings(env_file=tmp_path / ".env")   # 파일 없음
    assert s.dart_api_key is None and s.sec_contact_email is None

def test_reads_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    (tmp_path / ".env").write_text("DART_API_KEY=abc\n")
    assert load_settings(env_file=tmp_path / ".env").dart_api_key == "abc"

def test_blank_value_is_none(tmp_path, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    (tmp_path / ".env").write_text("DART_API_KEY=\n")
    assert load_settings(env_file=tmp_path / ".env").dart_api_key is None
```

- [ ] **Step 3:** `load_settings(env_file: Path) -> Settings`와 `get_settings()` 구현. `cd backend && uv run pytest tests/test_config.py -v` → PASS.
- [ ] **Step 4:** `scripts/smoke_data.py` 작성 후 실행(`uv run python scripts/smoke_data.py`). 삼성전자(005930, corp_code 00126380)와 애플(AAPL, CIK 0000320193)에 대해 아래를 호출하고 각 항목을 OK/FAIL과 함께 출력한다. 키·이메일 값은 출력하지 않는다.
  1. DART `fnlttSinglAcntAll.json` (`bsns_year=2023`, `reprt_code` 11013·11012·11014·11011, `fs_div=CFS`): 응답에 `account_id`가 `ifrs-full_Revenue`, `dart_OperatingIncomeLoss`, `ifrs-full_ProfitLossAttributableToOwnersOfParent`, `ifrs-full_EquityAttributableToOwnersOfParent`, `ifrs-full_Equity`, `ifrs-full_Liabilities`인 행이 있는지. 분기 보고서 손익 항목의 `thstrm_amount`가 3개월 값인지(`thstrm_add_amount`가 누적인지). `rcept_no` 앞 8자리가 제출일인지.
  2. DART 같은 API를 `bsns_year=2015`와 `2014`로 호출해 제공 시작 연도 확인.
  3. DART `stockTotqySttus.json`: 합계 행의 발행주식 총수(`istc_totqy`)가 보통주+우선주 합인지.
  4. DART `corpCode.xml`(zip) 내려받기와 `stock_code`가 있는 회사 수.
  5. EDGAR `https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json`: `us-gaap`의 `RevenueFromContractWithCustomerExcludingAssessedTax`, `OperatingIncomeLoss`, `NetIncomeLoss`, `StockholdersEquity`, `Liabilities`와 `dei:EntityCommonStockSharesOutstanding` 존재 여부, 각 fact의 `start`/`end`/`filed`/`form` 필드.
  6. EDGAR `https://www.sec.gov/files/company_tickers.json`.
  7. yfinance `AAPL`, `005930.KS` 일별 `Close`(분할 반영)와 `splits` 이력. 2014년 이전 날짜의 값도 오는지.
  8. pykrx `get_market_fundamental("20240102", "20240131", "005930")` 동작 여부(검증용).
- [ ] **Step 5:** 결과를 `docs/data-notes.md`에 기록한다: 항목별 성공 여부, DART 제공 시작 연도, 계획의 가정과 다른 점. **가정과 다른 점이 Task 5~7의 인터페이스를 바꿔야 할 정도면 여기서 멈추고 사용자에게 보고한다.**
- [ ] **Step 6:** Commit `chore: scaffold backend and verify data sources`

---

### Task 2: 데이터 형태와 분기 정규화

**Files:**
- Create: `backend/app/models.py`, `backend/app/calc/__init__.py`, `backend/app/calc/quarters.py`
- Test: `backend/tests/test_quarters.py`

**Interfaces:**
- Produces (`models.py`, 모두 `@dataclass(frozen=True)`):

```python
Market = Literal["KR", "US"]

class Security:      market: Market; code: str; name: str; currency: str; provider_id: str
    # code: KR 6자리 종목코드 / US 티커(대문자). provider_id: DART corp_code / SEC CIK(10자리)
class RawPeriod:     fiscal_year: int; kind: Literal["Q1","Q2","Q3","FY"]; period_end: date; filed: date
                     revenue: float|None; operating_income: float|None; net_income: float|None
                     equity: float|None; total_equity: float|None; total_liabilities: float|None
    # 흐름 항목: Q1~Q3는 그 3개월 값, FY는 12개월 값. 잔액 항목: period_end 시점.
    # net_income·equity는 지배주주 기준.
class Quarter:       period_end: date; filed: date; (RawPeriod와 같은 6개 값 필드, 흐름은 모두 3개월 값)
class PriceBar:      day: date; close_adj: float; close_raw: float
class ShareCount:    day: date; shares: float      # 그 날짜 기준 실제 발행주식 총수(환산 전)
```

- Produces (`quarters.py`): `to_quarters(raw: list[RawPeriod]) -> list[Quarter]` — `period_end` 오름차순.

규칙: Q1~Q3는 그대로 옮긴다. FY는 같은 `fiscal_year`의 Q1·Q2·Q3가 모두 있을 때만 4분기로 바꾼다(흐름 항목 = FY − 세 분기 합, 한 분기라도 그 항목이 `None`이면 `None`; 잔액·`period_end`·`filed`는 FY 것). 세 분기 중 하나라도 없으면 그 FY는 버린다. 같은 `(fiscal_year, kind)`가 중복되면 `filed`가 가장 이른 것을 쓴다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def rp(fy, kind, end, filed, rev, ni, eq=200.0):
    return RawPeriod(fy, kind, end, filed, rev, rev / 10, ni, eq, eq + 20, 100.0)

def test_q4_is_fy_minus_three_quarters():
    raw = [rp(2023,"Q1",date(2023,3,31),date(2023,5,15),100,10),
           rp(2023,"Q2",date(2023,6,30),date(2023,8,14),110,11),
           rp(2023,"Q3",date(2023,9,30),date(2023,11,14),120,12),
           rp(2023,"FY",date(2023,12,31),date(2024,3,12),460,46, eq=250.0)]
    q = to_quarters(raw)
    assert len(q) == 4
    assert (q[3].revenue, q[3].net_income) == (130, 13)
    assert (q[3].period_end, q[3].filed, q[3].equity) == (date(2023,12,31), date(2024,3,12), 250.0)

def test_fy_dropped_when_a_quarter_is_missing():      # Q2 없음
    ...  # Q1, Q3, FY 입력 → 결과는 Q1, Q3 두 개

def test_q4_field_none_when_any_quarter_field_none():  # Q2 revenue None
    ...  # q[3].revenue is None, q[3].net_income == 13

def test_non_december_fiscal_year_sorted_by_period_end():   # Review Focus 1
    # fiscal_year=2023: Q1 2022-12-31, Q2 2023-04-01, Q3 2023-07-01, FY 2023-09-30
    ...  # period_end 오름차순 4개, 마지막이 2023-09-30

def test_duplicate_period_keeps_earliest_filed(): ...
def test_empty_input_returns_empty(): assert to_quarters([]) == []
```

- [ ] **Step 2:** `uv run pytest tests/test_quarters.py -v` → FAIL (import 오류)
- [ ] **Step 3:** `models.py`와 `to_quarters` 구현
- [ ] **Step 4:** 같은 명령 → PASS
- [ ] **Step 5:** Commit `feat: data models and quarter normalization`

---

### Task 3: 지표 계산

**Files:**
- Create: `backend/app/calc/indicators.py`
- Test: `backend/tests/test_indicators.py`

**Interfaces:**
- Consumes: `Quarter`, `PriceBar`, `ShareCount`
- Produces:

```python
class IndicatorMeta: id: str; label: str; unit: Literal["price","ratio","percent","amount","per_share"]
INDICATORS: list[IndicatorMeta]   # 아래 표 순서
def compute(ids: list[str], quarters: list[Quarter], prices: list[PriceBar],
            shares: list[ShareCount], start: date | None = None
            ) -> tuple[list[date], dict[str, list[float | None]]]
def available(quarters: list[Quarter], prices: list[PriceBar], shares: list[ShareCount]) -> set[str]
```

| id | label | unit | 값 |
|---|---|---|---|
| `price` | 주가 | price | `close_adj` |
| `per` | PER | ratio | 시가총액 ÷ TTM 순이익, 순이익 ≤ 0이면 `None` |
| `pbr` | PBR | ratio | 시가총액 ÷ 자본, 자본 ≤ 0이면 `None` |
| `psr` | PSR | ratio | 시가총액 ÷ TTM 매출 |
| `eps` | EPS | per_share | TTM 순이익 ÷ 환산 주식 수 |
| `bps` | BPS | per_share | 자본 ÷ 환산 주식 수 |
| `roe` | ROE | percent | TTM 순이익 ÷ 자본 × 100 |
| `revenue` | 매출액 | amount | TTM 매출 |
| `operating_income` | 영업이익 | amount | TTM 영업이익 |
| `net_income` | 순이익 | amount | TTM 순이익 |
| `op_margin` | 영업이익률 | percent | TTM 영업이익 ÷ TTM 매출 × 100 |
| `debt_ratio` | 부채비율 | percent | 부채총계 ÷ 자본총계 × 100 |

계산 규칙:
- 날짜 격자는 `prices`의 `day`(오름차순), `start` 이후만. 모든 지표 값 목록의 길이는 격자와 같다.
- 날짜 `d`에 적용되는 분기는 `filed <= d`인 것 중 `period_end`가 가장 늦은 분기다.
- TTM은 그 분기와 직전 3개 분기의 합이다. 네 분기가 연속이어야 한다(인접 분기의 `period_end` 간격이 75~105일). 아니면 `None`.
- 환산 배수 `factor(d) = close_raw / close_adj` (`d` 이하에서 가장 가까운 주가 봉).
- 환산 주식 수 `adj_shares(d)` = `day <= d`인 가장 늦은 `ShareCount`의 `shares × factor(그 ShareCount.day)`.
- 시가총액 `d` = `close_adj(d) × adj_shares(d)`.
- EPS·BPS의 주식 수는 `adj_shares(d)`를 쓴다.
- 분모가 0이거나 필요한 값이 `None`이면 결과는 `None`. 예외를 던지지 않는다.
- `available`은 격자 전체에서 값이 하나라도 `None`이 아닌 지표 id의 집합이다.
- 모르는 id가 들어오면 `ValueError`.

- [ ] **Step 1: 실패하는 테스트 작성** — 공용 fixture: 분기 5개(순이익 10·11·12·13·14, 매출은 순이익×10, 영업이익은 순이익×2, 자본 200, 자본총계 220, 부채 110), `period_end`는 2023-03-31부터 분기 말, `filed`는 각 `period_end` + 45일. 주가는 2023-01-02부터 2024-06-28까지 평일 매일 `close_adj = close_raw = 50`. 주식 수는 `ShareCount(2023-01-01, 10)`.

```python
def test_grid_matches_price_days_and_lengths():
    dates, s = compute(["price","per"], Q, P, S)
    assert dates == [p.day for p in P] and len(s["per"]) == len(dates)

def test_none_until_four_quarters_filed():
    # 4번째 분기 filed = 2024-02-14
    assert value("per", date(2024,2,13)) is None
    assert value("per", date(2024,2,14)) == pytest.approx(500/46)

def test_point_in_time_uses_filing_date():
    # 5번째 분기 period_end 2024-03-31, filed 2024-05-15
    assert value("net_income", date(2024,5,14)) == 46
    assert value("net_income", date(2024,5,15)) == 50

def test_all_indicator_values():
    d = date(2024,3,1)
    assert value("pbr", d) == 2.5 and value("psr", d) == pytest.approx(500/460)
    assert value("eps", d) == 4.6 and value("bps", d) == 20
    assert value("roe", d) == 23.0 and value("op_margin", d) == 20.0
    assert value("debt_ratio", d) == 50.0 and value("revenue", d) == 460

def test_split_keeps_per_share_series_continuous():
    # 2024-03-01부터 2:1 분할: 이전 close_raw=100/close_adj=50, 이후 50/50
    # 주식 수: (2023-01-01, 10), (2024-03-31, 20)
    for d in (date(2024,2,29), date(2024,3,1), date(2024,4,1)):
        assert value("eps", d) == pytest.approx(2.3)
        assert value("per", d) == pytest.approx(1000/46)

def test_loss_gives_none_per_and_negative_eps():      # TTM 순이익 -8
    assert value("per", d) is None and value("eps", d) == -0.8

def test_missing_middle_quarter_gives_none_ttm():     # Review Focus 2: 3번째 분기 제거
    assert value("net_income", date(2024,6,3)) is None
    assert value("pbr", date(2024,6,3)) == 2.5        # 잔액 지표는 계속 나옴

def test_fewer_than_four_quarters():                   # Review Focus 3: 분기 2개
    assert available(Q[:2], P, S) == {"price","pbr","bps","debt_ratio"}

def test_no_quarters_no_shares(): assert available([], P, []) == {"price"}
def test_empty_prices(): assert compute(["price"], Q, [], S) == ([], {"price": []})
def test_start_filters_grid(): ...   # start=2024-01-01 → dates[0] == date(2024,1,1)
def test_unknown_id_raises(): ...    # pytest.raises(ValueError)
def test_field_none_gives_none(): ...  # 영업이익 None인 분기 → op_margin None, per는 값 있음
```

- [ ] **Step 2:** `uv run pytest tests/test_indicators.py -v` → FAIL
- [ ] **Step 3:** 구현. 격자를 한 번 훑으며 "현재 적용 분기"와 "현재 주식 수" 포인터를 전진시키는 방식으로 날짜당 상수 시간에 처리한다.
- [ ] **Step 4:** PASS 확인. 10년치(2,500일) × 12개 지표 계산이 0.2초 안에 끝나는지 테스트 하나 추가.
- [ ] **Step 5:** Commit `feat: indicator calculation`

---

### Task 4: 저장소

**Files:**
- Create: `backend/app/store.py`
- Test: `backend/tests/test_store.py`

**Interfaces:**
- Consumes: `models.py`
- Produces:

```python
class FetchState: fetched_at: datetime | None; error: str | None   # fetched_at: 마지막 성공 시각(UTC)
class Store:
    def __init__(self, path: Path | str)          # ":memory:" 허용, 테이블 자동 생성, 상위 폴더 자동 생성
    def replace_securities(self, market: Market, items: list[Security]) -> None
    def securities_count(self, market: Market) -> int
    def search(self, q: str, limit: int = 20) -> list[Security]
    def get_security(self, market: Market, code: str) -> Security | None
    def save_raw_periods(self, sec: Security, items: list[RawPeriod]) -> None   # (fiscal_year, kind) upsert
    def load_raw_periods(self, sec: Security) -> list[RawPeriod]
    def save_prices(self, sec: Security, items: list[PriceBar], replace: bool) -> None
    def load_prices(self, sec: Security) -> list[PriceBar]                       # day 오름차순
    def save_shares(self, sec: Security, items: list[ShareCount]) -> None        # day upsert
    def load_shares(self, sec: Security) -> list[ShareCount]
    def set_fetch_ok(self, sec: Security, at: datetime) -> None                  # error를 지움
    def set_fetch_error(self, sec: Security, message: str) -> None               # fetched_at은 유지
    def fetch_state(self, sec: Security) -> FetchState
```

`search` 규칙: 앞뒤 공백 제거 후 빈 문자열이면 `[]`. 대소문자 무시. 순위는 code 완전 일치 → code 접두 일치 → name 접두 일치 → name 부분 일치, 같은 순위 안에서는 name 순. `%`와 `_`는 글자 그대로 취급한다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_roundtrip_periods_prices_shares(): ...       # 저장한 것과 load 결과가 같음, None 필드 보존
def test_raw_period_upsert_replaces_same_key(): ...
def test_save_prices_replace_true_discards_old(): ...
def test_search_ranking():
    # 삼성전자(005930), 삼성전기(009150), 호텔신라(008770), AAPL(Apple Inc.), AAP(Advance Auto Parts)
    assert [s.code for s in st.search("삼성")] == ["009150", "005930"]   # name 순
    assert [s.code for s in st.search("aap")] == ["AAP", "AAPL"]
    assert [s.code for s in st.search("005930")] == ["005930"]
    assert [s.code for s in st.search("신라")] == ["008770"]
def test_search_blank_and_wildcards():
    assert st.search("  ") == [] and st.search("%") == [] and st.search("'; --") == []
def test_fetch_error_keeps_last_success_time(): ...
def test_creates_parent_directory(tmp_path): Store(tmp_path / "a" / "b.db")
```

- [ ] **Step 2:** FAIL 확인 → **Step 3:** 구현(매개변수 바인딩만 사용, 연결은 `check_same_thread=False`와 잠금 하나) → **Step 4:** PASS
- [ ] **Step 5:** Commit `feat: sqlite store`

---

### Task 5: 미국 제공자 (EDGAR)

**Files:**
- Create: `backend/app/providers/__init__.py`, `backend/app/providers/base.py`, `backend/app/providers/edgar.py`, `backend/tests/fixtures/edgar_aapl_companyfacts.json`, `backend/tests/fixtures/edgar_company_tickers.json`
- Test: `backend/tests/test_edgar.py`

**Interfaces:**
- Produces (`base.py`):

```python
class ProviderError(Exception): ...          # 메시지는 사용자에게 보여줄 한국어 문장
class FundamentalsProvider(Protocol):
    def list_securities(self) -> list[Security]
    def raw_periods(self, sec: Security, since_year: int | None = None) -> list[RawPeriod]
    def share_counts(self, sec: Security, since_year: int | None = None) -> list[ShareCount]
    # since_year: 그 회계연도부터만 받는다. EDGAR는 한 번에 전체를 받으므로 이 인자를 무시한다.
class PriceProvider(Protocol):
    def prices(self, sec: Security, since: date | None) -> list[PriceBar]
```

- Produces (`edgar.py`): `EdgarProvider(contact_email: str | None, client: httpx.Client | None = None)` — `FundamentalsProvider` 구현.

규칙:
- `contact_email`이 `None`이면 모든 메서드가 `ProviderError(".env에 SEC_CONTACT_EMAIL을 설정해 주세요.")`.
- HTTP 오류·타임아웃(10초)은 `ProviderError("SEC EDGAR에서 데이터를 받지 못했습니다.")`.
- `list_securities`: `company_tickers.json`의 각 항목을 `Security("US", ticker, title, "USD", CIK 10자리 0채움)`으로.
- `raw_periods`: companyfacts의 `us-gaap`, 단위 `USD`. 개념 우선순위는 아래와 같다. 앞 개념에 해당 기간 값이 없으면 다음 개념을 본다.
  - revenue: `RevenueFromContractWithCustomerExcludingAssessedTax` → `Revenues` → `SalesRevenueNet`
  - operating_income: `OperatingIncomeLoss`
  - net_income: `NetIncomeLoss`
  - equity: `StockholdersEquity`
  - total_equity: `StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest` → `StockholdersEquity`
  - total_liabilities: `Liabilities` → (`LiabilitiesAndStockholdersEquity` − total_equity)
- 흐름 fact는 기간 길이로 분류한다: 80~100일은 분기, 350~380일은 FY. 그 밖(누적 6·9개월)은 버린다.
- 같은 `(개념, start, end)`에 fact가 여러 개면 `filed`가 가장 이른 것을 쓴다(최초 발표 값).
- `form`이 `10-Q`, `10-K`(및 `/A`)인 fact만 쓴다. 해당 fact가 하나도 없으면 빈 목록을 돌려준다(20-F 기업).
- 기간의 `fiscal_year`와 `kind`는 FY 기간의 `end`를 기준으로 정한다: FY 기간 안에서 끝나는 분기를 `end` 순으로 Q1·Q2·Q3로 붙인다. `RawPeriod.filed`는 그 기간 `net_income` fact의 `filed`.
- `share_counts`: `dei:EntityCommonStockSharesOutstanding`(단위 `shares`)의 각 fact를 `ShareCount(end, val)`로. 같은 `end`는 `filed`가 가장 이른 것. 이 개념이 없으면 `us-gaap:WeightedAverageNumberOfSharesOutstandingBasic`의 분기 fact를 `ShareCount(end, val)`로 쓴다.
- 요청 사이 간격을 0.11초 이상 둔다.

- [ ] **Step 1:** Task 1에서 받은 실제 응답을 fixture로 저장한다. companyfacts는 위 개념들만 남기고 줄인다(파일 300KB 이하).
- [ ] **Step 2: 실패하는 테스트 작성** (`httpx.MockTransport`로 fixture 응답)

```python
def test_list_securities_pads_cik(): ...       # AAPL → provider_id "0000320193"
def test_aapl_fy2023_periods():
    by = {(p.fiscal_year, p.kind): p for p in prov.raw_periods(AAPL)}
    fy = by[(2023, "FY")]
    assert fy.period_end == date(2023, 9, 30)
    assert fy.revenue == 383_285_000_000 and fy.net_income == 96_995_000_000
    assert by[(2023, "Q1")].period_end == date(2022, 12, 31)       # 9월 결산
    assert by[(2023, "Q1")].revenue == 117_154_000_000
def test_uses_earliest_filed_value(): ...      # 같은 기간에 filed가 다른 fact 2개인 합성 응답
def test_cumulative_periods_ignored(): ...     # 6개월 fact만 있는 합성 응답 → 그 분기 없음
def test_share_counts_from_dei(): ...          # 2023-10-20 기준 15_552_752_000
def test_no_10q_10k_returns_empty(): ...
def test_user_agent_header_sent(): ...         # 요청 헤더에 contact_email 포함
def test_missing_email_raises_provider_error(): ...
def test_http_500_raises_provider_error(): ...
```

- [ ] **Step 3:** FAIL 확인 → **Step 4:** 구현 → **Step 5:** PASS (테스트의 실제 수치는 fixture에서 확인해 맞춘다. 위 수치와 fixture가 다르면 fixture가 옳다.)
- [ ] **Step 6:** Commit `feat: SEC EDGAR provider`

---

### Task 6: 한국 제공자 (DART)

**Files:**
- Create: `backend/app/providers/dart.py`, `backend/tests/fixtures/dart_*.json`(Task 1의 삼성전자 2023년 응답 4개와 주식총수 응답, 고유번호 XML 일부)
- Test: `backend/tests/test_dart.py`

**Interfaces:**
- Consumes: `base.py`
- Produces: `DartProvider(api_key: str | None, first_year: int, client: httpx.Client | None = None)` — `FundamentalsProvider` 구현. `first_year`는 Task 1에서 확인한 제공 시작 연도(`docs/data-notes.md`), 서비스가 넘겨준다.

규칙:
- `api_key`가 `None`이면 `ProviderError(".env에 DART_API_KEY를 설정해 주세요. opendart.fss.or.kr에서 무료로 발급받을 수 있습니다.")`.
- DART 응답의 `status`가 `000`이 아니면: `013`(자료 없음)은 빈 결과로 처리하고, `020`(한도 초과)은 `ProviderError("OpenDART 일일 요청 한도를 넘었습니다. 내일 다시 시도해 주세요.")`, 그 밖은 `ProviderError("OpenDART에서 데이터를 받지 못했습니다.")`.
- `list_securities`: `corpCode.xml` zip에서 `stock_code`가 비어 있지 않은 회사만 `Security("KR", stock_code, corp_name, "KRW", corp_code)`.
- `raw_periods`: `first_year`부터 올해까지 연도 × 보고서 4종(`11013`→Q1, `11012`→Q2, `11014`→Q3, `11011`→FY)을 `fnlttSinglAcntAll.json`으로 호출. `fs_div=CFS`가 자료 없음이면 그 보고서만 `OFS`로 다시 호출.
- 항목은 `account_id`로 찾는다: revenue `ifrs-full_Revenue`, operating_income `dart_OperatingIncomeLoss`, net_income `ifrs-full_ProfitLossAttributableToOwnersOfParent`(없으면 `ifrs-full_ProfitLoss`), equity `ifrs-full_EquityAttributableToOwnersOfParent`(없으면 `ifrs-full_Equity`), total_equity `ifrs-full_Equity`, total_liabilities `ifrs-full_Liabilities`. 값은 `thstrm_amount`. 쉼표 제거, 빈 문자열과 `-`는 `None`.
- 같은 `account_id`가 여러 재무제표(`sj_div`)에 있으면 손익 항목은 `IS`를 `CIS`보다 우선한다.
- `period_end`는 응답의 당기 기간 끝 날짜, `filed`는 `rcept_no` 앞 8자리.
- `share_counts`: 같은 연도 × 보고서에 대해 `stockTotqySttus.json`의 합계 행 `istc_totqy`를 `ShareCount(그 보고서 period_end, 값)`.
- 이미 받은 과거 보고서를 다시 받지 않도록 `raw_periods(sec, since_year: int | None = None)` 선택 인자를 둔다(`share_counts`도 같음). `since_year`가 있으면 그 연도부터만 호출한다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_list_securities_only_listed(): ...
def test_samsung_2023_periods():
    by = {(p.fiscal_year, p.kind): p for p in prov.raw_periods(SAMSUNG, since_year=2023)}
    assert set(k for _, k in by) == {"Q1", "Q2", "Q3", "FY"}
    assert by[(2023, "FY")].period_end == date(2023, 12, 31)
    assert by[(2023, "FY")].revenue == 258_935_494_000_000
    assert by[(2023, "FY")].net_income == 14_473_401_000_000     # 지배주주
    assert by[(2023, "Q1")].filed == date(2023, 5, 15)
def test_quarter_uses_three_month_amount(): ...   # Q2 revenue가 누적이 아닌 3개월 값
def test_falls_back_to_ofs_when_cfs_missing(): ...
def test_share_counts_include_preferred(): ...    # 2023 FY → 6_792_669_250
def test_amount_parsing(): ...                    # "1,234" → 1234.0, "" → None, "-" → None
def test_missing_key_message(): ...
def test_status_020_is_limit_error(): ...
def test_status_013_is_empty_not_error(): ...
```

- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** PASS (실제 수치는 fixture 기준)
- [ ] **Step 5:** Commit `feat: OpenDART provider`

---

### Task 7: 주가 제공자

**Files:**
- Create: `backend/app/providers/prices.py`
- Test: `backend/tests/test_prices.py`

**Interfaces:**
- Produces: `YFinancePriceProvider(download=None)` — `PriceProvider` 구현. `download`는 테스트용 주입 함수로 `(symbol: str, start: date | None) -> tuple[list[tuple[date, float]], list[tuple[date, float]]]`(분할 반영 종가 목록, 분할 목록(날짜, 비율))을 돌려준다. 기본값은 yfinance를 부르는 내부 함수(`auto_adjust=False`의 `Close`와 `splits`).

규칙:
- 심볼: US는 `code` 그대로(점은 하이픈으로, `BRK.B` → `BRK-B`). KR은 `code + ".KS"`를 먼저 시도하고 결과가 비면 `".KQ"`.
- `close_adj`는 받은 종가. `close_raw(d) = close_adj(d) × (d보다 뒤에 있는 분할 비율의 곱)`. 분할 당일은 분할 후로 본다.
- `since`가 주어져도 **분할이 `since` 이후에 하나라도 있으면 전체 기간을 다시 받는다**(과거 `close_adj`가 모두 바뀌므로). 이 경우를 호출자가 알 수 있도록 `prices`는 `PriceBar` 목록만 돌려주고, 전체 재수신 여부는 `last_was_full: bool` 속성으로 노출한다.
- 값이 NaN인 날은 버린다. 예외와 빈 결과(두 접미사 모두)는 `ProviderError("주가 데이터를 받지 못했습니다.")`.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_raw_close_undoes_later_splits():
    # 종가 50이 3일, 둘째 날에 2:1 분할 → close_raw == [100, 50, 50]
def test_kr_falls_back_to_kq(): ...
def test_us_dot_ticker_uses_hyphen(): ...
def test_since_with_new_split_refetches_everything(): ...   # last_was_full is True
def test_since_without_split_is_incremental(): ...          # last_was_full is False
def test_nan_rows_dropped(): ...
def test_empty_result_raises_provider_error(): ...
```

- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** PASS
- [ ] **Step 5:** Commit `feat: yfinance price provider`

---

### Task 8: 서비스 (불러오기·갱신·계산 조립)

**Files:**
- Create: `backend/app/service.py`
- Test: `backend/tests/test_service.py`

**Interfaces:**
- Consumes: `Store`, `FundamentalsProvider`, `PriceProvider`, `to_quarters`, `compute`, `available`, `INDICATORS`
- Produces:

```python
class Status:  loaded: bool; refreshing: bool; updated_at: datetime | None; error: str | None
class SeriesResult: dates: list[date]; series: dict[str, list[float | None]]
class StockService:
    def __init__(self, store: Store, fundamentals: dict[Market, FundamentalsProvider],
                 prices: PriceProvider, now: Callable[[], datetime] = utcnow)
    def search(self, q: str) -> tuple[list[Security], str | None]      # (결과, 안내 문구)
    def ensure_loaded(self, sec: Security) -> None       # 저장된 주가가 없으면 동기 로드
    def needs_refresh(self, sec: Security) -> bool       # 마지막 성공이 24시간 이전
    def refresh(self, sec: Security) -> None             # 증분 갱신
    def status(self, sec: Security) -> Status
    def indicators(self, sec: Security) -> list[tuple[IndicatorMeta, bool]]   # (지표, 사용 가능 여부)
    def series(self, sec: Security, ids: list[str], start: date | None) -> SeriesResult
```

규칙:
- `search`: 해당 시장의 종목 목록이 저장소에 없으면 그때 `list_securities`로 받아 저장한다(시장별 독립). 한 시장이 `ProviderError`면 다른 시장 결과는 그대로 돌려주고, 안내 문구에 그 오류 메시지를 담는다.
- 로드·갱신 순서는 주가 → 재무제표 → 주식 수. 하나가 `ProviderError`로 실패하면 이미 받은 것은 저장해 두고 `set_fetch_error`를 기록한다. 예외는 밖으로 던지지 않는다. 주가까지 실패해 저장된 주가가 전혀 없을 때만 `status().loaded`가 `False`다.
- `refresh`: 주가는 마지막 저장일 다음 날부터 받는다. 제공자의 `last_was_full`이 참이면 `replace=True`로 저장한다. 한국 재무제표·주식 수는 저장된 가장 최근 `fiscal_year`부터(`since_year`) 받는다.
- 종목별 잠금으로 같은 종목의 로드·갱신이 동시에 두 번 돌지 않게 한다. 갱신 중이면 `status().refreshing`이 참이다.
- `series`와 `indicators`는 저장소만 읽는다. 네트워크를 부르지 않는다.

- [ ] **Step 1: 실패하는 테스트 작성** (가짜 제공자: 호출 횟수를 세고, 지정하면 `ProviderError`를 던짐)

```python
def test_first_load_stores_everything_and_series_matches_compute(): ...
def test_loaded_security_makes_no_provider_calls_for_series(): ...
def test_needs_refresh_after_24h(): ...                   # now 주입
def test_refresh_requests_prices_since_last_day(): ...
def test_refresh_replaces_prices_when_provider_refetched_all(): ...
def test_fundamentals_failure_keeps_prices_and_sets_error():   # Review Focus 4
    # 재무제표 제공자가 ProviderError("...DART_API_KEY...") → loaded True, error에 그 문구,
    # indicators()에서 price만 사용 가능
def test_price_failure_on_first_load_is_not_loaded(): ...      # loaded False, error 문구 있음
def test_refresh_failure_keeps_cached_series_and_updated_at(): ...
def test_search_one_market_down_returns_other_market_with_notice(): ...
def test_new_listing_only_price_available(): ...               # Review Focus 3
def test_concurrent_ensure_loaded_calls_provider_once(): ...   # 스레드 2개
```

- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** PASS
- [ ] **Step 5:** Commit `feat: stock service with caching and refresh`

---

### Task 9: HTTP API

**Files:**
- Create: `backend/app/api.py`, `backend/app/main.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `StockService`, `get_settings`
- Produces: `create_app(service: StockService | None = None) -> FastAPI`. `main.py`는 설정으로 실제 제공자와 `Store`를 만들어 `app = create_app()`을 노출한다. 서버는 `127.0.0.1:8000`에만 묶는다.

| 경로 | 응답 |
|---|---|
| `GET /api/search?q=` | `{"results":[{"market","code","name","currency"}], "notice": str\|null}` |
| `GET /api/securities/{market}/{code}` | `{"security":{...}, "indicators":[{"id","label","unit","available"}], "status":{"loaded","refreshing","updated_at","error"}}` |
| `GET /api/securities/{market}/{code}/status` | `{"loaded","refreshing","updated_at","error"}` |
| `GET /api/securities/{market}/{code}/series?ids=per,pbr&start=YYYY-MM-DD` | `{"dates":["YYYY-MM-DD"], "series":{"per":[number\|null]}}` |

규칙:
- 종목 상세(`GET /api/securities/{market}/{code}`)는 `ensure_loaded`를 동기로 부른 뒤, `needs_refresh`면 `BackgroundTasks`로 `refresh`를 예약하고 `refreshing: true`로 응답한다.
- 없는 종목은 404 `{"detail":"종목을 찾을 수 없습니다."}`. `market`이 KR·US가 아니거나 `ids`에 모르는 지표가 있거나 `start` 형식이 틀리면 422.
- `updated_at`은 ISO 8601 UTC. NaN·무한대는 `null`로 내보낸다.
- 개발용 CORS: `http://localhost:5173`만 허용.

- [ ] **Step 1: 실패하는 테스트 작성** (`TestClient`와 가짜 제공자로 만든 `StockService`)

```python
def test_search_shape(): ...
def test_detail_loads_and_lists_all_12_indicators_with_availability(): ...
def test_detail_schedules_refresh_when_stale(): ...        # refreshing True, 가짜 제공자 호출 확인
def test_series_shape_and_null_for_none(): ...
def test_unknown_security_404(): ...
def test_bad_market_bad_id_bad_date_422(): ...
def test_provider_down_returns_200_with_error_and_cached_series(): ...   # Review Focus 4
def test_new_listing_returns_price_only_available(): ...                 # Review Focus 3
```

- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** `uv run pytest -v` 전체 PASS
- [ ] **Step 5:** `uv run uvicorn app.main:app --port 8000` 실행 후 `curl 'http://127.0.0.1:8000/api/search?q=AAPL'`과 `.../api/securities/US/AAPL` 응답을 눈으로 확인.
- [ ] **Step 6:** Commit `feat: HTTP API`

---

### Task 10: 화면 기반 — 서버 호출, 100 기준 환산, 숫자 표기

**Files:**
- Create: `frontend/`(Vite `react-ts` 템플릿), `frontend/src/api.ts`, `frontend/src/rebase.ts`, `frontend/src/format.ts`
- Modify: `frontend/vite.config.ts`(`/api`를 `http://127.0.0.1:8000`으로 프록시, Vitest 설정)
- Test: `frontend/src/rebase.test.ts`, `frontend/src/format.test.ts`

**Interfaces:**
- Produces:

```ts
// api.ts — Task 9의 응답 형태 그대로의 타입
type Market = "KR" | "US";  type Unit = "price"|"ratio"|"percent"|"amount"|"per_share";
interface SecurityRef { market: Market; code: string; name: string; currency: "KRW" | "USD" }
interface IndicatorInfo { id: string; label: string; unit: Unit; available: boolean }
interface Status { loaded: boolean; refreshing: boolean; updated_at: string | null; error: string | null }
searchSecurities(q: string): Promise<{ results: SecurityRef[]; notice: string | null }>
getSecurity(market: Market, code: string): Promise<{ security: SecurityRef; indicators: IndicatorInfo[]; status: Status }>
getStatus(market: Market, code: string): Promise<Status>
getSeries(market: Market, code: string, ids: string[], start: string | null): Promise<{ dates: string[]; series: Record<string, (number | null)[]> }>

// rebase.ts
rebase(values: (number | null)[]): { values: (number | null)[]; baseIndex: number } | null

// format.ts
formatValue(v: number | null, unit: Unit, currency: "KRW" | "USD"): string
```

규칙:
- `rebase`: 기준은 처음으로 `> 0`인 값. 각 값은 `v / 기준 × 100`, `null`은 `null` 유지. 양수가 하나도 없으면 `null`을 돌려준다.
- `formatValue`: `null` → `"–"`. ratio는 소수 둘째 자리 + `배`(`"14.20배"`). percent는 소수 첫째 자리 + `%`. price·per_share는 KRW `"71,500원"`(정수), USD `"$189.84"`. amount는 KRW `"258.9조원"`/`"6,567억원"`(1조 이상은 조, 미만은 억), USD `"$383.3B"`/`"$950.0M"`. 음수는 앞에 `-`.
- 서버 응답이 2xx가 아니면 `Error`(메시지는 응답의 `detail`, 없으면 `"서버에 연결하지 못했습니다."`).

- [ ] **Step 1:** `npm create vite@latest frontend -- --template react-ts`, `npm i echarts`, `npm i -D vitest @testing-library/react jsdom`.
- [ ] **Step 2: 실패하는 테스트 작성**

```ts
test("rebases to first positive value", () => {            // Review Focus 5
  expect(rebase([null, -5, 20, 30])).toEqual({ values: [null, -25, 100, 150], baseIndex: 2 });
});
test("returns null when no positive value", () => {
  expect(rebase([null, -1, 0])).toBeNull();  expect(rebase([])).toBeNull();
});
test("formats", () => {
  expect(formatValue(14.2, "ratio", "KRW")).toBe("14.20배");
  expect(formatValue(258_935_494_000_000, "amount", "KRW")).toBe("258.9조원");
  expect(formatValue(656_700_000_000, "amount", "KRW")).toBe("6,567억원");
  expect(formatValue(383_285_000_000, "amount", "USD")).toBe("$383.3B");
  expect(formatValue(-0.8, "per_share", "USD")).toBe("-$0.80");
  expect(formatValue(71500, "price", "KRW")).toBe("71,500원");
  expect(formatValue(null, "percent", "USD")).toBe("–");
});
```

- [ ] **Step 3:** `npx vitest run` → FAIL → **Step 4:** 구현 → **Step 5:** PASS
- [ ] **Step 6:** Commit `feat: frontend scaffold, rebase and formatting`

---

### Task 11: 그래프 창

**Files:**
- Create: `frontend/src/chartOption.ts`, `frontend/src/components/ChartPanel.tsx`
- Test: `frontend/src/chartOption.test.ts`, `frontend/src/components/ChartPanel.test.tsx`

**Interfaces:**
- Consumes: Task 10의 `api.ts`, `rebase`, `formatValue`
- Produces:

```ts
// chartOption.ts
type Period = "1Y" | "3Y" | "5Y" | "10Y" | "ALL";
periodStart(period: Period, today: Date): string | null          // "YYYY-MM-DD", ALL은 null
interface ChartModel { option: echarts.EChartsOption; excluded: string[] }   // excluded: 변화율로 못 그린 지표 label
buildChart(dates: string[], series: Record<string, (number|null)[]>,
           selected: IndicatorInfo[], currency: "KRW" | "USD"): ChartModel
tooltipLines(index: number, ...같은 인자): string[]              // 예: ["PER 14.20배 (118)", "PBR 1.31배 (87)"]

// ChartPanel.tsx
interface PanelState { id: string; market: Market; code: string; name: string; period: Period; indicators: string[] }
<ChartPanel panel={PanelState} onChange={(p: PanelState) => void} onClose={() => void} />
```

동작:
- 지표 1개 선택: Y축은 실제 값, 축 눈금은 `formatValue`. 툴팁 줄은 `"PER 14.20배"`.
- 지표 2개 이상: 각 지표를 `rebase`한 값으로 그리고 Y축 이름은 `"시작 = 100"`. 툴팁 줄은 `"라벨 실제값 (변화율 정수)"`. `rebase`가 `null`인 지표는 그리지 않고 `excluded`에 넣는다.
- 창 안 구성(위에서 아래): 제목줄(종목 이름, 코드, 닫기 버튼) → 기간 버튼 5개 → 지표 체크박스 12개(`available: false`는 비활성, 마우스를 올리면 `"이 종목은 계산할 수 없는 지표입니다"`) → 그래프 → 상태줄.
- 새 창의 기본값: 기간 `5Y`, 지표 `["per"]`. PER을 쓸 수 없으면 `["price"]`.
- 열릴 때 `getSecurity` 호출. 응답 전에는 `"데이터를 받아오는 중입니다. 처음 여는 종목은 수십 초 걸릴 수 있습니다."`.
- `status.refreshing`이면 2초마다 `getStatus`를 불러 끝나면 `getSeries`를 다시 부른다. 창이 닫히면 멈춘다.
- 상태줄: `status.error`가 있으면 `"<오류 문구> · 마지막 갱신 <날짜 시각>"`(갱신 기록이 없으면 `"저장된 데이터 없음"`). `excluded`가 있으면 `"<라벨들>: 이 기간에 양수 값이 없어 변화율로 표시할 수 없습니다"`.
- 기간이나 지표를 바꾸면 `onChange`로 알리고 `getSeries`를 다시 부른다. 확대·이동은 ECharts `dataZoom`(inside)이며 서버를 다시 부르지 않는다.
- ECharts 설정: `xAxis.type: "time"`, 선 계열 `showSymbol: false`, `connectNulls: false`, 툴팁 `trigger: "axis"`.
- 지표가 하나도 선택되지 않으면 그래프 자리에 `"지표를 선택해 주세요"`.
- 호출이 실패하면(`Error`) 그래프 자리에 그 메시지와 `다시 시도` 버튼.

- [ ] **Step 1: 실패하는 테스트 작성**

```ts
test("periodStart", () => {
  expect(periodStart("5Y", new Date("2026-11-27"))).toBe("2021-11-27");
  expect(periodStart("ALL", new Date("2026-11-27"))).toBeNull();
});
test("single indicator uses actual values", ...);            // series[0].data[i][1] === 실제 값
test("two indicators are rebased and axis is named", ...);   // yAxis.name === "시작 = 100"
test("indicator without positive values is excluded", ...);  // Review Focus 5: excluded === ["EPS"]
test("tooltip lines show actual value and index", () =>
  expect(tooltipLines(1, dates, series, [PER, PBR], "KRW")).toEqual(["PER 14.20배 (118)", "PBR 1.31배 (87)"]));
test("tooltip shows dash for null", ...);                    // "PER –"
// ChartPanel.test.tsx (api 모듈 mock)
test("unavailable indicator checkbox is disabled", ...);
test("shows error with last update time", ...);              // Review Focus 4
test("defaults to price when per unavailable", ...);         // Review Focus 3
test("polls status while refreshing then refetches series", ...);   // fake timers
test("shows retry button when request fails", ...);
```

- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** `npx vitest run` PASS
- [ ] **Step 5:** Commit `feat: chart panel`

---

### Task 12: 검색, 여러 창, 상태 복원

**Files:**
- Create: `frontend/src/panels.ts`, `frontend/src/components/SearchBox.tsx`
- Modify: `frontend/src/App.tsx`, `frontend/src/index.css`
- Test: `frontend/src/panels.test.ts`, `frontend/src/components/SearchBox.test.tsx`

**Interfaces:**
- Consumes: `PanelState`, `ChartPanel`, `searchSecurities`
- Produces:

```ts
// panels.ts
loadPanels(): PanelState[]                 // localStorage 키 "panels:v1"
savePanels(panels: PanelState[]): void
newPanel(sec: SecurityRef): PanelState     // period "5Y", indicators ["per"], id는 crypto.randomUUID()
// SearchBox.tsx
<SearchBox onSelect={(sec: SecurityRef) => void} />
```

동작:
- `loadPanels`: 값이 없거나 JSON이 깨졌거나 배열이 아니거나 항목의 형태가 맞지 않으면 그 항목(또는 전체)을 버리고 가능한 것만 돌려준다. localStorage 접근이 예외를 던져도 `[]`.
- `SearchBox`: 입력 후 250ms 지나면 검색. 결과는 `"삼성전자 005930 · KR"` 형태의 목록, 클릭하거나 위아래 화살표와 Enter로 선택. 결과가 없으면 `"검색 결과가 없습니다"`. `notice`가 있으면 목록 아래에 표시. 늦게 도착한 이전 검색의 응답은 무시한다.
- `App`: 상단에 검색창. 선택하면 `newPanel`로 창을 추가한다(같은 종목도 여러 창 허용). 창은 CSS grid `repeat(auto-fill, minmax(520px, 1fr))`로 나란히 놓이고 좁으면 아래로 쌓인다. 창의 변경·닫기·추가 때마다 `savePanels`. 창이 없으면 `"종목을 검색해 그래프 창을 열어 보세요"`.

- [ ] **Step 1: 실패하는 테스트 작성**

```ts
test("save then load roundtrip", ...);
test("corrupt json returns empty", ...);               // "panels:v1" = "{oops"
test("invalid items are dropped, valid kept", ...);    // period가 "7Y"인 항목 제거
test("storage throwing returns empty", ...);
test("newPanel defaults", ...);
// SearchBox
test("debounces and shows results", ...);
test("stale response is ignored", ...);                // 먼저 보낸 요청이 나중에 도착
test("shows notice when a market is unavailable", ...);
test("enter selects highlighted result", ...);
```

- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** `npx vitest run` PASS, `npm run build` 성공
- [ ] **Step 5:** Commit `feat: search, multi-panel layout, persistence`

---

### Task 13: 실행 스크립트와 전체 검증

**Files:**
- Create: `dev.sh`, `README.md`, `backend/scripts/verify_live.py`
- Modify: `docs/data-notes.md`

- [ ] **Step 1:** `dev.sh`: 서버(`uvicorn app.main:app --host 127.0.0.1 --port 8000`)와 화면(`npm run dev`)을 함께 띄우고 Ctrl+C로 둘 다 끝낸다. `README.md`(한국어): 준비물(uv, Node 20+), `.env` 설정 방법(DART 키 발급 주소, SEC 이메일의 용도), `./dev.sh` 실행 후 `http://localhost:5173` 접속, 지표 계산 기준 요약, 알려진 한계(버크셔 해서웨이 등 주식 종류 간 가치가 다른 기업, 20-F 기업, 정정 공시).
- [ ] **Step 2:** `backend/scripts/verify_live.py` 작성 후 실행. 실제 출처에서 삼성전자(005930), 애플(AAPL), 엔비디아(NVDA)를 로드하고 아래를 PASS/FAIL로 출력한다.
  - 분할 연속성: 삼성전자 2018-05-04, 애플 2020-08-31, 엔비디아 2024-06-10의 전 거래일 대비 `eps` 변화가 1% 이내이고 `per` 변화가 15% 이내(주가 변동분).
  - 발표 전 값 미반영: 각 종목의 임의 분기에 대해 `filed` 전날의 `net_income`이 직전 TTM과 같다.
  - 최근 값 출력: 세 종목의 오늘 기준 PER·PBR·EPS를 표로 출력한다.
- [ ] **Step 3:** 출력된 삼성전자·애플의 PER·PBR·EPS를 네이버 금융, 인베스팅닷컴의 현재 값과 비교한다(내장 브라우저로 해당 종목 페이지를 열어 읽는다). 차이가 5%를 넘으면 원인을 조사해 기준 차이인지 오류인지 `docs/data-notes.md`에 기록하고, 오류면 고친다.
- [ ] **Step 4:** `./dev.sh` 실행 후 브라우저에서 직접 확인한다.
  1. "삼성전자" 검색 → 창이 열리고 PER 선이 보인다.
  2. PBR을 추가로 체크 → Y축이 "시작 = 100"으로 바뀌고 두 선이 겹쳐 보인다.
  3. 선 위에 커서 → 툴팁에 두 지표의 실제 값과 괄호 안 변화율이 보인다.
  4. 기간을 `10년`으로 → 기준점이 다시 잡힌다.
  5. "AAPL" 검색 → 두 번째 창이 옆에 나란히 열린다.
  6. 새로고침 → 두 창과 선택이 그대로 복원되고 1초 안에 그려진다.
  7. 서버를 끈 채 새로고침 → 창마다 오류 문구와 `다시 시도` 버튼이 보인다.
- [ ] **Step 5:** `cd backend && uv run pytest -v`와 `cd frontend && npx vitest run && npm run build` 전체 통과 확인.
- [ ] **Step 6:** Commit `docs: runner, README, live verification`

---

### Task 14: 미국 제공자 (Alpha Vantage) — Task 5를 대체

> 2026-11-28 변경: SEC EDGAR가 이 프로그램의 요청을 403으로 거절해(브라우저는 열림) 사용자가 미국 출처를 Alpha Vantage로 바꾸기로 승인했다. Task 5(EDGAR)는 하지 않는다.

**Files:**
- Create: `backend/app/providers/alphavantage.py`, `backend/tests/test_alphavantage.py`, `backend/tests/fixtures/av_ibm_income.json`, `av_ibm_balance.json`, `av_ibm_earnings.json`, `av_listing_sample.csv`
- Modify: `backend/app/config.py`(+test), `backend/app/main.py`, `backend/app/service.py`(+test), `backend/app/providers/base.py`(주석), `.env.example`, `README.md`, `docs/data-notes.md`

**실제 응답(공개 demo 키, IBM)에서 확인한 사실** — 원본 파일: `/private/tmp/claude-501/-Users-wtfull-Library-Application-Support-Claude-scratch-workspaces-7934803b-0652-4c60-a989-cbff19e1cbd1-0abfc36a-1193-4ab9-ac9b-0cd784506360-scratch-2026-11-27-bd4f39/e18fafd1-9672-44fd-8212-36d6ba312d7c/scratchpad/av_INCOME_STATEMENT.json`, `av_BALANCE_SHEET.json`, `av_EARNINGS.json`, `av_LISTING.csv`, `av_bad.json`(키 오류 응답 예)
- 주소: `https://www.alphavantage.co/query?function=<F>&symbol=<T>&apikey=<KEY>`. F = `INCOME_STATEMENT`, `BALANCE_SHEET`, `EARNINGS`(JSON), `LISTING_STATUS`(CSV, symbol 없음).
- `quarterlyReports`(최신순 81개, 2006-09~2026-09): 값은 문자열, 없는 값은 `"None"`. **흐름 값은 4분기 포함 모두 3개월 값**이다(2025년 네 분기 합 = 연간 67,536,000,000).
- `annualReports[].fiscalDateEnding`으로 결산월을 안다. `EARNINGS.quarterlyEarnings[]`에 `fiscalDateEnding`, `reportedDate`.
- 오류·한도 응답은 HTTP 200에 `{"Information": "..."}` 또는 `{"Note": "..."}` 또는 `{"Error Message": "..."}`. 모르는 종목은 `{}`.
- 무료 한도: 하루 25회. 종목 하나에 3회(INCOME, BALANCE, EARNINGS).

**Interfaces:**
- `Settings`에 `alphavantage_api_key: str | None`(환경변수 `ALPHAVANTAGE_API_KEY`) 추가. `sec_contact_email`은 그대로 둔다.
- `AlphaVantageProvider(api_key: str | None, client: httpx.Client | None = None, sleep=time.sleep, now=time.monotonic)` — `FundamentalsProvider` 구현 + 아래 추가 메서드.
- `latest_period_end(sec) -> date | None`: EARNINGS 1회 요청으로 가장 최근 `fiscalDateEnding`.
- `main.build_fundamentals`: `"US": AlphaVantageProvider(settings.alphavantage_api_key)`. `UnavailableFundamentals` 삭제.

**제공자 규칙:**
- 키가 없으면 모든 메서드가 `ProviderError(".env에 ALPHAVANTAGE_API_KEY를 설정해 주세요. alphavantage.co에서 무료로 발급받을 수 있습니다.")`. 요청을 보내지 않는다.
- 타임아웃 15초. HTTP 오류·연결 실패·JSON 아님 → `ProviderError("Alpha Vantage에서 데이터를 받지 못했습니다.")`.
- 응답에 `Note` 또는 `Information`이 있으면: 문구에 `rate limit`/`requests per day`/`call frequency`(대소문자 무시)가 있으면 `ProviderError("Alpha Vantage 무료 요청 한도(하루 25회)를 넘었습니다. 내일 다시 시도해 주세요.")`, 아니면 `ProviderError("Alpha Vantage 키를 확인해 주세요.")`. 한도 응답을 받은 뒤 1시간(`now` 기준) 동안은 요청 없이 같은 한도 오류를 낸다.
- `Error Message` 또는 `{}` 또는 `quarterlyReports` 없음 → 그 종목은 재무 데이터 없음: `raw_periods`·`share_counts`는 `[]`, `latest_period_end`는 `None`.
- 오류 문구·로그에 키나 요청 주소를 넣지 않는다.
- 요청 사이 간격 1.2초 이상(`sleep` 주입, 테스트에서는 실제로 자지 않는다).
- 종목별 응답 캐시: 같은 종목의 같은 function 응답을 10분간(`now` 기준) 재사용한다. `raw_periods` → `share_counts` 연속 호출과 `latest_period_end` → `raw_periods` 연속 호출이 합쳐서 3회 요청이어야 한다. 스레드 안전(락)하게.
- `list_securities`: LISTING_STATUS CSV에서 `assetType == "Stock"`이고 `status == "Active"`인 행을 `Security("US", symbol, name.strip(), "USD", symbol)`로. CSV가 아니라 JSON 오류 응답이 오면 위 규칙대로 오류.
- `raw_periods(sec, since_year=None)`(since_year 무시):
  - INCOME·BALANCE의 quarterlyReports를 `fiscalDateEnding`으로 묶는다. 한쪽에만 있는 분기는 있는 쪽 값만 채우고 나머지는 `None`.
  - INCOME 또는 BALANCE의 최신 분기 `reportedCurrency`가 `"USD"`가 아니면 `ProviderError("달러가 아닌 통화로 공시하는 종목은 아직 지원하지 않습니다.")`.
  - 대응: revenue=`totalRevenue`, operating_income=`operatingIncome`, net_income=`netIncome`, equity=total_equity=`totalShareholderEquity`, total_liabilities=`totalLiabilities`. `"None"`·빈 값·숫자 아님 → `None`.
  - 결산월 M = 가장 최근 annualReports의 `fiscalDateEnding`의 월(annualReports가 없으면 12). 날짜의 "월"은 일이 7 이하면 전달로 본다(52/53주 결산 대비).
  - 분기의 월 m에 대해 k = ((m − M) mod 12) / 3: k=0 → 그 분기는 회계연도의 마지막(4분기), k=1,2,3 → Q1,Q2,Q3. 3으로 나누어떨어지지 않으면 그 분기는 버린다. `fiscal_year` = 그 분기가 속한 회계연도의 마지막 분기 period_end의 연도(4분기는 자기 연도, Qk는 period_end에 (4−k)×3개월을 더한 날의 연도).
  - Q1~Q3는 그대로 `RawPeriod(kind="Qn")`. 한 회계연도의 네 분기가 모두 있으면 `RawPeriod(kind="FY")`를 만든다: 흐름 항목 = 네 분기 합(하나라도 `None`이면 `None`), 잔액·period_end·filed는 4분기 것. 네 분기가 다 없으면 FY를 만들지 않는다. (`to_quarters`가 FY − Q1~Q3으로 4분기를 복원한다.)
  - `filed` = EARNINGS에서 같은 `fiscalDateEnding`의 `reportedDate`. 없으면 같은 연·월(위 "월" 규칙)의 항목, 그것도 없으면 period_end + 90일.
- `share_counts(sec, since_year=None)`: BALANCE 분기의 `commonStockSharesOutstanding`이 양수인 것을 `ShareCount(period_end, 값)`로, 날짜 오름차순.

**서비스 규칙 (`service._fetch`):** 요청 한도를 아끼기 위해, 제공자에 `latest_period_end`가 있으면(`getattr`) 재무 갱신을 다음처럼 건너뛴다.
- 저장된 raw_periods가 없으면 항상 받는다.
- 저장된 가장 최근 period_end로부터 오늘(`self._now()`의 날짜)까지 105일 미만이면 재무·주식 수 요청을 하지 않는다(주가만 갱신, `set_fetch_ok`).
- 105일 이상이면 `latest_period_end(sec)`를 불러 저장된 최근 period_end보다 뒤일 때만 `raw_periods`·`share_counts`를 받는다. `None`이거나 같으면 건너뛴다.
- KR(DART) 동작은 바뀌지 않는다.

- [ ] **Step 1:** fixture 만들기: 원본 IBM 응답에서 위 대응에 쓰는 필드와 `fiscalDateEnding`·`reportedCurrency`만 남긴다(분기는 전부 유지, annualReports는 `fiscalDateEnding`만). LISTING은 헤더 + 40행 안팎(Stock/ETF, Active 혼합, IBM·AAPL 포함)으로 줄인다.
- [ ] **Step 2: 실패하는 테스트** (`httpx.MockTransport`; 요청 횟수를 센다)

```python
def test_list_securities_filters_active_stocks(): ...   # ETF 제외, Security("US","IBM","International Business Machines Corp"?,"USD","IBM") — 이름은 fixture 값 그대로
def test_ibm_2025_periods():
    by = {(p.fiscal_year, p.kind): p for p in prov.raw_periods(IBM)}
    assert by[(2025, "Q1")].period_end == date(2025, 3, 31)
    assert by[(2025, "Q1")].revenue == 14_541_000_000 and by[(2025, "Q1")].net_income == 1_055_000_000
    fy = by[(2025, "FY")]
    assert fy.period_end == date(2025, 12, 31) and fy.revenue == 67_536_000_000 and fy.net_income == 10_593_000_000
def test_to_quarters_restores_q4():      # to_quarters(raw)에서 2025-12-31 분기 revenue == 19_687_000_000
def test_filed_is_reported_date():       # 2026-09-30 분기 filed == date(2026, 10, 21)
def test_filed_fallback_plus_90_days(): ...       # EARNINGS에 그 분기 없음(합성)
def test_incomplete_year_has_no_fy(): ...         # 2026: Q1~Q3만, FY 없음
def test_september_fiscal_year(): ...             # 합성: 결산 9월 → 2022-12-31 분기가 (2023,"Q1"), 2023-09-30 포함 네 분기 → (2023,"FY")
def test_53_week_dates(): ...                     # 합성: 2023-07-01, 2023-10-01 등 → 6월·9월로 분류
def test_none_strings_become_none(): ...
def test_non_usd_raises(): ...
def test_share_counts(): ...                      # 2026-09-30 → 953_523_487, 오름차순
def test_three_requests_for_periods_then_shares(): ...
def test_latest_period_end_then_periods_three_requests(): ...
def test_rate_limit_message_and_cooldown(): ...   # Note 응답 → 한도 오류; 바로 다시 호출하면 요청 수가 늘지 않고 같은 오류; now를 1시간 뒤로 → 다시 요청
def test_information_without_limit_is_key_error(): ...  # av_bad.json 문구
def test_empty_object_means_no_fundamentals(): ...
def test_missing_key_raises_without_request(): ...
def test_http_500_raises_provider_error(): ...
def test_error_message_has_no_key(): ...          # 예외 문자열에 api_key 없음
# test_service.py
def test_metered_provider_skipped_within_105_days(): ...
def test_metered_provider_probe_no_new_quarter_skips(): ...
def test_metered_provider_probe_new_quarter_fetches(): ...
def test_metered_provider_first_load_fetches(): ...
def test_kr_provider_unaffected(): ...
# test_config.py: ALPHAVANTAGE_API_KEY 읽기, 빈 값은 None
```

- [ ] **Step 3:** 구현 → 전체 `uv run pytest` PASS(기존 162개 포함), 화면 테스트는 건드리지 않았으면 생략 가능.
- [ ] **Step 4:** 문서: `.env.example`에 `ALPHAVANTAGE_API_KEY=` 추가. README의 미국 관련 문장을 사실대로 고친다(미국 = Alpha Vantage, 무료 키 필요, 하루 25회 = 새 종목 약 8개, 받은 종목은 저장됨, 새 분기 확인에도 요청 소모, 가공 데이터라 공시 원문과 다를 수 있음, 비지배지분을 구분하지 않아 equity = total_equity, 달러 외 통화 공시 종목 미지원, SEC_CONTACT_EMAIL은 지금 쓰이지 않음). `docs/data-notes.md`에 SEC 403 경과와 위 "확인한 사실"을 기록.
- [ ] **Step 5:** Commit `feat: US fundamentals via Alpha Vantage`
