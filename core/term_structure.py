"""
Term Structure Analyzer
Version: 2.0.0

만기별 ATM IV 기간구조 분석.
Contango/Backwardation 감지.

Example:
    >>> analyzer = TermStructureAnalyzer()
    >>> result = analyzer.analyze(expirations_data)
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from enum import Enum
import numpy as np


class TermStructureShape(Enum):
    """기간구조 형태"""
    CONTANGO = "contango"           # 장기 IV > 단기 IV (정상)
    BACKWARDATION = "backwardation" # 단기 IV > 장기 IV (역전)
    FLAT = "flat"                   # 평탄
    HUMPED = "humped"               # 볼록 (중간 만기 높음)


@dataclass
class ExpiryData:
    """만기별 데이터"""
    expiry: str
    dte: int
    atm_iv: float
    atm_strike: float
    skew_25d: float = 0.0
    volume: float = 0.0
    oi: float = 0.0


@dataclass
class TermStructureResult:
    """기간구조 분석 결과"""
    shape: TermStructureShape
    expirations: List[ExpiryData]
    front_iv: float              # 최단기 ATM IV
    back_iv: float               # 최장기 ATM IV
    spread: float                # back - front
    slope: float                 # 기울기 (bps per day)
    is_inverted: bool
    description: str


class TermStructureAnalyzer:
    """
    IV 기간구조 분석기
    
    만기별 ATM IV를 분석하여 시장 기대 파악.
    
    해석:
    - Contango (정상): 장기 불확실성 > 단기, 안정적 시장
    - Backwardation (역전): 단기 불안, 이벤트 임박
    
    Example:
        >>> analyzer = TermStructureAnalyzer()
        >>> 
        >>> # 만기별 데이터
        >>> exp_data = [
        ...     ExpiryData(expiry='27JAN25', dte=3, atm_iv=0.65),
        ...     ExpiryData(expiry='31JAN25', dte=7, atm_iv=0.60),
        ...     ExpiryData(expiry='28FEB25', dte=35, atm_iv=0.55),
        ... ]
        >>> 
        >>> result = analyzer.analyze(exp_data)
    """
    
    # 평탄 판정 임계값
    FLAT_THRESHOLD = 0.02  # 2%
    
    def __init__(self):
        pass
    
    def analyze(
        self, 
        expirations: List[ExpiryData]
    ) -> TermStructureResult:
        """
        기간구조 분석
        
        Args:
            expirations: 만기별 데이터 리스트 (DTE 순 정렬 권장)
            
        Returns:
            TermStructureResult
        """
        if not expirations:
            return TermStructureResult(
                shape=TermStructureShape.FLAT,
                expirations=[],
                front_iv=0, back_iv=0, spread=0, slope=0,
                is_inverted=False,
                description="No data"
            )
        
        # DTE 순 정렬
        sorted_exp = sorted(expirations, key=lambda x: x.dte)
        
        # 최단기 / 최장기
        front = sorted_exp[0]
        back = sorted_exp[-1]
        
        front_iv = front.atm_iv
        back_iv = back.atm_iv
        spread = back_iv - front_iv
        
        # 기울기 (bps per day)
        if back.dte > front.dte:
            slope = (back_iv - front_iv) / (back.dte - front.dte) * 10000
        else:
            slope = 0
        
        # 형태 판정
        shape = self._determine_shape(sorted_exp)
        is_inverted = spread < 0
        
        # 설명
        description = self._generate_description(shape, front_iv, back_iv, spread)
        
        return TermStructureResult(
            shape=shape,
            expirations=sorted_exp,
            front_iv=front_iv,
            back_iv=back_iv,
            spread=spread,
            slope=slope,
            is_inverted=is_inverted,
            description=description
        )
    
    def _determine_shape(
        self, 
        sorted_exp: List[ExpiryData]
    ) -> TermStructureShape:
        """기간구조 형태 판정"""
        if len(sorted_exp) < 2:
            return TermStructureShape.FLAT
        
        ivs = [e.atm_iv for e in sorted_exp]
        
        # 스프레드
        spread = ivs[-1] - ivs[0]
        
        if abs(spread) < self.FLAT_THRESHOLD:
            return TermStructureShape.FLAT
        
        # Humped: 중간 만기가 가장 높음
        if len(ivs) >= 3:
            max_idx = np.argmax(ivs)
            if 0 < max_idx < len(ivs) - 1:
                return TermStructureShape.HUMPED
        
        if spread > 0:
            return TermStructureShape.CONTANGO
        else:
            return TermStructureShape.BACKWARDATION
    
    def _generate_description(
        self, 
        shape: TermStructureShape,
        front_iv: float,
        back_iv: float,
        spread: float
    ) -> str:
        """설명 생성"""
        shape_desc = {
            TermStructureShape.CONTANGO: "정상 기간구조 (장기 IV > 단기 IV)",
            TermStructureShape.BACKWARDATION: "역전 기간구조 (단기 IV > 장기 IV) - 단기 불안",
            TermStructureShape.FLAT: "평탄한 기간구조",
            TermStructureShape.HUMPED: "볼록 기간구조 (중간 만기 높음)"
        }
        
        return (
            f"{shape_desc[shape]} | "
            f"Front: {front_iv:.1%}, Back: {back_iv:.1%}, "
            f"Spread: {spread:+.1%}"
        )
    
    def get_signal(
        self, 
        result: TermStructureResult
    ) -> dict:
        """기간구조 기반 시그널"""
        signal = {
            'term_structure': result.shape.value,
            'signal': 'neutral',
            'confidence': 0.5,
            'reason': ''
        }
        
        if result.shape == TermStructureShape.BACKWARDATION:
            signal['signal'] = 'caution'
            signal['confidence'] = 0.7
            signal['reason'] = "Term structure inverted - short-term uncertainty"
        
        elif result.shape == TermStructureShape.CONTANGO:
            if result.spread > 0.05:  # 5% 이상 스프레드
                signal['signal'] = 'stable'
                signal['confidence'] = 0.6
                signal['reason'] = "Healthy term structure - stable market"
        
        elif result.shape == TermStructureShape.HUMPED:
            signal['signal'] = 'event'
            signal['confidence'] = 0.6
            signal['reason'] = "Humped structure - possible event expected"
        
        return signal


def extract_expiry_data_from_chains(
    chains: Dict[str, 'OptionChain'],
    spot: float
) -> List[ExpiryData]:
    """
    여러 옵션 체인에서 만기별 데이터 추출
    
    Args:
        chains: {expiry: OptionChain} 딕셔너리
        spot: 현재가
        
    Returns:
        List[ExpiryData]
    """
    result = []
    
    for expiry, chain in chains.items():
        if not chain.options:
            continue
        
        # ATM 찾기
        atm_strike = min(chain.strikes, key=lambda k: abs(k - spot))
        
        # ATM IV 계산 (콜/풋 평균)
        atm_ivs = []
        for opt in chain.options:
            if opt.strike == atm_strike and opt.iv > 0:
                atm_ivs.append(opt.iv)
        
        if not atm_ivs:
            continue
        
        atm_iv = np.mean(atm_ivs)
        
        # DTE 추정 (첫 번째 옵션에서)
        dte = 0
        for opt in chain.options:
            if hasattr(opt, 'expiry_timestamp') and opt.symbol:
                # 파싱 로직
                pass
        
        result.append(ExpiryData(
            expiry=expiry,
            dte=dte,
            atm_iv=atm_iv,
            atm_strike=atm_strike,
            oi=chain.total_call_oi + chain.total_put_oi
        ))
    
    return result


# === Test ===

if __name__ == "__main__":
    analyzer = TermStructureAnalyzer()
    
    # 샘플: Backwardation
    exp_data = [
        ExpiryData(expiry='27JAN25', dte=3, atm_iv=0.72, atm_strike=100000),
        ExpiryData(expiry='31JAN25', dte=7, atm_iv=0.68, atm_strike=100000),
        ExpiryData(expiry='28FEB25', dte=35, atm_iv=0.62, atm_strike=100000),
        ExpiryData(expiry='28MAR25', dte=63, atm_iv=0.58, atm_strike=100000),
    ]
    
    result = analyzer.analyze(exp_data)
    
    print(f"=== Term Structure Analysis ===")
    print(f"Shape: {result.shape.value}")
    print(f"Front IV: {result.front_iv:.2%}")
    print(f"Back IV: {result.back_iv:.2%}")
    print(f"Spread: {result.spread:+.2%}")
    print(f"Slope: {result.slope:+.1f} bps/day")
    print(f"Inverted: {result.is_inverted}")
    print(f"\n{result.description}")
    
    signal = analyzer.get_signal(result)
    print(f"\nSignal: {signal['signal']}")
