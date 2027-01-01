"""Keep unit and integration tests out of the developer's workspace and cloud accounts."""

import pytest

from app.config import get_settings
from app.graph import workflow
from app.rag import engine


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    for key in (
        "LLM_MODEL",
        "LLM_FACTORY",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "LLM_FALLBACK_MODELS",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
    ):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "local")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "checkpoints.db"))
    monkeypatch.setattr(workflow, "_brain_singleton", None)
    monkeypatch.setattr(engine, "_rag_singleton", None)
    get_settings.cache_clear()
    yield
    if workflow._brain_singleton:
        workflow._brain_singleton.close()
    get_settings.cache_clear()
