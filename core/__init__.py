"""
Deribit Options Analysis System - Core Module
Version: 2.0.0

Core analysis modules for options market analysis.
"""

from .base_connector import (
    BaseExchangeConnector,
    OptionInstrument,
    OptionTicker,
    OptionChain,
)

__version__ = "2.0.0"
__all__ = [
    "BaseExchangeConnector",
    "OptionInstrument", 
    "OptionTicker",
    "OptionChain",
]
