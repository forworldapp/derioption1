"""
GEX/DEX Engine - Gamma & Delta Exposure Calculator
Version: 2.0.0

딜러 감마/델타 노출 계산 엔진.
옵션 시장의 구조적 플로우를 분석하여 가격 방향성 예측에 활용.

핵심 가정:
- 딜러(시장 조성자)는 고객의 옵션 매수에 대해 매도 포지션을 취함
- 콜 OI: 딜러 숏 포지션 → 숏 감마 (가격 상승 시 콜 매수 헤징)
- 풋 OI: 딜러 숏 포지션 → 롱 감마 (가격 하락 시 풋 매도 헤징)

GEX 해석:
- Positive GEX: 딜러가 반대 방향으로 헤징 → 가격 안정화 (mean reversion)
- Negative GEX: 딜러가 같은 방향으로 헤징 → 변동성 증폭 (momentum)

Example:
    >>> from core.greeks_engine import GreeksEngine
    >>> engine = GreeksEngine(spot=100000)
    >>> metrics = engine.calculate_gex(option_chain)
    >>> print(f"GEX: ${metrics.gex:,.0f}")
    >>> print(f"Zero Gamma: ${metrics.zero_gamma_level:,.0f}")
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from enum import Enum
import numpy as np

from .base_connector import OptionTicker, OptionChain


class GEXRegime(Enum):
    """GEX 기반 시장 국면"""
    POSITIVE_HIGH = "positive_high"    # 강한 핀닝 예상
    POSITIVE_LOW = "positive_low"      # 약한 안정화
    NEUTRAL = "neutral"                # 중립
    NEGATIVE_LOW = "negative_low"      # 약한 변동성 확대
    NEGATIVE_HIGH = "negative_high"    # 강한 변동성 확대


@dataclass
class ExposureMetrics:
    """
    딜러 노출 메트릭스
    
    Attributes:
        gex: Gamma Exposure (USD)
        dex: Delta Exposure (USD)
        vanna_exposure: Vanna Exposure
        charm_exposure: Charm Exposure
        gex_by_strike: 행사가별 GEX
        zero_gamma_level: GEX=0 되는 가격 레벨
        call_wall: 콜 최대 OI 행사가
        put_wall: 풋 최대 OI 행사가
        regime: GEX 기반 시장 국면
    """
    gex: float = 0.0
    dex: float = 0.0
    vanna_exposure: float = 0.0
    charm_exposure: float = 0.0
    gex_by_strike: Dict[float, float] = field(default_factory=dict)
    dex_by_strike: Dict[float, float] = field(default_factory=dict)
    zero_gamma_level: float = 0.0
    call_wall: float = 0.0
    put_wall: float = 0.0
    regime: GEXRegime = GEXRegime.NEUTRAL
    
    @property
    def is_positive_gex(self) -> bool:
        return self.gex > 0
    
    @property
    def is_negative_gex(self) -> bool:
        return self.gex < 0


class GreeksEngine:
    """
    고급 Greeks 및 Exposure 계산 엔진
    
    Deribit 옵션 체인에서 GEX, DEX, Vanna, Charm 노출 계산.
    
    Attributes:
        spot: 기초자산 현재가
        contract_size: 계약당 크기 (Deribit: 1 BTC/ETH)
        
    Example:
        >>> engine = GreeksEngine(spot=100000)
        >>> 
        >>> # OptionChain 또는 List[OptionTicker]에서 계산
        >>> metrics = engine.calculate_gex(chain.options)
        >>> 
        >>> if metrics.is_negative_gex:
        ...     print("변동성 확대 예상! 모멘텀 추종 전략 고려")
        >>> else:
        ...     print("가격 안정화 예상, 레인지 전략 고려")
    """
    
    # Deribit 계약 크기
    DEFAULT_CONTRACT_SIZE = 1.0
    
    # GEX 임계값 (USD)
    SIGNIFICANT_GEX_THRESHOLD = 10_000_000  # $10M
    
    def __init__(self, spot: float, contract_size: float = None):
        self.spot = spot
        self.contract_size = contract_size or self.DEFAULT_CONTRACT_SIZE
    
    def calculate_gex(
        self, 
        options: List[OptionTicker]
    ) -> ExposureMetrics:
        """
        전체 옵션 체인의 GEX/DEX 계산
        
        GEX 공식:
            GEX = Σ (Gamma × OI × ContractSize × Spot²) × Side
            
        - 콜 OI: 딜러 숏 → Negative GEX
        - 풋 OI: 딜러 숏 → Positive GEX
        
        Args:
            options: 옵션 시세 리스트
            
        Returns:
            ExposureMetrics with all exposure calculations
        """
        if not options:
            return ExposureMetrics()
        
        total_gex = 0.0
        total_dex = 0.0
        gex_by_strike: Dict[float, float] = {}
        dex_by_strike: Dict[float, float] = {}
        
        call_oi_by_strike: Dict[float, float] = {}
        put_oi_by_strike: Dict[float, float] = {}
        
        for opt in options:
            strike = opt.strike
            gamma = opt.gamma
            delta = opt.delta
            oi = opt.open_interest
            opt_type = opt.option_type.upper()
            
            if oi <= 0 or gamma == 0:
                continue
            
            # Dollar Gamma: Gamma × OI × ContractSize × Spot²
            gamma_dollar = gamma * oi * self.contract_size * (self.spot ** 2) / 100
            
            # Dollar Delta: Delta × OI × ContractSize × Spot
            delta_dollar = delta * oi * self.contract_size * self.spot
            
            # 딜러 포지션 (고객 롱 → 딜러 숏)
            if opt_type == 'C':
                # 딜러 콜 숏 → 숏 감마
                total_gex -= gamma_dollar
                total_dex -= delta_dollar
                
                gex_by_strike[strike] = gex_by_strike.get(strike, 0) - gamma_dollar
                dex_by_strike[strike] = dex_by_strike.get(strike, 0) - delta_dollar
                
                call_oi_by_strike[strike] = call_oi_by_strike.get(strike, 0) + oi
            else:
                # 딜러 풋 숏 → 롱 감마
                total_gex += gamma_dollar
                total_dex += delta_dollar
                
                gex_by_strike[strike] = gex_by_strike.get(strike, 0) + gamma_dollar
                dex_by_strike[strike] = dex_by_strike.get(strike, 0) + delta_dollar
                
                put_oi_by_strike[strike] = put_oi_by_strike.get(strike, 0) + oi
        
        # Zero Gamma Level
        zero_gamma = self._find_zero_gamma_level(gex_by_strike)
        
        # Call/Put Walls
        call_wall = max(call_oi_by_strike, key=call_oi_by_strike.get) if call_oi_by_strike else self.spot
        put_wall = max(put_oi_by_strike, key=put_oi_by_strike.get) if put_oi_by_strike else self.spot
        
        # Regime 판정
        regime = self._determine_regime(total_gex)
        
        return ExposureMetrics(
            gex=total_gex,
            dex=total_dex,
            vanna_exposure=0,  # TODO: 구현
            charm_exposure=0,  # TODO: 구현
            gex_by_strike=gex_by_strike,
            dex_by_strike=dex_by_strike,
            zero_gamma_level=zero_gamma,
            call_wall=call_wall,
            put_wall=put_wall,
            regime=regime
        )
    
    def calculate_gex_from_chain(self, chain: OptionChain) -> ExposureMetrics:
        """OptionChain에서 직접 GEX 계산"""
        self.spot = chain.spot_price or chain.index_price
        return self.calculate_gex(chain.options)
    
    def _find_zero_gamma_level(
        self, 
        gex_by_strike: Dict[float, float]
    ) -> float:
        """
        GEX = 0 되는 가격 레벨 찾기
        
        누적 GEX가 부호 변환되는 지점을 선형 보간.
        """
        if not gex_by_strike:
            return self.spot
        
        strikes = sorted(gex_by_strike.keys())
        if len(strikes) < 2:
            return self.spot
        
        # 누적 GEX 계산 (낮은 행사가부터)
        cumulative = 0.0
        prev_strike = strikes[0]
        prev_cumulative = 0.0
        
        for strike in strikes:
            prev_cumulative = cumulative
            cumulative += gex_by_strike.get(strike, 0)
            
            # 부호 변환점 감지
            if prev_cumulative * cumulative < 0:
                # Linear interpolation
                ratio = abs(prev_cumulative) / (abs(prev_cumulative) + abs(cumulative))
                return prev_strike + ratio * (strike - prev_strike)
            
            prev_strike = strike
        
        # 못 찾으면 중간값
        return strikes[len(strikes) // 2]
    
    def _determine_regime(self, gex: float) -> GEXRegime:
        """GEX 값으로 시장 국면 판정"""
        threshold = self.SIGNIFICANT_GEX_THRESHOLD
        
        if gex > threshold:
            return GEXRegime.POSITIVE_HIGH
        elif gex > 0:
            return GEXRegime.POSITIVE_LOW
        elif gex > -threshold:
            return GEXRegime.NEGATIVE_LOW
        else:
            return GEXRegime.NEGATIVE_HIGH
    
    def get_gex_signal(self, metrics: ExposureMetrics) -> dict:
        """
        GEX 기반 시그널 생성
        
        Returns:
            {
                'direction': 'long' | 'short' | 'neutral',
                'volatility_outlook': 'expanding' | 'contracting',
                'key_levels': {'zero_gamma': x, 'call_wall': y, 'put_wall': z},
                'confidence': 0.0 ~ 1.0
            }
        """
        result = {
            'direction': 'neutral',
            'volatility_outlook': 'stable',
            'key_levels': {
                'zero_gamma': metrics.zero_gamma_level,
                'call_wall': metrics.call_wall,
                'put_wall': metrics.put_wall
            },
            'confidence': 0.5
        }
        
        # Negative GEX → 변동성 확대 예상
        if metrics.is_negative_gex:
            result['volatility_outlook'] = 'expanding'
            result['confidence'] = min(0.9, 0.5 + abs(metrics.gex) / self.SIGNIFICANT_GEX_THRESHOLD * 0.4)
            
            # DEX 방향으로 모멘텀 예상
            if metrics.dex > 0:
                result['direction'] = 'long'
            elif metrics.dex < 0:
                result['direction'] = 'short'
        else:
            result['volatility_outlook'] = 'contracting'
            result['confidence'] = min(0.8, 0.5 + metrics.gex / self.SIGNIFICANT_GEX_THRESHOLD * 0.3)
        
        return result


# === Test ===

if __name__ == "__main__":
    from dataclasses import replace
    
    # 샘플 옵션 데이터
    sample_options = [
        OptionTicker(
            symbol="BTC-27JUN25-95000-P",
            underlying="BTC", strike=95000, option_type="P",
            gamma=0.00001, delta=-0.3, open_interest=500
        ),
        OptionTicker(
            symbol="BTC-27JUN25-100000-C",
            underlying="BTC", strike=100000, option_type="C",
            gamma=0.00002, delta=0.5, open_interest=1000
        ),
        OptionTicker(
            symbol="BTC-27JUN25-100000-P",
            underlying="BTC", strike=100000, option_type="P",
            gamma=0.00002, delta=-0.5, open_interest=800
        ),
        OptionTicker(
            symbol="BTC-27JUN25-105000-C",
            underlying="BTC", strike=105000, option_type="C",
            gamma=0.00001, delta=0.3, open_interest=1200
        ),
    ]
    
    engine = GreeksEngine(spot=100000)
    metrics = engine.calculate_gex(sample_options)
    
    print(f"=== GEX Analysis ===")
    print(f"Total GEX: ${metrics.gex:,.0f}")
    print(f"Total DEX: ${metrics.dex:,.0f}")
    print(f"Zero Gamma Level: ${metrics.zero_gamma_level:,.0f}")
    print(f"Call Wall: ${metrics.call_wall:,.0f}")
    print(f"Put Wall: ${metrics.put_wall:,.0f}")
    print(f"Regime: {metrics.regime.value}")
    
    signal = engine.get_gex_signal(metrics)
    print(f"\n=== Signal ===")
    print(f"Direction: {signal['direction']}")
    print(f"Volatility: {signal['volatility_outlook']}")
    print(f"Confidence: {signal['confidence']:.0%}")
