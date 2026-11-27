# 데이터 출처 확인 기록

`cd backend && uv run python scripts/smoke_data.py`로 실제 출처를 호출한 결과다(2026-11-27 실행). 응답 샘플은 `backend/tests/fixtures/`에 저장했다. 키·이메일 값은 어디에도 기록하지 않았다.

**EDGAR(검사 5, 6)는 이 환경에서 SEC가 요청을 거부해 확인하지 못했다.** 아래 EDGAR 절은 "미확인"이고, `edgar_*.json` fixture는 만들지 못했다(꾸며 넣지 않았다).

## 검사 결과

| # | 검사 | 결과 | 관찰 |
|---|------|------|------|
| 1 | DART `fnlttSinglAcntAll` 2023 ×4 (삼성전자 CFS) | OK | 11013/11012/11014/11011 모두 `status=000`. 여섯 `account_id` 모두 존재. 행 수 168/166/166/176 |
| 2 | DART 제공 시작 연도 | OK | 아래 표 참조. 분기 보고서는 2016년부터, 사업보고서는 2015년부터 |
| 3 | DART `stockTotqySttus` | OK | `se="합계"` 행의 `istc_totqy` = 6,792,669,250 = 보통주 5,969,782,550 + 우선주 822,886,700 |
| 4 | DART `corpCode.xml` | OK | zip 안 파일명 `CORPCODE.xml`. 전체 120,085개, `stock_code` 있는 회사 4,021개. 삼성전자 `stock_code=005930` |
| 5 | EDGAR companyfacts (AAPL) | FAIL | HTTP 403, 페이지 제목 "Your Request Originates from an Undeclared Automated Tool". 미확인 |
| 6 | EDGAR company_tickers.json | FAIL | HTTP 403 (같은 차단. 재시도 시 "Request Rate Threshold Exceeded"). 미확인 |
| 7 | yfinance AAPL, 005930.KS | OK | 아래 yfinance 절 |
| 8 | pykrx `get_market_fundamental` | FAIL | `KRX 로그인 실패: KRX_ID 또는 KRX_PW 환경 변수가 설정되지 않았습니다.` 후 빈 결과. 로그인 정보 없이는 동작하지 않음 |

DART 호출 수는 한 번 실행에 21회다(이 작업 전체로는 약 70회).

## DART

### 제공 시작 연도 (삼성전자, `fs_div=CFS`)

| 연도 | 11013(Q1) | 11012(반기) | 11014(Q3) | 11011(사업) |
|------|-----------|-------------|-----------|-------------|
| 2014 | 013 | 013 | 013 | 013 |
| 2015 | 013 | 013 | 013 | 000 |
| 2016 | 000 | 000 | 000 | 000 |

`013`은 자료 없음이다. 다른 회사는 확인하지 않았다. `first_year`는 분기 기준 2016이다. 2015 사업보고서는 있으나 2015년 분기 값이 없어 2015년 4분기를 계산할 수 없다.

### `fnlttSinglAcntAll` 응답 필드

행 필드: `rcept_no, reprt_code, bsns_year, corp_code, sj_div, sj_nm, account_id, account_nm, account_detail, thstrm_nm, thstrm_amount, frmtrm_nm, frmtrm_amount, ord, currency`. 선택적으로 `thstrm_add_amount, frmtrm_add_amount, frmtrm_q_nm, frmtrm_q_amount`, 사업보고서에는 `bfefrmtrm_nm, bfefrmtrm_amount`. 금액은 쉼표 없는 숫자 문자열(`"63745371000000"`).

### 3개월 값 vs 누적 값 (손익 항목)

- `thstrm_amount`는 **그 보고서 분기의 3개월 값**이다. `thstrm_add_amount`는 **연초부터의 누적 값**이다.
- 삼성전자 2023 매출 `ifrs-full_Revenue`: Q1 `thstrm_amount`=63,745,371,000,000 (`add`와 같음), 반기 보고서 `thstrm_amount`=60,005,533,000,000 / `thstrm_add_amount`=123,750,904,000,000 (= 63,745,371 + 60,005,533), Q3 `thstrm_amount`=67,404,652,000,000 / `add`=191,155,556,000,000.
- 사업보고서(11011): `thstrm_amount`=연간 값 258,935,494,000,000, `thstrm_add_amount`는 빈 문자열 `""`. 4분기 3개월 값은 응답에 없으므로 `FY − Q3 누적(thstrm_add_amount)`으로 계산해야 한다.
- `thstrm_add_amount` 필드는 `IS`/`CIS` 행에만 있다. BS 등 다른 행에는 없다.

