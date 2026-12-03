# 작업 인계 v0.6.1

이 문서만 읽고 이어서 작업한다. 채팅 기록은 필요 없다. 저장소는 `https://github.com/forworldapp/derioption1` 이다. v0.6.0은 `master`에 있다. v0.6.1(단위·감마 상태 수정, 다음 만기)은 브랜치 `fix/equitygex-units-regime`에 있고, 검수 뒤 머지한다.

## 상태 (v0.6.1)

v0.6.1에서 고친 것:

- **단위:** Unusual Whales 감마 값은 달러가 아니라 '1달러 움직일 때 주식 수'(미결제 × 감마 × 100)다. COIN 12/4 만기 `call_gex` 118,023.46이 체인의 open_interest × gamma × 100 합과 정확히 같았다. 가격이 다른 종목끼리 비교할 수 없으므로, 화면은 1% 움직일 때 딜러가 헤지할 달러 금액(주식 수 × 0.01 × 가격²)과 주식 수(× 0.01 × 가격)로 바꿔 보여 준다. v0.6.0의 '순 GEX (백만)' 비교는 틀렸다(IBIT가 실제보다 크게, HOOD가 작게 보였다).
- **감마 상태:** v0.6.0의 '가격 위치(플립 위/아래)'를 없앴다. Unusual Whales 문서가 상태 판단에는 플립이 아니라 순 감마의 부호를 쓰라고 한다. BMNR은 순 감마가 양수인데 가격이 플립 바로 아래라 '플립 아래'로 보였다.
- **레벨 거리:** 플립·콜월·풋월에 가격에서의 거리(%)를 붙이고 30%보다 멀면 '멂'으로 표시한다(IBIT·COIN 풋월 $5 같은 값).
- **다음 만기:** `greek-exposure/expiry`로 오늘 다음 만기의 비중과, 그 만기를 뺀 순 GEX('만기 지나면')를 보여 준다. 부호가 바뀌면 ⚠ 바뀜(12/3의 HOOD).


`주식·ETF GEX` 탭은 완성됐다. 대시보드가 스스로 갱신하려면 Unusual Whales API 키가 필요하다. 키가 없으면 Claude가 받아 둔 스냅샷 파일을 보여 주고(아래 '스냅샷 모드'), 그것도 없으면 일곱 행 모두 `키 없음`만 보여 주며 숫자를 만들지 않는다.

- 대상: 주식 COIN, MSTR, BMNR, HOOD와 ETF IBIT, ETHA, BSOL (`equitygex/summary.py`의 `UNIVERSE`). v0.5.0에서 빠졌던 COIN을 넣었다.
- 필드명은 2026-12-03에 일곱 종목의 실제 응답(Unusual Whales 커넥터, REST와 같은 데이터)으로 확인했다. 아래 "API와 계산"은 확인된 내용이다.
- `stock-state`의 가격 키는 아직 실응답으로 확인하지 못했다. 공식 문서상 전 거래일의 open/close/high/low/volume을 준다. 키를 넣은 뒤 가격 칸이 `—`이면 `spot_price()`의 후보 키만 고친다.

## 키

1. `https://unusualwhales.com/dashboard/api` 의 UUID를 받는다.
2. 아래 중 한 곳에만 넣는다. 우선순위는 환경변수, `C:/Users/camel/uw-flow/.env`, `C:/Users/camel/derioption1/.env`다.

```
UW_API_KEY=
```

3. 읽기 함수는 `equitygex/client.py`의 `load_api_key()`다. 확인은 값의 길이만 출력한다.
4. `.env`는 gitignore 대상이다. `.env.example`에는 이름만 있다.

호출은 `https://api.unusualwhales.com`에 `Authorization: Bearer <key>`, `Accept: application/json`이다. 키를 넣으면 캐시(30분)가 끝나는 대로 탭이 채워진다. 바로 보려면 대시보드를 다시 띄운다.

## 스냅샷 모드 (키가 없을 때)

키가 없으면 탭은 `data/equitygex_snapshot.json`을 읽는다 (`equitygex/snapshot.py`). 키가 있으면 이 파일은 쓰지 않는다.

