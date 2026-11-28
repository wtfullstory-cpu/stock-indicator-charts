# 기간 설정 · FCF · 지표 색 · 커서 정보 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 날짜로 기간을 고르고, FCF 지표를 추가하고, 지표마다 고정 색을 주고, 커서 정보에 색 점과 값을 보여 준다.

**Architecture:** FCF는 제공자가 영업현금흐름·CAPEX를 `RawPeriod`에 실어 보내고 기존 분기→TTM 경로를 그대로 탄다. 기간은 패널 상태(`CUSTOM` + start/end)와 서버 `end` 파라미터로 처리한다. 색·커서 정보는 `chartOption.ts`의 순수 함수에서 정한다.

**Tech Stack:** Python 3.12 / FastAPI / sqlite3 / pytest, React / TypeScript / ECharts / Vitest.

**Spec:** `docs/superpowers/specs/2026-11-28-period-fcf-colors-design.md`

## Global Constraints

- TDD: 실패하는 테스트 먼저. 작업마다 커밋.
- 명령: `export PATH="$HOME/.local/bin:$PATH"`; 서버 테스트 `cd backend && uv run pytest -q`; 화면 테스트 `cd frontend && npm test -- --run`, 빌드 `npm run build`.
- **실제 네트워크 호출 금지**(테스트는 fixture와 가짜 클라이언트만). `.env`를 읽거나 출력하지 않는다. `scripts/verify_live.py`를 실행하지 않는다.
- API 키는 오류 메시지·로그에 절대 넣지 않는다.
- 기존 테스트(서버 215, 화면 43)는 모두 통과해야 한다. 기존 공개 시그니처는 새 인자를 기본값으로만 확장한다.
- 화면 문구는 한국어. CAPEX는 양수(절댓값)로 저장. FCF = TTM 영업현금흐름 − TTM CAPEX.
- 지표 id `fcf`, 이름 `FCF`, 단위 `amount`, `INDICATORS` 맨 끝.

## Review Focus

1. 이미 저장된 DB(새 열 없음)를 열어도 죽지 않고 열이 추가된다.
2. DART 누적값: Q1이 없는 해의 Q2는 값을 만들지 않는다(None). 누적 그대로 저장하면 안 된다.
3. 현금흐름이 없는 종목이 매 요청마다 다시 받기를 반복하지 않는다(특히 미국 25회/일).
4. 시작일 > 종료일, 빈 날짜 칸에서 화면이 깨지거나 잘못된 요청을 보내지 않는다.
5. 예전에 저장된 패널(localStorage, start/end 없음)이 그대로 열린다.

---

### Task 1: FCF 데이터 경로 (모델·저장소·분기·제공자·지표)

**Files:**
- Modify: `backend/app/models.py`, `backend/app/store.py`, `backend/app/calc/quarters.py`, `backend/app/calc/indicators.py`, `backend/app/providers/dart.py`, `backend/app/providers/alphavantage.py`
- Test: `backend/tests/test_store.py`, `test_quarters.py`, `test_indicators.py`, `test_dart.py`, `test_alphavantage.py` (있는 파일에 추가)
- Fixture (이미 있음): `backend/tests/fixtures/av_ibm_cashflow.json`, `dart_samsung_2023_1101{1,2,3,4}.json`

**Interfaces:**
- Produces: `RawPeriod`와 `Quarter` 끝에 `operating_cash_flow: float | None = None`, `capex: float | None = None`. `INDICATORS` 끝에 `IndicatorMeta("fcf", "FCF", "amount")`.
- `raw_periods` 테이블에 `operating_cash_flow REAL`, `capex REAL` 열.

- [ ] **Step 1: 실패하는 테스트 작성**
  - store: 새 DB에 두 값이 저장·복원된다. **옛 스키마**(두 열 없는 `raw_periods`를 직접 만들고 한 행 넣은 파일 DB)를 `Store(path)`로 열면 오류 없이 열리고 그 행은 두 값이 `None`, 이후 저장한 값은 복원된다. `Store`를 두 번 열어도 된다.
  - quarters: FY `operating_cash_flow=100, capex=40`, Q1~Q3 각각 `(10,5),(20,5),(30,10)` → Q4 `(40, 20)`. Q1~Q3 중 하나가 None이면 Q4의 그 값은 None.
  - indicators: 연속 4분기 ocf `[10,20,30,40]`, capex `[5,5,10,20]` → 넷째 분기 공시일부터 `fcf == 60`. capex가 한 분기 None이면 `fcf`는 None. ocf 합 < capex 합이면 음수 값이 나온다. `[m.id for m in INDICATORS][-1] == "fcf"`.
  - dart (삼성전자 2023 fixture 4개): Q1 `(6291774000000, 13243589000000)`, Q2 `(14461689000000-6291774000000, 29373990000000-13243589000000)`, Q3 `(24192198000000-14461689000000, 42398379000000-29373990000000)`, FY `(44137427000000, 57611292000000)`. Q1 보고서가 없는 해(가짜 클라이언트가 11013에 빈 결과)는 Q2의 두 값이 None이고 Q3는 c3−c2. CAPEX가 음수 문자열로 와도 양수로 저장.
  - alphavantage (fixture): 2025-03-31 분기 `operating_cash_flow == 4370000000`, `capex == 395000000`; FY2025 합성 기간 `operating_cash_flow == 13193000000`(4370+1701+3082+4040, 단위 백만). `CASH_FLOW`를 정확히 1번 요청한다. 알 수 없는 종목(`{}` 응답)에서는 `CASH_FLOW`를 요청하지 않는다. `CASH_FLOW` 응답에 `quarterlyReports`가 없으면 두 값만 None이고 나머지는 그대로. `capitalExpenditures`가 `"None"`이면 None, 음수면 절댓값.
