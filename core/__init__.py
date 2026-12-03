"""
Deribit Options Analysis System - Core Module
Version: 0.5.0

핵심 분석 모듈 패키지.
"""

from .base_connector import (
    BaseExchangeConnector,
    OptionInstrument,
    OptionTicker,
    OptionChain,
)
from .deribit_connector import (
    DeribitConnector,
    DeribitConfig,
    DeribitAPIError,
)
from .iv_calculator import (
    IVCalculator,
    Greeks,
)
from .greeks_engine import (
    GreeksEngine,
    ExposureMetrics,
    GEXRegime,
)
from .max_pain import (
    MaxPainCalculator,
    MaxPainResult,
)
from .skew_analyzer import (
    SkewAnalyzer,
    SkewData,
    SkewSignal,
    MarketSentiment,
)
from .regime_detector import (
    RegimeDetector,
    RegimeResult,
    MarketRegime,
)
from .term_structure import (
    TermStructureAnalyzer,
    TermStructureResult,
    TermStructureShape,
    ExpiryData,
)
from .history_db import (
    HistoryDB,
    SkewSnapshot,
    SignalSnapshot,
)

__version__ = "0.5.0"
__all__ = [
    # Base
    "BaseExchangeConnector",
    "OptionInstrument",
    "OptionTicker",
    "OptionChain",
    # Deribit
    "DeribitConnector",
    "DeribitConfig",
    "DeribitAPIError",
    # IV
    "IVCalculator",
    "Greeks",
    # Greeks Engine
    "GreeksEngine",
    "ExposureMetrics",
    "GEXRegime",
    # Max Pain
    "MaxPainCalculator",
    "MaxPainResult",
    # Skew
    "SkewAnalyzer",
    "SkewData",
    "SkewSignal",
    "MarketSentiment",
    # Regime
    "RegimeDetector",
    "RegimeResult",
    "MarketRegime",
    # Term Structure
    "TermStructureAnalyzer",
    "TermStructureResult",
    "TermStructureShape",
    "ExpiryData",
    # History DB
    "HistoryDB",
    "SkewSnapshot",
    "SignalSnapshot",
]
