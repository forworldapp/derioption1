# 작업 인계 v0.5.0

이 문서만 읽고 이어서 작업한다. 채팅 기록은 필요 없다. 저장소는 `https://github.com/forworldapp/derioption1` 의 `master`다. 이 버전은 그 커밋에 백업되어 있다.

## 지금 바로 할 일

Unusual Whales 접근 권한이 있는 쪽에서 `주식·ETF GEX` 탭에 실데이터를 채운다. 대상은 주식 MSTR, BMNR, HOOD와 ETF IBIT, ETHA, BSOL이다. 한 탭에 순 GEX, 콜 감마, 풋 감마, 콜월, 풋월, 감마 플립, 가격을 보여 준다.

코드는 이미 붙어 있다. 없는 것은 API 키뿐이다. 키가 없으면 숫자를 만들지 않는다. 키 값을 채팅, 로그, 커밋에 남기지 않는다.

## 키

1. `https://unusualwhales.com/dashboard/api` 의 UUID를 받는다.
2. 아래 중 한 곳에만 넣는다. 우선순위는 환경변수, `C:/Users/camel/uw-flow/.env`, `C:/Users/camel/derioption1/.env`다.

```
UW_API_KEY=
```

3. 읽기 함수는 `equitygex/client.py`의 `load_api_key()`다. 확인은 값의 길이만 출력한다.
4. `.env`는 gitignore 대상이다. `.env.example`에는 이름만 있다.

호출은 `https://api.unusualwhales.com`에 `Authorization: Bearer <key>`, `Accept: application/json`이다.

## 이미 구현된 화면

대시보드: `python -m streamlit run dashboard.py --server.port 8520 --server.headless true --server.address 127.0.0.1`

`config.yaml`의 `EQUITY_GEX.enabled: true`일 때 마지막 탭 이름이 `주식·ETF GEX`다. `false`면 그 탭만 빠지고 데리빗 화면은 그대로다. 모듈 import가 실패하면 탭에 예외 문구만 나온다.

단독 화면: `python -m streamlit run equitygex/app.py --server.port 8522 --server.headless true --server.address 127.0.0.1`

v0.5.0에서 키 없이 브라우저로 확인한 상태: 여섯 행이 모두 `키 없음`이다. 데리빗 공개 시세 탭과 스테이블 탭은 같이 떠 있었다.

## API와 계산

종목 목록은 `equitygex/summary.py`의 `UNIVERSE`다. 순서는 위 여섯 개다.

티커마다 아래를 호출한다. 한 티커가 실패해도 나머지 행은 남긴다. 오류 문자열은 그 행의 `오류` 칸에만 넣는다.

| 용도 | 경로 |
|---|---|
| 하루 감마 | `GET /api/stock/{ticker}/greek-exposure?timeframe=1D` |
| 행사가 감마 | `GET /api/stock/{ticker}/greek-exposure/strike` |
| 가격, 실패해도 됨 | `GET /api/stock/{ticker}/stock-state` |

문서 예시 기준 필드:

- 일별 `data[]`의 마지막 행: `date`, `call_gamma`, `put_gamma`. 풋 감마는 이미 음수다. 순 GEX = 둘의 합.
- 행사가 `data[]`: `strike`, `call_gex`, `put_gex`. 코드는 `call_gamma` / `put_gamma`도 같은 값으로 받는다.
- 콜월 = `call_gex`가 가장 큰 행사가. 풋월 = `put_gex`가 가장 작은 행사가.
- 플립 = 낮은 행사가부터 `call_gex + put_gex`를 더해 부호가 바뀌는 구간을 선형으로 나눈 가격. 부호가 안 바뀌면 없음.
- 가격 후보 키: `close`, `price`, `last`, `prev_close`, `mark`. `stock-state`의 실제 키가 다르면 `spot_price()`만 고친다.
- 캐시 30분 (`equitygex/panel.py`의 `_cached_board`). Unusual Whales 일별 감마는 장 시작 때 한 번 갱신된다.

실응답을 받기 전에는 이 필드명을 확정된 것으로 적지 않는다. 키를 넣은 뒤 IBIT 하나만 호출해 `data`의 키를 확인하고, 다르면 `summarize_ticker()`와 `spot_price()`를 맞춘다. 그다음 여섯 종목을 모두 채운다. BSOL처럼 없는 티커는 404를 그 행에만 남긴다.

화면 검증: `http://127.0.0.1:8520`에서 `주식·ETF GEX`를 열고, 여섯 행에 기준일·순 GEX·콜월·풋월이 나오는지, 순 GEX 막대가 양수는 녹색·음수는 적색인지 본다. 키를 화면에 찍지 않는다.

테스트: `python -m pytest tests/test_equitygex.py tests/test_flow_scan.py tests/test_gex_levels.py tests/test_stablepeg.py`

`tests/test_equitygex.py`는 네트워크를 쓰지 않는다. 실응답으로 계산을 바꿀 때만 그 테스트를 같이 고친다.

## 같이 들어 있는 이전 작업

이것들은 v0.5.0에 포함되어 있다. 주식 GEX를 붙이면서 되돌리지 않는다.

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