### `account_id`별 `sj_div`

| account_id | sj_div (삼성전자 2023, 4개 보고서 공통) |
|-----------|------------------------------------------|
| `ifrs-full_Revenue` | IS |
| `dart_OperatingIncomeLoss` | IS |
| `ifrs-full_ProfitLossAttributableToOwnersOfParent` | IS |
| `ifrs-full_EquityAttributableToOwnersOfParent` | BS |
| `ifrs-full_Equity` | BS 1행 + SCE 여러 행(자본변동표의 구성요소별 기말자본) |
| `ifrs-full_Liabilities` | BS |
| (대체) `ifrs-full_ProfitLoss` | IS, CIS, SCE 여러 행, Q3·사업보고서는 CF도 |

`sj_div` 전체 값은 BS, IS, CIS, CF, SCE. 이 회사는 IS와 CIS를 따로 낸다. `ifrs-full_Equity`·`ifrs-full_ProfitLoss`는 SCE에 같은 `account_id` 행이 여러 개이고 값이 다르다(예: Q1 `ifrs-full_Equity` SCE 값에 336,881,852,000,000, 4,403,893,000,000 등). `sj_div`로 거르지 않고 첫 행을 쓰면 우연히 맞는 것이다.

### 제출일과 기간 날짜

- `rcept_no` 앞 8자리는 **제출일**이다: Q1 `20230515`, 반기 `20230814`, Q3 `20231114`, 사업 `20240312`.
- `fnlttSinglAcntAll` 응답에는 **기간 끝 날짜 필드가 없다**. `thstrm_dt`는 676개 행 어디에도 없다. 기간을 알려주는 것은 `thstrm_nm`뿐이다(예: `"제 55 기 1분기"`, BS는 `"제 55 기 1분기말"`, 사업보고서는 `"제 55 기"`).
- 기간 끝 날짜는 `stockTotqySttus.json`의 `stlm_dt`에 있다. 예: Q1 `"2023-03-31"`, 반기 `"2023-06-30"`, Q3 `"2023-09-30"`, 사업 `"2023-12-31"`. 주식 수가 `-`인 보고서(Q1, Q3)에도 `stlm_dt`는 채워져 있다.

### `stockTotqySttus` (발행주식 총수)

- 응답 행의 `se` 값: 사업보고서·반기 `보통주`, `우선주`, `합계`, `비고`. Q1·Q3는 `합계`, `비고` 두 행뿐이고 숫자는 모두 `"-"`.
- 총 발행주식은 `se="합계"` 행의 `istc_totqy`다: 2023 사업보고서 `"6,792,669,250"`. 보통주 `5,969,782,550` + 우선주 `822,886,700`과 정확히 같다(보통주+우선주). 같은 행의 `distb_stock_co`(유통주식수)도 같은 값이고 `tesstk_co`(자기주식)는 `"-"`.
- 값은 쉼표가 들어간 문자열이다. 필드 `stlm_dt`가 기간 끝이다.
- 2023 반기(11012)도 같은 6,792,669,250이 나온다. 즉 주식 수는 사업보고서와 반기보고서에만 있고 Q1·Q3에는 없다.

### corpCode.xml

`<result><status/><message/><list>…</list></result>` 구조. `<list>`의 필드: `corp_code, corp_name, corp_eng_name, stock_code, modify_date`. 상장하지 않은 회사는 `<stock_code>` 요소가 비어 있다(`<stock_code> </stock_code>`).

## EDGAR (미확인)

SEC가 `User-Agent: stock-indicator-charts <이메일>` 헤더를 단 요청도 403으로 거부했다(`www.sec.gov/robots.txt`, `data.sec.gov/submissions`도 같음). 첫 요청이 "Undeclared Automated Tool", 이후 "Request Rate Threshold Exceeded". 이 환경의 네트워크 또는 헤더 형식 문제로 보이며 원인은 확인하지 못했다. 다른 User-Agent로 우회하지 않았다.

