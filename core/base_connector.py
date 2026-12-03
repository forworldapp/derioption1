"""
Base Exchange Connector - Abstract Interface
Version: 2.0.0

다중 거래소 지원을 위한 추상 기본 클래스.
이 인터페이스를 구현하여 Deribit, Binance, OKX 등 다른 거래소도 지원 가능.

Example:
    >>> class DeribitConnector(BaseExchangeConnector):
    ...     async def connect(self) -> bool:
    ...         # Deribit 전용 연결 로직
    ...         pass
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Dict, Any
from enum import Enum


class OptionType(Enum):
    """옵션 타입"""
    CALL = "C"
    PUT = "P"


@dataclass
class OptionInstrument:
    """
    옵션 상품 정보 (거래소 공통)
    
    Attributes:
        symbol: 거래소 상품 코드 (예: BTC-27JUN25-100000-C)
        underlying: 기초자산 (BTC, ETH, SOL)
        strike: 행사가
        expiry: 만기일 (ISO 형식)
        option_type: C (콜) 또는 P (풋)
        expiry_timestamp: 만기 타임스탬프 (ms)
    """
    symbol: str
    underlying: str
    strike: float
    expiry: str
    option_type: str
    expiry_timestamp: int = 0
    
    @property
    def dte(self) -> int:
        """Days to Expiration 계산"""
        if self.expiry_timestamp:
            expiry_dt = datetime.fromtimestamp(self.expiry_timestamp / 1000)
            return max(0, (expiry_dt - datetime.now()).days)
        return 0
    
    @property
    def is_call(self) -> bool:
        return self.option_type.upper() == "C"
    
    @property
    def is_put(self) -> bool:
        return self.option_type.upper() == "P"


@dataclass
class OptionTicker:
    """
    옵션 시세 정보 (거래소 공통)
    
    Attributes:
        symbol: 거래소 상품 코드
        underlying: 기초자산
        strike: 행사가
        option_type: 옵션 타입
        bid: 매수 호가
        ask: 매도 호가
        mark_price: 마크 가격
        last_price: 최종 체결가
        iv: 내재변동성 (거래소 제공)
        delta: 델타
        gamma: 감마
        theta: 세타
        vega: 베가
        volume_24h: 24시간 거래량
        open_interest: 미결제약정
        timestamp: 데이터 시간
    """
    symbol: str
    underlying: str
    strike: float
    option_type: str
    bid: float = 0.0
    ask: float = 0.0
    mark_price: float = 0.0
    last_price: float = 0.0
    iv: float = 0.0
    delta: float = 0.0
    gamma: float = 0.0
    theta: float = 0.0
    vega: float = 0.0
    volume_24h: float = 0.0
    open_interest: float = 0.0
    timestamp: int = 0
    expiry: str = ""
    forward: float = 0.0
    
    @property
    def mid_price(self) -> float:
        """중간 가격"""
        if self.bid > 0 and self.ask > 0:
            return (self.bid + self.ask) / 2
        return self.mark_price
    
    @property
    def spread(self) -> float:
        """스프레드 (%)"""
        if self.mid_price > 0:
            return (self.ask - self.bid) / self.mid_price * 100
        return 0.0


@dataclass
class OptionChain:
    """
    옵션 체인 (특정 만기의 모든 행사가)
    
    Attributes:
        underlying: 기초자산
        expiry: 만기일
        spot_price: 기초자산 현재가
        index_price: 지수 가격
        options: 옵션 시세 리스트
        timestamp: 데이터 시간
    """
    underlying: str
    expiry: str
    spot_price: float
    index_price: float
    options: List[OptionTicker] = field(default_factory=list)
    timestamp: int = 0
    
    @property
    def strikes(self) -> List[float]:
        """유니크 행사가 리스트"""
        return sorted(set(opt.strike for opt in self.options))
    
    @property
    def calls(self) -> List[OptionTicker]:
        """콜 옵션만"""
        return [opt for opt in self.options if opt.option_type.upper() == "C"]
    
    @property
    def puts(self) -> List[OptionTicker]:
        """풋 옵션만"""
        return [opt for opt in self.options if opt.option_type.upper() == "P"]
    
    def get_option(self, strike: float, option_type: str) -> Optional[OptionTicker]:
        """특정 행사가/타입 옵션 조회"""
        for opt in self.options:
            if opt.strike == strike and opt.option_type.upper() == option_type.upper():
                return opt
        return None
    
    @property
    def total_call_oi(self) -> float:
        """콜 옵션 총 미결제약정"""
        return sum(opt.open_interest for opt in self.calls)
    
    @property
    def total_put_oi(self) -> float:
        """풋 옵션 총 미결제약정"""
        return sum(opt.open_interest for opt in self.puts)
    
    @property
    def put_call_ratio(self) -> float:
        """Put/Call 비율 (OI 기준)"""
        if self.total_call_oi > 0:
            return self.total_put_oi / self.total_call_oi
        return 0.0


class BaseExchangeConnector(ABC):
    """
    거래소 커넥터 추상 인터페이스
    
    모든 거래소 커넥터는 이 클래스를 상속받아 구현.
    REST API와 WebSocket을 모두 지원하도록 설계.
    
    Example:
        >>> connector = DeribitConnector(config)
        >>> await connector.connect()
        >>> instruments = await connector.get_instruments("BTC")
        >>> chain = await connector.get_option_chain("BTC", "27JUN25")
    """
    
    @property
    @abstractmethod
    def name(self) -> str:
        """거래소 이름"""
        ...
    
    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """연결 상태"""
        ...
    
    @abstractmethod
    async def connect(self) -> bool:
        """
        API 연결 및 인증
        
        Returns:
            성공 여부
        """
        ...
    
    @abstractmethod
    async def disconnect(self) -> None:
        """연결 종료"""
        ...
    
    @abstractmethod
    async def get_instruments(
        self, 
        underlying: str,
        expired: bool = False
    ) -> List[OptionInstrument]:
        """
        옵션 상품 목록 조회
        
        Args:
            underlying: 기초자산 (BTC, ETH)
            expired: 만기된 상품 포함 여부
            
        Returns:
            옵션 상품 리스트
        """
        ...
    
    @abstractmethod
    async def get_ticker(self, symbol: str) -> Optional[OptionTicker]:
        """
        개별 옵션 시세 조회
        
        Args:
            symbol: 거래소 상품 코드
            
        Returns:
            옵션 시세 정보
        """
        ...
    
    @abstractmethod
    async def get_option_chain(
        self, 
        underlying: str, 
        expiry: str
    ) -> Optional[OptionChain]:
        """
        특정 만기 옵션 체인 조회
        
        Args:
            underlying: 기초자산
            expiry: 만기일 코드
            
        Returns:
            옵션 체인 데이터
        """
        ...
    
    @abstractmethod
    async def get_index_price(self, underlying: str) -> float:
        """
        기초자산 지수 가격 조회
        
        Args:
            underlying: 기초자산
            
        Returns:
            지수 가격
        """
        ...
    
    @abstractmethod
    async def get_all_tickers(
        self, 
        underlying: str
    ) -> List[OptionTicker]:
        """
        전체 옵션 시세 조회 (벌크)
        
        Args:
            underlying: 기초자산
            
        Returns:
            모든 옵션 시세 리스트
        """
        ...
    
    # === Optional: WebSocket Methods ===
    
    async def subscribe_ticker(
        self, 
        symbols: List[str], 
        callback
    ) -> None:
        """
        실시간 시세 구독 (WebSocket)
        
        Args:
            symbols: 구독할 상품 코드 리스트
            callback: 데이터 수신 콜백 함수
        """
        raise NotImplementedError("WebSocket not implemented")
    
    async def unsubscribe_ticker(self, symbols: List[str]) -> None:
        """실시간 구독 해제"""
        raise NotImplementedError("WebSocket not implemented")
