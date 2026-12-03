import hashlib
import os
import re
from typing import Any, Dict, List, Optional, Tuple
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from guard.policy_version import compute_corpus_hash


class PolicyChunk:
    def __init__(self, doc_name: str, heading: str, content: str, category: Optional[str] = None):
        self.doc_name = doc_name
        self.heading = heading
        self.content = content
        self.category = category
        self.citation = f"{doc_name}#{heading}"


class PolicyRAGEngine:
    def __init__(self, policy_dir: str = "policy-data", tenant_store: Optional[Any] = None):
        self.policy_dir = policy_dir
        self.tenant_store = tenant_store
        self.tenant_chunks: Dict[str, List[PolicyChunk]] = {}
        self.tenant_vectorizers: Dict[str, Optional[TfidfVectorizer]] = {}
        self.tenant_matrices: Dict[str, Any] = {}
        self.tenant_corpus_hashes: Dict[str, str] = {}
        self.load_and_index("demo")

    @property
    def chunks(self) -> List[PolicyChunk]:
        return self.tenant_chunks.get("demo", [])

    @property
    def corpus_hash(self) -> str:
        return self.get_corpus_hash("demo")


    def load_and_index(self, tenant_id: str = "demo") -> None:
        """
        Chunks policy documents by headings, builds in-memory TF-IDF index per tenant,
        and computes corpus hash.
        Invariant I13: Indexing and retrieval are isolated strictly per tenant.
        """
        chunks: List[PolicyChunk] = []

        if tenant_id == "demo" and os.path.exists(self.policy_dir):
            for fname in sorted(os.listdir(self.policy_dir)):
                if fname.endswith(".md"):
                    fpath = os.path.join(self.policy_dir, fname)
                    with open(fpath, "r", encoding="utf-8") as f:
                        text = f.read()

                    sections = re.split(r"\n(?=#{1,3}\s+)", text)
                    for sec in sections:
                        sec = sec.strip()
                        if not sec:
                            continue
                        lines = sec.splitlines()
                        heading = lines[0].lstrip("#").strip() if lines else fname
                        chunks.append(
                            PolicyChunk(doc_name=fname, heading=heading, content=sec, category="general")
                        )
            self.tenant_corpus_hashes["demo"] = compute_corpus_hash(self.policy_dir)

        elif self.tenant_store:
            # Load documents from tenant_documents table for this tenant
            docs = self.tenant_store.list_documents(tenant_id)
            for d in docs:
                doc_text = self.tenant_store.get_document(tenant_id, d["id"])
                text = doc_text.get("text_content", "") if doc_text else ""
                # Chunk by markdown headings or paragraphs
                sections = re.split(r"\n(?=#{1,3}\s+)|\n\n+", text)
                for idx, sec in enumerate(sections):
                    sec = sec.strip()
                    if not sec:
                        continue
                    lines = sec.splitlines()
                    heading = lines[0].lstrip("#").strip() if lines else f"section_{idx}"
                    chunks.append(
                        PolicyChunk(
                            doc_name=d["filename"],
                            heading=heading,
                            content=sec,
                            category=d.get("category"),
                        )
                    )
            self.tenant_corpus_hashes[tenant_id] = self.tenant_store.get_tenant_corpus_hash(tenant_id)

        self.tenant_chunks[tenant_id] = chunks

        if chunks:
            corpus_texts = [f"{c.heading}\n{c.content}" for c in chunks]
            vectorizer = TfidfVectorizer(stop_words="english")
            tfidf_mat = vectorizer.fit_transform(corpus_texts)
            self.tenant_vectorizers[tenant_id] = vectorizer
            self.tenant_matrices[tenant_id] = tfidf_mat
        else:
            self.tenant_vectorizers[tenant_id] = None
            self.tenant_matrices[tenant_id] = None

    def get_corpus_hash(self, tenant_id: str = "demo") -> str:
        """Returns the corpus hash for that tenant's indexed documents."""
        if tenant_id not in self.tenant_corpus_hashes and self.tenant_store:
            self.load_and_index(tenant_id)
        return self.tenant_corpus_hashes.get(tenant_id, "")

    def retrieve(
        self, action: str, target: str, department: str = "", top_k: int = 3, tenant_id: str = "demo"
    ) -> Tuple[List[str], List[str], str]:
        """
        Retrieves top k chunks for (action, target, department).
        Returns: (chunks_text_list, citations_list, rag_status)
        Invariant I13: strictly isolated to tenant_id.
        Invariant I15: advisory evidence only; RAG never affects decisions or scores.
        """
        try:
            if tenant_id not in self.tenant_chunks and self.tenant_store:
                self.load_and_index(tenant_id)

            chunks = self.tenant_chunks.get(tenant_id, [])
            vectorizer = self.tenant_vectorizers.get(tenant_id)
            tfidf_matrix = self.tenant_matrices.get(tenant_id)

            if not chunks or vectorizer is None or tfidf_matrix is None:
                return [], [], "skipped"

            query = f"{action} {target} {department} policy rules security constraints"
            query_vec = vectorizer.transform([query])
            similarities = cosine_similarity(query_vec, tfidf_matrix).flatten()

            top_indices = similarities.argsort()[::-1][:top_k]
            matched_chunks = []
            citations = []
            for idx in top_indices:
                if similarities[idx] > 0.0:
                    c = chunks[idx]
                    matched_chunks.append(c.content)
                    citations.append(c.citation)

            return matched_chunks, citations, "success"
        except Exception:
            return [], [], "failed"
