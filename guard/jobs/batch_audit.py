from __future__ import annotations

import json
import os
from typing import Any, Dict, List


class BatchAuditRunner:
    """
    Offline JSONL batch job builder & importer for nightly compliance tagging,
    anomaly clustering, and policy regression (~50% API batch cost discount).
    """

    def __init__(self, export_dir: str = "build/batch_jobs"):
        self.export_dir = export_dir
        os.makedirs(self.export_dir, exist_ok=True)

    def export_jsonl(
        self,
        job_id: str,
        records: List[Dict[str, Any]],
        model: str = "gemini-2.0-flash",
    ) -> str:
        """Builds an OpenAI/Gemini-compatible Batch API .jsonl file."""
        out_path = os.path.join(self.export_dir, f"{job_id}_input.jsonl")
        with open(out_path, "w", encoding="utf-8") as f:
            for idx, rec in enumerate(records):
                line_obj = {
                    "custom_id": f"{job_id}_{idx}",
                    "method": "POST",
                    "url": "/v1/chat/completions",
                    "body": {
                        "model": model,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Tag compliance anomalies and policy gaps for this historical Guard decision.",
                            },
                            {"role": "user", "content": json.dumps(rec, sort_keys=True)},
                        ],
                        "max_tokens": 256,
                    },
                }
                f.write(json.dumps(line_obj) + "\n")
        return out_path

    def run_offline_batch(self, job_id: str, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Exports JSONL batch input and produces offline compliance summary (~50% discount)."""
        jsonl_path = self.export_jsonl(job_id, records)
        anomalies = []
        decision_counts: Dict[str, int] = {}
        for rec in records:
            dec = str(rec.get("decision", "ALLOW"))
            decision_counts[dec] = decision_counts.get(dec, 0) + 1
            if int(rec.get("risk_score", 0)) >= 40 or dec in ("REVIEW", "BLOCK"):
                anomalies.append(
                    {
                        "decision_id": rec.get("decision_id", "unknown"),
                        "target": rec.get("target", "unknown"),
                        "decision": dec,
                        "tag": "elevated_risk_review",
                    }
                )

        est_realtime_usd = round(len(records) * 0.0006, 6)
        est_batch_usd = round(est_realtime_usd * 0.50, 6)
        return {
            "jsonl_path": jsonl_path,
            "records_processed": len(records),
            "decision_counts": decision_counts,
            "anomalies_flagged": len(anomalies),
            "anomalies": anomalies[:20],
            "estimated_realtime_usd": est_realtime_usd,
            "estimated_batch_usd": est_batch_usd,
            "batch_discount_pct": 50.0,
        }

