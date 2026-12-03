from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict
import yaml


@dataclass
class ExecutionProfile:
    name: str
    streaming: bool
    max_batch_wait_ms: int
    batch_size: int
    max_input_tokens: int


class ExecutionProfileManager:
    """
    Manages switchable throughput-vs-latency execution profiles:
      - realtime_interactive: streaming enabled, zero batch wait, tighter prompt cap
      - high_throughput_audit: non-streaming micro-batched dispatch for bulk scans
    """

    def __init__(self, config_path: str = "policies/routing.yaml"):
        self.config_path = config_path
        self.profiles: Dict[str, ExecutionProfile] = {
            "realtime_interactive": ExecutionProfile(
                name="realtime_interactive",
                streaming=True,
                max_batch_wait_ms=0,
                batch_size=1,
                max_input_tokens=2048,
            ),
            "high_throughput_audit": ExecutionProfile(
                name="high_throughput_audit",
                streaming=False,
                max_batch_wait_ms=250,
                batch_size=16,
                max_input_tokens=4096,
            ),
        }
        self._active_name = "realtime_interactive"
        self._load_config()

    def _load_config(self) -> None:
        if not os.path.exists(self.config_path):
            return
        with open(self.config_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        for name, p in cfg.get("profiles", {}).items():
            self.profiles[name] = ExecutionProfile(
                name=name,
                streaming=bool(p.get("streaming", True)),
                max_batch_wait_ms=int(p.get("max_batch_wait_ms", 0)),
                batch_size=int(p.get("batch_size", 1)),
                max_input_tokens=int(p.get("max_input_tokens", 4096)),
            )

    @property
    def active_profile(self) -> ExecutionProfile:
        return self.profiles[self._active_name]

    def set_profile(self, name: str) -> ExecutionProfile:
        if name not in self.profiles:
            raise ValueError(f"Unknown execution profile: {name}")
        self._active_name = name
        return self.profiles[name]

    def to_dict(self) -> Dict[str, Any]:
        active = self.active_profile
        return {
            "active_profile": active.name,
            "streaming": active.streaming,
            "max_batch_wait_ms": active.max_batch_wait_ms,
            "batch_size": active.batch_size,
            "max_input_tokens": active.max_input_tokens,
            "available_profiles": list(self.profiles.keys()),
        }

