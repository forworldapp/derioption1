"""
Discord Alert Module
Version: 2.0.0
"""

import aiohttp
from loguru import logger
from typing import Optional, Dict, List


class DiscordAlert:
    """Discord Webhook 알림"""
    
    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url
    
    @property
    def name(self) -> str:
        return "Discord"
    
    async def send(self, content: str) -> bool:
        """
        Discord 메시지 전송
        
        Args:
            content: 텍스트 메시지
        """
        if not self.webhook_url:
            return False
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    self.webhook_url,
                    json={"content": content}
                ) as resp:
                    return resp.status in (200, 204)
                    
        except Exception as e:
            logger.error(f"Discord send failed: {e}")
            return False
    
    async def send_embed(
        self,
        title: str,
        description: str,
        color: int = 0x00ff00,
        fields: List[Dict] = None,
        footer: str = None
    ) -> bool:
        """
        Discord Embed 메시지 전송
        
        Args:
            title: 제목
            description: 설명
            color: 색상 (hex)
            fields: [{"name": "...", "value": "...", "inline": True}]
            footer: 푸터 텍스트
        """
        if not self.webhook_url:
            return False
        
        embed = {
            "title": title,
            "description": description,
            "color": color
        }
        
        if fields:
            embed["fields"] = fields
        
        if footer:
            embed["footer"] = {"text": footer}
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    self.webhook_url,
                    json={"embeds": [embed]}
                ) as resp:
                    return resp.status in (200, 204)
                    
        except Exception as e:
            logger.error(f"Discord embed failed: {e}")
            return False
    
    async def send_signal_embed(
        self,
        signal: 'TradingSignal'
    ) -> bool:
        """시그널용 Embed 전송"""
        color_map = {
            'long': 0x48bb78,   # Green
            'short': 0xf56565,  # Red
            'neutral': 0x718096 # Gray
        }
        
        color = color_map.get(signal.signal_type.value, 0x718096)
        
        fields = [
            {"name": "Source", "value": signal.source.value, "inline": True},
            {"name": "Confidence", "value": f"{signal.confidence:.0%}", "inline": True},
            {"name": "Action", "value": signal.suggested_action, "inline": False}
        ]
        
        return await self.send_embed(
            title=f"{signal.underlying} Signal: {signal.signal_type.value.upper()}",
            description=signal.reason,
            color=color,
            fields=fields,
            footer=signal.timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')
        )
