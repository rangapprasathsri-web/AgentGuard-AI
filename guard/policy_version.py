import os
import hashlib
from typing import Any, Optional


def compute_file_hash(filepath: str) -> str:
    if not os.path.exists(filepath):
        return ""
    with open(filepath, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def compute_corpus_hash(policy_data_dir: str = "policy-data") -> str:
    if not os.path.exists(policy_data_dir):
        return ""
    combined = []
    for root, _, files in sorted(os.walk(policy_data_dir)):
        for fname in sorted(files):
            fpath = os.path.join(root, fname)
            combined.append(compute_file_hash(fpath))
    corpus_combined = "".join(combined)
    return hashlib.sha256(corpus_combined.encode("utf-8")).hexdigest()


def get_policy_version(
    rules_path: str = "policies/rules.yaml",
    limits_path: str = "policies/limits.yaml",
    thresholds_path: str = "policies/thresholds.yaml",
    policy_data_dir: str = "policy-data",
    tenant_id: Optional[str] = None,
    rag_engine: Optional[Any] = None,
    tenant_store: Optional[Any] = None,
) -> str:
    rules_hash = compute_file_hash(rules_path)
    limits_hash = compute_file_hash(limits_path)
    thresholds_hash = compute_file_hash(thresholds_path)

    if tenant_id and tenant_id != "demo":
        corpus_hash = ""
        if rag_engine:
            corpus_hash = rag_engine.get_corpus_hash(tenant_id)
        elif tenant_store:
            corpus_hash = tenant_store.get_tenant_corpus_hash(tenant_id)
        if not corpus_hash:
            corpus_hash = hashlib.sha256(f"empty_corpus_{tenant_id}".encode("utf-8")).hexdigest()
        combined = f"{rules_hash}:{limits_hash}:{thresholds_hash}:{tenant_id}:{corpus_hash}"
    else:
        corpus_hash = compute_corpus_hash(policy_data_dir)
        combined = f"{rules_hash}:{limits_hash}:{thresholds_hash}:{corpus_hash}"

    return hashlib.sha256(combined.encode("utf-8")).hexdigest()
