from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Optional, Tuple
import yaml


@dataclass
class BudgetCheckResult:
    allowed: bool
    reason: str = "ok"
    force_tier_1: bool = False
    loop_detected: bool = False
    tenant_utilization_ratio: float = 0.0


@dataclass
class TenantUsageWindow:
    hourly_tokens: int = 0
    daily_tokens: int = 0
    daily_usd: float = 0.0
    hour_started_at: float = field(default_factory=time.monotonic)
    day_started_at: float = field(default_factory=time.monotonic)


class TokenBudgetManager:
    """
    Enforces three nested token/cost budgets:
      1. Per-request input/output token caps
      2. Per-agent-session token ceiling + runaway loop breaker (>= 4 similar actions in 60s)
      3. Per-tenant rolling hourly/daily token & USD caps (soft cap -> Tier 1 downgrade; hard cap -> deterministic-only)
    """

    def __init__(self, config_path: str = "policies/routing.yaml"):
        self.config_path = config_path
        self._lock = threading.Lock()
        self.max_input_tokens = 4096
        self.max_output_tokens = 512
        self.session_max_tokens = 32000
        self.loop_repeat_threshold = 4
        self.loop_window_seconds = 60.0
        self.tenant_hourly_token_cap = 500000
        self.tenant_daily_token_cap = 5000000
        self.tenant_soft_cap_ratio = 0.80
        self.tenant_daily_usd_cap = 50.0

        self._session_tokens: Dict[str, int] = {}
        self._session_actions: Dict[str, Deque[Tuple[float, str]]] = {}
        self._tenant_usage: Dict[str, TenantUsageWindow] = {}
        self._load_config()

    def _load_config(self) -> None:
        if not os.path.exists(self.config_path):
            return
        with open(self.config_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        b = cfg.get("budgets", {})
        pr = b.get("per_request", {})
        ps = b.get("per_session", {})
        pt = b.get("per_tenant", {})
        self.max_input_tokens = int(pr.get("max_input_tokens", self.max_input_tokens))
        self.max_output_tokens = int(pr.get("max_output_tokens", self.max_output_tokens))
        self.session_max_tokens = int(ps.get("max_total_tokens", self.session_max_tokens))
        self.loop_repeat_threshold = int(ps.get("loop_repeat_threshold", self.loop_repeat_threshold))
        self.loop_window_seconds = float(ps.get("loop_window_seconds", self.loop_window_seconds))
        self.tenant_hourly_token_cap = int(pt.get("hourly_token_cap", self.tenant_hourly_token_cap))
        self.tenant_daily_token_cap = int(pt.get("daily_token_cap", self.tenant_daily_token_cap))
        self.tenant_soft_cap_ratio = float(pt.get("soft_cap_ratio", self.tenant_soft_cap_ratio))
        self.tenant_daily_usd_cap = float(pt.get("daily_usd_cap", self.tenant_daily_usd_cap))

    @staticmethod
    def _action_signature(action_name: str, target: str) -> str:
        raw = f"{action_name.upper()}:{target.lower()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def _roll_tenant_window(self, tenant_id: str, now: float) -> TenantUsageWindow:
        win = self._tenant_usage.setdefault(
            tenant_id, TenantUsageWindow(hour_started_at=now, day_started_at=now)
        )
        if (now - win.hour_started_at) >= 3600.0:
            win.hourly_tokens = 0
            win.hour_started_at = now
        if (now - win.day_started_at) >= 86400.0:
            win.daily_tokens = 0
            win.daily_usd = 0.0
            win.day_started_at = now
        return win

    def check_and_track(
        self,
        tenant_id: str,
        agent_id: str,
        session_id: Optional[str],
        action_name: str,
        target: str,
        estimated_input_tokens: int,
        now: Optional[float] = None,
    ) -> BudgetCheckResult:
        now = time.monotonic() if now is None else now
        sess_key = f"{tenant_id}:{agent_id}:{session_id or 'default'}"
        sig = self._action_signature(action_name, target)

        with self._lock:
            # 1. Per-request input cap
            if estimated_input_tokens > self.max_input_tokens:
                return BudgetCheckResult(allowed=False, reason="per_request_input_cap_exceeded")

            # 2. Runaway loop detector (>= N similar actions in window)
            hist = self._session_actions.setdefault(sess_key, deque())
            while hist and (now - hist[0][0]) > self.loop_window_seconds:
                hist.popleft()
            hist.append((now, sig))
            repeat_count = sum(1 for _, s in hist if s == sig)
            if repeat_count >= self.loop_repeat_threshold:
                return BudgetCheckResult(
                    allowed=False,
                    reason="runaway_loop_detected",
                    loop_detected=True,
                )

            # 3. Per-session token ceiling
            sess_used = self._session_tokens.get(sess_key, 0)
            if sess_used + estimated_input_tokens > self.session_max_tokens:
                return BudgetCheckResult(allowed=False, reason="session_token_budget_exceeded")

            # 4. Per-tenant rolling caps
            win = self._roll_tenant_window(tenant_id, now)
            if (
                win.hourly_tokens + estimated_input_tokens > self.tenant_hourly_token_cap
                or win.daily_tokens + estimated_input_tokens > self.tenant_daily_token_cap
                or win.daily_usd >= self.tenant_daily_usd_cap
            ):
                return BudgetCheckResult(
                    allowed=False,
                    reason="tenant_hard_budget_exceeded",
                    tenant_utilization_ratio=1.0,
                )

            util = max(
                win.hourly_tokens / max(1, self.tenant_hourly_token_cap),
                win.daily_tokens / max(1, self.tenant_daily_token_cap),
                win.daily_usd / max(0.01, self.tenant_daily_usd_cap),
            )
            force_tier_1 = util >= self.tenant_soft_cap_ratio
            return BudgetCheckResult(
                allowed=True,
                reason="ok",
                force_tier_1=force_tier_1,
                tenant_utilization_ratio=round(util, 4),
            )

    def record_usage(
        self,
        tenant_id: str,
        agent_id: str,
        session_id: Optional[str],
        total_tokens: int,
        cost_usd: float = 0.0,
        now: Optional[float] = None,
    ) -> None:
        now = time.monotonic() if now is None else now
        sess_key = f"{tenant_id}:{agent_id}:{session_id or 'default'}"
        with self._lock:
            self._session_tokens[sess_key] = self._session_tokens.get(sess_key, 0) + total_tokens
            win = self._roll_tenant_window(tenant_id, now)
            win.hourly_tokens += total_tokens
            win.daily_tokens += total_tokens
            win.daily_usd += cost_usd

    def get_tenant_status(self, tenant_id: str) -> Dict[str, float]:
        now = time.monotonic()
        with self._lock:
            win = self._roll_tenant_window(tenant_id, now)
            return {
                "hourly_tokens": win.hourly_tokens,
                "hourly_token_cap": self.tenant_hourly_token_cap,
                "daily_tokens": win.daily_tokens,
                "daily_token_cap": self.tenant_daily_token_cap,
                "daily_usd": round(win.daily_usd, 6),
                "daily_usd_cap": self.tenant_daily_usd_cap,
            }

