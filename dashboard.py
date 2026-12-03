"""
Deribit Options Analysis Dashboard
Version: 2.0.1

Streamlit 기반 옵션 시장 분석 대시보드.
7개 탭으로 구성된 프리미엄 다크테마 UI.

Usage:
    streamlit run dashboard.py --server.port 8520
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from plotly.subplots import make_subplots
import os
import requests
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import yaml
from pathlib import Path

# Core imports
from core.greeks_engine import GreeksEngine, summarize_gex
from core.max_pain import MaxPainCalculator
from core.skew_analyzer import SkewAnalyzer
from core.regime_detector import RegimeDetector
from core.term_structure import TermStructureAnalyzer, ExpiryData
from core.history_db import HistoryDB, SkewSnapshot
from core.base_connector import OptionTicker
from core.chain_math import (
    attach_black76_greeks,
    dte_days,
    public_api_url,
    sort_expiries,
    year_fraction,
)
from core.flow_scan import (
    CONFIRM_HOURS,
    ContractQuote,
    gex_notes,
    instruments_for_trades,
    premium_floor,
    scan_chain,
    status_for_ledger,
    summarize_trades,
)
from signals.signal_generator import SignalGenerator, SignalType


# === Page Config ===

st.set_page_config(
    page_title="Deribit Options Analysis",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed"
)


# === Custom CSS ===

st.markdown("""
<style>
    .stApp {
        background-color: #0e1117;
    }
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
    }
    .stTabs [data-baseweb="tab"] {
        background-color: #1a1f2c;
        border-radius: 8px;
        padding: 10px 20px;
    }
    .summary-box {
        background: #1a1f2c;
        border-radius: 8px;
        padding: 14px 16px;
        margin-bottom: 12px;
        line-height: 1.6;
    }
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
</style>
""", unsafe_allow_html=True)


# === Session State ===

if 'data_cache' not in st.session_state:
    st.session_state.data_cache = {}
if 'last_update' not in st.session_state:
    st.session_state.last_update = None


# === Deribit REST API (Synchronous) ===

class DeribitAPI:
    """동기식 Deribit public REST 클라이언트. 인증 헤더를 보내지 않는다."""
    
    @classmethod
    def call(cls, method: str, params: dict = None) -> dict:
        """API 호출"""
        try:
            payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": method,
                "params": params or {}
            }
            response = requests.post(public_api_url(os.getenv("DERIBIT_ENV", "production")), json=payload, timeout=30)
            data = response.json()
            
            if "error" in data:
                raise Exception(data["error"].get("message", "API Error"))
            
            return data.get("result", {})
        except requests.RequestException as e:
            raise Exception(f"Network error: {e}")
    
    @classmethod
    def get_index_price(cls, underlying: str) -> float:
        """지수 가격 조회"""
        result = cls.call("public/get_index_price", {
            "index_name": f"{underlying.lower()}_usd"
        })
        return result.get("index_price", 0)
    
    @classmethod
    def get_instruments(cls, underlying: str) -> List[dict]:
        """상품 목록"""
        return cls.call("public/get_instruments", {
            "currency": underlying.upper(),
            "kind": "option",
            "expired": False
        })
    
    @classmethod
    def get_book_summary(cls, underlying: str) -> List[dict]:
        """전체 옵션 시세"""
        return cls.call("public/get_book_summary_by_currency", {
            "currency": underlying.upper(),
            "kind": "option"
        })
    
    @classmethod
    def get_expirations(cls, underlying: str) -> List[str]:
        """만기 목록"""
        instruments = cls.get_instruments(underlying)
        expirations = set()
        for inst in instruments:
            name = inst.get("instrument_name", "")
            parts = name.split("-")
            if len(parts) >= 2:
                expirations.add(parts[1])
        return sort_expiries(expirations)


# === Helper Functions ===

def load_config() -> Dict:
    """config.yaml 로드"""
    config_path = Path("config.yaml")
    if config_path.exists():
        with open(config_path) as f:
            return yaml.safe_load(f)
    return {}


def fetch_market_data(underlying: str) -> Dict:
    """시장 데이터 수집 (동기식)"""
    try:
        # 지수 가격
        index_price = DeribitAPI.get_index_price(underlying)
        
        # 만기 목록
        expirations = DeribitAPI.get_expirations(underlying)
        
        # 전체 시세
        book_summary = DeribitAPI.get_book_summary(underlying)
        
        # OptionTicker 변환
        tickers = []
        for item in book_summary:
            symbol = item.get("instrument_name", "")
            parts = symbol.split("-")
            if len(parts) >= 4:
                ticker = OptionTicker(
                    symbol=symbol,
                    underlying=underlying.upper(),
                    strike=float(parts[2]) if len(parts) > 2 else 0,
                    option_type=parts[-1],
                    bid=item.get("bid_price", 0) or 0,
                    ask=item.get("ask_price", 0) or 0,
                    mark_price=item.get("mark_price", 0) or 0,
                    last_price=item.get("last", 0) or 0,
                    iv=item.get("mark_iv", 0) or 0,
                    volume_24h=item.get("volume", 0) or 0,
                    open_interest=item.get("open_interest", 0) or 0,
                    expiry=parts[1],
                    forward=float(item.get("underlying_price") or 0),
                )
                attach_black76_greeks(ticker)
                tickers.append(ticker)
        
        return {
            'index_price': index_price,
            'expirations': expirations,
            'tickers': tickers,
            'timestamp': datetime.now()
        }
    except Exception as e:
        st.error(f"데이터 로드 실패: {e}")
        return {}


def tickers_for_expiry(tickers: List[OptionTicker], expiry: Optional[str]) -> List[OptionTicker]:
    if not expiry:
        return list(tickers)
    return [ticker for ticker in tickers if ticker.expiry == expiry]


def _median(values: List[float]) -> float:
    ordered = sorted(value for value in values if value and value > 0)
    if not ordered:
        return 0.0
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _store_snapshot(db: HistoryDB, underlying: str, expiry: str, metrics: Dict, skew_result) -> None:
    """같은 만기 스냅샷을 15분에 한 번만 저장한다."""
    recent = db.get_skew_history(underlying, days=2, expiry=expiry)
    if recent:
        last = datetime.fromisoformat(recent[0]["timestamp"])
        if datetime.now() - last < timedelta(minutes=15):
            return
    db.save_skew_snapshot(SkewSnapshot(
        underlying=underlying,
        expiry=expiry,
        dte=metrics.get("dte", 0),
        timestamp=datetime.now(),
        spot_price=metrics.get("spot_price", 0),
        atm_iv=metrics.get("atm_iv", 0),
        iv_25d_put=skew_result.iv_25d_put,
        iv_25d_call=skew_result.iv_25d_call,
        skew_25d=skew_result.skew,
        risk_reversal=skew_result.risk_reversal,
        butterfly=skew_result.butterfly,
        skew_zscore=skew_result.zscore,
        gex=metrics.get("gex", 0),
        dex=metrics.get("dex", 0),
        zero_gamma_level=metrics.get("zero_gamma", 0),
        total_call_oi=metrics.get("total_call_oi", 0),
        total_put_oi=metrics.get("total_put_oi", 0),
        pcr=metrics.get("pcr", 0),
        max_pain=metrics.get("max_pain", 0),
        call_wall=metrics.get("call_wall", 0),
        put_wall=metrics.get("put_wall", 0),
    ))


def calculate_metrics(data: Dict, underlying: str, expiry: Optional[str] = None) -> Dict:
    """선택한 만기 기준으로 분석 지표 계산"""
    index_price = data.get('index_price', 0)
    metrics = {
        'underlying': underlying,
        'expiry': expiry or '',
        'spot_price': index_price,
        'timestamp': data.get('timestamp', datetime.now())
    }
    
    all_tickers = data.get('tickers', [])
    tickers = tickers_for_expiry(all_tickers, expiry)
    metrics['forward_price'] = _median([ticker.forward for ticker in tickers]) or index_price
    metrics['dte'] = dte_days(expiry) if expiry else 0
    
    if not tickers:
        return metrics
    
    # GEX 계산. 감마는 mark IV로 채운 Black-76 추정치다.
    gex_engine = GreeksEngine(metrics['forward_price'] or metrics['spot_price'])
    gex_result = gex_engine.calculate_gex(tickers)
    metrics['gex'] = gex_result.gex
    metrics['dex'] = gex_result.dex
    metrics['zero_gamma'] = gex_result.zero_gamma_level
    metrics['call_wall'] = gex_result.call_wall
    metrics['put_wall'] = gex_result.put_wall
    
    # Max Pain: 통화옵션 페이오프는 코인 단위
    mp_calc = MaxPainCalculator(tickers)
    mp_result = mp_calc.calculate(inverse=True)
    metrics['max_pain'] = mp_result.max_pain
    metrics['pcr'] = mp_result.put_call_ratio
    metrics['total_call_oi'] = mp_result.total_call_oi
    metrics['total_put_oi'] = mp_result.total_put_oi
    if index_price > 0 and mp_result.max_pain:
        metrics['max_pain_gap'] = (mp_result.max_pain - index_price) / index_price * 100
    else:
        metrics['max_pain_gap'] = 0.0
    
    ref_price = metrics['forward_price'] or index_price
    ivs = {}
    atm_ivs = []
    for t in tickers:
        strike = t.strike
        if strike not in ivs:
            ivs[strike] = {}
        ivs[strike][t.option_type.upper()] = t.iv / 100 if t.iv > 1 else t.iv
        
        if ref_price and abs(strike - ref_price) < ref_price * 0.02 and t.iv > 0:
            atm_ivs.append(t.iv / 100 if t.iv > 1 else t.iv)
    
    metrics['atm_iv'] = float(np.mean(atm_ivs)) if atm_ivs else 0
    metrics['term_structure'] = term_structure_shape(all_tickers, index_price)
    
    strikes = sorted(set(t.strike for t in tickers))
    history = []
    atm_history = []
    db = None
    if strikes and ivs and expiry:
        try:
            db = HistoryDB()
            history = db.get_skew_values_for_zscore(underlying, days=30, expiry=expiry)
            rows = db.get_skew_history(underlying, days=365, expiry=expiry)
            atm_history = [row['atm_iv'] for row in rows if row.get('atm_iv')]
        except Exception:
            history = []
            db = None
        
        skew_result = SkewAnalyzer().analyze(
            underlying=underlying,
            spot=ref_price,
            strikes=strikes,
            ivs=ivs,
            T=max(year_fraction(expiry), 1 / 365),
            r=0.0,
            expiry=expiry,
            history=history,
        )
        
        metrics['skew_25d'] = skew_result.skew
        metrics['risk_reversal'] = skew_result.risk_reversal
        metrics['butterfly'] = skew_result.butterfly
        metrics['skew_zscore'] = skew_result.zscore if len(history) >= 2 else 0.0
        metrics['skew_samples'] = len(history)
        metrics['iv_25d_put'] = skew_result.iv_25d_put
        metrics['iv_25d_call'] = skew_result.iv_25d_call
        metrics['sentiment'] = skew_result.sentiment.value if len(history) >= 2 else 'neutral'
        if len(atm_history) >= 20 and metrics['atm_iv']:
            below = sum(1 for value in atm_history if value < metrics['atm_iv'])
            metrics['iv_percentile'] = below / len(atm_history) * 100
        else:
            metrics['iv_percentile'] = None
        if db is not None:
            try:
                _store_snapshot(db, underlying, expiry, metrics, skew_result)
            except Exception:
                pass
    
    return metrics


def term_structure_rows(tickers: List[OptionTicker], spot: float) -> List[dict]:
    """만기별 ATM IV. atm_iv는 퍼센트, atm_iv_decimal은 분석기용."""
    grouped: Dict[str, List[OptionTicker]] = {}
    for ticker in tickers:
        if ticker.expiry:
            grouped.setdefault(ticker.expiry, []).append(ticker)
    rows = []
    for code in sort_expiries(grouped):
        group = grouped[code]
        forward = _median([ticker.forward for ticker in group]) or spot
        ivs = []
        for ticker in group:
            if ticker.iv <= 0 or not forward:
                continue
            if abs(ticker.strike - forward) < forward * 0.05:
                ivs.append(ticker.iv / 100 if ticker.iv > 1 else ticker.iv)
        if not ivs:
            continue
        decimal = float(np.mean(ivs))
        rows.append({
            'expiry': code,
            'dte': dte_days(code),
            'atm_strike': forward,
            'atm_iv': decimal * 100,
            'atm_iv_decimal': decimal,
        })
    return rows


def term_structure_shape(tickers: List[OptionTicker], spot: float) -> str:
    rows = term_structure_rows(tickers, spot)
    if len(rows) < 2:
        return ''
    expiries = [
        ExpiryData(expiry=row['expiry'], dte=row['dte'], atm_iv=row['atm_iv_decimal'], atm_strike=row['atm_strike'])
        for row in rows
    ]
    return TermStructureAnalyzer().analyze(expiries).shape.value


def create_iv_surface_3d(tickers: List, spot: float) -> go.Figure:
    """3D IV Surface 차트"""
    if not tickers:
        return go.Figure()
    
    df = pd.DataFrame([
        {
            'strike': t.strike,
            'iv': t.iv / 100 if t.iv > 1 else t.iv,
            'dte': dte_days(t.expiry) if t.expiry else 0,
            'type': t.option_type
        }
        for t in tickers if t.iv > 0
    ])
    
    if df.empty:
        return go.Figure()
    
    fig = go.Figure(data=[go.Scatter3d(
        x=df['strike'],
        y=df['dte'],
        z=df['iv'] * 100,
        mode='markers',
        marker=dict(
            size=5,
            color=df['iv'] * 100,
            colorscale='Viridis',
            showscale=True,
            colorbar=dict(title='IV %')
        ),
        text=[f"Strike: ${s:,.0f}<br>IV: {iv:.1f}%" for s, iv in zip(df['strike'], df['iv']*100)]
    )])
    
    fig.update_layout(
        title='IV Surface',
        scene=dict(
            xaxis_title='Strike',
            yaxis_title='DTE',
            zaxis_title='IV %',
            bgcolor='rgba(0,0,0,0)'
        ),
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        font=dict(color='white'),
        height=500
    )
    
    return fig


def create_volatility_smile(tickers: List, spot: float) -> go.Figure:
    """Volatility Smile 차트"""
    if not tickers:
        return go.Figure()
    
    calls = [(t.strike, t.iv) for t in tickers if t.option_type.upper() == 'C' and t.iv > 0]
    puts = [(t.strike, t.iv) for t in tickers if t.option_type.upper() == 'P' and t.iv > 0]
    
    fig = go.Figure()
    
    if calls:
        calls.sort(key=lambda x: x[0])
        fig.add_trace(go.Scatter(
            x=[c[0] for c in calls],
            y=[c[1] for c in calls],
            mode='lines+markers',
            name='Call IV',
            line=dict(color='#48bb78', width=2),
            marker=dict(size=6)
        ))
    
    if puts:
        puts.sort(key=lambda x: x[0])
        fig.add_trace(go.Scatter(
            x=[p[0] for p in puts],
            y=[p[1] for p in puts],
            mode='lines+markers',
            name='Put IV',
            line=dict(color='#f56565', width=2),
            marker=dict(size=6)
        ))
    
    fig.add_vline(x=spot, line_dash="dash", line_color="yellow", annotation_text="ATM")
    
    fig.update_layout(
        title='Volatility Smile',
        xaxis_title='Strike',
        yaxis_title='IV %',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        font=dict(color='white'),
        legend=dict(orientation='h', yanchor='bottom', y=1.02),
        height=400
    )
    
    return fig


def _mark_level(fig: go.Figure, price: float, color: str, text: str, dash: str) -> None:
    if not price or price <= 0:
        return
    fig.add_vline(x=price, line_dash=dash, line_color=color, line_width=1.5)
    fig.add_annotation(
        x=price,
        y=1,
        yref="paper",
        text=text,
        showarrow=False,
        yanchor="bottom",
        font=dict(size=11, color=color),
        bgcolor="#0e1117",
    )


def create_gex_profile(metrics: Dict, tickers: List, notes: List[dict] = None, detail: Dict = None) -> go.Figure:
    """GEX Profile 차트"""
    if not tickers:
        return go.Figure()

    spot = metrics.get('forward_price') or metrics.get('spot_price', 0)
    index_price = metrics.get('spot_price', 0)
    if detail is None:
        detail = summarize_gex(tickers, spot, index_price)
    gex_by_strike = detail["gex_by_strike"]
    strikes = sorted(gex_by_strike)
    gex_values = [gex_by_strike[strike] / 1e6 for strike in strikes]
    colors = ['#48bb78' if value > 0 else '#f56565' for value in gex_values]

    fig = go.Figure(data=[go.Bar(
        x=strikes,
        y=gex_values,
        marker_color=colors,
        hovertemplate="행사가 $%{x:,.0f}<br>GEX $%{y:.2f}M<extra></extra>",
    )])

    _mark_level(fig, index_price, "#f6e05e", "지수", "dash")
    _mark_level(fig, detail.get("put_wall") or 0, "#f56565", "풋월", "dash")
    _mark_level(fig, detail.get("call_wall") or 0, "#48bb78", "콜월", "dash")
    _mark_level(fig, detail.get("flip") or 0, "#76e4f7", "플립", "dot")
    local = detail.get("local_flip") or 0
    flip = detail.get("flip") or 0
    if local and (not flip or abs(local - flip) / max(flip, 1) > 0.01):
        _mark_level(fig, local, "#d6bcfa", "부호전환", "dot")
    levels = {strike: value / 1e6 for strike, value in gex_by_strike.items()}
    for note in notes or []:
        fig.add_annotation(
            x=note["strike"],
            y=levels.get(note["strike"], 0),
            text=note["label"],
            showarrow=True,
            arrowhead=2,
            ay=-48,
            font=dict(size=11, color="#f7fafc"),
            bgcolor="#1a1f2c",
        )

    fig.update_layout(
        title=f"GEX ${detail['gex']/1e6:+.1f}M · 양(+) ${detail['positive_gex']/1e6:.1f}M · 음(−) ${detail['negative_gex']/1e6:.1f}M",
        xaxis_title='행사가',
        yaxis_title='GEX ($M)',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        font=dict(color='white'),
        height=460,
    )
    return fig


def create_oi_distribution(metrics: Dict) -> go.Figure:
    """OI Distribution 차트"""
    pcr = metrics.get('pcr', 1.0)
    
    fig = go.Figure(go.Indicator(
        mode="gauge+number+delta",
        value=pcr,
        delta={'reference': 1.0},
        gauge={
            'axis': {'range': [0, 2]},
            'bar': {'color': "#48bb78" if pcr < 1 else "#f56565"},
            'steps': [
                {'range': [0, 0.8], 'color': "rgba(72, 187, 120, 0.3)"},
                {'range': [0.8, 1.2], 'color': "rgba(160, 174, 192, 0.3)"},
                {'range': [1.2, 2], 'color': "rgba(245, 101, 101, 0.3)"}
            ],
            'threshold': {
                'line': {'color': "white", 'width': 2},
                'thickness': 0.75,
                'value': 1.0
            }
        },
        title={'text': "Put/Call Ratio"}
    ))
    
    fig.update_layout(
        paper_bgcolor='rgba(0,0,0,0)',
        font=dict(color='white'),
        height=300
    )
    return fig


def market_brief(metrics: Dict) -> str:
    """첫 화면에서 바로 읽을 한 문단."""
    expiry = metrics.get('expiry') or '만기 없음'
    dte = metrics.get('dte', 0)
    spot = metrics.get('spot_price') or 0
    pain = metrics.get('max_pain') or 0
    gap = metrics.get('max_pain_gap') or 0
    skew = (metrics.get('skew_25d') or 0) * 100
    gex = metrics.get('gex') or 0
    pcr = metrics.get('pcr') or 0
    if not spot:
        return "시세를 아직 불러오지 못했습니다."
    if skew > 2:
        skew_text = f"풋 보험료가 콜보다 {skew:.1f}%p 높아서, 하락 쪽 보험이 더 비쌉니다."
    elif skew < -2:
        skew_text = f"콜 보험료가 풋보다 {abs(skew):.1f}%p 높아서, 상승 쪽 보험이 더 비쌉니다."
    else:
        skew_text = "콜과 풋 보험료 차이는 크지 않습니다."
    if pain:
        pain_text = f"이 만기 맥스페인은 ${pain:,.0f}로 지수보다 {gap:+.1f}%입니다."
    else:
        pain_text = "맥스페인을 계산할 미결제가 없습니다."
    if gex < 0:
        gex_text = "감마 합계는 음수라, 가격이 한쪽으로 가면 변동이 커지기 쉬운 추정입니다."
    else:
        gex_text = "감마 합계는 양수라, 가격이 한 구간에 머물기 쉬운 추정입니다."
    return (
        f"{expiry}, 만기까지 {dte}일. 지수 ${spot:,.0f}. "
        f"풋/콜 미결제 비율 {pcr:.2f}. {skew_text} {pain_text} {gex_text}"
    )


def polish_chart(fig: go.Figure, height: int = 380) -> go.Figure:
    fig.update_layout(
        paper_bgcolor="#161b22",
        plot_bgcolor="#161b22",
        font=dict(color="#e6edf3", family="Segoe UI, sans-serif", size=13),
        title=dict(font=dict(size=16, color="#f7fafc")),
        margin=dict(l=56, r=24, t=52, b=44),
        height=height,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
    )
    fig.update_xaxes(gridcolor="rgba(255,255,255,0.06)", zeroline=False, showline=False)
    fig.update_yaxes(gridcolor="rgba(255,255,255,0.06)", zeroline=False, showline=False)
    return fig


def metric_cards(cards: List[tuple]) -> str:
    cells = []
    for label, value, note in cards:
        cells.append(
            "<div class='metric-card'>"
            f"<div class='metric-label'>{label}</div>"
            f"<div class='metric-value'>{value}</div>"
            f"<div class='metric-note'>{note}</div>"
            "</div>"
        )
    return (
        "<div class='metric-grid'>"
        + "".join(cells)
        + "</div>"
    )


def create_level_map(metrics: Dict) -> go.Figure:
    """지수, 맥스페인, 콜/풋 벽을 한 축에 놓는다."""
    rows = [
        ("풋월", metrics.get('put_wall') or 0, "#f56565"),
        ("감마 플립", metrics.get('zero_gamma') or 0, "#76e4f7"),
        ("지수", metrics.get('spot_price') or 0, "#f6e05e"),
        ("맥스페인", metrics.get('max_pain') or 0, "#63b3ed"),
        ("콜월", metrics.get('call_wall') or 0, "#48bb78"),
    ]
    rows = [row for row in rows if row[1] > 0]
    rows.sort(key=lambda row: row[1])
    fig = go.Figure()
    for index, (name, price, color) in enumerate(rows):
        text_side = 'middle left' if index == len(rows) - 1 else 'middle right'
        fig.add_trace(go.Scatter(
            x=[price],
            y=[name],
            mode='markers+text',
            marker=dict(size=18, color=color, line=dict(width=0)),
            text=[f"${price:,.0f}"],
            textposition=text_side,
            name=name,
            hovertemplate=f"{name}: $%{{x:,.0f}}<extra></extra>",
        ))
    fig.update_layout(
        title='가격 위치',
        xaxis_title='',
        yaxis_title='',
        showlegend=False,
    )
    fig = polish_chart(fig, height=360)
    fig.update_layout(margin=dict(l=78, r=96, t=52, b=36))
    return fig


SIGNAL_TEXT = {
    "pcr_extreme_high": ("풋 미결제가 많습니다", "풋/콜이 1.5를 넘으면 하락 보험 수요가 큰 상태로 보고, 반등 쪽을 신호에 넣습니다."),
    "pcr_extreme_low": ("콜 미결제가 많습니다", "풋/콜이 0.5보다 낮으면 상승 쪽에 쏠린 상태로 보고, 되돌림 쪽을 신호에 넣습니다."),
    "skew_extreme_fear": ("풋 보험료가 이례적으로 비쌉니다", "스큐가 과거보다 높습니다. 역발상으로 롱 쪽에 둡니다."),
    "skew_extreme_greed": ("콜 보험료가 이례적으로 비쌉니다", "스큐가 과거보다 낮습니다. 역발상으로 숏 쪽에 둡니다."),
    "term_backwardation": ("가까운 만기가 더 비쌉니다", "짧은 만기 변동성이 먼 만기보다 높으면 당장 불안이 반영된 상태입니다."),
    "max_pain_convergence": ("만기가 가깝고 맥스페인과 벌어져 있습니다", "만기 3일 안에서 지수와 맥스페인이 5% 이상 차이 나면 그 가격 쪽을 신호에 넣습니다."),
    "gex_flip_negative": ("감마 부호가 음수로 바뀌었습니다", "가격이 한쪽으로 움직일 때 변동이 커지기 쉬운 쪽으로 본 신호입니다."),
    "gex_flip_positive": ("감마 부호가 양수로 바뀌었습니다", "가격이 한 구간에 머물기 쉬운 쪽으로 본 신호입니다."),
    "iv_crush_alert": ("변동성이 과거보다 높습니다", "보험료가 이미 비싼 구간이라 이후 변동성 하락을 경계합니다."),
    "unusual_activity": ("거래나 미결제가 급했습니다", "평소보다 포지션이 몰린 계약이 있다는 신호입니다."),
}

DIRECTION_TEXT = {
    "long": "롱",
    "short": "숏",
    "neutral": "방향 없음",
    "vol_up": "변동성 확대",
    "vol_down": "변동성 축소",
}


def _quotes(tickers: List[OptionTicker], underlying: str, index_price: float) -> List[ContractQuote]:
    quotes = []
    for ticker in tickers:
        quotes.append(ContractQuote(
            instrument=ticker.symbol,
            underlying=underlying.upper(),
            expiry=ticker.expiry,
            strike=ticker.strike,
            option_type=ticker.option_type,
            volume=ticker.volume_24h or 0,
            open_interest=ticker.open_interest or 0,
            mark_price=ticker.mark_price or 0,
            index_price=index_price,
            dte=dte_days(ticker.expiry) if ticker.expiry else 0,
        ))
    return quotes


@st.cache_data(ttl=600, show_spinner=False)
def fetch_trade_stats(instruments: tuple, start_ms: int) -> dict:
    """Recent public prints for the contracts that already cleared the book screen."""
    end_ms = int(time.time() * 1000)
    stats = {}
    for name in instruments:
        trades = []
        cursor = start_ms
        try:
            for _ in range(2):
                result = DeribitAPI.call("public/get_last_trades_by_instrument_and_time", {
                    "instrument_name": name,
                    "start_timestamp": cursor,
                    "end_timestamp": end_ms,
                    "count": 1000,
                    "sorting": "asc",
                })
                batch = result.get("trades") or []
                trades.extend(batch)
                if not result.get("has_more") or not batch:
                    break
                cursor = int(batch[-1]["timestamp"]) + 1
        except Exception:
            continue
        if trades:
            stats[name] = summarize_trades(trades)
    return stats


def prepare_flow(underlying: str, tickers: List[OptionTicker], index_price: float) -> Dict:
    quotes = _quotes(tickers, underlying, index_price)
    db = HistoryDB()
    now = datetime.now()
    prior_pack = db.open_interest_before(underlying, now - timedelta(hours=CONFIRM_HOURS))
    if prior_pack is None:
        prior_pack = db.open_interest_before(underlying, now - timedelta(minutes=30))
    snapshot_time = datetime.fromisoformat(prior_pack["timestamp"]) if prior_pack else None
    prior_oi = prior_pack["oi"] if prior_pack else {}
    draft = scan_chain(quotes, prior_oi, {}, index_price)
    start_ms = int((now - timedelta(hours=24)).timestamp() * 1000)
    start_ms -= start_ms % (10 * 60 * 1000)
    names = tuple(instruments_for_trades(draft))
    stats = fetch_trade_stats(names, start_ms) if names else {}
    rows = scan_chain(quotes, prior_oi, stats, index_price)
    db.save_contract_snapshot(underlying, [
        {
            "instrument": quote.instrument,
            "expiry": quote.expiry,
            "strike": quote.strike,
            "option_type": quote.option_type,
            "open_interest": quote.open_interest,
            "volume": quote.volume,
            "mark_price": quote.mark_price,
            "index_price": quote.index_price,
        }
        for quote in quotes
        if quote.open_interest > 0 or quote.volume > 0
    ], now)
    saved = {item["instrument"]: item for item in db.list_flows(underlying)}
    for row in rows:
        existing = saved.get(row["instrument"])
        if row["label"] == "1차 통과":
            reopen = False
            if existing and existing["status"] in ("confirmed", "dropped"):
                reopen = now - datetime.fromisoformat(existing["last_seen"]) > timedelta(hours=36)
            tracked = status_for_ledger(row, None if reopen else existing, snapshot_time, now)
            saved[row["instrument"]] = db.upsert_flow(tracked, now)
        elif existing and existing["status"] == "pending":
            tracked = dict(row)
            tracked["ledger_status"] = "dropped"
            tracked["ledger_note"] = row["label"]
            saved[row["instrument"]] = db.upsert_flow(tracked, now)
    return {
        "rows": rows,
        "prior_time": snapshot_time,
        "fetched": len(stats),
        "ledger": db.list_flows(underlying),
    }


def _pct(value: Optional[float]) -> str:
    if value is None:
        return "—"
    pct = value * 100
    if abs(pct) < 10:
        return f"{pct:.1f}%"
    return f"{pct:.0f}%"


def _usd(value: float) -> str:
    if value >= 1_000_000:
        return f"${value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"${value / 1_000:.0f}K"
    return f"${value:,.0f}"


def _flow_table(rows: List[dict]) -> pd.DataFrame:
    visible = [row for row in rows if row["label"] != "규모 미달"][:20]
    frame = []
    for row in visible:
        kind = "풋" if row["option_type"].upper() == "P" else "콜"
        multiple = "기존 0" if row["vol_oi"] is None else f"{row['vol_oi']:.1f}배"
        if row["baseline_source"] != "snapshot" and row["vol_oi"] is not None:
            multiple += " · 현재 기준"
        frame.append({
            "계약": f"{row['expiry']} {row['strike']:,.0f} {kind}",
            "상태": row["label"],
            "점수": row["score"],
            "거래량÷미결제": multiple,
            "프리미엄": _usd(row["premium_usd"]),
            "비중": _pct(row["premium_share"]),
            "매수 체결": _pct(row["buy_ratio"]),
            "매도 체결": _pct(row["sell_ratio"]),
            "연속 체결": _pct(row["burst_ratio"]),
            "콤보": _pct(row["combo_ratio"]) if row["trade_count"] else "—",
            "여러 다리": _pct(row["multi_leg_ratio"]) if row["trade_count"] else "—",
            "외가격": _pct(row["otm"]),
            "DTE": row["dte"],
        })
    return pd.DataFrame(frame)


def _reason_table(row: dict, confirmation: str = "") -> pd.DataFrame:
    kind = "풋" if row["option_type"].upper() == "P" else "콜"
    if row["side"] == "buy":
        side = f"매도호가를 물어 삼 {_pct(row['buy_ratio'])}"
        side_why = "테이커가 가격을 올려 산 비중입니다. 데리빗 체결 direction=buy 입니다."
    elif row["side"] == "sell":
        side = f"매수호가에 눌러 팜 {_pct(row['sell_ratio'])}"
        side_why = "테이커가 가격을 내려 판 비중입니다."
    else:
        side = "아직 체결을 가져오지 않음"
        side_why = "거래량 상위 계약만 공개 체결을 읽습니다."
    multiple = "기존 미결제 0" if row["vol_oi"] is None else f"{row['volume']:.4g} ÷ {row['oi_baseline']:.4g} = {row['vol_oi']:.1f}배"
    if row["baseline_source"] != "snapshot":
        multiple += " (이전 스냅샷 없음, 현재 미결제로 나눔)"
    growth = "장부에서 확인 전"
    rows = [
        ("거래량 ÷ 기존 미결제", multiple, "기존 포지션을 정리하는 양보다 크면 새 포지션일 수 있습니다. 5배 이상, 강한 신호는 20배 이상."),
        ("프리미엄", _usd(row["premium_usd"]), f"24시간 거래량 × 마크 × 지수. {row['underlying']} 기준선은 {_usd(premium_floor(row['underlying']))}."),
        ("하루 프리미엄 비중", _pct(row["premium_share"]), "이 계약이 오늘 이 기초자산 옵션 프리미엄에서 차지하는 몫. 3% 이상을 봅니다."),
        ("체결 쪽", side, side_why),
        ("연속 체결", _pct(row["burst_ratio"]), "다른 거래소 스윕은 보이지 않습니다. 이 거래소에서 2초 안에 같은 방향으로 3건 이상 이어진 비중입니다."),
        ("콤보 · 여러 다리", f"콤보 {_pct(row['combo_ratio']) if row['trade_count'] else '—'}, 다리 2개 이상 {_pct(row['multi_leg_ratio']) if row['trade_count'] else '—'}", "묶음 비중이 높으면 스프레드일 수 있어 감점합니다. 블록 자체는 감점하지 않습니다."),
        ("외가격 · 만기", f"{_pct(row['otm'])} 외가격, {row['dte']}일, {kind}", "7일~6개월, 외가격 3~30%만 단독 방향 후보입니다. 0~6일과 깊은 내가격은 제외합니다."),
        ("미결제 확인", confirmation or growth, f"거래량만으로는 신규인지 청산인지 모릅니다. {CONFIRM_HOURS}시간 뒤 미결제가 당시 거래량의 50% 이상 늘면 확인입니다."),
    ]
    return pd.DataFrame(rows, columns=["기준", "값", "왜 중요한가"])


def render_flow_tab(flow: Dict, expiry: Optional[str]) -> None:
    st.caption(
        "공개 시세와 공개 체결만 사용합니다. API 키는 쓰지 않습니다. "
        "커버드콜처럼 현물을 들고 있는 헤지인지는 알 수 없고, 다른 거래소 스윕도 없습니다."
    )
    prior = flow.get("prior_time")
    if prior:
        age = datetime.now() - prior
        hours = age.total_seconds() / 3600
        st.caption(f"기존 미결제 기준: {prior.strftime('%m-%d %H:%M')} ({hours:.1f}시간 전). 체결 표본 {flow.get('fetched', 0)}개 계약.")
    else:
        st.caption("아직 이전 미결제 스냅샷이 없습니다. 배수는 현재 미결제 기준이고, 신규 여부는 다음 확인 때 가려집니다.")
    rows = flow.get("rows") or []
    featured = next((row for row in rows if row["label"] == "1차 통과"), None)
    if featured is None:
        featured = next((row for row in rows if str(row["label"]).startswith("1차")), None)
    if featured is None:
        featured = next((row for row in rows if row["label"] != "규모 미달"), None)
    if featured:
        st.subheader(f"{featured['instrument']} · {featured['label']}")
        match = next((item for item in flow.get("ledger") or [] if item["instrument"] == featured["instrument"]), None)
        confirmation = ""
        if match:
            status_name = {"pending": "확인 대기", "confirmed": "확인됨", "dropped": "탈락"}
            confirmation = f"{status_name.get(match['status'], match['status'])}. {match.get('note') or ''}"
        st.dataframe(_reason_table(featured, confirmation), use_container_width=True, hide_index=True)
        if featured["breakeven"]:
            st.caption(
                f"마크 기준 손익분기 지수 ${featured['breakeven']:,.0f}. "
                "역옵션은 프리미엄이 코인 단위라 지수로 환산한 값입니다."
            )
    else:
        st.info("오늘 기준을 넘긴 계약이 없습니다.")
    table = _flow_table(rows)
    if not table.empty:
        st.subheader("스캔")
        st.dataframe(table, use_container_width=True, hide_index=True)
    same_expiry = [row for row in rows if row["expiry"] == expiry and row["label"] != "규모 미달"][:5]
    if same_expiry:
        st.caption("선택한 만기에서 규모가 있는 계약은 GEX 막대에 같이 표시합니다.")
    st.subheader("장부")
    ledger = flow.get("ledger") or []
    if not ledger:
        st.caption("1차 후보가 나오면 여기에 남고, 미결제가 실제로 늘었는지 다음 확인에서 올리거나 탈락시킵니다.")
        return
    status_name = {"pending": "확인 대기", "confirmed": "확인됨", "dropped": "탈락"}
    board = pd.DataFrame([
        {
            "계약": item["instrument"],
            "상태": status_name.get(item["status"], item["status"]),
            "방향": "매수" if item.get("side") == "buy" else "매도" if item.get("side") == "sell" else "—",
            "당시 미결제": item.get("oi_at_scan"),
            "최근 미결제": item.get("oi_latest"),
            "당시 거래량": item.get("volume_at_scan"),
            "프리미엄": _usd(item.get("premium_usd") or 0),
            "손익분기": f"${item['breakeven']:,.0f}" if item.get("breakeven") else "—",
            "메모": item.get("note") or "",
        }
        for item in ledger
    ])
    st.dataframe(board, use_container_width=True, hide_index=True)


def _price_gap(price: float, spot: float) -> Optional[float]:
    if not price or not spot:
        return None
    return (price - spot) / spot * 100


def _signed_pct(value: Optional[float]) -> str:
    if value is None:
        return "—"
    return f"{value:+.1f}%"


def gex_level_frame(detail: Dict) -> pd.DataFrame:
    spot = detail.get("spot") or 0
    side = detail.get("flip_side") or ""
    if side == "위":
        flip_why = "지수가 플립보다 위입니다. 누적 감마가 양(+)인 쪽이라, 가격이 벌어지면 되돌리는 헤지에 가깝습니다."
    elif side == "아래":
        flip_why = "지수가 플립보다 아래입니다. 누적 감마가 음(−)인 쪽이라, 한쪽으로 가면 그 방향을 키우는 헤지에 가깝습니다."
    elif detail.get("flip"):
        flip_why = "지수가 플립 근처입니다."
    else:
        flip_why = "이 만기는 누적 감마 부호가 바뀌지 않습니다."
    specs = [
        ("2차 풋월", detail.get("put_wall_2") or 0, detail.get("put_wall_2_oi") or 0, "풋 미결제가 두 번째로 많은 행사가입니다."),
        ("풋월", detail.get("put_wall") or 0, detail.get("put_wall_oi") or 0, "풋 미결제가 가장 많습니다. 하락이 이 행사가에 닿으면 숏 풋 헤지가 매수로 붙기 쉬운 자리입니다."),
        ("감마 플립", detail.get("flip") or 0, 0, flip_why),
        ("가까운 부호전환", detail.get("local_flip") or 0, 0, "행사가별 막대 부호가 지수에 가장 가깝게 바뀌는 가격입니다."),
        ("지수", spot, 0, "지금 기초자산 가격입니다."),
        ("콜월", detail.get("call_wall") or 0, detail.get("call_wall_oi") or 0, "콜 미결제가 가장 많습니다. 상승이 이 행사가에 닿으면 숏 콜 헤지가 매도로 붙기 쉬운 자리입니다."),
        ("2차 콜월", detail.get("call_wall_2") or 0, detail.get("call_wall_2_oi") or 0, "콜 미결제가 두 번째로 많은 행사가입니다."),
        ("최대 양(+) 감마", detail.get("max_pos_strike") or 0, 0, "이 행사가의 양(+) 감마가 가장 큽니다."),
        ("최대 음(−) 감마", detail.get("max_neg_strike") or 0, 0, "이 행사가의 음(−) 감마가 가장 큽니다."),
    ]
    rows = []
    seen = set()
    for name, price, oi, why in specs:
        if not price:
            continue
        if name != "지수" and price in seen:
            continue
        if name != "지수":
            seen.add(price)
        rows.append({
            "레벨": name,
            "가격": f"${price:,.0f}",
            "지수 대비": "0.0%" if name == "지수" else _signed_pct(_price_gap(price, spot)),
            "미결제": f"{oi:,.2f}" if oi else "—",
            "의미": why,
        })
    return pd.DataFrame(rows)


def gex_strike_frame(detail: Dict) -> pd.DataFrame:
    spot = detail.get("spot") or 0
    strikes = set(detail.get("call_oi") or {}) | set(detail.get("put_oi") or {}) | set(detail.get("gex_by_strike") or {})
    marked = {
        detail.get("call_wall"): "콜월",
        detail.get("call_wall_2"): "2차 콜월",
        detail.get("put_wall"): "풋월",
        detail.get("put_wall_2"): "2차 풋월",
        detail.get("max_pos_strike"): "최대 양감마",
        detail.get("max_neg_strike"): "최대 음감마",
    }
    rows = []
    for strike in sorted(price for price in strikes if price):
        outside = bool(spot) and abs(strike - spot) / spot > 0.12
        if outside and strike not in marked:
            continue
        tags = []
        for price, label in marked.items():
            if price and abs(strike - price) < 0.5:
                tags.append(label)
        if spot and abs(strike - spot) / spot <= 0.005:
            tags.append("지수 근처")
        gex = (detail.get("gex_by_strike") or {}).get(strike, 0.0)
        rows.append({
            "행사가": f"${strike:,.0f}",
            "콜 미결제": (detail.get("call_oi") or {}).get(strike, 0.0),
            "풋 미결제": (detail.get("put_oi") or {}).get(strike, 0.0),
            "GEX": f"${gex / 1e6:+.2f}M",
            "표시": ", ".join(tags),
        })
    return pd.DataFrame(rows)


# === Main App ===

def main():
    col1, col2, col3 = st.columns([3, 1, 1])
    with col1:
        st.title("📊 Deribit Options Analysis")
    with col2:
        underlying = st.selectbox("Asset", ["BTC", "ETH"], key="asset_select")
    with col3:
        if st.button("🔄 Refresh"):
            st.session_state.data_cache = {}
            st.rerun()

    status_col1, status_col2, status_col3 = st.columns(3)
    with status_col1:
        if st.session_state.last_update:
            st.caption(f"🕐 Last Update: {st.session_state.last_update.strftime('%H:%M:%S')}")
    with status_col2:
        st.caption("🟢 Connected")

    st.divider()

    with st.spinner("데이터 로딩 중..."):
        try:
            cached = st.session_state.data_cache
            if cached.get('underlying') != underlying or not cached.get('tickers'):
                data = fetch_market_data(underlying)
                data['underlying'] = underlying
                st.session_state.data_cache = data
                st.session_state.last_update = datetime.now()
            else:
                data = cached
        except Exception as e:
            st.error(f"Error: {e}")
            data = {}

    expirations = data.get('expirations') or []
    preferred = 0
    for index, code in enumerate(expirations):
        if dte_days(code) >= 7:
            preferred = index
            break
    expiry = st.selectbox("Expiry", expirations, index=preferred, key="expiry_select") if expirations else None
    metrics = calculate_metrics(data, underlying, expiry) if data.get('tickers') else {'underlying': underlying}
    selected_tickers = tickers_for_expiry(data.get('tickers', []), expiry)
    flow = prepare_flow(underlying, data.get('tickers') or [], data.get('index_price') or 0) if data.get('tickers') else {"rows": [], "ledger": []}
    flow_marks = gex_notes(flow.get("rows") or [], expiry or "")
    st.caption(
        f"Public {public_api_url(os.getenv('DERIBIT_ENV', 'production'))} · "
        f"만기 {expiry or '-'} · DTE {metrics.get('dte', 0)}"
    )

    peg_render = None
    equity_render = None
    settings = load_config()
    if (settings.get("STABLEPEG") or {}).get("enabled"):
        try:
            from stablepeg.panel import render_collateral, render_deviation
            peg_render = (render_deviation, render_collateral)
        except Exception as exc:
            peg_render = exc
    if (settings.get("EQUITY_GEX") or {}).get("enabled"):
        try:
            from equitygex.panel import render_equity_gex
            equity_render = render_equity_gex
        except Exception as exc:
            equity_render = exc
    tab_names = [
        "한눈에",
        "이상 거래",
        "📊 Overview",
        "🔥 Greeks & GEX",
        "📈 Term Structure",
        "📉 Skew Analysis",
        "📊 Open Interest",
        "🚨 Signals",
    ]
    if peg_render:
        tab_names += ["스테이블 괴리", "스테이블 담보"]
    if equity_render:
        tab_names.append("주식·ETF GEX")
    opened = st.tabs(tab_names)
    glance, flow_tab, tab1, tab2, tab3, tab4, tab5, tab6 = opened[:8]

    with glance:
        st.markdown(f'<div class="summary-box">{market_brief(metrics)}</div>', unsafe_allow_html=True)
        m1, m2, m3, m4 = st.columns(4)
        with m1:
            spot = metrics.get('spot_price', 0)
            st.metric("지수", f"${spot:,.0f}")
            st.caption("지금 기초자산 가격")
        with m2:
            atm_iv = metrics.get('atm_iv', 0) * 100
            st.metric("등가격 변동성", f"{atm_iv:.1f}%")
            st.caption("행사가가 지수에 가까운 옵션의 보험료")
        with m3:
            skew = metrics.get('skew_25d', 0) * 100
            st.metric("풋−콜 스큐", f"{skew:+.1f}%p")
            st.caption("양수면 하락 보험이 더 비쌈")
        with m4:
            max_pain = metrics.get('max_pain', 0)
            gap = metrics.get('max_pain_gap', 0)
            st.metric("맥스페인", f"${max_pain:,.0f}", delta=f"{gap:+.1f}%")
            st.caption("이 만기에서 옵션 매수자 손실이 가장 큰 가격")
        st.plotly_chart(create_level_map(metrics), use_container_width=True, key="glance_levels")
        st.plotly_chart(create_volatility_smile(selected_tickers, metrics.get('spot_price', 0)), use_container_width=True, key="glance_smile")
        st.caption("빨간 선이 초록 선보다 위에 있으면, 같은 거리에서 풋이 더 비쌉니다.")
        passed = [row for row in flow.get("rows") or [] if row["label"] == "1차 통과"]
        if passed:
            top = passed[0]
            st.caption(f"이상 거래 1차 통과 {len(passed)}개. 맨 위는 {top['instrument']}, 점수 {top['score']:.0f}.")

    with flow_tab:
        render_flow_tab(flow, expiry)

    with tab1:
        m1, m2, m3, m4, m5 = st.columns(5)

        with m1:
            spot = metrics.get('spot_price', 0)
            st.metric("Spot Price", f"${spot:,.0f}")

        with m2:
            atm_iv = metrics.get('atm_iv', 0) * 100
            st.metric("ATM IV", f"{atm_iv:.1f}%")

        with m3:
            skew = metrics.get('skew_25d', 0) * 100
            st.metric("25D Skew", f"{skew:+.2f}%")

        with m4:
            gex = metrics.get('gex', 0) / 1e6
            st.metric("GEX", f"${gex:+.1f}M")

        with m5:
            max_pain = metrics.get('max_pain', 0)
            st.metric("Max Pain", f"${max_pain:,.0f}")

        st.divider()

        col1, col2 = st.columns(2)

        with col1:
            spot = metrics.get('spot_price', 100000)
            fig_surface = create_iv_surface_3d(data.get('tickers', []), spot)
            st.plotly_chart(fig_surface, use_container_width=True, key="overview_surface")

        with col2:
            fig_smile = create_volatility_smile(selected_tickers, spot)
            st.plotly_chart(fig_smile, use_container_width=True, key="overview_smile")

        regime_detector = RegimeDetector()
        regime_metrics = {
            'iv_percentile': metrics['iv_percentile'] if metrics.get('iv_percentile') is not None else 50,
            'skew_zscore': metrics.get('skew_zscore', 0),
            'risk_reversal': metrics.get('risk_reversal', 0),
            'gex': metrics.get('gex', 0),
            'dex': metrics.get('dex', 0),
            'pcr': metrics.get('pcr', 1),
            'term_structure': metrics.get('term_structure') or '',
            'max_pain_gap': metrics.get('max_pain_gap', 0),
        }
        regime = regime_detector.detect(regime_metrics)

        st.subheader(f"📊 Market Regime: {regime.regime.value.upper()}")
        st.progress(min(1.0, (regime.cds + 100) / 200), text=f"CDS: {regime.cds:+.0f}")
        st.caption(regime.description)

    with tab2:
        spot_ref = metrics.get('forward_price') or metrics.get('spot_price', 0)
        gex_detail = summarize_gex(selected_tickers, spot_ref, metrics.get('spot_price') or 0) if selected_tickers else {}
        st.subheader("GEX")
        if gex_detail:
            g1, g2, g3, g4 = st.columns(4)
            flip = gex_detail.get("flip") or 0
            g1.metric(
                "감마 플립",
                f"${flip:,.0f}" if flip else "없음",
                delta=_signed_pct(gex_detail.get("flip_gap_pct")) if flip else None,
            )
            side = gex_detail.get("flip_side")
            g1.caption("지수보다 " + side if side else "누적 감마 부호가 바뀌지 않음")
            g2.metric(
                "콜월",
                f"${gex_detail.get('call_wall', 0):,.0f}",
                delta=_signed_pct(gex_detail.get("call_wall_gap_pct")),
            )
            g2.caption(f"콜 미결제 {gex_detail.get('call_wall_oi', 0):,.2f}")
            g3.metric(
                "풋월",
                f"${gex_detail.get('put_wall', 0):,.0f}",
                delta=_signed_pct(gex_detail.get("put_wall_gap_pct")),
            )
            g3.caption(f"풋 미결제 {gex_detail.get('put_wall_oi', 0):,.2f}")
            g4.metric("순 GEX", f"${gex_detail.get('gex', 0) / 1e6:+.1f}M")
            g4.caption(
                f"양(+) ${abs(gex_detail.get('positive_gex', 0)) / 1e6:.1f}M · "
                f"음(−) ${abs(gex_detail.get('negative_gex', 0)) / 1e6:.1f}M · "
                f"DEX ${gex_detail.get('dex', 0) / 1e6:+.1f}M"
            )
            fig_gex = create_gex_profile(metrics, selected_tickers, flow_marks, gex_detail)
            st.plotly_chart(fig_gex, use_container_width=True, key="gex_profile")
            st.dataframe(gex_level_frame(gex_detail), use_container_width=True, hide_index=True)
            st.dataframe(gex_strike_frame(gex_detail), use_container_width=True, hide_index=True)
            st.caption(
                "플립은 낮은 행사가부터 더한 누적 GEX가 부호를 바꾸는 가격입니다. "
                "콜 미결제는 음(−) 감마, 풋 미결제는 양(+) 감마로 넣습니다. "
                "감마는 거래소 그릭스가 아니라 이 만기 mark IV의 Black-76 추정치입니다. "
                "표의 미결제는 코인 단위입니다."
            )
            if flow_marks:
                st.caption("막대 위 문구는 이 만기에서 거래량이 몰린 계약입니다.")
        else:
            st.info("이 만기의 GEX를 계산할 계약이 없습니다.")

    with tab3:
        st.subheader("📈 ATM IV Term Structure")
        tickers = data.get('tickers', [])
        spot = metrics.get('spot_price', 100000)
        term_data = term_structure_rows(tickers, spot) if tickers else []
        if term_data:
            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=[d['expiry'] for d in term_data],
                y=[d['atm_iv'] for d in term_data],
                mode='lines+markers',
                line=dict(color='#48bb78', width=3),
                marker=dict(size=10),
                fill='tozeroy',
                fillcolor='rgba(72, 187, 120, 0.2)'
            ))
            fig.update_layout(
                title='ATM IV by Expiration',
                xaxis_title='Expiration',
                yaxis_title='ATM IV %',
                paper_bgcolor='rgba(0,0,0,0)',
                plot_bgcolor='rgba(0,0,0,0)',
                font=dict(color='white'),
                height=400
            )
            st.plotly_chart(fig, use_container_width=True, key="term_structure")
            front_iv = term_data[0]['atm_iv']
            back_iv = term_data[-1]['atm_iv']
            spread = back_iv - front_iv
            col1, col2 = st.columns(2)
            with col1:
                st.metric("Front IV", f"{front_iv:.1f}%")
                st.metric("Back IV", f"{back_iv:.1f}%")
                st.metric("Spread", f"{spread:+.1f}%")
            with col2:
                if spread > 0:
                    st.success("✅ Contango (정상): 장기 IV > 단기 IV")
                elif spread < -2:
                    st.warning("⚠️ Backwardation (역전): 단기 불안 시그널")
                else:
                    st.info("➡️ Flat: 평탄한 기간구조")
        else:
            st.info("만기 데이터를 불러올 수 없습니다.")

    with tab4:
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("📉 Skew Metrics")
            st.metric("25D Skew", f"{metrics.get('skew_25d', 0)*100:+.2f}%")
            st.metric("Risk Reversal", f"{metrics.get('risk_reversal', 0)*100:+.2f}%")
            st.metric("Butterfly", f"{metrics.get('butterfly', 0)*100:.2f}%")
            st.metric("Z-Score", f"{metrics.get('skew_zscore', 0):+.2f}")
            st.caption(f"같은 만기 스냅샷 {metrics.get('skew_samples', 0)}개. 2개 이상부터 Z-score를 계산합니다.")
        with col2:
            st.subheader("🎯 Sentiment")
            sentiment = metrics.get('sentiment', 'neutral')
            if 'fear' in sentiment.lower():
                st.error(f"😨 {sentiment.upper()}")
            elif 'greed' in sentiment.lower():
                st.success(f"🤑 {sentiment.upper()}")
            else:
                st.info(f"😐 {sentiment.upper()}")

    with tab5:
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("📊 P/C Ratio")
            st.plotly_chart(create_oi_distribution(metrics), use_container_width=True, key="oi_gauge")
        with col2:
            st.subheader("📍 Max Pain")
            max_pain = metrics.get('max_pain', 0)
            spot = metrics.get('spot_price', 0)
            gap = (max_pain - spot) / spot * 100 if spot > 0 else 0
            st.metric("Max Pain", f"${max_pain:,.0f}")
            st.metric("Distance from Spot", f"{gap:+.1f}%")
            st.subheader("🧱 Walls")
            st.metric("Call Wall", f"${metrics.get('call_wall', 0):,.0f}")
            st.metric("Put Wall", f"${metrics.get('put_wall', 0):,.0f}")

    with tab6:
        st.subheader("🚨 Active Signals")
        st.markdown("### 📊 Current Market Metrics")
        m1, m2, m3, m4, m5 = st.columns(5)
        with m1:
            pcr_val = metrics.get('pcr', 1)
            pcr_color = "🔴" if pcr_val < 0.5 else "🟢" if pcr_val > 1.5 else "⚪"
            st.metric("P/C Ratio", f"{pcr_val:.2f}", delta=f"{pcr_color} {'Low' if pcr_val < 0.5 else 'High' if pcr_val > 1.5 else 'Normal'}")
        with m2:
            skew_z = metrics.get('skew_zscore', 0)
            skew_color = "🟢" if skew_z > 2 else "🔴" if skew_z < -2 else "⚪"
            st.metric("Skew Z-Score", f"{skew_z:+.2f}", delta=f"{skew_color} {'Fear' if skew_z > 2 else 'Greed' if skew_z < -2 else 'Normal'}")
        with m3:
            gex_val = metrics.get('gex', 0) / 1e6
            gex_color = "🔴" if gex_val < 0 else "🟢"
            st.metric("GEX", f"${gex_val:+.1f}M", delta=f"{gex_color} {'Negative' if gex_val < 0 else 'Positive'}")
        with m4:
            atm_iv = metrics.get('atm_iv', 0) * 100
            st.metric("ATM IV", f"{atm_iv:.1f}%")
        with m5:
            spot = metrics.get('spot_price', 0)
            max_pain = metrics.get('max_pain', 0)
            gap = metrics.get('max_pain_gap', 0)
            st.metric("Max Pain Gap", f"{gap:+.1f}%")

        st.divider()
        generator = SignalGenerator()
        iv_percentile = metrics.get('iv_percentile')
        signal_metrics = {
            'underlying': underlying,
            'skew_zscore': metrics.get('skew_zscore', 0),
            'gex': metrics.get('gex', 0),
            'pcr': metrics.get('pcr', 1),
            'term_structure': metrics.get('term_structure') or '',
            'dte': metrics.get('dte', 999),
            'max_pain_gap': gap,
            'max_pain': max_pain,
            'iv_percentile': iv_percentile if iv_percentile is not None else 0,
            'oi_change_ratio': 1.0,
            'volume_ratio': 1.0,
        }
        signals = generator.evaluate_all(signal_metrics)
        if signals:
            for sig in signals:
                emoji = "🟢" if sig.signal_type == SignalType.LONG else "🔴" if sig.signal_type == SignalType.SHORT else "⚪"
                with st.expander(f"{emoji} {sig.source.value} ({sig.confidence:.0%})", expanded=True):
                    st.markdown(f"**📝 Reason:** {sig.reason}")
                    st.markdown(f"**💡 Action:** {sig.suggested_action}")
                    st.markdown(f"**📅 Expiry:** {sig.expiry_suggestion}")
        else:
            st.info("현재 활성화된 시그널이 없습니다.")

        composite = generator.get_composite_signal(signals)
        if composite:
            st.subheader("📊 Composite Signal")
            direction = composite.signal_type.value.upper()
            color = "#48bb78" if composite.signal_type == SignalType.LONG else "#f56565"
            st.markdown(
                f"<div style='border: 2px solid {color}; border-radius: 16px; padding: 24px; text-align: center;'>"
                f"<h1 style='color: {color}; margin: 0;'>{direction}</h1>"
                f"<p style='color: white; font-size: 1.4em;'>{composite.confidence:.0%} Confidence</p></div>",
                unsafe_allow_html=True,
            )
            st.markdown(f"- **Active Signals:** {len(signals)}")
            st.markdown(f"- **Sources:** {', '.join(s.source.value for s in signals)}")
            st.markdown(f"- P/C Ratio: **{metrics.get('pcr', 1):.2f}**")
            st.markdown(f"- Skew Z: **{metrics.get('skew_zscore', 0):+.2f}**")
            st.markdown(f"- GEX: **${metrics.get('gex', 0)/1e6:+.1f}M**")

    if isinstance(peg_render, tuple):
        with opened[8]:
            peg_render[0]()
        with opened[9]:
            peg_render[1]()
    elif peg_render:
        with opened[8]:
            st.error(f"stablepeg 모듈을 열지 못했습니다: {peg_render}")
        with opened[9]:
            st.error(f"stablepeg 모듈을 열지 못했습니다: {peg_render}")
    if equity_render:
        with opened[len(tab_names) - 1]:
            if callable(equity_render):
                equity_render()
            else:
                st.error(f"equitygex 모듈을 열지 못했습니다: {equity_render}")

if __name__ == "__main__":
    main()
