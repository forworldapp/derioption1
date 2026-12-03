"""
Deribit API Connector
Version: 2.0.0

Deribit 거래소 REST API 및 WebSocket 연동.
JSON-RPC 2.0 프로토콜 사용.

API Documentation: https://docs.deribit.com/

Example:
    >>> from core.deribit_connector import DeribitConnector, DeribitConfig
    >>> config = DeribitConfig(client_id="xxx", client_secret="yyy")
    >>> connector = DeribitConnector(config)
    >>> await connector.connect()
    >>> instruments = await connector.get_instruments("BTC")
"""

import asyncio
import aiohttp
import json
import time
import os
from datetime import datetime
from typing import Optional, List, Dict, Any, Callable
from dataclasses import dataclass, field
from loguru import logger

from .base_connector import (
    BaseExchangeConnector,
    OptionInstrument,
    OptionTicker,
    OptionChain,
)


@dataclass
class DeribitConfig:
    """
    Deribit API 설정
    
    Attributes:
        client_id: API Client ID
        client_secret: API Client Secret
        environment: 'test' 또는 'production'
    """
    client_id: str = ""
    client_secret: str = ""
    environment: str = "test"
    
    # Rate limiting
    requests_per_second: float = 5.0
    
    # Timeouts
    connect_timeout: int = 10
    read_timeout: int = 30
    
    @classmethod
    def from_env(cls) -> 'DeribitConfig':
        """환경 변수에서 설정 로드"""
        return cls(
            client_id=os.getenv("DERIBIT_CLIENT_ID", ""),
            client_secret=os.getenv("DERIBIT_CLIENT_SECRET", ""),
            environment=os.getenv("DERIBIT_ENV", "test"),
        )
    
    @property
    def http_url(self) -> str:
        """HTTP API URL"""
        if self.environment == "production":
            return "https://www.deribit.com/api/v2"
        return "https://test.deribit.com/api/v2"
    
    @property
    def ws_url(self) -> str:
        """WebSocket URL"""
        if self.environment == "production":
            return "wss://www.deribit.com/ws/api/v2"
        return "wss://test.deribit.com/ws/api/v2"


class DeribitAPIError(Exception):
    """Deribit API 오류"""
    def __init__(self, code: int, message: str):
        self.code = code
        self.message = message
        super().__init__(f"Deribit API Error {code}: {message}")


