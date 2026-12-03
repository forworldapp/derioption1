"""
Skew Analyzer
Version: 2.0.0

IV 스큐 분석 및 시그널 생성.
25-Delta Put/Call IV 차이를 통해 시장 심리 측정.

스큐 해석:
- 양수 (Put IV > Call IV): 하락 공포, 풋 프리미엄 높음
- 음수 (Call IV > Put IV): 상승 기대, 콜 프리미엄 높음
- 극단적 Z-Score: 역발상 시그널

Example:
    >>> analyzer = SkewAnalyzer()
    >>> result = analyzer.analyze(spot, strikes, ivs, T, r)
    >>> print(f"Skew: {result.skew:.2%}")
    >>> print(f"Z-Score: {result.zscore:.2f}")
"""

from dataclasses import dataclass, field
from datetime import datetime, date
from typing import List, Optional, Dict, Literal
from enum import Enum
import numpy as np

from .iv_calculator import IVCalculator, find_delta_strike


class MarketSentiment(Enum):
    """시장 심리"""
    EXTREME_FEAR = "extreme_fear"       # Z < -2
    FEAR = "fear"                       # -2 <= Z < -1
    NEUTRAL = "neutral"                 # -1 <= Z <= 1
    GREED = "greed"                     # 1 < Z <= 2
    EXTREME_GREED = "extreme_greed"     # Z > 2


class SignalType(Enum):
    """시그널 타입"""
    LONG = "long"
    SHORT = "short"
    NEUTRAL = "neutral"


@dataclass
class SkewData:
    """
    스큐 분석 결과
    
    Attributes:
        underlying: 기초자산
        expiry: 만기
        dte: 만기까지 일수
        spot_price: 현재가
        atm_iv: ATM 내재변동성
        iv_25d_put: 25-Delta 풋 IV
        iv_25d_call: 25-Delta 콜 IV
        strike_25d_put: 25-Delta 풋 행사가
        strike_25d_call: 25-Delta 콜 행사가
        skew: 25D 스큐 (Put IV - Call IV)
        skew_percent: 스큐 비율 (%)
        risk_reversal: Risk Reversal (Call IV - Put IV)
        butterfly: Butterfly (avg(wings) - ATM)
        zscore: Z-Score
        percentile: 백분위
        sentiment: 시장 심리
        timestamp: 분석 시간
    """
    underlying: str = ""
    expiry: str = ""
    dte: int = 0
    spot_price: float = 0.0
    atm_iv: float = 0.0
    iv_25d_put: float = 0.0
    iv_25d_call: float = 0.0
    strike_25d_put: float = 0.0
    strike_25d_call: float = 0.0
    skew: float = 0.0
    skew_percent: float = 0.0
    risk_reversal: float = 0.0
    butterfly: float = 0.0
    zscore: float = 0.0
    percentile: float = 0.0
    sentiment: MarketSentiment = MarketSentiment.NEUTRAL
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class SkewSignal:
    """스큐 기반 트레이딩 시그널"""
    underlying: str
    signal_type: SignalType
    confidence: float  # 0.0 ~ 1.0
    source: str
    skew_data: SkewData
    reason: str
    suggested_action: str
    timestamp: datetime = field(default_factory=datetime.now)


