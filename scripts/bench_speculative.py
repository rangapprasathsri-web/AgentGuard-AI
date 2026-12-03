#!/usr/bin/env python3
"""
Benchmark script comparing baseline vLLM vs speculative decoding latency & throughput.
Runs in offline mock mode by default when no GPU/vLLM server is reachable.
"""
import asyncio
import json
import os
from guard.llm.vllm_adapter import VLLMAdapter


async def main() -> None:
    adapter = VLLMAdapter()
    baseline = await adapter.get_telemetry(speculative_enabled=False)
    speculative = await adapter.get_telemetry(speculative_enabled=True)
    report = {
        "vllm_base_url": adapter.base_url,
        "mode": os.getenv("LLM_MODE", "mock"),
        "baseline": baseline["latency"],
        "speculative": speculative["latency"],
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())