- 이 파일은 Claude가 Unusual Whales 커넥터로 받아 쓴다. 사용자가 "GEX 갱신해"라고 하면 갱신한다. 대시보드는 읽기만 하고 스스로 갱신하지 않는다.
- 내용: 종목마다 일별 감마 두 날(전일 대비용), gex-levels 응답(`source=oi`), 받은 시각의 가격. 행사가별 분포는 옮기지 않으므로 스냅샷 모드에는 행사가 그래프가 없다(손으로 옮기다 틀릴 위험).
- 화면 위에 받은 시각을 표시하고, 30시간이 넘으면 경고로 바뀐다.
- gitignore 대상이다(Unusual Whales 데이터를 저장소에 올리지 않는다). 대시보드를 띄우는 체크아웃의 `data/`에 있어야 한다. 머지 뒤에는 `C:/Users/camel/derioption1/data/equitygex_snapshot.json`.
- 들어 있는 값 확인: `python -m equitygex.snapshot`

갱신 절차 (Claude):

1. 커넥터로 일곱 종목마다 `get_greek_exposure_by_ticker`(timeframe `2D`), `get_gex_levels`(source `oi`), `get_ticker_ohlc_latest_or_date`(limit 1), `get_greek_exposure_by_expiry`를 부른다. 만기별은 dte 1 이상인 첫 행만 `near_expiry`로 옮긴다(비중은 하루 전체 값과 견줘 어림).
2. 응답 값을 바꾸지 않고 위 형식으로 파일에 쓴다. `fetched_at`은 받은 시각(UTC)이다.
3. `python -m equitygex.snapshot` 출력의 순 GEX·플립·벽이 응답과 같은지 대조한다.

## 화면

대시보드: `python -m streamlit run dashboard.py --server.port 8520 --server.headless true --server.address 127.0.0.1`

`config.yaml`의 `EQUITY_GEX.enabled: true`일 때 마지막 탭이 `주식·ETF GEX`다. `false`면 그 탭만 빠지고 데리빗 화면은 그대로다. 모듈 import가 실패하면 탭에 예외 문구만 나온다.

단독 화면: `python -m streamlit run equitygex/app.py --server.port 8522 --server.headless true --server.address 127.0.0.1`

탭 구성 (`equitygex/panel.py`, 한 탭):

1. 요약 표: 구분, 티커, 기준일, 가격, 순 GEX, 전일 대비, 콜 감마, 풋 감마, 감마 플립, 가격 위치(플립 위/아래), 콜월, 풋월, 자석, 레벨 출처(UW/계산), 오류.
2. 순 GEX 막대: 양수 녹색, 음수 적색.
3. 종목을 고르면: 지표 5개, 행사가별 콜·풋·순 GEX(가격 ±35%, 가격·플립·콜월·풋월·자석 세로선), 최근 1개월 일별 감마, 가격 근처의 다른 0 감마 지점.

## API와 계산

티커마다 아래를 호출한다 (`client.fetch_ticker`). 한 티커가 실패해도 나머지 행은 남기고, 오류 문자열은 그 행의 `오류` 칸에만 넣는다.

| 용도 | 경로 | 실패하면 |
|---|---|---|
| 일별 감마 (1개월) | `GET /api/stock/{ticker}/greek-exposure?timeframe=1M` | 그 행 오류 |
| 행사가별 감마 | `GET /api/stock/{ticker}/greek-exposure/strike` | 그 행 오류 |
| 레벨 | `GET /api/stock/{ticker}/gex-levels?source=oi` | 행사가 분포로 어림, 레벨 칸 `계산` |
| 만기별 감마 | `GET /api/stock/{ticker}/greek-exposure/expiry` | 다음 만기 칸 `—` |
| 가격 | `GET /api/stock/{ticker}/stock-state` | 가격 `—` |

확인된 응답 (2026-12-03):