class SkewAnalyzer:
    """
    스큐 분석기
    
    25-Delta 옵션의 IV 차이를 분석하여 시장 심리 및 시그널 생성.
    
    Attributes:
        zscore_threshold: 극단 시그널 임계값 (기본 2.0)
        lookback_days: Z-Score 계산용 히스토리 기간
        
    Example:
        >>> analyzer = SkewAnalyzer()
        >>> 
        >>> # IV 데이터로 분석
        >>> ivs = {100000: {'C': 0.65, 'P': 0.70}, 105000: {'C': 0.60, 'P': 0.72}}
        >>> result = analyzer.analyze(
        ...     underlying="BTC",
        ...     spot=100000,
        ...     strikes=[95000, 100000, 105000, 110000],
        ...     ivs=ivs,
        ...     T=30/365,
        ...     r=0.05
        ... )
    """
    
    def __init__(
        self,
        zscore_threshold: float = 2.0,
        lookback_days: int = 30
    ):
        self.zscore_threshold = zscore_threshold
        self.lookback_days = lookback_days
        self._history: List[float] = []
    
    def analyze(
        self,
        underlying: str,
        spot: float,
        strikes: List[float],
        ivs: Dict[float, Dict[str, float]],
        T: float,
        r: float = 0.05,
        expiry: str = "",
        history: List[float] = None
    ) -> SkewData:
        """
        스큐 분석 수행
        
        Args:
            underlying: 기초자산
            spot: 현재가
            strikes: 행사가 리스트
            ivs: {strike: {'C': iv, 'P': iv}} 형태
            T: 만기 (년)
            r: 무위험이자율
            expiry: 만기 코드
            history: 과거 스큐 데이터 (Z-Score 계산용)
            
        Returns:
            SkewData with analysis results
        """
        # ATM IV
        atm_strike = min(strikes, key=lambda k: abs(k - spot))
        atm_iv = None
        if atm_strike in ivs:
            call_iv = ivs[atm_strike].get('C', 0)
            put_iv = ivs[atm_strike].get('P', 0)
            if call_iv and put_iv:
                atm_iv = (call_iv + put_iv) / 2
            else:
                atm_iv = call_iv or put_iv
        
        # 25-Delta 찾기
        strike_25d_put, iv_25d_put = find_delta_strike(
            0.25, spot, strikes, T, r, ivs, 'P'
        )
        strike_25d_call, iv_25d_call = find_delta_strike(
            0.25, spot, strikes, T, r, ivs, 'C'
        )
        
        # 스큐 계산
        skew = 0.0
        skew_percent = 0.0
        risk_reversal = 0.0
        butterfly = 0.0
        
        if iv_25d_put and iv_25d_call:
            # 25D Skew: Put IV - Call IV (양수 = 공포)
            skew = iv_25d_put - iv_25d_call
            
            # 스큐 비율 (ATM 대비 %)
            if atm_iv and atm_iv > 0:
                skew_percent = skew / atm_iv * 100
            
            # Risk Reversal: Call IV - Put IV (음수 = 공포)
            risk_reversal = iv_25d_call - iv_25d_put
            
            # Butterfly: (Put + Call) / 2 - ATM
            if atm_iv:
                butterfly = (iv_25d_put + iv_25d_call) / 2 - atm_iv
        
        # Z-Score
        use_history = history if history else self._history
        zscore = self._calculate_zscore(skew, use_history)
        
        # Percentile
        percentile = self._calculate_percentile(skew, use_history)
        
        # 심리 판정
        sentiment = self._determine_sentiment(zscore)
        
        # DTE
        dte = int(T * 365)
        
        return SkewData(
            underlying=underlying,
            expiry=expiry,
            dte=dte,
            spot_price=spot,
            atm_iv=atm_iv or 0,
            iv_25d_put=iv_25d_put or 0,
            iv_25d_call=iv_25d_call or 0,
            strike_25d_put=strike_25d_put or 0,
            strike_25d_call=strike_25d_call or 0,
            skew=skew,
            skew_percent=skew_percent,
            risk_reversal=risk_reversal,
            butterfly=butterfly,
            zscore=zscore,
            percentile=percentile,
            sentiment=sentiment
        )
    
    def generate_signal(
        self,
        skew_data: SkewData,
        mode: Literal['contrarian', 'trend'] = 'contrarian'
    ) -> Optional[SkewSignal]:
        """
        스큐 기반 시그널 생성
        
        Args:
            skew_data: 분석된 스큐 데이터
            mode: 'contrarian' (역발상) 또는 'trend' (추세추종)
            
        Returns:
            SkewSignal or None
        """
        zscore = skew_data.zscore
        
        # 중립 구간
        if abs(zscore) < self.zscore_threshold:
            return None
        
        # 역발상 모드 (기본)
        if mode == 'contrarian':
            if zscore > self.zscore_threshold:
                # 극단적 풋 프리미엄 → 역발상 롱
                return SkewSignal(
                    underlying=skew_data.underlying,
                    signal_type=SignalType.LONG,
                    confidence=min(0.9, 0.5 + abs(zscore) / 5),
                    source="skew_extreme_fear",
                    skew_data=skew_data,
                    reason=f"Extreme fear (Z-Score: {zscore:.2f}), contrarian long opportunity",
                    suggested_action="Consider long position, buy calls or sell puts"
                )
            elif zscore < -self.zscore_threshold:
                # 극단적 콜 프리미엄 → 역발상 숏
                return SkewSignal(
                    underlying=skew_data.underlying,
                    signal_type=SignalType.SHORT,
                    confidence=min(0.9, 0.5 + abs(zscore) / 5),
                    source="skew_extreme_greed",
                    skew_data=skew_data,
                    reason=f"Extreme greed (Z-Score: {zscore:.2f}), contrarian short opportunity",
                    suggested_action="Consider short position, buy puts or sell calls"
                )
        
        # 추세추종 모드
        else:
            if zscore > self.zscore_threshold:
                return SkewSignal(
                    underlying=skew_data.underlying,
                    signal_type=SignalType.SHORT,
                    confidence=min(0.7, 0.4 + abs(zscore) / 5),
                    source="skew_trend_fear",
                    skew_data=skew_data,
                    reason=f"Fear trend (Z-Score: {zscore:.2f})",
                    suggested_action="Follow fear trend, consider short"
                )
            elif zscore < -self.zscore_threshold:
                return SkewSignal(
                    underlying=skew_data.underlying,
                    signal_type=SignalType.LONG,
                    confidence=min(0.7, 0.4 + abs(zscore) / 5),
                    source="skew_trend_greed",
                    skew_data=skew_data,
                    reason=f"Greed trend (Z-Score: {zscore:.2f})",
                    suggested_action="Follow greed trend, consider long"
                )
        
        return None
    
    def add_to_history(self, skew: float):
        """히스토리에 스큐 추가"""
        self._history.append(skew)
        
        # 최대 lookback_days * 24 (시간별 데이터 가정)
        max_size = self.lookback_days * 24
        if len(self._history) > max_size:
            self._history = self._history[-max_size:]
    
    def _calculate_zscore(
        self, 
        current: float, 
        history: List[float]
    ) -> float:
        """Z-Score 계산"""
        if not history or len(history) < 2:
            return 0.0
        
        mean = np.mean(history)
        std = np.std(history)
        
        if std == 0:
            return 0.0
        
        return (current - mean) / std
    
    def _calculate_percentile(
        self, 
        current: float, 
        history: List[float]
    ) -> float:
        """백분위 계산"""
        if not history:
            return 50.0
        
        below = sum(1 for h in history if h < current)
        return below / len(history) * 100
    
    def _determine_sentiment(self, zscore: float) -> MarketSentiment:
        """Z-Score로 심리 판정"""
        # skew = put IV - call IV. Positive z-score is elevated put premium.
        if zscore > 2.5:
            return MarketSentiment.EXTREME_FEAR
        elif zscore > 1:
            return MarketSentiment.FEAR
        elif zscore < -2.5:
            return MarketSentiment.EXTREME_GREED
        elif zscore < -1:
            return MarketSentiment.GREED
        else:
            return MarketSentiment.NEUTRAL


