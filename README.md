# Deribit Options Analysis System v0.6.1

이어서 작업할 내용은 [docs/HANDOFF.md](docs/HANDOFF.md)만 보면 된다. 다음 작업은 Unusual Whales 키로 주식·ETF GEX 탭을 채우는 것이다.

**Deribit API를 활용한 BTC/ETH 옵션 시장 분석 및 방향성 예측 시스템**

## 🎯 Features

- **고급 분석**: GEX/DEX, Max Pain, IV Percentile, Term Structure
- **방향성 예측**: Composite Directional Score (CDS), Market Regime Detection
- **시그널 엔진**: 10개 규칙 기반 트레이딩 시그널
- **대시보드**: Streamlit 기반 7탭 실시간 분석 화면
- **알림**: Telegram, Discord 연동

## 📋 Requirements

- Python 3.10+
- 대시보드 시세는 Deribit 공개 API만 사용한다. 키는 주문 스크립트와 Unusual Whales GEX에만 필요하다.

## 🚀 Quick Start

```bash
# 1. 가상환경 생성
python -m venv venv
venv\Scripts\activate  # Windows

# 2. 의존성 설치
pip install -r requirements.txt

# 3. 환경 변수 설정
copy .env.example .env
# .env 파일 편집하여 API 키 입력

# 4. 대시보드 실행
streamlit run dashboard.py --server.port 8520
```

## 📁 Project Structure

```
derioption1/
├── core/           # 핵심 분석 모듈 (IV, Skew, GEX, MaxPain)
├── signals/        # 시그널 엔진
├── trading/        # 트레이딩 모듈 (Optional)
├── alerts/         # 알림 시스템
├── data/           # 로컬 데이터 저장
├── tests/          # 테스트
└── docs/           # 문서
```

## 📊 Dashboard

| Tab | Content |
|-----|---------|
| Overview | Key Metrics + 3D IV Surface |
| Greeks & GEX | GEX Profile + Heatmaps |
| Term Structure | ATM IV 기간구조 |
| Skew Analysis | Skew History + Z-Score |
| Open Interest | OI 분포 + Max Pain |
| Signals | Signal History |
| Trading | Position + Orders |

## 📄 License

MIT
