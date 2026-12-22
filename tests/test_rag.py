"""Tests for Hybrid RAG Engine (FAISS dense + BM25 lexical + metadata filtering + citations)."""

from app.rag.engine import HybridRAGEngine


def test_hybrid_rag_indexes_and_retrieves_hr_citations():
    rag = HybridRAGEngine()
    assert len(rag.chunks) >= 10

    results = rag.search("paternity leave duration days", top_k=3, department="HR")
    assert len(results) >= 1
    assert all(r["department"] == "HR" for r in results)
    assert any("leave_policy" in r["doc_id"] for r in results)
    assert results[0]["citation"].startswith("[") and "#" in results[0]["citation"]
    assert results[0]["dense_rank"] is not None
    assert results[0]["bm25_rank"] is not None


def test_hybrid_rag_metadata_filter_finance():
    rag = HybridRAGEngine()
    results = rag.search("client meal limit reimbursement", top_k=2, department="Finance")
    assert len(results) >= 1
    assert all(r["department"] == "Finance" for r in results)
    assert any("5,000" in r["content"] for r in results)


def test_hybrid_rag_metadata_filter_it():
    rag = HybridRAGEngine()
    results = rag.search("VPN backup gateway P2 SLA", top_k=2, department="IT")
    assert len(results) >= 1
    assert all(r["department"] == "IT" for r in results)
    assert any("vpn-eu-west1" in r["content"] for r in results)
