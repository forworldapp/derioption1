"""
History Database - SQLite Storage
Version: 2.0.0

스큐, GEX, 시그널 히스토리 저장 및 조회.

Example:
    >>> db = HistoryDB()
    >>> db.save_skew_snapshot(underlying='BTC', expiry='27JUN25', ...)
    >>> history = db.get_skew_history('BTC', days=30)
"""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, asdict
import json
from contextlib import contextmanager
from loguru import logger


@dataclass
class SkewSnapshot:
    """스큐 스냅샷"""
    underlying: str
    expiry: str
    dte: int
    timestamp: datetime
    
    # IV 데이터
    spot_price: float
    atm_iv: float
    iv_25d_put: float
    iv_25d_call: float
    
    # 스큐 지표
    skew_25d: float
    risk_reversal: float
    butterfly: float
    skew_zscore: float
    
    # GEX 데이터
    gex: float = 0.0
    dex: float = 0.0
    zero_gamma_level: float = 0.0
    
    # OI 데이터
    total_call_oi: float = 0.0
    total_put_oi: float = 0.0
    pcr: float = 0.0
    max_pain: float = 0.0
    call_wall: float = 0.0
    put_wall: float = 0.0


@dataclass
class SignalSnapshot:
    """시그널 스냅샷"""
    underlying: str
    timestamp: datetime
    signal_type: str
    signal_source: str
    confidence: float
    metrics_json: str
    action_taken: str = ""
    result: str = ""