- 일별: `data[]`, 오래된 날부터. `date`, `call_gamma`, `put_gamma`는 문자열이고 풋 감마는 이미 음수다. 순 GEX = 둘의 합. 전일 대비 = 마지막 두 행의 순 GEX 차이.
- 행사가: `data[]`에 `strike`(문자열), `call_gex`, `put_gex`(숫자). 1달러 행사가부터 깊은 외가격까지 다 온다. 화면은 가격 ±35%만 그린다.
- 레벨: `call_wall`, `put_wall`, `gamma_flip`, `gamma_magnet`(문자열 또는 null), `nearby_flips`(최대 5개), `date`, `time`(UTC), `source`. 정의는 Unusual Whales 문서 그대로다: 콜월 = 가격 위에서 순 감마가 가장 큰 양수 행사가, 풋월 = 가격 아래에서 가장 큰 양수 행사가(없으면 null, MSTR·BMNR·ETHA가 그랬다), 자석 = 절댓값이 가장 큰 행사가, 플립 = 가격에서 가장 가까운 0 감마 지점. `source=oi`로 일별 감마와 같은 미결제 기준을 쓴다(기본값 `vol`은 장중 체결 방향 기준).
- 만기별: `data[]`에 `expiry`, `dte`, `call_gex`, `put_gex`. dte 0(오늘 만기)은 장 마감 뒤 사라지므로 dte 1 이상 중 가장 가까운 것을 '다음 만기'로 쓴다.
- 단위: 모든 감마 값은 1달러당 주식 수다. 달러 환산 = × 0.01 × 가격² (1% 움직임당). 일별 그래프는 현재가로 환산한다.

2026-12-03 확인값 (미결제 기준, 18:39 UTC 계산). 순 GEX는 v0.6.0 표기(1달러당 주식 수, 백만)다. 달러로는 COIN −$12.6M, MSTR −$19.7M, BMNR +$1.7M, HOOD +$8.5M, IBIT −$82.7M, ETHA −$6.4M, BSOL +$0.1M (1% 움직임당, 19:09 UTC 가격):

| 티커 | 종가 | 순 GEX | 플립 | 콜월 | 풋월 |
|---|---|---|---|---|---|
| COIN | 97.22 | −0.13M | 100.49 | 101 | 5 |
| MSTR | 69.85 | −0.40M | 80.99 | 200 | 없음 |
| BMNR | 13.36 | +0.99M | 13.39 | 20 | 없음 |
| HOOD | 72.30 | +0.16M | 70.93 | 76 | 72 |
| IBIT | 29.40 | −9.61M | 33.49 | 50 | 5 |
| ETHA | 35.77 | −0.50M | 37.48 | 38 | 없음 |
| BSOL | 9.36 | +0.13M | 10.33 | 11 | 8 |

키를 넣은 뒤 탭의 숫자가 이 표와 같은 자릿수인지 한 번 대조한다(날짜가 다르면 값은 달라진다).

테스트: `python -m pytest tests/test_equitygex.py tests/test_flow_scan.py tests/test_gex_levels.py tests/test_stablepeg.py`

`tests/test_equitygex.py`는 네트워크를 쓰지 않는다. 고정 데이터는 2026-12-03 실응답을 줄여 옮긴 것이다(값은 그대로).

## 같이 들어 있는 이전 작업

이것들은 v0.5.0부터 포함되어 있다. 주식 GEX를 붙이면서 되돌리지 않는다.

### 데리빗 대시보드

공개 시세만 쓴다. `https://www.deribit.com/api/v2`. 대시보드는 `DERIBIT_CLIENT_ID` / `DERIBIT_CLIENT_SECRET`을 보내지 않는다. 키는 `.env`에 있고, 과거 한 번 `scripts/check_nofill_order.py`가 체결되지 않는 post-only 주문을 넣었다가 취소하는 데 썼다. 그 스크립트를 대시보드 작업 중에 다시 실행하지 않는다.

탭: 한눈에, 이상 거래, Overview, Greeks & GEX, Term Structure, Skew Analysis, Open Interest, Signals. 그 뒤에 설정이 켜져 있으면 스테이블 두 탭과 주식·ETF GEX가 붙는다.

### 이상 거래 (`core/flow_scan.py`)

1차 통과는 아래를 모두 만족할 때다.

