"""
Telegram Alert Module
Version: 2.0.0
"""

import aiohttp
from loguru import logger


class TelegramAlert:
    """Telegram Bot 알림"""
    
    def __init__(self, bot_token: str, chat_id: str):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.api_url = f"https://api.telegram.org/bot{bot_token}"
    
    @property
    def name(self) -> str:
        return "Telegram"
    
    async def send(self, message: str, parse_mode: str = "Markdown") -> bool:
        """
        Telegram 메시지 전송
        
        Args:
            message: 전송 메시지
            parse_mode: Markdown, HTML, MarkdownV2
        """
        if not self.bot_token or not self.chat_id:
            return False
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{self.api_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": message,
                        "parse_mode": parse_mode,
                        "disable_web_page_preview": True
                    }
                ) as resp:
                    result = await resp.json()
                    return result.get("ok", False)
                    
        except Exception as e:
            logger.error(f"Telegram send failed: {e}")
            return False
    
    async def send_photo(self, photo_url: str, caption: str = "") -> bool:
        """이미지 전송"""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{self.api_url}/sendPhoto",
                    json={
                        "chat_id": self.chat_id,
                        "photo": photo_url,
                        "caption": caption,
                        "parse_mode": "Markdown"
                    }
                ) as resp:
                    result = await resp.json()
                    return result.get("ok", False)
                    
        except Exception as e:
            logger.error(f"Telegram photo failed: {e}")
            return False