따라서 아래는 **확인하지 못했다**: fact의 필드(`start/end/val/filed/form/fy/fp/frame`), AAPL FY2023 Q1~Q3의 3개월 fact 존재 여부와 Q4 유도 필요 여부, FY2023 매출·순이익 값, 주식 수 개념의 단위, company_tickers.json의 구조와 `BRK-B` 표기. fixture `edgar_aapl_companyfacts.json`, `edgar_company_tickers.json`도 없다. Task 5 Step 1은 SEC 접근이 풀린 뒤 `smoke_data.py`를 다시 돌리면 채워진다(스크립트가 두 파일을 저장하도록 이미 작성돼 있다).

## yfinance

| 항목 | AAPL | 005930.KS |
|------|------|-----------|
| 가장 이른 날짜 | 1980-12-12 | 2000-01-04 |
| 행 수 | 11,582 | 6,724 |
| 분할 이력(`Stock Splits != 0`) | 5건 (1987-06-16 2.0, 2000-06-21 2.0, 2005-02-28 2.0, 2014-06-09 7.0, 2020-08-31 4.0) | 1건 (2018-05-04 50.0) |
| 인덱스 | 시간대 있음 `America/New_York`, 자정 | 시간대 있음 `Asia/Seoul`, 자정 |

- 컬럼(`history(auto_adjust=False, actions=True)`): `Open, High, Low, Close, Adj Close, Volume, Dividends, Stock Splits`. `Stock Splits` 컬럼이 있고, 분할이 없는 날은 `0.0`이다.
- **`auto_adjust=False`의 `Close`는 분할이 반영된 값이다**(배당은 `Adj Close`만 반영). AAPL 2020-08-28 `Close`=124.81(실제 당일 종가는 499.23), 2020-08-31 `Close`=129.04. 삼성전자 2018-05-03 `Close`=53,000(실제 2,650,000), 2018-05-04 `Close`=51,900. `Stock Splits`는 분할 효력일(2020-08-31, 2018-05-04)에 표시된다.
- 2014년 이전 값도 온다(AAPL 1980년부터, 삼성전자 2000년부터). `Close`에 NaN과 인덱스 중복은 없었다.
- `app/providers/prices.py`의 `_yf_download`를 AAPL과 005930.KS에 직접 호출해 `YFinancePriceProvider.prices(sec, None)`까지 확인했다. 동작한다: AAPL 2020-08-28 `close_adj`=124.81 / `close_raw`=499.23, 삼성전자 2018-05-03 `close_adj`=53,000 / `close_raw`=2,650,000, 2000-01-04 `close_raw`=305,500. `BRK.B`는 `BRK-B`로 바뀌어 7,687행이 왔다. `start=2020-08-31` 증분 호출은 분할 1건을 돌려줘 전체 재다운로드 분기가 실제로 작동한다.

## pykrx

`stock.get_market_fundamental("20240102", "20240131", "005930")`는 이 환경에서 동작하지 않았다. pykrx가 KRX 로그인(`KRX_ID`, `KRX_PW` 환경 변수)을 요구하고, 없으면 빈 DataFrame을 돌려준다. 계획에서 pykrx는 검증용이고 제공자가 의존하지 않으므로 영향 없음.

## 계획의 가정과 다른 점

1. **DART `period_end`**: Task 6은 "응답의 당기 기간 끝 날짜"를 쓰라고 하지만 `fnlttSinglAcntAll` 응답에 날짜 필드가 없다(`thstrm_dt` 없음). 날짜는 `stockTotqySttus.json`의 `stlm_dt`(보고서마다 항상 채워짐)에서 얻거나 결산월로 계산해야 한다. 어느 쪽이든 `raw_periods`가 보고서당 `stockTotqySttus`를 한 번 더 부르거나 결산월을 따로 알아야 한다.
2. **`sj_div` 제한 필요**: Task 6은 "손익은 IS를 CIS보다 우선"만 말한다. `ifrs-full_ProfitLoss`(순이익 대체)와 `ifrs-full_Equity`는 SCE·CF에도 값이 다른 행이 여러 개 있으므로, 손익 항목은 `IS`/`CIS`, 자본·부채는 `BS` 행만 써야 한다.
3. **분기 주식 수**: `stockTotqySttus`는 Q1(11013)·Q3(11014)에서 숫자가 모두 `"-"`다. Task 6의 "같은 연도 × 보고서에 대해 `ShareCount`"는 `-`를 건너뛰어야 하고, 주식 수 이력은 반기·사업보고서 시점에만 생긴다.
4. **4분기 값**: 사업보고서의 `thstrm_amount`는 연간 값이고 `thstrm_add_amount`는 빈 문자열이다. Q4 3개월 값은 `FY − Q3 누적(thstrm_add_amount)`로 만들어야 한다(Q3 누적은 `thstrm_add_amount`에서 읽는다). Q1~Q3의 `thstrm_amount`가 3개월 값이라는 가정은 맞다.
5. **제공 시작 연도**: 분기 보고서는 2016년부터, 사업보고서는 2015년부터(삼성전자 기준). Task 6의 `first_year`는 2016이어야 하고 2015 사업보고서만으로는 2015년 4분기를 만들 수 없다.
6. **EDGAR 확인 불가**: SEC가 403으로 거부해 Task 5의 가정(개념, fact 필드, 3개월 fact, 단위, 테스트의 수치 383,285,000,000 등)을 하나도 검증하지 못했고 EDGAR fixture 두 개가 없다. Task 5 Step 1은 SEC 접근 후에 수행해야 한다.
7. **pykrx**: KRX 로그인 필요(`KRX_ID`, `KRX_PW`)로 검증 불가. 제공자는 의존하지 않는다.