# === Test ===

if __name__ == "__main__":
    analyzer = SkewAnalyzer()
    
    # 샘플 데이터
    underlying = "BTC"
    spot = 100000
    strikes = [90000, 95000, 100000, 105000, 110000]
    ivs = {
        90000: {'C': 0.80, 'P': 0.85},
        95000: {'C': 0.70, 'P': 0.75},
        100000: {'C': 0.65, 'P': 0.68},
        105000: {'C': 0.62, 'P': 0.72},
        110000: {'C': 0.60, 'P': 0.78},
    }
    T = 30 / 365
    
    # 히스토리 (시뮬레이션)
    history = [0.02 + np.random.randn() * 0.01 for _ in range(100)]
    
    result = analyzer.analyze(
        underlying=underlying,
        spot=spot,
        strikes=strikes,
        ivs=ivs,
        T=T,
        history=history
    )
    
    print(f"=== Skew Analysis: {underlying} ===")
    print(f"Spot: ${result.spot_price:,.0f}")
    print(f"ATM IV: {result.atm_iv:.2%}")
    print(f"25D Put IV: {result.iv_25d_put:.2%} @ ${result.strike_25d_put:,.0f}")
    print(f"25D Call IV: {result.iv_25d_call:.2%} @ ${result.strike_25d_call:,.0f}")
    print(f"Skew: {result.skew:.2%}")
    print(f"Risk Reversal: {result.risk_reversal:.2%}")
    print(f"Butterfly: {result.butterfly:.2%}")
    print(f"Z-Score: {result.zscore:.2f}")
    print(f"Percentile: {result.percentile:.0f}%")
    print(f"Sentiment: {result.sentiment.value}")
    
    signal = analyzer.generate_signal(result)
    if signal:
        print(f"\n=== Signal ===")
        print(f"Type: {signal.signal_type.value}")
        print(f"Confidence: {signal.confidence:.0%}")
        print(f"Reason: {signal.reason}")
