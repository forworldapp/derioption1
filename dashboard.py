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
import requests
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import yaml
from pathlib import Path

# Core imports
from core.greeks_engine import GreeksEngine
from core.max_pain import MaxPainCalculator
from core.skew_analyzer import SkewAnalyzer
from core.regime_detector import RegimeDetector
from core.term_structure import TermStructureAnalyzer, ExpiryData
from core.history_db import HistoryDB
from core.base_connector import OptionTicker
from signals.signal_generator import SignalGenerator, SignalType


# === Page Config ===

st.set_page_config(
    page_title="Deribit Options Analysis",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)


# === Custom CSS ===

st.markdown("""
<style>
    /* Dark theme enhancements */
    .stApp {
        background-color: #0e1117;
    }
    
    /* Metric cards */
    .metric-card {
        background: linear-gradient(135deg, #1a1f2c 0%, #2d3748 100%);
        border-radius: 12px;
        padding: 20px;
        border: 1px solid #3d4852;
        margin-bottom: 10px;
    }
    
    .metric-value {
        font-size: 2em;
        font-weight: bold;
        color: #fff;
    }
    
    .metric-label {
        font-size: 0.9em;
        color: #a0aec0;
        margin-bottom: 5px;
    }
    
    .metric-delta-positive {
        color: #48bb78;
    }
    
    .metric-delta-negative {
        color: #f56565;
    }
    
    /* Signal badges */
    .signal-long {
        background-color: #48bb78;
        color: white;
        padding: 4px 12px;
        border-radius: 20px;
        font-weight: bold;
    }
    
    .signal-short {
        background-color: #f56565;
        color: white;
        padding: 4px 12px;
        border-radius: 20px;
        font-weight: bold;
    }
    
    .signal-neutral {
        background-color: #718096;
        color: white;
        padding: 4px 12px;
        border-radius: 20px;
    }
    
    /* Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
    }
    
    .stTabs [data-baseweb="tab"] {
        background-color: #1a1f2c;
        border-radius: 8px;
        padding: 10px 20px;
    }
    
    /* Hide Streamlit branding */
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
    """동기식 Deribit REST API 클라이언트"""
    
    BASE_URL = "https://test.deribit.com/api/v2"  # test 환경
    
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
            response = requests.post(cls.BASE_URL, json=payload, timeout=30)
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
        return sorted(list(expirations))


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
                tickers.append(OptionTicker(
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
                ))
        
        return {
            'index_price': index_price,
            'expirations': expirations,
            'tickers': tickers,
            'timestamp': datetime.now()
        }
    except Exception as e:
        st.error(f"데이터 로드 실패: {e}")
        return {}


def calculate_metrics(data: Dict, underlying: str) -> Dict:
    """분석 지표 계산"""
    metrics = {
        'underlying': underlying,
        'spot_price': data.get('index_price', 0),
        'timestamp': data.get('timestamp', datetime.now())
    }
    
    tickers = data.get('tickers', [])
    
    if not tickers:
        return metrics
    
    # GEX 계산
    gex_engine = GreeksEngine(metrics['spot_price'])
    gex_result = gex_engine.calculate_gex(tickers)
    metrics['gex'] = gex_result.gex
    metrics['dex'] = gex_result.dex
    metrics['zero_gamma'] = gex_result.zero_gamma_level
    metrics['call_wall'] = gex_result.call_wall
    metrics['put_wall'] = gex_result.put_wall
    
    # Max Pain 계산
    mp_calc = MaxPainCalculator(tickers)
    mp_result = mp_calc.calculate()
    metrics['max_pain'] = mp_result.max_pain
    metrics['pcr'] = mp_result.put_call_ratio
    metrics['total_call_oi'] = mp_result.total_call_oi
    metrics['total_put_oi'] = mp_result.total_put_oi
    
    # IV 데이터 준비
    ivs = {}
    atm_ivs = []
    for t in tickers:
        strike = t.strike
        if strike not in ivs:
            ivs[strike] = {}
        ivs[strike][t.option_type.upper()] = t.iv / 100 if t.iv > 1 else t.iv
        
        # ATM IV
        if abs(strike - metrics['spot_price']) < metrics['spot_price'] * 0.02:
            if t.iv > 0:
                atm_ivs.append(t.iv / 100 if t.iv > 1 else t.iv)
    
    metrics['atm_iv'] = np.mean(atm_ivs) if atm_ivs else 0
    
    # 스큐 분석
    strikes = sorted(set(t.strike for t in tickers))
    if strikes and ivs:
        skew_analyzer = SkewAnalyzer()
        
        # DB에서 히스토리 로드
        try:
            db = HistoryDB()
            history = db.get_skew_values_for_zscore(underlying, days=30)
        except:
            history = []
        
        T = 30 / 365  # 기본값
        
        skew_result = skew_analyzer.analyze(
            underlying=underlying,
            spot=metrics['spot_price'],
            strikes=strikes,
            ivs=ivs,
            T=T,
            history=history
        )
        
        metrics['skew_25d'] = skew_result.skew
        metrics['risk_reversal'] = skew_result.risk_reversal
        metrics['butterfly'] = skew_result.butterfly
        metrics['skew_zscore'] = skew_result.zscore
        metrics['iv_25d_put'] = skew_result.iv_25d_put
        metrics['iv_25d_call'] = skew_result.iv_25d_call
        metrics['sentiment'] = skew_result.sentiment.value
    
    return metrics


def create_iv_surface_3d(tickers: List, spot: float) -> go.Figure:
    """3D IV Surface 차트"""
    if not tickers:
        return go.Figure()
    
    df = pd.DataFrame([
        {
            'strike': t.strike,
            'iv': t.iv / 100 if t.iv > 1 else t.iv,
            'dte': 30,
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


def create_gex_profile(metrics: Dict, tickers: List) -> go.Figure:
    """GEX Profile 차트"""
    if not tickers:
        return go.Figure()
    
    spot = metrics.get('spot_price', 0)
    gex_engine = GreeksEngine(spot)
    gex_result = gex_engine.calculate_gex(tickers)
    
    strikes = sorted(gex_result.gex_by_strike.keys())
    gex_values = [gex_result.gex_by_strike[k] / 1e6 for k in strikes]
    
    colors = ['#48bb78' if v > 0 else '#f56565' for v in gex_values]
    
    fig = go.Figure(data=[go.Bar(
        x=strikes,
        y=gex_values,
        marker_color=colors,
        text=[f"${v:.1f}M" for v in gex_values],
        textposition='auto'
    )])
    
    fig.add_vline(x=spot, line_dash="dash", line_color="yellow", annotation_text="Spot")
    if gex_result.zero_gamma_level > 0:
        fig.add_vline(x=gex_result.zero_gamma_level, line_dash="dot", line_color="cyan", 
                     annotation_text="Zero Gamma")
    
    fig.update_layout(
        title=f'GEX Profile (Total: ${gex_result.gex/1e6:.1f}M)',
        xaxis_title='Strike',
        yaxis_title='GEX ($M)',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        font=dict(color='white'),
        height=400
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


# === Main App ===

def main():
    # Header
    col1, col2, col3 = st.columns([3, 1, 1])
    with col1:
        st.title("📊 Deribit Options Analysis")
    with col2:
        underlying = st.selectbox("Asset", ["BTC", "ETH"], key="asset_select")
    with col3:
        if st.button("🔄 Refresh"):
            st.session_state.data_cache = {}
            st.rerun()
    
    # Status bar
    status_col1, status_col2, status_col3 = st.columns(3)
    with status_col1:
        if st.session_state.last_update:
            st.caption(f"🕐 Last Update: {st.session_state.last_update.strftime('%H:%M:%S')}")
    with status_col2:
        st.caption("🟢 Connected")
    
    st.divider()
    
    # Load data
    with st.spinner("데이터 로딩 중..."):
        try:
            data = fetch_market_data(underlying)
            metrics = calculate_metrics(data, underlying)
            
            st.session_state.data_cache = data
            st.session_state.last_update = datetime.now()
        except Exception as e:
            st.error(f"Error: {e}")
            data = {}
            metrics = {'underlying': underlying}
    
    # Tabs
    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        "📊 Overview", 
        "🔥 Greeks & GEX",
        "📈 Term Structure", 
        "📉 Skew Analysis",
        "📊 Open Interest",
        "🚨 Signals"
    ])
    
    # === Tab 1: Overview ===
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
            tickers = data.get('tickers', [])
            spot = metrics.get('spot_price', 100000)
            fig_surface = create_iv_surface_3d(tickers, spot)
            st.plotly_chart(fig_surface, use_container_width=True)
        
        with col2:
            fig_smile = create_volatility_smile(tickers, spot)
            st.plotly_chart(fig_smile, use_container_width=True)
        
        # CDS Score
        regime_detector = RegimeDetector()
        regime_metrics = {
            'iv_percentile': 50,
            'skew_zscore': metrics.get('skew_zscore', 0),
            'risk_reversal': metrics.get('risk_reversal', 0),
            'gex': metrics.get('gex', 0),
            'pcr': metrics.get('pcr', 1),
            'term_structure': 'contango',
            'max_pain_gap': 0
        }
        regime = regime_detector.detect(regime_metrics)
        
        st.subheader(f"📊 Market Regime: {regime.regime.value.upper()}")
        st.progress(min(1.0, (regime.cds + 100) / 200), text=f"CDS: {regime.cds:+.0f}")
        st.caption(regime.description)
    
    # === Tab 2: Greeks & GEX ===
    with tab2:
        col1, col2 = st.columns(2)
        
        with col1:
            st.subheader("🔥 GEX Profile")
            fig_gex = create_gex_profile(metrics, data.get('tickers', []))
            st.plotly_chart(fig_gex, use_container_width=True)
        
        with col2:
            st.subheader("📊 Key Levels")
            st.metric("Zero Gamma", f"${metrics.get('zero_gamma', 0):,.0f}")
            st.metric("Call Wall", f"${metrics.get('call_wall', 0):,.0f}")
            st.metric("Put Wall", f"${metrics.get('put_wall', 0):,.0f}")
            
            gex = metrics.get('gex', 0)
            if gex < 0:
                st.warning("⚠️ Negative GEX: 변동성 확대 예상")
            else:
                st.success("✅ Positive GEX: 가격 안정화 예상")
    
    # === Tab 3: Term Structure ===
    with tab3:
        st.subheader("📈 ATM IV Term Structure")
        
        tickers = data.get('tickers', [])
        expirations = data.get('expirations', [])
        spot = metrics.get('spot_price', 100000)
        
        if tickers and expirations:
            # 만기별 ATM IV 계산
            term_data = []
            for exp in expirations[:8]:  # 최대 8개 만기
                exp_tickers = [t for t in tickers if exp in t.symbol]
                if not exp_tickers:
                    continue
                
                # ATM에 가장 가까운 옵션 찾기
                atm_ivs = []
                for t in exp_tickers:
                    if abs(t.strike - spot) < spot * 0.05 and t.iv > 0:  # 5% 범위
                        atm_ivs.append(t.iv)
                
                if atm_ivs:
                    term_data.append({
                        'expiry': exp,
                        'atm_iv': np.mean(atm_ivs)
                    })
            
            if term_data:
                # 차트 생성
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
                
                st.plotly_chart(fig, use_container_width=True)
                
                # 테이블
                col1, col2 = st.columns(2)
                with col1:
                    front_iv = term_data[0]['atm_iv'] if term_data else 0
                    back_iv = term_data[-1]['atm_iv'] if len(term_data) > 1 else front_iv
                    spread = back_iv - front_iv
                    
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
                st.info("ATM IV 데이터가 없습니다.")
        else:
            st.info("만기 데이터를 불러올 수 없습니다.")
    
    # === Tab 4: Skew Analysis ===
    with tab4:
        col1, col2 = st.columns(2)
        
        with col1:
            st.subheader("📉 Skew Metrics")
            st.metric("25D Skew", f"{metrics.get('skew_25d', 0)*100:+.2f}%")
            st.metric("Risk Reversal", f"{metrics.get('risk_reversal', 0)*100:+.2f}%")
            st.metric("Butterfly", f"{metrics.get('butterfly', 0)*100:.2f}%")
            st.metric("Z-Score", f"{metrics.get('skew_zscore', 0):+.2f}")
        
        with col2:
            st.subheader("🎯 Sentiment")
            sentiment = metrics.get('sentiment', 'neutral')
            if 'fear' in sentiment.lower():
                st.error(f"😨 {sentiment.upper()}")
            elif 'greed' in sentiment.lower():
                st.success(f"🤑 {sentiment.upper()}")
            else:
                st.info(f"😐 {sentiment.upper()}")
    
    # === Tab 5: Open Interest ===
    with tab5:
        col1, col2 = st.columns(2)
        
        with col1:
            st.subheader("📊 P/C Ratio")
            fig_pcr = create_oi_distribution(metrics)
            st.plotly_chart(fig_pcr, use_container_width=True)
        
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
    
    # === Tab 6: Signals ===
    with tab6:
        st.subheader("🚨 Active Signals")
        
        # 현재 메트릭 요약 카드
        st.markdown("### 📊 Current Market Metrics")
        m1, m2, m3, m4, m5 = st.columns(5)
        with m1:
            pcr_val = metrics.get('pcr', 1)
            pcr_color = "🔴" if pcr_val < 0.5 else "🟢" if pcr_val > 1.5 else "⚪"
            st.metric("P/C Ratio", f"{pcr_val:.2f}", delta=f"{pcr_color} {'Low' if pcr_val < 0.5 else 'High' if pcr_val > 1.5 else 'Normal'}")
        with m2:
            skew_z = metrics.get('skew_zscore', 0)
            skew_color = "🟢" if skew_z < -2 else "🔴" if skew_z > 2 else "⚪"
            st.metric("Skew Z-Score", f"{skew_z:+.2f}", delta=f"{skew_color} {'Fear' if skew_z < -2 else 'Greed' if skew_z > 2 else 'Normal'}")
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
            gap = (max_pain - spot) / spot * 100 if spot > 0 else 0
            st.metric("Max Pain Gap", f"{gap:+.1f}%")
        
        st.divider()
        
        generator = SignalGenerator()
        signal_metrics = {
            'underlying': underlying,
            'skew_zscore': metrics.get('skew_zscore', 0),
            'gex': metrics.get('gex', 0),
            'pcr': metrics.get('pcr', 1),
            'term_structure': 'contango',
            'dte': 30,
            'max_pain_gap': gap if 'gap' in dir() else 0,
            'max_pain': metrics.get('max_pain', 0),
            'iv_percentile': 50,
            'oi_change_ratio': 1.0,
            'volume_ratio': 1.0
        }
        
        signals = generator.evaluate_all(signal_metrics)
        
        if signals:
            for sig in signals:
                emoji = "🟢" if sig.signal_type == SignalType.LONG else "🔴" if sig.signal_type == SignalType.SHORT else "⚪"
                
                with st.expander(f"{emoji} {sig.source.value} ({sig.confidence:.0%})", expanded=True):
                    col1, col2 = st.columns([2, 1])
                    
                    with col1:
                        st.markdown(f"**📝 Reason:** {sig.reason}")
                        st.markdown(f"**💡 Action:** {sig.suggested_action}")
                        st.markdown(f"**📅 Expiry:** {sig.expiry_suggestion}")
                    
                    with col2:
                        # 시그널별 근거 데이터
                        st.markdown("**📊 Evidence Data:**")
                        
                        if 'pcr' in sig.source.value.lower():
                            pcr = metrics.get('pcr', 1)
                            st.code(f"P/C Ratio: {pcr:.3f}\nThreshold: < 0.5 (Low)\nInterpretation: Bullish extreme → Contrarian SHORT")
                        
                        if 'skew' in sig.source.value.lower():
                            skew = metrics.get('skew_zscore', 0)
                            skew_25d = metrics.get('skew_25d', 0) * 100
                            st.code(f"Skew Z-Score: {skew:+.2f}\n25D Skew: {skew_25d:+.2f}%\nThreshold: |Z| > 2.0")
                        
                        if 'gex' in sig.source.value.lower():
                            gex = metrics.get('gex', 0) / 1e6
                            dex = metrics.get('dex', 0) / 1e6
                            st.code(f"GEX: ${gex:+.1f}M\nDEX: ${dex:+.1f}M\nZero Gamma: ${metrics.get('zero_gamma', 0):,.0f}")
                        
                        if 'max_pain' in sig.source.value.lower():
                            st.code(f"Max Pain: ${metrics.get('max_pain', 0):,.0f}\nSpot: ${metrics.get('spot_price', 0):,.0f}\nGap: {gap:+.1f}%\nDTE: {signal_metrics['dte']}")
                        
                        if 'iv' in sig.source.value.lower() or 'vol' in sig.source.value.lower():
                            st.code(f"ATM IV: {atm_iv:.1f}%\nIV Percentile: {signal_metrics['iv_percentile']}%\nThreshold: > 80%")
                        
                        if 'term' in sig.source.value.lower():
                            st.code(f"Term Structure: {signal_metrics['term_structure']}")
        else:
            st.info("현재 활성화된 시그널이 없습니다.")
        
        st.divider()
        
        # Composite Signal
        composite = generator.get_composite_signal(signals)
        if composite:
            st.subheader("📊 Composite Signal")
            
            col1, col2 = st.columns([1, 2])
            
            with col1:
                direction = composite.signal_type.value.upper()
                color = "#48bb78" if composite.signal_type == SignalType.LONG else "#f56565"
                st.markdown(f"""
                <div style="background: linear-gradient(135deg, {color}33, {color}11); 
                            border: 2px solid {color}; 
                            border-radius: 16px; 
                            padding: 30px; 
                            text-align: center;">
                    <h1 style="color: {color}; margin: 0;">{direction}</h1>
                    <p style="color: white; font-size: 1.5em;">{composite.confidence:.0%} Confidence</p>
                </div>
                """, unsafe_allow_html=True)
            
            with col2:
                st.markdown("**📋 Signal Summary:**")
                st.markdown(f"- **Active Signals:** {len(signals)}")
                st.markdown(f"- **Sources:** {', '.join([s.source.value for s in signals])}")
                st.markdown(f"- **Avg Confidence:** {np.mean([s.confidence for s in signals]):.0%}")
                
                st.markdown("**🎯 Key Supporting Metrics:**")
                st.markdown(f"- P/C Ratio: **{metrics.get('pcr', 1):.2f}**")
                st.markdown(f"- Skew Z: **{metrics.get('skew_zscore', 0):+.2f}**")
                st.markdown(f"- GEX: **${metrics.get('gex', 0)/1e6:+.1f}M**")


if __name__ == "__main__":
    main()
