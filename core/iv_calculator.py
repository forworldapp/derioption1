"""
IV Calculation Engine
Version: 2.0.0

Black-Scholes 모델 기반 내재변동성 및 그릭스 계산.
암호화폐 옵션용으로 최적화 (배당수익률 = 0).

Example:
    >>> calc = IVCalculator()
    >>> iv = calc.calculate_iv(market_price=0.05, S=100000, K=100000, T=30/365, r=0.05)
    >>> greeks = calc.calculate_all_greeks(S=100000, K=100000, T=30/365, r=0.05, sigma=0.60)
"""

import numpy as np
from scipy.stats import norm
from scipy.optimize import brentq
from typing import Optional, Literal, Tuple, Dict, List
from dataclasses import dataclass


@dataclass
class Greeks:
    """
    옵션 그릭스
    
    Attributes:
        delta: 기초자산 가격 변화에 대한 옵션 가격 민감도
        gamma: 델타의 변화율
        theta: 시간 경과에 따른 가치 감소 (일별)
        vega: 변동성 1% 변화에 대한 민감도
        vanna: 기초자산 가격 변화에 대한 베가 민감도
        charm: 시간 경과에 따른 델타 변화
        iv: 내재변동성
    """
    delta: float
    gamma: float
    theta: float
    vega: float
    vanna: float = 0.0
    charm: float = 0.0
    iv: float = 0.0


class IVCalculator:
    """
    Black-Scholes 내재변동성 계산기
    
    암호화폐 옵션에 최적화:
    - 배당수익률 q = 0 (암호화폐는 배당 없음)
    - 연속 복리 모델
    - 변동성 범위: 1% ~ 500%
    
    Example:
        >>> calc = IVCalculator()
        >>> 
        >>> # BTC 옵션 IV 계산
        >>> # 현재가 $100,000, 행사가 $100,000, 만기 30일, 옵션가격 $5,000
        >>> iv = calc.calculate_iv(5000/100000, 100000, 100000, 30/365, 0.05, 'C')
        >>> print(f"IV: {iv:.2%}")
    """
    
    # 암호화폐는 배당이 없음
    DIVIDEND_YIELD = 0.0
    
    @staticmethod
    def black_scholes_price(
        S: float,           # 기초자산 가격
        K: float,           # 행사가
        T: float,           # 만기까지 시간 (년)
        r: float,           # 무위험이자율
        sigma: float,       # 변동성
        option_type: Literal['C', 'P'] = 'C'
    ) -> float:
        """
        Black-Scholes 옵션 가격 계산
        
        Formula:
            C = S × N(d₁) - K × e^(-rT) × N(d₂)
            P = K × e^(-rT) × N(-d₂) - S × N(-d₁)
        
        Args:
            S: 기초자산 가격
            K: 행사가
            T: 만기 (년)
            r: 무위험이자율
            sigma: 변동성
            option_type: 'C' (콜) or 'P' (풋)
            
        Returns:
            이론 옵션 가격
        """
        if T <= 0 or sigma <= 0:
            return 0.0
        
        sqrt_T = np.sqrt(T)
        d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
        d2 = d1 - sigma * sqrt_T
        
        if option_type.upper() == 'C':
            price = S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
        else:  # Put
            price = K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)
        
        return max(0.0, price)
    
    @staticmethod
    def calculate_iv(
        market_price: float,
        S: float,
        K: float,
        T: float,
        r: float,
        option_type: Literal['C', 'P'] = 'C',
        precision: float = 1e-6,
        min_vol: float = 0.01,
        max_vol: float = 5.0
    ) -> Optional[float]:
        """
        Brent 방법을 사용한 내재변동성 계산
        
        Args:
            market_price: 시장 옵션 가격
            S: 기초자산 가격
            K: 행사가
            T: 만기 (년)
            r: 무위험이자율
            option_type: 'C' or 'P'
            precision: 수렴 정밀도
            min_vol: 최소 변동성 (기본 1%)
            max_vol: 최대 변동성 (기본 500%)
            
        Returns:
            내재변동성 또는 None (계산 불가)
        """
        if market_price <= 0 or T <= 0 or S <= 0:
            return None
        
        # 내재가치 체크
        if option_type.upper() == 'C':
            intrinsic = max(0, S - K * np.exp(-r * T))
        else:
            intrinsic = max(0, K * np.exp(-r * T) - S)
        
        # 시장가격이 내재가치보다 낮으면 계산 불가
        if market_price < intrinsic * 0.99:  # 1% 여유
            return None
        
        def objective(sigma):
            return IVCalculator.black_scholes_price(S, K, T, r, sigma, option_type) - market_price
        
        try:
            iv = brentq(objective, min_vol, max_vol, xtol=precision)
            return iv
        except (ValueError, RuntimeError):
            return None
    
    @staticmethod
    def calculate_delta(
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: Literal['C', 'P'] = 'C'
    ) -> float:
        """
        델타 계산
        
        Call Delta = N(d₁)
        Put Delta = N(d₁) - 1
        """
        if T <= 0 or sigma <= 0:
            return 0.0
        
        d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
        
        if option_type.upper() == 'C':
            return norm.cdf(d1)
        else:
            return norm.cdf(d1) - 1
    
    @staticmethod
    def calculate_gamma(
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float
    ) -> float:
        """
        감마 계산 (콜/풋 동일)
        
        Gamma = N'(d₁) / (S × σ × √T)
        """
        if T <= 0 or sigma <= 0 or S <= 0:
            return 0.0
        
        sqrt_T = np.sqrt(T)
        d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
        
        return norm.pdf(d1) / (S * sigma * sqrt_T)
    
    @staticmethod
    def calculate_vega(
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float
    ) -> float:
        """
        베가 계산 (1% 변동성 변화당)
        
        Vega = S × N'(d₁) × √T / 100
        """
        if T <= 0 or sigma <= 0:
            return 0.0
        
        sqrt_T = np.sqrt(T)
        d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
        
        return S * norm.pdf(d1) * sqrt_T / 100
    
    @staticmethod
    def calculate_theta(
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: Literal['C', 'P'] = 'C'
    ) -> float:
        """
        세타 계산 (일별)
        """
        if T <= 0 or sigma <= 0:
            return 0.0
        
        sqrt_T = np.sqrt(T)
        d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
        d2 = d1 - sigma * sqrt_T
        
        term1 = -S * norm.pdf(d1) * sigma / (2 * sqrt_T)
        
        if option_type.upper() == 'C':
            term2 = -r * K * np.exp(-r * T) * norm.cdf(d2)
        else:
            term2 = r * K * np.exp(-r * T) * norm.cdf(-d2)
        
        return (term1 + term2) / 365  # Daily theta
    
    @staticmethod
    def calculate_vanna(
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float
    ) -> float:
        """
        Vanna 계산: ∂Delta/∂σ = ∂Vega/∂S
        
        Vanna = -N'(d₁) × d₂ / σ
        """
        if T <= 0 or sigma <= 0:
            return 0.0
        
        sqrt_T = np.sqrt(T)
        d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
        d2 = d1 - sigma * sqrt_T
        
        return -norm.pdf(d1) * d2 / sigma
    
    @staticmethod
    def calculate_charm(
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: Literal['C', 'P'] = 'C'
    ) -> float:
        """
        Charm 계산: ∂Delta/∂T (일별)
        
        Delta decay - 시간 경과에 따른 델타 변화
        """
        if T <= 0 or sigma <= 0:
            return 0.0
        
        sqrt_T = np.sqrt(T)
        d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
        d2 = d1 - sigma * sqrt_T
        
        charm = norm.pdf(d1) * (2 * r * T - d2 * sigma * sqrt_T) / (2 * T * sigma * sqrt_T)
        
        if option_type.upper() == 'P':
            charm = charm
        
        return charm / 365  # Daily
    
    @staticmethod
    def calculate_all_greeks(
        S: float,
        K: float,
        T: float,
        r: float,
        sigma: float,
        option_type: Literal['C', 'P'] = 'C'
    ) -> Greeks:
        """
        모든 그릭스 계산
        
        Returns:
            Greeks dataclass with all sensitivities
        """
        if T <= 0 or sigma <= 0:
            return Greeks(0, 0, 0, 0, 0, 0, sigma)
        
        return Greeks(
            delta=IVCalculator.calculate_delta(S, K, T, r, sigma, option_type),
            gamma=IVCalculator.calculate_gamma(S, K, T, r, sigma),
            theta=IVCalculator.calculate_theta(S, K, T, r, sigma, option_type),
            vega=IVCalculator.calculate_vega(S, K, T, r, sigma),
            vanna=IVCalculator.calculate_vanna(S, K, T, r, sigma),
            charm=IVCalculator.calculate_charm(S, K, T, r, sigma, option_type),
            iv=sigma
        )