`prices.py`의 `_yf_download`와 `Close`/`Stock Splits` 처리(`close_adj`=`Close`, `close_raw`=`Close`×이후 분할 곱)는 실제 동작과 일치한다. Task 6의 테스트 수치(삼성 2023 FY 매출 258,935,494,000,000, 지배주주 순이익 14,473,401,000,000, Q1 제출일 2023-05-15, 주식 수 6,792,669,250)도 fixture와 같다.

## 실제 종목 검증 (verify_live.py)

`cd backend && uv run python scripts/verify_live.py` (2026-11-27 실행). 별도 DB `data/verify_live.db`를 매번 지우고 전체를 새로 받는다. 실제 DART·yfinance를 서비스 계층으로 호출했다.

**미국 종목(AAPL, NVDA)의 재무 기반 검사는 SEC가 이 컴퓨터의 요청을 거부하고 있어 건너뛰었다.** 주가는 로드되며 주가 연속성 검사만 수행했다. 보안 목록도 로드할 수 없어 두 종목은 `Security`를 직접 만들어 사용했다.

| 검사 | 삼성전자 | AAPL | NVDA |
|------|----------|------|------|
| 로드 | PASS | PASS (주가만, 재무 미연결 오류 문구) | PASS (주가만, 재무 미연결 오류 문구) |
| 분할 주가 연속성 (<15%) | PASS 2018-05-04, -2.08% | PASS 2020-08-31, +3.39% | PASS 2024-06-10, +0.75% |
| 분할 EPS (<1%) | PASS +0.00% | SKIP (미국 재무 데이터 미연결) | SKIP (미국 재무 데이터 미연결) |
| 분할 BPS (<1%) | PASS +0.00% | SKIP | SKIP |
| 분할 PER (<15%) | PASS -2.08% | SKIP | SKIP |
| 발표 전 값 미반영 (최근 3분기) | PASS ×3 (2026-03-31, 06-30, 09-30) | SKIP | SKIP |
| 이력 깊이 | PER 첫 날짜 2017-03-31, 분기 43개 | SKIP (주가 시작 1980-12-12) | SKIP (주가 시작 1999-01-22) |

삼성전자에서 PER이 처음 나오는 날짜는 **2017-03-31**이다(2016년 분기 보고서부터 받으므로 TTM이 2016 Q4 기준 처음 완성되는 시점).

### 최신 값 (2026-11-27)

| 종목 | 날짜 | 주가 | PER | PBR | PSR | EPS | BPS | ROE | 부채비율 |
|------|------|------|-----|-----|-----|-----|-----|-----|----------|
| 삼성전자 | 2026-11-27 | 179,100.00 | 5.59 | 1.97 | 2.00 | 32,017.15 | 91,062.70 | 35.16 | 28.94 |
| AAPL | 2026-11-27 | 357.73 | – | – | – | – | – | – | – |
| NVDA | 2026-11-27 | 149.65 | – | – | – | – | – | – | – |

미국 종목의 `–`는 재무 데이터가 없어서다(SEC 미연결). 외부 사이트 값과의 비교(Task 13 Step 3)는 이 항목에서 하지 않았다.
