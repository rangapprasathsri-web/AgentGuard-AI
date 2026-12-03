from __future__ import annotations

from typing import List, Optional, Tuple
from common.context_limiter import ContextLimiter


class ContextManager:
    """
    Token-budgeted context window packer:
      - Reserves fixed tokens for System Prefix + Canonical Action Payload (never truncated).
      - Caps RAG policy chunks to rag_token_budget.
      - Compresses agent action history beyond last 3 turns into a rolling summary within summary_token_budget.
    """

    def __init__(
        self,
        max_input_tokens: int = 4096,
        rag_token_budget: int = 800,
        summary_token_budget: int = 400,
    ):
        self.max_input_tokens = max_input_tokens
        self.rag_token_budget = rag_token_budget
        self.summary_token_budget = summary_token_budget
        self.limiter = ContextLimiter(token_budget=max_input_tokens)

    @staticmethod
    def estimate_tokens(text: str) -> int:
        if not text:
            return 0
        return max(1, len(text) // 4)

    def summarize_history(self, history_turns: List[str]) -> str:
        """Keep the last 3 turns verbatim; compress older turns into a concise rolling summary."""
        if not history_turns:
            return ""
        clean_turns = [self.limiter.redact(t.strip()) for t in history_turns if t and t.strip()]
        if len(clean_turns) <= 3:
            joined = "\n".join(f"- {t}" for t in clean_turns)
            max_chars = self.summary_token_budget * 4
            return joined[:max_chars]

        older = clean_turns[:-3]
        recent = clean_turns[-3:]
        summary_header = f"Compressed earlier turns ({len(older)}): " + "; ".join(
            t[:60] for t in older[:5]
        )
        recent_block = "\n".join(f"- {t}" for t in recent)
        combined = f"{summary_header}\nRecent:\n{recent_block}"
        max_chars = self.summary_token_budget * 4
        return combined[:max_chars]

    def fit_rag_chunks(self, rag_chunks: List[str], top_k: int = 3) -> List[str]:
        """Cap RAG chunks to top-k passages fitting within rag_token_budget."""
        selected: List[str] = []
        used_tokens = 0
        for chunk in rag_chunks[:top_k]:
            redacted = self.limiter.redact(chunk)
            toks = self.estimate_tokens(redacted)
            if used_tokens + toks <= self.rag_token_budget:
                selected.append(redacted)
                used_tokens += toks
            elif not selected and self.rag_token_budget > 20:
                selected.append(redacted[: self.rag_token_budget * 4])
                break
        return selected

    def pack(
        self,
        system_prefix: str,
        canonical_action_json: str,
        risk_factors: List[str],
        rag_chunks: List[str],
        history_turns: Optional[List[str]] = None,
        content_excerpt: Optional[str] = None,
        max_input_tokens_override: Optional[int] = None,
    ) -> Tuple[Optional[dict], str]:
        budget = max_input_tokens_override or self.max_input_tokens
        redacted_action = self.limiter.redact(canonical_action_json)
        redacted_factors = [self.limiter.redact(f) for f in risk_factors]

        fixed_tokens = (
            self.estimate_tokens(system_prefix)
            + self.estimate_tokens(redacted_action)
            + self.estimate_tokens("\n".join(redacted_factors))
        )
        if fixed_tokens > budget:
            return None, "context_overflow"

        remaining = budget - fixed_tokens
        fitted_rag = self.fit_rag_chunks(rag_chunks)
        rag_tokens = sum(self.estimate_tokens(c) for c in fitted_rag)
        if rag_tokens > remaining:
            fitted_rag = []
            rag_tokens = 0
        remaining -= rag_tokens

        history_summary = self.summarize_history(history_turns or [])
        hist_tokens = self.estimate_tokens(history_summary)
        if hist_tokens > remaining:
            history_summary = history_summary[: max(0, remaining * 4)]
            hist_tokens = self.estimate_tokens(history_summary)
        remaining -= hist_tokens

        safe_excerpt: Optional[str] = None
        if content_excerpt and remaining > 16:
            redacted_exc = self.limiter.redact(content_excerpt)
            max_exc_chars = remaining * 4
            safe_excerpt = redacted_exc[:max_exc_chars]

        return {
            "canonical_action_json": redacted_action,
            "risk_factors": redacted_factors,
            "rag_chunks": fitted_rag,
            "history_summary": history_summary,
            "content_excerpt": safe_excerpt,
        }, "ok"