class HistoryDB:
    """
    히스토리 데이터베이스
    
    SQLite 기반으로 스큐, GEX, 시그널 데이터 저장.
    
    Tables:
    - skew_history: 스큐 스냅샷
    - signal_history: 시그널 기록
    - trade_log: 트레이딩 로그
    
    Example:
        >>> db = HistoryDB("data/skew_history.db")
        >>> 
        >>> # 스냅샷 저장
        >>> snapshot = SkewSnapshot(underlying='BTC', ...)
        >>> db.save_skew_snapshot(snapshot)
        >>> 
        >>> # 히스토리 조회
        >>> history = db.get_skew_history('BTC', days=30)
    """
    
    def __init__(self, db_path: str = "data/skew_history.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
    
    @contextmanager
    def _get_connection(self):
        """컨텍스트 매니저로 연결 관리"""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()
    
    def _init_db(self):
        """테이블 초기화"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            # 스큐 히스토리 테이블
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS skew_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME NOT NULL,
                    underlying TEXT NOT NULL,
                    expiry TEXT NOT NULL,
                    dte INTEGER NOT NULL,
                    
                    -- IV 데이터
                    spot_price REAL,
                    atm_iv REAL,
                    iv_25d_put REAL,
                    iv_25d_call REAL,
                    
                    -- 스큐 지표
                    skew_25d REAL,
                    risk_reversal REAL,
                    butterfly REAL,
                    skew_zscore REAL,
                    
                    -- GEX 데이터
                    gex REAL,
                    dex REAL,
                    zero_gamma_level REAL,
                    
                    -- OI 데이터
                    total_call_oi REAL,
                    total_put_oi REAL,
                    pcr REAL,
                    max_pain REAL,
                    call_wall REAL,
                    put_wall REAL,
                    
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # 인덱스
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_skew_underlying_ts 
                ON skew_history(underlying, timestamp)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_skew_expiry 
                ON skew_history(expiry)
            """)
            
            # 시그널 히스토리 테이블
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS signal_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME NOT NULL,
                    underlying TEXT NOT NULL,
                    signal_type TEXT NOT NULL,
                    signal_source TEXT NOT NULL,
                    confidence REAL,
                    metrics_json TEXT,
                    action_taken TEXT,
                    result TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_signal_underlying_ts 
                ON signal_history(underlying, timestamp)
            """)
            
            # 트레이드 로그 테이블
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS trade_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME NOT NULL,
                    order_id TEXT,
                    instrument TEXT NOT NULL,
                    side TEXT NOT NULL,
                    amount REAL,
                    price REAL,
                    status TEXT,
                    signal_id INTEGER,
                    pnl REAL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            logger.info(f"Database initialized: {self.db_path}")
    
    # === Skew History ===
    
    def save_skew_snapshot(self, snapshot: SkewSnapshot) -> int:
        """스큐 스냅샷 저장"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO skew_history (
                    timestamp, underlying, expiry, dte,
                    spot_price, atm_iv, iv_25d_put, iv_25d_call,
                    skew_25d, risk_reversal, butterfly, skew_zscore,
                    gex, dex, zero_gamma_level,
                    total_call_oi, total_put_oi, pcr, max_pain, call_wall, put_wall
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                snapshot.timestamp.isoformat(),
                snapshot.underlying,
                snapshot.expiry,
                snapshot.dte,
                snapshot.spot_price,
                snapshot.atm_iv,
                snapshot.iv_25d_put,
                snapshot.iv_25d_call,
                snapshot.skew_25d,
                snapshot.risk_reversal,
                snapshot.butterfly,
                snapshot.skew_zscore,
                snapshot.gex,
                snapshot.dex,
                snapshot.zero_gamma_level,
                snapshot.total_call_oi,
                snapshot.total_put_oi,
                snapshot.pcr,
                snapshot.max_pain,
                snapshot.call_wall,
                snapshot.put_wall
            ))
            
            return cursor.lastrowid
    
    def get_skew_history(
        self,
        underlying: str,
        days: int = 30,
        expiry: str = None
    ) -> List[Dict]:
        """스큐 히스토리 조회"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            cutoff = datetime.now() - timedelta(days=days)
            
            if expiry:
                cursor.execute("""
                    SELECT * FROM skew_history
                    WHERE underlying = ? AND expiry = ? AND timestamp > ?
                    ORDER BY timestamp DESC
                """, (underlying, expiry, cutoff.isoformat()))
            else:
                cursor.execute("""
                    SELECT * FROM skew_history
                    WHERE underlying = ? AND timestamp > ?
                    ORDER BY timestamp DESC
                """, (underlying, cutoff.isoformat()))
            
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
    
    def get_latest_skew(self, underlying: str) -> Optional[Dict]:
        """최신 스큐 조회"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                SELECT * FROM skew_history
                WHERE underlying = ?
                ORDER BY timestamp DESC
                LIMIT 1
            """, (underlying,))
            
            row = cursor.fetchone()
            return dict(row) if row else None
    
    def get_skew_values_for_zscore(
        self,
        underlying: str,
        days: int = 30
    ) -> List[float]:
        """Z-Score 계산용 스큐 값 리스트"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            cutoff = datetime.now() - timedelta(days=days)
            
            cursor.execute("""
                SELECT skew_25d FROM skew_history
                WHERE underlying = ? AND timestamp > ? AND skew_25d IS NOT NULL
                ORDER BY timestamp DESC
            """, (underlying, cutoff.isoformat()))
            
            rows = cursor.fetchall()
            return [row['skew_25d'] for row in rows]
    
    # === Signal History ===
    
    def save_signal(self, signal: SignalSnapshot) -> int:
        """시그널 저장"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO signal_history (
                    timestamp, underlying, signal_type, signal_source,
                    confidence, metrics_json, action_taken, result
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                signal.timestamp.isoformat(),
                signal.underlying,
                signal.signal_type,
                signal.signal_source,
                signal.confidence,
                signal.metrics_json,
                signal.action_taken,
                signal.result
            ))
            
            return cursor.lastrowid
    
    def get_signal_history(
        self,
        underlying: str = None,
        days: int = 7,
        source: str = None
    ) -> List[Dict]:
        """시그널 히스토리 조회"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            cutoff = datetime.now() - timedelta(days=days)
            
            query = "SELECT * FROM signal_history WHERE timestamp > ?"
            params = [cutoff.isoformat()]
            
            if underlying:
                query += " AND underlying = ?"
                params.append(underlying)
            
            if source:
                query += " AND signal_source = ?"
                params.append(source)
            
            query += " ORDER BY timestamp DESC"
            
            cursor.execute(query, params)
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
    
    # === Maintenance ===
    
    def cleanup_old_data(self, retention_days: int = 30):
        """오래된 데이터 정리"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            cutoff = datetime.now() - timedelta(days=retention_days)
            
            cursor.execute("""
                DELETE FROM skew_history WHERE timestamp < ?
            """, (cutoff.isoformat(),))
            
            deleted = cursor.rowcount
            logger.info(f"Cleaned up {deleted} old skew records")
            
            return deleted
    
    def get_stats(self) -> Dict:
        """DB 통계"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("SELECT COUNT(*) as cnt FROM skew_history")
            skew_count = cursor.fetchone()['cnt']
            
            cursor.execute("SELECT COUNT(*) as cnt FROM signal_history")
            signal_count = cursor.fetchone()['cnt']
            
            return {
                'skew_records': skew_count,
                'signal_records': signal_count,
                'db_path': str(self.db_path),
                'db_size_mb': self.db_path.stat().st_size / 1024 / 1024 if self.db_path.exists() else 0
            }


# === Test ===

if __name__ == "__main__":
    db = HistoryDB("data/test_history.db")
    
    # 테스트 스냅샷 저장
    snapshot = SkewSnapshot(
        underlying="BTC",
        expiry="27JUN25",
        dte=30,
        timestamp=datetime.now(),
        spot_price=100000,
        atm_iv=0.65,
        iv_25d_put=0.70,
        iv_25d_call=0.62,
        skew_25d=0.08,
        risk_reversal=-0.08,
        butterfly=0.015,
        skew_zscore=1.5,
        gex=-15000000,
        dex=-5000000,
        pcr=1.2,
        max_pain=98000
    )
    
    row_id = db.save_skew_snapshot(snapshot)
    print(f"Saved snapshot with id: {row_id}")
    
    # 조회
    history = db.get_skew_history("BTC", days=1)
    print(f"History count: {len(history)}")
    
    stats = db.get_stats()
    print(f"Stats: {stats}")