def find_delta_strike(
    target_delta: float,
    spot: float,
    strikes: List[float],
    T: float,
    r: float,
    ivs: Dict[float, Dict[str, float]],
    option_type: Literal['C', 'P'] = 'P'
) -> Tuple[Optional[float], Optional[float]]:
    """
    특정 델타에 해당하는 행사가 찾기
    
    Args:
        target_delta: 목표 델타 (예: 0.25)
        spot: 현재가
        strikes: 행사가 리스트
        T: 만기 (년)
        r: 무위험이자율
        ivs: {strike: {'C': iv, 'P': iv}} 형태
        option_type: 'C' or 'P'
        
    Returns:
        (strike, iv) 튜플
    """
    best_strike = None
    best_iv = None
    min_diff = float('inf')
    
    for K in strikes:
        if K not in ivs:
            continue
        
        iv = ivs[K].get(option_type.upper())
        if not iv or iv <= 0:
            continue
        
        delta = IVCalculator.calculate_delta(spot, K, T, r, iv, option_type)
        
        # 풋은 음수 델타
        if option_type.upper() == 'P':
            delta = abs(delta)
        
        diff = abs(delta - target_delta)
        if diff < min_diff:
            min_diff = diff
            best_strike = K
            best_iv = iv
    
    return best_strike, best_iv


def find_atm_strike(
    spot: float,
    strikes: List[float]
) -> float:
    """ATM에 가장 가까운 행사가 찾기"""
    if not strikes:
        return spot
    
    return min(strikes, key=lambda k: abs(k - spot))


# === Test ===

if __name__ == "__main__":
    calc = IVCalculator()
    
    # BTC 옵션 예시: $100,000, 행사가 $100,000, 만기 30일
    S, K, T, r = 100000, 100000, 30/365, 0.05
    
    # 옵션 가격 $5,000 일 때 IV
    option_price = 5000
    iv = calc.calculate_iv(option_price, S, K, T, r, 'C')
    
    if iv:
        print(f"IV: {iv:.2%}")
        
        greeks = calc.calculate_all_greeks(S, K, T, r, iv, 'C')
        print(f"Delta: {greeks.delta:.4f}")
        print(f"Gamma: {greeks.gamma:.8f}")
        print(f"Theta: ${greeks.theta:.2f}/day")
        print(f"Vega: ${greeks.vega:.2f}/1%")
        print(f"Vanna: {greeks.vanna:.6f}")
        print(f"Charm: {greeks.charm:.6f}/day")
    else:
        print("IV calculation failed")
