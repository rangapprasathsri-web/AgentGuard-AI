# RAG vs. Fine-Tuning Strategy in AgentGuard AI v2

## Core Principle: Knowledge via RAG, Behavior via Fine-Tuning

In a multi-tenant AI security control plane, **what is allowed** changes constantly and belongs to each tenant, whereas **how to format and calibrate risk analysis** is a stable behavioral skill.

| Dimension | Retrieval-Augmented Generation (`guard/rag.py`) | Optional LoRA Fine-Tuning (e.g., Adaption AI Credits) |
| :--- | :--- | :--- |
| **Role in AgentGuard** | **Enterprise Knowledge**: tenant policies, spending caps, compliance rules, incident runbooks | **Output Behavior**: low-latency, schema-valid `AnalyzerOutput` JSON (`consequences`, `suspicion_flags`, `confidence`, `recommended_risk_delta`) |
| **Tenant Isolation** | Strict per-tenant TF-IDF / vector namespaces (`tenant_id` isolated) | Shared base behavioral weights; zero tenant-private policy memorization |
| **Update Velocity** | Instant re-indexing + `policy_version` cache invalidation | Periodic offline training only when output schema or scoring rubric changes |
| **Security Invariant** | Untrusted documents never override deterministic rules (I7, I15) | Fine-tuned model remains strictly advisory and clamped `[0, 15]` in code (I4) |

