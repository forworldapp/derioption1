"""
Signal Generator - Trading Signal Engine
Version: 2.0.0

10개 규칙 기반 트레이딩 시그널 생성.
옵션 시장 지표를 종합하여 방향성 시그널 제공.

Signal Rules:
1. SKEW_EXTREME_FEAR: Skew Z > 2.0 (풋 IV 우위) → 역발상 롱
2. SKEW_EXTREME_GREED: Skew Z < -2.0 (콜 IV 우위) → 역발상 숏  
3. GEX_FLIP_NEGATIVE: GEX → 음수 전환 → 변동성 확대
4. GEX_FLIP_POSITIVE: GEX → 양수 전환 → 변동성 축소
5. PCR_EXTREME_HIGH: PCR > 1.5 → 과매도 반등
6. PCR_EXTREME_LOW: PCR < 0.5 → 과매수 조정
7. TERM_BACKWARDATION: 역전 → 단기 불안
8. MAX_PAIN_CONVERGENCE: 만기 3일 + 5% Gap → 수렴
9. UNUSUAL_ACTIVITY: OI 급증 → 스마트머니
10. IV_CRUSH_ALERT: IV > 80 pctl → IV 급락 대비

Example:
    >>> generator = SignalGenerator()
    >>> signals = generator.evaluate_all(metrics)
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Dict, Callable
from enum import Enum
import numpy as np


class SignalType(Enum):
    """시그널 타입"""
    LONG = "long"
    SHORT = "short"
    NEUTRAL = "neutral"
    VOLATILITY_UP = "vol_up"
    VOLATILITY_DOWN = "vol_down"


class SignalSource(Enum):
    """시그널 소스"""
    SKEW_EXTREME_FEAR = "skew_extreme_fear"
    SKEW_EXTREME_GREED = "skew_extreme_greed"
    GEX_FLIP_NEGATIVE = "gex_flip_negative"
    GEX_FLIP_POSITIVE = "gex_flip_positive"
    PCR_EXTREME_HIGH = "pcr_extreme_high"
    PCR_EXTREME_LOW = "pcr_extreme_low"
    TERM_BACKWARDATION = "term_backwardation"
    MAX_PAIN_CONVERGENCE = "max_pain_convergence"
    UNUSUAL_ACTIVITY = "unusual_activity"
    IV_CRUSH_ALERT = "iv_crush_alert"
    COMPOSITE = "composite"


@dataclass
class TradingSignal:
    """
    트레이딩 시그널
    
    Attributes:
        timestamp: 생성 시간
        underlying: 기초자산
        signal_type: 방향성 타입
        confidence: 신뢰도 (0.0 ~ 1.0)
        source: 시그널 소스
        metrics: 관련 지표 스냅샷
        reason: 시그널 발생 이유
        suggested_action: 제안 액션
        expiry_suggestion: 권장 만기
    """
    timestamp: datetime = field(default_factory=datetime.now)
    underlying: str = ""
    signal_type: SignalType = SignalType.NEUTRAL
    confidence: float = 0.5
    source: SignalSource = SignalSource.COMPOSITE
    metrics: Dict = field(default_factory=dict)
    reason: str = ""
    suggested_action: str = ""
    expiry_suggestion: str = ""
    
    def to_dict(self) -> dict:
        return {
            'timestamp': self.timestamp.isoformat(),
            'underlying': self.underlying,
            'signal_type': self.signal_type.value,
            'confidence': self.confidence,
            'source': self.source.value,
            'reason': self.reason,
            'suggested_action': self.suggested_action
        }


@dataclass
class SignalRule:
    """시그널 규칙"""
    source: SignalSource
    condition: Callable[[Dict], bool]
    signal_type: SignalType
    confidence: float
    reason_template: str
    action_template: str
    expiry_suggestion: str = "7-14 DTE recommended"


class SignalGenerator:
    """
    시그널 생성 엔진
    
    모든 규칙을 평가하여 활성화된 시그널 반환.
    
    Example:
        >>> generator = SignalGenerator()
        >>> 
        >>> metrics = {
        ...     'underlying': 'BTC',
        ...     'skew_zscore': -2.5,
        ...     'gex': -15000000,
        ...     'pcr': 1.3,
        ...     ...
        ... }
        >>> 
        >>> signals = generator.evaluate_all(metrics)
        >>> for sig in signals:
        ...     print(f"{sig.source.value}: {sig.signal_type.value}")
    """
    
    def __init__(self, config: Dict = None):
        self.config = config or self._default_config()
        self.rules = self._init_rules()
        self._prev_gex: float = None  # GEX Flip 감지용
    
    def _default_config(self) -> Dict:
        return {
            'skew_extreme_threshold': 2.0,
            'pcr_high_threshold': 1.5,
            'pcr_low_threshold': 0.5,
            'gex_significant': 10_000_000,
            'max_pain_gap_threshold': 5.0,
            'max_pain_dte_threshold': 3,
            'iv_percentile_high': 80,
            'oi_surge_threshold': 2.0,  # 2x 평균
        }
    
    def _init_rules(self) -> List[SignalRule]:
        """규칙 초기화"""
        cfg = self.config
        
        return [
            # 1. Skew Extreme Fear
            SignalRule(
                source=SignalSource.SKEW_EXTREME_FEAR,
                condition=lambda m: m.get('skew_zscore', 0) > cfg['skew_extreme_threshold'],
                signal_type=SignalType.LONG,
                confidence=0.7,
                reason_template="Extreme fear (Skew Z-Score: {skew_zscore:.2f})",
                action_template="Consider contrarian long position",
                expiry_suggestion="14-30 DTE for mean reversion"
            ),
            
            # 2. Skew Extreme Greed
            SignalRule(
                source=SignalSource.SKEW_EXTREME_GREED,
                condition=lambda m: m.get('skew_zscore', 0) < -cfg['skew_extreme_threshold'],
                signal_type=SignalType.SHORT,
                confidence=0.7,
                reason_template="Extreme greed (Skew Z-Score: {skew_zscore:.2f})",
                action_template="Consider contrarian short position",
                expiry_suggestion="14-30 DTE for mean reversion"
            ),
            
            # 3. GEX Flip Negative
            SignalRule(
                source=SignalSource.GEX_FLIP_NEGATIVE,
                condition=lambda m: (
                    m.get('gex', 0) < 0 and 
                    m.get('prev_gex', 0) >= 0
                ),
                signal_type=SignalType.VOLATILITY_UP,
                confidence=0.8,
                reason_template="GEX flipped negative (${gex:,.0f})",
                action_template="Volatility expansion expected, long gamma strategies",
                expiry_suggestion="Short-dated options benefit"
            ),
            
            # 4. GEX Flip Positive  
            SignalRule(
                source=SignalSource.GEX_FLIP_POSITIVE,
                condition=lambda m: (
                    m.get('gex', 0) > 0 and 
                    m.get('prev_gex', 0) < 0
                ),
                signal_type=SignalType.VOLATILITY_DOWN,
                confidence=0.6,
                reason_template="GEX flipped positive (${gex:,.0f})",
                action_template="Volatility contraction expected, short gamma strategies",
                expiry_suggestion="Sell premium on shorter-dated"
            ),
            
            # 5. PCR Extreme High
            SignalRule(
                source=SignalSource.PCR_EXTREME_HIGH,
                condition=lambda m: m.get('pcr', 1.0) > cfg['pcr_high_threshold'],
                signal_type=SignalType.LONG,
                confidence=0.6,
                reason_template="High Put/Call Ratio ({pcr:.2f})",
                action_template="Oversold condition, potential bounce",
                expiry_suggestion="7-14 DTE"
            ),
            
            # 6. PCR Extreme Low
            SignalRule(
                source=SignalSource.PCR_EXTREME_LOW,
                condition=lambda m: m.get('pcr', 1.0) < cfg['pcr_low_threshold'],
                signal_type=SignalType.SHORT,
                confidence=0.6,
                reason_template="Low Put/Call Ratio ({pcr:.2f})",
                action_template="Overbought condition, potential pullback",
                expiry_suggestion="7-14 DTE"
            ),
            
            # 7. Term Structure Backwardation
            SignalRule(
                source=SignalSource.TERM_BACKWARDATION,
                condition=lambda m: m.get('term_structure') == 'backwardation',
                signal_type=SignalType.VOLATILITY_UP,
                confidence=0.5,
                reason_template="Term structure inverted",
                action_template="Short-term uncertainty, caution advised",
                expiry_suggestion="Avoid short-dated premium selling"
            ),
            
            # 8. Max Pain Convergence
            SignalRule(
                source=SignalSource.MAX_PAIN_CONVERGENCE,
                condition=lambda m: (
                    m.get('dte', 999) <= cfg['max_pain_dte_threshold'] and
                    abs(m.get('max_pain_gap', 0)) >= cfg['max_pain_gap_threshold']
                ),
                signal_type=SignalType.NEUTRAL,  # 방향은 gap에 따라
                confidence=0.7,
                reason_template="Max pain convergence expected (gap: {max_pain_gap:+.1f}%)",
                action_template="Price may converge to max pain ${max_pain:,.0f}",
                expiry_suggestion="Trade toward max pain level"
            ),
            
            # 9. Unusual Activity
            SignalRule(
                source=SignalSource.UNUSUAL_ACTIVITY,
                condition=lambda m: (
                    m.get('oi_change_ratio', 1.0) > cfg['oi_surge_threshold'] or
                    m.get('volume_ratio', 1.0) > cfg['oi_surge_threshold']
                ),
                signal_type=SignalType.NEUTRAL,
                confidence=0.8,
                reason_template="Unusual activity detected (OI surge: {oi_change_ratio:.1f}x)",
                action_template="Smart money may be positioning",
                expiry_suggestion="Follow the flow direction"
            ),
            
            # 10. IV Crush Alert
            SignalRule(
                source=SignalSource.IV_CRUSH_ALERT,
                condition=lambda m: m.get('iv_percentile', 50) > cfg['iv_percentile_high'],
                signal_type=SignalType.VOLATILITY_DOWN,
                confidence=0.7,
                reason_template="IV Percentile high ({iv_percentile:.0f}%)",
                action_template="IV crush risk, avoid long premium before events",
                expiry_suggestion="Sell premium or use spreads"
            ),
        ]
    
    def evaluate_all(
        self, 
        metrics: Dict
    ) -> List[TradingSignal]:
        """
        모든 규칙 평가
        
        Args:
            metrics: 시장 지표 딕셔너리
            
        Returns:
            활성화된 시그널 리스트
        """
        signals = []
        underlying = metrics.get('underlying', 'UNKNOWN')
        
        # GEX Flip 감지를 위해 이전 값 설정
        metrics['prev_gex'] = self._prev_gex or 0
        
        for rule in self.rules:
            try:
                if rule.condition(metrics):
                    # Max Pain 방향 결정
                    signal_type = rule.signal_type
                    if rule.source == SignalSource.MAX_PAIN_CONVERGENCE:
                        gap = metrics.get('max_pain_gap', 0)
                        signal_type = SignalType.LONG if gap > 0 else SignalType.SHORT
                    
                    signal = TradingSignal(
                        underlying=underlying,
                        signal_type=signal_type,
                        confidence=rule.confidence,
                        source=rule.source,
                        metrics={k: v for k, v in metrics.items() if not k.startswith('_')},
                        reason=rule.reason_template.format(**metrics),
                        suggested_action=rule.action_template.format(**metrics),
                        expiry_suggestion=rule.expiry_suggestion
                    )
                    signals.append(signal)
            except Exception as e:
                pass  # 규칙 평가 실패 시 무시
        
        # GEX 업데이트
        self._prev_gex = metrics.get('gex', 0)
        
        return signals
    
    def evaluate_single(
        self, 
        source: SignalSource, 
        metrics: Dict
    ) -> Optional[TradingSignal]:
        """단일 규칙 평가"""
        for rule in self.rules:
            if rule.source == source:
                if rule.condition(metrics):
                    return TradingSignal(
                        underlying=metrics.get('underlying', 'UNKNOWN'),
                        signal_type=rule.signal_type,
                        confidence=rule.confidence,
                        source=rule.source,
                        reason=rule.reason_template.format(**metrics),
                        suggested_action=rule.action_template
                    )
        return None
    
    def get_composite_signal(
        self, 
        signals: List[TradingSignal]
    ) -> Optional[TradingSignal]:
        """
        여러 시그널 종합
        
        동일 방향 시그널이 다수면 신뢰도 증가.
        """
        if not signals:
            return None
        
        # 방향별 그룹화
        long_sigs = [s for s in signals if s.signal_type == SignalType.LONG]
        short_sigs = [s for s in signals if s.signal_type == SignalType.SHORT]
        
        # 우세한 방향
        if len(long_sigs) > len(short_sigs):
            direction = SignalType.LONG
            relevant = long_sigs
        elif len(short_sigs) > len(long_sigs):
            direction = SignalType.SHORT
            relevant = short_sigs
        else:
            return None
        
        # 평균 신뢰도 + 다중 확인 보너스
        avg_conf = np.mean([s.confidence for s in relevant])
        multi_bonus = min(0.2, len(relevant) * 0.05)
        final_conf = min(0.95, avg_conf + multi_bonus)
        
        sources = [s.source.value for s in relevant]
        
        return TradingSignal(
            underlying=signals[0].underlying,
            signal_type=direction,
            confidence=final_conf,
            source=SignalSource.COMPOSITE,
            reason=f"Multiple signals: {', '.join(sources)}",
            suggested_action=f"Confirmed {direction.value} bias from {len(relevant)} sources"
        )


# === Init files for package ===

def create_init_files():
    """signals 패키지 __init__.py 생성용"""
    pass


# === Test ===

if __name__ == "__main__":
    generator = SignalGenerator()
    
    # 샘플 메트릭스
    metrics = {
        'underlying': 'BTC',
        'skew_zscore': -2.5,
        'gex': -25_000_000,
        'prev_gex': 5_000_000,
        'pcr': 1.45,
        'term_structure': 'backwardation',
        'dte': 2,
        'max_pain_gap': 6.5,
        'max_pain': 95000,
        'iv_percentile': 75,
        'oi_change_ratio': 1.5,
        'volume_ratio': 1.3,
    }
    
    signals = generator.evaluate_all(metrics)
    
    print(f"=== Active Signals ({len(signals)}) ===")
    for sig in signals:
        emoji = "🟢" if sig.signal_type == SignalType.LONG else "🔴" if sig.signal_type == SignalType.SHORT else "⚪"
        print(f"\n{emoji} {sig.source.value}")
        print(f"   Type: {sig.signal_type.value}")
        print(f"   Confidence: {sig.confidence:.0%}")
        print(f"   Reason: {sig.reason}")
    
    # Composite
    composite = generator.get_composite_signal(signals)
    if composite:
        print(f"\n=== Composite Signal ===")
        print(f"Direction: {composite.signal_type.value}")
        print(f"Confidence: {composite.confidence:.0%}")
        print(f"Reason: {composite.reason}")
