from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


class CostLedger:
    """
    SQLite-backed per-request cost attribution and savings ledger.
    Tracks actual cost_usd, baseline_cost_usd, saved_by_routing_usd, and saved_by_cache_usd.
    """

    def __init__(self, db_path: str = "guard.db"):
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cost_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    decision_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    cache_hit TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0.0,
                    baseline_cost_usd REAL NOT NULL DEFAULT 0.0,
                    saved_by_routing_usd REAL NOT NULL DEFAULT 0.0,
                    saved_by_cache_usd REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def record(
        self,
        decision_id: str,
        tenant_id: str,
        agent_id: str,
        tier: str,
        provider: str,
        cache_hit: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        saved_by_cache_usd: float = 0.0,
    ) -> None:
        # Baseline assumes every request went uncached to Tier 2 frontier model ($2.50/1M in, $10.00/1M out)
        eff_in = max(input_tokens, 600)
        eff_out = max(output_tokens, 64)
        baseline_cost = (eff_in * 2.50 + eff_out * 10.00) / 1_000_000.0
        saved_routing = max(0.0, baseline_cost - cost_usd - saved_by_cache_usd)
        now_iso = datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cost_ledger
                (decision_id, tenant_id, agent_id, tier, provider, cache_hit, input_tokens, output_tokens,
                 cost_usd, baseline_cost_usd, saved_by_routing_usd, saved_by_cache_usd, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    tenant_id,
                    agent_id,
                    tier,
                    provider,
                    cache_hit,
                    input_tokens,
                    output_tokens,
                    round(cost_usd, 6),
                    round(baseline_cost, 6),
                    round(saved_routing, 6),
                    round(saved_by_cache_usd, 6),
                    now_iso,
                ),
            )
            conn.commit()

    def summary(self, tenant_id: Optional[str] = None) -> Dict[str, Any]:
        with self._connect() as conn:
            if tenant_id:
                row = conn.execute(
                    """
                    SELECT COUNT(*) as total_calls,
                           COALESCE(SUM(cost_usd), 0) as total_cost_usd,
                           COALESCE(SUM(baseline_cost_usd), 0) as total_baseline_usd,
                           COALESCE(SUM(saved_by_routing_usd), 0) as total_saved_routing_usd,
                           COALESCE(SUM(saved_by_cache_usd), 0) as total_saved_cache_usd
                    FROM cost_ledger WHERE tenant_id = ?
                    """,
                    (tenant_id,),
                ).fetchone()
                drivers = conn.execute(
                    """
                    SELECT agent_id, COUNT(*) as calls, ROUND(SUM(cost_usd), 6) as cost_usd
                    FROM cost_ledger WHERE tenant_id = ?
                    GROUP BY agent_id ORDER BY cost_usd DESC LIMIT 5
                    """,
                    (tenant_id,),
                ).fetchall()
            else:
                row = conn.execute(
                    """
                    SELECT COUNT(*) as total_calls,
                           COALESCE(SUM(cost_usd), 0) as total_cost_usd,
                           COALESCE(SUM(baseline_cost_usd), 0) as total_baseline_usd,
                           COALESCE(SUM(saved_by_routing_usd), 0) as total_saved_routing_usd,
                           COALESCE(SUM(saved_by_cache_usd), 0) as total_saved_cache_usd
                    FROM cost_ledger
                    """
                ).fetchone()
                drivers = conn.execute(
                    """
                    SELECT agent_id, tenant_id, COUNT(*) as calls, ROUND(SUM(cost_usd), 6) as cost_usd
                    FROM cost_ledger
                    GROUP BY tenant_id, agent_id ORDER BY cost_usd DESC LIMIT 5
                    """
                ).fetchall()

        total_cost = float(row["total_cost_usd"])
        total_baseline = float(row["total_baseline_usd"])
        savings_pct = ((total_baseline - total_cost) / total_baseline * 100.0) if total_baseline > 0 else 0.0
        return {
            "total_calls": int(row["total_calls"]),
            "total_cost_usd": round(total_cost, 6),
            "total_baseline_usd": round(total_baseline, 6),
            "saved_by_routing_usd": round(float(row["total_saved_routing_usd"]), 6),
            "saved_by_cache_usd": round(float(row["total_saved_cache_usd"]), 6),
            "savings_pct": round(savings_pct, 2),
            "top_drivers": [dict(d) for d in drivers],
        }