- [ ] **Step 2: 실패 확인** — `uv run pytest -q` 새 테스트 FAIL.
- [ ] **Step 3: 구현**
  - `Store.__init__`: `_SCHEMA`에 두 열 추가 + `PRAGMA table_info(raw_periods)`로 없는 열만 `ALTER TABLE ... ADD COLUMN`. `save_raw_periods`/`load_raw_periods`는 열 이름을 명시한다(`INSERT INTO raw_periods (...)`), upsert에 두 열 포함.
  - `quarters._FLOW`에 두 필드 추가(`_as_quarter`가 함께 옮긴다).
  - `indicators._Ttm`에 두 합계 추가, `_fcf(c)`.
  - DART: `("CF",)`에서 두 계정을 `_pick`. 연도 루프 안에서 직전 누적값을 기억해 Q1=c1, Q2=c2−c1, Q3=c3−c2 (직전 분기 누적이 없으면 None), FY는 연간 값. `values`가 모두 None인지 판단하는 기존 조건에는 넣지 않는다(현금흐름만 있는 기간을 새로 만들지 않는다).
  - Alpha Vantage: `raw_periods`에서 INCOME·BALANCE·EARNINGS 다음에 `self._json("CASH_FLOW", symbol)`; `fiscalDateEnding`으로 맞춰 넣고, FY 합성의 `_FLOW`에 두 필드 포함.
- [ ] **Step 4: 통과 확인** — 서버 테스트 전체 PASS.
- [ ] **Step 5: 커밋** — `feat: FCF indicator (cash flow from DART and Alpha Vantage)`

### Task 2: 다시 받기 규칙과 `end` 파라미터

**Files:**
- Modify: `backend/app/service.py`, `backend/app/calc/indicators.py`, `backend/app/api.py`, `README.md`, `docs/data-notes.md`
- Test: `backend/tests/test_service.py`, `test_indicators.py`, `test_api.py`

**Interfaces:**
- Consumes: Task 1의 `RawPeriod.operating_cash_flow`.
- Produces: `compute(ids, quarters, prices, shares, start=None, shares_adjusted=False, end: date | None = None)`; `StockService.series(sec, ids, start, end: date | None = None)`; `GET .../series?ids=..&start=..&end=YYYY-MM-DD`.

- [ ] **Step 1: 실패하는 테스트 작성**
  - indicators: `end`를 주면 `end` 이후 날짜는 결과에 없고 `end` 당일은 포함. `start`와 함께 쓰면 그 사이만.
  - api: `end=2024-13-01` → 422 `"종료일은 YYYY-MM-DD 형식이어야 합니다."`; `start`가 `end`보다 늦으면 422 `"시작일이 종료일보다 늦습니다."`; 정상 `end`는 마지막 날짜가 `end` 이하.
  - service (backfill): 저장된 기간이 있고 모두 `operating_cash_flow is None`이면
    - `needs_refresh`가 24시간 안이어도 True (단 `_RETRY_AFTER` 10분 규칙은 유지),
    - 한도 있는 제공자(`latest_period_end` 보유)라도 건너뛰지 않고 `raw_periods`를 부르며 probe는 부르지 않는다,
    - KR에서는 `raw_periods(sec, None)`·`share_counts(sec, None)`(전체 기간)로 부른다,
    - 받아 온 뒤에도 여전히 모두 None이면 같은 프로세스에서 다시 backfill하지 않는다(`needs_refresh` False, 다음 `_fetch`는 평소 규칙),
    - 제공자가 오류를 내면 backfill 완료로 치지 않는다(10분 뒤 다시 시도 가능).
  - 하나라도 값이 있으면 backfill 아님(기존 동작 그대로).
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — `StockService._needs_backfill(sec) -> bool`(저장 기간 있음 ∧ 전부 None ∧ `self._backfilled`에 없음; `_backfilled: set[tuple[str,str]]`는 `_guard`로 보호), `needs_refresh`와 `_fetch`에서 사용, 성공한 fetch 뒤에 `_backfilled`에 추가. `compute`는 `d > end`에서 루프를 끝낸다. README·data-notes에 FCF 정의, DART 누적 변환, 미국 종목당 4회 요청, 한 번 다시 받기를 적는다(README의 "8개쯤" 같은 수치가 있으면 6개로 고친다).
- [ ] **Step 4: 통과 확인** — 서버 테스트 전체 PASS.
- [ ] **Step 5: 커밋** — `feat: series end date; one-time cash-flow backfill`

