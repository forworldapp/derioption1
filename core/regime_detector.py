"""
Market Regime Detector
Version: 2.0.0

옵션 시장 지표를 종합하여 시장 국면 분류.
Composite Directional Score (CDS) 계산.

Example:
    >>> detector = RegimeDetector()
    >>> regime = detector.detect(metrics)
    >>> cds = detector.calculate_cds(metrics)
"""

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Optional
import numpy as np


class MarketRegime(Enum):
    """시장 국면"""
    CALM_BULLISH = "calm_bullish"       # Low IV, Positive RR
    CALM_BEARISH = "calm_bearish"       # Low IV, Negative RR
    FEAR = "fear"                       # High IV, Negative Skew
    EUPHORIA = "euphoria"               # High IV, Positive Skew
    NEUTRAL = "neutral"                 # Average metrics
    VOLATILE_UNCERTAIN = "volatile"     # High IV, Mixed signals


@dataclass
class RegimeResult:
    """국면 분석 결과"""
    regime: MarketRegime
    cds: float                    # -100 ~ +100
    iv_regime: str               # low, normal, high
    skew_regime: str             # fear, neutral, greed
    confidence: float            # 0.0 ~ 1.0
    components: Dict[str, float] # CDS 구성요소
    description: str


class RegimeDetector:
    """
    시장 국면 감지기
    
    옵션 지표들을 종합하여 현재 시장 국면 판정.
    
    CDS (Composite Directional Score):
        CDS = w1×Skew + w2×GEX + w3×PCR + w4×Term + w5×RR + w6×MaxPain
        
    Weights:
        - Skew Z-Score: 20%
        - GEX Signal: 25%
        - Put/Call Ratio: 15%
        - Term Structure: 15%
        - Risk Reversal: 15%
        - Max Pain Gap: 10%
    """
    
    # CDS 가중치
    WEIGHTS = {
        'skew': 0.20,
        'gex': 0.25,
        'pcr': 0.15,
        'term': 0.15,
        'rr': 0.15,
        'max_pain': 0.10
    }
    
    # IV Percentile 임계값
    IV_LOW_THRESHOLD = 30
    IV_HIGH_THRESHOLD = 70
    
    def detect(self, metrics: Dict) -> RegimeResult:
        """
        시장 국면 감지
        
        Args:
            metrics: {
                'iv_percentile': float (0-100),
                'skew_zscore': float,
                'risk_reversal': float,
                'gex': float,
                'pcr': float,
                'term_structure': str ('contango' or 'backwardation'),
                'max_pain_gap': float (%)
            }
            
        Returns:
            RegimeResult
        """
        iv_pctl = metrics.get('iv_percentile', 50)
        skew_z = metrics.get('skew_zscore', 0)
        rr = metrics.get('risk_reversal', 0)
        gex = metrics.get('gex', 0)
        pcr = metrics.get('pcr', 1.0)
        
        # IV 레짐
        if iv_pctl < self.IV_LOW_THRESHOLD:
            iv_regime = 'low'
        elif iv_pctl > self.IV_HIGH_THRESHOLD:
            iv_regime = 'high'
        else:
            iv_regime = 'normal'
        
        # 스큐 레짐
        if skew_z < -1:
            skew_regime = 'fear'
        elif skew_z > 1:
            skew_regime = 'greed'
        else:
            skew_regime = 'neutral'
        
        # 국면 결정
        regime = self._determine_regime(iv_regime, skew_regime, rr, gex)
        
        # CDS 계산
        cds, components = self._calculate_cds(metrics)
        
        # 신뢰도
        confidence = self._calculate_confidence(metrics)
        
        # 설명
        description = self._generate_description(regime, cds, metrics)
        
        return RegimeResult(
            regime=regime,
            cds=cds,
            iv_regime=iv_regime,
            skew_regime=skew_regime,
            confidence=confidence,
            components=components,
            description=description
        )
    
    def calculate_cds(self, metrics: Dict) -> float:
        """Composite Directional Score 계산"""
        cds, _ = self._calculate_cds(metrics)
        return cds
    
    def _calculate_cds(self, metrics: Dict) -> tuple:
        """
        CDS 계산 내부 메서드
        
        각 컴포넌트를 -100 ~ +100 스케일로 정규화 후 가중 합산.
        """
        components = {}
        
        # 1. Skew Signal (-2 to +2 → -100 to +100)
        skew_z = metrics.get('skew_zscore', 0)
        # 역발상: 공포(음수 Z) → 롱(양수 신호)
        skew_signal = -skew_z * 50  # 클램핑 필요
        skew_signal = np.clip(skew_signal, -100, 100)
        components['skew'] = skew_signal
        
        # 2. GEX Signal
        gex = metrics.get('gex', 0)
        gex_threshold = metrics.get('gex_threshold', 10_000_000)
        # Negative GEX → 모멘텀 예상, DEX 방향 따름
        dex = metrics.get('dex', 0)
        if gex < 0:
            gex_signal = np.sign(dex) * min(abs(gex) / gex_threshold * 100, 100)
        else:
            gex_signal = 0  # Positive GEX는 방향성 없음 (핀닝)
        components['gex'] = gex_signal
        
        # 3. Put/Call Ratio (0.5 ~ 1.5 → +100 to -100)
        pcr = metrics.get('pcr', 1.0)
        # High PCR (> 1.5) → 역발상 롱
        # Low PCR (< 0.5) → 역발상 숏
        pcr_signal = (1.0 - pcr) * 100
        pcr_signal = np.clip(pcr_signal, -100, 100)
        components['pcr'] = pcr_signal
        
        # 4. Term Structure
        term = metrics.get('term_structure') or ''
        if term == 'backwardation':
            term_signal = -30  # 단기 불안
        elif term == 'contango':
            term_signal = 10
        else:
            term_signal = 0
        components['term'] = term_signal
        
        # 5. Risk Reversal
        rr = metrics.get('risk_reversal', 0)
        rr_signal = rr * 1000  # RR을 확대 (-0.1 → -100)
        rr_signal = np.clip(rr_signal, -100, 100)
        components['rr'] = rr_signal
        
        # 6. Max Pain Gap
        mp_gap = metrics.get('max_pain_gap', 0)
        mp_signal = -mp_gap * 10  # Gap 방향 반대로 수렴
        mp_signal = np.clip(mp_signal, -100, 100)
        components['max_pain'] = mp_signal
        
        # 가중 합산
        cds = sum(
            self.WEIGHTS[k] * components[k]
            for k in self.WEIGHTS
            if k in components
        )
        
        return cds, components
    
    def _determine_regime(
        self, 
        iv_regime: str, 
        skew_regime: str,
        rr: float,
        gex: float
    ) -> MarketRegime:
        """국면 결정 로직"""
        
        if iv_regime == 'low':
            if rr > 0:
                return MarketRegime.CALM_BULLISH
            elif rr < 0:
                return MarketRegime.CALM_BEARISH
            else:
                return MarketRegime.NEUTRAL
        
        elif iv_regime == 'high':
            if skew_regime == 'fear':
                return MarketRegime.FEAR
            elif skew_regime == 'greed':
                return MarketRegime.EUPHORIA
            else:
                return MarketRegime.VOLATILE_UNCERTAIN
        
        else:  # normal
            return MarketRegime.NEUTRAL
    
    def _calculate_confidence(self, metrics: Dict) -> float:
        """신뢰도 계산"""
        # 극단적인 값일수록 신뢰도 높음
        skew_z = abs(metrics.get('skew_zscore', 0))
        iv_pctl = metrics.get('iv_percentile', 50)
        
        # 극단 IV
        iv_extremity = abs(iv_pctl - 50) / 50
        
        # 극단 스큐
        skew_extremity = min(skew_z / 3, 1)
        
        confidence = 0.3 + (iv_extremity + skew_extremity) * 0.35
        return min(0.95, confidence)
    
    def _generate_description(
        self, 
        regime: MarketRegime, 
        cds: float,
        metrics: Dict
    ) -> str:
        """국면 설명 생성"""
        desc_map = {
            MarketRegime.CALM_BULLISH: "낮은 변동성, 콜 선호 - 안정적 상승 추세",
            MarketRegime.CALM_BEARISH: "낮은 변동성, 풋 선호 - 안정적 하락 추세",
            MarketRegime.FEAR: "높은 변동성, 극단적 풋 프리미엄 - 공포 국면",
            MarketRegime.EUPHORIA: "높은 변동성, 높은 콜 프리미엄 - 과열 국면",
            MarketRegime.VOLATILE_UNCERTAIN: "높은 변동성, 방향성 불명확",
            MarketRegime.NEUTRAL: "중립적 시장 상황"
        }
        
        direction = "롱" if cds > 0 else "숏" if cds < 0 else "중립"
        strength = "강한" if abs(cds) > 50 else "약한" if abs(cds) > 20 else ""
        
        return f"{desc_map[regime]} | CDS {cds:+.0f} ({strength} {direction} 신호)"


# === Test ===

if __name__ == "__main__":
    detector = RegimeDetector()
    
    # 샘플: 공포 국면
    metrics = {
        'iv_percentile': 82,
        'skew_zscore': -2.3,
        'risk_reversal': -0.05,
        'gex': -25_000_000,
        'dex': -10_000_000,
        'pcr': 1.4,
        'term_structure': 'backwardation',
        'max_pain_gap': -5.0  # 현재가가 Max Pain 아래
    }
    
    result = detector.detect(metrics)
    
    print(f"=== Market Regime ===")
    print(f"Regime: {result.regime.value}")
    print(f"CDS: {result.cds:+.1f}")
    print(f"IV Regime: {result.iv_regime}")
    print(f"Skew Regime: {result.skew_regime}")
    print(f"Confidence: {result.confidence:.0%}")
    print(f"\nDescription: {result.description}")
    print(f"\nComponents:")
    for k, v in result.components.items():
        print(f"  {k}: {v:+.1f}")