- 거래량 / 기존 미결제 ≥ 5. 20 이상이면 강함.
- 프리미엄 BTC ≥ $500,000. 배수가 20 이상이면 ≥ $125,000. ETH 하한은 $150,000.
- 당일 프리미엄 비중 ≥ 3%. 강한 배수면 비중 조건을 면제.
- 테이커 방향이 한쪽으로 ≥ 70%. 방향을 모르면 `규모 후보`이고 장부에 넣지 않는다.
- DTE 7–183, OTM 3–30%.
- 콤보·멀티레그 비중 < 35%.
- 롤이 아님. 롤은 같은 행사가·타입, 만기만 둘, 거래량이 서로 60% 안.

같은 방향 체결이 2초 안에 3건 이상이면 스윕 대용이다. 다른 거래소 스윕과 커버드콜은 보이지 않는다. 체결은 걸러진 계약만, 상위 프리미엄 5개와 거래량/미결제 상위 4개, 프리미엄 $25,000 이상, 최대 8개 이름을 본다. 이름당 2페이지 × 1000건, 24시간, 캐시 10분.

장부 확인은 첫 관측 18시간 뒤다. 그 사이 미결제 증가가 스캔 당시 거래량의 50% 이상이면 확인, 아니면 탈락. 확인·탈락 건은 36시간 뒤 다시 열 수 있다. 스냅샷은 `data/skew_history.db`의 `contract_snapshot`, `flow_ledger`. 만기 계산 때 15분에 한 번만 저장하고 14일이 지난 스냅샷은 지운다. 페이지를 안 열면 히스토리는 쌓이지 않는다.

### 데리빗 GEX (`core/greeks_engine.py` `summarize_gex`)

콜 미결제는 음(−) 감마, 풋 미결제는 양(+) 감마다. 플립은 낮은 행사가부터 누적 GEX의 첫 부호 변화다. 부호가 안 바뀌면 0이고 화면은 `없음`이다. 중앙 행사가로 대체하지 않는다. 지수가 플립보다 높으면 `위`. 콜월·풋월은 미결제가 가장 큰 행사가이고, 두 번째 벽도 있다. 감마는 mark IV의 Black-76 추정치다. 표의 미결제는 코인 단위다.

### 스테이블코인 (`stablepeg/`)

데리빗을 import하지 않는다. `STABLEPEG.enabled`로 대시보드 탭 `스테이블 괴리`, `스테이블 담보`를 붙이거나 뺀다. 단독은 포트 8521, `stablepeg/app.py`.

가격은 DefiLlama `https://stablecoins.llama.fi/stablecoins?includePrices=true`의 USD 가격이다. 엔·유로 목표는 Frankfurter `https://api.frankfurter.app/latest?from=USD`에서 `1/환율`이다. `peggedVAR`(RAI)는 제외한다. 유통 $1,000,000 미만은 제외한다. 괴리 1% 이상을 깨진 패그로 본다. 괴리 = (가격 − 목표) / 목표.

법정화폐 담보는 `확인 불가`다. 알고리즘은 `담보 없음`이다. 크립토 담보는 `stablepeg/analyze.py`의 `COLLATERAL_SLUGS`에 심볼이 있을 때만 DefiLlama 프로토콜 TVL / 유통량이다. 1 이상이면 `충분`, 미만이면 `부족`. 매핑이 틀린 슬러그가 있을 수 있다. 라이브로 깨진 코인 대부분이 `확인 불가`였던 것은 그 때문이다. 주식 GEX보다 이 슬러그 수정이 우선이 아니다. 손댈 때는 `https://api.llama.fi/protocols`의 실제 slug와 맞춘다.

## 손대지 말 것

- `.env`, API 키, 시크릿 커밋.
- 데리빗 대시보드가 키를 요구하게 만드는 변경.
- `EQUITY_GEX` 또는 `STABLEPEG`가 꺼져 있을 때 데리빗 탭이 죽게 만드는 변경.
- 키가 없는 상태에서 GEX 숫자 채우기.
- git config 변경, force push, `master` 이력 재작성.