### Task 3: 화면 — 기간 입력, 고정 색, 커서 정보

**Files:**
- Modify: `frontend/src/chartOption.ts`, `frontend/src/api.ts`, `frontend/src/panels.ts`, `frontend/src/components/ChartPanel.tsx`, `frontend/src/components/ChartPanel.css`
- Test: `frontend/src/chartOption.test.ts`, `panels.test.ts`, `components/ChartPanel.test.tsx`

**Interfaces:**
- Consumes: 서버 `end` 파라미터, 지표 `fcf`.
- Produces:
  - `type Period = "1Y" | "3Y" | "5Y" | "10Y" | "ALL" | "CUSTOM"`; `periodStart("CUSTOM", ..)`는 `null`.
  - `PanelState`에 `start?: string; end?: string` (CUSTOM일 때만 의미).
  - `INDICATOR_COLORS: Record<string, string>` = price `#374151`, per `#2563eb`, pbr `#dc2626`, psr `#16a34a`, eps `#d97706`, bps `#7c3aed`, roe `#0891b2`, revenue `#db2777`, operating_income `#65a30d`, net_income `#ea580c`, op_margin `#4f46e5`, debt_ratio `#0d9488`, fcf `#a16207`.
  - `indicatorColor(id: string, order: string[]): string` — 표에 있으면 그 색, 없으면 `PALETTE[max(order.indexOf(id),0) % PALETTE.length]`.
  - `panelRange(panel: {period: Period; start?: string; end?: string}, today: Date): { start: string | null; end: string | null }` — CUSTOM이면 저장된 값, 아니면 `{start: periodStart(..), end: null}`.
  - `getSeries(market, code, ids, start, end: string | null = null)` — `end`가 있으면 `&end=` 추가.

- [ ] **Step 1: 실패하는 테스트 작성**
  - chartOption: 13개 색이 모두 다르다. `buildChart`의 각 선 `lineStyle.color`·`itemStyle.color`가 `INDICATOR_COLORS[id]`이고, 선택 순서·`paletteIds`와 무관하다. 표에 없는 id는 팔레트 색. `tooltipLines`의 각 줄은 `<span ... background:<색> ...></span>`으로 시작하고 이름과 `formatValue` 값을 담는다(값 없으면 `–`); 겹쳐 보기에서는 `(100)` 같은 변화율이 뒤에 붙는다. tooltip formatter 결과의 첫 줄은 날짜.
  - panels: `period: "CUSTOM"` + 올바른 `start`·`end`(`YYYY-MM-DD`)는 복원, CUSTOM인데 둘 중 하나가 없거나 형식이 틀리면 버린다. start/end 없는 옛 패널(`period: "5Y"`)은 그대로 복원.
  - ChartPanel: `시작일`·`종료일` 라벨의 date 입력이 있다. 5년 버튼 상태에서 시작일 칸 값은 `periodStart("5Y", today)`, 종료일 칸은 오늘. 시작일을 `2020-01-02`로 바꾸면 `onChange`가 `{period: "CUSTOM", start: "2020-01-02", end: <오늘>}`로 불린다. CUSTOM 패널은 `getSeries(..., "2020-01-02", "2021-01-02")`로 요청하고 기간 버튼은 모두 `aria-pressed=false`. 시작일 > 종료일이면 `getSeries`를 부르지 않고 "시작일이 종료일보다 늦습니다"를 보여 준다. 날짜 칸을 비우는 변경은 무시한다. 버튼을 누르면 `period`가 그 버튼으로 바뀐다. 체크박스 라벨마다 지표 색의 점(`.chart-panel__swatch`, `background-color`)이 있다.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — 날짜 칸 표시값: CUSTOM이면 저장값, 그 외 시작일은 `periodStart` 또는(전체) `data.dates[0] ?? ""`, 종료일은 오늘(로컬 날짜 `YYYY-MM-DD`). tooltip 줄은 HTML 문자열(지표 이름은 서버 고정 문자열이라 그대로 사용). 점은 8px 원.
- [ ] **Step 4: 통과 확인** — `npm test -- --run` 전체 PASS, `npm run build` 성공.
- [ ] **Step 5: 커밋** — `feat: custom date range, fixed indicator colors, colored tooltip`
