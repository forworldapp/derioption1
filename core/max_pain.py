"""
Max Pain Calculator
Version: 2.0.0

OI 기반 Max Pain (최대 고통 가격) 계산.
옵션 만기 시 옵션 매수자들이 최대 손실을 보는 가격 수준.

Max Pain Theory:
- 옵션 매도자(주로 마켓메이커)가 이익을 극대화하려면
  옵션 매수자의 손실이 최대가 되어야 함
- 만기일에 가격이 Max Pain 수준으로 수렴하는 경향

Example:
    >>> from core.max_pain import MaxPainCalculator
    >>> calc = MaxPainCalculator(option_chain)
    >>> result = calc.calculate()
    >>> print(f"Max Pain: ${result['max_pain']:,.0f}")
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import numpy as np

from .base_connector import OptionTicker, OptionChain


@dataclass
class MaxPainResult:
    """
    Max Pain 계산 결과
    
    Attributes:
        max_pain: 최대 고통 가격
        pain_by_strike: 행사가별 총 손실
        call_wall: 콜 OI 최대 행사가
        put_wall: 풋 OI 최대 행사가
        call_oi_by_strike: 행사가별 콜 OI
        put_oi_by_strike: 행사가별 풋 OI
        total_call_oi: 총 콜 OI
        total_put_oi: 총 풋 OI
        put_call_ratio: P/C 비율
    """
    max_pain: float = 0.0
    pain_by_strike: Dict[float, float] = field(default_factory=dict)
    call_wall: float = 0.0
    put_wall: float = 0.0
    call_oi_by_strike: Dict[float, float] = field(default_factory=dict)
    put_oi_by_strike: Dict[float, float] = field(default_factory=dict)
    total_call_oi: float = 0.0
    total_put_oi: float = 0.0
    
    @property
    def put_call_ratio(self) -> float:
        """Put/Call Ratio"""
        if self.total_call_oi > 0:
            return self.total_put_oi / self.total_call_oi
        return 0.0
    
    def get_distance_from_spot(self, spot: float) -> float:
        """현재가와 Max Pain 간 거리 (%)"""
        if self.max_pain > 0:
            return (self.max_pain - spot) / spot * 100
        return 0.0


class MaxPainCalculator:
    """
    Max Pain 계산기
    
    각 행사가에서 모든 옵션이 만기될 때의
    옵션 매수자 총 손실을 계산하고,
    손실이 최대인 행사가를 Max Pain으로 결정.
    
    계산 방식:
    1. 각 테스트 가격에서 모든 옵션의 내재가치 계산
    2. 콜: max(0, test_price - strike) × OI
    3. 풋: max(0, strike - test_price) × OI
    4. 총 손실 = 콜 손실 + 풋 손실
    5. 손실 최소 지점 = Max Pain
    
    Example:
        >>> calc = MaxPainCalculator(chain.options)
        >>> result = calc.calculate()
        >>> print(f"Max Pain: ${result.max_pain:,.0f}")
        >>> print(f"Call Wall: ${result.call_wall:,.0f}")
        >>> print(f"Put Wall: ${result.put_wall:,.0f}")
    """
    
    def __init__(self, options: List[OptionTicker] = None):
        self.options = options or []
        self._call_oi = {}
        self._put_oi = {}
        self._strikes = []
    
    def calculate(self, options: List[OptionTicker] = None, inverse: bool = False) -> MaxPainResult:
        """
        Max Pain 계산
        
        Args:
            options: 옵션 시세 리스트 (None이면 생성자에서 전달받은 것 사용)
            inverse: True면 데리빗 통화옵션 페이오프 max(S-K, 0) / S (코인 단위)
            
        Returns:
            MaxPainResult with all metrics
        """
        if options:
            self.options = options
        
        if not self.options:
            return MaxPainResult()
        
        # OI 집계
        self._aggregate_oi()
        
        if not self._strikes:
            return MaxPainResult()
        
        # 각 행사가를 테스트 가격으로 하여 총 손실 계산
        pain_by_strike = {}
        
        for test_price in self._strikes:
            if inverse and test_price <= 0:
                continue
            total_pain = 0.0
            
            # 콜 옵션 손실 (가격 상승 시 콜 매수자 이익 = 매도자 손실)
            for strike, oi in self._call_oi.items():
                if test_price > strike:
                    intrinsic = test_price - strike
                    if inverse:
                        intrinsic = intrinsic / test_price
                    total_pain += intrinsic * oi
            
            # 풋 옵션 손실 (가격 하락 시 풋 매수자 이익 = 매도자 손실)
            for strike, oi in self._put_oi.items():
                if test_price < strike:
                    intrinsic = strike - test_price
                    if inverse:
                        intrinsic = intrinsic / test_price
                    total_pain += intrinsic * oi
            
            pain_by_strike[test_price] = total_pain
        
        # Max Pain = 손실 최소 지점 = 옵션 매수자 관점에서 최대 손실
        # (반전: 옵션 매도자 관점에서 최대 이익)
        max_pain = min(pain_by_strike, key=pain_by_strike.get)
        
        # Call/Put Walls
        call_wall = max(self._call_oi, key=self._call_oi.get) if self._call_oi else 0
        put_wall = max(self._put_oi, key=self._put_oi.get) if self._put_oi else 0
        
        return MaxPainResult(
            max_pain=max_pain,
            pain_by_strike=pain_by_strike,
            call_wall=call_wall,
            put_wall=put_wall,
            call_oi_by_strike=self._call_oi.copy(),
            put_oi_by_strike=self._put_oi.copy(),
            total_call_oi=sum(self._call_oi.values()),
            total_put_oi=sum(self._put_oi.values())
        )
    
    def calculate_from_chain(self, chain: OptionChain) -> MaxPainResult:
        """OptionChain에서 직접 계산"""
        return self.calculate(chain.options)
    
    def _aggregate_oi(self):
        """행사가별 OI 집계"""
        self._call_oi = {}
        self._put_oi = {}
        
        for opt in self.options:
            strike = opt.strike
            oi = opt.open_interest
            opt_type = opt.option_type.upper()
            
            if oi <= 0:
                continue
            
            if opt_type == 'C':
                self._call_oi[strike] = self._call_oi.get(strike, 0) + oi
            else:
                self._put_oi[strike] = self._put_oi.get(strike, 0) + oi
        
        # 유니크 행사가
        self._strikes = sorted(set(self._call_oi.keys()) | set(self._put_oi.keys()))
    
    def get_max_pain_signal(
        self, 
        result: MaxPainResult, 
        spot: float,
        dte: int
    ) -> dict:
        """
        Max Pain 기반 시그널 생성
        
        Args:
            result: MaxPainResult
            spot: 현재가
            dte: 만기까지 일수
            
        Returns:
            Signal dictionary
        """
        if result.max_pain <= 0:
            return {'signal': 'neutral', 'confidence': 0}
        
        distance_pct = result.get_distance_from_spot(spot)
        
        # 만기 3일 이내 + 5% 이상 Gap 시 수렴 시그널
        if dte <= 3 and abs(distance_pct) >= 5:
            direction = 'long' if distance_pct > 0 else 'short'
            confidence = min(0.8, 0.5 + abs(distance_pct) / 20)
            
            return {
                'signal': 'convergence',
                'direction': direction,
                'target': result.max_pain,
                'distance_pct': distance_pct,
                'confidence': confidence,
                'reason': f"Max Pain convergence expected (gap: {distance_pct:+.1f}%)"
            }
        
        return {
            'signal': 'neutral',
            'max_pain': result.max_pain,
            'distance_pct': distance_pct,
            'confidence': 0.3
        }


def get_oi_distribution(options: List[OptionTicker]) -> dict:
    """
    행사가별 OI 분포 반환
    
    Returns:
        {
            'strikes': [행사가],
            'call_oi': [콜 OI],
            'put_oi': [풋 OI]
        }
    """
    call_oi = {}
    put_oi = {}
    
    for opt in options:
        strike = opt.strike
        oi = opt.open_interest
        
        if opt.option_type.upper() == 'C':
            call_oi[strike] = call_oi.get(strike, 0) + oi
        else:
            put_oi[strike] = put_oi.get(strike, 0) + oi
    
    strikes = sorted(set(call_oi.keys()) | set(put_oi.keys()))
    
    return {
        'strikes': strikes,
        'call_oi': [call_oi.get(k, 0) for k in strikes],
        'put_oi': [put_oi.get(k, 0) for k in strikes]
    }


# === Test ===

if __name__ == "__main__":
    # 샘플 데이터
    sample_options = [
        OptionTicker(
            symbol="BTC-27JUN25-90000-P",
            underlying="BTC", strike=90000, option_type="P",
            open_interest=500
        ),
        OptionTicker(
            symbol="BTC-27JUN25-95000-P",
            underlying="BTC", strike=95000, option_type="P",
            open_interest=1000
        ),
        OptionTicker(
            symbol="BTC-27JUN25-100000-C",
            underlying="BTC", strike=100000, option_type="C",
            open_interest=800
        ),
        OptionTicker(
            symbol="BTC-27JUN25-100000-P",
            underlying="BTC", strike=100000, option_type="P",
            open_interest=600
        ),
        OptionTicker(
            symbol="BTC-27JUN25-105000-C",
            underlying="BTC", strike=105000, option_type="C",
            open_interest=1200
        ),
        OptionTicker(
            symbol="BTC-27JUN25-110000-C",
            underlying="BTC", strike=110000, option_type="C",
            open_interest=400
        ),
    ]
    
    calc = MaxPainCalculator(sample_options)
    result = calc.calculate()
    
    print(f"=== Max Pain Analysis ===")
    print(f"Max Pain: ${result.max_pain:,.0f}")
    print(f"Call Wall: ${result.call_wall:,.0f}")
    print(f"Put Wall: ${result.put_wall:,.0f}")
    print(f"Total Call OI: {result.total_call_oi:,.0f}")
    print(f"Total Put OI: {result.total_put_oi:,.0f}")
    print(f"P/C Ratio: {result.put_call_ratio:.2f}")
    
    # 시그널
    spot = 97000
    signal = calc.get_max_pain_signal(result, spot, dte=2)
    print(f"\n=== Signal ===")
    print(f"Signal: {signal['signal']}")
    print(f"Distance from spot: {result.get_distance_from_spot(spot):+.1f}%")
