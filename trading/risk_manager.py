"""
Risk Manager - Position Risk Control
Version: 2.0.0

포지션 리스크 관리 및 제한.

Example:
    >>> manager = RiskManager(limits)
    >>> can_trade = manager.validate_order(order)
"""

from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Dict, List, Optional
from enum import Enum
from loguru import logger


@dataclass
class RiskLimits:
    """리스크 제한 설정"""
    max_position_size: float = 10.0       # 최대 포지션 크기
    max_order_size: float = 1.0           # 단일 주문 최대
    max_daily_loss_usd: float = 1000.0    # 일일 손실 한도
    max_delta_exposure: float = 5.0       # 델타 노출 한도
    max_gamma_exposure: float = 1.0       # 감마 노출 한도
    max_vega_exposure: float = 100.0      # 베가 노출 한도
    max_open_orders: int = 10             # 미체결 주문 수


@dataclass
class Position:
    """포지션 정보"""
    instrument: str
    size: float
    avg_price: float
    mark_price: float
    unrealized_pnl: float
    realized_pnl: float
    delta: float = 0.0
    gamma: float = 0.0
    vega: float = 0.0


class RiskStatus(Enum):
    """리스크 상태"""
    OK = "ok"
    WARNING = "warning"
    CRITICAL = "critical"
    BLOCKED = "blocked"


@dataclass
class RiskReport:
    """리스크 리포트"""
    status: RiskStatus
    total_position_size: float
    total_delta: float
    total_gamma: float
    total_vega: float
    daily_pnl: float
    open_orders: int
    violations: List[str] = field(default_factory=list)


class RiskManager:
    """
    리스크 관리자
    
    Example:
        >>> limits = RiskLimits(max_daily_loss_usd=500)
        >>> manager = RiskManager(limits)
        >>> 
        >>> # 주문 검증
        >>> if manager.can_place_order(amount=0.5):
        ...     # 주문 실행
    """
    
    def __init__(self, limits: RiskLimits = None):
        self.limits = limits or RiskLimits()
        self.positions: Dict[str, Position] = {}
        self.daily_pnl: float = 0.0
        self.daily_pnl_date: date = date.today()
        self.open_order_count: int = 0
    
    def update_position(self, position: Position):
        """포지션 업데이트"""
        self.positions[position.instrument] = position
    
    def remove_position(self, instrument: str):
        """포지션 제거"""
        if instrument in self.positions:
            del self.positions[instrument]
    
    def add_realized_pnl(self, pnl: float):
        """실현 손익 추가"""
        # 날짜 변경 체크
        if self.daily_pnl_date != date.today():
            self.daily_pnl = 0.0
            self.daily_pnl_date = date.today()
        
        self.daily_pnl += pnl
    
    def get_total_delta(self) -> float:
        """총 델타"""
        return sum(p.delta * p.size for p in self.positions.values())
    
    def get_total_gamma(self) -> float:
        """총 감마"""
        return sum(p.gamma * p.size for p in self.positions.values())
    
    def get_total_vega(self) -> float:
        """총 베가"""
        return sum(p.vega * p.size for p in self.positions.values())
    
    def get_total_position_size(self) -> float:
        """총 포지션 크기"""
        return sum(abs(p.size) for p in self.positions.values())
    
    def get_unrealized_pnl(self) -> float:
        """미실현 손익"""
        return sum(p.unrealized_pnl for p in self.positions.values())
    
    def can_place_order(self, amount: float) -> bool:
        """주문 가능 여부"""
        # 단일 주문 크기
        if abs(amount) > self.limits.max_order_size:
            logger.warning(f"Order size {amount} exceeds limit {self.limits.max_order_size}")
            return False
        
        # 총 포지션
        new_total = self.get_total_position_size() + abs(amount)
        if new_total > self.limits.max_position_size:
            logger.warning(f"Total position would exceed limit: {new_total} > {self.limits.max_position_size}")
            return False
        
        # 일일 손실
        if self.daily_pnl < -self.limits.max_daily_loss_usd:
            logger.warning(f"Daily loss limit reached: ${self.daily_pnl:.2f}")
            return False
        
        # 미체결 주문 수
        if self.open_order_count >= self.limits.max_open_orders:
            logger.warning(f"Max open orders reached: {self.open_order_count}")
            return False
        
        return True
    
    def get_risk_report(self) -> RiskReport:
        """리스크 리포트 생성"""
        violations = []
        
        total_pos = self.get_total_position_size()
        total_delta = self.get_total_delta()
        total_gamma = self.get_total_gamma()
        total_vega = self.get_total_vega()
        
        # 위반 체크
        if total_pos > self.limits.max_position_size * 0.8:
            violations.append(f"Position size at {total_pos/self.limits.max_position_size*100:.0f}%")
        
        if abs(total_delta) > self.limits.max_delta_exposure * 0.8:
            violations.append(f"Delta exposure at {abs(total_delta)/self.limits.max_delta_exposure*100:.0f}%")
        
        if self.daily_pnl < -self.limits.max_daily_loss_usd * 0.8:
            violations.append(f"Daily PnL at {abs(self.daily_pnl)/self.limits.max_daily_loss_usd*100:.0f}%")
        
        # 상태 결정
        if self.daily_pnl < -self.limits.max_daily_loss_usd:
            status = RiskStatus.BLOCKED
        elif len(violations) > 2:
            status = RiskStatus.CRITICAL
        elif violations:
            status = RiskStatus.WARNING
        else:
            status = RiskStatus.OK
        
        return RiskReport(
            status=status,
            total_position_size=total_pos,
            total_delta=total_delta,
            total_gamma=total_gamma,
            total_vega=total_vega,
            daily_pnl=self.daily_pnl,
            open_orders=self.open_order_count,
            violations=violations
        )
