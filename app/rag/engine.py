"""Hybrid RAG Engine for AskCorp Knowledge Base.

Architecture:
  1. Markdown section-aware chunking with YAML frontmatter metadata extraction
     (doc_id, title, department, doc_type, version).
  2. Dense semantic index using FastEmbed (BAAI/bge-small-en-v1.5 via ONNX) + FAISS IndexFlatIP.
     Includes an automatic lightweight hashed-TF-IDF fallback if offline model download is unavailable.
  3. Sparse lexical index using BM25Okapi for exact policy figures, acronyms (VPN, SLA, P2, ₹5,000).
  4. Metadata filtering (by department / doc_type) + Reciprocal Rank Fusion (RRF) reranking.
  5. Exact verifiable citation labels: `[doc_id#Section Heading]`.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from rank_bm25 import BM25Okapi

from app.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class DocChunk:
    chunk_id: str
    doc_id: str
    title: str
    department: str
    doc_type: str
    section: str
    content: str
    source_file: str

    @property
    def citation(self) -> str:
        return f"[{self.doc_id}#{self.section}]"

    def to_dict(self, score: float = 0.0, dense_rank: int | None = None, bm25_rank: int | None = None) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "department": self.department,
            "doc_type": self.doc_type,
            "section": self.section,
            "citation": self.citation,
            "content": self.content,
            "source_file": self.source_file,
            "score": round(score, 4),
            "dense_rank": dense_rank,
            "bm25_rank": bm25_rank,
        }


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9₹]+", text.lower())


def _parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    meta: dict[str, str] = {}
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.strip()
            body = parts[2].strip()
    return meta, body


def _chunk_markdown(path: Path) -> list[DocChunk]:
    raw = path.read_text(encoding="utf-8")
    meta, body = _parse_frontmatter(raw)
    doc_id = meta.get("doc_id", path.stem)
    title = meta.get("title", path.stem.replace("_", " ").title())
    department = meta.get("department", "General")
    doc_type = meta.get("doc_type", "policy")

    # Split cleanly on level-2 headings (## Section)
    sections = re.split(r"(?m)^##\s+", body)
    chunks: list[DocChunk] = []
    for idx, block in enumerate(sections):
        block = block.strip()
        if not block:
            continue
        lines = block.splitlines()
        first_line = lines[0].lstrip("#").strip()
        if idx == 0 and block.startswith("#"):
            # Top-level title intro; skip if just title with no body text
            if len(lines) <= 1:
                continue
            section_name = "Overview"
            content = "\n".join(lines[1:]).strip()
        else:
            section_name = first_line
            content = "\n".join(lines[1:]).strip() or first_line

        if not content:
            continue

        chunk_id = f"{doc_id}::{idx}"
        chunks.append(
            DocChunk(
                chunk_id=chunk_id,
                doc_id=doc_id,
                title=title,
                department=department,
                doc_type=doc_type,
                section=section_name,
                content=f"{title} — {section_name}\n{content}",
                source_file=path.name,
            )
        )
    return chunks


class _EmbeddingBackend:
    """FastEmbed ONNX dense embedder with deterministic hashed-vector offline fallback."""

    def __init__(self) -> None:
        self._model = None
        self.backend_name = "hashed-tfidf-fallback"
        self.dim = 384
        try:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
            self.backend_name = "fastembed:BAAI/bge-small-en-v1.5"
            self.dim = 384
        except Exception as exc:
            logger.warning("FastEmbed unavailable (%s); using local deterministic dense fallback.", exc)

    def embed(self, texts: list[str]) -> np.ndarray:
        if self._model is not None:
            try:
                vecs = list(self._model.embed(texts))
                arr = np.asarray(vecs, dtype=np.float32)
                norms = np.linalg.norm(arr, axis=1, keepdims=True)
                norms[norms == 0] = 1.0
                return arr / norms
            except Exception as exc:
                logger.warning("FastEmbed runtime error (%s); switching to fallback.", exc)
                self._model = None
                self.backend_name = "hashed-tfidf-fallback"

        # Deterministic 384-dim feature-hashing dense embedding (zero network required)
        arr = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row_idx, txt in enumerate(texts):
            tokens = _tokenize(txt)
            # unigrams + bigrams for better semantic overlap
            grams = tokens + [f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1)]
            for g in grams:
                digest = hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest()
                h = int.from_bytes(digest[:4], "little")
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                arr[row_idx, h % self.dim] += sign
            norm = math.sqrt(float(np.dot(arr[row_idx], arr[row_idx])))
            if norm > 0:
                arr[row_idx] /= norm
        return arr


class HybridRAGEngine:
    """In-memory FAISS + BM25 Hybrid Search engine over Markdown enterprise policies."""

    def __init__(self, docs_dir: Path | None = None) -> None:
        self.docs_dir = docs_dir or get_settings().docs_path
        self.embedder = _EmbeddingBackend()
        self.chunks: list[DocChunk] = []
        self._faiss_index: faiss.IndexFlatIP | None = None
        self._bm25: BM25Okapi | None = None
        self._chunk_tokens: list[list[str]] = []
        self.reindex()

    def reindex(self) -> dict[str, Any]:
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        chunks: list[DocChunk] = []
        for md_file in sorted(self.docs_dir.glob("*.md")):
            chunks.extend(_chunk_markdown(md_file))

        self.chunks = chunks
        if not chunks:
            self._faiss_index = None
            self._bm25 = None
            return {"documents": 0, "chunks": 0, "embedding_backend": self.embedder.backend_name}

        texts = [c.content for c in chunks]
        vectors = self.embedder.embed(texts)
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        self._faiss_index = index

        self._chunk_tokens = [_tokenize(t) for t in texts]
        self._bm25 = BM25Okapi(self._chunk_tokens)

        unique_docs = len({c.doc_id for c in chunks})
        return {
            "documents": unique_docs,
            "chunks": len(chunks),
            "embedding_backend": self.embedder.backend_name,
        }

    def search(
        self,
        query: str,
        top_k: int = 4,
        department: str | None = None,
        doc_type: str | None = None,
    ) -> list[dict[str, Any]]:
        if not self.chunks or self._faiss_index is None or self._bm25 is None:
            return []

        # Determine eligible chunk indices via metadata filtering
        eligible = [
            i
            for i, c in enumerate(self.chunks)
            if (not department or c.department.lower() == department.lower())
            and (not doc_type or c.doc_type.lower() == doc_type.lower())
        ]
        # Fall back to all chunks if metadata filter is too narrow
        if not eligible:
            eligible = list(range(len(self.chunks)))
        eligible_set = set(eligible)

        # 1. Dense FAISS search
        q_vec = self.embedder.embed([query])
        scores, indices = self._faiss_index.search(q_vec, len(self.chunks))
        dense_ranks: dict[int, int] = {}
        rank = 1
        for idx in indices[0]:
            idx_int = int(idx)
            if idx_int in eligible_set:
                dense_ranks[idx_int] = rank
                rank += 1

        # 2. Sparse BM25 search
        q_tokens = _tokenize(query)
        bm25_scores = self._bm25.get_scores(q_tokens) if q_tokens else np.zeros(len(self.chunks))
        sorted_bm25 = sorted(eligible, key=lambda i: float(bm25_scores[i]), reverse=True)
        bm25_ranks: dict[int, int] = {idx: r + 1 for r, idx in enumerate(sorted_bm25)}

        # 3. Reciprocal Rank Fusion (RRF, k=60)
        rrf_k = 60.0
        fused: list[tuple[int, float]] = []
        for idx in eligible:
            d_rank = dense_ranks.get(idx, len(eligible) + 1)
            b_rank = bm25_ranks.get(idx, len(eligible) + 1)
            rrf_score = (1.0 / (rrf_k + d_rank)) + (1.0 / (rrf_k + b_rank))
            fused.append((idx, rrf_score))

        fused.sort(key=lambda item: item[1], reverse=True)
        results: list[dict[str, Any]] = []
        for idx, score in fused[:top_k]:
            results.append(
                self.chunks[idx].to_dict(
                    score=score,
                    dense_rank=dense_ranks.get(idx),
                    bm25_rank=bm25_ranks.get(idx),
                )
            )
        return results

    def list_documents(self) -> list[dict[str, Any]]:
        by_doc: dict[str, dict[str, Any]] = {}
        for c in self.chunks:
            if c.doc_id not in by_doc:
                by_doc[c.doc_id] = {
                    "doc_id": c.doc_id,
                    "title": c.title,
                    "department": c.department,
                    "doc_type": c.doc_type,
                    "source_file": c.source_file,
                    "sections": [],
                }
            by_doc[c.doc_id]["sections"].append(c.section)
        return list(by_doc.values())

    def add_document(self, filename: str, title: str, department: str, content: str) -> dict[str, Any]:
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]", "_", Path(filename).stem.lower()).strip("_") or "custom_policy"
        out_path = self.docs_dir / f"{safe_stem}.md"
        if not content.lstrip().startswith("---"):
            frontmatter = (
                f"---\n"
                f"doc_id: {safe_stem}\n"
                f"title: {title}\n"
                f"department: {department}\n"
                f"doc_type: policy\n"
                f"version: 2026.1\n"
                f"---\n\n"
            )
            full_text = frontmatter + content
        else:
            full_text = content
        out_path.write_text(full_text, encoding="utf-8")
        stats = self.reindex()
        return {"ok": True, "doc_id": safe_stem, "file": out_path.name, **stats}


_rag_singleton: HybridRAGEngine | None = None


def get_rag_engine() -> HybridRAGEngine:
    global _rag_singleton
    if _rag_singleton is None:
        _rag_singleton = HybridRAGEngine()
    return _rag_singleton