class DeribitConnector(BaseExchangeConnector):
    """
    Deribit 거래소 커넥터
    
    REST API (JSON-RPC over HTTP)와 WebSocket을 모두 지원.
    Public 엔드포인트는 인증 없이 사용 가능.
    
    Attributes:
        config: API 설정
        
    Example:
        >>> connector = DeribitConnector(DeribitConfig.from_env())
        >>> await connector.connect()
        >>> tickers = await connector.get_all_tickers("BTC")
    """
    
    def __init__(self, config: DeribitConfig = None):
        self.config = config or DeribitConfig.from_env()
        
        # Session management
        self._session: Optional[aiohttp.ClientSession] = None
        self._ws = None
        
        # Authentication
        self._access_token: Optional[str] = None
        self._token_expiry: float = 0
        
        # Request management
        self._request_id: int = 0
        self._last_request_time: float = 0
        
        # WebSocket callbacks
        self._ws_callbacks: Dict[str, Callable] = {}
        
        logger.info(f"DeribitConnector initialized (env={self.config.environment})")
    
    # === Properties ===
    
    @property
    def name(self) -> str:
        return "Deribit"
    
    @property
    def is_connected(self) -> bool:
        return self._session is not None and not self._session.closed
    
    @property
    def is_authenticated(self) -> bool:
        return self._access_token is not None and time.time() < self._token_expiry
    
    # === Connection Management ===
    
    async def connect(self) -> bool:
        """
        API 연결 초기화
        
        세션 생성 및 API 연결 테스트
        """
        try:
            if self._session is None or self._session.closed:
                timeout = aiohttp.ClientTimeout(
                    connect=self.config.connect_timeout,
                    total=self.config.read_timeout
                )
                self._session = aiohttp.ClientSession(timeout=timeout)
            
            # public/get_time 의 result 는 서버 시각(ms) 정수다.
            result = await self._call("public/get_time")
            server_time = result if isinstance(result, (int, float)) else result.get("server_time", 0)
            
            logger.info(f"Connected to Deribit (server_time: {server_time})")
            return True
            
        except Exception as e:
            logger.error(f"Failed to connect to Deribit: {e}")
            return False
    
    async def disconnect(self) -> None:
        """연결 종료"""
        if self._ws:
            await self._ws.close()
            self._ws = None
        
        if self._session:
            await self._session.close()
            self._session = None
        
        self._access_token = None
        logger.info("Disconnected from Deribit")
    
    async def authenticate(self) -> bool:
        """
        API 인증 (Private 엔드포인트용)
        
        Returns:
            인증 성공 여부
        """
        if not self.config.client_id or not self.config.client_secret:
            logger.warning("No API credentials provided")
            return False
        
        try:
            result = await self._call("public/auth", {
                "grant_type": "client_credentials",
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
            })
            
            self._access_token = result.get("access_token")
            expires_in = result.get("expires_in", 3600)
            self._token_expiry = time.time() + expires_in - 60  # 1분 여유
            
            logger.info(f"Authenticated successfully (expires_in: {expires_in}s)")
            return True
            
        except Exception as e:
            logger.error(f"Authentication failed: {e}")
            return False
    
    # === Internal Methods ===
    
    async def _ensure_session(self):
        """세션 확인"""
        if self._session is None or self._session.closed:
            await self.connect()
    
    async def _rate_limit(self):
        """Rate limiting"""
        min_interval = 1.0 / self.config.requests_per_second
        elapsed = time.time() - self._last_request_time
        if elapsed < min_interval:
            await asyncio.sleep(min_interval - elapsed)
        self._last_request_time = time.time()
    
    async def _call(
        self, 
        method: str, 
        params: Dict = None,
        auth: bool = False
    ) -> Dict:
        """
        JSON-RPC API 호출
        
        Args:
            method: API 메서드 (예: "public/get_instruments")
            params: 요청 파라미터
            auth: 인증 필요 여부
            
        Returns:
            API 응답 result
        """
        await self._ensure_session()
        await self._rate_limit()
        
        # 인증 확인
        if auth and not self.is_authenticated:
            await self.authenticate()
        
        # Request ID
        self._request_id += 1
        
        # JSON-RPC payload
        payload = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": params or {}
        }
        
        # Headers
        headers = {"Content-Type": "application/json"}
        if auth and self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        
        try:
            async with self._session.post(
                self.config.http_url,
                json=payload,
                headers=headers
            ) as resp:
                data = await resp.json()
                
                # 에러 체크
                if "error" in data:
                    error = data["error"]
                    detail = error.get("data")
                    message = error.get("message", "Unknown error")
                    if detail:
                        message = f"{method}: {message} ({detail})"
                    else:
                        message = f"{method}: {message}"
                    raise DeribitAPIError(
                        error.get("code", -1),
                        message
                    )
                
                return data.get("result", {})
                
        except aiohttp.ClientError as e:
            logger.error(f"HTTP error calling {method}: {e}")
            raise
    
    # === Public Endpoints ===
    
    async def get_instruments(
        self, 
        underlying: str,
        expired: bool = False
    ) -> List[OptionInstrument]:
        """
        옵션 상품 목록 조회
        
        Args:
            underlying: 기초자산 (BTC, ETH)
            expired: 만기된 상품 포함
        """
        result = await self._call("public/get_instruments", {
            "currency": underlying.upper(),
            "kind": "option",
            "expired": expired
        })
        
        instruments = []
        for item in result:
            # 상품명 파싱 (예: BTC-27JUN25-100000-C)
            parts = item["instrument_name"].split("-")
            if len(parts) >= 4:
                instruments.append(OptionInstrument(
                    symbol=item["instrument_name"],
                    underlying=underlying.upper(),
                    strike=item.get("strike", 0),
                    expiry=parts[1],  # 27JUN25
                    option_type=parts[-1],  # C or P
                    expiry_timestamp=item.get("expiration_timestamp", 0)
                ))
        
        logger.debug(f"Retrieved {len(instruments)} {underlying} option instruments")
        return instruments
    
    async def get_ticker(self, symbol: str) -> Optional[OptionTicker]:
        """
        개별 옵션 시세 조회
        
        Args:
            symbol: 상품 코드 (예: BTC-27JUN25-100000-C)
        """
        try:
            result = await self._call("public/ticker", {
                "instrument_name": symbol
            })
            
            return self._parse_ticker(result)
            
        except DeribitAPIError as e:
            logger.warning(f"Failed to get ticker for {symbol}: {e}")
            return None
    
    async def get_all_tickers(self, underlying: str) -> List[OptionTicker]:
        """
        전체 옵션 시세 조회 (벌크)
        
        Deribit의 get_book_summary_by_currency 사용하여 효율적으로 조회.
        
        Args:
            underlying: 기초자산
        """
        result = await self._call("public/get_book_summary_by_currency", {
            "currency": underlying.upper(),
            "kind": "option"
        })
        
        tickers = []
        for item in result:
            ticker = self._parse_book_summary(item, underlying)
            if ticker:
                tickers.append(ticker)
        
        logger.debug(f"Retrieved {len(tickers)} {underlying} option tickers")
        return tickers
    
    async def get_index_price(self, underlying: str) -> float:
        """
        기초자산 지수 가격 조회
        
        Args:
            underlying: 기초자산 (BTC, ETH)
        """
        result = await self._call("public/get_index_price", {
            "index_name": f"{underlying.lower()}_usd"
        })
        
        return result.get("index_price", 0.0)
    
    async def get_option_chain(
        self, 
        underlying: str, 
        expiry: str
    ) -> Optional[OptionChain]:
        """
        특정 만기 옵션 체인 조회
        
        Args:
            underlying: 기초자산
            expiry: 만기 코드 (예: 27JUN25)
        """
        try:
            # 전체 시세 조회
            all_tickers = await self.get_all_tickers(underlying)
            
            # 해당 만기만 필터링
            expiry_upper = expiry.upper()
            filtered = [t for t in all_tickers if expiry_upper in t.symbol]
            
            if not filtered:
                logger.warning(f"No options found for {underlying}-{expiry}")
                return None
            
            # 지수 가격 조회
            index_price = await self.get_index_price(underlying)
            
            return OptionChain(
                underlying=underlying.upper(),
                expiry=expiry_upper,
                spot_price=index_price,
                index_price=index_price,
                options=filtered,
                timestamp=int(time.time() * 1000)
            )
            
        except Exception as e:
            logger.error(f"Failed to get option chain: {e}")
            return None
    
    async def get_expirations(self, underlying: str) -> List[str]:
        """
        사용 가능한 만기 목록 조회
        
        Args:
            underlying: 기초자산
            
        Returns:
            만기 코드 리스트 (예: ['27JUN25', '25JUL25', ...])
        """
        instruments = await self.get_instruments(underlying)
        
        # 유니크 만기 추출
        expirations = sorted(set(inst.expiry for inst in instruments))
        
        return expirations
    
    # === Private Endpoints (Trading) ===
    
    async def get_positions(self, underlying: str) -> List[Dict]:
        """
        포지션 조회 (인증 필요)
        
        Args:
            underlying: 기초자산
        """
        return await self._call("private/get_positions", {
            "currency": underlying.upper(),
            "kind": "option"
        }, auth=True)
    
    async def get_account_summary(self, underlying: str) -> Dict:
        """
        계정 요약 조회 (인증 필요)
        
        Args:
            underlying: 기초자산
        """
        return await self._call("private/get_account_summary", {
            "currency": underlying.upper()
        }, auth=True)
    
    async def buy(
        self,
        symbol: str,
        amount: float,
        order_type: str = "limit",
        price: float = None,
        reduce_only: bool = False
    ) -> Dict:
        """
        매수 주문 (인증 필요)
        
        Args:
            symbol: 상품 코드
            amount: 수량
            order_type: limit, market
            price: 가격 (limit 주문 시)
            reduce_only: 포지션 감소만
        """
        params = {
            "instrument_name": symbol,
            "amount": amount,
            "type": order_type,
            "reduce_only": reduce_only
        }
        if price is not None:
            params["price"] = price
        
        return await self._call("private/buy", params, auth=True)
    
    async def sell(
        self,
        symbol: str,
        amount: float,
        order_type: str = "limit",
        price: float = None,
        reduce_only: bool = False
    ) -> Dict:
        """
        매도 주문 (인증 필요)
        """
        params = {
            "instrument_name": symbol,
            "amount": amount,
            "type": order_type,
            "reduce_only": reduce_only
        }
        if price is not None:
            params["price"] = price
        
        return await self._call("private/sell", params, auth=True)
    
    async def cancel_order(self, order_id: str) -> Dict:
        """주문 취소"""
        return await self._call("private/cancel", {
            "order_id": order_id
        }, auth=True)
    
    async def cancel_all(self, underlying: str = None) -> Dict:
        """전체 주문 취소"""
        params = {}
        if underlying:
            params["currency"] = underlying.upper()
        return await self._call("private/cancel_all", params, auth=True)
    
    # === Helper Methods ===
    
    def _parse_ticker(self, data: Dict) -> OptionTicker:
        """ticker 응답 파싱"""
        symbol = data.get("instrument_name", "")
        parts = symbol.split("-")
        
        return OptionTicker(
            symbol=symbol,
            underlying=parts[0] if parts else "",
            strike=float(parts[2]) if len(parts) > 2 else 0,
            option_type=parts[-1] if parts else "",
            bid=data.get("best_bid_price", 0) or 0,
            ask=data.get("best_ask_price", 0) or 0,
            mark_price=data.get("mark_price", 0) or 0,
            last_price=data.get("last_price", 0) or 0,
            iv=data.get("mark_iv", 0) or 0,
            delta=data.get("greeks", {}).get("delta", 0) or 0,
            gamma=data.get("greeks", {}).get("gamma", 0) or 0,
            theta=data.get("greeks", {}).get("theta", 0) or 0,
            vega=data.get("greeks", {}).get("vega", 0) or 0,
            volume_24h=data.get("stats", {}).get("volume", 0) or 0,
            open_interest=data.get("open_interest", 0) or 0,
            timestamp=data.get("timestamp", 0)
        )
    
    def _parse_book_summary(self, data: Dict, underlying: str) -> Optional[OptionTicker]:
        """book_summary 응답 파싱"""
        symbol = data.get("instrument_name", "")
        if not symbol:
            return None
        
        parts = symbol.split("-")
        if len(parts) < 4:
            return None
        
        return OptionTicker(
            symbol=symbol,
            underlying=underlying.upper(),
            strike=float(parts[2]) if len(parts) > 2 else 0,
            option_type=parts[-1],
            bid=data.get("bid_price", 0) or 0,
            ask=data.get("ask_price", 0) or 0,
            mark_price=data.get("mark_price", 0) or 0,
            last_price=data.get("last", 0) or 0,
            iv=data.get("mark_iv", 0) or 0,
            delta=0,  # book_summary에는 없음
            gamma=0,
            theta=0,
            vega=0,
            volume_24h=data.get("volume", 0) or 0,
            open_interest=data.get("open_interest", 0) or 0,
            timestamp=int(time.time() * 1000)
        )
    
    # === Context Manager ===
    
    async def __aenter__(self):
        await self.connect()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.disconnect()


# === Utility Functions ===

async def test_connection():
    """연결 테스트"""
    async with DeribitConnector() as connector:
        # 상품 조회
        instruments = await connector.get_instruments("BTC")
        print(f"BTC Options: {len(instruments)}")
        
        # 만기 조회
        expirations = await connector.get_expirations("BTC")
        print(f"Expirations: {expirations[:5]}")
        
        # 지수 가격
        btc_price = await connector.get_index_price("BTC")
        print(f"BTC Index: ${btc_price:,.2f}")
        
        # 옵션 체인 (첫 번째 만기)
        if expirations:
            chain = await connector.get_option_chain("BTC", expirations[0])
            if chain:
                print(f"Chain {expirations[0]}: {len(chain.options)} options")
                print(f"P/C Ratio: {chain.put_call_ratio:.2f}")


if __name__ == "__main__":
    asyncio.run(test_connection())
