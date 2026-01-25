"""
Alert System - Notification Hub
Version: 2.0.0

시그널 발생 시 Telegram, Discord 등으로 알림 전송.

Example:
    >>> manager = AlertManager(config)
    >>> await manager.send_alert(signal)
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional
import asyncio
import aiohttp
from loguru import logger


@dataclass
class AlertConfig:
    """알림 설정"""
    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    
    discord_enabled: bool = False
    discord_webhook_url: str = ""
    
    min_confidence: float = 0.5  # 최소 신뢰도 필터


class BaseAlert(ABC):
    """알림 채널 기본 클래스"""
    
    @property
    @abstractmethod
    def name(self) -> str:
        ...
    
    @abstractmethod
    async def send(self, message: str) -> bool:
        ...


class TelegramAlert(BaseAlert):
    """Telegram 알림"""
    
    def __init__(self, bot_token: str, chat_id: str):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.api_url = f"https://api.telegram.org/bot{bot_token}"
    
    @property
    def name(self) -> str:
        return "Telegram"
    
    async def send(self, message: str) -> bool:
        """
        Telegram 메시지 전송
        
        Args:
            message: 마크다운 형식 메시지
        """
        if not self.bot_token or not self.chat_id:
            logger.warning("Telegram credentials not configured")
            return False
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{self.api_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": message,
                        "parse_mode": "Markdown"
                    }
                ) as resp:
                    result = await resp.json()
                    
                    if result.get("ok"):
                        logger.info("Telegram alert sent successfully")
                        return True
                    else:
                        logger.error(f"Telegram error: {result.get('description')}")
                        return False
                        
        except Exception as e:
            logger.error(f"Telegram send failed: {e}")
            return False


class DiscordAlert(BaseAlert):
    """Discord Webhook 알림"""
    
    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url
    
    @property
    def name(self) -> str:
        return "Discord"
    
    async def send(self, message: str) -> bool:
        """
        Discord Webhook으로 메시지 전송
        
        Args:
            message: 일반 텍스트 메시지
        """
        if not self.webhook_url:
            logger.warning("Discord webhook not configured")
            return False
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    self.webhook_url,
                    json={"content": message}
                ) as resp:
                    if resp.status in (200, 204):
                        logger.info("Discord alert sent successfully")
                        return True
                    else:
                        logger.error(f"Discord error: {resp.status}")
                        return False
                        
        except Exception as e:
            logger.error(f"Discord send failed: {e}")
            return False


class AlertManager:
    """
    알림 관리자
    
    여러 채널로 동시에 알림 전송.
    
    Example:
        >>> config = AlertConfig(
        ...     telegram_enabled=True,
        ...     telegram_bot_token="xxx",
        ...     telegram_chat_id="yyy"
        ... )
        >>> manager = AlertManager(config)
        >>> await manager.send_signal_alert(signal)
    """
    
    def __init__(self, config: AlertConfig):
        self.config = config
        self.channels: List[BaseAlert] = []
        
        self._init_channels()
    
    def _init_channels(self):
        """알림 채널 초기화"""
        if self.config.telegram_enabled:
            self.channels.append(TelegramAlert(
                self.config.telegram_bot_token,
                self.config.telegram_chat_id
            ))
        
        if self.config.discord_enabled:
            self.channels.append(DiscordAlert(
                self.config.discord_webhook_url
            ))
        
        logger.info(f"AlertManager initialized with {len(self.channels)} channel(s)")
    
    async def send_alert(self, message: str) -> List[bool]:
        """
        모든 채널로 알림 전송
        
        Args:
            message: 전송할 메시지
            
        Returns:
            각 채널 전송 결과 리스트
        """
        if not self.channels:
            logger.warning("No alert channels configured")
            return []
        
        tasks = [channel.send(message) for channel in self.channels]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        return [r if isinstance(r, bool) else False for r in results]
    
    async def send_signal_alert(self, signal: 'TradingSignal') -> List[bool]:
        """
        트레이딩 시그널 알림 전송
        
        Args:
            signal: TradingSignal 객체
        """
        # 최소 신뢰도 필터
        if signal.confidence < self.config.min_confidence:
            logger.debug(f"Signal filtered (confidence {signal.confidence:.0%} < {self.config.min_confidence:.0%})")
            return []
        
        message = self._format_signal(signal)
        return await self.send_alert(message)
    
    def _format_signal(self, signal: 'TradingSignal') -> str:
        """시그널 메시지 포맷팅"""
        emoji_map = {
            'long': '🟢',
            'short': '🔴',
            'neutral': '⚪',
            'vol_up': '📈',
            'vol_down': '📉'
        }
        
        emoji = emoji_map.get(signal.signal_type.value, '📊')
        
        message = f"""
{emoji} *{signal.underlying} Signal: {signal.signal_type.value.upper()}*
━━━━━━━━━━━━━━━━━━━━
📊 Source: `{signal.source.value}`
💪 Confidence: {signal.confidence:.0%}
💡 {signal.suggested_action}
⏰ {signal.timestamp.strftime('%Y-%m-%d %H:%M:%S')} UTC

📝 {signal.reason}
        """.strip()
        
        return message
    
    async def send_daily_summary(
        self,
        underlying: str,
        metrics: dict,
        signals: List['TradingSignal']
    ) -> List[bool]:
        """일일 요약 리포트 전송"""
        
        message = f"""
📊 *{underlying} Daily Summary*
━━━━━━━━━━━━━━━━━━━━
💰 Spot: ${metrics.get('spot_price', 0):,.0f}
📈 ATM IV: {metrics.get('atm_iv', 0)*100:.1f}%
📉 25D Skew: {metrics.get('skew_25d', 0)*100:+.2f}%
🔥 GEX: ${metrics.get('gex', 0)/1e6:+.1f}M
🎯 Max Pain: ${metrics.get('max_pain', 0):,.0f}
📊 P/C Ratio: {metrics.get('pcr', 1):.2f}

🚨 Signals Today: {len(signals)}
        """.strip()
        
        return await self.send_alert(message)


# === Init ===

from .telegram_alert import TelegramAlert
from .discord_alert import DiscordAlert

__all__ = [
    "AlertManager",
    "AlertConfig",
    "TelegramAlert",
    "DiscordAlert",
]
