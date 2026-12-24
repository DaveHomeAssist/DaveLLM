"""DLQ-21: per-model reply outcomes and the scorecard the Cluster view shows.

Every plain-chat ending the router sees (a completed reply, a node failure, or a reply that used its
whole output limit with nothing to show) adds one row to
``reply_outcomes`` in ``performance.db``. A client Stop is not a failure and is not recorded.
Rows hold the model, node id, outcome kind and timings only, never message text or error
text. Writes never raise: monitoring must not break a reply.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

OUTCOMES = (
    "ok", "timeout", "connect_error", "http_error", "node_error", "connection_lost", "unexpected",
    "ended_early",  # DLQ-34: the node closed a streamed reply without its final line
    "output_limit",  # DLQ-79: the reply used its whole output limit before any visible answer
)
SCORECARD_DAYS = 7

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reply_outcomes (
    id INTEGER PRIMARY KEY,
    model_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    latency_ms REAL,
    ttft_ms REAL,
    gen_tps REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""


def _number(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def record_outcome(
    db_path: Path, *, model_id: str, node_id: str, outcome: str,
    latency_ms: Optional[float] = None, stats: Optional[Dict[str, Any]] = None,
) -> bool:
    """Add one outcome row; returns False (and writes nothing) for an unknown kind or any error."""
    if outcome not in OUTCOMES:
        return False
    stats = stats or {}
    ttft = _number(stats.get("ttft_s"))
    try:
        with sqlite3.connect(str(db_path)) as conn:
            conn.execute(_SCHEMA)
            conn.execute(
                "INSERT INTO reply_outcomes (model_id, node_id, outcome, latency_ms, ttft_ms, gen_tps) VALUES (?, ?, ?, ?, ?, ?)",
                (model_id, node_id, outcome, _number(latency_ms), ttft * 1000 if ttft is not None else None, _number(stats.get("gen_tps"))),
            )
        return True
    except sqlite3.Error:
        return False


def scorecard(db_path: Path, *, days: int = SCORECARD_DAYS) -> List[Dict[str, Any]]:
    """Per model over the last ``days``: replies, failures, error rate, mean TTFT and tokens per second.

    Timing means use completed replies only. Models are ordered by reply count, then name.
    """
    try:
        with sqlite3.connect(str(db_path)) as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute(
                """
                SELECT model_id,
                       COUNT(*),
                       SUM(outcome != 'ok'),
                       AVG(CASE WHEN outcome = 'ok' THEN ttft_ms END),
                       AVG(CASE WHEN outcome = 'ok' THEN gen_tps END),
                       AVG(CASE WHEN outcome = 'ok' THEN latency_ms END),
                       MAX(created_at),
                       SUM(outcome = 'output_limit')
                FROM reply_outcomes
                WHERE created_at >= datetime('now', ?)
                GROUP BY model_id
                ORDER BY COUNT(*) DESC, model_id
                """,
                (f"-{int(days)} days",),
            ).fetchall()
    except sqlite3.Error:
        return []

    def rounded(value: Any, places: int) -> Optional[float]:
        return round(value, places) if value is not None else None

    return [
        {
            "model": model, "replies": replies, "failures": failures,
            "error_rate": round(failures / replies, 3) if replies else 0.0,
            "ttft_ms": rounded(ttft, 0), "gen_tps": rounded(tps, 1), "latency_ms": rounded(latency, 0),
            "last_at": last_at, "output_limit": output_limit,
        }
        for model, replies, failures, ttft, tps, latency, last_at, output_limit in rows
    ]
